from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

CANDIDATE_VERSION = "jz-factor-fundamental-v1.0.0-candidate"
PREPROCESSING_VERSION = "jz-fundamental-mad-zscore-sw2021-v1.0.0"
BACKTEST_VERSION = "jz-fundamental-cost-top50-v1.0.0"
TARGET_SIZE = 50
REFERENCE_NOTIONAL_CNY = Decimal("1000000")
ROUND_TRIP_COST_RATE = Decimal("0.0030")
MINIMUM_EVIDENCE_PERIODS = 24

CANDIDATES = {
    "profit_growth_acceleration_pit": {
        "source_factor_code": "profit_growth_acceleration",
        "factor_name": "归母净利润同比加速度（PIT候选）",
    },
    "earnings_improvement_composite_pit": {
        "source_factor_code": "earnings_improvement_composite",
        "factor_name": "盈利改善复合加速度（PIT候选）",
    },
}


class FundamentalFactorCandidateError(RuntimeError):
    """Raised when governed fundamental candidate evidence cannot be built."""


class FundamentalFactorCandidateService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def latest(self) -> dict[str, Any]:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select id, source_research_run_id, status, evaluation_start,
                       evaluation_end, backtest_version, cost_configuration,
                       summary, started_at, completed_at
                from fundamental_factor_cost_backtest_run
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            if run is None:
                return {
                    "status": "unavailable",
                    "production_scoring_changed": False,
                    "automatic_execution": False,
                    "summaries": [],
                }
            summaries = connection.execute(
                """
                select factor_code, observation_periods,
                       gross_compound_return, net_compound_return,
                       maximum_drawdown, average_turnover,
                       total_transaction_cost_cny,
                       positive_net_period_ratio,
                       point_in_time_violation_count, lineage_gap_count,
                       evidence_status, reasons
                from fundamental_factor_cost_backtest_summary
                where backtest_run_id=%s
                order by factor_code
                """,
                (run["id"],),
            ).fetchall()
        return {
            **self._json_safe(dict(run)),
            "run_id": str(run["id"]),
            "production_scoring_changed": False,
            "automatic_execution": False,
            "summaries": [self._json_safe(dict(row)) for row in summaries],
        }

    def run(self, source_research_run_id: UUID | None = None) -> dict[str, Any]:
        backtest_run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            source = self._source_research(connection, source_research_run_id)
            evidence = self._candidate_research_evidence(connection, source["id"])
            missing = [
                spec["source_factor_code"]
                for spec in CANDIDATES.values()
                if evidence.get(spec["source_factor_code"], {}).get(
                    "readiness_status"
                )
                != "candidate"
            ]
            if missing:
                raise FundamentalFactorCandidateError(
                    "Candidate research evidence is not ready: " + ", ".join(missing)
                )
            cost_configuration = {
                "portfolio": "equal_weight_top50_month_end",
                "score": "sw2021_industry_neutral_else_zscore",
                "target_size": TARGET_SIZE,
                "round_trip_cost_rate": str(ROUND_TRIP_COST_RATE),
                "reference_notional_cny": str(REFERENCE_NOTIONAL_CNY),
                "return_horizon_trade_days": 20,
                "profit_not_required_for_evidence_release": True,
                "production_scoring_enabled": False,
                "automatic_execution": False,
            }
            connection.execute(
                """
                insert into fundamental_factor_cost_backtest_run(
                    id, source_research_run_id, status, evaluation_start,
                    evaluation_end, backtest_version, cost_configuration,
                    production_scoring_changed, automatic_execution_allowed
                ) values (%s, %s, 'running', %s, %s, %s, %s, false, false)
                """,
                (
                    backtest_run_id,
                    source["id"],
                    source["requested_start"],
                    source["requested_end"],
                    BACKTEST_VERSION,
                    Jsonb(cost_configuration),
                ),
            )
            self._register_candidates(connection, source, evidence)
            connection.commit()

        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute("set statement_timeout = '600s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_fundamental_candidate'))"
                )
                try:
                    snapshot_count = self._materialize_candidates(
                        connection, source["id"]
                    )
                    selected = self._top_positions(connection, source["id"])
                    summaries = self._persist_backtest(
                        connection,
                        backtest_run_id,
                        source["id"],
                        selected,
                    )
                    summary = {
                        "candidate_version": CANDIDATE_VERSION,
                        "preprocessing_version": PREPROCESSING_VERSION,
                        "backtest_version": BACKTEST_VERSION,
                        "standardized_snapshot_count": snapshot_count,
                        "factor_count": len(summaries),
                        "evidence_ready_count": sum(
                            item["evidence_status"] == "evidence_ready"
                            for item in summaries
                        ),
                        "production_scoring_changed": False,
                        "automatic_execution": False,
                        "summaries": summaries,
                    }
                    connection.execute(
                        """
                        update fundamental_factor_cost_backtest_run
                        set status='succeeded', summary=%s,
                            production_scoring_changed=false,
                            automatic_execution_allowed=false,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (Jsonb(self._json_safe(summary)), backtest_run_id),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_fundamental_candidate'))"
                    )
                    connection.commit()
            return {
                "run_id": str(backtest_run_id),
                "source_research_run_id": str(source["id"]),
                "status": "succeeded",
                **self._json_safe(summary),
            }
        except Exception as exc:
            self._mark_failed(backtest_run_id, exc)
            raise

    @staticmethod
    def _source_research(connection: Any, requested: UUID | None) -> dict[str, Any]:
        row = connection.execute(
            """
            select id, requested_start, requested_end, research_version,
                   completed_at
            from fundamental_factor_research_run
            where status='succeeded'
              and research_version like
                  'jz-fundamental-candidate-v1.2-earnings-improvement%%'
              and (%s::uuid is null or id=%s)
            order by completed_at desc
            limit 1
            """,
            (requested, requested),
        ).fetchone()
        if row is None:
            raise FundamentalFactorCandidateError(
                "No completed earnings-improvement V1.2 research run is available"
            )
        return dict(row)

    @staticmethod
    def _candidate_research_evidence(
        connection: Any, research_run_id: UUID
    ) -> dict[str, dict[str, Any]]:
        rows = connection.execute(
            """
            select factor_code, factor_name, readiness_status, reasons,
                   observation_months, eligible_months, average_coverage,
                   mean_rank_ic, mean_industry_neutral_rank_ic
            from fundamental_factor_research_summary
            where run_id=%s
              and factor_code=any(%s)
            order by factor_code
            """,
            (
                research_run_id,
                [spec["source_factor_code"] for spec in CANDIDATES.values()],
            ),
        ).fetchall()
        return {str(row["factor_code"]): dict(row) for row in rows}

    @staticmethod
    def _register_candidates(
        connection: Any,
        source: dict[str, Any],
        evidence: dict[str, dict[str, Any]],
    ) -> None:
        for factor_code, spec in CANDIDATES.items():
            source_evidence = evidence[spec["source_factor_code"]]
            connection.execute(
                """
                insert into fundamental_factor_candidate_definition(
                    factor_code, source_factor_code, source_research_run_id,
                    candidate_version, preprocessing_contract,
                    lifecycle_status, production_weight,
                    production_ranking_enabled, automatic_execution_allowed,
                    evidence
                ) values (
                    %s, %s, %s, %s, %s, 'standardized_candidate',
                    0, false, false, %s
                )
                on conflict (factor_code) do update set
                    source_factor_code=excluded.source_factor_code,
                    source_research_run_id=excluded.source_research_run_id,
                    candidate_version=excluded.candidate_version,
                    preprocessing_contract=excluded.preprocessing_contract,
                    lifecycle_status='standardized_candidate',
                    production_weight=0,
                    production_ranking_enabled=false,
                    automatic_execution_allowed=false,
                    evidence=excluded.evidence,
                    updated_at=clock_timestamp()
                """,
                (
                    factor_code,
                    spec["source_factor_code"],
                    source["id"],
                    CANDIDATE_VERSION,
                    PREPROCESSING_VERSION,
                    Jsonb(
                        {
                            "source_research_version": source["research_version"],
                            "source_summary": FundamentalFactorCandidateService._json_safe(
                                source_evidence
                            ),
                            "production_scoring_changed": False,
                        }
                    ),
                ),
            )

    @staticmethod
    def _materialize_candidates(connection: Any, research_run_id: UUID) -> int:
        connection.execute(
            "delete from fundamental_factor_candidate_snapshot where research_run_id=%s",
            (research_run_id,),
        )
        cursor = connection.execute(
            """
            with source as materialized (
                select snapshot.ts_code, snapshot.snapshot_date,
                       snapshot.signal_available_date,
                       snapshot.report_period, snapshot.report_known_at,
                       snapshot.report_source_batch_id,
                       snapshot.prior_report_period,
                       snapshot.prior_report_known_at,
                       snapshot.prior_report_source_batch_id,
                       snapshot.industry_l1_code,
                       factor.factor_code,
                       factor.raw_value::double precision as raw_value
                from fundamental_factor_monthly_snapshot snapshot
                cross join lateral (values
                    (
                        'profit_growth_acceleration_pit',
                        snapshot.profit_growth_acceleration
                    ),
                    (
                        'earnings_improvement_composite_pit',
                        snapshot.earnings_improvement_composite
                    )
                ) factor(factor_code, raw_value)
                where snapshot.run_id=%s
                  and factor.raw_value is not null
                  and snapshot.report_period is not null
                  and snapshot.report_known_at is not null
                  and snapshot.report_source_batch_id is not null
                  and snapshot.prior_report_period is not null
                  and snapshot.prior_report_known_at is not null
                  and snapshot.prior_report_source_batch_id is not null
            ), medians as (
                select snapshot_date, factor_code,
                       percentile_cont(0.5) within group (order by raw_value)
                           as median_value
                from source group by snapshot_date, factor_code
            ), deviations as (
                select source.*,
                       median.median_value,
                       abs(source.raw_value-median.median_value) as deviation
                from source
                join medians median using (snapshot_date, factor_code)
            ), mad_stats as (
                select snapshot_date, factor_code,
                       min(median_value) as median_value,
                       percentile_cont(0.5) within group (order by deviation)
                           as mad_value
                from deviations group by snapshot_date, factor_code
            ), winsorized as materialized (
                select source.*,
                       case
                         when stats.mad_value is null or stats.mad_value=0
                           then source.raw_value
                         else greatest(
                           stats.median_value-3*1.4826*stats.mad_value,
                           least(
                             source.raw_value,
                             stats.median_value+3*1.4826*stats.mad_value
                           )
                         )
                       end as winsorized_value
                from source
                join mad_stats stats using (snapshot_date, factor_code)
            ), z_stats as (
                select snapshot_date, factor_code,
                       avg(winsorized_value) as mean_value,
                       stddev_samp(winsorized_value) as stddev_value
                from winsorized group by snapshot_date, factor_code
            ), standardized as materialized (
                select winsorized.*,
                       case
                         when stats.stddev_value is null or stats.stddev_value=0
                           then 0::double precision
                         else (winsorized.winsorized_value-stats.mean_value)
                              /stats.stddev_value
                       end as standardized_value
                from winsorized
                join z_stats stats using (snapshot_date, factor_code)
            ), neutralized as (
                select standardized.*,
                       case when industry_l1_code is null then null
                            else standardized_value-avg(standardized_value) over (
                              partition by snapshot_date, factor_code,
                                           industry_l1_code
                            )
                       end as industry_neutral_value
                from standardized
            )
            insert into fundamental_factor_candidate_snapshot(
                research_run_id, factor_code, ts_code, snapshot_date,
                signal_available_date, report_period, report_known_at,
                report_source_batch_id, prior_report_period,
                prior_report_known_at, prior_report_source_batch_id,
                industry_l1_code, raw_value, winsorized_value,
                standardized_value, industry_neutral_value,
                preprocessing_version
            )
            select %s, factor_code, ts_code, snapshot_date,
                   signal_available_date, report_period, report_known_at,
                   report_source_batch_id, prior_report_period,
                   prior_report_known_at, prior_report_source_batch_id,
                   industry_l1_code, raw_value, winsorized_value,
                   standardized_value, industry_neutral_value, %s
            from neutralized
            on conflict (research_run_id, factor_code, ts_code, snapshot_date)
            do update set
                raw_value=excluded.raw_value,
                winsorized_value=excluded.winsorized_value,
                standardized_value=excluded.standardized_value,
                industry_neutral_value=excluded.industry_neutral_value,
                preprocessing_version=excluded.preprocessing_version,
                calculated_at=clock_timestamp()
            """,
            (research_run_id, research_run_id, PREPROCESSING_VERSION),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    @staticmethod
    def _top_positions(connection: Any, research_run_id: UUID) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            with ranked as (
                select candidate.factor_code, candidate.snapshot_date,
                       label.label_20_available_date as evaluation_available_date,
                       candidate.ts_code, label.forward_return_20,
                       row_number() over (
                         partition by candidate.factor_code, candidate.snapshot_date
                         order by coalesce(
                           candidate.industry_neutral_value,
                           candidate.standardized_value
                         ) desc, candidate.ts_code
                       ) as portfolio_rank
                from fundamental_factor_candidate_snapshot candidate
                join daily_forward_return_label label
                  on label.ts_code=candidate.ts_code
                 and label.factor_trade_date=candidate.snapshot_date
                where candidate.research_run_id=%s
                  and label.forward_return_20 is not null
                  and label.label_20_available_date is not null
                  and label.label_20_available_date<=current_date
            )
            select factor_code, snapshot_date, evaluation_available_date,
                   ts_code, forward_return_20, portfolio_rank
            from ranked where portfolio_rank<=%s
            order by factor_code, snapshot_date, portfolio_rank
            """,
            (research_run_id, TARGET_SIZE),
        ).fetchall()
        return [dict(row) for row in rows]

    @classmethod
    def _persist_backtest(
        cls,
        connection: Any,
        backtest_run_id: UUID,
        research_run_id: UUID,
        selected: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        periods_by_factor = cls._calculate_periods(selected)
        integrity = connection.execute(
            """
            select count(*) filter (
                     where report_known_at>snapshot_date
                        or prior_report_known_at>snapshot_date
                        or prior_report_period>=report_period
                        or signal_available_date<=snapshot_date
                   )::bigint as pit_violations,
                   count(*) filter (
                     where report_source_batch_id is null
                        or prior_report_source_batch_id is null
                   )::bigint as lineage_gaps
            from fundamental_factor_candidate_snapshot
            where research_run_id=%s
            """,
            (research_run_id,),
        ).fetchone()
        pit_violations = int(integrity["pit_violations"] or 0)
        lineage_gaps = int(integrity["lineage_gaps"] or 0)
        summaries: list[dict[str, Any]] = []
        for factor_code, periods in periods_by_factor.items():
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    insert into fundamental_factor_cost_backtest_period(
                        backtest_run_id, factor_code, snapshot_date,
                        evaluation_available_date, position_count,
                        gross_return, turnover, transaction_cost_rate,
                        transaction_cost_cny, net_return,
                        cumulative_net_value, drawdown
                    ) values (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    """,
                    [
                        (
                            backtest_run_id,
                            factor_code,
                            period["snapshot_date"],
                            period["evaluation_available_date"],
                            period["position_count"],
                            period["gross_return"],
                            period["turnover"],
                            period["transaction_cost_rate"],
                            period["transaction_cost_cny"],
                            period["net_return"],
                            period["cumulative_net_value"],
                            period["drawdown"],
                        )
                        for period in periods
                    ],
                )
            summary = cls._summarize_periods(
                factor_code, periods, pit_violations, lineage_gaps
            )
            connection.execute(
                """
                insert into fundamental_factor_cost_backtest_summary(
                    backtest_run_id, factor_code, observation_periods,
                    gross_compound_return, net_compound_return,
                    maximum_drawdown, average_turnover,
                    total_transaction_cost_cny, positive_net_period_ratio,
                    point_in_time_violation_count, lineage_gap_count,
                    evidence_status, reasons, production_scoring_changed
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, false
                )
                """,
                (
                    backtest_run_id,
                    factor_code,
                    summary["observation_periods"],
                    summary["gross_compound_return"],
                    summary["net_compound_return"],
                    summary["maximum_drawdown"],
                    summary["average_turnover"],
                    summary["total_transaction_cost_cny"],
                    summary["positive_net_period_ratio"],
                    pit_violations,
                    lineage_gaps,
                    summary["evidence_status"],
                    Jsonb(summary["reasons"]),
                ),
            )
            connection.execute(
                """
                update fundamental_factor_candidate_definition
                set lifecycle_status=%s,
                    production_weight=0,
                    production_ranking_enabled=false,
                    automatic_execution_allowed=false,
                    evidence=evidence || %s,
                    updated_at=clock_timestamp()
                where factor_code=%s
                """,
                (
                    "cost_evaluated"
                    if summary["evidence_status"] == "evidence_ready"
                    else "standardized_candidate",
                    Jsonb(
                        {
                            "cost_backtest_run_id": str(backtest_run_id),
                            "cost_backtest": cls._json_safe(summary),
                        }
                    ),
                    factor_code,
                ),
            )
            summaries.append(cls._json_safe(summary))
        connection.commit()
        return summaries

    @staticmethod
    def _calculate_periods(
        selected: list[dict[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, dict[date, list[dict[str, Any]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for row in selected:
            grouped[str(row["factor_code"])][row["snapshot_date"]].append(row)
        output: dict[str, list[dict[str, Any]]] = {}
        for factor_code, by_date in grouped.items():
            previous: set[str] = set()
            gross_nav = Decimal("1")
            net_nav = Decimal("1")
            net_peak = Decimal("1")
            periods: list[dict[str, Any]] = []
            for snapshot_date in sorted(by_date):
                rows = by_date[snapshot_date]
                members = {str(row["ts_code"]) for row in rows}
                turnover = (
                    Decimal("1")
                    if not previous
                    else Decimal(len(members - previous))
                    / Decimal(max(len(members), 1))
                )
                gross_return = sum(
                    (Decimal(str(row["forward_return_20"])) for row in rows),
                    Decimal("0"),
                ) / Decimal(len(rows))
                cost_rate = turnover * ROUND_TRIP_COST_RATE
                net_return = gross_return - cost_rate
                gross_nav *= Decimal("1") + gross_return
                net_nav *= Decimal("1") + net_return
                net_peak = max(net_peak, net_nav)
                drawdown = net_nav / net_peak - Decimal("1")
                periods.append(
                    {
                        "snapshot_date": snapshot_date,
                        "evaluation_available_date": max(
                            row["evaluation_available_date"] for row in rows
                        ),
                        "position_count": len(rows),
                        "gross_return": gross_return,
                        "turnover": turnover,
                        "transaction_cost_rate": cost_rate,
                        "transaction_cost_cny": (
                            REFERENCE_NOTIONAL_CNY * cost_rate
                        ).quantize(Decimal("0.0001")),
                        "net_return": net_return,
                        "gross_nav": gross_nav,
                        "cumulative_net_value": net_nav,
                        "drawdown": drawdown,
                    }
                )
                previous = members
            output[factor_code] = periods
        return output

    @staticmethod
    def _summarize_periods(
        factor_code: str,
        periods: list[dict[str, Any]],
        pit_violations: int,
        lineage_gaps: int,
    ) -> dict[str, Any]:
        reasons: list[str] = []
        if len(periods) < MINIMUM_EVIDENCE_PERIODS:
            reasons.append("sample:observation_periods_below_24")
        if pit_violations:
            reasons.append("integrity:point_in_time_violation")
        if lineage_gaps:
            reasons.append("integrity:lineage_gap")
        count = Decimal(max(len(periods), 1))
        return {
            "factor_code": factor_code,
            "observation_periods": len(periods),
            "gross_compound_return": (
                periods[-1]["gross_nav"] - Decimal("1") if periods else None
            ),
            "net_compound_return": (
                periods[-1]["cumulative_net_value"] - Decimal("1")
                if periods
                else None
            ),
            "maximum_drawdown": (
                min(period["drawdown"] for period in periods) if periods else None
            ),
            "average_turnover": (
                sum((period["turnover"] for period in periods), Decimal("0"))
                / count
                if periods
                else None
            ),
            "total_transaction_cost_cny": sum(
                (period["transaction_cost_cny"] for period in periods),
                Decimal("0"),
            ),
            "positive_net_period_ratio": (
                Decimal(sum(period["net_return"] > 0 for period in periods)) / count
                if periods
                else None
            ),
            "point_in_time_violation_count": pit_violations,
            "lineage_gap_count": lineage_gaps,
            "evidence_status": "evidence_ready" if not reasons else "not_ready",
            "reasons": reasons,
            "profit_required_for_evidence_release": False,
            "production_scoring_changed": False,
        }

    def _mark_failed(self, backtest_run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update fundamental_factor_cost_backtest_run
                    set status='failed', error_message=%s,
                        production_scoring_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:1600]}", backtest_run_id),
                )
                connection.commit()
        except Exception:
            return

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
