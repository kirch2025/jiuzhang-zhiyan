from datetime import date
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

PREPROCESSING_VERSION = "jz-factor-research-v1.0.0"
MAD_SCALE = 4.4478
HORIZONS = (5, 10, 20)
FACTOR_COLUMNS = {
    "momentum_20": "momentum_20",
    "reversal_5": "reversal_5",
    "volatility_20": "volatility_20",
    "liquidity_20": "liquidity_20",
    "size_log_mv": "size_log_mv",
}


class FactorResearchError(RuntimeError):
    """Raised when factor research preprocessing cannot be prepared."""


class FactorResearchService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, start_date: date, end_date: date) -> UUID:
        if start_date > end_date:
            raise FactorResearchError("开始日期不得晚于结束日期")

        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into factor_research_run(
                    id, status, stage, progress_percent,
                    requested_start, requested_end, preprocessing_version
                )
                values (%s, 'running', 'prepared', 0, %s, %s, %s)
                """,
                (run_id, start_date, end_date, PREPROCESSING_VERSION),
            )
            connection.commit()
        return run_id

    def run(
        self,
        run_id: UUID,
        start_date: date,
        end_date: date,
        *,
        resume_after_merge: bool = False,
    ) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                if (end_date - start_date).days <= 10:
                    connection.execute("set statement_timeout = '180s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_factor_research_v1'))"
                )
                try:
                    if resume_after_merge:
                        connection.execute(
                            """
                            update factor_research_run
                            set status = 'running',
                                stage = 'refreshing_planner_statistics',
                                progress_percent = 55,
                                error_message = null,
                                completed_at = null
                            where id = %s
                            """,
                            (run_id,),
                        )
                        processed_row = connection.execute(
                            """
                            select count(*) as row_count
                            from daily_factor_processed
                            where calculation_run_id = %s
                              and trade_date between %s and %s
                            """,
                            (run_id, start_date, end_date),
                        ).fetchone()
                        if processed_row is None:
                            raise FactorResearchError("无法读取已合并的因子预处理样本")
                        processed_count = int(processed_row["row_count"])
                        connection.commit()
                    else:
                        processed_count = self._stage_all_factors(
                            connection, run_id, start_date, end_date
                        )
                        self._set_progress(
                            connection,
                            run_id,
                            stage="cross_section_staged",
                            progress=45,
                            processed_count=processed_count,
                        )
                        self._merge_staged_factors(connection, run_id, start_date, end_date)
                        self._set_progress(
                            connection,
                            run_id,
                            stage="cross_section_merged",
                            progress=55,
                        )

                    connection.execute("analyze daily_factor_processed")
                    connection.commit()
                    self._calculate_labels(connection, run_id, start_date, end_date)
                    self._set_progress(
                        connection,
                        run_id,
                        stage="forward_returns_labeled",
                        progress=65,
                    )
                    connection.execute("analyze daily_forward_return_label")
                    connection.commit()

                    self._clear_evaluations(connection, start_date, end_date)
                    evaluation_count = 0
                    completed_evaluations = 0
                    evaluation_total = len(FACTOR_COLUMNS) * len(HORIZONS)
                    for factor_code in FACTOR_COLUMNS:
                        for horizon in HORIZONS:
                            evaluation_count += self._evaluate_factor(
                                connection,
                                run_id,
                                start_date,
                                end_date,
                                factor_code,
                                horizon,
                            )
                            completed_evaluations += 1
                            progress = 65 + int(completed_evaluations / evaluation_total * 30)
                            self._set_progress(
                                connection,
                                run_id,
                                stage=f"evaluated_{factor_code}_{horizon}d",
                                progress=progress,
                                evaluation_count=evaluation_count,
                            )

                    self._update_dataset_summary(connection, run_id)
                    connection.execute(
                        """
                        update factor_research_run
                        set status = 'succeeded',
                            stage = 'completed',
                            progress_percent = 100,
                            processed_row_count = %s,
                            evaluation_row_count = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (processed_count, evaluation_count, run_id),
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_factor_research_v1'))"
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def _stage_all_factors(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> int:
        del run_id
        connection.execute("truncate table factor_processed_stage")
        cursor = connection.execute(
            f"""
            with inputs as materialized (
                select
                    snapshot.ts_code,
                    snapshot.trade_date,
                    snapshot.signal_available_date,
                    snapshot.factor_version as source_factor_version,
                    snapshot.momentum_20::double precision as momentum_20,
                    snapshot.reversal_5::double precision as reversal_5,
                    snapshot.volatility_20::double precision as volatility_20,
                    snapshot.liquidity_20::double precision as liquidity_20,
                    snapshot.size_log_mv::double precision as size_log_mv
                from daily_factor_snapshot snapshot
                join security_master master
                  on master.ts_code = snapshot.ts_code
                where snapshot.trade_date between %s and %s
                  and snapshot.quality_status = 'valid'
                  and snapshot.observed_tradeable = true
                  and master.exchange in ('SSE', 'SZSE')
            ),
            medians as (
                select
                    trade_date,
                    percentile_cont(0.5) within group (order by momentum_20)
                        as momentum_20_median,
                    percentile_cont(0.5) within group (order by reversal_5)
                        as reversal_5_median,
                    percentile_cont(0.5) within group (order by volatility_20)
                        as volatility_20_median,
                    percentile_cont(0.5) within group (order by liquidity_20)
                        as liquidity_20_median,
                    percentile_cont(0.5) within group (order by size_log_mv)
                        as size_log_mv_median
                from inputs
                group by trade_date
            ),
            deviations as (
                select
                    inputs.trade_date,
                    percentile_cont(0.5) within group (
                        order by abs(
                            inputs.momentum_20 - medians.momentum_20_median
                        )
                    ) as momentum_20_mad,
                    percentile_cont(0.5) within group (
                        order by abs(
                            inputs.reversal_5 - medians.reversal_5_median
                        )
                    ) as reversal_5_mad,
                    percentile_cont(0.5) within group (
                        order by abs(
                            inputs.volatility_20
                            - medians.volatility_20_median
                        )
                    ) as volatility_20_mad,
                    percentile_cont(0.5) within group (
                        order by abs(
                            inputs.liquidity_20 - medians.liquidity_20_median
                        )
                    ) as liquidity_20_mad,
                    percentile_cont(0.5) within group (
                        order by abs(
                            inputs.size_log_mv - medians.size_log_mv_median
                        )
                    ) as size_log_mv_mad
                from inputs
                join medians using (trade_date)
                group by inputs.trade_date
            ),
            clipped as (
                select
                    inputs.ts_code,
                    inputs.trade_date,
                    inputs.signal_available_date,
                    inputs.source_factor_version,
                    case when deviations.momentum_20_mad > 0 then
                        greatest(
                            medians.momentum_20_median
                                - {MAD_SCALE} * deviations.momentum_20_mad,
                            least(
                                inputs.momentum_20,
                                medians.momentum_20_median
                                    + {MAD_SCALE}
                                    * deviations.momentum_20_mad
                            )
                        )
                    else inputs.momentum_20 end as momentum_20,
                    case when deviations.reversal_5_mad > 0 then
                        greatest(
                            medians.reversal_5_median
                                - {MAD_SCALE} * deviations.reversal_5_mad,
                            least(
                                inputs.reversal_5,
                                medians.reversal_5_median
                                    + {MAD_SCALE} * deviations.reversal_5_mad
                            )
                        )
                    else inputs.reversal_5 end as reversal_5,
                    case when deviations.volatility_20_mad > 0 then
                        greatest(
                            medians.volatility_20_median
                                - {MAD_SCALE} * deviations.volatility_20_mad,
                            least(
                                inputs.volatility_20,
                                medians.volatility_20_median
                                    + {MAD_SCALE}
                                    * deviations.volatility_20_mad
                            )
                        )
                    else inputs.volatility_20 end as volatility_20,
                    case when deviations.liquidity_20_mad > 0 then
                        greatest(
                            medians.liquidity_20_median
                                - {MAD_SCALE} * deviations.liquidity_20_mad,
                            least(
                                inputs.liquidity_20,
                                medians.liquidity_20_median
                                    + {MAD_SCALE} * deviations.liquidity_20_mad
                            )
                        )
                    else inputs.liquidity_20 end as liquidity_20,
                    case when deviations.size_log_mv_mad > 0 then
                        greatest(
                            medians.size_log_mv_median
                                - {MAD_SCALE} * deviations.size_log_mv_mad,
                            least(
                                inputs.size_log_mv,
                                medians.size_log_mv_median
                                    + {MAD_SCALE} * deviations.size_log_mv_mad
                            )
                        )
                    else inputs.size_log_mv end as size_log_mv
                from inputs
                join medians using (trade_date)
                join deviations using (trade_date)
            ),
            moments as (
                select
                    trade_date,
                    avg(momentum_20) as momentum_20_mean,
                    stddev_samp(momentum_20) as momentum_20_stddev,
                    avg(reversal_5) as reversal_5_mean,
                    stddev_samp(reversal_5) as reversal_5_stddev,
                    avg(volatility_20) as volatility_20_mean,
                    stddev_samp(volatility_20) as volatility_20_stddev,
                    avg(liquidity_20) as liquidity_20_mean,
                    stddev_samp(liquidity_20) as liquidity_20_stddev,
                    avg(size_log_mv) as size_log_mv_mean,
                    stddev_samp(size_log_mv) as size_log_mv_stddev
                from clipped
                group by trade_date
            ),
            scores as (
                select
                    clipped.*,
                    case when moments.momentum_20_stddev > 0
                        then (
                            clipped.momentum_20 - moments.momentum_20_mean
                        ) / moments.momentum_20_stddev
                    end as momentum_20_z,
                    case when moments.reversal_5_stddev > 0
                        then (
                            clipped.reversal_5 - moments.reversal_5_mean
                        ) / moments.reversal_5_stddev
                    end as reversal_5_z,
                    case when moments.volatility_20_stddev > 0
                        then (
                            clipped.volatility_20
                            - moments.volatility_20_mean
                        ) / moments.volatility_20_stddev
                    end as volatility_20_z,
                    case when moments.liquidity_20_stddev > 0
                        then (
                            clipped.liquidity_20 - moments.liquidity_20_mean
                        ) / moments.liquidity_20_stddev
                    end as liquidity_20_z,
                    case when moments.size_log_mv_stddev > 0
                        then (
                            clipped.size_log_mv - moments.size_log_mv_mean
                        ) / moments.size_log_mv_stddev
                    end as size_log_mv_z
                from clipped
                join moments using (trade_date)
            ),
            regressions as (
                select
                    trade_date,
                    regr_slope(momentum_20_z, size_log_mv_z)
                        as momentum_20_slope,
                    regr_intercept(momentum_20_z, size_log_mv_z)
                        as momentum_20_intercept,
                    regr_slope(reversal_5_z, size_log_mv_z)
                        as reversal_5_slope,
                    regr_intercept(reversal_5_z, size_log_mv_z)
                        as reversal_5_intercept,
                    regr_slope(volatility_20_z, size_log_mv_z)
                        as volatility_20_slope,
                    regr_intercept(volatility_20_z, size_log_mv_z)
                        as volatility_20_intercept,
                    regr_slope(liquidity_20_z, size_log_mv_z)
                        as liquidity_20_slope,
                    regr_intercept(liquidity_20_z, size_log_mv_z)
                        as liquidity_20_intercept
                from scores
                group by trade_date
            ),
            residuals as (
                select
                    scores.*,
                    scores.momentum_20_z - (
                        regressions.momentum_20_intercept
                        + regressions.momentum_20_slope
                        * scores.size_log_mv_z
                    ) as momentum_20_residual,
                    scores.reversal_5_z - (
                        regressions.reversal_5_intercept
                        + regressions.reversal_5_slope
                        * scores.size_log_mv_z
                    ) as reversal_5_residual,
                    scores.volatility_20_z - (
                        regressions.volatility_20_intercept
                        + regressions.volatility_20_slope
                        * scores.size_log_mv_z
                    ) as volatility_20_residual,
                    scores.liquidity_20_z - (
                        regressions.liquidity_20_intercept
                        + regressions.liquidity_20_slope
                        * scores.size_log_mv_z
                    ) as liquidity_20_residual
                from scores
                join regressions using (trade_date)
            ),
            residual_stats as (
                select
                    trade_date,
                    stddev_samp(momentum_20_residual)
                        as momentum_20_residual_stddev,
                    stddev_samp(reversal_5_residual)
                        as reversal_5_residual_stddev,
                    stddev_samp(volatility_20_residual)
                        as volatility_20_residual_stddev,
                    stddev_samp(liquidity_20_residual)
                        as liquidity_20_residual_stddev
                from residuals
                group by trade_date
            )
            insert into factor_processed_stage(
                ts_code, trade_date, signal_available_date,
                momentum_20_winsorized, momentum_20_standardized,
                momentum_20_neutralized,
                reversal_5_winsorized, reversal_5_standardized,
                reversal_5_neutralized,
                volatility_20_winsorized, volatility_20_standardized,
                volatility_20_neutralized,
                liquidity_20_winsorized, liquidity_20_standardized,
                liquidity_20_neutralized,
                size_log_mv_winsorized, size_log_mv_standardized,
                size_log_mv_neutralized, source_factor_version
            )
            select
                residuals.ts_code,
                residuals.trade_date,
                residuals.signal_available_date,
                residuals.momentum_20,
                residuals.momentum_20_z,
                case
                    when residual_stats.momentum_20_residual_stddev > 0
                    then residuals.momentum_20_residual
                        / residual_stats.momentum_20_residual_stddev
                    else residuals.momentum_20_residual
                end,
                residuals.reversal_5,
                residuals.reversal_5_z,
                case
                    when residual_stats.reversal_5_residual_stddev > 0
                    then residuals.reversal_5_residual
                        / residual_stats.reversal_5_residual_stddev
                    else residuals.reversal_5_residual
                end,
                residuals.volatility_20,
                residuals.volatility_20_z,
                case
                    when residual_stats.volatility_20_residual_stddev > 0
                    then residuals.volatility_20_residual
                        / residual_stats.volatility_20_residual_stddev
                    else residuals.volatility_20_residual
                end,
                residuals.liquidity_20,
                residuals.liquidity_20_z,
                case
                    when residual_stats.liquidity_20_residual_stddev > 0
                    then residuals.liquidity_20_residual
                        / residual_stats.liquidity_20_residual_stddev
                    else residuals.liquidity_20_residual
                end,
                residuals.size_log_mv,
                residuals.size_log_mv_z,
                residuals.size_log_mv_z,
                residuals.source_factor_version
            from residuals
            join residual_stats using (trade_date)
            """,
            (start_date, end_date),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _merge_staged_factors(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> None:
        connection.execute(
            """
            delete from factor_daily_evaluation
            where trade_date between %s and %s
            """,
            (start_date, end_date),
        )
        connection.execute(
            """
            delete from daily_forward_return_label
            where factor_trade_date between %s and %s
            """,
            (start_date, end_date),
        )
        connection.execute(
            """
            delete from daily_factor_processed processed
            where processed.trade_date between %s and %s
              and not exists (
                  select 1
                  from factor_processed_stage stage
                  where stage.ts_code = processed.ts_code
                    and stage.trade_date = processed.trade_date
              )
            """,
            (start_date, end_date),
        )
        connection.execute(
            """
            insert into daily_factor_processed(
                ts_code, trade_date, signal_available_date,
                momentum_20_winsorized, momentum_20_standardized,
                momentum_20_neutralized,
                reversal_5_winsorized, reversal_5_standardized,
                reversal_5_neutralized,
                volatility_20_winsorized, volatility_20_standardized,
                volatility_20_neutralized,
                liquidity_20_winsorized, liquidity_20_standardized,
                liquidity_20_neutralized,
                size_log_mv_winsorized, size_log_mv_standardized,
                size_log_mv_neutralized,
                preprocessing_version, calculation_run_id,
                source_factor_version, calculated_at
            )
            select
                ts_code, trade_date, signal_available_date,
                momentum_20_winsorized, momentum_20_standardized,
                momentum_20_neutralized,
                reversal_5_winsorized, reversal_5_standardized,
                reversal_5_neutralized,
                volatility_20_winsorized, volatility_20_standardized,
                volatility_20_neutralized,
                liquidity_20_winsorized, liquidity_20_standardized,
                liquidity_20_neutralized,
                size_log_mv_winsorized, size_log_mv_standardized,
                size_log_mv_neutralized,
                %s, %s, source_factor_version, clock_timestamp()
            from factor_processed_stage
            on conflict (ts_code, trade_date) do update set
                signal_available_date = excluded.signal_available_date,
                momentum_20_winsorized =
                    excluded.momentum_20_winsorized,
                momentum_20_standardized =
                    excluded.momentum_20_standardized,
                momentum_20_neutralized =
                    excluded.momentum_20_neutralized,
                reversal_5_winsorized = excluded.reversal_5_winsorized,
                reversal_5_standardized = excluded.reversal_5_standardized,
                reversal_5_neutralized = excluded.reversal_5_neutralized,
                volatility_20_winsorized =
                    excluded.volatility_20_winsorized,
                volatility_20_standardized =
                    excluded.volatility_20_standardized,
                volatility_20_neutralized =
                    excluded.volatility_20_neutralized,
                liquidity_20_winsorized =
                    excluded.liquidity_20_winsorized,
                liquidity_20_standardized =
                    excluded.liquidity_20_standardized,
                liquidity_20_neutralized =
                    excluded.liquidity_20_neutralized,
                size_log_mv_winsorized =
                    excluded.size_log_mv_winsorized,
                size_log_mv_standardized =
                    excluded.size_log_mv_standardized,
                size_log_mv_neutralized =
                    excluded.size_log_mv_neutralized,
                preprocessing_version = excluded.preprocessing_version,
                calculation_run_id = excluded.calculation_run_id,
                source_factor_version = excluded.source_factor_version,
                calculated_at = excluded.calculated_at
            """,
            (PREPROCESSING_VERSION, run_id),
        )
        connection.commit()

    def _initialize_processed(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> int:
        connection.execute(
            """
            delete from daily_forward_return_label label
            where label.factor_trade_date between %s and %s
              and not exists (
                  select 1
                  from daily_factor_snapshot snapshot
                  join security_master master
                    on master.ts_code = snapshot.ts_code
                  where snapshot.ts_code = label.ts_code
                    and snapshot.trade_date = label.factor_trade_date
                    and snapshot.quality_status = 'valid'
                    and snapshot.observed_tradeable = true
                    and master.exchange in ('SSE', 'SZSE')
              )
            """,
            (start_date, end_date),
        )
        connection.execute(
            """
            delete from daily_factor_processed processed
            where processed.trade_date between %s and %s
              and not exists (
                  select 1
                  from daily_factor_snapshot snapshot
                  join security_master master
                    on master.ts_code = snapshot.ts_code
                  where snapshot.ts_code = processed.ts_code
                    and snapshot.trade_date = processed.trade_date
                    and snapshot.quality_status = 'valid'
                    and snapshot.observed_tradeable = true
                    and master.exchange in ('SSE', 'SZSE')
              )
            """,
            (start_date, end_date),
        )
        cursor = connection.execute(
            """
            insert into daily_factor_processed(
                ts_code, trade_date, signal_available_date,
                preprocessing_version, calculation_run_id,
                source_factor_version, calculated_at
            )
            select
                snapshot.ts_code, snapshot.trade_date,
                snapshot.signal_available_date,
                %s, %s, snapshot.factor_version, clock_timestamp()
            from daily_factor_snapshot snapshot
            join security_master master
              on master.ts_code = snapshot.ts_code
            where snapshot.trade_date between %s and %s
              and snapshot.quality_status = 'valid'
              and snapshot.observed_tradeable = true
              and master.exchange in ('SSE', 'SZSE')
            on conflict (ts_code, trade_date) do update set
                signal_available_date = excluded.signal_available_date,
                preprocessing_version = excluded.preprocessing_version,
                calculation_run_id = excluded.calculation_run_id,
                source_factor_version = excluded.source_factor_version,
                calculated_at = excluded.calculated_at
            """,
            (
                PREPROCESSING_VERSION,
                run_id,
                start_date,
                end_date,
            ),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _process_factor(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
        *,
        factor_code: str,
        neutralize_size: bool,
    ) -> None:
        raw_column = FACTOR_COLUMNS[factor_code]
        winsorized_column = f"{factor_code}_winsorized"
        standardized_column = f"{factor_code}_standardized"
        neutralized_column = f"{factor_code}_neutralized"

        neutralization_ctes = ""
        neutralized_expression = "scores.standardized_value"
        if neutralize_size:
            neutralization_ctes = """
            , regressions as (
                select
                    scores.trade_date,
                    regr_slope(
                        scores.standardized_value,
                        scores.size_standardized
                    ) as slope,
                    regr_intercept(
                        scores.standardized_value,
                        scores.size_standardized
                    ) as intercept
                from scores
                where scores.standardized_value is not null
                  and scores.size_standardized is not null
                group by scores.trade_date
            ),
            residuals as (
                select
                    scores.ts_code,
                    scores.trade_date,
                    scores.winsorized_value,
                    scores.standardized_value,
                    case
                        when regressions.slope is not null
                          and regressions.intercept is not null
                        then scores.standardized_value
                           - (
                               regressions.intercept
                               + regressions.slope
                               * scores.size_standardized
                           )
                        else scores.standardized_value
                    end as residual_value
                from scores
                join regressions using (trade_date)
            ),
            residual_stats as (
                select
                    trade_date,
                    stddev_samp(residual_value) as residual_stddev
                from residuals
                group by trade_date
            ),
            final_scores as (
                select
                    residuals.ts_code,
                    residuals.trade_date,
                    residuals.winsorized_value,
                    residuals.standardized_value,
                    case
                        when residual_stats.residual_stddev > 0
                        then residuals.residual_value
                           / residual_stats.residual_stddev
                        else residuals.residual_value
                    end as neutralized_value
                from residuals
                join residual_stats using (trade_date)
            )
            """
            neutralized_expression = "final_scores.neutralized_value"

        source_cte = "final_scores" if neutralize_size else "scores"
        sql = f"""
            with inputs as (
                select
                    snapshot.ts_code,
                    snapshot.trade_date,
                    snapshot.{raw_column}::double precision as raw_value,
                    processed.size_log_mv_standardized as size_standardized
                from daily_factor_snapshot snapshot
                join daily_factor_processed processed
                  on processed.ts_code = snapshot.ts_code
                 and processed.trade_date = snapshot.trade_date
                where processed.calculation_run_id = %s
                  and processed.trade_date between %s and %s
                  and snapshot.{raw_column} is not null
            ),
            medians as (
                select
                    trade_date,
                    percentile_cont(0.5) within group (order by raw_value)
                        as median_value
                from inputs
                group by trade_date
            ),
            deviations as (
                select
                    inputs.trade_date,
                    percentile_cont(0.5) within group (
                        order by abs(inputs.raw_value - medians.median_value)
                    ) as mad_value
                from inputs
                join medians using (trade_date)
                group by inputs.trade_date
            ),
            clipped as (
                select
                    inputs.ts_code,
                    inputs.trade_date,
                    inputs.size_standardized,
                    case
                        when deviations.mad_value > 0
                        then greatest(
                            medians.median_value
                                - {MAD_SCALE} * deviations.mad_value,
                            least(
                                inputs.raw_value,
                                medians.median_value
                                    + {MAD_SCALE} * deviations.mad_value
                            )
                        )
                        else inputs.raw_value
                    end as winsorized_value
                from inputs
                join medians using (trade_date)
                join deviations using (trade_date)
            ),
            moments as (
                select
                    trade_date,
                    avg(winsorized_value) as mean_value,
                    stddev_samp(winsorized_value) as stddev_value
                from clipped
                group by trade_date
            ),
            scores as (
                select
                    clipped.ts_code,
                    clipped.trade_date,
                    clipped.size_standardized,
                    clipped.winsorized_value,
                    case
                        when moments.stddev_value > 0
                        then (
                            clipped.winsorized_value - moments.mean_value
                        ) / moments.stddev_value
                    end as standardized_value
                from clipped
                join moments using (trade_date)
            )
            {neutralization_ctes}
            update daily_factor_processed processed
            set {winsorized_column} =
                    {source_cte}.winsorized_value,
                {standardized_column} =
                    {source_cte}.standardized_value,
                {neutralized_column} =
                    {neutralized_expression},
                calculated_at = clock_timestamp()
            from {source_cte}
            where processed.ts_code = {source_cte}.ts_code
              and processed.trade_date = {source_cte}.trade_date
        """
        connection.execute(sql, (run_id, start_date, end_date))
        connection.commit()

    def _calculate_labels(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> None:
        connection.execute(
            """
            with calendar as (
                select
                    cal_date,
                    lead(cal_date, 1) over (order by cal_date) as entry_date,
                    lead(cal_date, 5) over (order by cal_date) as exit_5_date,
                    lead(cal_date, 6) over (order by cal_date)
                        as label_5_available_date,
                    lead(cal_date, 10) over (order by cal_date) as exit_10_date,
                    lead(cal_date, 11) over (order by cal_date)
                        as label_10_available_date,
                    lead(cal_date, 20) over (order by cal_date) as exit_20_date,
                    lead(cal_date, 21) over (order by cal_date)
                        as label_20_available_date,
                    lead(cal_date, 60) over (order by cal_date) as exit_60_date,
                    lead(cal_date, 61) over (order by cal_date)
                        as label_60_available_date
                from trade_calendar
                where exchange = 'SSE' and is_open = true
            ),
            labels as (
                select
                    processed.ts_code,
                    processed.trade_date as factor_trade_date,
                    calendar.entry_date,
                    calendar.exit_5_date,
                    calendar.label_5_available_date,
                    calendar.exit_10_date,
                    calendar.label_10_available_date,
                    calendar.exit_20_date,
                    calendar.label_20_available_date,
                    calendar.exit_60_date,
                    calendar.label_60_available_date,
                    (
                        entry_bar.open * entry_factor.adj_factor
                    )::double precision as entry_hfq_open,
                    (
                        exit_5_bar.close * exit_5_factor.adj_factor
                    )::double precision as exit_5_hfq_close,
                    (
                        exit_10_bar.close * exit_10_factor.adj_factor
                    )::double precision as exit_10_hfq_close,
                    (
                        exit_20_bar.close * exit_20_factor.adj_factor
                    )::double precision as exit_20_hfq_close,
                    (
                        exit_60_bar.close * exit_60_factor.adj_factor
                    )::double precision as exit_60_hfq_close
                from daily_factor_processed processed
                join calendar on calendar.cal_date = processed.trade_date
                left join daily_bar entry_bar
                  on entry_bar.ts_code = processed.ts_code
                 and entry_bar.trade_date = calendar.entry_date
                left join adjustment_factor entry_factor
                  on entry_factor.ts_code = processed.ts_code
                 and entry_factor.trade_date = calendar.entry_date
                left join daily_bar exit_5_bar
                  on exit_5_bar.ts_code = processed.ts_code
                 and exit_5_bar.trade_date = calendar.exit_5_date
                left join adjustment_factor exit_5_factor
                  on exit_5_factor.ts_code = processed.ts_code
                 and exit_5_factor.trade_date = calendar.exit_5_date
                left join daily_bar exit_10_bar
                  on exit_10_bar.ts_code = processed.ts_code
                 and exit_10_bar.trade_date = calendar.exit_10_date
                left join adjustment_factor exit_10_factor
                  on exit_10_factor.ts_code = processed.ts_code
                 and exit_10_factor.trade_date = calendar.exit_10_date
                left join daily_bar exit_20_bar
                  on exit_20_bar.ts_code = processed.ts_code
                 and exit_20_bar.trade_date = calendar.exit_20_date
                left join adjustment_factor exit_20_factor
                  on exit_20_factor.ts_code = processed.ts_code
                 and exit_20_factor.trade_date = calendar.exit_20_date
                left join daily_bar exit_60_bar
                  on exit_60_bar.ts_code = processed.ts_code
                 and exit_60_bar.trade_date = calendar.exit_60_date
                left join adjustment_factor exit_60_factor
                  on exit_60_factor.ts_code = processed.ts_code
                 and exit_60_factor.trade_date = calendar.exit_60_date
                where processed.calculation_run_id = %s
                  and processed.trade_date between %s and %s
            )
            insert into daily_forward_return_label(
                ts_code, factor_trade_date, entry_date, entry_hfq_open,
                exit_5_date, forward_return_5, label_5_available_date,
                exit_10_date, forward_return_10, label_10_available_date,
                exit_20_date, forward_return_20, label_20_available_date,
                exit_60_date, forward_return_60, label_60_available_date,
                preprocessing_version, calculation_run_id, calculated_at
            )
            select
                ts_code,
                factor_trade_date,
                entry_date,
                entry_hfq_open,
                exit_5_date,
                case
                    when entry_hfq_open > 0 and exit_5_hfq_close is not null
                    then exit_5_hfq_close / entry_hfq_open - 1
                end,
                label_5_available_date,
                exit_10_date,
                case
                    when entry_hfq_open > 0 and exit_10_hfq_close is not null
                    then exit_10_hfq_close / entry_hfq_open - 1
                end,
                label_10_available_date,
                exit_20_date,
                case
                    when entry_hfq_open > 0 and exit_20_hfq_close is not null
                    then exit_20_hfq_close / entry_hfq_open - 1
                end,
                label_20_available_date,
                exit_60_date,
                case
                    when entry_hfq_open > 0 and exit_60_hfq_close is not null
                    then exit_60_hfq_close / entry_hfq_open - 1
                end,
                label_60_available_date,
                %s,
                %s,
                clock_timestamp()
            from labels
            where entry_date is not null
            on conflict (ts_code, factor_trade_date) do update set
                entry_date = excluded.entry_date,
                entry_hfq_open = excluded.entry_hfq_open,
                exit_5_date = excluded.exit_5_date,
                forward_return_5 = excluded.forward_return_5,
                label_5_available_date = excluded.label_5_available_date,
                exit_10_date = excluded.exit_10_date,
                forward_return_10 = excluded.forward_return_10,
                label_10_available_date = excluded.label_10_available_date,
                exit_20_date = excluded.exit_20_date,
                forward_return_20 = excluded.forward_return_20,
                label_20_available_date = excluded.label_20_available_date,
                exit_60_date = excluded.exit_60_date,
                forward_return_60 = excluded.forward_return_60,
                label_60_available_date = excluded.label_60_available_date,
                preprocessing_version = excluded.preprocessing_version,
                calculation_run_id = excluded.calculation_run_id,
                calculated_at = excluded.calculated_at
            """,
            (
                run_id,
                start_date,
                end_date,
                PREPROCESSING_VERSION,
                run_id,
            ),
        )
        connection.commit()

    def _clear_evaluations(self, connection: Any, start_date: date, end_date: date) -> None:
        connection.execute(
            """
            delete from factor_daily_evaluation
            where trade_date between %s and %s
            """,
            (start_date, end_date),
        )
        connection.commit()

    def _evaluate_factor(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
        factor_code: str,
        horizon: int,
    ) -> int:
        score_column = f"{FACTOR_COLUMNS[factor_code]}_neutralized"
        return_column = f"forward_return_{horizon}"
        available_column = f"label_{horizon}_available_date"
        sql = f"""
            with base as (
                select
                    processed.ts_code,
                    processed.trade_date,
                    processed.{score_column} as factor_score,
                    label.{return_column} as forward_return,
                    label.{available_column} as evaluation_available_date
                from daily_factor_processed processed
                join daily_forward_return_label label
                  on label.ts_code = processed.ts_code
                 and label.factor_trade_date = processed.trade_date
                where processed.trade_date between %s and %s
                  and processed.{score_column} is not null
                  and label.{return_column} is not null
                  and label.{available_column} is not null
            ),
            ranked as (
                select
                    base.*,
                    rank() over (
                        partition by trade_date order by factor_score
                    )
                    + (
                        count(*) over (
                            partition by trade_date, factor_score
                        ) - 1
                    ) / 2.0 as factor_rank,
                    rank() over (
                        partition by trade_date order by forward_return
                    )
                    + (
                        count(*) over (
                            partition by trade_date, forward_return
                        ) - 1
                    ) / 2.0 as return_rank,
                    ntile(5) over (
                        partition by trade_date
                        order by factor_score, ts_code
                    ) as quantile
                from base
            ),
            aggregated as (
                select
                    trade_date,
                    max(evaluation_available_date)
                        as evaluation_available_date,
                    count(*)::integer as sample_count,
                    corr(factor_score, forward_return) as ic,
                    corr(factor_rank, return_rank) as rank_ic,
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
                group by trade_date
                having count(*) >= 20
            )
            insert into factor_daily_evaluation(
                trade_date, factor_code, horizon_days,
                evaluation_available_date, sample_count, ic, rank_ic,
                q1_return, q2_return, q3_return, q4_return, q5_return,
                long_short_return, preprocessing_version,
                calculation_run_id, calculated_at
            )
            select
                trade_date,
                %s,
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
                %s,
                %s,
                clock_timestamp()
            from aggregated
            on conflict (trade_date, factor_code, horizon_days)
            do update set
                evaluation_available_date =
                    excluded.evaluation_available_date,
                sample_count = excluded.sample_count,
                ic = excluded.ic,
                rank_ic = excluded.rank_ic,
                q1_return = excluded.q1_return,
                q2_return = excluded.q2_return,
                q3_return = excluded.q3_return,
                q4_return = excluded.q4_return,
                q5_return = excluded.q5_return,
                long_short_return = excluded.long_short_return,
                preprocessing_version = excluded.preprocessing_version,
                calculation_run_id = excluded.calculation_run_id,
                calculated_at = excluded.calculated_at
        """
        cursor = connection.execute(
            sql,
            (
                start_date,
                end_date,
                factor_code,
                horizon,
                PREPROCESSING_VERSION,
                run_id,
            ),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _update_dataset_summary(self, connection: Any, run_id: UUID) -> None:
        connection.execute(
            """
            insert into factor_research_dataset_summary(
                preprocessing_version, processed_row_count,
                processed_trade_days, processed_securities,
                evaluation_row_count, earliest_trade_date,
                latest_trade_date, calculation_run_id, calculated_at
            )
            select
                %s,
                count(*),
                count(distinct trade_date),
                count(distinct ts_code),
                (
                    select count(*)
                    from factor_daily_evaluation
                    where preprocessing_version = %s
                ),
                min(trade_date),
                max(trade_date),
                %s,
                clock_timestamp()
            from daily_factor_processed
            where preprocessing_version = %s
            on conflict (preprocessing_version) do update set
                processed_row_count = excluded.processed_row_count,
                processed_trade_days = excluded.processed_trade_days,
                processed_securities = excluded.processed_securities,
                evaluation_row_count = excluded.evaluation_row_count,
                earliest_trade_date = excluded.earliest_trade_date,
                latest_trade_date = excluded.latest_trade_date,
                calculation_run_id = excluded.calculation_run_id,
                calculated_at = excluded.calculated_at
            """,
            (
                PREPROCESSING_VERSION,
                PREPROCESSING_VERSION,
                run_id,
                PREPROCESSING_VERSION,
            ),
        )
        connection.commit()

    def _set_progress(
        self,
        connection: Any,
        run_id: UUID,
        *,
        stage: str,
        progress: int,
        processed_count: int | None = None,
        evaluation_count: int | None = None,
    ) -> None:
        connection.execute(
            """
            update factor_research_run
            set stage = %s,
                progress_percent = %s,
                processed_row_count =
                    coalesce(%s, processed_row_count),
                evaluation_row_count =
                    coalesce(%s, evaluation_row_count)
            where id = %s
            """,
            (
                stage,
                progress,
                processed_count,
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
                    update factor_research_run
                    set status = 'failed',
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
