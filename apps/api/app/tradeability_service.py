from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

ENGINE_VERSION = "jz-tradeability-v1.2.1"


class TradeabilityError(RuntimeError):
    """Raised when the point-in-time tradeability engine cannot run."""


@dataclass(frozen=True)
class TradeabilityConfig:
    requested_start: date = date(2020, 2, 3)
    requested_end: date = date(2026, 7, 1)
    minimum_listing_trade_days: int = 20

    def validate(self) -> None:
        if self.requested_start >= self.requested_end:
            raise TradeabilityError("开始日期必须早于结束日期")
        if self.requested_start < date(2016, 1, 1):
            raise TradeabilityError("逐日ST权威数据从2016-01-01开始，禁止把更早日期标记为已知")
        if self.minimum_listing_trade_days < 1:
            raise TradeabilityError("最低上市交易日数必须大于0")


class TradeabilityService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: TradeabilityConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock_row = connection.execute(
                "select pg_try_advisory_lock(hashtext('jiuzhang_tradeability_v1')) as acquired"
            ).fetchone()
            if not bool(lock_row and lock_row["acquired"]):
                raise TradeabilityError("已有可交易性计算正在运行")
            connection.execute(
                """
                update tradeability_calculation_run
                set status='failed', governance_status='draft',
                    stage='interrupted',
                    error_message='Interrupted worker recovered by next run',
                    completed_at=clock_timestamp()
                where status='running'
                """
            )
            connection.execute(
                """
                insert into tradeability_calculation_run(
                    id, engine_version, status, governance_status,
                    stage, progress_percent, requested_start, requested_end,
                    minimum_listing_trade_days, configuration
                )
                values (
                    %s, %s, 'running', 'draft', 'prepared', 0,
                    %s, %s, %s,
                    jsonb_build_object(
                        'historical_point_in_time', true,
                        'st_source_coverage_start', '2016-01-01',
                        'unknown_is_not_false', true,
                        'current_name_backfill_forbidden', true,
                        't_plus_one_requires_position_lot_state', true,
                        'directional_price_limit_rules', true,
                        'listed_universe_daily_snapshot', true,
                        'missing_daily_bar_is_not_tradeable', true,
                        'parameter_search', false
                    )
                )
                """,
                (
                    run_id,
                    ENGINE_VERSION,
                    config.requested_start,
                    config.requested_end,
                    config.minimum_listing_trade_days,
                ),
            )
            connection.commit()
            connection.execute("select pg_advisory_unlock(hashtext('jiuzhang_tradeability_v1'))")
        return run_id

    def run(self, run_id: UUID, config: TradeabilityConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '300s'")
                connection.execute("select pg_advisory_lock(hashtext('jiuzhang_tradeability_v1'))")
                try:
                    self._set_progress(connection, run_id, "checking_source_coverage", 10)
                    coverage = connection.execute(
                        """
                        with expected as (
                            select cal_date
                            from trade_calendar
                            where exchange='SSE' and is_open=true
                              and cal_date between %s and %s
                        )
                        select
                            count(*)::integer as expected_days,
                            count(*) filter (
                                where exists (
                                    select 1 from data_batch batch
                                    where batch.dataset='st_status'
                                      and batch.status='succeeded'
                                      and batch.requested_start=expected.cal_date
                                      and batch.requested_end=expected.cal_date
                                )
                            )::integer as st_days,
                            count(*) filter (
                                where exists (
                                    select 1 from data_batch batch
                                    where batch.dataset='price_limit'
                                      and batch.status='succeeded'
                                      and batch.requested_start=expected.cal_date
                                      and batch.requested_end=expected.cal_date
                                )
                            )::integer as price_limit_days
                        from expected
                        """,
                        (config.requested_start, config.requested_end),
                    ).fetchone()
                    if coverage is None or int(coverage["expected_days"]) == 0:
                        raise TradeabilityError("研究区间没有开放交易日")
                    self._set_progress(connection, run_id, "building_daily_snapshots", 30)
                    snapshot_sql = """
                        with open_dates as (
                            select
                                cal_date,
                                row_number() over (order by cal_date)::integer
                                    as trade_day_number
                            from trade_calendar
                            where exchange='SSE' and is_open=true
                        ),
                        st_batches as (
                            select distinct on (requested_start)
                                requested_start as trade_date,
                                id as batch_id
                            from data_batch
                            where dataset='st_status'
                              and status='succeeded'
                              and requested_start=requested_end
                              and requested_start between %s and %s
                            order by requested_start, completed_at desc
                        ),
                        price_limit_batches as (
                            select distinct on (requested_start)
                                requested_start as trade_date,
                                id as batch_id
                            from data_batch
                            where dataset='price_limit'
                              and status='succeeded'
                              and requested_start=requested_end
                              and requested_start between %s and %s
                            order by requested_start, completed_at desc
                        ),
                        halt_state as (
                            select
                                ts_code, trade_date,
                                bool_or(suspend_type='S') as is_suspended
                            from trading_halt_event
                            where trade_date between %s and %s
                            group by ts_code, trade_date
                        ),
                        listed_universe as (
                            select
                                master.ts_code,
                                current_day.cal_date as trade_date,
                                current_day.trade_day_number,
                                master.exchange,
                                master.market,
                                master.list_date,
                                master.delist_date
                            from open_dates current_day
                            join security_master master
                              on current_day.cal_date >= master.list_date
                            where current_day.cal_date between %s and %s
                              and right(master.ts_code, 2) in ('SH', 'SZ')
                              and master.list_date is not null
                        ),
                        source_rows as (
                            select
                                universe.ts_code,
                                universe.trade_date,
                                universe.exchange,
                                universe.market,
                                universe.list_date,
                                universe.delist_date,
                                case
                                    when listed_day.trade_day_number is null
                                        then null
                                    else universe.trade_day_number
                                        - listed_day.trade_day_number + 1
                                end as listing_trade_day_number,
                                listed_day.trade_day_number is not null
                                    as listing_age_known,
                                bar.ts_code is not null as daily_bar_known,
                                coalesce(bar.volume > 0, false)
                                    as has_positive_volume,
                                bar.open,
                                bar.close,
                                bar.source_batch_id as daily_batch_id,
                                st_batches.batch_id as st_status_batch_id,
                                st_status.st_type,
                                price_limit.up_limit,
                                price_limit.down_limit,
                                case
                                    when bar.ts_code is null
                                        then price_limit_batches.batch_id
                                    else price_limit.source_batch_id
                                end as price_limit_batch_id,
                                coalesce(halt_state.is_suspended, false)
                                    as is_suspended
                            from listed_universe universe
                            left join daily_bar bar
                              on bar.ts_code=universe.ts_code
                             and bar.trade_date=universe.trade_date
                            left join open_dates listed_day
                              on listed_day.cal_date=universe.list_date
                            left join st_batches
                              on st_batches.trade_date=universe.trade_date
                            left join price_limit_batches
                              on price_limit_batches.trade_date=
                                universe.trade_date
                            left join daily_st_status st_status
                              on st_status.ts_code=universe.ts_code
                             and st_status.trade_date=universe.trade_date
                            left join daily_price_limit price_limit
                              on price_limit.ts_code=universe.ts_code
                             and price_limit.trade_date=universe.trade_date
                            left join halt_state
                              on halt_state.ts_code=universe.ts_code
                             and halt_state.trade_date=universe.trade_date
                        ),
                        classified as (
                            select
                                source_rows.*,
                                trade_date >= list_date
                                  and (
                                    delist_date is null
                                    or trade_date <= delist_date
                                  ) as is_listed,
                                case
                                    when listing_trade_day_number is null
                                        then 'seasoned'
                                    when listing_trade_day_number <= 5
                                        then 'first_5'
                                    when listing_trade_day_number <= %s
                                        then 'first_20'
                                    else 'seasoned'
                                end as listing_stage,
                                st_status_batch_id is not null
                                    as st_status_known,
                                price_limit_batch_id is not null
                                    as price_limit_known
                            from source_rows
                        ),
                        directional as (
                            select
                                classified.*,
                                case when st_status_known
                                    then st_type is not null
                                    else null
                                end as is_st,
                                case when price_limit_known
                                    then case when up_limit is null
                                        then false
                                        else abs(open - up_limit) <= 0.0001
                                    end
                                    else null
                                end as open_at_up_limit,
                                case when price_limit_known
                                    then case when down_limit is null
                                        then false
                                        else abs(open - down_limit) <= 0.0001
                                    end
                                    else null
                                end as open_at_down_limit,
                                case when price_limit_known
                                    then case when up_limit is null
                                        then false
                                        else abs(close - up_limit) <= 0.0001
                                    end
                                    else null
                                end as close_at_up_limit,
                                case when price_limit_known
                                    then case when down_limit is null
                                        then false
                                        else abs(close - down_limit) <= 0.0001
                                    end
                                    else null
                                end as close_at_down_limit
                            from classified
                        )
                        insert into daily_tradeability_snapshot(
                            calculation_run_id, ts_code, trade_date,
                            exchange, market, list_date, delist_date,
                            listing_trade_day_number, listing_age_known,
                            listing_stage, is_listed, daily_bar_known,
                            st_status_known,
                            is_st, st_type, is_suspended,
                            has_positive_volume, price_limit_known,
                            up_limit, down_limit, open_at_up_limit,
                            open_at_down_limit, close_at_up_limit,
                            close_at_down_limit, can_buy_at_open,
                            can_sell_at_open, t_plus_one_required,
                            eligible_for_research, restriction_reasons,
                            daily_batch_id, price_limit_batch_id,
                            st_status_batch_id
                        )
                        select
                            %s, ts_code, trade_date, exchange, market,
                            list_date, delist_date,
                            listing_trade_day_number, listing_age_known,
                            listing_stage, is_listed, daily_bar_known,
                            st_status_known,
                            is_st, st_type, is_suspended,
                            has_positive_volume, price_limit_known,
                            up_limit, down_limit, open_at_up_limit,
                            open_at_down_limit, close_at_up_limit,
                            close_at_down_limit,
                            (
                                is_listed and daily_bar_known
                                and not is_suspended
                                and has_positive_volume and price_limit_known
                                and not coalesce(open_at_up_limit, true)
                            ),
                            (
                                is_listed and daily_bar_known
                                and not is_suspended
                                and has_positive_volume and price_limit_known
                                and not coalesce(open_at_down_limit, true)
                            ),
                            true,
                            (
                                is_listed
                                and daily_bar_known
                                and listing_stage='seasoned'
                                and st_status_known
                                and not coalesce(is_st, true)
                                and not is_suspended
                                and has_positive_volume
                                and price_limit_known
                            ),
                            to_jsonb(array_remove(array[
                                case when not is_listed then 'not_listed' end,
                                case when listing_stage <> 'seasoned'
                                    then 'listing_stage_' || listing_stage end,
                                case when not st_status_known
                                    then 'st_status_unknown' end,
                                case when is_st is true then 'st_risk_warning' end,
                                case when is_suspended then 'suspended' end,
                                case when not daily_bar_known
                                    then 'daily_bar_missing' end,
                                case when not has_positive_volume
                                    then 'no_positive_volume' end,
                                case when not price_limit_known
                                    then 'price_limit_unknown' end,
                                case when open_at_up_limit is true
                                    then 'buy_blocked_open_up_limit' end,
                                case when open_at_down_limit is true
                                    then 'sell_blocked_open_down_limit' end
                            ]::text[], null)),
                            daily_batch_id, price_limit_batch_id,
                            st_status_batch_id
                        from directional
                        """
                    trade_dates = [
                        row["cal_date"]
                        for row in connection.execute(
                            """
                            select cal_date
                            from trade_calendar
                            where exchange='SSE' and is_open=true
                              and cal_date between %s and %s
                            order by cal_date
                            """,
                            (config.requested_start, config.requested_end),
                        ).fetchall()
                    ]
                    completed_row = connection.execute(
                        """
                        select max(trade_date) as completed_through
                        from daily_tradeability_snapshot
                        where calculation_run_id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    completed_through = (
                        completed_row["completed_through"] if completed_row else None
                    )
                    pending_dates = [
                        trade_date
                        for trade_date in trade_dates
                        if completed_through is None or trade_date > completed_through
                    ]
                    completed_prefix = len(trade_dates) - len(pending_dates)
                    chunk_size = 50
                    for offset in range(0, len(pending_dates), chunk_size):
                        chunk = pending_dates[offset : offset + chunk_size]
                        chunk_start = chunk[0]
                        chunk_end = chunk[-1]
                        connection.execute(
                            """
                            delete from daily_tradeability_snapshot
                            where calculation_run_id=%s
                              and trade_date between %s and %s
                            """,
                            (run_id, chunk_start, chunk_end),
                        )
                        connection.execute(
                            snapshot_sql,
                            (
                                chunk_start,
                                chunk_end,
                                chunk_start,
                                chunk_end,
                                chunk_start,
                                chunk_end,
                                chunk_start,
                                chunk_end,
                                config.minimum_listing_trade_days,
                                run_id,
                            ),
                        )
                        connection.commit()
                        completed_days = completed_prefix + offset + len(chunk)
                        progress = 30 + round(50 * completed_days / len(trade_dates))
                        self._set_progress(
                            connection,
                            run_id,
                            (f"building_daily_snapshots:{completed_days}/{len(trade_dates)}"),
                            progress,
                        )
                    self._set_progress(connection, run_id, "auditing_readiness", 85)
                    summary = connection.execute(
                        """
                        select
                            count(*)::bigint as snapshot_rows,
                            count(*) filter (
                                where st_status_known
                            )::bigint as st_known_rows,
                            count(*) filter (
                                where price_limit_known
                            )::bigint as price_limit_known_rows,
                            count(*) filter (
                                where eligible_for_research
                            )::bigint as eligible_rows,
                            count(*) filter (
                                where not can_buy_at_open
                            )::bigint as buy_blocked_rows,
                            count(*) filter (
                                where not can_sell_at_open
                            )::bigint as sell_blocked_rows
                        from daily_tradeability_snapshot
                        where calculation_run_id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if summary is None or int(summary["snapshot_rows"]) == 0:
                        raise TradeabilityError("没有生成可交易性快照")
                    total = int(summary["snapshot_rows"])
                    readiness = bool(
                        int(coverage["st_days"]) == int(coverage["expected_days"])
                        and int(coverage["price_limit_days"]) == int(coverage["expected_days"])
                        and int(summary["st_known_rows"]) == total
                        and int(summary["price_limit_known_rows"]) / total >= 0.99
                    )
                    connection.execute(
                        """
                        update tradeability_calculation_run
                        set status='succeeded',
                            governance_status=%s,
                            stage='completed',
                            progress_percent=100,
                            snapshot_row_count=%s,
                            st_known_row_count=%s,
                            price_limit_known_row_count=%s,
                            eligible_research_row_count=%s,
                            buy_open_blocked_row_count=%s,
                            sell_open_blocked_row_count=%s,
                            readiness_passed=%s,
                            configuration=configuration || jsonb_build_object(
                                'expected_trade_days', %s,
                                'st_complete_trade_days', %s,
                                'price_limit_complete_trade_days', %s,
                                'price_limit_row_coverage_gate', 0.99
                            ),
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            "ready" if readiness else "incomplete",
                            total,
                            summary["st_known_rows"],
                            summary["price_limit_known_rows"],
                            summary["eligible_rows"],
                            summary["buy_blocked_rows"],
                            summary["sell_blocked_rows"],
                            readiness,
                            coverage["expected_days"],
                            coverage["st_days"],
                            coverage["price_limit_days"],
                            run_id,
                        ),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_tradeability_v1'))"
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def _set_progress(
        self,
        connection: Any,
        run_id: UUID,
        stage: str,
        progress: int,
    ) -> None:
        connection.execute(
            "update tradeability_calculation_run set stage=%s, progress_percent=%s where id=%s",
            (stage, progress, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update tradeability_calculation_run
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
