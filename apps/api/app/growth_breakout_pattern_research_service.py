from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .growth_breakout_research_service import GrowthBreakoutResearchService
from .migrations import apply_migrations

RESEARCH_VERSION = "jz-growth-breakout-patterns-v1.0.0"
SAMPLING_POLICY = "first_signal_per_security_calendar_month"
ROUND_TRIP_COST_RATE = Decimal("0.0020")

PATTERNS: dict[str, dict[str, Any]] = {
    "volume_confirmed_breakout": {
        "name": "放量突破确认",
        "definition": {
            "trend": "MA20 > MA60",
            "price": "adjusted close > previous 20-trading-day adjusted close high",
            "volume": "verified supplier volume_ratio >= 1.5",
            "outlier_guard": "breakout strength <= 10%",
            "deduplication": "first signal per security and calendar month",
        },
    },
    "pullback_reacceleration": {
        "name": "缩量回调后再启动",
        "definition": {
            "trend": "MA20 > MA60 and close reclaims MA20",
            "pullback": "previous close <= previous MA20 and below close five days ago",
            "contraction": "previous verified volume_ratio <= 0.8",
            "trigger": "positive daily return and current volume_ratio >= 1.2",
            "deduplication": "first signal per security and calendar month",
        },
    },
}


class GrowthBreakoutPatternResearchError(RuntimeError):
    """Raised when the isolated sparse-pattern event study cannot finish."""


class GrowthBreakoutPatternResearchService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self, start_date: date, end_date: date) -> dict[str, Any]:
        if start_date > end_date:
            raise GrowthBreakoutPatternResearchError("开始日期不得晚于结束日期")
        if start_date > date(2020, 1, 2):
            raise GrowthBreakoutPatternResearchError("训练窗口必须从2020-01-02或更早开始")
        if end_date < date(2026, 7, 1):
            raise GrowthBreakoutPatternResearchError("测试窗口必须覆盖至2026-07-01")

        run_id = uuid4()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    insert into growth_breakout_research_run(
                        id, status, stage, progress_percent,
                        requested_start, requested_end, research_version,
                        sampling_policy, cost_configuration
                    ) values (%s, 'running', 'prepared', 0, %s, %s, %s, %s, %s)
                    """,
                    (
                        run_id,
                        start_date,
                        end_date,
                        RESEARCH_VERSION,
                        SAMPLING_POLICY,
                        Jsonb(
                            {
                                "round_trip_cost_proxy": str(ROUND_TRIP_COST_RATE),
                                "automatic_execution": False,
                                "production_ranking_changed": False,
                            }
                        ),
                    ),
                )
                connection.commit()
                connection.execute("set statement_timeout='240s'")
                connection.execute(
                    "select pg_advisory_lock("
                    "hashtext('jiuzhang_growth_breakout_pattern_research_v1'))"
                )
                try:
                    event_count = self._build_events(connection, run_id, start_date, end_date)
                    self._progress(
                        connection,
                        run_id,
                        "pattern_events_completed",
                        65,
                        snapshot_count=event_count,
                    )
                    evaluation_count = self._evaluate(connection, run_id)
                    self._progress(
                        connection,
                        run_id,
                        "monthly_evaluations_completed",
                        85,
                        evaluation_count=evaluation_count,
                    )
                    decisions = self._summarize(connection, run_id)
                    connection.execute(
                        """
                        update growth_breakout_research_run
                        set status='succeeded', stage='completed', progress_percent=100,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (run_id,),
                    )
                    connection.commit()
                finally:
                    connection.rollback()
                    connection.execute(
                        "select pg_advisory_unlock("
                        "hashtext('jiuzhang_growth_breakout_pattern_research_v1'))"
                    )
                    connection.commit()
            return {
                "run_id": run_id,
                "status": "succeeded",
                "research_version": RESEARCH_VERSION,
                "sampling_policy": SAMPLING_POLICY,
                "event_count": event_count,
                "evaluation_count": evaluation_count,
                "decisions": decisions,
                "production_scoring_changed": False,
            }
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    def latest(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select * from growth_breakout_research_run
                where research_version=%s
                order by started_at desc limit 1
                """,
                (RESEARCH_VERSION,),
            ).fetchone()
            if run is None:
                return {"status": "not_run", "decisions": []}
            summaries = connection.execute(
                """
                select pattern_code, pattern_name, definition,
                       train_evidence, validation_evidence, test_evidence,
                       readiness_status, reasons, production_scoring_changed
                from growth_breakout_pattern_research_summary
                where run_id=%s order by pattern_code
                """,
                (run["id"],),
            ).fetchall()
            return {"run": dict(run), "decisions": [dict(row) for row in summaries]}

    def _build_events(
        self,
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> int:
        securities = [
            str(row["ts_code"])
            for row in connection.execute(
                """
                select ts_code from security_master
                where exchange in ('SSE','SZSE')
                order by ts_code
                """
            ).fetchall()
        ]
        self._prepare_market_benchmark(connection, start_date, end_date)
        self._progress(
            connection,
            run_id,
            "market_benchmark_completed",
            5,
            snapshot_count=0,
        )
        chunks = self._security_batches(securities)
        total_count = 0
        for index, security_batch in enumerate(chunks, start=1):
            total_count += self._build_security_batch(
                connection, run_id, start_date, end_date, security_batch
            )
            self._progress(
                connection,
                run_id,
                f"pattern_events_{index}_of_{len(chunks)}",
                5 + int(index / len(chunks) * 55),
                snapshot_count=total_count,
            )
        return total_count

    @staticmethod
    def _security_batches(securities: list[str], batch_size: int = 300) -> list[list[str]]:
        chunks = [
            securities[index : index + batch_size]
            for index in range(0, len(securities), batch_size)
        ]
        if len(chunks) > 20:
            raise GrowthBreakoutPatternResearchError(
                "单次研究最多允许20个证券分片，请显式增大批次或缩小证券范围"
            )
        return chunks

    @staticmethod
    def _prepare_market_benchmark(connection: Any, start_date: date, end_date: date) -> None:
        connection.execute("drop table if exists tmp_growth_breakout_market_benchmark")
        connection.execute(
            """
            create temporary table tmp_growth_breakout_market_benchmark
            on commit preserve rows as
            select factor_trade_date as trade_date,
                   avg(forward_return_20::double precision)
                       as market_forward_return_20
            from daily_forward_return_label
            where factor_trade_date between %s and %s
              and forward_return_20 is not null
              and label_20_available_date<=current_date
            group by factor_trade_date
            """,
            (start_date, end_date),
        )
        connection.execute(
            """
            create unique index tmp_growth_breakout_market_benchmark_date_idx
            on tmp_growth_breakout_market_benchmark(trade_date)
            """
        )
        connection.commit()

    @staticmethod
    def _build_security_batch(
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
        securities: list[str],
    ) -> int:
        buffer_start = start_date - timedelta(days=240)
        cursor = connection.execute(
            """
            with base as materialized (
                select snapshot.ts_code, snapshot.trade_date,
                       snapshot.signal_available_date,
                       snapshot.hfq_close::double precision as hfq_close,
                       snapshot.return_1d::double precision as return_1d,
                       metric.volume_ratio::double precision as relative_volume,
                       null::double precision as size_log_mv_standardized,
                       null::double precision as volatility_20_standardized
                from daily_factor_snapshot snapshot
                join daily_basic_metric metric
                  on metric.ts_code=snapshot.ts_code
                 and metric.trade_date=snapshot.trade_date
                where snapshot.trade_date between %s and %s
                  and snapshot.ts_code=any(%s)
                  and snapshot.signal_available_date is not null
                  and snapshot.quality_status='valid'
                  and snapshot.observed_tradeable=true
                  and metric.quality_status='valid'
                  and metric.volume_ratio>0
            ), rolling as materialized (
                select base.*,
                       count(*) over security_window_60 as observations_60,
                       avg(hfq_close) over security_window_20 as ma20,
                       avg(hfq_close) over security_window_60 as ma60,
                       max(hfq_close) over security_previous_20 as prior_high_20,
                       lag(hfq_close, 1) over security_history as previous_close,
                       lag(hfq_close, 5) over security_history as close_5_days_ago
                from base
                window
                    security_history as (
                        partition by ts_code order by trade_date
                    ),
                    security_window_20 as (
                        partition by ts_code order by trade_date
                        rows between 19 preceding and current row
                    ),
                    security_window_60 as (
                        partition by ts_code order by trade_date
                        rows between 59 preceding and current row
                    ),
                    security_previous_20 as (
                        partition by ts_code order by trade_date
                        rows between 20 preceding and 1 preceding
                    )
            ), features as materialized (
                select rolling.*,
                       hfq_close/nullif(prior_high_20, 0)-1 as breakout_strength,
                       hfq_close/nullif(ma20, 0)-1 as price_to_ma20,
                       ma20/nullif(ma60, 0)-1 as ma20_to_ma60
                from rolling
                where observations_60=60 and trade_date between %s and %s
            ), lagged as materialized (
                select features.*,
                       lag(ma20, 1) over security_history as previous_ma20,
                       lag(relative_volume, 1) over security_history
                           as previous_relative_volume
                from features
                window security_history as (
                    partition by ts_code order by trade_date
                )
            ), raw_signals as materialized (
                select lagged.*, 'volume_confirmed_breakout'::text as pattern_code,
                       breakout_strength * ln(greatest(relative_volume, 1.0))
                           as signal_score
                from lagged
                where hfq_close>prior_high_20
                  and relative_volume>=1.5
                  and ma20>ma60
                  and breakout_strength<=0.10
                union all
                select lagged.*, 'pullback_reacceleration'::text as pattern_code,
                       price_to_ma20 + 0.25*ln(greatest(relative_volume, 1.0))
                           as signal_score
                from lagged
                where hfq_close>ma20 and ma20>ma60
                  and previous_close<=previous_ma20
                  and previous_close<close_5_days_ago
                  and previous_relative_volume<=0.8
                  and relative_volume>=1.2
                  and return_1d>0
            ), deduplicated as materialized (
                select raw_signals.*,
                       row_number() over (
                           partition by pattern_code, ts_code,
                               date_trunc('month', trade_date)
                           order by trade_date
                       ) as month_signal_number
                from raw_signals
            ), selected as materialized (
                select * from deduplicated where month_signal_number=1
            ), industry as (
                select selected.pattern_code, selected.ts_code, selected.trade_date,
                       count(membership.l1_code)::integer as match_count,
                       min(membership.l1_code) as l1_code
                from selected
                left join security_industry_membership membership
                  on membership.classification_source='SW2021'
                 and membership.ts_code=selected.ts_code
                 and membership.valid_from<=selected.trade_date
                 and (
                    membership.valid_to_exclusive is null
                    or membership.valid_to_exclusive>selected.trade_date
                 )
                group by selected.pattern_code, selected.ts_code, selected.trade_date
            )
            insert into growth_breakout_pattern_event(
                run_id, pattern_code, ts_code, trade_date,
                signal_available_date, evaluation_available_date,
                forward_return_20, market_forward_return_20,
                excess_forward_return_20, signal_score, relative_volume,
                price_to_ma20, ma20_to_ma60, size_log_mv_standardized,
                volatility_20_standardized, industry_l1_code,
                industry_membership_status
            )
            select %s, selected.pattern_code, selected.ts_code, selected.trade_date,
                   selected.signal_available_date, label.label_20_available_date,
                   label.forward_return_20::double precision,
                   market.market_forward_return_20,
                   label.forward_return_20::double precision
                       - market.market_forward_return_20,
                   selected.signal_score, selected.relative_volume,
                   selected.price_to_ma20, selected.ma20_to_ma60,
                   selected.size_log_mv_standardized,
                   selected.volatility_20_standardized,
                   case when industry.match_count=1 then industry.l1_code end,
                   case
                     when industry.match_count=1 then 'available'
                     when industry.match_count=0 then 'unavailable'
                     else 'ambiguous'
                   end
            from selected
            join daily_forward_return_label label
              on label.ts_code=selected.ts_code
             and label.factor_trade_date=selected.trade_date
            join tmp_growth_breakout_market_benchmark market
              on market.trade_date=selected.trade_date
            join industry
              on industry.pattern_code=selected.pattern_code
             and industry.ts_code=selected.ts_code
             and industry.trade_date=selected.trade_date
            where label.forward_return_20 is not null
              and label.label_20_available_date<=current_date
              and selected.signal_available_date<=label.label_20_available_date
            on conflict (run_id, pattern_code, ts_code, trade_date) do nothing
            """,
            (buffer_start, end_date, securities, start_date, end_date, run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    @staticmethod
    def _evaluate(connection: Any, run_id: UUID) -> int:
        cursor = connection.execute(
            """
            with monthly as materialized (
                select date_trunc('month', trade_date)::date as month_date,
                       pattern_code, count(*)::integer as event_count,
                       avg(forward_return_20) as mean_forward_return_20,
                       percentile_cont(0.5) within group (
                           order by forward_return_20
                       ) as median_forward_return_20,
                       avg((forward_return_20>0)::integer)::double precision
                           as positive_return_ratio,
                       avg(market_forward_return_20)
                           as mean_market_forward_return_20,
                       avg(excess_forward_return_20)
                           as mean_excess_forward_return_20,
                       avg(forward_return_20)-%s
                           as mean_cost_adjusted_return_20,
                       avg(size_log_mv_standardized) as mean_size_exposure,
                       avg(volatility_20_standardized)
                           as mean_volatility_exposure
                from growth_breakout_pattern_event
                where run_id=%s
                group by month_date, pattern_code
            ), industry_counts as (
                select date_trunc('month', trade_date)::date as month_date,
                       pattern_code, industry_l1_code, count(*)::integer as event_count
                from growth_breakout_pattern_event
                where run_id=%s and industry_membership_status='available'
                group by month_date, pattern_code, industry_l1_code
            ), industry_monthly as (
                select month_date, pattern_code,
                       count(*)::integer as distinct_industry_count,
                       max(event_count)::double precision
                           /nullif(sum(event_count), 0) as maximum_industry_share
                from industry_counts group by month_date, pattern_code
            )
            insert into growth_breakout_pattern_monthly_evaluation(
                run_id, month_date, pattern_code, event_count,
                mean_forward_return_20, median_forward_return_20,
                positive_return_ratio, mean_market_forward_return_20,
                mean_excess_forward_return_20, positive_excess_month,
                mean_cost_adjusted_return_20, distinct_industry_count,
                maximum_industry_share, mean_size_exposure,
                mean_volatility_exposure
            )
            select %s, monthly.month_date, monthly.pattern_code,
                   monthly.event_count, monthly.mean_forward_return_20,
                   monthly.median_forward_return_20,
                   monthly.positive_return_ratio,
                   monthly.mean_market_forward_return_20,
                   monthly.mean_excess_forward_return_20,
                   monthly.mean_excess_forward_return_20>0,
                   monthly.mean_cost_adjusted_return_20,
                   coalesce(industry.distinct_industry_count, 0),
                   industry.maximum_industry_share,
                   monthly.mean_size_exposure,
                   monthly.mean_volatility_exposure
            from monthly
            left join industry_monthly industry
              on industry.month_date=monthly.month_date
             and industry.pattern_code=monthly.pattern_code
            on conflict (run_id, month_date, pattern_code) do update set
                event_count=excluded.event_count,
                mean_forward_return_20=excluded.mean_forward_return_20,
                median_forward_return_20=excluded.median_forward_return_20,
                positive_return_ratio=excluded.positive_return_ratio,
                mean_market_forward_return_20=excluded.mean_market_forward_return_20,
                mean_excess_forward_return_20=excluded.mean_excess_forward_return_20,
                positive_excess_month=excluded.positive_excess_month,
                mean_cost_adjusted_return_20=excluded.mean_cost_adjusted_return_20,
                distinct_industry_count=excluded.distinct_industry_count,
                maximum_industry_share=excluded.maximum_industry_share,
                mean_size_exposure=excluded.mean_size_exposure,
                mean_volatility_exposure=excluded.mean_volatility_exposure
            """,
            (ROUND_TRIP_COST_RATE, run_id, run_id, run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _summarize(self, connection: Any, run_id: UUID) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select pattern_code,
                   case
                     when month_date<=date '2022-12-31' then 'train'
                     when month_date<=date '2024-12-31' then 'validation'
                     else 'test'
                   end as fold,
                   count(*)::integer as observation_months,
                   sum(event_count)::integer as total_event_count,
                   avg(event_count)::double precision as average_monthly_events,
                   sum(mean_forward_return_20*event_count)/sum(event_count)
                       as mean_forward_return_20,
                   sum(positive_return_ratio*event_count)/sum(event_count)
                       as positive_return_ratio,
                   sum(mean_excess_forward_return_20*event_count)/sum(event_count)
                       as mean_excess_forward_return_20,
                   avg((positive_excess_month)::integer)::double precision
                       as positive_excess_month_ratio,
                   sum(mean_cost_adjusted_return_20*event_count)/sum(event_count)
                       as mean_cost_adjusted_return_20,
                   max(maximum_industry_share) as maximum_industry_share,
                   sum(mean_size_exposure*event_count)/sum(event_count)
                       as mean_size_exposure,
                   sum(mean_volatility_exposure*event_count)/sum(event_count)
                       as mean_volatility_exposure
            from growth_breakout_pattern_monthly_evaluation
            where run_id=%s
            group by pattern_code, fold order by pattern_code, fold
            """,
            (run_id,),
        ).fetchall()
        by_pattern: dict[str, dict[str, dict[str, Any]]] = {}
        for row in rows:
            evidence = {
                key: GrowthBreakoutResearchService._json_safe(value)
                for key, value in dict(row).items()
                if key not in {"pattern_code", "fold"}
            }
            by_pattern.setdefault(str(row["pattern_code"]), {})[str(row["fold"])] = evidence

        decisions: list[dict[str, Any]] = []
        for pattern_code, metadata in PATTERNS.items():
            folds = by_pattern.get(pattern_code, {})
            reasons = self._gate_reasons(folds)
            minimum_samples = self._minimum_samples_ready(folds)
            readiness = (
                "candidate" if not reasons else "research_only" if minimum_samples else "not_ready"
            )
            payload = {
                "pattern_code": pattern_code,
                "pattern_name": metadata["name"],
                "definition": metadata["definition"],
                "train_evidence": folds.get("train", {}),
                "validation_evidence": folds.get("validation", {}),
                "test_evidence": folds.get("test", {}),
                "readiness_status": readiness,
                "reasons": reasons,
                "production_scoring_changed": False,
            }
            connection.execute(
                """
                insert into growth_breakout_pattern_research_summary(
                    run_id, pattern_code, pattern_name, definition,
                    train_evidence, validation_evidence, test_evidence,
                    readiness_status, reasons, production_scoring_changed
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, false)
                on conflict (run_id, pattern_code) do update set
                    definition=excluded.definition,
                    train_evidence=excluded.train_evidence,
                    validation_evidence=excluded.validation_evidence,
                    test_evidence=excluded.test_evidence,
                    readiness_status=excluded.readiness_status,
                    reasons=excluded.reasons,
                    production_scoring_changed=false
                """,
                (
                    run_id,
                    pattern_code,
                    metadata["name"],
                    Jsonb(metadata["definition"]),
                    Jsonb(payload["train_evidence"]),
                    Jsonb(payload["validation_evidence"]),
                    Jsonb(payload["test_evidence"]),
                    readiness,
                    Jsonb(reasons),
                ),
            )
            decisions.append(payload)
        connection.commit()
        return decisions

    @classmethod
    def _gate_reasons(cls, folds: dict[str, dict[str, Any]]) -> list[str]:
        reasons: list[str] = []
        validation = folds.get("validation", {})
        test = folds.get("test", {})
        if int(validation.get("observation_months") or 0) < 18:
            reasons.append("sample:validation_months_below_18")
        if int(test.get("observation_months") or 0) < 12:
            reasons.append("sample:test_months_below_12")
        for fold_name, evidence in (("validation", validation), ("test", test)):
            if int(evidence.get("total_event_count") or 0) < 500:
                reasons.append(f"sample:{fold_name}_events_below_500")
            if cls._number(evidence.get("average_monthly_events")) < 20:
                reasons.append(f"sample:{fold_name}_monthly_events_below_20")
            if cls._number(evidence.get("mean_excess_forward_return_20")) <= 0:
                reasons.append(f"excess:{fold_name}_mean_not_positive")
            if cls._number(evidence.get("positive_excess_month_ratio")) <= 0.50:
                reasons.append(f"stability:{fold_name}_positive_month_ratio_not_above_50pct")
            if cls._number(evidence.get("mean_cost_adjusted_return_20")) <= 0:
                reasons.append(f"cost:{fold_name}_return_not_positive")
            if cls._number(evidence.get("positive_return_ratio")) <= 0.50:
                reasons.append(f"hit_rate:{fold_name}_not_above_50pct")
            if cls._number(evidence.get("maximum_industry_share")) > 0.35:
                reasons.append(f"concentration:{fold_name}_industry_share_above_35pct")
        return reasons

    @staticmethod
    def _minimum_samples_ready(folds: dict[str, dict[str, Any]]) -> bool:
        validation = folds.get("validation", {})
        test = folds.get("test", {})
        return (
            int(validation.get("observation_months") or 0) >= 18
            and int(test.get("observation_months") or 0) >= 12
            and int(validation.get("total_event_count") or 0) >= 500
            and int(test.get("total_event_count") or 0) >= 500
        )

    @staticmethod
    def _number(value: Any) -> float:
        return float(value) if value is not None else 0.0

    @staticmethod
    def _progress(
        connection: Any,
        run_id: UUID,
        stage: str,
        progress: int,
        *,
        snapshot_count: int | None = None,
        evaluation_count: int | None = None,
    ) -> None:
        connection.execute(
            """
            update growth_breakout_research_run
            set stage=%s, progress_percent=%s,
                snapshot_row_count=coalesce(%s, snapshot_row_count),
                evaluation_row_count=coalesce(%s, evaluation_row_count)
            where id=%s
            """,
            (stage, progress, snapshot_count, evaluation_count, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update growth_breakout_research_run
                    set status='failed', stage='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:1000], run_id),
                )
                connection.commit()
        except Exception:
            return
