from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .growth_breakout_research_service import GrowthBreakoutResearchService
from .migrations import apply_migrations

RESEARCH_VERSION = "jz-growth-breakout-conditioned-v1.0.0"
SOURCE_RESEARCH_VERSION = "jz-growth-breakout-patterns-v1.0.0"
SAMPLING_POLICY = "reuse_governed_sparse_pattern_events_without_resampling"
ROUND_TRIP_COST_RATE = Decimal("0.0020")

CONDITIONS: dict[str, dict[str, Any]] = {
    "market_support": {
        "name": "市场顺风确认",
        "definition": {
            "breadth": "signal-date advancer ratio >= 50%",
            "trend": "signal-date market median 20-day momentum > 0",
            "missing_policy": "missing evidence is excluded, never filled with zero",
        },
    },
    "industry_relative_strength": {
        "name": "行业相对强势确认",
        "definition": {
            "membership": "point-in-time SW2021 level-1 membership",
            "breadth_guard": "at least five valid industry constituents",
            "strength": "industry mean 20-day momentum > market mean 20-day momentum",
            "missing_policy": "missing or ambiguous industry evidence is excluded",
        },
    },
    "financial_quality_guard": {
        "name": "财务质量保护",
        "definition": {
            "point_in_time": "report known_at and report_period <= signal trade date",
            "freshness": "report period is no more than 200 calendar days old",
            "quality": "parent net profit > 0 and ROE > 0",
            "missing_policy": "missing financial evidence is excluded, never imputed",
        },
    },
    "full_confirmation": {
        "name": "市场行业财务全确认",
        "definition": {
            "market": "market_support must pass",
            "industry": "industry_relative_strength must pass",
            "financial": "financial_quality_guard must pass",
            "missing_policy": "all three evidence families must be available and pass",
        },
    },
}


class GrowthBreakoutConditionResearchError(RuntimeError):
    """Raised when the isolated conditioned event study cannot finish."""


class GrowthBreakoutConditionResearchService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self) -> dict[str, Any]:
        run_id = uuid4()
        source_run_id: UUID | None = None
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                source = connection.execute(
                    """
                    select id, requested_start, requested_end
                    from growth_breakout_research_run
                    where research_version=%s and status='succeeded'
                    order by completed_at desc limit 1
                    """,
                    (SOURCE_RESEARCH_VERSION,),
                ).fetchone()
                if source is None:
                    raise GrowthBreakoutConditionResearchError(
                        "No succeeded governed pattern-event run is available."
                    )
                source_run_id = source["id"]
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
                        source["requested_start"],
                        source["requested_end"],
                        RESEARCH_VERSION,
                        SAMPLING_POLICY,
                        Jsonb(
                            {
                                "source_run_id": str(source_run_id),
                                "round_trip_cost_proxy": str(ROUND_TRIP_COST_RATE),
                                "conditions_pre_registered": list(CONDITIONS),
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
                    "hashtext('jiuzhang_growth_breakout_condition_research_v1'))"
                )
                try:
                    self._prepare_context(connection, source_run_id)
                    self._progress(connection, run_id, "context_completed", 25)
                    evidence_count = self._build_evidence(
                        connection, run_id, source_run_id
                    )
                    self._progress(
                        connection,
                        run_id,
                        "point_in_time_evidence_completed",
                        55,
                        snapshot_count=evidence_count,
                    )
                    selected_count = self._select_conditions(connection, run_id)
                    self._progress(
                        connection,
                        run_id,
                        "condition_subsets_completed",
                        70,
                    )
                    evaluation_count = self._evaluate(connection, run_id)
                    self._progress(
                        connection,
                        run_id,
                        "monthly_evaluations_completed",
                        85,
                        evaluation_count=evaluation_count,
                    )
                    decisions = self._summarize(
                        connection, run_id, source_run_id
                    )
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
                        "hashtext('jiuzhang_growth_breakout_condition_research_v1'))"
                    )
                    connection.commit()
            return {
                "run_id": run_id,
                "source_run_id": source_run_id,
                "status": "succeeded",
                "research_version": RESEARCH_VERSION,
                "sampling_policy": SAMPLING_POLICY,
                "evidence_count": evidence_count,
                "selected_condition_event_count": selected_count,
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
                select source_run_id, condition_code, condition_name, pattern_code,
                       definition, train_evidence, validation_evidence,
                       test_evidence, readiness_status, reasons,
                       production_scoring_changed
                from growth_breakout_condition_research_summary
                where run_id=%s
                order by condition_code, pattern_code
                """,
                (run["id"],),
            ).fetchall()
            return {"run": dict(run), "decisions": [dict(row) for row in summaries]}

    @staticmethod
    def _prepare_context(connection: Any, source_run_id: UUID) -> None:
        connection.execute("drop table if exists tmp_growth_condition_event_dates")
        connection.execute("drop table if exists tmp_growth_condition_market")
        connection.execute("drop table if exists tmp_growth_condition_industry")
        connection.execute(
            """
            create temporary table tmp_growth_condition_event_dates
            on commit preserve rows as
            select distinct trade_date
            from growth_breakout_pattern_event where run_id=%s
            """,
            (source_run_id,),
        )
        connection.execute(
            """
            create unique index tmp_growth_condition_event_dates_idx
            on tmp_growth_condition_event_dates(trade_date)
            """
        )
        connection.execute(
            """
            create temporary table tmp_growth_condition_market
            on commit preserve rows as
            select factor.trade_date,
                   avg((factor.return_1d>0)::integer)::double precision
                       as breadth_ratio,
                   percentile_cont(0.5) within group (
                       order by factor.return_1d::double precision
                   ) as median_return_1d,
                   percentile_cont(0.5) within group (
                       order by factor.momentum_20::double precision
                   ) as median_momentum_20,
                   avg(factor.momentum_20::double precision)
                       as mean_momentum_20
            from daily_factor_snapshot factor
            join tmp_growth_condition_event_dates event_date
              on event_date.trade_date=factor.trade_date
            where factor.quality_status='valid'
              and factor.observed_tradeable=true
              and factor.return_1d is not null
              and factor.momentum_20 is not null
            group by factor.trade_date
            """
        )
        connection.execute(
            """
            create unique index tmp_growth_condition_market_idx
            on tmp_growth_condition_market(trade_date)
            """
        )
        connection.execute(
            """
            create temporary table tmp_growth_condition_industry
            on commit preserve rows as
            select factor.trade_date, membership.l1_code,
                   count(*)::integer as constituent_count,
                   avg(factor.momentum_20::double precision)
                       as mean_momentum_20
            from daily_factor_snapshot factor
            join tmp_growth_condition_event_dates event_date
              on event_date.trade_date=factor.trade_date
            join security_industry_membership membership
              on membership.ts_code=factor.ts_code
             and membership.classification_source='SW2021'
             and membership.valid_from<=factor.trade_date
             and (
                 membership.valid_to_exclusive is null
                 or factor.trade_date<membership.valid_to_exclusive
             )
            where factor.quality_status='valid'
              and factor.observed_tradeable=true
              and factor.momentum_20 is not null
            group by factor.trade_date, membership.l1_code
            """
        )
        connection.execute(
            """
            create unique index tmp_growth_condition_industry_idx
            on tmp_growth_condition_industry(trade_date, l1_code)
            """
        )
        connection.commit()

    @staticmethod
    def _build_evidence(
        connection: Any,
        run_id: UUID,
        source_run_id: UUID,
    ) -> int:
        cursor = connection.execute(
            """
            insert into growth_breakout_condition_evidence(
                run_id, source_run_id, pattern_code, ts_code, trade_date,
                signal_available_date, evaluation_available_date,
                forward_return_20, market_forward_return_20,
                excess_forward_return_20,
                market_breadth_ratio, market_median_return_1d,
                market_median_momentum_20, market_support_pass,
                industry_l1_code, industry_constituent_count,
                industry_mean_momentum_20, market_mean_momentum_20,
                industry_relative_strength_pass,
                financial_report_period, financial_known_at,
                financial_source, financial_source_version,
                net_profit_parent, revenue_yoy, roe, financial_quality_pass
            )
            select %s, %s, event.pattern_code, event.ts_code, event.trade_date,
                   event.signal_available_date, event.evaluation_available_date,
                   event.forward_return_20, event.market_forward_return_20,
                   event.excess_forward_return_20,
                   market.breadth_ratio, market.median_return_1d,
                   market.median_momentum_20,
                   case when market.breadth_ratio is null
                              or market.median_momentum_20 is null then null
                        else market.breadth_ratio>=0.50
                             and market.median_momentum_20>0 end,
                   event.industry_l1_code, industry.constituent_count,
                   industry.mean_momentum_20, market.mean_momentum_20,
                   case when industry.constituent_count is null
                              or industry.mean_momentum_20 is null
                              or market.mean_momentum_20 is null then null
                        else industry.constituent_count>=5
                             and industry.mean_momentum_20>
                                 market.mean_momentum_20 end,
                   financial.report_period, financial.known_at,
                   financial.source, financial.source_version,
                   financial.net_profit_parent, financial.revenue_yoy,
                   financial.roe,
                   case when financial.ts_code is null then null
                        else financial.net_profit_parent>0
                             and financial.roe>0 end
            from growth_breakout_pattern_event event
            left join tmp_growth_condition_market market
              on market.trade_date=event.trade_date
            left join tmp_growth_condition_industry industry
              on industry.trade_date=event.trade_date
             and industry.l1_code=event.industry_l1_code
            left join lateral (
                select metric.*
                from financial_report_metric metric
                where metric.ts_code=event.ts_code
                  and metric.report_period<=event.trade_date
                  and metric.known_at<=event.trade_date
                  and event.trade_date-metric.report_period<=200
                  and metric.quality_status in ('valid','partial')
                order by metric.report_period desc, metric.known_at desc,
                         metric.updated_at desc
                limit 1
            ) financial on true
            where event.run_id=%s
            on conflict (run_id, pattern_code, ts_code, trade_date) do nothing
            """,
            (run_id, source_run_id, source_run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    @staticmethod
    def _select_conditions(connection: Any, run_id: UUID) -> int:
        cursor = connection.execute(
            """
            insert into growth_breakout_condition_event(
                run_id, condition_code, pattern_code, ts_code, trade_date
            )
            select run_id, 'market_support', pattern_code, ts_code, trade_date
            from growth_breakout_condition_evidence
            where run_id=%s and market_support_pass=true
            union all
            select run_id, 'industry_relative_strength', pattern_code,
                   ts_code, trade_date
            from growth_breakout_condition_evidence
            where run_id=%s and industry_relative_strength_pass=true
            union all
            select run_id, 'financial_quality_guard', pattern_code,
                   ts_code, trade_date
            from growth_breakout_condition_evidence
            where run_id=%s and financial_quality_pass=true
            union all
            select run_id, 'full_confirmation', pattern_code, ts_code, trade_date
            from growth_breakout_condition_evidence
            where run_id=%s and market_support_pass=true
              and industry_relative_strength_pass=true
              and financial_quality_pass=true
            on conflict do nothing
            """,
            (run_id, run_id, run_id, run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    @staticmethod
    def _evaluate(connection: Any, run_id: UUID) -> int:
        cursor = connection.execute(
            """
            with conditions(condition_code) as (
                values ('market_support'), ('industry_relative_strength'),
                       ('financial_quality_guard'), ('full_confirmation')
            ), source_monthly as materialized (
                select date_trunc('month', evidence.trade_date)::date month_date,
                       evidence.pattern_code, condition.condition_code,
                       count(*)::integer source_event_count,
                       avg(evidence.excess_forward_return_20)
                           as parent_mean_excess_forward_return_20,
                       avg(case condition.condition_code
                             when 'market_support' then
                               (evidence.market_support_pass is not null)::integer
                             when 'industry_relative_strength' then
                               (evidence.industry_relative_strength_pass
                                    is not null)::integer
                             when 'financial_quality_guard' then
                               (evidence.financial_quality_pass is not null)::integer
                             else (
                               evidence.market_support_pass is not null
                               and evidence.industry_relative_strength_pass is not null
                               and evidence.financial_quality_pass is not null
                             )::integer end)::double precision
                           as evidence_coverage_ratio
                from growth_breakout_condition_evidence evidence
                cross join conditions condition
                where evidence.run_id=%s
                group by month_date, evidence.pattern_code,
                         condition.condition_code
            ), selected_monthly as materialized (
                select date_trunc('month', evidence.trade_date)::date month_date,
                       selected.condition_code, selected.pattern_code,
                       count(*)::integer selected_event_count,
                       avg(evidence.forward_return_20) mean_forward_return_20,
                       avg((evidence.forward_return_20>0)::integer)::double precision
                           positive_return_ratio,
                       avg(evidence.excess_forward_return_20)
                           mean_excess_forward_return_20,
                       avg(evidence.forward_return_20)-%s
                           mean_cost_adjusted_return_20
                from growth_breakout_condition_event selected
                join growth_breakout_condition_evidence evidence
                  on evidence.run_id=selected.run_id
                 and evidence.pattern_code=selected.pattern_code
                 and evidence.ts_code=selected.ts_code
                 and evidence.trade_date=selected.trade_date
                where selected.run_id=%s
                group by month_date, selected.condition_code,
                         selected.pattern_code
            ), industry_counts as (
                select date_trunc('month', evidence.trade_date)::date month_date,
                       selected.condition_code, selected.pattern_code,
                       evidence.industry_l1_code, count(*)::integer event_count
                from growth_breakout_condition_event selected
                join growth_breakout_condition_evidence evidence
                  on evidence.run_id=selected.run_id
                 and evidence.pattern_code=selected.pattern_code
                 and evidence.ts_code=selected.ts_code
                 and evidence.trade_date=selected.trade_date
                where selected.run_id=%s
                  and evidence.industry_l1_code is not null
                group by month_date, selected.condition_code,
                         selected.pattern_code, evidence.industry_l1_code
            ), industry_monthly as (
                select month_date, condition_code, pattern_code,
                       count(*)::integer distinct_industry_count,
                       max(event_count)::double precision
                           /nullif(sum(event_count),0) maximum_industry_share
                from industry_counts
                group by month_date, condition_code, pattern_code
            )
            insert into growth_breakout_condition_monthly_evaluation(
                run_id, month_date, condition_code, pattern_code,
                source_event_count, selected_event_count, selection_ratio,
                evidence_coverage_ratio, mean_forward_return_20,
                positive_return_ratio, mean_excess_forward_return_20,
                positive_excess_month, mean_cost_adjusted_return_20,
                parent_mean_excess_forward_return_20,
                incremental_excess_vs_parent, distinct_industry_count,
                maximum_industry_share
            )
            select %s, selected.month_date, selected.condition_code,
                   selected.pattern_code, source.source_event_count,
                   selected.selected_event_count,
                   selected.selected_event_count::double precision
                       /source.source_event_count,
                   source.evidence_coverage_ratio,
                   selected.mean_forward_return_20,
                   selected.positive_return_ratio,
                   selected.mean_excess_forward_return_20,
                   selected.mean_excess_forward_return_20>0,
                   selected.mean_cost_adjusted_return_20,
                   source.parent_mean_excess_forward_return_20,
                   selected.mean_excess_forward_return_20
                       -source.parent_mean_excess_forward_return_20,
                   coalesce(industry.distinct_industry_count,0),
                   industry.maximum_industry_share
            from selected_monthly selected
            join source_monthly source
              on source.month_date=selected.month_date
             and source.condition_code=selected.condition_code
             and source.pattern_code=selected.pattern_code
            left join industry_monthly industry
              on industry.month_date=selected.month_date
             and industry.condition_code=selected.condition_code
             and industry.pattern_code=selected.pattern_code
            on conflict (run_id, month_date, condition_code, pattern_code)
            do update set
                source_event_count=excluded.source_event_count,
                selected_event_count=excluded.selected_event_count,
                selection_ratio=excluded.selection_ratio,
                evidence_coverage_ratio=excluded.evidence_coverage_ratio,
                mean_forward_return_20=excluded.mean_forward_return_20,
                positive_return_ratio=excluded.positive_return_ratio,
                mean_excess_forward_return_20=
                    excluded.mean_excess_forward_return_20,
                positive_excess_month=excluded.positive_excess_month,
                mean_cost_adjusted_return_20=
                    excluded.mean_cost_adjusted_return_20,
                parent_mean_excess_forward_return_20=
                    excluded.parent_mean_excess_forward_return_20,
                incremental_excess_vs_parent=
                    excluded.incremental_excess_vs_parent,
                distinct_industry_count=excluded.distinct_industry_count,
                maximum_industry_share=excluded.maximum_industry_share
            """,
            (run_id, ROUND_TRIP_COST_RATE, run_id, run_id, run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _summarize(
        self,
        connection: Any,
        run_id: UUID,
        source_run_id: UUID,
    ) -> list[dict[str, Any]]:
        coverage_rows = connection.execute(
            """
            with conditions(condition_code) as (
                values ('market_support'), ('industry_relative_strength'),
                       ('financial_quality_guard'), ('full_confirmation')
            )
            select condition.condition_code, evidence.pattern_code,
                   case when evidence.trade_date<=date '2022-12-31' then 'train'
                        when evidence.trade_date<=date '2024-12-31'
                            then 'validation'
                        else 'test' end fold,
                   count(*)::integer total_source_event_count,
                   avg(case condition.condition_code
                         when 'market_support' then
                           (evidence.market_support_pass is not null)::integer
                         when 'industry_relative_strength' then
                           (evidence.industry_relative_strength_pass
                                is not null)::integer
                         when 'financial_quality_guard' then
                           (evidence.financial_quality_pass is not null)::integer
                         else (
                           evidence.market_support_pass is not null
                           and evidence.industry_relative_strength_pass is not null
                           and evidence.financial_quality_pass is not null
                         )::integer end)::double precision
                       evidence_coverage_ratio
            from growth_breakout_condition_evidence evidence
            cross join conditions condition
            where evidence.run_id=%s
            group by condition.condition_code, evidence.pattern_code, fold
            """,
            (run_id,),
        ).fetchall()
        coverage_by_key = {
            (
                str(row["condition_code"]),
                str(row["pattern_code"]),
                str(row["fold"]),
            ): dict(row)
            for row in coverage_rows
        }
        rows = connection.execute(
            """
            select condition_code, pattern_code,
                   case when month_date<=date '2022-12-31' then 'train'
                        when month_date<=date '2024-12-31' then 'validation'
                        else 'test' end fold,
                   count(*)::integer observation_months,
                   sum(source_event_count)::integer total_source_event_count,
                   sum(selected_event_count)::integer total_event_count,
                   avg(selected_event_count)::double precision
                       average_monthly_events,
                   sum(selection_ratio*source_event_count)
                       /sum(source_event_count) selection_ratio,
                   sum(evidence_coverage_ratio*source_event_count)
                       /sum(source_event_count) evidence_coverage_ratio,
                   sum(mean_forward_return_20*selected_event_count)
                       /sum(selected_event_count) mean_forward_return_20,
                   sum(positive_return_ratio*selected_event_count)
                       /sum(selected_event_count) positive_return_ratio,
                   sum(mean_excess_forward_return_20*selected_event_count)
                       /sum(selected_event_count) mean_excess_forward_return_20,
                   avg((positive_excess_month)::integer)::double precision
                       positive_excess_month_ratio,
                   sum(mean_cost_adjusted_return_20*selected_event_count)
                       /sum(selected_event_count) mean_cost_adjusted_return_20,
                   sum(parent_mean_excess_forward_return_20*selected_event_count)
                       /sum(selected_event_count)
                       parent_mean_excess_forward_return_20,
                   sum(incremental_excess_vs_parent*selected_event_count)
                       /sum(selected_event_count) incremental_excess_vs_parent,
                   max(maximum_industry_share) maximum_industry_share
            from growth_breakout_condition_monthly_evaluation
            where run_id=%s
            group by condition_code, pattern_code, fold
            order by condition_code, pattern_code, fold
            """,
            (run_id,),
        ).fetchall()
        grouped: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        for row in rows:
            evidence = {
                key: GrowthBreakoutResearchService._json_safe(value)
                for key, value in dict(row).items()
                if key not in {"condition_code", "pattern_code", "fold"}
            }
            key = (str(row["condition_code"]), str(row["pattern_code"]))
            fold = str(row["fold"])
            coverage = coverage_by_key.get((*key, fold), {})
            source_count = int(coverage.get("total_source_event_count") or 0)
            evidence["total_source_event_count"] = source_count
            evidence["evidence_coverage_ratio"] = (
                GrowthBreakoutResearchService._json_safe(
                    coverage.get("evidence_coverage_ratio")
                )
            )
            evidence["selection_ratio"] = (
                int(evidence.get("total_event_count") or 0) / source_count
                if source_count > 0
                else 0.0
            )
            grouped.setdefault(key, {})[fold] = evidence

        decisions: list[dict[str, Any]] = []
        for condition_code, metadata in CONDITIONS.items():
            for pattern_code in (
                "volume_confirmed_breakout",
                "pullback_reacceleration",
            ):
                folds = grouped.get((condition_code, pattern_code), {})
                reasons = self._gate_reasons(condition_code, folds)
                samples_ready = self._minimum_samples_ready(folds)
                readiness = (
                    "candidate"
                    if not reasons
                    else "research_only"
                    if samples_ready
                    else "not_ready"
                )
                payload = {
                    "source_run_id": source_run_id,
                    "condition_code": condition_code,
                    "condition_name": metadata["name"],
                    "pattern_code": pattern_code,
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
                    insert into growth_breakout_condition_research_summary(
                        run_id, source_run_id, condition_code, condition_name,
                        pattern_code, definition, train_evidence,
                        validation_evidence, test_evidence, readiness_status,
                        reasons, production_scoring_changed
                    ) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,false)
                    on conflict (run_id, condition_code, pattern_code)
                    do update set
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
                        source_run_id,
                        condition_code,
                        metadata["name"],
                        pattern_code,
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
    def _gate_reasons(
        cls,
        condition_code: str,
        folds: dict[str, dict[str, Any]],
    ) -> list[str]:
        reasons: list[str] = []
        train = folds.get("train", {})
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
            if cls._number(evidence.get("evidence_coverage_ratio")) < 0.95:
                reasons.append(f"coverage:{fold_name}_below_95pct")
            if cls._number(evidence.get("mean_excess_forward_return_20")) <= 0:
                reasons.append(f"excess:{fold_name}_mean_not_positive")
            if cls._number(evidence.get("incremental_excess_vs_parent")) <= 0:
                reasons.append(f"increment:{fold_name}_not_above_parent")
            if cls._number(evidence.get("positive_excess_month_ratio")) <= 0.50:
                reasons.append(
                    f"stability:{fold_name}_positive_month_ratio_not_above_50pct"
                )
            if cls._number(evidence.get("mean_cost_adjusted_return_20")) <= 0:
                reasons.append(f"cost:{fold_name}_return_not_positive")
            if cls._number(evidence.get("positive_return_ratio")) <= 0.50:
                reasons.append(f"hit_rate:{fold_name}_not_above_50pct")
            if cls._number(evidence.get("maximum_industry_share")) > 0.35:
                reasons.append(
                    f"concentration:{fold_name}_industry_share_above_35pct"
                )
        if condition_code in {"financial_quality_guard", "full_confirmation"}:
            if cls._number(train.get("evidence_coverage_ratio")) < 0.80:
                reasons.append("coverage:train_financial_below_80pct")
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
