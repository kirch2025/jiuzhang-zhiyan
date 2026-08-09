from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from .broker_execution_service import (
    BrokerExecutionConfig,
    BrokerExecutionService,
    Position,
)
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-forward-account-continuation-v1.8.0"
LOCK_NAME = "jiuzhang_forward_account_continuation_v18"


class ForwardAccountError(RuntimeError):
    """Raised when the frozen reference account cannot be extended safely."""


class ForwardAccountService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config
        self.execution = BrokerExecutionService(
            store=self.store,
            database_config=database_config,
        )

    def prepare(self, config: BrokerExecutionConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise ForwardAccountError("A V1.8 forward account continuation is already running")
            try:
                connection.execute(
                    """
                    update broker_execution_run
                    set status='failed', governance_status='draft',
                        stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                      and forward_shadow_run_id is not null
                    """
                )
                lineage = connection.execute(
                    """
                    select
                        shadow.id as shadow_run_id,
                        shadow.boundary_date,
                        shadow.shadow_end,
                        parent.id as parent_run_id,
                        parent.base_nav_run_id,
                        parent.initial_capital_cny,
                        parent.target_size,
                        parent.board_lot_size,
                        parent.commission_rate,
                        parent.minimum_commission_cny,
                        parent.slippage_bps,
                        parent.max_participation_rate
                    from forward_shadow_run shadow
                    join lateral (
                        select broker.*
                        from broker_execution_run broker
                        where broker.status='succeeded'
                          and broker.governance_status='scenario_ready'
                          and broker.readiness_passed=true
                          and broker.evaluation_end=shadow.boundary_date
                        order by broker.completed_at desc
                        limit 1
                    ) parent on true
                    where shadow.status='succeeded'
                      and shadow.governance_status='shadow_ready'
                      and shadow.readiness_passed=true
                      and not exists (
                          select 1
                          from broker_execution_run existing
                          where existing.forward_shadow_run_id=shadow.id
                      )
                    order by shadow.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if lineage is None:
                    raise ForwardAccountError(
                        "No unconsumed shadow-ready run has a matching reference-account boundary"
                    )
                opening = connection.execute(
                    """
                    select *
                    from broker_execution_daily
                    where run_id=%s and trade_date=%s
                    """,
                    (
                        lineage["parent_run_id"],
                        lineage["boundary_date"],
                    ),
                ).fetchone()
                if opening is None:
                    raise ForwardAccountError("The parent account boundary snapshot is missing")
                if (
                    int(opening["pending_cash_event_count"]) != 0
                    or int(opening["pending_share_event_count"]) != 0
                    or Decimal(opening["cash_dividend_receivable"]) != 0
                    or Decimal(opening["share_receivable_value"]) != 0
                ):
                    raise ForwardAccountError(
                        "Pending receivables exist at the account boundary; "
                        "continuation is fail-closed"
                    )
                first_day = connection.execute(
                    """
                    select min(cal_date) as trade_date
                    from trade_calendar
                    where exchange='SSE' and is_open=true
                      and cal_date > %s and cal_date <= %s
                    """,
                    (
                        lineage["boundary_date"],
                        lineage["shadow_end"],
                    ),
                ).fetchone()
                if first_day is None or first_day["trade_date"] is None:
                    raise ForwardAccountError(
                        "No open trading day exists after the account boundary"
                    )
                connection.execute(
                    """
                    insert into broker_execution_run(
                        id, base_nav_run_id, parent_broker_run_id,
                        forward_shadow_run_id, opening_snapshot_date,
                        model_version, status, governance_status,
                        stage, progress_percent, evaluation_start,
                        evaluation_end, initial_capital_cny, target_size,
                        board_lot_size, commission_rate,
                        minimum_commission_cny, slippage_bps,
                        max_participation_rate, configuration
                    )
                    values (
                        %s, %s, %s, %s, %s,
                        %s, 'running', 'draft', 'prepared', 0, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s,
                        jsonb_build_object(
                            'run_mode', 'forward_account_continuation',
                            'same_ledger_engine_as_v16', true,
                            'opening_state_source',
                                'parent_broker_boundary_snapshot',
                            'source_order_type', 'forward_shadow_order',
                            'model_parameter_change', false,
                            'model_retraining', false,
                            'lightgbm_upgrade', false,
                            'reference_account_only', true,
                            'broker_statement_claim_forbidden', true,
                            'automatic_trading_enabled', false,
                            'negative_cash_allowed', false,
                            'shorting_allowed', false,
                            'leverage_allowed', false
                        )
                    )
                    """,
                    (
                        run_id,
                        lineage["base_nav_run_id"],
                        lineage["parent_run_id"],
                        lineage["shadow_run_id"],
                        lineage["boundary_date"],
                        MODEL_VERSION,
                        first_day["trade_date"],
                        lineage["shadow_end"],
                        lineage["initial_capital_cny"],
                        lineage["target_size"],
                        lineage["board_lot_size"],
                        lineage["commission_rate"],
                        lineage["minimum_commission_cny"],
                        lineage["slippage_bps"],
                        lineage["max_participation_rate"],
                    ),
                )
                connection.commit()
            finally:
                connection.execute(
                    "select pg_advisory_unlock(hashtext(%s))",
                    (LOCK_NAME,),
                )
        return run_id

    def run(self, run_id: UUID, config: BrokerExecutionConfig) -> None:
        config.validate()
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout='60s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext(%s))",
                    (LOCK_NAME,),
                )
                try:
                    run = connection.execute(
                        """
                        select *
                        from broker_execution_run
                        where id=%s and forward_shadow_run_id is not null
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise ForwardAccountError("The V1.8 forward account run does not exist")
                    self.execution._set_progress(connection, run_id, "loading_boundary_account", 5)
                    self.execution._clear_evidence(connection, run_id)
                    opening = self._opening_state(
                        connection,
                        run["parent_broker_run_id"],
                        run["opening_snapshot_date"],
                    )
                    calendar = self.execution._calendar(
                        connection,
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    if not calendar:
                        raise ForwardAccountError("The continuation interval has no trading days")
                    settlement_calendar = self.execution._calendar(
                        connection,
                        run["evaluation_start"],
                        run["evaluation_end"] + timedelta(days=366),
                    )
                    orders = self._source_orders(connection, run["forward_shadow_run_id"])
                    codes = set(opening["positions"])
                    codes.update(
                        str(order["ts_code"]) for items in orders.values() for order in items
                    )
                    corporate_actions = self._corporate_actions(
                        connection,
                        codes,
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    terminal_episodes = self.execution._terminal_episodes(
                        connection, run["base_nav_run_id"]
                    )
                    counts = self.execution._build_ledger(
                        connection=connection,
                        run_id=run_id,
                        calendar=calendar,
                        source_orders=orders,
                        terminal_episodes=terminal_episodes,
                        corporate_actions=corporate_actions,
                        target_size=int(run["target_size"]),
                        config=config,
                        initial_cash=opening["cash"],
                        initial_positions=opening["positions"],
                        previous_observable_nav=opening["observable_nav"],
                        previous_stress_nav=opening["stress_nav"],
                        previous_governed_nav=opening["governed_nav"],
                        settlement_calendar=settlement_calendar,
                    )
                    expected = sum(len(items) for items in orders.values())
                    ready = bool(
                        counts["source_audit_rows"] == expected
                        and counts["missing_market_data"] == 0
                        and counts["negative_cash_days"] == 0
                        and counts["lot_violations"] == 0
                        and counts["participation_violations"] == 0
                        and counts["stamp_violations"] == 0
                        and counts["identity_breaks"] == 0
                    )
                    self._complete(connection, run_id, counts, ready)
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext(%s))",
                        (LOCK_NAME,),
                    )
                    connection.commit()
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    @staticmethod
    def _opening_state(
        connection: Any,
        parent_run_id: UUID,
        boundary_date: date,
    ) -> dict[str, Any]:
        daily = connection.execute(
            """
            select closing_cash, observable_nav, zero_recovery_stress_nav,
                governed_nav, pending_cash_event_count,
                pending_share_event_count, cash_dividend_receivable,
                share_receivable_value
            from broker_execution_daily
            where run_id=%s and trade_date=%s
            """,
            (parent_run_id, boundary_date),
        ).fetchone()
        if daily is None:
            raise ForwardAccountError("The parent account boundary snapshot disappeared")
        pending = int(daily["pending_cash_event_count"]) + int(daily["pending_share_event_count"])
        if (
            pending != 0
            or Decimal(daily["cash_dividend_receivable"]) != 0
            or Decimal(daily["share_receivable_value"]) != 0
        ):
            raise ForwardAccountError("Boundary receivables changed after preparation")
        rows = connection.execute(
            """
            select ts_code, acquired_trade_date, share_quantity,
                pending_share_quantity, last_observed_trade_date,
                raw_close_used
            from broker_execution_position_daily
            where run_id=%s and trade_date=%s
            order by ts_code
            """,
            (parent_run_id, boundary_date),
        ).fetchall()
        positions: dict[str, Position] = {}
        for row in rows:
            if int(row["pending_share_quantity"]) != 0:
                raise ForwardAccountError("A pending-share position exists at the boundary")
            shares = int(row["share_quantity"])
            if shares <= 0:
                continue
            positions[str(row["ts_code"])] = Position(
                acquired_trade_date=row["acquired_trade_date"],
                shares=shares,
                last_observed_trade_date=row["last_observed_trade_date"],
                last_raw_close=Decimal(row["raw_close_used"]),
            )
        if not positions:
            raise ForwardAccountError("The parent account has no boundary positions")
        return {
            "cash": Decimal(daily["closing_cash"]),
            "positions": positions,
            "observable_nav": Decimal(daily["observable_nav"]),
            "stress_nav": Decimal(daily["zero_recovery_stress_nav"]),
            "governed_nav": (
                Decimal(daily["governed_nav"]) if daily["governed_nav"] is not None else None
            ),
        }

    @staticmethod
    def _source_orders(connection: Any, shadow_run_id: UUID) -> dict[date, list[dict[str, Any]]]:
        rows = connection.execute(
            """
            select
                execution_trade_date as trade_date,
                sequence_number as ledger_sequence,
                'forward_shadow'::text as source_type,
                ts_code,
                side,
                executed as source_executed,
                case
                    when executed then 'executed'
                    else 'blocked_source_order'
                end as ledger_status,
                acquired_trade_date as source_acquired_trade_date,
                restriction_reasons
            from forward_shadow_order_audit
            where run_id=%s
            order by execution_trade_date, sequence_number
            """,
            (shadow_run_id,),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["trade_date"], []).append(row)
        return grouped

    @staticmethod
    def _corporate_actions(
        connection: Any,
        codes: set[str],
        start_date: date,
        end_date: date,
    ) -> dict[date, list[dict[str, Any]]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select distinct on (
                event.ts_code, event.end_date, event.ex_date
            )
                event.event_key,
                event.ts_code,
                event.end_date,
                event.known_at,
                event.ex_date,
                event.pay_date,
                event.div_listdate,
                event.cash_div,
                event.cash_div_tax,
                (
                    coalesce(event.stk_div, 0)
                    + coalesce(event.stk_bo_rate, 0)
                    + coalesce(event.stk_co_rate, 0)
                ) as stock_distribution_rate
            from dividend_event event
            where event.quality_status='valid'
              and event.div_proc=%s
              and event.ex_date between %s and %s
              and event.known_at <= event.ex_date
              and event.ts_code=any(%s)
            order by
                event.ts_code,
                event.end_date,
                event.ex_date,
                event.imp_ann_date desc nulls last,
                event.ann_date desc,
                event.updated_at desc
            """,
            ("实施", start_date, end_date, sorted(codes)),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["ex_date"], []).append(row)
        return grouped

    @staticmethod
    def _complete(
        connection: Any,
        run_id: UUID,
        counts: dict[str, int],
        ready: bool,
    ) -> None:
        connection.execute(
            """
            update broker_execution_run
            set status='succeeded', governance_status=%s,
                stage='completed', progress_percent=100,
                daily_row_count=%s, position_row_count=%s,
                source_audit_row_count=%s, executed_order_count=%s,
                blocked_source_count=%s, source_skip_count=%s,
                board_lot_rejection_count=%s,
                capacity_limited_buy_count=%s,
                cash_limited_buy_count=%s,
                capacity_rejection_count=%s, cash_rejection_count=%s,
                path_skip_count=%s, corporate_action_count=%s,
                missing_market_data_count=%s, negative_cash_day_count=%s,
                lot_violation_count=%s, participation_violation_count=%s,
                stamp_duty_violation_count=%s,
                accounting_identity_break_count=%s,
                terminal_unresolved_day_count=%s,
                governed_nav_complete=%s, readiness_passed=%s,
                completed_at=clock_timestamp()
            where id=%s
            """,
            (
                "scenario_ready" if ready else "incomplete",
                counts["daily_rows"],
                counts["position_rows"],
                counts["source_audit_rows"],
                counts["executed_orders"],
                counts["blocked_source"],
                counts["source_skips"],
                counts["board_lot_rejections"],
                counts["capacity_limited_buys"],
                counts["cash_limited_buys"],
                counts["capacity_rejections"],
                counts["cash_rejections"],
                counts["path_skips"],
                counts["corporate_actions"],
                counts["missing_market_data"],
                counts["negative_cash_days"],
                counts["lot_violations"],
                counts["participation_violations"],
                counts["stamp_violations"],
                counts["identity_breaks"],
                counts["terminal_days"],
                counts["terminal_days"] == 0,
                ready,
                run_id,
            ),
        )

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = connection.execute(
                "select * from broker_execution_run where id=%s",
                (run_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update broker_execution_run
                    set status='failed', governance_status='incomplete',
                        stage='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], run_id),
                )
                connection.commit()
        except Exception:
            return
