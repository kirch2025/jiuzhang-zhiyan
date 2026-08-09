from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-factor-score-v1.0.0"
PREPROCESSING_VERSION = "jz-factor-research-v1.0.0"
PRIMARY_HORIZON = 20
HORIZONS = (5, 10, 20)
MINIMUM_HALF_DAYS = 500
MINIMUM_ABS_HALF_RANK_IC = 0.01
FACTOR_SCORE_COLUMNS = {
    "momentum_20": "momentum_20_neutralized",
    "reversal_5": "reversal_5_neutralized",
    "volatility_20": "volatility_20_neutralized",
    "liquidity_20": "liquidity_20_neutralized",
    "size_log_mv": "size_log_mv_neutralized",
}


class LinearModelError(RuntimeError):
    """Raised when the governed linear baseline cannot be calculated."""


@dataclass(frozen=True)
class LinearModelConfig:
    train_start: date
    train_end: date
    train_half_a_end: date
    validation_start: date
    validation_end: date
    test_start: date
    test_end: date
    minimum_signal_amount_cny: int = 20_000_000
    top_n: int = 100
    rebalance_interval_days: int = 5
    round_trip_cost_bps: float = 30.0

    def validate(self) -> None:
        ordered = (
            self.train_start
            <= self.train_half_a_end
            < self.train_end
            < self.validation_start
            <= self.validation_end
            < self.test_start
            <= self.test_end
        )
        if not ordered:
            raise LinearModelError("训练、验证和测试区间必须严格按时间顺序隔离")
        if self.minimum_signal_amount_cny <= 0:
            raise LinearModelError("最低信号日成交额必须大于0")
        if self.top_n < 20:
            raise LinearModelError("TopN不得少于20")
        if self.rebalance_interval_days < 1:
            raise LinearModelError("调仓间隔不得少于1个交易日")
        if self.round_trip_cost_bps < 0:
            raise LinearModelError("摩擦成本不得为负数")


class LinearFactorModelService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: LinearModelConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into linear_factor_model_run(
                    id, model_version, status, governance_status,
                    stage, progress_percent, preprocessing_version,
                    primary_horizon_days,
                    train_start, train_end, train_half_a_end,
                    validation_start, validation_end,
                    test_start, test_end,
                    minimum_signal_amount_cny, top_n,
                    rebalance_interval_days, round_trip_cost_bps,
                    configuration
                )
                values (
                    %s, %s, 'running', 'draft', 'prepared', 0, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    jsonb_build_object(
                        'weight_method', 'equal_signed_train_rank_ic',
                        'direction_gate', 'two_train_halves_same_sign',
                        'minimum_half_days', %s,
                        'minimum_abs_half_rank_ic', %s,
                        'score_standardization', 'cross_sectional_zscore',
                        'validation_used_for_weight_fit', false,
                        'test_used_for_weight_fit', false,
                        'historical_st_filter', false,
                        'historical_price_limit_filter', false
                    )
                )
                """,
                (
                    run_id,
                    MODEL_VERSION,
                    PREPROCESSING_VERSION,
                    PRIMARY_HORIZON,
                    config.train_start,
                    config.train_end,
                    config.train_half_a_end,
                    config.validation_start,
                    config.validation_end,
                    config.test_start,
                    config.test_end,
                    config.minimum_signal_amount_cny,
                    config.top_n,
                    config.rebalance_interval_days,
                    config.round_trip_cost_bps,
                    MINIMUM_HALF_DAYS,
                    MINIMUM_ABS_HALF_RANK_IC,
                ),
            )
            connection.commit()
        return run_id

    def run(self, run_id: UUID, config: LinearModelConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_linear_factor_model_v1'))"
                )
                try:
                    included_count = self._learn_weights(connection, run_id, config)
                    if included_count < 2:
                        raise LinearModelError("训练期方向门禁后可用因子少于2个")
                    self._set_progress(
                        connection,
                        run_id,
                        stage="weights_frozen_from_train",
                        progress=15,
                    )

                    scored_count = self._build_scores(connection, run_id)
                    connection.execute("analyze daily_linear_factor_score")
                    connection.commit()
                    self._set_progress(
                        connection,
                        run_id,
                        stage="scores_calculated",
                        progress=45,
                        scored_count=scored_count,
                    )

                    evaluation_count = self._evaluate(connection, run_id, config)
                    self._summarize_periods(connection, run_id)
                    self._set_progress(
                        connection,
                        run_id,
                        stage="period_metrics_calculated",
                        progress=75,
                        evaluation_count=evaluation_count,
                    )

                    rebalance_count = self._evaluate_rebalances(connection, run_id, config)
                    self._summarize_portfolios(connection, run_id)
                    validation_passed = self._validation_gate(connection, run_id)
                    governance_status = "candidate" if validation_passed else "rejected"
                    connection.execute(
                        """
                        update linear_factor_model_run
                        set status = 'succeeded',
                            governance_status = %s,
                            stage = 'completed',
                            progress_percent = 100,
                            scored_row_count = %s,
                            evaluation_row_count = %s,
                            rebalance_row_count = %s,
                            validation_gate_passed = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (
                            governance_status,
                            scored_count,
                            evaluation_count,
                            rebalance_count,
                            validation_passed,
                            run_id,
                        ),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_linear_factor_model_v1'))"
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def resume_after_evaluation(self, run_id: UUID, config: LinearModelConfig) -> None:
        """Resume a run whose scores and period evaluations are committed."""
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_linear_factor_model_v1'))"
                )
                try:
                    connection.execute(
                        """
                        update linear_factor_model_run
                        set status = 'running',
                            governance_status = 'draft',
                            stage = 'resuming_rebalance_diagnostics',
                            progress_percent = 75,
                            error_message = null,
                            completed_at = null
                        where id = %s
                        """,
                        (run_id,),
                    )
                    connection.commit()
                    rebalance_count = self._evaluate_rebalances(connection, run_id, config)
                    self._summarize_portfolios(connection, run_id)
                    validation_passed = self._validation_gate(connection, run_id)
                    governance_status = "candidate" if validation_passed else "rejected"
                    connection.execute(
                        """
                        update linear_factor_model_run
                        set status = 'succeeded',
                            governance_status = %s,
                            stage = 'completed',
                            progress_percent = 100,
                            rebalance_row_count = %s,
                            validation_gate_passed = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (
                            governance_status,
                            rebalance_count,
                            validation_passed,
                            run_id,
                        ),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_linear_factor_model_v1'))"
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def _learn_weights(
        self,
        connection: Any,
        run_id: UUID,
        config: LinearModelConfig,
    ) -> int:
        connection.execute(
            "delete from linear_factor_model_weight where run_id = %s",
            (run_id,),
        )
        connection.execute(
            """
            with factor_list as (
                select factor_code
                from factor_definition
                where status = 'active'
            ),
            half_a as (
                select
                    factor_code,
                    count(*)::integer as observation_days,
                    avg(rank_ic)::double precision as mean_rank_ic
                from factor_daily_evaluation
                where horizon_days = %s
                  and trade_date between %s and %s
                group by factor_code
            ),
            half_b as (
                select
                    factor_code,
                    count(*)::integer as observation_days,
                    avg(rank_ic)::double precision as mean_rank_ic
                from factor_daily_evaluation
                where horizon_days = %s
                  and trade_date > %s
                  and trade_date <= %s
                group by factor_code
            ),
            governed as (
                select
                    factors.factor_code,
                    coalesce(half_a.observation_days, 0) as half_a_days,
                    half_a.mean_rank_ic as half_a_rank_ic,
                    coalesce(half_b.observation_days, 0) as half_b_days,
                    half_b.mean_rank_ic as half_b_rank_ic,
                    (
                        coalesce(half_a.observation_days, 0) >= %s
                        and coalesce(half_b.observation_days, 0) >= %s
                        and abs(coalesce(half_a.mean_rank_ic, 0)) >= %s
                        and abs(coalesce(half_b.mean_rank_ic, 0)) >= %s
                        and sign(half_a.mean_rank_ic)
                            = sign(half_b.mean_rank_ic)
                    ) as included
                from factor_list factors
                left join half_a using (factor_code)
                left join half_b using (factor_code)
            )
            insert into linear_factor_model_weight(
                run_id, factor_code,
                train_half_a_days, train_half_a_mean_rank_ic,
                train_half_b_days, train_half_b_mean_rank_ic,
                included, learned_sign, weight, exclusion_reason
            )
            select
                %s,
                factor_code,
                half_a_days,
                half_a_rank_ic,
                half_b_days,
                half_b_rank_ic,
                included,
                case
                    when included and half_a_rank_ic > 0 then 1
                    when included and half_a_rank_ic < 0 then -1
                end,
                0,
                case
                    when included then null
                    when half_a_days < %s or half_b_days < %s
                        then 'insufficient_train_observations'
                    when abs(coalesce(half_a_rank_ic, 0)) < %s
                      or abs(coalesce(half_b_rank_ic, 0)) < %s
                        then 'weak_train_rank_ic'
                    else 'train_half_direction_inconsistent'
                end
            from governed
            """,
            (
                PRIMARY_HORIZON,
                config.train_start,
                config.train_half_a_end,
                PRIMARY_HORIZON,
                config.train_half_a_end,
                config.train_end,
                MINIMUM_HALF_DAYS,
                MINIMUM_HALF_DAYS,
                MINIMUM_ABS_HALF_RANK_IC,
                MINIMUM_ABS_HALF_RANK_IC,
                run_id,
                MINIMUM_HALF_DAYS,
                MINIMUM_HALF_DAYS,
                MINIMUM_ABS_HALF_RANK_IC,
                MINIMUM_ABS_HALF_RANK_IC,
            ),
        )
        row = connection.execute(
            """
            select count(*)::integer as included_count
            from linear_factor_model_weight
            where run_id = %s and included = true
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            raise LinearModelError("无法读取训练期因子方向结果")
        included_count = int(row["included_count"])
        if included_count:
            connection.execute(
                """
                update linear_factor_model_weight
                set weight = learned_sign::double precision / %s
                where run_id = %s and included = true
                """,
                (included_count, run_id),
            )
        connection.commit()
        return included_count

    def _build_scores(self, connection: Any, run_id: UUID) -> int:
        weights = connection.execute(
            """
            select factor_code, weight
            from linear_factor_model_weight
            where run_id = %s and included = true
            order by factor_code
            """,
            (run_id,),
        ).fetchall()
        terms: list[str] = []
        for row in weights:
            factor_code = str(row["factor_code"])
            column = FACTOR_SCORE_COLUMNS.get(factor_code)
            if column is None:
                raise LinearModelError(f"未注册的线性基线因子：{factor_code}")
            weight = float(row["weight"])
            terms.append(f"({weight:.17g} * processed.{column})")
        if not terms:
            raise LinearModelError("没有通过训练期门禁的因子")
        raw_expression = " + ".join(terms)

        connection.execute(
            "delete from daily_linear_factor_score where model_version = %s",
            (MODEL_VERSION,),
        )
        cursor = connection.execute(
            f"""
            with raw as materialized (
                select
                    processed.ts_code,
                    processed.trade_date,
                    processed.signal_available_date,
                    ({raw_expression})::double precision as raw_score
                from daily_factor_processed processed
                where processed.preprocessing_version = %s
            ),
            moments as (
                select
                    trade_date,
                    avg(raw_score) as mean_score,
                    stddev_samp(raw_score) as stddev_score
                from raw
                group by trade_date
            )
            insert into daily_linear_factor_score(
                model_version, ts_code, trade_date,
                signal_available_date, raw_score, model_score,
                calculation_run_id, preprocessing_version, calculated_at
            )
            select
                %s,
                raw.ts_code,
                raw.trade_date,
                raw.signal_available_date,
                raw.raw_score,
                (
                    (raw.raw_score - moments.mean_score)
                    / moments.stddev_score
                )::double precision,
                %s,
                %s,
                clock_timestamp()
            from raw
            join moments using (trade_date)
            where moments.stddev_score > 0
            """,
            (
                PREPROCESSING_VERSION,
                MODEL_VERSION,
                run_id,
                PREPROCESSING_VERSION,
            ),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _evaluate(
        self,
        connection: Any,
        run_id: UUID,
        config: LinearModelConfig,
    ) -> int:
        connection.execute(
            "delete from linear_factor_model_daily_evaluation where run_id = %s",
            (run_id,),
        )
        connection.commit()
        total = 0
        for horizon in HORIZONS:
            return_column = f"forward_return_{horizon}"
            available_column = f"label_{horizon}_available_date"
            cursor = connection.execute(
                f"""
                with base as (
                    select
                        score.ts_code,
                        score.trade_date,
                        score.model_score,
                        label.{return_column} as forward_return,
                        label.{available_column} as evaluation_available_date,
                        case
                            when score.trade_date between %s and %s
                                then 'train'
                            when score.trade_date between %s and %s
                                then 'validation'
                            when score.trade_date between %s and %s
                                then 'test'
                        end as period
                    from daily_linear_factor_score score
                    join daily_forward_return_label label
                      on label.ts_code = score.ts_code
                     and label.factor_trade_date = score.trade_date
                    where score.calculation_run_id = %s
                      and label.{return_column} is not null
                      and label.{available_column} is not null
                ),
                ranked as (
                    select
                        base.*,
                        rank() over (
                            partition by period, trade_date
                            order by model_score
                        ) + (
                            count(*) over (
                                partition by period, trade_date, model_score
                            ) - 1
                        ) / 2.0 as score_rank,
                        rank() over (
                            partition by period, trade_date
                            order by forward_return
                        ) + (
                            count(*) over (
                                partition by period, trade_date, forward_return
                            ) - 1
                        ) / 2.0 as return_rank,
                        ntile(5) over (
                            partition by period, trade_date
                            order by model_score, ts_code
                        ) as quantile
                    from base
                    where period is not null
                ),
                aggregated as (
                    select
                        period,
                        trade_date,
                        max(evaluation_available_date)
                            as evaluation_available_date,
                        count(*)::integer as sample_count,
                        corr(model_score, forward_return) as ic,
                        corr(score_rank, return_rank) as rank_ic,
                        avg(forward_return) filter (where quantile = 1)
                            as q1_return,
                        avg(forward_return) filter (where quantile = 2)
                            as q2_return,
                        avg(forward_return) filter (where quantile = 3)
                            as q3_return,
                        avg(forward_return) filter (where quantile = 4)
                            as q4_return,
                        avg(forward_return) filter (where quantile = 5)
                            as q5_return
                    from ranked
                    group by period, trade_date
                    having count(*) >= 20
                )
                insert into linear_factor_model_daily_evaluation(
                    run_id, period, trade_date, horizon_days,
                    evaluation_available_date, sample_count,
                    ic, rank_ic, q1_return, q2_return, q3_return,
                    q4_return, q5_return, long_short_return, calculated_at
                )
                select
                    %s,
                    period,
                    trade_date,
                    %s,
                    evaluation_available_date,
                    sample_count,
                    ic,
                    rank_ic,
                    q1_return,
                    q2_return,
                    q3_return,
                    q4_return,
                    q5_return,
                    q5_return - q1_return,
                    clock_timestamp()
                from aggregated
                """,
                (
                    config.train_start,
                    config.train_end,
                    config.validation_start,
                    config.validation_end,
                    config.test_start,
                    config.test_end,
                    run_id,
                    run_id,
                    horizon,
                ),
            )
            connection.commit()
            total += max(int(cursor.rowcount), 0)
        return total

    def _summarize_periods(self, connection: Any, run_id: UUID) -> None:
        connection.execute(
            "delete from linear_factor_model_period_metric where run_id = %s",
            (run_id,),
        )
        connection.execute(
            """
            insert into linear_factor_model_period_metric(
                run_id, period, horizon_days,
                evaluated_trade_days, average_sample_count,
                mean_ic, icir, mean_rank_ic, rank_icir,
                positive_rank_ic_ratio, mean_q1_return, mean_q5_return,
                mean_long_short_return, earliest_trade_date,
                latest_trade_date, calculated_at
            )
            select
                run_id,
                period,
                horizon_days,
                count(*)::integer,
                avg(sample_count)::double precision,
                avg(ic)::double precision,
                (
                    avg(ic) / nullif(stddev_samp(ic), 0)
                )::double precision,
                avg(rank_ic)::double precision,
                (
                    avg(rank_ic) / nullif(stddev_samp(rank_ic), 0)
                )::double precision,
                avg(
                    case when rank_ic > 0 then 1.0 else 0.0 end
                )::double precision,
                avg(q1_return)::double precision,
                avg(q5_return)::double precision,
                avg(long_short_return)::double precision,
                min(trade_date),
                max(trade_date),
                clock_timestamp()
            from linear_factor_model_daily_evaluation
            where run_id = %s
            group by run_id, period, horizon_days
            """,
            (run_id,),
        )
        connection.commit()

    def _evaluate_rebalances(
        self,
        connection: Any,
        run_id: UUID,
        config: LinearModelConfig,
    ) -> int:
        connection.execute(
            """
            delete from linear_factor_model_rebalance_evaluation
            where run_id = %s
            """,
            (run_id,),
        )
        connection.execute(
            """
            delete from linear_factor_model_rebalance_constituent
            where run_id = %s
            """,
            (run_id,),
        )
        connection.execute(
            """
            with period_dates as (
                select
                    period,
                    trade_date,
                    row_number() over (
                        partition by period order by trade_date
                    ) as period_day_number
                from (
                    select distinct
                        case
                            when score.trade_date between %s and %s
                                then 'validation'
                            when score.trade_date between %s and %s
                                then 'test'
                        end as period,
                        score.trade_date
                    from daily_linear_factor_score score
                    where score.calculation_run_id = %s
                      and (
                        score.trade_date between %s and %s
                        or score.trade_date between %s and %s
                      )
                ) dates
                where period is not null
            ),
            rebalance_dates as (
                select
                    period,
                    trade_date,
                    lag(trade_date) over (
                        partition by period order by trade_date
                    ) as previous_trade_date
                from period_dates
                where mod(period_day_number - 1, %s) = 0
            ),
            ranked_candidates as (
                select
                    dates.period,
                    dates.trade_date,
                    dates.previous_trade_date,
                    score.ts_code,
                    score.model_score,
                    label.entry_date,
                    label.exit_5_date,
                    label.label_5_available_date,
                    label.forward_return_5,
                    signal_bar.amount as signal_amount_cny,
                    row_number() over (
                        partition by dates.period, dates.trade_date
                        order by score.model_score desc, score.ts_code
                    ) as selection_rank
                from rebalance_dates dates
                join daily_linear_factor_score score
                  on score.trade_date = dates.trade_date
                 and score.calculation_run_id = %s
                join daily_forward_return_label label
                  on label.ts_code = score.ts_code
                 and label.factor_trade_date = score.trade_date
                join daily_bar signal_bar
                  on signal_bar.ts_code = score.ts_code
                 and signal_bar.trade_date = score.trade_date
                where signal_bar.amount >= %s
                  and label.entry_hfq_open is not null
                  and label.forward_return_5 is not null
                  and label.exit_5_date is not null
                  and label.label_5_available_date is not null
            )
            insert into linear_factor_model_rebalance_constituent(
                run_id, period, signal_trade_date, ts_code,
                selection_rank, model_score, signal_amount_cny,
                entry_date, exit_date, evaluation_available_date,
                forward_return_5, calculated_at
            )
            select
                %s,
                period,
                trade_date,
                ts_code,
                selection_rank,
                model_score,
                signal_amount_cny,
                entry_date,
                exit_5_date,
                label_5_available_date,
                forward_return_5,
                clock_timestamp()
            from ranked_candidates
            where selection_rank <= %s
            """,
            (
                config.validation_start,
                config.validation_end,
                config.test_start,
                config.test_end,
                run_id,
                config.validation_start,
                config.validation_end,
                config.test_start,
                config.test_end,
                config.rebalance_interval_days,
                run_id,
                config.minimum_signal_amount_cny,
                run_id,
                config.top_n,
            ),
        )
        connection.commit()

        cursor = connection.execute(
            """
            with portfolio_dates as (
                select
                    period,
                    signal_trade_date,
                    lag(signal_trade_date) over (
                        partition by period order by signal_trade_date
                    ) as previous_trade_date
                from (
                    select distinct period, signal_trade_date
                    from linear_factor_model_rebalance_constituent
                    where run_id = %s
                ) dates
            ),
            portfolios as (
                select
                    dates.period,
                    dates.signal_trade_date,
                    dates.previous_trade_date,
                    max(holding.entry_date) as entry_date,
                    max(holding.exit_date) as exit_date,
                    max(holding.evaluation_available_date)
                        as evaluation_available_date,
                    count(*)::integer as selected_count,
                    avg(holding.forward_return_5)::double precision
                        as gross_return
                from portfolio_dates dates
                join linear_factor_model_rebalance_constituent holding
                  on holding.run_id = %s
                 and holding.period = dates.period
                 and holding.signal_trade_date = dates.signal_trade_date
                group by
                    dates.period,
                    dates.signal_trade_date,
                    dates.previous_trade_date
            ),
            holding_overlap as (
                select
                    dates.period,
                    dates.signal_trade_date,
                    count(previous.ts_code)::integer as overlap_count
                from portfolio_dates dates
                join linear_factor_model_rebalance_constituent current
                  on current.run_id = %s
                 and current.period = dates.period
                 and current.signal_trade_date = dates.signal_trade_date
                left join linear_factor_model_rebalance_constituent previous
                  on previous.run_id = current.run_id
                 and previous.period = current.period
                 and previous.signal_trade_date = dates.previous_trade_date
                 and previous.ts_code = current.ts_code
                group by dates.period, dates.signal_trade_date
            ),
            turnover_inputs as (
                select
                    portfolios.*,
                    holding_overlap.overlap_count,
                    previous.selected_count as previous_selected_count,
                    case
                        when portfolios.previous_trade_date is null then 1.0
                        when previous.selected_count is null then 1.0
                        else 0.5 * (
                            holding_overlap.overlap_count * abs(
                                1.0 / portfolios.selected_count
                                - 1.0 / previous.selected_count
                            )
                            + (
                                portfolios.selected_count
                                - holding_overlap.overlap_count
                            )::double precision
                                / portfolios.selected_count
                            + (
                                previous.selected_count
                                - holding_overlap.overlap_count
                            )::double precision
                                / previous.selected_count
                        )
                    end as one_way_turnover
                from portfolios
                join holding_overlap using (period, signal_trade_date)
                left join portfolios previous
                  on previous.period = portfolios.period
                 and previous.signal_trade_date =
                        portfolios.previous_trade_date
            )
            insert into linear_factor_model_rebalance_evaluation(
                run_id, period, signal_trade_date,
                entry_date, exit_date, evaluation_available_date,
                selected_count, overlap_count, one_way_turnover,
                gross_return, friction_cost, net_return,
                minimum_signal_amount_cny, top_n,
                round_trip_cost_bps, calculated_at
            )
            select
                %s,
                period,
                signal_trade_date,
                entry_date,
                exit_date,
                evaluation_available_date,
                selected_count,
                overlap_count,
                one_way_turnover,
                gross_return,
                one_way_turnover * %s / 10000.0,
                gross_return - one_way_turnover * %s / 10000.0,
                %s,
                %s,
                %s,
                clock_timestamp()
            from turnover_inputs
            """,
            (
                run_id,
                run_id,
                run_id,
                run_id,
                config.round_trip_cost_bps,
                config.round_trip_cost_bps,
                config.minimum_signal_amount_cny,
                config.top_n,
                config.round_trip_cost_bps,
            ),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _summarize_portfolios(self, connection: Any, run_id: UUID) -> None:
        connection.execute(
            "delete from linear_factor_model_portfolio_metric where run_id = %s",
            (run_id,),
        )
        connection.execute(
            """
            insert into linear_factor_model_portfolio_metric(
                run_id, period, rebalance_count,
                average_selected_count, average_one_way_turnover,
                mean_gross_return, mean_net_return,
                cumulative_gross_return, cumulative_net_return,
                positive_net_return_ratio, worst_net_return, calculated_at
            )
            select
                run_id,
                period,
                count(*)::integer,
                avg(selected_count)::double precision,
                avg(one_way_turnover)::double precision,
                avg(gross_return)::double precision,
                avg(net_return)::double precision,
                (
                    exp(sum(ln(1 + gross_return))) - 1
                )::double precision,
                (
                    exp(sum(ln(1 + net_return))) - 1
                )::double precision,
                avg(
                    case when net_return > 0 then 1.0 else 0.0 end
                )::double precision,
                min(net_return)::double precision,
                clock_timestamp()
            from linear_factor_model_rebalance_evaluation
            where run_id = %s
              and gross_return > -1
              and net_return > -1
            group by run_id, period
            """,
            (run_id,),
        )
        connection.commit()

    def _validation_gate(self, connection: Any, run_id: UUID) -> bool:
        row = connection.execute(
            """
            select
                metric.mean_rank_ic,
                metric.positive_rank_ic_ratio,
                metric.mean_long_short_return,
                portfolio.mean_net_return
            from linear_factor_model_period_metric metric
            join linear_factor_model_portfolio_metric portfolio
              on portfolio.run_id = metric.run_id
             and portfolio.period = metric.period
            where metric.run_id = %s
              and metric.period = 'validation'
              and metric.horizon_days = %s
            """,
            (run_id, PRIMARY_HORIZON),
        ).fetchone()
        if row is None:
            return False
        values = (
            row["mean_rank_ic"],
            row["positive_rank_ic_ratio"],
            row["mean_long_short_return"],
            row["mean_net_return"],
        )
        if any(value is None for value in values):
            return False
        return bool(
            float(row["mean_rank_ic"]) > 0
            and float(row["positive_rank_ic_ratio"]) > 0.5
            and float(row["mean_long_short_return"]) > 0
            and float(row["mean_net_return"]) > 0
        )

    def _set_progress(
        self,
        connection: Any,
        run_id: UUID,
        *,
        stage: str,
        progress: int,
        scored_count: int | None = None,
        evaluation_count: int | None = None,
    ) -> None:
        connection.execute(
            """
            update linear_factor_model_run
            set stage = %s,
                progress_percent = %s,
                scored_row_count = coalesce(%s, scored_row_count),
                evaluation_row_count =
                    coalesce(%s, evaluation_row_count)
            where id = %s
            """,
            (
                stage,
                progress,
                scored_count,
                evaluation_count,
                run_id,
            ),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update linear_factor_model_run
                    set status = 'failed',
                        governance_status = 'draft',
                        stage = 'failed',
                        error_message = %s,
                        completed_at = clock_timestamp()
                    where id = %s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:500]}", run_id),
                )
                connection.commit()
        except Exception:
            return
