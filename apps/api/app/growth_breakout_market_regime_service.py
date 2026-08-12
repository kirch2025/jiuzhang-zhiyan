from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .growth_breakout_research_service import GrowthBreakoutResearchService
from .migrations import apply_migrations

RESEARCH_VERSION = "jz-growth-breakout-market-regimes-v1.0.0"
SOURCE_RESEARCH_VERSION = "jz-growth-breakout-conditioned-v1.0.0"
SAMPLING_POLICY = "mutually_exclusive_breadth_trend_quadrants_without_search"
ROUND_TRIP_COST_RATE = Decimal("0.0020")

REGIMES: dict[str, dict[str, Any]] = {
    "broad_risk_on": {
        "name": "广谱顺风",
        "definition": {
            "breadth": "signal-date advancer ratio >= 50%",
            "trend": "signal-date market median 20-day momentum > 0",
        },
    },
    "trend_pullback": {
        "name": "趋势内回撤",
        "definition": {
            "breadth": "signal-date advancer ratio < 50%",
            "trend": "signal-date market median 20-day momentum > 0",
        },
    },
    "breadth_rebound": {
        "name": "弱势反弹",
        "definition": {
            "breadth": "signal-date advancer ratio >= 50%",
            "trend": "signal-date market median 20-day momentum <= 0",
        },
    },
    "risk_off": {
        "name": "风险收缩",
        "definition": {
            "breadth": "signal-date advancer ratio < 50%",
            "trend": "signal-date market median 20-day momentum <= 0",
        },
    },
}

COMMON_DEFINITION = {
    "point_in_time": "both market fields are observed on the event trade date",
    "exclusivity": "each event with complete evidence belongs to exactly one regime",
    "missing_policy": "missing market evidence is excluded and measured as coverage",
    "threshold_search": False,
    "production_ranking_changed": False,
}


class GrowthBreakoutMarketRegimeError(RuntimeError):
    """Raised when the isolated market-regime study cannot finish."""


class GrowthBreakoutMarketRegimeService:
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
                    raise GrowthBreakoutMarketRegimeError(
                        "No succeeded conditioned-event run is available."
                    )
                source_run_id = source["id"]
                connection.execute(
                    """
                    insert into growth_breakout_research_run(
                        id, status, stage, progress_percent,
                        requested_start, requested_end, research_version,
                        sampling_policy, cost_configuration
                    ) values (%s,'running','prepared',0,%s,%s,%s,%s,%s)
                    """,
                    (
                        run_id,
                        source["requested_start"],
                        source["requested_end"],
                        RESEARCH_VERSION,
                        SAMPLING_POLICY,
                        Jsonb(
                            {
                                "source_condition_run_id": str(source_run_id),
                                "round_trip_cost_proxy": str(
                                    ROUND_TRIP_COST_RATE
                                ),
                                "regimes_pre_registered": list(REGIMES),
                                "automatic_execution": False,
                                "production_ranking_changed": False,
                            }
                        ),
                    ),
                )
                connection.commit()
                connection.execute("set statement_timeout='120s'")
                connection.execute(
                    "select pg_advisory_lock("
                    "hashtext('jiuzhang_growth_market_regime_v1'))"
                )
                try:
                    evaluation_count = self._evaluate(
                        connection, run_id, source_run_id
                    )
                    self._progress(
                        connection,
                        run_id,
                        "monthly_evaluations_completed",
                        75,
                        evaluation_count=evaluation_count,
                    )
                    decisions = self._summarize(
                        connection, run_id, source_run_id
                    )
                    connection.execute(
                        """
                        update growth_breakout_research_run
                        set status='succeeded', stage='completed',
                            progress_percent=100,
                            snapshot_row_count=(
                                select coalesce(sum(selected_event_count),0)
                                from growth_breakout_market_regime_monthly
                                where run_id=%s
                            ),
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (run_id, run_id),
                    )
                    connection.commit()
                finally:
                    connection.rollback()
                    connection.execute(
                        "select pg_advisory_unlock("
                        "hashtext('jiuzhang_growth_market_regime_v1'))"
                    )
                    connection.commit()
            return {
                "run_id": run_id,
                "source_condition_run_id": source_run_id,
                "status": "succeeded",
                "research_version": RESEARCH_VERSION,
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
            rows = connection.execute(
                """
                select source_condition_run_id, regime_code, regime_name,
                       pattern_code, definition, train_evidence,
                       validation_evidence, test_evidence, readiness_status,
                       reasons, production_scoring_changed
                from growth_breakout_market_regime_summary
                where run_id=%s order by regime_code, pattern_code
                """,
                (run["id"],),
            ).fetchall()
            return {"run": dict(run), "decisions": [dict(row) for row in rows]}

    @staticmethod
    def _evaluate(
        connection: Any,
        run_id: UUID,
        source_run_id: UUID,
    ) -> int:
        cursor = connection.execute(
            """
            with tagged as materialized (
                select date_trunc('month', trade_date)::date month_date,
                       pattern_code, industry_l1_code,
                       forward_return_20, excess_forward_return_20,
                       case
                         when market_breadth_ratio>=0.50
                              and market_median_momentum_20>0
                           then 'broad_risk_on'
                         when market_breadth_ratio<0.50
                              and market_median_momentum_20>0
                           then 'trend_pullback'
                         when market_breadth_ratio>=0.50
                              and market_median_momentum_20<=0
                           then 'breadth_rebound'
                         when market_breadth_ratio<0.50
                              and market_median_momentum_20<=0
                           then 'risk_off'
                         else null
                       end regime_code
                from growth_breakout_condition_evidence
                where run_id=%s
            ), parent as materialized (
                select month_date, pattern_code,
                       count(*)::integer source_event_count,
                       avg((regime_code is not null)::integer)::double precision
                           market_evidence_coverage_ratio,
                       avg(excess_forward_return_20)
                           parent_mean_excess_forward_return_20
                from tagged
                group by month_date, pattern_code
            ), selected as materialized (
                select month_date, pattern_code, regime_code,
                       count(*)::integer selected_event_count,
                       avg(forward_return_20) mean_forward_return_20,
                       avg((forward_return_20>0)::integer)::double precision
                           positive_return_ratio,
                       avg(excess_forward_return_20)
                           mean_excess_forward_return_20
                from tagged
                where regime_code is not null
                group by month_date, pattern_code, regime_code
            ), industry_counts as materialized (
                select month_date, pattern_code, regime_code,
                       coalesce(industry_l1_code, 'UNKNOWN') industry_code,
                       count(*)::integer event_count
                from tagged
                where regime_code is not null
                group by month_date, pattern_code, regime_code,
                         coalesce(industry_l1_code, 'UNKNOWN')
            ), industry_stats as materialized (
                select month_date, pattern_code, regime_code,
                       count(*) filter (where industry_code<>'UNKNOWN')::integer
                           distinct_industry_count,
                       max(event_count)::double precision / sum(event_count)
                           maximum_industry_share
                from industry_counts
                group by month_date, pattern_code, regime_code
            )
            insert into growth_breakout_market_regime_monthly(
                run_id, source_condition_run_id, month_date, regime_code,
                pattern_code, source_event_count, selected_event_count,
                selection_ratio, market_evidence_coverage_ratio,
                mean_forward_return_20, positive_return_ratio,
                mean_excess_forward_return_20, positive_excess_month,
                mean_cost_adjusted_return_20,
                parent_mean_excess_forward_return_20,
                incremental_excess_vs_parent, distinct_industry_count,
                maximum_industry_share
            )
            select %s,%s,selected.month_date,selected.regime_code,
                   selected.pattern_code,parent.source_event_count,
                   selected.selected_event_count,
                   selected.selected_event_count::double precision
                       /parent.source_event_count,
                   parent.market_evidence_coverage_ratio,
                   selected.mean_forward_return_20,
                   selected.positive_return_ratio,
                   selected.mean_excess_forward_return_20,
                   selected.mean_excess_forward_return_20>0,
                   selected.mean_forward_return_20-%s,
                   parent.parent_mean_excess_forward_return_20,
                   selected.mean_excess_forward_return_20
                       -parent.parent_mean_excess_forward_return_20,
                   industry_stats.distinct_industry_count,
                   industry_stats.maximum_industry_share
            from selected
            join parent
              on parent.month_date=selected.month_date
             and parent.pattern_code=selected.pattern_code
            join industry_stats
              on industry_stats.month_date=selected.month_date
             and industry_stats.pattern_code=selected.pattern_code
             and industry_stats.regime_code=selected.regime_code
            on conflict (run_id, month_date, regime_code, pattern_code)
            do update set
                source_event_count=excluded.source_event_count,
                selected_event_count=excluded.selected_event_count,
                selection_ratio=excluded.selection_ratio,
                market_evidence_coverage_ratio=
                    excluded.market_evidence_coverage_ratio,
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
            (
                source_run_id,
                run_id,
                source_run_id,
                ROUND_TRIP_COST_RATE,
            ),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    def _summarize(
        self,
        connection: Any,
        run_id: UUID,
        source_run_id: UUID,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select regime_code, pattern_code,
                   case when month_date<=date '2022-12-31' then 'train'
                        when month_date<=date '2024-12-31' then 'validation'
                        else 'test' end fold,
                   count(*)::integer observation_months,
                   sum(selected_event_count)::integer total_event_count,
                   avg(selected_event_count)::double precision
                       average_monthly_events,
                   avg(selection_ratio) average_selection_ratio,
                   avg(market_evidence_coverage_ratio)
                       market_evidence_coverage_ratio,
                   avg(mean_forward_return_20) mean_forward_return_20,
                   avg(positive_return_ratio) positive_return_ratio,
                   avg(mean_excess_forward_return_20)
                       mean_excess_forward_return_20,
                   avg((positive_excess_month)::integer)::double precision
                       positive_excess_month_ratio,
                   avg(mean_cost_adjusted_return_20)
                       mean_cost_adjusted_return_20,
                   avg(parent_mean_excess_forward_return_20)
                       parent_mean_excess_forward_return_20,
                   avg(incremental_excess_vs_parent)
                       incremental_excess_vs_parent,
                   min(distinct_industry_count)::integer
                       minimum_industry_count,
                   max(maximum_industry_share) maximum_industry_share
            from growth_breakout_market_regime_monthly
            where run_id=%s
            group by regime_code, pattern_code, fold
            order by regime_code, pattern_code, fold
            """,
            (run_id,),
        ).fetchall()
        grouped: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        for row in rows:
            evidence = {
                key: GrowthBreakoutResearchService._json_safe(value)
                for key, value in dict(row).items()
                if key not in {"regime_code", "pattern_code", "fold"}
            }
            key = (str(row["regime_code"]), str(row["pattern_code"]))
            grouped.setdefault(key, {})[str(row["fold"])] = evidence

        decisions: list[dict[str, Any]] = []
        for regime_code, regime in REGIMES.items():
            definition = {**COMMON_DEFINITION, **regime["definition"]}
            for pattern_code in (
                "volume_confirmed_breakout",
                "pullback_reacceleration",
            ):
                folds = grouped.get((regime_code, pattern_code), {})
                reasons = self._gate_reasons(folds)
                samples_ready = self._minimum_samples_ready(folds)
                readiness = (
                    "candidate"
                    if not reasons
                    else "research_only"
                    if samples_ready
                    else "not_ready"
                )
                payload = {
                    "source_condition_run_id": source_run_id,
                    "regime_code": regime_code,
                    "regime_name": regime["name"],
                    "pattern_code": pattern_code,
                    "definition": definition,
                    "train_evidence": folds.get("train", {}),
                    "validation_evidence": folds.get("validation", {}),
                    "test_evidence": folds.get("test", {}),
                    "readiness_status": readiness,
                    "reasons": reasons,
                    "production_scoring_changed": False,
                }
                connection.execute(
                    """
                    insert into growth_breakout_market_regime_summary(
                        run_id, source_condition_run_id, regime_code,
                        regime_name, pattern_code, definition, train_evidence,
                        validation_evidence, test_evidence, readiness_status,
                        reasons, production_scoring_changed
                    ) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,false)
                    on conflict (run_id, regime_code, pattern_code)
                    do update set
                        regime_name=excluded.regime_name,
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
                        regime_code,
                        regime["name"],
                        pattern_code,
                        Jsonb(definition),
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
            if cls._number(evidence.get("market_evidence_coverage_ratio")) < 0.95:
                reasons.append(f"coverage:{fold_name}_market_below_95pct")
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
            if cls._number(evidence.get("maximum_industry_share")) > 0.40:
                reasons.append(f"concentration:{fold_name}_industry_above_40pct")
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
        evaluation_count: int | None = None,
    ) -> None:
        connection.execute(
            """
            update growth_breakout_research_run
            set stage=%s, progress_percent=%s,
                evaluation_row_count=coalesce(%s,evaluation_row_count)
            where id=%s
            """,
            (stage, progress, evaluation_count, run_id),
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
