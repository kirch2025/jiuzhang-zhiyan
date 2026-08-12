from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

RESEARCH_VERSION = "jz-growth-breakout-candidates-v1.0.0"
SAMPLING_POLICY = "month_end_nonoverlap_20d"
ROUND_TRIP_COST_RATE = Decimal("0.0020")
MINIMUM_MONTH_SAMPLE = 500

FACTOR_NAMES = {
    "bollinger_compression": "布林带压缩",
    "volume_expansion": "成交量放大",
}


class GrowthBreakoutResearchError(RuntimeError):
    """Raised when the isolated growth-breakout candidate study cannot finish."""


class GrowthBreakoutResearchService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self, start_date: date, end_date: date) -> dict[str, Any]:
        if start_date > end_date:
            raise GrowthBreakoutResearchError("开始日期不得晚于结束日期")
        if start_date > date(2020, 1, 2):
            raise GrowthBreakoutResearchError("预注册训练窗口必须从2020-01-02或更早开始")
        if end_date < date(2026, 7, 1):
            raise GrowthBreakoutResearchError("预注册测试窗口必须覆盖至2026-07-01")

        run_id = uuid4()
        cost_configuration = {
            "commission_rate": "0.00025",
            "stamp_duty_rate": "0.0005",
            "slippage_rate": "0.0005",
            "round_trip_cost_proxy": str(ROUND_TRIP_COST_RATE),
            "automatic_execution": False,
        }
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
                        Jsonb(cost_configuration),
                    ),
                )
                connection.commit()
                connection.execute("set statement_timeout='180s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_growth_breakout_research_v1'))"
                )
                try:
                    snapshot_count = self._build_snapshots(connection, run_id, start_date, end_date)
                    self._progress(
                        connection,
                        run_id,
                        "monthly_snapshots_completed",
                        55,
                        snapshot_count=snapshot_count,
                    )
                    evaluation_count = self._evaluate(connection, run_id)
                    self._progress(
                        connection,
                        run_id,
                        "monthly_evaluations_completed",
                        82,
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
                    connection.execute(
                        "select pg_advisory_unlock("
                        "hashtext('jiuzhang_growth_breakout_research_v1'))"
                    )
            return {
                "run_id": run_id,
                "status": "succeeded",
                "research_version": RESEARCH_VERSION,
                "sampling_policy": SAMPLING_POLICY,
                "snapshot_row_count": snapshot_count,
                "evaluation_row_count": evaluation_count,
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
                order by started_at desc limit 1
                """
            ).fetchone()
            if run is None:
                return {"status": "not_run", "decisions": []}
            summaries = connection.execute(
                """
                select factor_code, factor_name, train_evidence,
                       validation_evidence, test_evidence,
                       readiness_status, reasons, production_scoring_changed
                from growth_breakout_research_summary
                where run_id=%s order by factor_code
                """,
                (run["id"],),
            ).fetchall()
            return {
                "run": dict(run),
                "decisions": [dict(row) for row in summaries],
            }

    @staticmethod
    def _build_snapshots(
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> int:
        buffer_start = start_date - timedelta(days=120)
        cursor = connection.execute(
            """
            with month_ends as (
                select max(cal_date) as trade_date
                from trade_calendar
                where exchange='SSE' and is_open=true
                  and cal_date between %s and %s
                group by date_trunc('month', cal_date)
            ), series as materialized (
                select snapshot.ts_code, snapshot.trade_date,
                       snapshot.signal_available_date,
                       metric.volume_ratio::double precision as volume_ratio,
                       avg(snapshot.hfq_close::double precision)
                           over security_window as mean_20,
                       stddev_samp(snapshot.hfq_close::double precision)
                           over security_window as stddev_20,
                       count(*) over security_window as observations_20
                from daily_factor_snapshot snapshot
                join daily_basic_metric metric
                  on metric.ts_code=snapshot.ts_code
                 and metric.trade_date=snapshot.trade_date
                join security_master master on master.ts_code=snapshot.ts_code
                where snapshot.trade_date between %s and %s
                  and snapshot.quality_status='valid'
                  and snapshot.observed_tradeable=true
                  and metric.quality_status='valid'
                  and master.exchange in ('SSE','SZSE')
                window security_window as (
                    partition by snapshot.ts_code order by snapshot.trade_date
                    rows between 19 preceding and current row
                )
            ), month_features as materialized (
                select series.*
                from series join month_ends using (trade_date)
                where series.observations_20=20 and series.mean_20>0
            ), industry as (
                select feature.ts_code, feature.trade_date,
                       count(membership.l1_code)::integer as match_count,
                       min(membership.l1_code) as l1_code
                from month_features feature
                left join security_industry_membership membership
                  on membership.classification_source='SW2021'
                 and membership.ts_code=feature.ts_code
                 and membership.valid_from<=feature.trade_date
                 and (
                    membership.valid_to_exclusive is null
                    or membership.valid_to_exclusive>feature.trade_date
                 )
                group by feature.ts_code, feature.trade_date
            )
            insert into growth_breakout_monthly_snapshot(
                run_id, ts_code, trade_date, signal_available_date,
                evaluation_available_date, forward_return_20,
                bollinger_compression, volume_expansion,
                size_log_mv_standardized, volatility_20_standardized,
                industry_l1_code, industry_membership_status
            )
            select %s, feature.ts_code, feature.trade_date,
                   feature.signal_available_date,
                   label.label_20_available_date,
                   label.forward_return_20::double precision,
                   -(4.0*feature.stddev_20/feature.mean_20),
                   ln(greatest(feature.volume_ratio, 0.000001)),
                   processed.size_log_mv_standardized,
                   processed.volatility_20_standardized,
                   case when industry.match_count=1 then industry.l1_code end,
                   case
                     when industry.match_count=1 then 'available'
                     when industry.match_count=0 then 'unavailable'
                     else 'ambiguous'
                   end
            from month_features feature
            join daily_forward_return_label label
              on label.ts_code=feature.ts_code
             and label.factor_trade_date=feature.trade_date
            join daily_factor_processed processed
              on processed.ts_code=feature.ts_code
             and processed.trade_date=feature.trade_date
            join industry
              on industry.ts_code=feature.ts_code
             and industry.trade_date=feature.trade_date
            where label.forward_return_20 is not null
              and label.label_20_available_date<=current_date
              and feature.signal_available_date is not null
            on conflict (run_id, ts_code, trade_date) do nothing
            """,
            (start_date, end_date, buffer_start, end_date, run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    @staticmethod
    def _evaluate(connection: Any, run_id: UUID) -> int:
        cursor = connection.execute(
            """
            with factor_rows as materialized (
                select snapshot.ts_code, snapshot.trade_date,
                       snapshot.forward_return_20,
                       snapshot.size_log_mv_standardized,
                       snapshot.volatility_20_standardized,
                       snapshot.industry_l1_code,
                       snapshot.industry_membership_status,
                       factor.factor_code, factor.factor_value
                from growth_breakout_monthly_snapshot snapshot
                cross join lateral (values
                    ('bollinger_compression', snapshot.bollinger_compression),
                    ('volume_expansion', snapshot.volume_expansion)
                ) as factor(factor_code, factor_value)
                where snapshot.run_id=%s and factor.factor_value is not null
            ), ranked as materialized (
                select factor_rows.*,
                       percent_rank() over (
                         partition by trade_date, factor_code order by factor_value
                       ) as factor_rank,
                       percent_rank() over (
                         partition by trade_date, factor_code order by forward_return_20
                       ) as return_rank,
                       percent_rank() over (
                         partition by trade_date, factor_code
                         order by size_log_mv_standardized
                       ) as size_rank,
                       percent_rank() over (
                         partition by trade_date, factor_code
                         order by volatility_20_standardized
                       ) as volatility_rank,
                       ntile(5) over (
                         partition by trade_date, factor_code order by factor_value
                       ) as quintile
                from factor_rows
            ), industry_base as materialized (
                select ranked.*,
                       count(*) over (
                         partition by trade_date, factor_code, industry_l1_code
                       ) as industry_count
                from ranked
                where industry_membership_status='available'
            ), industry_ranked as (
                select industry_base.*,
                       percent_rank() over (
                         partition by trade_date, factor_code, industry_l1_code
                         order by factor_value
                       ) as industry_factor_rank,
                       percent_rank() over (
                         partition by trade_date, factor_code, industry_l1_code
                         order by forward_return_20
                       ) as industry_return_rank
                from industry_base where industry_count>=5
            ), universe as (
                select trade_date, count(*)::integer as universe_count
                from daily_factor_processed
                where trade_date=any(
                    select distinct trade_date
                    from growth_breakout_monthly_snapshot where run_id=%s
                )
                group by trade_date
            ), raw_daily as (
                select trade_date, factor_code, count(*)::integer as sample_count,
                       corr(factor_rank, return_rank) as rank_ic,
                       corr(factor_rank, size_rank) as size_correlation,
                       corr(factor_rank, volatility_rank) as volatility_correlation,
                       avg(forward_return_20) filter (where quintile=1) as q1_return,
                       avg(forward_return_20) filter (where quintile=5) as q5_return
                from ranked group by trade_date, factor_code
                having count(*)>=%s
            ), industry_daily as (
                select trade_date, factor_code,
                       count(*)::integer as industry_sample_count,
                       corr(industry_factor_rank, industry_return_rank)
                           as industry_rank_ic
                from industry_ranked group by trade_date, factor_code
            ), top_members as materialized (
                select trade_date, factor_code, ts_code, forward_return_20
                from ranked where quintile=5
            ), date_pairs as (
                select trade_date, factor_code,
                       lag(trade_date) over (
                         partition by factor_code order by trade_date
                       ) as previous_date
                from (select distinct trade_date, factor_code from top_members) dates
            ), top_stats as (
                select pair.trade_date, pair.factor_code,
                       count(current_member.ts_code)::integer as member_count,
                       count(previous_member.ts_code)::integer as retained_count
                from date_pairs pair
                join top_members current_member
                  on current_member.trade_date=pair.trade_date
                 and current_member.factor_code=pair.factor_code
                left join top_members previous_member
                  on previous_member.trade_date=pair.previous_date
                 and previous_member.factor_code=pair.factor_code
                 and previous_member.ts_code=current_member.ts_code
                group by pair.trade_date, pair.factor_code
            )
            insert into growth_breakout_monthly_evaluation(
                run_id, trade_date, factor_code, sample_count, coverage_ratio,
                rank_ic, industry_sample_count, industry_coverage_ratio,
                industry_neutral_rank_ic, size_rank_correlation,
                volatility_rank_correlation, positive_rank_ic,
                q1_return, q5_return, q5_q1_spread,
                top_quintile_turnover, top_quintile_cost_adjusted_return
            )
            select %s, raw.trade_date, raw.factor_code, raw.sample_count,
                   raw.sample_count::numeric/nullif(universe.universe_count, 0),
                   raw.rank_ic,
                   coalesce(industry.industry_sample_count, 0),
                   coalesce(industry.industry_sample_count, 0)::numeric
                       / nullif(raw.sample_count, 0),
                   industry.industry_rank_ic,
                   raw.size_correlation, raw.volatility_correlation,
                   raw.rank_ic>0,
                   raw.q1_return, raw.q5_return,
                   raw.q5_return-raw.q1_return,
                   1.0-top.retained_count::double precision
                       / nullif(top.member_count, 0),
                   raw.q5_return - (
                       1.0-top.retained_count::double precision
                           / nullif(top.member_count, 0)
                   ) * %s
            from raw_daily raw
            join universe on universe.trade_date=raw.trade_date
            left join industry_daily industry
              on industry.trade_date=raw.trade_date
             and industry.factor_code=raw.factor_code
            join top_stats top
              on top.trade_date=raw.trade_date
             and top.factor_code=raw.factor_code
            on conflict (run_id, trade_date, factor_code) do update set
                sample_count=excluded.sample_count,
                coverage_ratio=excluded.coverage_ratio,
                rank_ic=excluded.rank_ic,
                industry_sample_count=excluded.industry_sample_count,
                industry_coverage_ratio=excluded.industry_coverage_ratio,
                industry_neutral_rank_ic=excluded.industry_neutral_rank_ic,
                size_rank_correlation=excluded.size_rank_correlation,
                volatility_rank_correlation=excluded.volatility_rank_correlation,
                positive_rank_ic=excluded.positive_rank_ic,
                q1_return=excluded.q1_return,
                q5_return=excluded.q5_return,
                q5_q1_spread=excluded.q5_q1_spread,
                top_quintile_turnover=excluded.top_quintile_turnover,
                top_quintile_cost_adjusted_return=
                    excluded.top_quintile_cost_adjusted_return
            """,
            (run_id, run_id, MINIMUM_MONTH_SAMPLE, run_id, ROUND_TRIP_COST_RATE),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _summarize(self, connection: Any, run_id: UUID) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select factor_code,
                   case
                     when trade_date<=date '2022-12-31' then 'train'
                     when trade_date<=date '2024-12-31' then 'validation'
                     else 'test'
                   end as fold,
                   count(*)::integer as observation_months,
                   avg(sample_count)::integer as average_sample_count,
                   avg(coverage_ratio) as average_coverage,
                   avg(rank_ic) as mean_rank_ic,
                   avg((positive_rank_ic)::integer)::double precision
                       as positive_rank_ic_ratio,
                   avg(industry_coverage_ratio) as average_industry_coverage,
                   avg(industry_neutral_rank_ic) as mean_industry_rank_ic,
                   avg(size_rank_correlation) as mean_size_correlation,
                   avg(volatility_rank_correlation) as mean_volatility_correlation,
                   avg(q5_q1_spread) as mean_q5_q1_spread,
                   avg(top_quintile_turnover) as mean_top_quintile_turnover,
                   avg(top_quintile_cost_adjusted_return)
                       as mean_cost_adjusted_top_return
            from growth_breakout_monthly_evaluation
            where run_id=%s
            group by factor_code, fold order by factor_code, fold
            """,
            (run_id,),
        ).fetchall()
        by_factor: dict[str, dict[str, dict[str, Any]]] = {}
        for row in rows:
            evidence = {
                key: self._json_safe(value)
                for key, value in dict(row).items()
                if key not in {"factor_code", "fold"}
            }
            by_factor.setdefault(str(row["factor_code"]), {})[str(row["fold"])] = evidence

        decisions: list[dict[str, Any]] = []
        for factor_code, factor_name in FACTOR_NAMES.items():
            folds = by_factor.get(factor_code, {})
            reasons = self._gate_reasons(folds)
            coverage_ready = all(
                self._number(folds.get(fold, {}).get("average_coverage")) >= 0.70
                for fold in ("validation", "test")
            )
            minimum_samples = (
                int(folds.get("validation", {}).get("observation_months") or 0) >= 18
                and int(folds.get("test", {}).get("observation_months") or 0) >= 12
            )
            readiness = (
                "candidate"
                if not reasons
                else "research_only"
                if coverage_ready and minimum_samples
                else "not_ready"
            )
            payload = {
                "factor_code": factor_code,
                "factor_name": factor_name,
                "train_evidence": folds.get("train", {}),
                "validation_evidence": folds.get("validation", {}),
                "test_evidence": folds.get("test", {}),
                "readiness_status": readiness,
                "reasons": reasons,
                "production_scoring_changed": False,
            }
            connection.execute(
                """
                insert into growth_breakout_research_summary(
                    run_id, factor_code, factor_name, train_evidence,
                    validation_evidence, test_evidence, readiness_status,
                    reasons, production_scoring_changed
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, false)
                on conflict (run_id, factor_code) do update set
                    train_evidence=excluded.train_evidence,
                    validation_evidence=excluded.validation_evidence,
                    test_evidence=excluded.test_evidence,
                    readiness_status=excluded.readiness_status,
                    reasons=excluded.reasons,
                    production_scoring_changed=false
                """,
                (
                    run_id,
                    factor_code,
                    factor_name,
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
            if cls._number(evidence.get("average_coverage")) < 0.70:
                reasons.append(f"coverage:{fold_name}_below_70pct")
            if cls._number(evidence.get("mean_rank_ic")) < 0.01:
                reasons.append(f"rank_ic:{fold_name}_below_0_01")
            if cls._number(evidence.get("positive_rank_ic_ratio")) <= 0.50:
                reasons.append(f"stability:{fold_name}_positive_ratio_not_above_50pct")
            if cls._number(evidence.get("mean_industry_rank_ic")) < 0.005:
                reasons.append(f"industry:{fold_name}_rank_ic_below_0_005")
            if cls._number(evidence.get("mean_q5_q1_spread")) <= 0:
                reasons.append(f"monotonicity:{fold_name}_q5_q1_not_positive")
            if cls._number(evidence.get("mean_cost_adjusted_top_return")) <= 0:
                reasons.append(f"cost:{fold_name}_top_return_not_positive")
            if abs(cls._number(evidence.get("mean_size_correlation"))) >= 0.50:
                reasons.append(f"collinearity:{fold_name}_size_abs_at_least_0_50")
            if abs(cls._number(evidence.get("mean_volatility_correlation"))) >= 0.80:
                reasons.append(f"collinearity:{fold_name}_volatility_abs_at_least_0_80")
        return reasons

    @staticmethod
    def _number(value: Any) -> float:
        return float(value) if value is not None else 0.0

    @classmethod
    def _json_safe(cls, value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, (date, UUID)):
            return str(value)
        if isinstance(value, dict):
            return {key: cls._json_safe(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls._json_safe(item) for item in value]
        return value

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
