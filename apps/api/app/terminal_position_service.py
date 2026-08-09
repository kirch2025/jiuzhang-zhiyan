from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .tradeability_rules import evaluate_order

MODEL_VERSION = "jz-terminal-position-v1.4.0"
LOCK_NAME = "jiuzhang_terminal_position_v14"


class TerminalPositionError(RuntimeError):
    """Raised when terminal-position evidence cannot be built safely."""


@dataclass(frozen=True)
class TerminalPositionConfig:
    require_complete_snapshots: bool = True
    zero_recovery_return: Decimal = Decimal("-1")

    def validate(self) -> None:
        if self.zero_recovery_return != Decimal("-1"):
            raise TerminalPositionError("V1.4零回收压力情景固定为-100%")


class TerminalPositionService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: TerminalPositionConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise TerminalPositionError("已有终端持仓处置计算正在运行")
            try:
                connection.execute(
                    """
                    update terminal_position_resolution_run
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
                        executable.id,
                        executable.tradeability_run_id,
                        executable.evaluation_start,
                        executable.evaluation_end
                    from executable_portfolio_model_run executable
                    join tradeability_calculation_run tradeability
                      on tradeability.id=executable.tradeability_run_id
                    where executable.status='succeeded'
                      and tradeability.status='succeeded'
                      and tradeability.governance_status='ready'
                      and tradeability.readiness_passed=true
                    order by executable.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None:
                    raise TerminalPositionError("没有绑定ready可交易性运行的成功V1.3运行")
                connection.execute(
                    """
                    insert into terminal_position_resolution_run(
                        id, base_executable_run_id, tradeability_run_id,
                        model_version, status, governance_status,
                        stage, progress_percent,
                        evaluation_start, evaluation_end, configuration
                    )
                    values (
                        %s, %s, %s, %s,
                        'running', 'draft', 'prepared', 0,
                        %s, %s,
                        jsonb_build_object(
                            'model_parameter_change', false,
                            'lightgbm_upgrade', false,
                            'standing_sell_retry', 'every_open_trade_day',
                            'resolution_rule', 'first_sellable_open',
                            'execution_price', 'raw_open_times_adj_factor',
                            'unresolved_point_return_forbidden', true,
                            'zero_recovery_scenario', -1,
                            'last_observable_mark_is_not_executable', true,
                            'dividend_double_count_forbidden', true
                        )
                    )
                    """,
                    (
                        run_id,
                        base["id"],
                        base["tradeability_run_id"],
                        MODEL_VERSION,
                        base["evaluation_start"],
                        base["evaluation_end"],
                    ),
                )
                connection.commit()
            finally:
                connection.execute(
                    "select pg_advisory_unlock(hashtext(%s))",
                    (LOCK_NAME,),
                )
        return run_id

    def run(self, run_id: UUID, config: TerminalPositionConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '60s'")
                connection.execute("select pg_advisory_lock(hashtext(%s))", (LOCK_NAME,))
                try:
                    try:
                        run = connection.execute(
                            """
                            select
                                base_executable_run_id,
                                tradeability_run_id,
                                evaluation_start,
                                evaluation_end
                            from terminal_position_resolution_run
                            where id=%s
                            """,
                            (run_id,),
                        ).fetchone()
                        if run is None:
                            raise TerminalPositionError("终端持仓处置运行不存在")
                        self._set_progress(connection, run_id, "discovering_blocked_episodes", 10)
                        seeds = self._episode_seeds(connection, run["base_executable_run_id"])
                        if not seeds:
                            raise TerminalPositionError("V1.3没有需要处置的卖出阻塞事件")
                        counts = self._evaluate_episodes(
                            connection,
                            run_id,
                            run["tradeability_run_id"],
                            run["evaluation_end"],
                            seeds,
                            config,
                        )
                        ready = bool(
                            counts["episodes"] > 0
                            and counts["data_incomplete"] == 0
                            and counts["missing_snapshots"] == 0
                            and counts["illegal_executions"] == 0
                        )
                        connection.execute(
                            """
                            update terminal_position_resolution_run
                            set status='succeeded',
                                governance_status=%s,
                                stage='completed',
                                progress_percent=100,
                                episode_count=%s,
                                retry_row_count=%s,
                                resolved_market_exit_count=%s,
                                delisted_unresolved_count=%s,
                                right_censored_count=%s,
                                data_incomplete_count=%s,
                                missing_snapshot_count=%s,
                                illegal_execution_count=%s,
                                readiness_passed=%s,
                                completed_at=clock_timestamp()
                            where id=%s
                            """,
                            (
                                "ready" if ready else "incomplete",
                                counts["episodes"],
                                counts["retries"],
                                counts["resolved"],
                                counts["delisted_unresolved"],
                                counts["right_censored"],
                                counts["data_incomplete"],
                                counts["missing_snapshots"],
                                counts["illegal_executions"],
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

    def _episode_seeds(
        self,
        connection: Any,
        base_run_id: UUID,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            with blocked as (
                select
                    audit.*,
                    row_number() over (
                        partition by audit.ts_code,
                            audit.acquired_trade_date
                        order by audit.execution_trade_date,
                            audit.sequence_number
                    ) as occurrence_number,
                    count(*) over (
                        partition by audit.ts_code,
                            audit.acquired_trade_date
                    )::integer as source_order_count
                from executable_portfolio_order_audit audit
                where audit.run_id=%s
                  and audit.side='SELL'
                  and not audit.executed
                  and audit.acquired_trade_date is not null
            )
            select
                blocked.ts_code,
                blocked.acquired_trade_date,
                blocked.execution_trade_date as first_blocked_trade_date,
                blocked.restriction_reasons as first_blocked_reasons,
                blocked.source_order_count,
                master.delist_date
            from blocked
            join security_master master on master.ts_code=blocked.ts_code
            where blocked.occurrence_number=1
            order by blocked.execution_trade_date, blocked.ts_code
            """,
            (base_run_id,),
        ).fetchall()
        return cast(list[dict[str, Any]], rows)

    def _retry_rows(
        self,
        connection: Any,
        tradeability_run_id: UUID,
        code: str,
        acquired_trade_date: date,
        first_blocked_trade_date: date,
        retry_end_date: date,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select
                calendar.cal_date as retry_trade_date,
                snapshot.ts_code is not null as snapshot_found,
                coalesce(snapshot.can_sell_at_open, false)
                    as can_sell_at_open,
                coalesce(snapshot.restriction_reasons, '[]'::jsonb)
                    as restriction_reasons,
                bar.open as raw_open,
                factor.adj_factor as adjustment_factor
            from trade_calendar calendar
            left join daily_tradeability_snapshot snapshot
              on snapshot.calculation_run_id=%s
             and snapshot.ts_code=%s
             and snapshot.trade_date=calendar.cal_date
            left join daily_bar bar
              on bar.ts_code=%s and bar.trade_date=calendar.cal_date
            left join adjustment_factor factor
              on factor.ts_code=%s and factor.trade_date=calendar.cal_date
            where calendar.exchange='SSE'
              and calendar.is_open=true
              and calendar.cal_date > %s
              and calendar.cal_date <= %s
            order by calendar.cal_date
            """,
            (
                tradeability_run_id,
                code,
                code,
                code,
                first_blocked_trade_date,
                retry_end_date,
            ),
        ).fetchall()
        return cast(list[dict[str, Any]], rows)

    def _acquisition_price(
        self,
        connection: Any,
        code: str,
        acquired_trade_date: date,
    ) -> Decimal | None:
        row = connection.execute(
            """
            select (bar.open * factor.adj_factor)::numeric(30, 10)
                as acquisition_hfq_open
            from daily_bar bar
            join adjustment_factor factor
              on factor.ts_code=bar.ts_code
             and factor.trade_date=bar.trade_date
            where bar.ts_code=%s and bar.trade_date=%s
            """,
            (code, acquired_trade_date),
        ).fetchone()
        return row["acquisition_hfq_open"] if row else None

    def _last_observable_mark(
        self,
        connection: Any,
        code: str,
        acquired_trade_date: date,
        retry_end_date: date,
    ) -> tuple[date | None, Decimal | None]:
        row = connection.execute(
            """
            select
                bar.trade_date,
                (bar.close * factor.adj_factor)::numeric(30, 10)
                    as hfq_close
            from daily_bar bar
            join adjustment_factor factor
              on factor.ts_code=bar.ts_code
             and factor.trade_date=bar.trade_date
            where bar.ts_code=%s
              and bar.trade_date between %s and %s
            order by bar.trade_date desc
            limit 1
            """,
            (code, acquired_trade_date, retry_end_date),
        ).fetchone()
        if row is None:
            return None, None
        return row["trade_date"], row["hfq_close"]

    def _evaluate_episodes(
        self,
        connection: Any,
        run_id: UUID,
        tradeability_run_id: UUID,
        evaluation_end: date,
        seeds: list[dict[str, Any]],
        config: TerminalPositionConfig,
    ) -> dict[str, int]:
        connection.execute(
            "delete from terminal_position_daily_retry where run_id=%s",
            (run_id,),
        )
        connection.execute(
            "delete from terminal_position_episode where run_id=%s",
            (run_id,),
        )
        connection.commit()

        episode_rows: list[tuple[Any, ...]] = []
        retry_rows: list[tuple[Any, ...]] = []
        counts = {
            "episodes": len(seeds),
            "retries": 0,
            "resolved": 0,
            "delisted_unresolved": 0,
            "right_censored": 0,
            "data_incomplete": 0,
            "missing_snapshots": 0,
            "illegal_executions": 0,
        }

        for index, seed in enumerate(seeds, start=1):
            code = str(seed["ts_code"])
            acquired_date = seed["acquired_trade_date"]
            first_blocked_date = seed["first_blocked_trade_date"]
            delist_date = seed["delist_date"]
            retry_end = min(
                evaluation_end,
                delist_date if delist_date is not None else evaluation_end,
            )
            acquisition_price = self._acquisition_price(connection, code, acquired_date)
            daily_rows = self._retry_rows(
                connection,
                tradeability_run_id,
                code,
                acquired_date,
                first_blocked_date,
                retry_end,
            )
            resolution_date: date | None = None
            resolution_price: Decimal | None = None
            resolution_reasons: list[str] = []
            data_incomplete = acquisition_price is None
            terminal_retries: list[tuple[Any, ...]] = []

            for sequence, daily in enumerate(daily_rows, start=1):
                snapshot_found = bool(daily["snapshot_found"])
                snapshot = {
                    "can_buy_at_open": False,
                    "can_sell_at_open": daily["can_sell_at_open"],
                    "restriction_reasons": daily["restriction_reasons"],
                }
                if snapshot_found:
                    allowed, reasons = evaluate_order(
                        snapshot,
                        side="SELL",
                        trade_date=daily["retry_trade_date"],
                        acquired_trade_date=acquired_date,
                    )
                else:
                    allowed = False
                    reasons = ["tradeability_snapshot_missing"]
                    counts["missing_snapshots"] += 1
                raw_open = daily["raw_open"]
                adjustment_factor = daily["adjustment_factor"]
                hfq_open = (
                    raw_open * adjustment_factor
                    if raw_open is not None and adjustment_factor is not None
                    else None
                )
                executed = allowed
                if allowed and hfq_open is None:
                    reasons = list(dict.fromkeys([*reasons, "exit_price_missing"]))
                    data_incomplete = True
                terminal_retries.append(
                    (
                        run_id,
                        code,
                        acquired_date,
                        daily["retry_trade_date"],
                        sequence,
                        snapshot_found,
                        bool(daily["can_sell_at_open"]),
                        acquired_date < daily["retry_trade_date"],
                        allowed,
                        executed,
                        reasons,
                        raw_open,
                        adjustment_factor,
                        hfq_open,
                    )
                )
                if executed:
                    resolution_date = daily["retry_trade_date"]
                    resolution_price = hfq_open
                    resolution_reasons = reasons
                    break

            retry_rows.extend(terminal_retries)
            counts["retries"] += len(terminal_retries)
            mark_end = resolution_date or retry_end
            last_date, last_mark = self._last_observable_mark(
                connection, code, acquired_date, mark_end
            )
            realized_return: Decimal | None = None
            zero_recovery_return: Decimal | None = None
            last_mark_return: Decimal | None = None

            if acquisition_price is not None and resolution_price is not None:
                realized_return = resolution_price / acquisition_price - Decimal("1")
            if acquisition_price is not None and last_mark is not None:
                last_mark_return = last_mark / acquisition_price - Decimal("1")

            if data_incomplete or (resolution_date is not None and resolution_price is None):
                status = "data_incomplete"
                evaluation_available_date = resolution_date or retry_end
                counts["data_incomplete"] += 1
            elif resolution_date is not None:
                status = "resolved_market_exit"
                evaluation_available_date = resolution_date
                counts["resolved"] += 1
            elif delist_date is not None and delist_date <= evaluation_end:
                status = "delisted_unresolved"
                evaluation_available_date = delist_date
                zero_recovery_return = config.zero_recovery_return
                counts["delisted_unresolved"] += 1
            else:
                status = "right_censored"
                evaluation_available_date = evaluation_end
                zero_recovery_return = config.zero_recovery_return
                counts["right_censored"] += 1

            episode_rows.append(
                (
                    run_id,
                    code,
                    acquired_date,
                    first_blocked_date,
                    seed["first_blocked_reasons"],
                    seed["source_order_count"],
                    delist_date,
                    retry_end,
                    status,
                    resolution_date,
                    resolution_reasons,
                    acquisition_price,
                    resolution_price,
                    last_date,
                    last_mark,
                    realized_return,
                    zero_recovery_return,
                    last_mark_return,
                    evaluation_available_date,
                )
            )
            if index % 5 == 0 or index == len(seeds):
                self._set_progress(
                    connection,
                    run_id,
                    f"evaluating_terminal_episodes:{index}/{len(seeds)}",
                    min(90, 10 + round(index / len(seeds) * 80)),
                )

        cursor = connection.cursor()
        cursor.executemany(
            """
            insert into terminal_position_episode(
                run_id, ts_code, acquired_trade_date,
                first_blocked_trade_date, first_blocked_reasons,
                source_order_count, delist_date, retry_end_date,
                resolution_status, resolution_trade_date,
                resolution_reasons, acquisition_hfq_open,
                resolution_hfq_open, last_observable_trade_date,
                last_observable_hfq_close, realized_return,
                zero_recovery_return, last_observable_mark_return,
                evaluation_available_date
            )
            values (
                %s, %s, %s, %s, to_jsonb(%s::text[]),
                %s, %s, %s, %s, %s, to_jsonb(%s::text[]),
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            episode_rows,
        )
        cursor.executemany(
            """
            insert into terminal_position_daily_retry(
                run_id, ts_code, acquired_trade_date,
                retry_trade_date, sequence_number,
                snapshot_found, can_sell_at_open,
                t_plus_one_satisfied, direction_allowed,
                executed, restriction_reasons,
                raw_open, adjustment_factor, hfq_open
            )
            values (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, to_jsonb(%s::text[]),
                %s, %s, %s
            )
            """,
            retry_rows,
        )
        connection.commit()
        return counts

    def _set_progress(
        self,
        connection: Any,
        run_id: UUID,
        stage: str,
        progress: int,
    ) -> None:
        connection.execute(
            """
            update terminal_position_resolution_run
            set stage=%s, progress_percent=%s
            where id=%s
            """,
            (stage, progress, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update terminal_position_resolution_run
                    set status='failed',
                        governance_status='draft',
                        stage='failed',
                        error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:500]}", run_id),
                )
                connection.commit()
        except Exception:
            return
