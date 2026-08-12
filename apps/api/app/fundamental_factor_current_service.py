from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .fundamental_factor_candidate_service import (
    CANDIDATE_VERSION,
    CANDIDATES,
    PREPROCESSING_VERSION,
    TARGET_SIZE,
)
from .migrations import apply_migrations
from .research_snapshot_service import ResearchSnapshotService

MINIMUM_CURRENT_COVERAGE = Decimal("0.70")


class FundamentalFactorCurrentError(RuntimeError):
    """Raised when the governed current candidate snapshot cannot be built."""


class FundamentalFactorCurrentService:
    """Build one PIT candidate snapshot at the unified research cutoff.

    The snapshot is a read-only observation filter. Candidate values are not
    copied into the production model feature table, do not change LightGBM
    scores, and cannot create an order.
    """

    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def latest(self, *, exact_as_of_date: date | None = None) -> dict[str, Any]:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select id, snapshot_id, as_of_date, signal_available_date,
                       status, candidate_version, preprocessing_version,
                       target_size, summary, production_scoring_changed,
                       automatic_execution_allowed, started_at, completed_at
                from fundamental_factor_current_run
                where status='succeeded'
                  and (%s::date is null or as_of_date=%s)
                order by completed_at desc nulls last, started_at desc
                limit 1
                """,
                (exact_as_of_date, exact_as_of_date),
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
                select factor_code, universe_count, sample_count,
                       coverage_ratio, selected_count,
                       point_in_time_violation_count, lineage_gap_count,
                       readiness_status, reasons
                from fundamental_factor_current_summary
                where run_id=%s
                order by factor_code
                """,
                (run["id"],),
            ).fetchall()
        return {
            **self._json_safe(dict(run)),
            "run_id": str(run["id"]),
            "automatic_execution": False,
            "summaries": [self._json_safe(dict(row)) for row in summaries],
        }

    def run(
        self,
        *,
        as_of_date: date | None = None,
        snapshot_id: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        if as_of_date is None or snapshot_id is None:
            unified = ResearchSnapshotService(store=self.store).current()
            unified_date = unified.get("as_of_date")
            if unified_date is None:
                raise FundamentalFactorCurrentError(
                    "统一研究快照尚无可用截止日"
                )
            if as_of_date is not None and as_of_date != unified_date:
                raise FundamentalFactorCurrentError(
                    "当前候选只允许使用统一研究快照截止日"
                )
            as_of_date = unified_date
            snapshot_id = str(unified["snapshot_id"])

        run_id = uuid4()
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '300s'")
                connection.execute(
                    "select pg_advisory_xact_lock(hashtext(%s))",
                    ("jiuzhang_fundamental_current_v1",),
                )
                if not force:
                    existing = connection.execute(
                        """
                        select id from fundamental_factor_current_run
                        where snapshot_id=%s and candidate_version=%s
                          and status='succeeded'
                        order by completed_at desc
                        limit 1
                        """,
                        (snapshot_id, CANDIDATE_VERSION),
                    ).fetchone()
                    if existing is not None:
                        connection.rollback()
                        return self.latest(exact_as_of_date=as_of_date)

                self._require_cost_evidence(connection)
                signal_available_date = self._next_open_date(
                    connection, as_of_date
                )
                connection.execute(
                    """
                    insert into fundamental_factor_current_run(
                        id, snapshot_id, as_of_date, signal_available_date,
                        status, candidate_version, preprocessing_version,
                        target_size, production_scoring_changed,
                        automatic_execution_allowed
                    ) values (
                        %s, %s, %s, %s, 'running', %s, %s, %s, false, false
                    )
                    """,
                    (
                        run_id,
                        snapshot_id,
                        as_of_date,
                        signal_available_date,
                        CANDIDATE_VERSION,
                        PREPROCESSING_VERSION,
                        TARGET_SIZE,
                    ),
                )
                universe_count = self._universe_count(connection, as_of_date)
                inserted = self._materialize(
                    connection,
                    run_id,
                    as_of_date,
                    signal_available_date,
                )
                summaries = self._summarize(
                    connection, run_id, universe_count
                )
                ready = len(summaries) == len(CANDIDATES) and all(
                    row["readiness_status"] == "ready" for row in summaries
                )
                summary = {
                    "snapshot_id": snapshot_id,
                    "as_of_date": as_of_date,
                    "signal_available_date": signal_available_date,
                    "candidate_version": CANDIDATE_VERSION,
                    "preprocessing_version": PREPROCESSING_VERSION,
                    "universe_count": universe_count,
                    "snapshot_row_count": inserted,
                    "read_only_observation_ready": ready,
                    "observation_factor": "earnings_improvement_composite_pit",
                    "observation_target_size": TARGET_SIZE,
                    "production_scoring_changed": False,
                    "automatic_execution": False,
                    "summaries": summaries,
                }
                connection.execute(
                    """
                    update fundamental_factor_current_run
                    set status='succeeded', summary=%s,
                        production_scoring_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (Jsonb(self._json_safe(summary)), run_id),
                )
                connection.commit()
            return {
                "run_id": str(run_id),
                "status": "succeeded",
                **self._json_safe(summary),
            }
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    @staticmethod
    def _require_cost_evidence(connection: Any) -> None:
        rows = connection.execute(
            """
            select definition.factor_code, definition.lifecycle_status,
                   summary.evidence_status
            from fundamental_factor_candidate_definition definition
            left join lateral (
                select cost_summary.evidence_status
                from fundamental_factor_cost_backtest_summary cost_summary
                join fundamental_factor_cost_backtest_run cost_run
                  on cost_run.id=cost_summary.backtest_run_id
                where cost_summary.factor_code=definition.factor_code
                  and cost_run.status='succeeded'
                order by cost_run.completed_at desc nulls last
                limit 1
            ) summary on true
            where definition.factor_code=any(%s)
            """,
            (list(CANDIDATES),),
        ).fetchall()
        evidence = {str(row["factor_code"]): dict(row) for row in rows}
        missing = [
            code
            for code in CANDIDATES
            if code not in evidence
            or evidence[code].get("lifecycle_status") != "cost_evaluated"
            or evidence[code].get("evidence_status") != "evidence_ready"
        ]
        if missing:
            raise FundamentalFactorCurrentError(
                "成本与血缘证据尚未完成：" + "、".join(missing)
            )

    @staticmethod
    def _next_open_date(connection: Any, as_of_date: date) -> date:
        row = connection.execute(
            """
            select min(cal_date) as next_open_date
            from trade_calendar
            where exchange='SSE' and is_open=true and cal_date>%s
            """,
            (as_of_date,),
        ).fetchone()
        if row is None or row["next_open_date"] is None:
            raise FundamentalFactorCurrentError(
                "统一截止日之后没有可用交易日，无法声明信号可用日"
            )
        return cast(date, row["next_open_date"])

    @staticmethod
    def _universe_count(connection: Any, as_of_date: date) -> int:
        row = connection.execute(
            """
            select count(*)::integer as universe_count
            from daily_factor_snapshot factor
            join security_master security on security.ts_code=factor.ts_code
            where factor.trade_date=%s
              and factor.quality_status='valid'
              and factor.observed_tradeable=true
              and security.exchange in ('SSE', 'SZSE')
            """,
            (as_of_date,),
        ).fetchone()
        return int((row or {}).get("universe_count") or 0)

    @staticmethod
    def _materialize(
        connection: Any,
        run_id: UUID,
        as_of_date: date,
        signal_available_date: date,
    ) -> int:
        cursor = connection.execute(
            """
            with universe as materialized (
                select factor.ts_code, factor.trade_date as snapshot_date
                from daily_factor_snapshot factor
                join security_master security on security.ts_code=factor.ts_code
                where factor.trade_date=%s
                  and factor.quality_status='valid'
                  and factor.observed_tradeable=true
                  and security.exchange in ('SSE', 'SZSE')
            ), point_in_time as materialized (
                select universe.ts_code, universe.snapshot_date,
                       industry.l1_code as industry_l1_code,
                       report.report_period, report.known_at as report_known_at,
                       report.source_batch_id as report_source_batch_id,
                       prior.report_period as prior_report_period,
                       prior.known_at as prior_report_known_at,
                       prior.source_batch_id as prior_report_source_batch_id,
                       report.revenue_yoy-prior.revenue_yoy
                           as revenue_growth_acceleration,
                       report.net_profit_parent_yoy-prior.net_profit_parent_yoy
                           as profit_growth_acceleration
                from universe
                left join lateral (
                    select min(membership.l1_code) as l1_code,
                           count(*)::integer as membership_count
                    from security_industry_membership membership
                    where membership.classification_source='SW2021'
                      and membership.ts_code=universe.ts_code
                      and membership.valid_from<=universe.snapshot_date
                      and (
                          membership.valid_to_exclusive is null
                          or universe.snapshot_date<membership.valid_to_exclusive
                      )
                ) industry_row on true
                left join lateral (
                    select case when industry_row.membership_count=1
                                then industry_row.l1_code end as l1_code
                ) industry on true
                join lateral (
                    select financial.*
                    from financial_report_metric financial
                    where financial.ts_code=universe.ts_code
                      and financial.report_period<=universe.snapshot_date
                      and financial.known_at<=universe.snapshot_date
                      and universe.snapshot_date-financial.report_period<=200
                      and financial.quality_status in ('valid', 'partial')
                    order by financial.report_period desc,
                             financial.known_at desc,
                             financial.updated_at desc
                    limit 1
                ) report on true
                join lateral (
                    select financial.*
                    from financial_report_metric financial
                    where financial.ts_code=universe.ts_code
                      and financial.report_period<report.report_period
                      and financial.known_at<=universe.snapshot_date
                      and financial.quality_status in ('valid', 'partial')
                    order by financial.report_period desc,
                             financial.known_at desc,
                             financial.updated_at desc
                    limit 1
                ) prior on true
                where report.revenue_yoy is not null
                  and prior.revenue_yoy is not null
                  and report.net_profit_parent_yoy is not null
                  and prior.net_profit_parent_yoy is not null
                  and report.source_batch_id is not null
                  and prior.source_batch_id is not null
            ), source as materialized (
                select point_in_time.*,
                       factor.factor_code,
                       factor.raw_value::double precision as raw_value
                from point_in_time
                cross join lateral (values
                    (
                        'profit_growth_acceleration_pit',
                        point_in_time.profit_growth_acceleration
                    ),
                    (
                        'earnings_improvement_composite_pit',
                        (
                            point_in_time.revenue_growth_acceleration
                            +point_in_time.profit_growth_acceleration
                        )/2
                    )
                ) factor(factor_code, raw_value)
                where factor.raw_value is not null
            ), medians as (
                select factor_code,
                       percentile_cont(0.5) within group (order by raw_value)
                           as median_value
                from source group by factor_code
            ), deviations as (
                select source.*, median.median_value,
                       abs(source.raw_value-median.median_value) as deviation
                from source join medians median using (factor_code)
            ), mad_stats as (
                select factor_code, min(median_value) as median_value,
                       percentile_cont(0.5) within group (order by deviation)
                           as mad_value
                from deviations group by factor_code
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
                from source join mad_stats stats using (factor_code)
            ), z_stats as (
                select factor_code, avg(winsorized_value) as mean_value,
                       stddev_samp(winsorized_value) as stddev_value
                from winsorized group by factor_code
            ), standardized as materialized (
                select winsorized.*,
                       case
                         when stats.stddev_value is null or stats.stddev_value=0
                           then 0::double precision
                         else (winsorized_value-stats.mean_value)
                              /stats.stddev_value
                       end as standardized_value
                from winsorized join z_stats stats using (factor_code)
            ), neutralized as materialized (
                select standardized.*,
                       case when industry_l1_code is null then null
                            else standardized_value-avg(standardized_value) over (
                              partition by factor_code, industry_l1_code
                            )
                       end as industry_neutral_value
                from standardized
            ), ranked as (
                select neutralized.*,
                       row_number() over (
                           partition by factor_code
                           order by coalesce(
                               industry_neutral_value, standardized_value
                           ) desc, ts_code
                       ) as universe_rank
                from neutralized
            )
            insert into fundamental_factor_current_snapshot(
                run_id, factor_code, ts_code, snapshot_date,
                signal_available_date, report_period, report_known_at,
                report_source_batch_id, prior_report_period,
                prior_report_known_at, prior_report_source_batch_id,
                industry_l1_code, raw_value, winsorized_value,
                standardized_value, industry_neutral_value, universe_rank,
                observation_selected, preprocessing_version
            )
            select %s, factor_code, ts_code, snapshot_date, %s,
                   report_period, report_known_at, report_source_batch_id,
                   prior_report_period, prior_report_known_at,
                   prior_report_source_batch_id, industry_l1_code, raw_value,
                   winsorized_value, standardized_value,
                   industry_neutral_value, universe_rank,
                   factor_code='earnings_improvement_composite_pit'
                       and universe_rank<=%s,
                   %s
            from ranked
            """,
            (
                as_of_date,
                run_id,
                signal_available_date,
                TARGET_SIZE,
                PREPROCESSING_VERSION,
            ),
        )
        return max(int(cursor.rowcount), 0)

    @classmethod
    def _summarize(
        cls, connection: Any, run_id: UUID, universe_count: int
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select factor_code, count(*)::integer as sample_count,
                   count(*) filter (
                       where observation_selected
                   )::integer as selected_count,
                   count(*) filter (
                       where report_period>snapshot_date
                          or report_known_at>snapshot_date
                          or prior_report_period>=report_period
                          or prior_report_known_at>snapshot_date
                   )::bigint as pit_violations,
                   count(*) filter (
                       where report_source_batch_id is null
                          or prior_report_source_batch_id is null
                   )::bigint as lineage_gaps
            from fundamental_factor_current_snapshot
            where run_id=%s
            group by factor_code
            order by factor_code
            """,
            (run_id,),
        ).fetchall()
        by_code = {str(row["factor_code"]): dict(row) for row in rows}
        result: list[dict[str, Any]] = []
        for factor_code in CANDIDATES:
            row = by_code.get(factor_code, {})
            sample_count = int(row.get("sample_count") or 0)
            selected_count = int(row.get("selected_count") or 0)
            pit_violations = int(row.get("pit_violations") or 0)
            lineage_gaps = int(row.get("lineage_gaps") or 0)
            coverage = (
                Decimal(sample_count) / Decimal(universe_count)
                if universe_count
                else Decimal("0")
            )
            reasons: list[str] = []
            if universe_count <= 0:
                reasons.append("universe_empty")
            if coverage < MINIMUM_CURRENT_COVERAGE:
                reasons.append("coverage_below_70pct")
            if pit_violations:
                reasons.append("point_in_time_violation")
            if lineage_gaps:
                reasons.append("lineage_gap")
            expected_selected = (
                min(TARGET_SIZE, sample_count)
                if factor_code == "earnings_improvement_composite_pit"
                else 0
            )
            if selected_count != expected_selected:
                reasons.append("observation_selection_incomplete")
            readiness = "ready" if not reasons else "not_ready"
            summary = {
                "factor_code": factor_code,
                "universe_count": universe_count,
                "sample_count": sample_count,
                "coverage_ratio": coverage,
                "selected_count": selected_count,
                "point_in_time_violation_count": pit_violations,
                "lineage_gap_count": lineage_gaps,
                "readiness_status": readiness,
                "reasons": reasons,
            }
            connection.execute(
                """
                insert into fundamental_factor_current_summary(
                    run_id, factor_code, universe_count, sample_count,
                    coverage_ratio, selected_count,
                    point_in_time_violation_count, lineage_gap_count,
                    readiness_status, reasons
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    factor_code,
                    universe_count,
                    sample_count,
                    coverage,
                    selected_count,
                    pit_violations,
                    lineage_gaps,
                    readiness,
                    Jsonb(reasons),
                ),
            )
            result.append(cls._json_safe(summary))
        return result

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update fundamental_factor_current_run
                    set status='failed', error_message=%s,
                        production_scoring_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:800]}", run_id),
                )
                connection.commit()
        except Exception:
            return

    @staticmethod
    def _json_safe(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                str(key): FundamentalFactorCurrentService._json_safe(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [FundamentalFactorCurrentService._json_safe(item) for item in value]
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        if isinstance(value, UUID):
            return str(value)
        if isinstance(value, Decimal):
            return str(value)
        return value
