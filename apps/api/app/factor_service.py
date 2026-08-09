from datetime import date
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

FACTOR_VERSION = "jz-factor-base-v1.0.0"


class FactorCalculationError(RuntimeError):
    """Raised when a factor calculation cannot be prepared."""


class FactorCalculationService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, start_date: date, end_date: date) -> UUID:
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into factor_calculation_run(
                    id, status, requested_start, requested_end, factor_version
                )
                values (%s, 'running', %s, %s, %s)
                """,
                (run_id, start_date, end_date, FACTOR_VERSION),
            )
            connection.commit()
        return run_id

    def run(self, run_id: UUID, start_date: date, end_date: date) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                if (end_date - start_date).days <= 10:
                    connection.execute("set statement_timeout = '180s'")
                connection.execute("select pg_advisory_lock(hashtext('jiuzhang_factor_base_v1'))")
                try:
                    history_row = connection.execute(
                        """
                        select min(cal_date) as history_start
                        from (
                            select cal_date
                            from trade_calendar
                            where exchange='SSE' and is_open=true
                              and cal_date<=%s
                            order by cal_date desc
                            limit 41
                        ) recent
                        """,
                        (start_date,),
                    ).fetchone()
                    if history_row is None or history_row["history_start"] is None:
                        raise FactorCalculationError("无法读取增量因子所需的历史窗口")
                    history_start = history_row["history_start"]
                    cursor = connection.execute(
                        """
                        with calendar as (
                            select
                                cal_date,
                                lead(cal_date) over (order by cal_date)
                                    as signal_available_date
                            from trade_calendar
                            where exchange = 'SSE' and is_open = true
                        ),
                        halt as (
                            select
                                ts_code,
                                trade_date,
                                bool_or(suspend_type = 'S') as is_suspended
                            from trading_halt_event
                            group by ts_code, trade_date
                        ),
                        base as (
                            select
                                bar.ts_code,
                                bar.trade_date,
                                calendar.signal_available_date,
                                bar.close as raw_close,
                                bar.close * factor.adj_factor as hfq_close,
                                metric.close as basic_close,
                                metric.turnover_rate,
                                metric.total_market_value,
                                coalesce(halt.is_suspended, false) as is_suspended,
                                bar.volume > 0 as has_positive_volume,
                                bar.source_batch_id as daily_batch_id,
                                factor.source_batch_id as adjustment_batch_id,
                                metric.source_batch_id as basic_batch_id
                            from daily_bar bar
                            join adjustment_factor factor
                              on factor.ts_code = bar.ts_code
                             and factor.trade_date = bar.trade_date
                            join daily_basic_metric metric
                              on metric.ts_code = bar.ts_code
                             and metric.trade_date = bar.trade_date
                            join calendar on calendar.cal_date = bar.trade_date
                            left join halt
                              on halt.ts_code = bar.ts_code
                             and halt.trade_date = bar.trade_date
                            where bar.trade_date between %s and %s
                        ),
                        lagged as (
                            select
                                base.*,
                                lag(hfq_close, 1) over security_window as hfq_lag_1,
                                lag(hfq_close, 5) over security_window as hfq_lag_5,
                                lag(hfq_close, 20) over security_window as hfq_lag_20
                            from base
                            window security_window as (
                                partition by ts_code order by trade_date
                            )
                        ),
                        returns as (
                            select
                                lagged.*,
                                case
                                    when hfq_lag_1 > 0
                                    then hfq_close / hfq_lag_1 - 1
                                end as return_1d
                            from lagged
                        ),
                        calculated as (
                            select
                                returns.*,
                                case
                                    when hfq_lag_20 > 0
                                    then hfq_close / hfq_lag_20 - 1
                                end as momentum_20,
                                case
                                    when hfq_lag_5 > 0
                                    then -(hfq_close / hfq_lag_5 - 1)
                                end as reversal_5,
                                stddev_samp(return_1d) over (
                                    partition by ts_code
                                    order by trade_date
                                    rows between 19 preceding and current row
                                ) as volatility_20,
                                avg(turnover_rate) over (
                                    partition by ts_code
                                    order by trade_date
                                    rows between 19 preceding and current row
                                ) as liquidity_20,
                                case
                                    when total_market_value > 0
                                    then ln(total_market_value)
                                end as size_log_mv
                            from returns
                        )
                        insert into daily_factor_snapshot(
                            ts_code, trade_date, signal_available_date,
                            raw_close, hfq_close, return_1d, momentum_20,
                            reversal_5, volatility_20, liquidity_20,
                            size_log_mv, is_suspended, has_positive_volume,
                            observed_tradeable, factor_version,
                            calculation_run_id, daily_batch_id,
                            adjustment_batch_id, basic_batch_id, quality_status
                        )
                        select
                            ts_code,
                            trade_date,
                            signal_available_date,
                            raw_close,
                            hfq_close,
                            return_1d,
                            momentum_20,
                            reversal_5,
                            volatility_20,
                            liquidity_20,
                            size_log_mv,
                            is_suspended,
                            has_positive_volume,
                            has_positive_volume and not is_suspended,
                            %s,
                            %s,
                            daily_batch_id,
                            adjustment_batch_id,
                            basic_batch_id,
                            case
                                when basic_close is not null
                                  and abs(basic_close - raw_close) > 0.01
                                then 'input_mismatch'
                                when momentum_20 is null
                                  or volatility_20 is null
                                then 'warmup'
                                else 'valid'
                            end
                        from calculated
                        where trade_date between %s and %s
                        on conflict (ts_code, trade_date) do update set
                            signal_available_date = excluded.signal_available_date,
                            raw_close = excluded.raw_close,
                            hfq_close = excluded.hfq_close,
                            return_1d = excluded.return_1d,
                            momentum_20 = excluded.momentum_20,
                            reversal_5 = excluded.reversal_5,
                            volatility_20 = excluded.volatility_20,
                            liquidity_20 = excluded.liquidity_20,
                            size_log_mv = excluded.size_log_mv,
                            is_suspended = excluded.is_suspended,
                            has_positive_volume = excluded.has_positive_volume,
                            observed_tradeable = excluded.observed_tradeable,
                            factor_version = excluded.factor_version,
                            calculation_run_id = excluded.calculation_run_id,
                            daily_batch_id = excluded.daily_batch_id,
                            adjustment_batch_id = excluded.adjustment_batch_id,
                            basic_batch_id = excluded.basic_batch_id,
                            quality_status = excluded.quality_status,
                            calculated_at = now()
                        """,
                        (
                            history_start,
                            end_date,
                            FACTOR_VERSION,
                            run_id,
                            start_date,
                            end_date,
                        ),
                    )
                    row_count = max(cursor.rowcount, 0)
                    connection.execute(
                        """
                        insert into factor_dataset_summary(
                            factor_version, snapshot_count,
                            valid_snapshot_count, warmup_snapshot_count,
                            input_mismatch_count, observed_tradeable_count,
                            earliest_trade_date, latest_trade_date,
                            covered_trade_days, covered_securities,
                            calculation_run_id, calculated_at
                        )
                        select
                            %s,
                            count(*),
                            count(*) filter (
                                where quality_status = 'valid'
                            ),
                            count(*) filter (
                                where quality_status = 'warmup'
                            ),
                            count(*) filter (
                                where quality_status = 'input_mismatch'
                            ),
                            count(*) filter (
                                where observed_tradeable = true
                            ),
                            min(trade_date),
                            max(trade_date),
                            count(distinct trade_date),
                            count(distinct ts_code),
                            %s,
                            clock_timestamp()
                        from daily_factor_snapshot
                        on conflict (factor_version) do update set
                            snapshot_count = excluded.snapshot_count,
                            valid_snapshot_count =
                                excluded.valid_snapshot_count,
                            warmup_snapshot_count =
                                excluded.warmup_snapshot_count,
                            input_mismatch_count =
                                excluded.input_mismatch_count,
                            observed_tradeable_count =
                                excluded.observed_tradeable_count,
                            earliest_trade_date =
                                excluded.earliest_trade_date,
                            latest_trade_date = excluded.latest_trade_date,
                            covered_trade_days =
                                excluded.covered_trade_days,
                            covered_securities = excluded.covered_securities,
                            calculation_run_id =
                                excluded.calculation_run_id,
                            calculated_at = excluded.calculated_at
                        """,
                        (FACTOR_VERSION, run_id),
                    )
                    connection.execute(
                        """
                        update factor_calculation_run
                        set status = 'succeeded',
                            row_count = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (row_count, run_id),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_factor_base_v1'))"
                    )
        except Exception as exc:
            try:
                with open_database(self.store, self.database_config) as connection:
                    connection.execute(
                        """
                        update factor_calculation_run
                        set status = 'failed',
                            error_message = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (
                            f"{type(exc).__name__}: {str(exc)[:300]}",
                            run_id,
                        ),
                    )
                    connection.commit()
            except Exception:
                return
