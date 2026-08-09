import json
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-forward-advancement-gate-v1.8.0"
LOCK_NAME = "jiuzhang_forward_advancement_gate_v18"


class ForwardAdvancementError(RuntimeError):
    """Raised when frozen forward advancement cannot be audited safely."""


class ForwardAdvancementService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self) -> UUID:
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise ForwardAdvancementError("已有V1.8前瞻推进门禁正在运行")
            try:
                connection.execute(
                    """
                    update forward_advancement_run
                    set status='failed', governance_status='draft',
                        stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                base = connection.execute(
                    """
                    select
                        broker.id as broker_run_id,
                        broker.evaluation_end as boundary_date,
                        executable.id as executable_run_id,
                        executable.base_model_run_id as linear_run_id,
                        executable.evaluation_start,
                        executable.rebalance_interval_days,
                        executable.smoothing_window_days,
                        executable.minimum_signal_amount_cny
                    from broker_execution_run broker
                    join portfolio_nav_run nav
                      on nav.id=broker.base_nav_run_id
                    join executable_portfolio_model_run executable
                      on executable.id=nav.base_executable_run_id
                    where broker.status='succeeded'
                      and broker.governance_status='scenario_ready'
                      and broker.readiness_passed=true
                    order by broker.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None:
                    raise ForwardAdvancementError("没有可绑定的V1.6 scenario_ready参考账户")
                coverage = connection.execute(
                    """
                    select
                        (select max(trade_date) from daily_bar) as bar_end,
                        (
                            select max(trade_date)
                            from daily_factor_processed
                            where preprocessing_version=
                                'jz-factor-research-v1.0.0'
                        ) as factor_end,
                        (
                            select max(trade_date)
                            from daily_linear_factor_score
                            where calculation_run_id=%s
                        ) as score_end
                    """,
                    (base["linear_run_id"],),
                ).fetchone()
                if coverage is None:
                    raise ForwardAdvancementError("无法读取前瞻数据覆盖")
                coverage_ends = [
                    value
                    for value in (
                        coverage["bar_end"],
                        coverage["factor_end"],
                        coverage["score_end"],
                    )
                    if value is not None
                ]
                if len(coverage_ends) != 3:
                    raise ForwardAdvancementError("行情、因子或冻结评分至少一层没有可用日期")
                requested_end = min(coverage_ends)
                requested_start_row = connection.execute(
                    """
                    select min(cal_date) as requested_start
                    from trade_calendar
                    where exchange='SSE' and is_open=true
                      and cal_date > %s and cal_date <= %s
                    """,
                    (base["boundary_date"], requested_end),
                ).fetchone()
                requested_start = (
                    requested_start_row["requested_start"]
                    if requested_start_row is not None
                    else None
                )
                if requested_start is None:
                    raise ForwardAdvancementError("冻结账户边界之后尚无共同可用交易日")
                tradeability = connection.execute(
                    """
                    select id
                    from tradeability_calculation_run
                    where status='succeeded'
                      and governance_status='ready'
                      and readiness_passed=true
                      and requested_start <= %s
                      and requested_end >= %s
                    order by completed_at desc
                    limit 1
                    """,
                    (requested_start, requested_end),
                ).fetchone()
                connection.execute(
                    """
                    insert into forward_advancement_run(
                        id, base_broker_run_id, base_executable_run_id,
                        base_linear_model_run_id, tradeability_run_id,
                        model_version,
                        status, governance_status, stage, progress_percent,
                        forward_boundary_date, requested_start, requested_end,
                        configuration
                    )
                    values (
                        %s, %s, %s, %s, %s, %s,
                        'running', 'draft', 'prepared', 0,
                        %s, %s, %s,
                        jsonb_build_object(
                            'model_parameter_change', false,
                            'model_retraining', false,
                            'lightgbm_upgrade', false,
                            'frozen_score_reused', true,
                            'rebalance_schedule_continued', true,
                            'rebalance_schedule_anchor', %s,
                            'rebalance_interval_days', %s,
                            'smoothing_window_days', %s,
                            'minimum_signal_amount_cny', %s,
                            'unknown_st_treated_as_non_st', false,
                            'derived_price_limit_allowed', false,
                            'orders_require_full_input_gate', true,
                            'automatic_trading_enabled', false
                        )
                    )
                    """,
                    (
                        run_id,
                        base["broker_run_id"],
                        base["executable_run_id"],
                        base["linear_run_id"],
                        tradeability["id"] if tradeability is not None else None,
                        MODEL_VERSION,
                        base["boundary_date"],
                        requested_start,
                        requested_end,
                        base["evaluation_start"],
                        base["rebalance_interval_days"],
                        base["smoothing_window_days"],
                        base["minimum_signal_amount_cny"],
                    ),
                )
                connection.commit()
            finally:
                connection.execute(
                    "select pg_advisory_unlock(hashtext(%s))",
                    (LOCK_NAME,),
                )
        return run_id

    def run(self, run_id: UUID) -> None:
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
                        select advancement.*, executable.evaluation_start,
                            executable.rebalance_interval_days,
                            executable.minimum_signal_amount_cny
                        from forward_advancement_run advancement
                        join executable_portfolio_model_run executable
                          on executable.id=advancement.base_executable_run_id
                        where advancement.id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise ForwardAdvancementError("V1.8推进运行不存在")
                    connection.execute(
                        """
                        update forward_advancement_run
                        set stage='auditing_point_in_time_inputs',
                            progress_percent=20
                        where id=%s
                        """,
                        (run_id,),
                    )
                    connection.execute(
                        "delete from forward_advancement_daily_gate where run_id=%s",
                        (run_id,),
                    )
                    schedule_rows = connection.execute(
                        """
                        with score_dates as (
                            select distinct trade_date
                            from daily_linear_factor_score
                            where calculation_run_id=%s
                              and trade_date between %s and %s
                        ),
                        numbered as (
                            select trade_date,
                                row_number() over(order by trade_date) as day_number
                            from score_dates
                        )
                        select
                            numbered.trade_date,
                            (
                                select min(calendar.cal_date)
                                from trade_calendar calendar
                                where calendar.exchange='SSE'
                                  and calendar.is_open=true
                                  and calendar.cal_date > numbered.trade_date
                            ) as execution_trade_date
                        from numbered
                        where mod(day_number - 1, %s)=0
                          and numbered.trade_date between %s and %s
                        order by numbered.trade_date
                        """,
                        (
                            run["base_linear_model_run_id"],
                            run["evaluation_start"],
                            run["requested_end"],
                            run["rebalance_interval_days"],
                            run["requested_start"],
                            run["requested_end"],
                        ),
                    ).fetchall()
                    schedule = {
                        row["trade_date"]: row["execution_trade_date"] for row in schedule_rows
                    }
                    rows = connection.execute(
                        """
                        with dates as (
                            select cal_date as trade_date
                            from trade_calendar
                            where exchange='SSE' and is_open=true
                              and cal_date between %s and %s
                        )
                        select
                            dates.trade_date,
                            exists(
                                select 1 from daily_bar bar
                                where bar.trade_date=dates.trade_date
                            ) as daily_bar_ready,
                            exists(
                                select 1 from daily_factor_processed factor
                                where factor.trade_date=dates.trade_date
                                  and factor.preprocessing_version=
                                    'jz-factor-research-v1.0.0'
                            ) as factor_ready,
                            exists(
                                select 1 from daily_linear_factor_score score
                                where score.trade_date=dates.trade_date
                                  and score.calculation_run_id=%s
                            ) as frozen_score_ready,
                            (
                                exists(
                                    select 1 from data_batch batch
                                    where batch.dataset='price_limit'
                                      and batch.status='succeeded'
                                      and batch.requested_start=dates.trade_date
                                      and batch.requested_end=dates.trade_date
                                )
                                and exists(
                                    select 1 from daily_price_limit price_limit
                                    where price_limit.trade_date=dates.trade_date
                                )
                            ) as price_limit_ready,
                            exists(
                                select 1 from data_batch batch
                                where batch.dataset='st_status'
                                  and batch.status='succeeded'
                                  and batch.requested_start=dates.trade_date
                                  and batch.requested_end=dates.trade_date
                            ) as st_status_ready,
                            (
                                %s::uuid is not null
                                and exists(
                                    select 1
                                    from daily_tradeability_snapshot snapshot
                                    where snapshot.calculation_run_id=%s
                                      and snapshot.trade_date=dates.trade_date
                                )
                                and not exists(
                                    select 1
                                    from daily_tradeability_snapshot snapshot
                                    where snapshot.calculation_run_id=%s
                                      and snapshot.trade_date=dates.trade_date
                                      and (
                                          not snapshot.st_status_known
                                          or not snapshot.price_limit_known
                                      )
                                )
                            ) as tradeability_snapshot_ready,
                            (
                                select count(*)::integer
                                from daily_linear_factor_score score
                                join daily_bar bar
                                  on bar.ts_code=score.ts_code
                                 and bar.trade_date=score.trade_date
                                where score.calculation_run_id=%s
                                  and score.trade_date=dates.trade_date
                                  and bar.amount >= %s
                            ) as signal_security_count
                        from dates
                        order by dates.trade_date
                        """,
                        (
                            run["requested_start"],
                            run["requested_end"],
                            run["base_linear_model_run_id"],
                            run["tradeability_run_id"],
                            run["tradeability_run_id"],
                            run["tradeability_run_id"],
                            run["base_linear_model_run_id"],
                            run["minimum_signal_amount_cny"],
                        ),
                    ).fetchall()
                    insert_rows: list[tuple[Any, ...]] = []
                    ready_count = 0
                    actual_ready_end = run["forward_boundary_date"]
                    contiguous = True
                    ready_signals = 0
                    for row in rows:
                        tradeability_ready = bool(
                            row["daily_bar_ready"]
                            and row["price_limit_ready"]
                            and row["st_status_ready"]
                            and row["tradeability_snapshot_ready"]
                        )
                        full_ready = bool(
                            tradeability_ready and row["factor_ready"] and row["frozen_score_ready"]
                        )
                        if full_ready:
                            ready_count += 1
                        else:
                            contiguous = False
                        if contiguous:
                            actual_ready_end = row["trade_date"]
                        is_signal = row["trade_date"] in schedule
                        if is_signal and full_ready:
                            ready_signals += 1
                        reasons: list[str] = []
                        for ready, reason in (
                            (row["daily_bar_ready"], "daily_bar_missing"),
                            (row["factor_ready"], "factor_missing"),
                            (row["frozen_score_ready"], "frozen_score_missing"),
                            (row["price_limit_ready"], "price_limit_unknown"),
                            (row["st_status_ready"], "st_status_unknown"),
                            (
                                row["tradeability_snapshot_ready"],
                                "tradeability_snapshot_missing",
                            ),
                        ):
                            if not ready:
                                reasons.append(reason)
                        insert_rows.append(
                            (
                                run_id,
                                row["trade_date"],
                                row["daily_bar_ready"],
                                row["factor_ready"],
                                row["frozen_score_ready"],
                                row["price_limit_ready"],
                                row["st_status_ready"],
                                row["tradeability_snapshot_ready"],
                                tradeability_ready,
                                full_ready,
                                is_signal,
                                schedule.get(row["trade_date"]),
                                row["signal_security_count"],
                                json.dumps(reasons, ensure_ascii=False),
                            )
                        )
                    cursor = connection.cursor()
                    cursor.executemany(
                        """
                        insert into forward_advancement_daily_gate(
                            run_id, trade_date, daily_bar_ready, factor_ready,
                            frozen_score_ready, price_limit_ready,
                            st_status_ready, tradeability_snapshot_ready,
                            tradeability_ready,
                            full_input_ready, is_rebalance_signal,
                            execution_trade_date, signal_security_count,
                            blocking_reasons
                        )
                        values (
                            %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s::jsonb
                        )
                        """,
                        insert_rows,
                    )
                    open_count = len(rows)
                    blocked_count = open_count - ready_count
                    readiness = bool(open_count and blocked_count == 0)
                    governance = "input_ready" if readiness else "incomplete"
                    stage = "input_gate_passed" if readiness else "blocked_by_point_in_time_inputs"
                    connection.execute(
                        """
                        update forward_advancement_run
                        set status='succeeded', governance_status=%s,
                            stage=%s, progress_percent=100,
                            actual_ready_end=%s,
                            open_trade_day_count=%s,
                            ready_trade_day_count=%s,
                            blocked_trade_day_count=%s,
                            rebalance_signal_count=%s,
                            ready_rebalance_signal_count=%s,
                            readiness_passed=%s,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            governance,
                            stage,
                            actual_ready_end,
                            open_count,
                            ready_count,
                            blocked_count,
                            len(schedule),
                            ready_signals,
                            readiness,
                            run_id,
                        ),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext(%s))",
                        (LOCK_NAME,),
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def latest_overview(self) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select *
                from forward_advancement_run
                order by started_at desc
                limit 1
                """
            ).fetchone()
            if run is None:
                return None
            layer = connection.execute(
                """
                select
                    count(*) filter(where daily_bar_ready)::integer
                        as daily_bar_ready_days,
                    count(*) filter(where factor_ready)::integer
                        as factor_ready_days,
                    count(*) filter(where frozen_score_ready)::integer
                        as frozen_score_ready_days,
                    count(*) filter(where price_limit_ready)::integer
                        as price_limit_ready_days,
                    count(*) filter(where st_status_ready)::integer
                        as st_status_ready_days,
                    count(*) filter(where tradeability_ready)::integer
                        as tradeability_ready_days
                from forward_advancement_daily_gate
                where run_id=%s
                """,
                (run["id"],),
            ).fetchone()
            signals = connection.execute(
                """
                select trade_date, execution_trade_date, full_input_ready,
                    signal_security_count, blocking_reasons
                from forward_advancement_daily_gate
                where run_id=%s and is_rebalance_signal=true
                order by trade_date
                """,
                (run["id"],),
            ).fetchall()
            shadow = connection.execute(
                """
                select
                    id, status, governance_status, signal_count,
                    constituent_row_count, order_row_count,
                    executed_buy_count, executed_sell_count,
                    blocked_buy_count, blocked_sell_count,
                    missing_snapshot_count, illegal_execution_count,
                    readiness_passed
                from forward_shadow_run
                where advancement_run_id=%s
                order by started_at desc
                limit 1
                """,
                (run["id"],),
            ).fetchone()
            account = None
            if shadow is not None:
                account = connection.execute(
                    """
                    select
                        broker.id, broker.parent_broker_run_id,
                        broker.forward_shadow_run_id, broker.status,
                        broker.governance_status, broker.evaluation_start,
                        broker.evaluation_end, broker.daily_row_count,
                        broker.source_audit_row_count,
                        broker.executed_order_count,
                        broker.blocked_source_count,
                        broker.corporate_action_count,
                        broker.missing_market_data_count,
                        broker.negative_cash_day_count,
                        broker.lot_violation_count,
                        broker.participation_violation_count,
                        broker.stamp_duty_violation_count,
                        broker.accounting_identity_break_count,
                        broker.terminal_unresolved_day_count,
                        broker.governed_nav_complete,
                        broker.readiness_passed,
                        final.closing_cash,
                        final.observable_nav,
                        final.zero_recovery_stress_nav,
                        final.governed_nav,
                        final.position_count
                    from broker_execution_run broker
                    left join lateral (
                        select daily.*
                        from broker_execution_daily daily
                        where daily.run_id=broker.id
                        order by daily.trade_date desc
                        limit 1
                    ) final on true
                    where broker.forward_shadow_run_id=%s
                    order by broker.started_at desc
                    limit 1
                    """,
                    (shadow["id"],),
                ).fetchone()
            return {
                **dict(run),
                **(dict(layer) if layer is not None else {}),
                "rebalance_signals": [dict(item) for item in signals],
                "shadow": dict(shadow) if shadow is not None else None,
                "account": dict(account) if account is not None else None,
            }

    def daily_gates(self, run_id: UUID, limit: int = 60) -> list[dict[str, Any]]:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            rows = connection.execute(
                """
                select *
                from forward_advancement_daily_gate
                where run_id=%s
                order by trade_date
                limit %s
                """,
                (run_id, limit),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = connection.execute(
                "select * from forward_advancement_run where id=%s",
                (run_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update forward_advancement_run
                    set status='failed', governance_status='draft',
                        stage='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], run_id),
                )
                connection.commit()
        except Exception:
            return
