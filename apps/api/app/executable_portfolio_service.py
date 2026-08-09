from dataclasses import dataclass
from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .tradeability_rules import evaluate_order

MODEL_VERSION = "jz-executable-portfolio-v1.3.0"
LOCK_NAME = "jiuzhang_executable_portfolio_v13"


class ExecutablePortfolioError(RuntimeError):
    """Raised when the governed executable-portfolio workflow cannot run."""


@dataclass(frozen=True)
class ExecutablePortfolioConfig:
    evaluation_start: date = date(2020, 2, 3)
    evaluation_end: date = date(2026, 7, 1)
    smoothing_window_days: int = 5
    target_size: int = 100
    max_active_replacements: int = 20
    rebalance_interval_days: int = 10
    holding_horizon_days: int = 10
    minimum_signal_amount_cny: int = 20_000_000
    round_trip_cost_bps: float = 30.0

    def validate(self) -> None:
        if self.evaluation_start >= self.evaluation_end:
            raise ExecutablePortfolioError("评估开始日期必须早于结束日期")
        if self.smoothing_window_days != 5:
            raise ExecutablePortfolioError("v1.3固定使用过去5个交易日分数均值")
        if self.target_size < 20:
            raise ExecutablePortfolioError("目标持仓数不得少于20")
        if not 1 <= self.max_active_replacements <= self.target_size:
            raise ExecutablePortfolioError("主动替换数必须在1和目标持仓数之间")
        if self.rebalance_interval_days < 1:
            raise ExecutablePortfolioError("调仓间隔不得少于1个交易日")
        if self.holding_horizon_days != 10:
            raise ExecutablePortfolioError("v1.3固定使用10交易日持有收益标签")
        if self.minimum_signal_amount_cny <= 0:
            raise ExecutablePortfolioError("最低信号日成交额必须大于0")
        if self.round_trip_cost_bps < 0:
            raise ExecutablePortfolioError("摩擦成本不得为负数")


class ExecutablePortfolioService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: ExecutablePortfolioConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock_row = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock_row or not bool(lock_row["acquired"]):
                raise ExecutablePortfolioError("已有可执行组合计算正在运行，请等待其完成")
            try:
                connection.execute(
                    """
                    update executable_portfolio_model_run
                    set status='failed',
                        governance_status='draft',
                        stage='interrupted',
                        error_message=(
                            'Interrupted: worker exited before completion; '
                            'recovered by the next governed run'
                        ),
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                base = connection.execute(
                    """
                    select
                        stability.id as stability_run_id,
                        stability.base_model_run_id
                    from score_stability_model_run stability
                    where stability.status='succeeded'
                      and stability.model_version='jz-score-stability-v1.2.0'
                    order by stability.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None:
                    raise ExecutablePortfolioError("没有可复用的成功V1.2评分稳定性运行")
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
                    (config.evaluation_start, config.evaluation_end),
                ).fetchone()
                if tradeability is None:
                    raise ExecutablePortfolioError("没有覆盖评估区间且已就绪的历史可交易性运行")
                connection.execute(
                    """
                    insert into executable_portfolio_model_run(
                        id, base_model_run_id, base_score_stability_run_id,
                        tradeability_run_id, model_version,
                        status, governance_status, stage, progress_percent,
                        evaluation_start, evaluation_end,
                        smoothing_window_days, target_size,
                        max_active_replacements, rebalance_interval_days,
                        holding_horizon_days, minimum_signal_amount_cny,
                        round_trip_cost_bps, configuration
                    )
                    values (
                        %s, %s, %s, %s, %s,
                        'running', 'draft', 'prepared', 0,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        jsonb_build_object(
                            'base_scores_refit', false,
                            'parameter_search', false,
                            'historical_interval_previously_observed', true,
                            'production_release_allowed', false,
                            'signal_rule', 'point_in_time_research_eligible',
                            'execution_rule', 'next_open_directional_check',
                            'turnover_rule',
                                'twenty_active_replacements_forced_exits_separate',
                            'blocked_sell_rule', 'carry_position_until_sellable',
                            'blocked_buy_rule', 'skip_and_advance_candidate',
                            't_plus_one_from_acquired_trade_date', true,
                            'unknown_snapshot_rule', 'fail_closed',
                            'return_rule', 'frozen_forward_return_10'
                        )
                    )
                    """,
                    (
                        run_id,
                        base["base_model_run_id"],
                        base["stability_run_id"],
                        tradeability["id"],
                        MODEL_VERSION,
                        config.evaluation_start,
                        config.evaluation_end,
                        config.smoothing_window_days,
                        config.target_size,
                        config.max_active_replacements,
                        config.rebalance_interval_days,
                        config.holding_horizon_days,
                        config.minimum_signal_amount_cny,
                        config.round_trip_cost_bps,
                    ),
                )
                connection.commit()
            finally:
                connection.execute("select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,))
        return run_id

    def run(self, run_id: UUID, config: ExecutablePortfolioConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '60s'")
                connection.execute("select pg_advisory_lock(hashtext(%s))", (LOCK_NAME,))
                try:
                    try:
                        run = connection.execute(
                            """
                            select base_model_run_id, tradeability_run_id
                            from executable_portfolio_model_run
                            where id=%s
                            """,
                            (run_id,),
                        ).fetchone()
                        if run is None:
                            raise ExecutablePortfolioError("可执行组合运行不存在")
                        self._set_progress(
                            connection,
                            run_id,
                            "building_rebalance_schedule",
                            5,
                        )
                        dates = self._rebalance_dates(connection, run["base_model_run_id"], config)
                        if len(dates) < 20:
                            raise ExecutablePortfolioError("可评估调仓日期不足20期")
                        counts = self._evaluate(
                            connection,
                            run_id,
                            run["base_model_run_id"],
                            run["tradeability_run_id"],
                            dates,
                            config,
                        )
                        self._set_progress(
                            connection,
                            run_id,
                            "summarizing_annual_folds",
                            90,
                        )
                        self._summarize(connection, run_id)
                        gate_passed = self._shadow_gate(connection, run_id, config)
                        connection.execute(
                            """
                            update executable_portfolio_model_run
                            set status='succeeded',
                                governance_status=%s,
                                stage='completed',
                                progress_percent=100,
                                rebalance_row_count=%s,
                                constituent_row_count=%s,
                                order_audit_row_count=%s,
                                blocked_buy_row_count=%s,
                                blocked_sell_row_count=%s,
                                missing_snapshot_row_count=%s,
                                illegal_execution_row_count=%s,
                                unevaluable_rebalance_count=%s,
                                shadow_gate_passed=%s,
                                completed_at=clock_timestamp()
                            where id=%s
                            """,
                            (
                                "shadow" if gate_passed else "rejected",
                                counts["rebalances"],
                                counts["constituents"],
                                counts["orders"],
                                counts["blocked_buys"],
                                counts["blocked_sells"],
                                counts["missing_snapshots"],
                                counts["illegal_executions"],
                                counts["unevaluable"],
                                gate_passed,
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

    def _rebalance_dates(
        self,
        connection: Any,
        base_run_id: UUID,
        config: ExecutablePortfolioConfig,
    ) -> list[date]:
        rows = connection.execute(
            """
            with available_dates as (
                select
                    trade_date,
                    row_number() over (order by trade_date) as day_number
                from (
                    select distinct trade_date
                    from daily_linear_factor_score
                    where calculation_run_id=%s
                      and trade_date between %s and %s
                ) dates
            )
            select trade_date
            from available_dates
            where mod(day_number - 1, %s)=0
            order by trade_date
            """,
            (
                base_run_id,
                config.evaluation_start,
                config.evaluation_end,
                config.rebalance_interval_days,
            ),
        ).fetchall()
        return [row["trade_date"] for row in rows]

    def _candidates(
        self,
        connection: Any,
        base_run_id: UUID,
        tradeability_run_id: UUID,
        trade_date: date,
        config: ExecutablePortfolioConfig,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            with recent_dates as (
                select trade_date
                from (
                    select distinct trade_date
                    from daily_linear_factor_score
                    where calculation_run_id=%s and trade_date <= %s
                    order by trade_date desc
                    limit %s
                ) dates
            ),
            smoothed as (
                select
                    score.ts_code,
                    avg(score.model_score)::double precision
                        as smoothed_score,
                    count(*)::integer as smoothing_observations
                from daily_linear_factor_score score
                join recent_dates using (trade_date)
                where score.calculation_run_id=%s
                group by score.ts_code
                having count(*)=%s
            ),
            eligible as (
                select
                    current_score.ts_code,
                    smoothed.smoothed_score,
                    signal_bar.amount as signal_amount_cny,
                    label.entry_date,
                    label.exit_10_date as exit_date,
                    label.label_10_available_date
                        as evaluation_available_date,
                    label.forward_return_10,
                    execution_snapshot.can_buy_at_open,
                    execution_snapshot.can_sell_at_open,
                    execution_snapshot.restriction_reasons,
                    execution_snapshot.ts_code is not null
                        as execution_snapshot_found
                from daily_linear_factor_score current_score
                join smoothed using (ts_code)
                join daily_forward_return_label label
                  on label.ts_code=current_score.ts_code
                 and label.factor_trade_date=current_score.trade_date
                join daily_bar signal_bar
                  on signal_bar.ts_code=current_score.ts_code
                 and signal_bar.trade_date=current_score.trade_date
                join daily_tradeability_snapshot signal_snapshot
                  on signal_snapshot.calculation_run_id=%s
                 and signal_snapshot.ts_code=current_score.ts_code
                 and signal_snapshot.trade_date=current_score.trade_date
                left join daily_tradeability_snapshot execution_snapshot
                  on execution_snapshot.calculation_run_id=%s
                 and execution_snapshot.ts_code=current_score.ts_code
                 and execution_snapshot.trade_date=label.entry_date
                where current_score.calculation_run_id=%s
                  and current_score.trade_date=%s
                  and signal_snapshot.eligible_for_research=true
                  and signal_snapshot.st_status_known=true
                  and signal_snapshot.price_limit_known=true
                  and signal_bar.amount >= %s
                  and label.entry_hfq_open is not null
                  and label.exit_10_date is not null
                  and label.label_10_available_date is not null
                  and label.forward_return_10 is not null
            )
            select
                eligible.*,
                row_number() over (
                    order by smoothed_score desc, ts_code
                )::integer as smoothed_rank
            from eligible
            order by smoothed_rank
            """,
            (
                base_run_id,
                trade_date,
                config.smoothing_window_days,
                base_run_id,
                config.smoothing_window_days,
                tradeability_run_id,
                tradeability_run_id,
                base_run_id,
                trade_date,
                config.minimum_signal_amount_cny,
            ),
        ).fetchall()
        return cast(list[dict[str, Any]], rows)

    def _execution_snapshots(
        self,
        connection: Any,
        tradeability_run_id: UUID,
        execution_date: date,
        codes: set[str],
    ) -> dict[str, dict[str, Any]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select
                ts_code, can_buy_at_open, can_sell_at_open,
                restriction_reasons
            from daily_tradeability_snapshot
            where calculation_run_id=%s
              and trade_date=%s
              and ts_code=any(%s)
            """,
            (tradeability_run_id, execution_date, sorted(codes)),
        ).fetchall()
        return {str(row["ts_code"]): row for row in rows}

    def _holding_details(
        self,
        connection: Any,
        base_run_id: UUID,
        tradeability_run_id: UUID,
        trade_date: date,
        codes: set[str],
        config: ExecutablePortfolioConfig,
    ) -> dict[str, dict[str, Any]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            with recent_dates as (
                select trade_date
                from (
                    select distinct trade_date
                    from daily_linear_factor_score
                    where calculation_run_id=%s and trade_date <= %s
                    order by trade_date desc
                    limit %s
                ) dates
            ),
            smoothed as (
                select
                    score.ts_code,
                    avg(score.model_score)::double precision
                        as smoothed_score
                from daily_linear_factor_score score
                join recent_dates using (trade_date)
                where score.calculation_run_id=%s
                  and score.ts_code=any(%s)
                group by score.ts_code
            )
            select
                requested.ts_code,
                smoothed.smoothed_score,
                signal_bar.amount as signal_amount_cny,
                label.entry_date,
                label.exit_10_date as exit_date,
                label.label_10_available_date as evaluation_available_date,
                label.forward_return_10,
                coalesce(signal_snapshot.eligible_for_research, false)
                    as signal_eligible,
                execution_snapshot.can_buy_at_open,
                execution_snapshot.can_sell_at_open,
                execution_snapshot.restriction_reasons,
                execution_snapshot.ts_code is not null
                    as execution_snapshot_found
            from unnest(%s::text[]) requested(ts_code)
            left join smoothed on smoothed.ts_code=requested.ts_code
            left join daily_forward_return_label label
              on label.ts_code=requested.ts_code
             and label.factor_trade_date=%s
            left join daily_bar signal_bar
              on signal_bar.ts_code=requested.ts_code
             and signal_bar.trade_date=%s
            left join daily_tradeability_snapshot signal_snapshot
              on signal_snapshot.calculation_run_id=%s
             and signal_snapshot.ts_code=requested.ts_code
             and signal_snapshot.trade_date=%s
            left join daily_tradeability_snapshot execution_snapshot
              on execution_snapshot.calculation_run_id=%s
             and execution_snapshot.ts_code=requested.ts_code
             and execution_snapshot.trade_date=label.entry_date
            """,
            (
                base_run_id,
                trade_date,
                config.smoothing_window_days,
                base_run_id,
                sorted(codes),
                sorted(codes),
                trade_date,
                trade_date,
                tradeability_run_id,
                trade_date,
                tradeability_run_id,
            ),
        ).fetchall()
        return {str(row["ts_code"]): row for row in rows}

    def _evaluate(
        self,
        connection: Any,
        run_id: UUID,
        base_run_id: UUID,
        tradeability_run_id: UUID,
        dates: list[date],
        config: ExecutablePortfolioConfig,
    ) -> dict[str, int]:
        for table in (
            "executable_portfolio_order_audit",
            "executable_portfolio_constituent",
            "executable_portfolio_rebalance_evaluation",
        ):
            connection.execute(f"delete from {table} where run_id=%s", (run_id,))
        connection.commit()

        holdings: dict[str, date] = {}
        rebalance_rows: list[tuple[Any, ...]] = []
        constituent_rows: list[tuple[Any, ...]] = []
        order_rows: list[tuple[Any, ...]] = []
        blocked_buys = 0
        blocked_sells = 0
        missing_snapshots = 0
        illegal_executions = 0
        unevaluable = 0

        for index, signal_date in enumerate(dates, start=1):
            candidates = self._candidates(
                connection,
                base_run_id,
                tradeability_run_id,
                signal_date,
                config,
            )
            if len(candidates) < config.target_size:
                raise ExecutablePortfolioError(
                    f"{signal_date.isoformat()}满足时点资格的候选证券不足"
                )
            execution_dates = {item["entry_date"] for item in candidates}
            exit_dates = {item["exit_date"] for item in candidates}
            available_dates = {item["evaluation_available_date"] for item in candidates}
            if len(execution_dates) != 1 or len(exit_dates) != 1 or len(available_dates) != 1:
                raise ExecutablePortfolioError(f"{signal_date.isoformat()}收益标签日期口径不一致")
            execution_date = execution_dates.pop()
            exit_date = exit_dates.pop()
            evaluation_available_date = available_dates.pop()
            by_code = {str(item["ts_code"]): item for item in candidates}
            previous_codes = set(holdings)
            forced_codes = previous_codes - set(by_code)
            eligible_previous = sorted(
                (by_code[code] for code in previous_codes if code in by_code),
                key=lambda item: int(item["smoothed_rank"]),
            )
            if not previous_codes:
                desired = candidates[: config.target_size]
                desired_retained: set[str] = set()
            else:
                replacement_count = max(config.max_active_replacements, len(forced_codes))
                retained_target = max(0, config.target_size - replacement_count)
                retained = eligible_previous[:retained_target]
                desired_retained = {str(item["ts_code"]) for item in retained}
                desired = list(retained)
                for item in candidates:
                    if len(desired) >= config.target_size:
                        break
                    if str(item["ts_code"]) not in desired_retained:
                        desired.append(item)
            desired_codes = {str(item["ts_code"]) for item in desired}
            sell_intents = previous_codes - desired_codes
            execution_snapshots = self._execution_snapshots(
                connection,
                tradeability_run_id,
                execution_date,
                sell_intents,
            )
            actual = dict(holdings)
            blocked_sell_reason: dict[str, str] = {}
            executed_forced_sells = 0
            executed_sells = 0
            sequence = 0

            for code in sorted(sell_intents):
                sequence += 1
                snapshot = execution_snapshots.get(code)
                snapshot_found = snapshot is not None
                intent_reason = "forced_exit" if code in forced_codes else "active_exit"
                if snapshot is None:
                    allowed = False
                    reasons = ["tradeability_snapshot_missing"]
                    missing_snapshots += 1
                else:
                    allowed, reasons = evaluate_order(
                        snapshot,
                        side="SELL",
                        trade_date=execution_date,
                        acquired_trade_date=holdings[code],
                    )
                executed = allowed
                if executed:
                    actual.pop(code, None)
                    executed_sells += 1
                    if code in forced_codes:
                        executed_forced_sells += 1
                else:
                    blocked_sells += 1
                    blocked_sell_reason[code] = (
                        "forced_exit_blocked" if code in forced_codes else "active_exit_blocked"
                    )
                if executed and not allowed:
                    illegal_executions += 1
                order_rows.append(
                    (
                        run_id,
                        signal_date,
                        execution_date,
                        sequence,
                        code,
                        "SELL",
                        intent_reason,
                        holdings[code],
                        snapshot_found,
                        allowed,
                        executed,
                        reasons,
                    )
                )

            desired_buy = [item for item in desired if str(item["ts_code"]) not in actual]
            fallback_buy = [
                item
                for item in candidates
                if str(item["ts_code"]) not in actual
                and str(item["ts_code"]) not in {str(row["ts_code"]) for row in desired_buy}
            ]
            buy_queue = desired_buy + fallback_buy
            buy_reason: dict[str, str] = {}
            executed_buys = 0
            attempted_buys: set[str] = set()
            forced_replacement_slots = executed_forced_sells

            for item in buy_queue:
                if len(actual) >= config.target_size:
                    break
                code = str(item["ts_code"])
                if code in attempted_buys:
                    continue
                attempted_buys.add(code)
                sequence += 1
                snapshot_found = bool(item["execution_snapshot_found"])
                if not snapshot_found:
                    allowed = False
                    reasons = ["tradeability_snapshot_missing"]
                    missing_snapshots += 1
                else:
                    snapshot = {
                        "can_buy_at_open": item["can_buy_at_open"],
                        "can_sell_at_open": item["can_sell_at_open"],
                        "restriction_reasons": item["restriction_reasons"],
                    }
                    allowed, reasons = evaluate_order(
                        snapshot,
                        side="BUY",
                        trade_date=execution_date,
                        acquired_trade_date=None,
                    )
                if not previous_codes:
                    intent_reason = "initial_entry"
                    selection_reason = "initial_buy"
                elif forced_replacement_slots > 0:
                    intent_reason = "forced_replacement"
                    selection_reason = "forced_replacement"
                else:
                    intent_reason = "active_replacement"
                    selection_reason = "active_replacement"
                executed = allowed
                if executed:
                    actual[code] = execution_date
                    buy_reason[code] = selection_reason
                    executed_buys += 1
                    if forced_replacement_slots > 0:
                        forced_replacement_slots -= 1
                else:
                    blocked_buys += 1
                if executed and not allowed:
                    illegal_executions += 1
                order_rows.append(
                    (
                        run_id,
                        signal_date,
                        execution_date,
                        sequence,
                        code,
                        "BUY",
                        intent_reason,
                        None,
                        snapshot_found,
                        allowed,
                        executed,
                        reasons,
                    )
                )

            details = self._holding_details(
                connection,
                base_run_id,
                tradeability_run_id,
                signal_date,
                set(actual),
                config,
            )
            ranked_codes = {str(item["ts_code"]): int(item["smoothed_rank"]) for item in candidates}
            returns: list[float] = []
            missing_return_count = 0
            for code, acquired_date in sorted(actual.items()):
                detail = details.get(code, {})
                forward_return = detail.get("forward_return_10")
                if forward_return is None:
                    missing_return_count += 1
                else:
                    returns.append(float(forward_return))
                if code in buy_reason:
                    selection_reason = buy_reason[code]
                elif code in blocked_sell_reason:
                    selection_reason = blocked_sell_reason[code]
                else:
                    selection_reason = "retained"
                constituent_rows.append(
                    (
                        run_id,
                        signal_date.year,
                        signal_date,
                        execution_date,
                        code,
                        ranked_codes.get(code),
                        selection_reason,
                        acquired_date,
                        bool(detail.get("signal_eligible", False)),
                        bool(detail.get("can_buy_at_open", False)),
                        bool(detail.get("can_sell_at_open", False)),
                        detail.get("restriction_reasons") or [],
                        detail.get("smoothed_score"),
                        detail.get("signal_amount_cny"),
                        detail.get("exit_date"),
                        detail.get("evaluation_available_date"),
                        forward_return,
                    )
                )
            period_missing_snapshots = sum(
                1 for row in order_rows if row[1] == signal_date and not bool(row[8])
            )
            evaluable = bool(
                len(actual) == config.target_size
                and missing_return_count == 0
                and period_missing_snapshots == 0
            )
            turnover = max(executed_sells, executed_buys) / config.target_size
            friction_cost = turnover * config.round_trip_cost_bps / 10_000.0
            gross_return = sum(returns) / len(returns) if evaluable and returns else None
            net_return = gross_return - friction_cost if gross_return is not None else None
            if not evaluable:
                unevaluable += 1
            requested_active_exits = len(sell_intents - forced_codes)
            rebalance_rows.append(
                (
                    run_id,
                    signal_date.year,
                    signal_date,
                    execution_date,
                    exit_date,
                    evaluation_available_date,
                    len(actual),
                    len(desired_retained & set(actual)),
                    requested_active_exits,
                    len(forced_codes),
                    executed_sells,
                    len(blocked_sell_reason),
                    executed_buys,
                    len(attempted_buys) - executed_buys,
                    period_missing_snapshots,
                    missing_return_count,
                    turnover,
                    gross_return,
                    friction_cost,
                    net_return,
                    evaluable,
                )
            )
            holdings = actual
            if index % 10 == 0 or index == len(dates):
                self._set_progress(
                    connection,
                    run_id,
                    f"simulating_executable_rebalances:{index}/{len(dates)}",
                    min(88, 5 + round(index / len(dates) * 83)),
                )

        cursor = connection.cursor()
        cursor.executemany(
            """
            insert into executable_portfolio_constituent(
                run_id, fold_year, signal_trade_date, execution_trade_date,
                ts_code, smoothed_rank, selection_reason,
                acquired_trade_date, signal_eligible,
                can_buy_at_open, can_sell_at_open, restriction_reasons,
                smoothed_score, signal_amount_cny, exit_date,
                evaluation_available_date, forward_return_10
            )
            values (
                %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, to_jsonb(%s::text[]), %s, %s, %s, %s, %s
            )
            """,
            constituent_rows,
        )
        cursor.executemany(
            """
            insert into executable_portfolio_order_audit(
                run_id, signal_trade_date, execution_trade_date,
                sequence_number, ts_code, side, intent_reason,
                acquired_trade_date, snapshot_found, direction_allowed,
                executed, restriction_reasons
            )
            values (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, to_jsonb(%s::text[])
            )
            """,
            order_rows,
        )
        cursor.executemany(
            """
            insert into executable_portfolio_rebalance_evaluation(
                run_id, fold_year, signal_trade_date,
                execution_trade_date, exit_date,
                evaluation_available_date, selected_count, retained_count,
                requested_active_exit_count, forced_exit_count,
                executed_sell_count, blocked_sell_count,
                executed_buy_count, blocked_buy_count,
                missing_snapshot_count, missing_return_count,
                one_way_turnover, gross_return, friction_cost,
                net_return, evaluable
            )
            values (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            """,
            rebalance_rows,
        )
        connection.commit()
        return {
            "rebalances": len(rebalance_rows),
            "constituents": len(constituent_rows),
            "orders": len(order_rows),
            "blocked_buys": blocked_buys,
            "blocked_sells": blocked_sells,
            "missing_snapshots": missing_snapshots,
            "illegal_executions": illegal_executions,
            "unevaluable": unevaluable,
        }

    def _summarize(self, connection: Any, run_id: UUID) -> None:
        connection.execute(
            "delete from executable_portfolio_period_metric where run_id=%s",
            (run_id,),
        )
        for fold_expression, fold_group in (
            ("'wf_' || fold_year::text", ", fold_year"),
            ("'aggregate'", ""),
        ):
            connection.execute(
                f"""
                insert into executable_portfolio_period_metric(
                    run_id, fold_label, fold_start, fold_end,
                    rebalance_count, evaluable_rebalance_count,
                    average_selected_count, average_one_way_turnover,
                    mean_gross_return, mean_net_return,
                    cumulative_gross_return, cumulative_net_return,
                    positive_net_return_ratio, worst_net_return,
                    blocked_buy_count, blocked_sell_count
                )
                select
                    run_id, {fold_expression},
                    min(signal_trade_date), max(signal_trade_date),
                    count(*)::integer,
                    count(*) filter (where evaluable)::integer,
                    avg(selected_count)::double precision,
                    avg(one_way_turnover)::double precision,
                    avg(gross_return) filter (where evaluable)
                        ::double precision,
                    avg(net_return) filter (where evaluable)
                        ::double precision,
                    (
                        exp(sum(ln(1 + gross_return))
                            filter (where evaluable and gross_return > -1)) - 1
                    )::double precision,
                    (
                        exp(sum(ln(1 + net_return))
                            filter (where evaluable and net_return > -1)) - 1
                    )::double precision,
                    avg(case when net_return > 0 then 1.0 else 0.0 end)
                        filter (where evaluable)::double precision,
                    min(net_return) filter (where evaluable)
                        ::double precision,
                    sum(blocked_buy_count)::bigint,
                    sum(blocked_sell_count)::bigint
                from executable_portfolio_rebalance_evaluation
                where run_id=%s
                group by run_id{fold_group}
                """,
                (run_id,),
            )
        connection.commit()

    def _shadow_gate(
        self,
        connection: Any,
        run_id: UUID,
        config: ExecutablePortfolioConfig,
    ) -> bool:
        row = connection.execute(
            """
            with aggregate as (
                select metric.*
                from executable_portfolio_period_metric metric
                where metric.run_id=%s and metric.fold_label='aggregate'
            ),
            baseline as (
                select average_one_way_turnover
                from score_stability_period_metric metric
                join executable_portfolio_model_run run
                  on run.base_score_stability_run_id=metric.run_id
                where run.id=%s
                  and metric.variant='smoothed_top100'
                  and metric.fold_label='aggregate'
            ),
            checks as (
                select
                    count(*) filter (
                        where sequence_number > 1
                          and one_way_turnover >
                            %s::double precision / %s::double precision
                            + 1e-12
                    )::integer as turnover_breaches,
                    count(*) filter (
                        where requested_active_exit_count > %s
                    )::integer as active_cap_breaches,
                    count(*) filter (where not evaluable)::integer
                        as unevaluable_count,
                    sum(missing_snapshot_count)::bigint
                        as missing_snapshot_count
                from (
                    select
                        evaluation.*,
                        row_number() over (
                            order by signal_trade_date
                        ) as sequence_number
                    from executable_portfolio_rebalance_evaluation evaluation
                    where run_id=%s
                ) sequenced
            ),
            positive_folds as (
                select count(*)::integer as fold_count
                from executable_portfolio_period_metric
                where run_id=%s
                  and fold_label <> 'aggregate'
                  and mean_net_return > 0
            ),
            illegal as (
                select count(*)::integer as illegal_count
                from executable_portfolio_order_audit
                where run_id=%s and executed and not direction_allowed
            ),
            readiness as (
                select
                    tradeability.status,
                    tradeability.governance_status,
                    tradeability.readiness_passed
                from executable_portfolio_model_run run
                join tradeability_calculation_run tradeability
                  on tradeability.id=run.tradeability_run_id
                where run.id=%s
            )
            select
                aggregate.*,
                baseline.average_one_way_turnover as baseline_turnover,
                checks.*,
                positive_folds.fold_count,
                illegal.illegal_count,
                readiness.status as tradeability_status,
                readiness.governance_status as tradeability_governance,
                readiness.readiness_passed
            from aggregate
            cross join baseline
            cross join checks
            cross join positive_folds
            cross join illegal
            cross join readiness
            """,
            (
                run_id,
                run_id,
                config.max_active_replacements,
                config.target_size,
                config.max_active_replacements,
                run_id,
                run_id,
                run_id,
                run_id,
            ),
        ).fetchone()
        if row is None:
            return False
        nullable_metrics = (
            row["mean_net_return"],
            row["cumulative_net_return"],
            row["positive_net_return_ratio"],
        )
        if any(value is None for value in nullable_metrics):
            return False
        return bool(
            row["tradeability_status"] == "succeeded"
            and row["tradeability_governance"] == "ready"
            and bool(row["readiness_passed"])
            and int(row["missing_snapshot_count"] or 0) == 0
            and int(row["illegal_count"]) == 0
            and int(row["active_cap_breaches"]) == 0
            and int(row["turnover_breaches"]) == 0
            and int(row["unevaluable_count"]) == 0
            and float(row["average_one_way_turnover"]) <= 0.25
            and float(row["average_one_way_turnover"]) <= float(row["baseline_turnover"]) * 0.40
            and float(row["mean_net_return"]) > 0
            and float(row["cumulative_net_return"]) > 0
            and float(row["positive_net_return_ratio"]) > 0.5
            and int(row["fold_count"]) >= 4
        )

    def _set_progress(
        self,
        connection: Any,
        run_id: UUID,
        stage: str,
        progress: int,
    ) -> None:
        connection.execute(
            """
            update executable_portfolio_model_run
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
                    update executable_portfolio_model_run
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
