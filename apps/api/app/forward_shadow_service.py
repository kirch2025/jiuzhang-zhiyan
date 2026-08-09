import json
from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .tradeability_rules import evaluate_order

MODEL_VERSION = "jz-forward-shadow-orders-v1.8.0"
LOCK_NAME = "jiuzhang_forward_shadow_orders_v18"


class ForwardShadowError(RuntimeError):
    """Raised when frozen shadow orders cannot be continued safely."""


class ForwardShadowService:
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
                raise ForwardShadowError("已有V1.8影子订单续接正在运行")
            try:
                connection.execute(
                    """
                    update forward_shadow_run
                    set status='failed', governance_status='draft',
                        stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                base = connection.execute(
                    """
                    select advancement.*
                    from forward_advancement_run advancement
                    join tradeability_calculation_run tradeability
                      on tradeability.id=advancement.tradeability_run_id
                    where advancement.status='succeeded'
                      and advancement.governance_status='input_ready'
                      and advancement.readiness_passed=true
                      and tradeability.status='succeeded'
                      and tradeability.governance_status='ready'
                      and tradeability.readiness_passed=true
                    order by advancement.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None:
                    raise ForwardShadowError("V1.8全输入门禁尚未达到input_ready")
                connection.execute(
                    """
                    insert into forward_shadow_run(
                        id, advancement_run_id, base_executable_run_id,
                        tradeability_run_id, model_version,
                        status, governance_status, stage, progress_percent,
                        boundary_date, shadow_end, configuration
                    )
                    values (
                        %s, %s, %s, %s, %s,
                        'running', 'draft', 'prepared', 0,
                        %s, %s,
                        jsonb_build_object(
                            'model_parameter_change', false,
                            'model_retraining', false,
                            'lightgbm_upgrade', false,
                            'smoothing_window_days', 5,
                            'target_size', 100,
                            'max_active_replacements', 20,
                            'rebalance_interval_days', 10,
                            'historical_return_required', false,
                            'shadow_extension_only', true,
                            'live_forward_claim', false,
                            'automatic_trading_enabled', false
                        )
                    )
                    """,
                    (
                        run_id,
                        base["id"],
                        base["base_executable_run_id"],
                        base["tradeability_run_id"],
                        MODEL_VERSION,
                        base["forward_boundary_date"],
                        base["requested_end"],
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
                        select shadow.*, executable.base_model_run_id,
                            executable.smoothing_window_days,
                            executable.target_size,
                            executable.max_active_replacements,
                            executable.minimum_signal_amount_cny
                        from forward_shadow_run shadow
                        join executable_portfolio_model_run executable
                          on executable.id=shadow.base_executable_run_id
                        where shadow.id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise ForwardShadowError("V1.8影子订单运行不存在")
                    signals = connection.execute(
                        """
                        select trade_date, execution_trade_date
                        from forward_advancement_daily_gate
                        where run_id=%s
                          and is_rebalance_signal=true
                          and full_input_ready=true
                        order by trade_date
                        """,
                        (run["advancement_run_id"],),
                    ).fetchall()
                    if not signals:
                        connection.execute(
                            """
                            update forward_shadow_run
                            set status='succeeded',
                                governance_status='shadow_ready',
                                stage='no_rebalance_signal',
                                progress_percent=100,
                                signal_count=0,
                                constituent_row_count=0,
                                order_row_count=0,
                                executed_buy_count=0,
                                executed_sell_count=0,
                                blocked_buy_count=0,
                                blocked_sell_count=0,
                                missing_snapshot_count=0,
                                illegal_execution_count=0,
                                readiness_passed=true,
                                completed_at=clock_timestamp()
                            where id=%s
                            """,
                            (run_id,),
                        )
                        connection.commit()
                        return
                    last_signal = connection.execute(
                        """
                        select max(signal_trade_date) as signal_date
                        from executable_portfolio_constituent
                        where run_id=%s and signal_trade_date <= %s
                        """,
                        (
                            run["base_executable_run_id"],
                            run["boundary_date"],
                        ),
                    ).fetchone()
                    if last_signal is None or last_signal["signal_date"] is None:
                        raise ForwardShadowError("无法读取冻结组合边界持仓")
                    holding_rows = connection.execute(
                        """
                        select ts_code, acquired_trade_date
                        from executable_portfolio_constituent
                        where run_id=%s and signal_trade_date=%s
                        order by ts_code
                        """,
                        (
                            run["base_executable_run_id"],
                            last_signal["signal_date"],
                        ),
                    ).fetchall()
                    holdings = {
                        str(row["ts_code"]): row["acquired_trade_date"] for row in holding_rows
                    }
                    if len(holdings) != int(run["target_size"]):
                        raise ForwardShadowError("冻结组合边界持仓数量不等于目标100只")
                    for table in (
                        "forward_shadow_order_audit",
                        "forward_shadow_constituent",
                        "forward_shadow_rebalance",
                    ):
                        connection.execute(
                            f"delete from {table} where run_id=%s",
                            (run_id,),
                        )
                    counts = {
                        "constituents": 0,
                        "orders": 0,
                        "buys": 0,
                        "sells": 0,
                        "blocked_buys": 0,
                        "blocked_sells": 0,
                        "missing": 0,
                        "illegal": 0,
                    }
                    for signal in signals:
                        period = self._advance_signal(
                            connection=connection,
                            run_id=run_id,
                            base_model_run_id=run["base_model_run_id"],
                            tradeability_run_id=run["tradeability_run_id"],
                            signal_date=signal["trade_date"],
                            execution_date=signal["execution_trade_date"],
                            holdings=holdings,
                            smoothing_window=int(run["smoothing_window_days"]),
                            target_size=int(run["target_size"]),
                            max_replacements=int(run["max_active_replacements"]),
                            minimum_amount=run["minimum_signal_amount_cny"],
                        )
                        holdings = period.pop("holdings")
                        for key in counts:
                            counts[key] += int(period[key])
                    ready = bool(
                        counts["missing"] == 0
                        and counts["illegal"] == 0
                        and len(holdings) == int(run["target_size"])
                    )
                    connection.execute(
                        """
                        update forward_shadow_run
                        set status='succeeded', governance_status=%s,
                            stage='completed', progress_percent=100,
                            signal_count=%s, constituent_row_count=%s,
                            order_row_count=%s, executed_buy_count=%s,
                            executed_sell_count=%s, blocked_buy_count=%s,
                            blocked_sell_count=%s, missing_snapshot_count=%s,
                            illegal_execution_count=%s, readiness_passed=%s,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            "shadow_ready" if ready else "incomplete",
                            len(signals),
                            counts["constituents"],
                            counts["orders"],
                            counts["buys"],
                            counts["sells"],
                            counts["blocked_buys"],
                            counts["blocked_sells"],
                            counts["missing"],
                            counts["illegal"],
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
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    def _advance_signal(
        self,
        *,
        connection: Any,
        run_id: UUID,
        base_model_run_id: UUID,
        tradeability_run_id: UUID,
        signal_date: date,
        execution_date: date,
        holdings: dict[str, date],
        smoothing_window: int,
        target_size: int,
        max_replacements: int,
        minimum_amount: Any,
    ) -> dict[str, Any]:
        candidates = self._candidates(
            connection,
            base_model_run_id,
            tradeability_run_id,
            signal_date,
            execution_date,
            smoothing_window,
            minimum_amount,
        )
        if len(candidates) < target_size:
            raise ForwardShadowError(f"{signal_date.isoformat()}满足时点约束的候选证券不足100只")
        by_code = {str(item["ts_code"]): item for item in candidates}
        previous_codes = set(holdings)
        forced_codes = previous_codes - set(by_code)
        eligible_previous = sorted(
            (by_code[code] for code in previous_codes if code in by_code),
            key=lambda item: int(item["smoothed_rank"]),
        )
        replacement_count = max(max_replacements, len(forced_codes))
        retained_target = max(0, target_size - replacement_count)
        retained = eligible_previous[:retained_target]
        retained_codes = {str(item["ts_code"]) for item in retained}
        desired = list(retained)
        for item in candidates:
            if len(desired) >= target_size:
                break
            if str(item["ts_code"]) not in retained_codes:
                desired.append(item)
        desired_codes = {str(item["ts_code"]) for item in desired}
        sell_intents = previous_codes - desired_codes
        actual = dict(holdings)
        sequence = 0
        order_rows: list[tuple[Any, ...]] = []
        executed_sells = 0
        blocked_sells = 0
        executed_buys = 0
        blocked_buys = 0
        missing = 0
        illegal = 0
        reasons_by_code: dict[str, str] = {}

        execution_snapshots = self._snapshots(
            connection,
            tradeability_run_id,
            execution_date,
            previous_codes | desired_codes,
        )
        for code in sorted(sell_intents):
            sequence += 1
            snapshot = execution_snapshots.get(code)
            found = snapshot is not None
            if snapshot is None:
                allowed, reasons = False, ["tradeability_snapshot_missing"]
                missing += 1
            else:
                allowed, reasons = evaluate_order(
                    snapshot,
                    side="SELL",
                    trade_date=execution_date,
                    acquired_trade_date=holdings[code],
                )
            executed = allowed
            if executed:
                del actual[code]
                executed_sells += 1
            else:
                blocked_sells += 1
                reasons_by_code[code] = (
                    "forced_exit_blocked" if code in forced_codes else "active_exit_blocked"
                )
            if executed and not allowed:
                illegal += 1
            order_rows.append(
                (
                    run_id,
                    signal_date,
                    execution_date,
                    sequence,
                    code,
                    "SELL",
                    "forced_exit" if code in forced_codes else "active_exit",
                    holdings[code],
                    found,
                    allowed,
                    executed,
                    json.dumps(reasons, ensure_ascii=False),
                )
            )

        for item in candidates:
            if len(actual) >= target_size:
                break
            code = str(item["ts_code"])
            if code in actual:
                continue
            sequence += 1
            snapshot = execution_snapshots.get(code)
            found = snapshot is not None
            if snapshot is None:
                allowed, reasons = False, ["tradeability_snapshot_missing"]
                missing += 1
            else:
                allowed, reasons = evaluate_order(
                    snapshot,
                    side="BUY",
                    trade_date=execution_date,
                    acquired_trade_date=None,
                )
            executed = allowed
            if executed:
                actual[code] = execution_date
                executed_buys += 1
                reasons_by_code[code] = "active_replacement"
            else:
                blocked_buys += 1
            if executed and not allowed:
                illegal += 1
            order_rows.append(
                (
                    run_id,
                    signal_date,
                    execution_date,
                    sequence,
                    code,
                    "BUY",
                    "active_replacement",
                    None,
                    found,
                    allowed,
                    executed,
                    json.dumps(reasons, ensure_ascii=False),
                )
            )

        constituent_rows: list[tuple[Any, ...]] = []
        for code, acquired_date in sorted(actual.items()):
            detail = by_code.get(code)
            if code in reasons_by_code:
                reason = reasons_by_code[code]
            elif code in retained_codes:
                reason = "retained"
            else:
                reason = "retained_outside_candidate"
            constituent_rows.append(
                (
                    run_id,
                    signal_date,
                    execution_date,
                    code,
                    acquired_date,
                    detail["smoothed_rank"] if detail else None,
                    detail["smoothed_score"] if detail else None,
                    reason,
                )
            )
        cursor = connection.cursor()
        cursor.executemany(
            """
            insert into forward_shadow_order_audit(
                run_id, signal_trade_date, execution_trade_date,
                sequence_number, ts_code, side, intent_reason,
                acquired_trade_date, snapshot_found, direction_allowed,
                executed, restriction_reasons
            )
            values (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s::jsonb
            )
            """,
            order_rows,
        )
        cursor.executemany(
            """
            insert into forward_shadow_constituent(
                run_id, signal_trade_date, execution_trade_date,
                ts_code, acquired_trade_date, smoothed_rank,
                smoothed_score, selection_reason
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            constituent_rows,
        )
        connection.execute(
            """
            insert into forward_shadow_rebalance(
                run_id, signal_trade_date, execution_trade_date,
                selected_count, retained_count, requested_sell_count,
                executed_sell_count, blocked_sell_count,
                executed_buy_count, blocked_buy_count,
                missing_snapshot_count
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                run_id,
                signal_date,
                execution_date,
                len(actual),
                len(previous_codes & set(actual)),
                len(sell_intents),
                executed_sells,
                blocked_sells,
                executed_buys,
                blocked_buys,
                missing,
            ),
        )
        return {
            "holdings": actual,
            "constituents": len(constituent_rows),
            "orders": len(order_rows),
            "buys": executed_buys,
            "sells": executed_sells,
            "blocked_buys": blocked_buys,
            "blocked_sells": blocked_sells,
            "missing": missing,
            "illegal": illegal,
        }

    @staticmethod
    def _candidates(
        connection: Any,
        base_model_run_id: UUID,
        tradeability_run_id: UUID,
        signal_date: date,
        execution_date: date,
        smoothing_window: int,
        minimum_amount: Any,
    ) -> list[dict[str, Any]]:
        date_rows = connection.execute(
            """
            select distinct trade_date
            from daily_linear_factor_score
            where calculation_run_id=%s and trade_date <= %s
            order by trade_date desc
            limit %s
            """,
            (base_model_run_id, signal_date, smoothing_window),
        ).fetchall()
        recent_dates = [row["trade_date"] for row in date_rows]
        if len(recent_dates) != smoothing_window or signal_date not in recent_dates:
            return []

        score_rows = connection.execute(
            """
            select ts_code,
                avg(model_score)::double precision as smoothed_score
            from daily_linear_factor_score
            where calculation_run_id=%s and trade_date=any(%s)
            group by ts_code
            having count(*)=%s
            """,
            (base_model_run_id, recent_dates, smoothing_window),
        ).fetchall()
        signal_rows = connection.execute(
            """
            select ts_code
            from daily_tradeability_snapshot
            where calculation_run_id=%s and trade_date=%s
              and eligible_for_research=true
              and st_status_known=true
              and price_limit_known=true
            """,
            (tradeability_run_id, signal_date),
        ).fetchall()
        execution_rows = connection.execute(
            """
            select ts_code, can_buy_at_open, can_sell_at_open,
                restriction_reasons
            from daily_tradeability_snapshot
            where calculation_run_id=%s and trade_date=%s
            """,
            (tradeability_run_id, execution_date),
        ).fetchall()
        liquid_rows = connection.execute(
            """
            select ts_code
            from daily_bar
            where trade_date=%s and amount >= %s
            """,
            (signal_date, minimum_amount),
        ).fetchall()
        return ForwardShadowService._assemble_candidates(
            cast(list[dict[str, Any]], score_rows),
            {str(row["ts_code"]) for row in signal_rows},
            cast(list[dict[str, Any]], execution_rows),
            {str(row["ts_code"]) for row in liquid_rows},
        )

    @staticmethod
    def _assemble_candidates(
        score_rows: list[dict[str, Any]],
        signal_eligible_codes: set[str],
        execution_rows: list[dict[str, Any]],
        liquid_codes: set[str],
    ) -> list[dict[str, Any]]:
        execution_by_code = {str(row["ts_code"]): row for row in execution_rows}
        candidates: list[dict[str, Any]] = []
        for score in score_rows:
            code = str(score["ts_code"])
            execution = execution_by_code.get(code)
            if (
                execution is None
                or code not in signal_eligible_codes
                or code not in liquid_codes
            ):
                continue
            candidates.append(
                {
                    "ts_code": code,
                    "smoothed_score": score["smoothed_score"],
                    "can_buy_at_open": execution["can_buy_at_open"],
                    "can_sell_at_open": execution["can_sell_at_open"],
                    "restriction_reasons": execution["restriction_reasons"],
                }
            )
        candidates.sort(key=lambda item: (-float(item["smoothed_score"]), item["ts_code"]))
        for rank, candidate in enumerate(candidates, start=1):
            candidate["smoothed_rank"] = rank
        return candidates

    @staticmethod
    def _snapshots(
        connection: Any,
        tradeability_run_id: UUID,
        execution_date: date,
        codes: set[str],
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select ts_code, can_buy_at_open, can_sell_at_open,
                restriction_reasons
            from daily_tradeability_snapshot
            where calculation_run_id=%s and trade_date=%s
              and ts_code=any(%s)
            """,
            (tradeability_run_id, execution_date, sorted(codes)),
        ).fetchall()
        return {str(row["ts_code"]): row for row in rows}

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = connection.execute(
                "select * from forward_shadow_run where id=%s",
                (run_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update forward_shadow_run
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
