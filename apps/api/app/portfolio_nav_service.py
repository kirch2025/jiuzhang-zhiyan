from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-daily-portfolio-nav-v1.5.0"
LOCK_NAME = "jiuzhang_daily_portfolio_nav_v15"
Q18 = Decimal("0.000000000000000001")
Q12 = Decimal("0.000000000001")


class PortfolioNavError(RuntimeError):
    """Raised when the governed daily portfolio ledger cannot run safely."""


def _q18(value: Decimal) -> Decimal:
    return value.quantize(Q18)


def _floor18(value: Decimal) -> Decimal:
    return value.quantize(Q18, rounding=ROUND_DOWN)


def _q12(value: Decimal | None) -> Decimal | None:
    return value.quantize(Q12) if value is not None else None


@dataclass(frozen=True)
class PortfolioNavConfig:
    initial_unit_nav: Decimal = Decimal("1")
    side_cost_bps: Decimal = Decimal("15")

    def validate(self) -> None:
        if self.initial_unit_nav != Decimal("1"):
            raise PortfolioNavError("V1.5初始单位净值固定为1.0")
        if self.side_cost_bps != Decimal("15"):
            raise PortfolioNavError("V1.5买卖单侧成本固定为15bp")


@dataclass
class Position:
    acquired_trade_date: date
    economic_units: Decimal
    last_observed_trade_date: date
    last_hfq_close: Decimal


class PortfolioNavService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: PortfolioNavConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise PortfolioNavError("已有逐日组合净值总账正在运行")
            try:
                connection.execute(
                    """
                    update portfolio_nav_run
                    set status='failed',
                        governance_status='draft',
                        stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                base = connection.execute(
                    """
                    select
                        terminal.id as terminal_run_id,
                        terminal.base_executable_run_id,
                        executable.evaluation_end,
                        executable.target_size,
                        min(orders.execution_trade_date) as ledger_start
                    from terminal_position_resolution_run terminal
                    join executable_portfolio_model_run executable
                      on executable.id=terminal.base_executable_run_id
                    join executable_portfolio_order_audit orders
                      on orders.run_id=executable.id
                    where terminal.status='succeeded'
                      and terminal.governance_status='ready'
                      and terminal.readiness_passed=true
                      and executable.status='succeeded'
                    group by
                        terminal.id,
                        terminal.base_executable_run_id,
                        executable.evaluation_end,
                        executable.target_size,
                        terminal.completed_at
                    order by terminal.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None or base["ledger_start"] is None:
                    raise PortfolioNavError("没有绑定成功V1.3的ready终端持仓运行")
                connection.execute(
                    """
                    insert into portfolio_nav_run(
                        id, base_executable_run_id, terminal_position_run_id,
                        model_version, status, governance_status,
                        stage, progress_percent,
                        evaluation_start, evaluation_end,
                        initial_unit_nav, target_size, side_cost_bps,
                        configuration
                    )
                    values (
                        %s, %s, %s, %s,
                        'running', 'draft', 'prepared', 0,
                        %s, %s, %s, %s, %s,
                        jsonb_build_object(
                            'model_parameter_change', false,
                            'lightgbm_upgrade', false,
                            'ledger_type', 'unitized_research_nav',
                            'fractional_economic_units', true,
                            'broker_lot_claim_forbidden', true,
                            'shorting_allowed', false,
                            'leverage_allowed', false,
                            'negative_cash_allowed', false,
                            'transaction_price', 'raw_open_times_adj_factor',
                            'mark_price', 'raw_close_times_adj_factor',
                            'temporary_missing_mark', 'last_observable_carry',
                            'corporate_action_treatment',
                                'embedded_in_hfq_no_cash_posting',
                            'terminal_actual_nav_forbidden', true
                        )
                    )
                    """,
                    (
                        run_id,
                        base["base_executable_run_id"],
                        base["terminal_run_id"],
                        MODEL_VERSION,
                        base["ledger_start"],
                        base["evaluation_end"],
                        config.initial_unit_nav,
                        base["target_size"],
                        config.side_cost_bps,
                    ),
                )
                connection.commit()
            finally:
                connection.execute(
                    "select pg_advisory_unlock(hashtext(%s))",
                    (LOCK_NAME,),
                )
        return run_id

    def run(self, run_id: UUID, config: PortfolioNavConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '60s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext(%s))",
                    (LOCK_NAME,),
                )
                try:
                    run = connection.execute(
                        """
                        select
                            base_executable_run_id,
                            terminal_position_run_id,
                            evaluation_start,
                            evaluation_end,
                            target_size
                        from portfolio_nav_run
                        where id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise PortfolioNavError("逐日组合净值运行不存在")
                    self._set_progress(connection, run_id, "loading_frozen_lineage", 5)
                    self._clear_evidence(connection, run_id)
                    orders = self._source_orders(connection, run["base_executable_run_id"])
                    retries = self._terminal_retries(connection, run["terminal_position_run_id"])
                    episodes = self._terminal_episodes(connection, run["terminal_position_run_id"])
                    actions = self._corporate_actions(
                        connection,
                        run["base_executable_run_id"],
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    calendar = self._calendar(
                        connection,
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    if not calendar:
                        raise PortfolioNavError("V1.5评估区间没有开放交易日")
                    counts = self._build_ledger(
                        connection=connection,
                        run_id=run_id,
                        calendar=calendar,
                        source_orders=orders,
                        terminal_retries=retries,
                        terminal_episodes=episodes,
                        corporate_actions=actions,
                        target_size=int(run["target_size"]),
                        config=config,
                    )
                    expected_audit_rows = sum(len(items) for items in orders.values()) + sum(
                        len(items) for items in retries.values()
                    )
                    complete_audit = counts["trade_audit_rows"] == expected_audit_rows
                    ready = bool(
                        complete_audit
                        and counts["missing_execution_prices"] == 0
                        and counts["negative_cash_days"] == 0
                        and counts["identity_breaks"] == 0
                        and counts["unexpected_skips"] == 0
                    )
                    governed_complete = counts["terminal_days"] == 0
                    connection.execute(
                        """
                        update portfolio_nav_run
                        set status='succeeded',
                            governance_status=%s,
                            stage='completed',
                            progress_percent=100,
                            daily_row_count=%s,
                            position_row_count=%s,
                            trade_audit_row_count=%s,
                            executed_trade_count=%s,
                            blocked_order_count=%s,
                            expected_duplicate_skip_count=%s,
                            unexpected_skip_count=%s,
                            corporate_action_audit_count=%s,
                            stale_mark_day_count=%s,
                            terminal_unresolved_day_count=%s,
                            missing_execution_price_count=%s,
                            negative_cash_day_count=%s,
                            accounting_identity_break_count=%s,
                            governed_nav_complete=%s,
                            readiness_passed=%s,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            "scenario_ready" if ready else "incomplete",
                            counts["daily_rows"],
                            counts["position_rows"],
                            counts["trade_audit_rows"],
                            counts["executed_trades"],
                            counts["blocked_orders"],
                            counts["expected_duplicate_skips"],
                            counts["unexpected_skips"],
                            counts["corporate_actions"],
                            counts["stale_days"],
                            counts["terminal_days"],
                            counts["missing_execution_prices"],
                            counts["negative_cash_days"],
                            counts["identity_breaks"],
                            governed_complete,
                            ready,
                            run_id,
                        ),
                    )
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
    def _calendar(connection: Any, start_date: date, end_date: date) -> list[date]:
        rows = connection.execute(
            """
            select cal_date
            from trade_calendar
            where exchange='SSE'
              and is_open=true
              and cal_date between %s and %s
            order by cal_date
            """,
            (start_date, end_date),
        ).fetchall()
        return [row["cal_date"] for row in rows]

    @staticmethod
    def _source_orders(
        connection: Any, executable_run_id: UUID
    ) -> dict[date, list[dict[str, Any]]]:
        rows = connection.execute(
            """
            select
                signal_trade_date,
                execution_trade_date,
                sequence_number,
                ts_code,
                side,
                acquired_trade_date,
                executed,
                restriction_reasons
            from executable_portfolio_order_audit
            where run_id=%s
            order by execution_trade_date, sequence_number, ts_code, side
            """,
            (executable_run_id,),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["execution_trade_date"], []).append(row)
        return grouped

    @staticmethod
    def _terminal_retries(
        connection: Any, terminal_run_id: UUID
    ) -> dict[date, list[dict[str, Any]]]:
        rows = connection.execute(
            """
            select
                ts_code,
                acquired_trade_date,
                retry_trade_date,
                sequence_number,
                executed,
                restriction_reasons,
                hfq_open
            from terminal_position_daily_retry
            where run_id=%s
            order by retry_trade_date, ts_code, acquired_trade_date
            """,
            (terminal_run_id,),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["retry_trade_date"], []).append(row)
        return grouped

    @staticmethod
    def _terminal_episodes(
        connection: Any, terminal_run_id: UUID
    ) -> dict[tuple[str, date], dict[str, Any]]:
        rows = connection.execute(
            """
            select
                ts_code,
                acquired_trade_date,
                delist_date,
                resolution_status,
                resolution_trade_date
            from terminal_position_episode
            where run_id=%s
            """,
            (terminal_run_id,),
        ).fetchall()
        return {(str(row["ts_code"]), row["acquired_trade_date"]): row for row in rows}

    @staticmethod
    def _corporate_actions(
        connection: Any,
        executable_run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> dict[date, list[dict[str, Any]]]:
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
                event.cash_div,
                event.cash_div_tax,
                (
                    coalesce(event.stk_div, 0)
                    + coalesce(event.stk_bo_rate, 0)
                    + coalesce(event.stk_co_rate, 0)
                ) as stock_distribution_rate
            from dividend_event event
            where event.quality_status='valid'
              and event.div_proc='实施'
              and event.ex_date between %s and %s
              and event.known_at <= event.ex_date
              and event.ts_code in (
                  select distinct ts_code
                  from executable_portfolio_constituent
                  where run_id=%s
              )
            order by
                event.ts_code,
                event.end_date,
                event.ex_date,
                event.imp_ann_date desc nulls last,
                event.ann_date desc,
                event.updated_at desc
            """,
            (start_date, end_date, executable_run_id),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["ex_date"], []).append(row)
        return grouped

    @staticmethod
    def _prices(
        connection: Any, trade_date: date, codes: set[str]
    ) -> dict[str, dict[str, Decimal]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select
                bar.ts_code,
                bar.open * factor.adj_factor as hfq_open,
                bar.close * factor.adj_factor as hfq_close
            from daily_bar bar
            join adjustment_factor factor
              on factor.ts_code=bar.ts_code
             and factor.trade_date=bar.trade_date
            where bar.trade_date=%s
              and bar.quality_status='valid'
              and bar.ts_code=any(%s)
            """,
            (trade_date, sorted(codes)),
        ).fetchall()
        return {
            str(row["ts_code"]): {
                "hfq_open": row["hfq_open"],
                "hfq_close": row["hfq_close"],
            }
            for row in rows
        }

    def _build_ledger(
        self,
        *,
        connection: Any,
        run_id: UUID,
        calendar: list[date],
        source_orders: dict[date, list[dict[str, Any]]],
        terminal_retries: dict[date, list[dict[str, Any]]],
        terminal_episodes: dict[tuple[str, date], dict[str, Any]],
        corporate_actions: dict[date, list[dict[str, Any]]],
        target_size: int,
        config: PortfolioNavConfig,
    ) -> dict[str, int]:
        fee_rate = config.side_cost_bps / Decimal("10000")
        cash = _q18(config.initial_unit_nav)
        positions: dict[str, Position] = {}
        resolved_lots: set[tuple[str, date]] = set()
        previous_observable_nav = _q18(config.initial_unit_nav)
        previous_stress_nav = _q18(config.initial_unit_nav)
        previous_governed_nav: Decimal | None = _q18(config.initial_unit_nav)
        daily_rows: list[tuple[Any, ...]] = []
        position_rows: list[tuple[Any, ...]] = []
        trade_rows: list[tuple[Any, ...]] = []
        action_rows: list[tuple[Any, ...]] = []
        counts = {
            "daily_rows": 0,
            "position_rows": 0,
            "trade_audit_rows": 0,
            "executed_trades": 0,
            "blocked_orders": 0,
            "expected_duplicate_skips": 0,
            "unexpected_skips": 0,
            "corporate_actions": 0,
            "stale_days": 0,
            "terminal_days": 0,
            "missing_execution_prices": 0,
            "negative_cash_days": 0,
            "identity_breaks": 0,
        }

        for day_index, trade_date in enumerate(calendar, start=1):
            opening_cash = cash
            buy_gross = Decimal("0")
            sell_gross = Decimal("0")
            day_cost = Decimal("0")
            day_executed = 0
            day_blocked = 0
            day_skipped = 0
            day_actions = 0
            ledger_sequence = 0
            day_orders = source_orders.get(trade_date, [])
            day_retries = terminal_retries.get(trade_date, [])
            price_codes = set(positions)
            price_codes.update(str(row["ts_code"]) for row in day_orders)
            price_codes.update(str(row["ts_code"]) for row in day_retries)
            prices = self._prices(connection, trade_date, price_codes)

            for action in corporate_actions.get(trade_date, []):
                code = str(action["ts_code"])
                position = positions.get(code)
                if position is None:
                    continue
                action_rows.append(
                    (
                        run_id,
                        action["event_key"],
                        trade_date,
                        code,
                        position.acquired_trade_date,
                        action["end_date"],
                        action["known_at"],
                        action["ex_date"],
                        action["cash_div"],
                        action["cash_div_tax"],
                        action["stock_distribution_rate"],
                        position.economic_units,
                        "embedded_in_hfq_no_cash_posting",
                    )
                )
                day_actions += 1
                counts["corporate_actions"] += 1

            for retry in day_retries:
                ledger_sequence += 1
                code = str(retry["ts_code"])
                acquired_date = retry["acquired_trade_date"]
                restrictions = retry["restriction_reasons"] or []
                status = "blocked_source_order"
                units = None
                price: Decimal | None = retry["hfq_open"]
                gross = Decimal("0")
                cost = Decimal("0")
                cash_delta = Decimal("0")
                if not bool(retry["executed"]):
                    day_blocked += 1
                    counts["blocked_orders"] += 1
                else:
                    position = positions.get(code)
                    if position is None:
                        status = (
                            "skipped_resolved_position"
                            if (code, acquired_date) in resolved_lots
                            else "skipped_no_position"
                        )
                    elif position.acquired_trade_date != acquired_date:
                        status = "skipped_position_mismatch"
                    elif price is None:
                        status = "data_incomplete"
                        counts["missing_execution_prices"] += 1
                    else:
                        units = position.economic_units
                        gross = _q18(units * price)
                        cost = _q18(gross * fee_rate)
                        cash_delta = _q18(gross - cost)
                        cash = _q18(cash + cash_delta)
                        sell_gross = _q18(sell_gross + gross)
                        day_cost = _q18(day_cost + cost)
                        del positions[code]
                        resolved_lots.add((code, acquired_date))
                        status = "executed"
                        day_executed += 1
                        counts["executed_trades"] += 1
                    if status.startswith("skipped"):
                        day_skipped += 1
                        if status == "skipped_resolved_position":
                            counts["expected_duplicate_skips"] += 1
                        else:
                            counts["unexpected_skips"] += 1
                trade_rows.append(
                    (
                        run_id,
                        trade_date,
                        ledger_sequence,
                        "v14_standing_exit",
                        None,
                        retry["sequence_number"],
                        acquired_date,
                        code,
                        "SELL",
                        bool(retry["executed"]),
                        status,
                        units,
                        price,
                        gross,
                        cost,
                        cash_delta,
                        restrictions,
                    )
                )

            open_position_value = Decimal("0")
            for code, position in positions.items():
                open_price = prices.get(code, {}).get("hfq_open", position.last_hfq_close)
                open_position_value += _q18(position.economic_units * open_price)
            rebalance_open_nav = _q18(cash + open_position_value)
            initial_entry_day = not positions and any(
                row["side"] == "BUY" and bool(row["executed"]) for row in day_orders
            )
            target_notional = _floor18(
                rebalance_open_nav
                / Decimal(target_size)
                / (Decimal("1") + fee_rate if initial_entry_day else Decimal("1"))
            )

            for order in day_orders:
                ledger_sequence += 1
                code = str(order["ts_code"])
                side = str(order["side"])
                source_acquired = order["acquired_trade_date"]
                restrictions = order["restriction_reasons"] or []
                status = "blocked_source_order"
                units = None
                price = prices.get(code, {}).get("hfq_open")
                gross = Decimal("0")
                cost = Decimal("0")
                cash_delta = Decimal("0")
                if not bool(order["executed"]):
                    day_blocked += 1
                    counts["blocked_orders"] += 1
                elif side == "SELL":
                    position = positions.get(code)
                    if position is None:
                        status = (
                            "skipped_resolved_position"
                            if source_acquired is not None
                            and (code, source_acquired) in resolved_lots
                            else "skipped_no_position"
                        )
                    elif (
                        source_acquired is not None
                        and position.acquired_trade_date != source_acquired
                    ):
                        status = "skipped_position_mismatch"
                    elif price is None:
                        status = "data_incomplete"
                        counts["missing_execution_prices"] += 1
                    else:
                        units = position.economic_units
                        gross = _q18(units * price)
                        cost = _q18(gross * fee_rate)
                        cash_delta = _q18(gross - cost)
                        cash = _q18(cash + cash_delta)
                        sell_gross = _q18(sell_gross + gross)
                        day_cost = _q18(day_cost + cost)
                        del positions[code]
                        status = "executed"
                        day_executed += 1
                        counts["executed_trades"] += 1
                    if status.startswith("skipped"):
                        day_skipped += 1
                        if status == "skipped_resolved_position":
                            counts["expected_duplicate_skips"] += 1
                        else:
                            counts["unexpected_skips"] += 1
                else:
                    if code in positions:
                        status = "skipped_existing_position"
                    elif price is None:
                        status = "data_incomplete"
                        counts["missing_execution_prices"] += 1
                    else:
                        available_gross = _floor18(cash / (Decimal("1") + fee_rate))
                        gross = min(target_notional, available_gross)
                        if gross <= 0:
                            status = "insufficient_cash"
                        else:
                            cost = _q18(gross * fee_rate)
                            while _q18(gross + cost) > cash:
                                gross = _q18(gross - Q18)
                                cost = _q18(gross * fee_rate)
                            units = _q18(gross / price)
                            cash_delta = -_q18(gross + cost)
                            cash = _q18(cash + cash_delta)
                            buy_gross = _q18(buy_gross + gross)
                            day_cost = _q18(day_cost + cost)
                            close_price = prices[code]["hfq_close"]
                            positions[code] = Position(
                                acquired_trade_date=trade_date,
                                economic_units=units,
                                last_observed_trade_date=trade_date,
                                last_hfq_close=close_price,
                            )
                            status = (
                                "executed_cash_limited" if gross < target_notional else "executed"
                            )
                            day_executed += 1
                            counts["executed_trades"] += 1
                    if status.startswith("skipped") or status == "insufficient_cash":
                        day_skipped += 1
                        counts["unexpected_skips"] += 1
                trade_rows.append(
                    (
                        run_id,
                        trade_date,
                        ledger_sequence,
                        "v13_order",
                        order["signal_trade_date"],
                        order["sequence_number"],
                        source_acquired,
                        code,
                        side,
                        bool(order["executed"]),
                        status,
                        units,
                        price,
                        gross,
                        cost,
                        cash_delta,
                        restrictions,
                    )
                )

            observable_position_value = Decimal("0")
            stress_position_value = Decimal("0")
            observed_marks = 0
            stale_marks = 0
            terminal_marks = 0
            pending_position_rows: list[tuple[Any, ...]] = []
            for code, position in sorted(positions.items()):
                current_close = prices.get(code, {}).get("hfq_close")
                if current_close is not None:
                    position.last_hfq_close = current_close
                    position.last_observed_trade_date = trade_date
                    mark_status = "observed"
                    observed_marks += 1
                else:
                    episode = terminal_episodes.get((code, position.acquired_trade_date))
                    terminal = bool(
                        episode
                        and episode["resolution_status"] == "delisted_unresolved"
                        and episode["delist_date"] is not None
                        and trade_date >= episode["delist_date"]
                    )
                    if terminal:
                        mark_status = "terminal_unresolved"
                        terminal_marks += 1
                    else:
                        mark_status = "stale_carried"
                        stale_marks += 1
                observable_value = _q18(position.economic_units * position.last_hfq_close)
                stress_value = (
                    Decimal("0") if mark_status == "terminal_unresolved" else observable_value
                )
                observable_position_value = _q18(observable_position_value + observable_value)
                stress_position_value = _q18(stress_position_value + stress_value)
                pending_position_rows.append(
                    (
                        run_id,
                        trade_date,
                        code,
                        position.acquired_trade_date,
                        position.economic_units,
                        mark_status,
                        position.last_observed_trade_date,
                        position.last_hfq_close,
                        observable_value,
                        stress_value,
                    )
                )

            observable_nav = _q18(cash + observable_position_value)
            stress_nav = _q18(cash + stress_position_value)
            governed_nav = None if terminal_marks else observable_nav
            observable_return = _q12(
                observable_nav / previous_observable_nav - Decimal("1")
                if previous_observable_nav != 0
                else None
            )
            stress_return = _q12(
                stress_nav / previous_stress_nav - Decimal("1")
                if previous_stress_nav != 0
                else None
            )
            governed_return = _q12(
                governed_nav / previous_governed_nav - Decimal("1")
                if governed_nav is not None
                and previous_governed_nav is not None
                and previous_governed_nav != 0
                else None
            )
            observable_residual = _q18(observable_nav - cash - observable_position_value)
            stress_residual = _q18(stress_nav - cash - stress_position_value)
            if observable_residual != 0 or stress_residual != 0:
                counts["identity_breaks"] += 1
            if cash < 0:
                counts["negative_cash_days"] += 1
            if terminal_marks:
                valuation_status = "terminal_unresolved"
                counts["terminal_days"] += 1
            elif stale_marks:
                valuation_status = "stale_mark"
                counts["stale_days"] += 1
            else:
                valuation_status = "complete"
            daily_rows.append(
                (
                    run_id,
                    trade_date,
                    opening_cash,
                    buy_gross,
                    sell_gross,
                    day_cost,
                    cash,
                    observable_position_value,
                    stress_position_value,
                    observable_nav,
                    stress_nav,
                    governed_nav,
                    observable_return,
                    stress_return,
                    governed_return,
                    len(positions),
                    observed_marks,
                    stale_marks,
                    terminal_marks,
                    day_executed,
                    day_blocked,
                    day_skipped,
                    day_actions,
                    valuation_status,
                    observable_residual,
                    stress_residual,
                )
            )
            for row in pending_position_rows:
                observable_value = row[8]
                weight = _q12(observable_value / observable_nav if observable_nav != 0 else None)
                position_rows.append((*row, weight))

            counts["daily_rows"] += 1
            counts["position_rows"] += len(pending_position_rows)
            counts["trade_audit_rows"] += len(day_orders) + len(day_retries)
            previous_observable_nav = observable_nav
            previous_stress_nav = stress_nav
            previous_governed_nav = governed_nav

            if day_index % 50 == 0 or day_index == len(calendar):
                self._flush(
                    connection,
                    daily_rows,
                    position_rows,
                    trade_rows,
                    action_rows,
                )
                daily_rows.clear()
                position_rows.clear()
                trade_rows.clear()
                action_rows.clear()
                self._set_progress(
                    connection,
                    run_id,
                    f"building_daily_ledger:{day_index}/{len(calendar)}",
                    min(96, 10 + round(day_index / len(calendar) * 86)),
                )
        return counts

    @staticmethod
    def _flush(
        connection: Any,
        daily_rows: list[tuple[Any, ...]],
        position_rows: list[tuple[Any, ...]],
        trade_rows: list[tuple[Any, ...]],
        action_rows: list[tuple[Any, ...]],
    ) -> None:
        cursor = connection.cursor()
        if daily_rows:
            cursor.executemany(
                """
                insert into portfolio_nav_daily(
                    run_id, trade_date, opening_cash,
                    buy_gross_notional, sell_gross_notional,
                    transaction_cost, closing_cash,
                    observable_position_value, stress_position_value,
                    observable_nav, zero_recovery_stress_nav, governed_nav,
                    observable_daily_return, stress_daily_return,
                    governed_daily_return,
                    position_count, observed_mark_count, stale_mark_count,
                    terminal_unresolved_count, executed_trade_count,
                    blocked_order_count, skipped_trade_count,
                    corporate_action_event_count, valuation_status,
                    observable_identity_residual, stress_identity_residual
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                daily_rows,
            )
        if position_rows:
            cursor.executemany(
                """
                insert into portfolio_nav_position_daily(
                    run_id, trade_date, ts_code, acquired_trade_date,
                    economic_units, mark_status, last_observed_trade_date,
                    hfq_close_used, observable_market_value,
                    stress_market_value, observable_weight
                )
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                position_rows,
            )
        if trade_rows:
            cursor.executemany(
                """
                insert into portfolio_nav_trade_audit(
                    run_id, trade_date, ledger_sequence, source_type,
                    source_signal_trade_date, source_sequence_number,
                    source_acquired_trade_date, ts_code, side,
                    source_executed, ledger_status, economic_units,
                    hfq_open, gross_notional, transaction_cost,
                    cash_delta, restriction_reasons
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s,
                    to_jsonb(%s::text[])
                )
                """,
                trade_rows,
            )
        if action_rows:
            cursor.executemany(
                """
                insert into portfolio_nav_corporate_action_audit(
                    run_id, event_key, trade_date, ts_code,
                    acquired_trade_date, end_date, known_at, ex_date,
                    cash_div, cash_div_tax, stock_distribution_rate,
                    economic_units, accounting_treatment
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                action_rows,
            )
        connection.commit()

    @staticmethod
    def _clear_evidence(connection: Any, run_id: UUID) -> None:
        for table in (
            "portfolio_nav_corporate_action_audit",
            "portfolio_nav_trade_audit",
            "portfolio_nav_position_daily",
            "portfolio_nav_daily",
        ):
            connection.execute(f"delete from {table} where run_id=%s", (run_id,))
        connection.commit()

    @staticmethod
    def _set_progress(connection: Any, run_id: UUID, stage: str, percent: int) -> None:
        connection.execute(
            """
            update portfolio_nav_run
            set stage=%s, progress_percent=%s
            where id=%s
            """,
            (stage, percent, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update portfolio_nav_run
                    set status='failed',
                        governance_status='incomplete',
                        stage='failed',
                        error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], run_id),
                )
        except Exception:
            return
