from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .growth_breakout_condition_research_service import CONDITIONS
from .growth_breakout_research_service import GrowthBreakoutResearchService
from .migrations import apply_migrations

RESEARCH_VERSION = "jz-growth-breakout-industry-balanced-v1.0.0"
SOURCE_RESEARCH_VERSION = "jz-growth-breakout-conditioned-v1.0.0"
SAMPLING_POLICY = "equal_weight_industries_minimum_five"
ROUND_TRIP_COST_RATE = Decimal("0.0020")
MINIMUM_INDUSTRIES = 5

DEFINITION = {
    "membership": "point-in-time SW2021 level-1 industry from frozen evidence",
    "minimum_industries_per_month": MINIMUM_INDUSTRIES,
    "within_industry_weight": "equal weight across selected securities",
    "across_industry_weight": "equal weight across eligible industries",
    "maximum_industry_weight": "20% when the minimum five industries are present",
    "missing_policy": "events without unambiguous industry evidence are excluded",
    "threshold_search": False,
}


class GrowthBreakoutIndustryBalanceError(RuntimeError):
    """Raised when the isolated industry-balanced study cannot finish."""


class GrowthBreakoutIndustryBalanceService:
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
                    raise GrowthBreakoutIndustryBalanceError(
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
                                "round_trip_cost_proxy": str(ROUND_TRIP_COST_RATE),
                                "minimum_industries": MINIMUM_INDUSTRIES,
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
                    "hashtext('jiuzhang_growth_industry_balance_v1'))"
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
                                select coalesce(sum(event_count),0)
                                from growth_breakout_industry_balance_monthly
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
                        "hashtext('jiuzhang_growth_industry_balance_v1'))"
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
                select source_condition_run_id, condition_code, pattern_code,
                       definition, train_evidence, validation_evidence,
                       test_evidence, readiness_status, reasons,
                       production_scoring_changed
                from growth_breakout_industry_balance_summary
                where run_id=%s order by condition_code, pattern_code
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
            with selected as materialized (
                select date_trunc('month', evidence.trade_date)::date month_date,
                       event.condition_code, event.pattern_code,
                       evidence.industry_l1_code,
                       evidence.forward_return_20,
                       evidence.excess_forward_return_20
                from growth_breakout_condition_event event
                join growth_breakout_condition_evidence evidence
                  on evidence.run_id=event.run_id
                 and evidence.pattern_code=event.pattern_code
                 and evidence.ts_code=event.ts_code
                 and evidence.trade_date=event.trade_date
                where event.run_id=%s
                  and evidence.industry_l1_code is not null
            ), industry_monthly as materialized (
                select month_date, condition_code, pattern_code,
                       industry_l1_code, count(*)::integer event_count,
                       avg(forward_return_20) industry_forward_return_20,
                       avg(excess_forward_return_20)
                           industry_excess_forward_return_20,
                       avg((forward_return_20>0)::integer)::double precision
                           industry_positive_return_ratio
                from selected
                group by month_date, condition_code, pattern_code,
                         industry_l1_code
            ), balanced as materialized (
                select month_date, condition_code, pattern_code,
                       sum(event_count)::integer event_count,
                       count(*)::integer industry_count,
                       avg(industry_forward_return_20)
                           balanced_forward_return_20,
                       avg(industry_excess_forward_return_20)
                           balanced_excess_forward_return_20,
                       avg(industry_positive_return_ratio)
                           balanced_positive_return_ratio
                from industry_monthly
                group by month_date, condition_code, pattern_code
                having count(*)>=%s
            ), unconstrained as materialized (
                select month_date, condition_code, pattern_code,
                       avg(forward_return_20) unconstrained_forward_return_20,
                       avg(excess_forward_return_20)
                           unconstrained_excess_forward_return_20
                from selected
                group by month_date, condition_code, pattern_code
            )
            insert into growth_breakout_industry_balance_monthly(
                run_id, source_condition_run_id, month_date,
                condition_code, pattern_code, event_count, industry_count,
                maximum_industry_weight, balanced_forward_return_20,
                balanced_positive_return_ratio,
                balanced_excess_forward_return_20,
                balanced_cost_adjusted_return_20,
                unconstrained_forward_return_20,
                unconstrained_excess_forward_return_20,
                incremental_excess_vs_unconstrained,
                positive_excess_month
            )
            select %s,%s,balanced.month_date,balanced.condition_code,
                   balanced.pattern_code,balanced.event_count,
                   balanced.industry_count,
                   1.0/balanced.industry_count,
                   balanced.balanced_forward_return_20,
                   balanced.balanced_positive_return_ratio,
                   balanced.balanced_excess_forward_return_20,
                   balanced.balanced_forward_return_20-%s,
                   unconstrained.unconstrained_forward_return_20,
                   unconstrained.unconstrained_excess_forward_return_20,
                   balanced.balanced_excess_forward_return_20
                       -unconstrained.unconstrained_excess_forward_return_20,
                   balanced.balanced_excess_forward_return_20>0
            from balanced
            join unconstrained
              on unconstrained.month_date=balanced.month_date
             and unconstrained.condition_code=balanced.condition_code
             and unconstrained.pattern_code=balanced.pattern_code
            on conflict (run_id, month_date, condition_code, pattern_code)
            do update set
                event_count=excluded.event_count,
                industry_count=excluded.industry_count,
                maximum_industry_weight=excluded.maximum_industry_weight,
                balanced_forward_return_20=excluded.balanced_forward_return_20,
                balanced_positive_return_ratio=
                    excluded.balanced_positive_return_ratio,
                balanced_excess_forward_return_20=
                    excluded.balanced_excess_forward_return_20,
                balanced_cost_adjusted_return_20=
                    excluded.balanced_cost_adjusted_return_20,
                unconstrained_forward_return_20=
                    excluded.unconstrained_forward_return_20,
                unconstrained_excess_forward_return_20=
                    excluded.unconstrained_excess_forward_return_20,
                incremental_excess_vs_unconstrained=
                    excluded.incremental_excess_vs_unconstrained,
                positive_excess_month=excluded.positive_excess_month
            """,
            (
                source_run_id,
                MINIMUM_INDUSTRIES,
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
            select condition_code, pattern_code,
                   case when month_date<=date '2022-12-31' then 'train'
                        when month_date<=date '2024-12-31' then 'validation'
                        else 'test' end fold,
                   count(*)::integer observation_months,
                   sum(event_count)::integer total_event_count,
                   avg(event_count)::double precision average_monthly_events,
                   min(industry_count)::integer minimum_industry_count,
                   avg(industry_count)::double precision
                       average_industry_count,
                   max(maximum_industry_weight) maximum_industry_weight,
                   avg(balanced_forward_return_20)
                       balanced_forward_return_20,
                   avg(balanced_positive_return_ratio)
                       balanced_positive_return_ratio,
                   avg(balanced_excess_forward_return_20)
                       balanced_excess_forward_return_20,
                   avg((positive_excess_month)::integer)::double precision
                       positive_excess_month_ratio,
                   avg(balanced_cost_adjusted_return_20)
                       balanced_cost_adjusted_return_20,
                   avg(unconstrained_excess_forward_return_20)
                       unconstrained_excess_forward_return_20,
                   avg(incremental_excess_vs_unconstrained)
                       incremental_excess_vs_unconstrained
            from growth_breakout_industry_balance_monthly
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
            grouped.setdefault(key, {})[str(row["fold"])] = evidence

        decisions: list[dict[str, Any]] = []
        for condition_code in CONDITIONS:
            for pattern_code in (
                "volume_confirmed_breakout",
                "pullback_reacceleration",
            ):
                folds = grouped.get((condition_code, pattern_code), {})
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
                    "condition_code": condition_code,
                    "pattern_code": pattern_code,
                    "definition": DEFINITION,
                    "train_evidence": folds.get("train", {}),
                    "validation_evidence": folds.get("validation", {}),
                    "test_evidence": folds.get("test", {}),
                    "readiness_status": readiness,
                    "reasons": reasons,
                    "production_scoring_changed": False,
                }
                connection.execute(
                    """
                    insert into growth_breakout_industry_balance_summary(
                        run_id, source_condition_run_id, condition_code,
                        pattern_code, definition, train_evidence,
                        validation_evidence, test_evidence, readiness_status,
                        reasons, production_scoring_changed
                    ) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,false)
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
                        pattern_code,
                        Jsonb(DEFINITION),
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
        folds: dict[str, dict[str, Any]],
    ) -> list[str]:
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
            if int(evidence.get("minimum_industry_count") or 0) < 5:
                reasons.append(f"diversification:{fold_name}_industries_below_5")
            if cls._number(evidence.get("maximum_industry_weight")) > 0.20:
                reasons.append(f"concentration:{fold_name}_weight_above_20pct")
            if cls._number(evidence.get("balanced_excess_forward_return_20")) <= 0:
                reasons.append(f"excess:{fold_name}_mean_not_positive")
            if cls._number(
                evidence.get("incremental_excess_vs_unconstrained")
            ) <= 0:
                reasons.append(f"increment:{fold_name}_not_above_unconstrained")
            if cls._number(evidence.get("positive_excess_month_ratio")) <= 0.50:
                reasons.append(
                    f"stability:{fold_name}_positive_month_ratio_not_above_50pct"
                )
            if cls._number(evidence.get("balanced_cost_adjusted_return_20")) <= 0:
                reasons.append(f"cost:{fold_name}_return_not_positive")
            if cls._number(evidence.get("balanced_positive_return_ratio")) <= 0.50:
                reasons.append(f"hit_rate:{fold_name}_not_above_50pct")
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
