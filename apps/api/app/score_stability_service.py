from dataclasses import dataclass
from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-score-stability-v1.2.0"
RAW_VARIANT = "raw_top100"
SMOOTHED_VARIANT = "smoothed_top100"
CAPPED_VARIANT = "smoothed_turnover_cap20"


class ScoreStabilityError(RuntimeError):
    """Raised when the governed score-stability workflow cannot run."""


@dataclass(frozen=True)
class ScoreStabilityConfig:
    evaluation_start: date = date(2020, 2, 3)
    evaluation_end: date = date(2026, 7, 1)
    smoothing_window_days: int = 5
    target_size: int = 100
    max_replacements: int = 20
    rebalance_interval_days: int = 10
    holding_horizon_days: int = 10
    minimum_signal_amount_cny: int = 20_000_000
    round_trip_cost_bps: float = 30.0

    def validate(self) -> None:
        if self.evaluation_start >= self.evaluation_end:
            raise ScoreStabilityError("评估开始日期必须早于结束日期")
        if self.smoothing_window_days != 5:
            raise ScoreStabilityError("v1.2固定使用过去5个交易日分数均值")
        if self.target_size < 20:
            raise ScoreStabilityError("目标持仓数不得少于20")
        if not 1 <= self.max_replacements <= self.target_size:
            raise ScoreStabilityError("每期最大替换数必须在1和目标持仓数之间")
        if self.rebalance_interval_days < 1:
            raise ScoreStabilityError("调仓间隔不得少于1个交易日")
        if self.holding_horizon_days != 10:
            raise ScoreStabilityError("v1.2固定使用10交易日持有期")
        if self.minimum_signal_amount_cny <= 0:
            raise ScoreStabilityError("最低信号日成交额必须大于0")
        if self.round_trip_cost_bps < 0:
            raise ScoreStabilityError("摩擦成本不得为负数")


class ScoreStabilityService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: ScoreStabilityConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock_row = connection.execute(
                "select pg_try_advisory_lock(hashtext('jiuzhang_score_stability_v12')) as acquired"
            ).fetchone()
            lock_acquired = bool(lock_row and lock_row["acquired"])
            if not lock_acquired:
                raise ScoreStabilityError("已有分数稳定性计算正在运行，请等待其完成")
            connection.execute(
                """
                update score_stability_model_run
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
                select run.id
                from linear_factor_model_run run
                where run.status = 'succeeded'
                  and exists (
                    select 1
                    from daily_linear_factor_score score
                    where score.calculation_run_id = run.id
                  )
                order by run.completed_at desc
                limit 1
                """
            ).fetchone()
            if base is None:
                raise ScoreStabilityError("没有可复用的成功线性多因子评分运行")
            connection.execute(
                """
                insert into score_stability_model_run(
                    id, base_model_run_id, model_version,
                    status, governance_status, stage, progress_percent,
                    evaluation_start, evaluation_end,
                    smoothing_window_days, target_size, max_replacements,
                    rebalance_interval_days, holding_horizon_days,
                    minimum_signal_amount_cny, round_trip_cost_bps,
                    configuration
                )
                values (
                    %s, %s, %s, 'running', 'draft', 'prepared', 0,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    jsonb_build_object(
                        'base_scores_refit', false,
                        'parameter_search', false,
                        'smoothing_rule', 'trailing_five_trade_day_mean',
                        'turnover_rule', 'maximum_twenty_replacements',
                        'forced_ineligible_exits_override_cap', true,
                        'historical_interval_previously_observed', true,
                        'production_release_allowed', false,
                        'historical_st_filter', false,
                        'historical_price_limit_filter', false
                    )
                )
                """,
                (
                    run_id,
                    base["id"],
                    MODEL_VERSION,
                    config.evaluation_start,
                    config.evaluation_end,
                    config.smoothing_window_days,
                    config.target_size,
                    config.max_replacements,
                    config.rebalance_interval_days,
                    config.holding_horizon_days,
                    config.minimum_signal_amount_cny,
                    config.round_trip_cost_bps,
                ),
            )
            connection.commit()
            connection.execute(
                "select pg_advisory_unlock(hashtext('jiuzhang_score_stability_v12'))"
            )
        return run_id

    def run(self, run_id: UUID, config: ScoreStabilityConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '60s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_score_stability_v12'))"
                )
                try:
                    base_row = connection.execute(
                        """
                        select base_model_run_id
                        from score_stability_model_run where id = %s
                        """,
                        (run_id,),
                    ).fetchone()
                    if base_row is None:
                        raise ScoreStabilityError("分数稳定性运行不存在")
                    base_run_id = base_row["base_model_run_id"]
                    self._set_progress(connection, run_id, "building_rebalance_schedule", 10)
                    dates = self._rebalance_dates(connection, base_run_id, config)
                    if len(dates) < 20:
                        raise ScoreStabilityError("可评估调仓日期不足20期")
                    rebalances, constituents = self._evaluate_variants(
                        connection, run_id, base_run_id, dates, config
                    )
                    self._set_progress(connection, run_id, "summarizing_annual_folds", 85)
                    self._summarize(connection, run_id)
                    gate_passed = self._shadow_gate(connection, run_id, config)
                    connection.execute(
                        """
                        update score_stability_model_run
                        set status = 'succeeded',
                            governance_status = %s,
                            stage = 'completed',
                            progress_percent = 100,
                            rebalance_row_count = %s,
                            constituent_row_count = %s,
                            shadow_gate_passed = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (
                            "shadow" if gate_passed else "rejected",
                            rebalances,
                            constituents,
                            gate_passed,
                            run_id,
                        ),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_score_stability_v12'))"
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def _rebalance_dates(
        self,
        connection: Any,
        base_run_id: UUID,
        config: ScoreStabilityConfig,
    ) -> list[date]:
        rows = connection.execute(
            """
            with available_dates as (
                select
                    trade_date,
                    row_number() over (order by trade_date) as day_number
                from (
                    select distinct score.trade_date
                    from daily_linear_factor_score score
                    where score.calculation_run_id = %s
                      and score.trade_date between %s and %s
                ) dates
            )
            select trade_date
            from available_dates
            where mod(day_number - 1, %s) = 0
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
        trade_date: date,
        config: ScoreStabilityConfig,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            with recent_dates as (
                select trade_date
                from (
                    select distinct score.trade_date
                    from daily_linear_factor_score score
                    where score.calculation_run_id = %s
                      and score.trade_date <= %s
                    order by score.trade_date desc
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
                where score.calculation_run_id = %s
                group by score.ts_code
                having count(*) = %s
            ),
            eligible as (
                select
                    current_score.ts_code,
                    current_score.model_score as raw_score,
                    smoothed.smoothed_score,
                    smoothed.smoothing_observations,
                    signal_bar.amount as signal_amount_cny,
                    label.entry_date,
                    label.exit_10_date as exit_date,
                    label.label_10_available_date
                        as evaluation_available_date,
                    label.forward_return_10
                from daily_linear_factor_score current_score
                join smoothed using (ts_code)
                join daily_forward_return_label label
                  on label.ts_code = current_score.ts_code
                 and label.factor_trade_date = current_score.trade_date
                join daily_bar signal_bar
                  on signal_bar.ts_code = current_score.ts_code
                 and signal_bar.trade_date = current_score.trade_date
                where current_score.calculation_run_id = %s
                  and current_score.trade_date = %s
                  and signal_bar.amount >= %s
                  and label.entry_hfq_open is not null
                  and label.exit_10_date is not null
                  and label.label_10_available_date is not null
                  and label.forward_return_10 is not null
            )
            select
                eligible.*,
                row_number() over (
                    order by raw_score desc, ts_code
                )::integer as raw_rank,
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
                base_run_id,
                trade_date,
                config.minimum_signal_amount_cny,
            ),
        ).fetchall()
        return cast(list[dict[str, Any]], rows)

    def _evaluate_variants(
        self,
        connection: Any,
        run_id: UUID,
        base_run_id: UUID,
        dates: list[date],
        config: ScoreStabilityConfig,
    ) -> tuple[int, int]:
        connection.execute(
            "delete from score_stability_rebalance_evaluation where run_id=%s",
            (run_id,),
        )
        connection.execute(
            "delete from score_stability_rebalance_constituent where run_id=%s",
            (run_id,),
        )
        connection.commit()
        previous: dict[str, set[str]] = {
            RAW_VARIANT: set(),
            SMOOTHED_VARIANT: set(),
            CAPPED_VARIANT: set(),
        }
        rebalance_rows: list[tuple[Any, ...]] = []
        constituent_rows: list[tuple[Any, ...]] = []

        for index, trade_date in enumerate(dates, start=1):
            candidates = self._candidates(connection, base_run_id, trade_date, config)
            if len(candidates) < config.target_size:
                raise ScoreStabilityError(
                    f"{trade_date.isoformat()}满足约束的候选证券不足目标持仓数"
                )
            by_code = {str(item["ts_code"]): item for item in candidates}
            raw_selection = sorted(candidates, key=lambda item: int(item["raw_rank"]))[
                : config.target_size
            ]
            smoothed_selection = candidates[: config.target_size]

            capped_previous = previous[CAPPED_VARIANT]
            forced_codes = {code for code in capped_previous if code not in by_code}
            if not capped_previous:
                capped_selection = smoothed_selection
                capped_retained: set[str] = set()
            else:
                eligible_previous = sorted(
                    (by_code[code] for code in capped_previous if code in by_code),
                    key=lambda item: int(item["smoothed_rank"]),
                )
                replacement_count = max(config.max_replacements, len(forced_codes))
                retained_target = max(0, config.target_size - replacement_count)
                retained = eligible_previous[:retained_target]
                capped_retained = {str(item["ts_code"]) for item in retained}
                capped_selection = list(retained)
                for item in candidates:
                    if len(capped_selection) >= config.target_size:
                        break
                    if str(item["ts_code"]) not in capped_retained:
                        capped_selection.append(item)

            selections = {
                RAW_VARIANT: raw_selection,
                SMOOTHED_VARIANT: smoothed_selection,
                CAPPED_VARIANT: capped_selection,
            }
            for variant, selected in selections.items():
                current_codes = {str(item["ts_code"]) for item in selected}
                overlap = len(previous[variant] & current_codes)
                turnover = 1.0 if not previous[variant] else 1.0 - overlap / len(current_codes)
                gross_return = sum(float(item["forward_return_10"]) for item in selected) / len(
                    selected
                )
                friction_cost = turnover * config.round_trip_cost_bps / 10_000.0
                entry_date = max(item["entry_date"] for item in selected)
                exit_date = max(item["exit_date"] for item in selected)
                available_date = max(item["evaluation_available_date"] for item in selected)
                forced_exit_count = len(forced_codes) if variant == CAPPED_VARIANT else 0
                rebalance_rows.append(
                    (
                        run_id,
                        variant,
                        trade_date.year,
                        trade_date,
                        entry_date,
                        exit_date,
                        available_date,
                        len(selected),
                        overlap,
                        forced_exit_count,
                        turnover,
                        gross_return,
                        friction_cost,
                        gross_return - friction_cost,
                    )
                )
                for item in selected:
                    code = str(item["ts_code"])
                    if variant == RAW_VARIANT:
                        reason = "raw_rank"
                    elif variant == SMOOTHED_VARIANT:
                        reason = "smoothed_rank"
                    elif not previous[variant]:
                        reason = "initial"
                    elif code in capped_retained:
                        reason = "retained"
                    else:
                        reason = "cap_replacement"
                    constituent_rows.append(
                        (
                            run_id,
                            variant,
                            trade_date.year,
                            trade_date,
                            code,
                            item["raw_rank"],
                            item["smoothed_rank"],
                            reason,
                            item["raw_score"],
                            item["smoothed_score"],
                            item["smoothing_observations"],
                            item["signal_amount_cny"],
                            item["entry_date"],
                            item["exit_date"],
                            item["evaluation_available_date"],
                            item["forward_return_10"],
                        )
                    )
                previous[variant] = current_codes

            if index % 20 == 0:
                self._set_progress(
                    connection,
                    run_id,
                    "evaluating_score_stability",
                    min(80, 10 + round(index / len(dates) * 70)),
                )

        cursor = connection.cursor()
        cursor.executemany(
            """
            insert into score_stability_rebalance_constituent(
                run_id, variant, fold_year, signal_trade_date,
                ts_code, raw_rank, smoothed_rank, selection_reason,
                raw_score, smoothed_score, smoothing_observations,
                signal_amount_cny, entry_date, exit_date,
                evaluation_available_date, forward_return_10
            )
            values (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            constituent_rows,
        )
        cursor.executemany(
            """
            insert into score_stability_rebalance_evaluation(
                run_id, variant, fold_year, signal_trade_date,
                entry_date, exit_date, evaluation_available_date,
                selected_count, overlap_count, forced_exit_count,
                one_way_turnover, gross_return, friction_cost, net_return
            )
            values (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            """,
            rebalance_rows,
        )
        connection.commit()
        return len(rebalance_rows), len(constituent_rows)

    def _summarize(self, connection: Any, run_id: UUID) -> None:
        connection.execute(
            "delete from score_stability_period_metric where run_id=%s",
            (run_id,),
        )
        for fold_expression, fold_group in (
            ("'wf_' || fold_year::text", ", fold_year"),
            ("'aggregate'", ""),
        ):
            connection.execute(
                f"""
                insert into score_stability_period_metric(
                    run_id, variant, fold_label, fold_start, fold_end,
                    rebalance_count, average_selected_count,
                    average_one_way_turnover, mean_gross_return,
                    mean_net_return, cumulative_gross_return,
                    cumulative_net_return, positive_net_return_ratio,
                    worst_net_return
                )
                select
                    run_id, variant, {fold_expression},
                    min(signal_trade_date), max(signal_trade_date),
                    count(*)::integer,
                    avg(selected_count)::double precision,
                    avg(one_way_turnover)::double precision,
                    avg(gross_return)::double precision,
                    avg(net_return)::double precision,
                    (exp(sum(ln(1 + gross_return))) - 1)::double precision,
                    (exp(sum(ln(1 + net_return))) - 1)::double precision,
                    avg(case when net_return > 0 then 1.0 else 0.0 end)
                        ::double precision,
                    min(net_return)::double precision
                from score_stability_rebalance_evaluation
                where run_id = %s
                  and gross_return > -1
                  and net_return > -1
                group by run_id, variant{fold_group}
                """,
                (run_id,),
            )
        connection.commit()

    def _shadow_gate(
        self,
        connection: Any,
        run_id: UUID,
        config: ScoreStabilityConfig,
    ) -> bool:
        row = connection.execute(
            """
            with aggregate as (
                select *
                from score_stability_period_metric
                where run_id=%s and fold_label='aggregate'
            ),
            positive_folds as (
                select count(*)::integer as fold_count
                from score_stability_period_metric
                where run_id=%s
                  and variant=%s
                  and fold_label <> 'aggregate'
                  and mean_net_return > 0
            ),
            cap_breaches as (
                select count(*)::integer as breach_count
                from (
                    select
                        evaluation.*,
                        row_number() over (
                            order by signal_trade_date
                        ) as sequence_number
                    from score_stability_rebalance_evaluation evaluation
                    where run_id=%s and variant=%s
                ) sequenced
                where sequence_number > 1
                  and one_way_turnover >
                    %s::double precision / %s::double precision + 1e-12
            )
            select
                capped.average_one_way_turnover as capped_turnover,
                smoothed.average_one_way_turnover as smoothed_turnover,
                capped.mean_net_return,
                capped.cumulative_net_return,
                capped.positive_net_return_ratio,
                positive_folds.fold_count,
                cap_breaches.breach_count
            from aggregate capped
            join aggregate smoothed on smoothed.variant=%s
            cross join positive_folds
            cross join cap_breaches
            where capped.variant=%s
            """,
            (
                run_id,
                run_id,
                CAPPED_VARIANT,
                run_id,
                CAPPED_VARIANT,
                config.max_replacements,
                config.target_size,
                SMOOTHED_VARIANT,
                CAPPED_VARIANT,
            ),
        ).fetchone()
        if row is None:
            return False
        return bool(
            float(row["capped_turnover"]) <= 0.25
            and float(row["capped_turnover"]) <= float(row["smoothed_turnover"]) * 0.40
            and float(row["mean_net_return"]) > 0
            and float(row["cumulative_net_return"]) > 0
            and float(row["positive_net_return_ratio"]) > 0.5
            and int(row["fold_count"]) >= 4
            and int(row["breach_count"]) == 0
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
            update score_stability_model_run
            set stage=%s, progress_percent=%s where id=%s
            """,
            (stage, progress, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update score_stability_model_run
                    set status='failed', governance_status='draft',
                        stage='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:500]}", run_id),
                )
                connection.commit()
        except Exception:
            return
