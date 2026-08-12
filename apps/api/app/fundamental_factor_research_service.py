from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

RESEARCH_VERSION = "jz-fundamental-candidate-v1.2-earnings-improvement"
MIN_SAMPLE_COUNT = 200
MIN_OBSERVATION_MONTHS = 24
MIN_ELIGIBLE_MONTHS = 18
MIN_AVERAGE_COVERAGE = Decimal("0.70")
MIN_INDUSTRY_COVERAGE = Decimal("0.85")
MIN_ABS_MEAN_RANK_IC = Decimal("0.01")
MIN_ABS_HALF_RANK_IC = Decimal("0.005")

FACTOR_COLUMNS = {
    "roe_quality": "roe_quality",
    "revenue_growth_yoy": "revenue_growth_yoy",
    "profit_growth_yoy": "profit_growth_yoy",
    "cash_conversion_quality": "cash_conversion_quality",
    "revenue_growth_acceleration": "revenue_growth_acceleration",
    "profit_growth_acceleration": "profit_growth_acceleration",
    "earnings_improvement_composite": "earnings_improvement_composite",
    "cash_conversion_acceleration": "cash_conversion_acceleration",
}

FACTOR_NAMES = {
    "roe_quality": "ROE质量",
    "revenue_growth_yoy": "营业收入同比增长",
    "profit_growth_yoy": "归母净利润同比增长",
    "cash_conversion_quality": "经营现金流/归母净利润",
    "revenue_growth_acceleration": "营业收入同比加速度",
    "profit_growth_acceleration": "归母净利润同比加速度",
    "earnings_improvement_composite": "盈利改善复合加速度",
    "cash_conversion_acceleration": "现金转换改善",
}


class FundamentalFactorResearchError(RuntimeError):
    """Raised when isolated point-in-time fundamental research cannot complete."""


class FundamentalFactorResearchService:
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
                select id, status, requested_start, requested_end,
                       research_version, parameters, result,
                       started_at, completed_at
                from fundamental_factor_research_run
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            if run is None:
                return {
                    "status": "unavailable",
                    "production_scoring_changed": False,
                    "summaries": [],
                }
            summaries = connection.execute(
                """
                select factor_code, factor_name, observation_months,
                       eligible_months, average_coverage, mean_rank_ic,
                       rank_ic_stddev, positive_rank_ic_ratio,
                       train_half_a_mean_rank_ic as half_a,
                       train_half_b_mean_rank_ic as half_b,
                       average_industry_coverage,
                       mean_industry_neutral_rank_ic,
                       industry_neutral_rank_ic_stddev,
                       industry_positive_rank_ic_ratio,
                       industry_half_a_mean_rank_ic as industry_half_a,
                       industry_half_b_mean_rank_ic as industry_half_b,
                       readiness_status, reasons
                from fundamental_factor_research_summary
                where run_id=%s
                order by factor_code
                """,
                (run["id"],),
            ).fetchall()
        return {
            "run_id": run["id"],
            "status": run["status"],
            "requested_start": run["requested_start"],
            "requested_end": run["requested_end"],
            "research_version": run["research_version"],
            "completed_at": run["completed_at"],
            "production_scoring_changed": False,
            "summaries": [
                self._json_safe_summary(dict(summary)) for summary in summaries
            ],
        }

    def run(self, start_date: date, end_date: date) -> dict[str, Any]:
        if start_date >= end_date:
            raise FundamentalFactorResearchError("Research start must precede end")
        if (end_date - start_date).days > 3650:
            raise FundamentalFactorResearchError("Research range cannot exceed ten years")
        run_id = uuid4()
        parameters = {
            "frequency": "month_end",
            "label_horizon": 20,
            "maximum_report_age_days": 200,
            "minimum_sample_count": MIN_SAMPLE_COUNT,
            "production_scoring_enabled": False,
            "financial_industry_cash_conversion_excluded": True,
            "earnings_improvement_definition": (
                "latest_yoy_minus_immediately_preceding_pit_report_yoy"
            ),
            "earnings_improvement_composite": (
                "equal_weight_revenue_and_parent_profit_acceleration"
            ),
            "industry_classification_source": "SW2021",
            "industry_interval_semantics": "[valid_from, valid_to_exclusive)",
            "minimum_industry_group_size": 5,
            "minimum_industry_coverage": float(MIN_INDUSTRY_COVERAGE),
        }
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into fundamental_factor_research_run(
                    id, status, requested_start, requested_end,
                    research_version, parameters
                ) values (%s, 'running', %s, %s, %s, %s)
                """,
                (run_id, start_date, end_date, RESEARCH_VERSION, Jsonb(parameters)),
            )
            connection.commit()

        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute("set statement_timeout = '900s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_fundamental_candidate_v1'))"
                )
                try:
                    snapshot_count = self._build_monthly_snapshots(
                        connection,
                        run_id,
                        start_date,
                        end_date,
                    )
                    evaluation_count = self._evaluate_factors(connection, run_id)
                    summaries = self._build_summaries(connection, run_id)
                    result = {
                        "snapshot_count": snapshot_count,
                        "evaluation_count": evaluation_count,
                        "factor_count": len(summaries),
                        "candidate_count": sum(
                            row["readiness_status"] == "candidate"
                            for row in summaries
                        ),
                        "research_only_count": sum(
                            row["readiness_status"] == "research_only"
                            for row in summaries
                        ),
                        "not_ready_count": sum(
                            row["readiness_status"] == "not_ready"
                            for row in summaries
                        ),
                        "production_scoring_changed": False,
                        "summaries": [
                            self._json_safe_summary(summary)
                            for summary in summaries
                        ],
                    }
                    connection.execute(
                        """
                        update fundamental_factor_research_run
                        set status='succeeded', result=%s, completed_at=now()
                        where id=%s
                        """,
                        (Jsonb(result), run_id),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_fundamental_candidate_v1'))"
                    )
            return {"status": "succeeded", "run_id": run_id, **result}
        except Exception as exc:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update fundamental_factor_research_run
                    set status='failed', error_message=%s, completed_at=now()
                    where id=%s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:800]}", run_id),
                )
                connection.commit()
            raise

    @staticmethod
    def _build_monthly_snapshots(
        connection: Any,
        run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> int:
        cursor = connection.execute(
            """
            with open_calendar as (
                select cal_date,
                       lead(cal_date) over (order by cal_date) as next_open_date
                from trade_calendar
                where exchange='SSE' and is_open=true
            ),
            month_ends as (
                select distinct on (date_trunc('month', cal_date))
                       cal_date as snapshot_date,
                       next_open_date as signal_available_date
                from open_calendar
                where cal_date between %s and %s
                order by date_trunc('month', cal_date), cal_date desc
            ),
            universe as (
                select factor.ts_code, factor.trade_date as snapshot_date,
                       month_ends.signal_available_date
                from month_ends
                join daily_factor_snapshot factor
                  on factor.trade_date=month_ends.snapshot_date
                 and factor.quality_status='valid'
                 and factor.observed_tradeable=true
                join security_master security on security.ts_code=factor.ts_code
                where month_ends.signal_available_date is not null
                  and security.exchange in ('SSE', 'SZSE')
            )
            insert into fundamental_factor_monthly_snapshot(
                run_id, ts_code, snapshot_date, signal_available_date, industry,
                industry_l1_code, industry_l1_name,
                industry_membership_source_batch_id,
                industry_membership_status,
                report_period, report_known_at, report_source,
                report_source_version, report_source_batch_id,
                prior_report_period, prior_report_known_at,
                prior_report_source, prior_report_source_version,
                prior_report_source_batch_id,
                roe_quality, revenue_growth_yoy, profit_growth_yoy,
                cash_conversion_quality,
                revenue_growth_acceleration,
                profit_growth_acceleration,
                earnings_improvement_composite,
                cash_conversion_acceleration,
                financial_data_status
            )
            select
                %s, universe.ts_code, universe.snapshot_date,
                universe.signal_available_date,
                case when industry.membership_count=1 then industry.l1_name end,
                case when industry.membership_count=1 then industry.l1_code end,
                case when industry.membership_count=1 then industry.l1_name end,
                case when industry.membership_count=1
                     then industry.source_batch_id end,
                case
                    when industry.membership_count=1 then 'available'
                    when industry.membership_count>1 then 'ambiguous'
                    else 'unavailable'
                end,
                report.report_period, report.known_at, report.source,
                report.source_version, report.source_batch_id,
                prior_report.report_period, prior_report.known_at,
                prior_report.source, prior_report.source_version,
                prior_report.source_batch_id,
                report.roe,
                report.revenue_yoy,
                report.net_profit_parent_yoy,
                case
                    when coalesce(industry.l1_name, '') in
                         ('银行', '非银金融') then null
                    when report.net_profit_parent > 0
                     and report.operating_cash_flow is not null
                    then report.operating_cash_flow / report.net_profit_parent
                end,
                case
                    when report.revenue_yoy is not null
                     and prior_report.revenue_yoy is not null
                    then report.revenue_yoy-prior_report.revenue_yoy
                end,
                case
                    when report.net_profit_parent_yoy is not null
                     and prior_report.net_profit_parent_yoy is not null
                    then report.net_profit_parent_yoy
                         -prior_report.net_profit_parent_yoy
                end,
                case
                    when report.revenue_yoy is not null
                     and prior_report.revenue_yoy is not null
                     and report.net_profit_parent_yoy is not null
                     and prior_report.net_profit_parent_yoy is not null
                    then (
                        report.revenue_yoy-prior_report.revenue_yoy
                        +report.net_profit_parent_yoy
                        -prior_report.net_profit_parent_yoy
                    )/2
                end,
                case
                    when coalesce(industry.l1_name, '') in
                         ('银行', '非银金融') then null
                    when report.net_profit_parent > 0
                     and prior_report.net_profit_parent > 0
                     and report.operating_cash_flow_to_net_profit is not null
                     and prior_report.operating_cash_flow_to_net_profit is not null
                    then report.operating_cash_flow_to_net_profit
                         -prior_report.operating_cash_flow_to_net_profit
                end,
                case when report.ts_code is null
                     then 'unavailable' else 'available' end
            from universe
            left join lateral (
                select min(membership.l1_code) as l1_code,
                       min(membership.l1_name) as l1_name,
                       min(membership.source_batch_id::text)::uuid as source_batch_id,
                       count(*)::integer as membership_count
                from security_industry_membership membership
                where membership.classification_source='SW2021'
                  and membership.ts_code=universe.ts_code
                  and membership.valid_from<=universe.snapshot_date
                  and (
                      membership.valid_to_exclusive is null
                      or universe.snapshot_date<membership.valid_to_exclusive
                  )
            ) industry on true
            left join lateral (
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
            left join lateral (
                select financial.*
                from financial_report_metric financial
                where financial.ts_code=universe.ts_code
                  and report.report_period is not null
                  and financial.report_period<report.report_period
                  and financial.known_at<=universe.snapshot_date
                  and financial.quality_status in ('valid', 'partial')
                order by financial.report_period desc,
                         financial.known_at desc,
                         financial.updated_at desc
                limit 1
            ) prior_report on true
            """,
            (start_date, end_date, run_id),
        )
        connection.commit()
        return max(int(cursor.rowcount), 0)

    @classmethod
    def _evaluate_factors(cls, connection: Any, run_id: UUID) -> int:
        total = 0
        for factor_code, column in FACTOR_COLUMNS.items():
            cursor = connection.execute(
                f"""
                with base as (
                    select snapshot.snapshot_date,
                           snapshot.industry_l1_code,
                           snapshot.{column} as factor_value,
                           label.forward_return_20 as forward_return,
                           label.label_20_available_date as evaluation_available_date,
                           count(*) over (
                               partition by snapshot.snapshot_date
                           ) as universe_count
                    from fundamental_factor_monthly_snapshot snapshot
                    join daily_forward_return_label label
                      on label.ts_code=snapshot.ts_code
                     and label.factor_trade_date=snapshot.snapshot_date
                    where snapshot.run_id=%s
                      and label.forward_return_20 is not null
                      and label.label_20_available_date is not null
                ),
                usable as (
                    select *,
                           rank() over (
                               partition by snapshot_date order by factor_value
                           ) as factor_rank,
                           rank() over (
                               partition by snapshot_date order by forward_return
                           ) as return_rank,
                           ntile(5) over (
                               partition by snapshot_date order by factor_value
                           ) as factor_quantile,
                           count(*) over (
                               partition by snapshot_date, industry_l1_code
                           ) as industry_size
                    from base
                    where factor_value is not null
                ),
                industry_usable as (
                    select *,
                           percent_rank() over (
                               partition by snapshot_date, industry_l1_code
                               order by factor_value
                           ) as industry_factor_rank,
                           percent_rank() over (
                               partition by snapshot_date, industry_l1_code
                               order by forward_return
                           ) as industry_return_rank
                    from usable
                    where industry_l1_code is not null
                      and industry_size>=5
                ),
                raw_aggregate as (
                    select snapshot_date,
                           max(evaluation_available_date) as evaluation_available_date,
                           max(universe_count)::integer as universe_count,
                           count(*)::integer as sample_count,
                           corr(factor_rank, return_rank)::double precision as rank_ic,
                           avg(forward_return) filter (
                               where factor_quantile=1
                           )::double precision as q1_return,
                           avg(forward_return) filter (
                               where factor_quantile=5
                           )::double precision as q5_return
                    from usable
                    group by snapshot_date
                ),
                industry_aggregate as (
                    select snapshot_date,
                           count(*)::integer as industry_sample_count,
                           corr(
                               industry_factor_rank,
                               industry_return_rank
                           )::double precision as industry_neutral_rank_ic
                    from industry_usable
                    group by snapshot_date
                )
                insert into fundamental_factor_monthly_evaluation(
                    run_id, factor_code, snapshot_date,
                    evaluation_available_date, universe_count, sample_count,
                    coverage_ratio, rank_ic, q1_return, q5_return, q5_minus_q1,
                    industry_sample_count, industry_coverage_ratio,
                    industry_neutral_rank_ic
                )
                select %s, %s, raw.snapshot_date, raw.evaluation_available_date,
                       raw.universe_count, raw.sample_count,
                       raw.sample_count::numeric/nullif(raw.universe_count, 0),
                       raw.rank_ic, raw.q1_return, raw.q5_return,
                       raw.q5_return-raw.q1_return,
                       coalesce(industry.industry_sample_count, 0),
                       coalesce(industry.industry_sample_count, 0)::numeric
                           /nullif(raw.sample_count, 0),
                       industry.industry_neutral_rank_ic
                from raw_aggregate raw
                left join industry_aggregate industry
                  on industry.snapshot_date=raw.snapshot_date
                where raw.evaluation_available_date>raw.snapshot_date
                """,
                (run_id, run_id, factor_code),
            )
            total += max(int(cursor.rowcount), 0)
        connection.commit()
        return total

    @classmethod
    def _build_summaries(
        cls,
        connection: Any,
        run_id: UUID,
    ) -> list[dict[str, Any]]:
        midpoint_row = connection.execute(
            """
            select percentile_disc(0.5) within group (order by snapshot_date)
                   as midpoint
            from fundamental_factor_monthly_evaluation
            where run_id=%s
            """,
            (run_id,),
        ).fetchone()
        midpoint = midpoint_row["midpoint"]
        rows = connection.execute(
            """
            select factor_code,
                   count(*)::integer as observation_months,
                   count(*) filter (
                       where sample_count >= %s
                   )::integer as eligible_months,
                   avg(coverage_ratio) as average_coverage,
                   avg(rank_ic) filter (
                       where sample_count >= %s
                   )::double precision as mean_rank_ic,
                   stddev_samp(rank_ic) filter (
                       where sample_count >= %s
                   )::double precision as rank_ic_stddev,
                   avg(case when rank_ic > 0 then 1.0 else 0.0 end) filter (
                       where sample_count >= %s
                   )::double precision as positive_rank_ic_ratio,
                   avg(rank_ic) filter (
                       where sample_count >= %s and snapshot_date <= %s
                   )::double precision as half_a,
                   avg(rank_ic) filter (
                       where sample_count >= %s and snapshot_date > %s
                   )::double precision as half_b,
                   avg(industry_coverage_ratio) filter (
                       where sample_count >= %s
                   ) as average_industry_coverage,
                   avg(industry_neutral_rank_ic) filter (
                       where sample_count >= %s
                   )::double precision as mean_industry_neutral_rank_ic,
                   stddev_samp(industry_neutral_rank_ic) filter (
                       where sample_count >= %s
                   )::double precision as industry_neutral_rank_ic_stddev,
                   avg(case when industry_neutral_rank_ic > 0
                            then 1.0 else 0.0 end) filter (
                       where sample_count >= %s
                         and industry_neutral_rank_ic is not null
                   )::double precision as industry_positive_rank_ic_ratio,
                   avg(industry_neutral_rank_ic) filter (
                       where sample_count >= %s and snapshot_date <= %s
                   )::double precision as industry_half_a,
                   avg(industry_neutral_rank_ic) filter (
                       where sample_count >= %s and snapshot_date > %s
                   )::double precision as industry_half_b
            from fundamental_factor_monthly_evaluation
            where run_id=%s
            group by factor_code
            order by factor_code
            """,
            (
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                midpoint,
                MIN_SAMPLE_COUNT,
                midpoint,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                MIN_SAMPLE_COUNT,
                midpoint,
                MIN_SAMPLE_COUNT,
                midpoint,
                run_id,
            ),
        ).fetchall()
        summaries: list[dict[str, Any]] = []
        for row in rows:
            summary = dict(row)
            reasons = cls._readiness_reasons(summary)
            data_ready = not any(reason.startswith("data:") for reason in reasons)
            statistical_ready = not any(
                reason.startswith("stability:") for reason in reasons
            )
            if not data_ready:
                readiness_status = "not_ready"
            elif statistical_ready:
                readiness_status = "candidate"
            else:
                readiness_status = "research_only"
            summary.update(
                {
                    "factor_name": FACTOR_NAMES[str(row["factor_code"])],
                    "readiness_status": readiness_status,
                    "reasons": reasons,
                }
            )
            connection.execute(
                """
                insert into fundamental_factor_research_summary(
                    run_id, factor_code, factor_name, observation_months,
                    eligible_months, average_coverage, mean_rank_ic,
                    rank_ic_stddev, positive_rank_ic_ratio,
                    train_half_a_mean_rank_ic, train_half_b_mean_rank_ic,
                    average_industry_coverage,
                    mean_industry_neutral_rank_ic,
                    industry_neutral_rank_ic_stddev,
                    industry_positive_rank_ic_ratio,
                    industry_half_a_mean_rank_ic,
                    industry_half_b_mean_rank_ic,
                    readiness_status, reasons
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    run_id,
                    row["factor_code"],
                    summary["factor_name"],
                    row["observation_months"],
                    row["eligible_months"],
                    row["average_coverage"],
                    row["mean_rank_ic"],
                    row["rank_ic_stddev"],
                    row["positive_rank_ic_ratio"],
                    row["half_a"],
                    row["half_b"],
                    row["average_industry_coverage"],
                    row["mean_industry_neutral_rank_ic"],
                    row["industry_neutral_rank_ic_stddev"],
                    row["industry_positive_rank_ic_ratio"],
                    row["industry_half_a"],
                    row["industry_half_b"],
                    readiness_status,
                    Jsonb(reasons),
                ),
            )
            summaries.append(summary)
        connection.commit()
        return summaries

    @staticmethod
    def _readiness_reasons(summary: dict[str, Any]) -> list[str]:
        reasons: list[str] = []
        observation_months = int(summary.get("observation_months") or 0)
        eligible_months = int(summary.get("eligible_months") or 0)
        coverage = Decimal(str(summary.get("average_coverage") or 0))
        mean_rank_ic = Decimal(str(summary.get("mean_rank_ic") or 0))
        half_a = Decimal(str(summary.get("half_a") or 0))
        half_b = Decimal(str(summary.get("half_b") or 0))
        industry_coverage = Decimal(
            str(summary.get("average_industry_coverage") or 0)
        )
        industry_mean_rank_ic = Decimal(
            str(summary.get("mean_industry_neutral_rank_ic") or 0)
        )
        industry_half_a = Decimal(str(summary.get("industry_half_a") or 0))
        industry_half_b = Decimal(str(summary.get("industry_half_b") or 0))
        if observation_months < MIN_OBSERVATION_MONTHS:
            reasons.append("data:observation_months_below_24")
        if eligible_months < MIN_ELIGIBLE_MONTHS:
            reasons.append("data:eligible_months_below_18")
        if coverage < MIN_AVERAGE_COVERAGE:
            reasons.append("data:average_coverage_below_70pct")
        if industry_coverage < MIN_INDUSTRY_COVERAGE:
            reasons.append("data:industry_coverage_below_85pct")
        if abs(mean_rank_ic) < MIN_ABS_MEAN_RANK_IC:
            reasons.append("stability:mean_rank_ic_below_0_01")
        if (
            abs(half_a) < MIN_ABS_HALF_RANK_IC
            or abs(half_b) < MIN_ABS_HALF_RANK_IC
            or half_a * half_b <= 0
        ):
            reasons.append("stability:train_halves_not_same_sign")
        if abs(industry_mean_rank_ic) < MIN_ABS_MEAN_RANK_IC:
            reasons.append("stability:industry_neutral_rank_ic_below_0_01")
        if (
            abs(industry_half_a) < MIN_ABS_HALF_RANK_IC
            or abs(industry_half_b) < MIN_ABS_HALF_RANK_IC
            or industry_half_a * industry_half_b <= 0
        ):
            reasons.append("stability:industry_neutral_halves_not_same_sign")
        return reasons

    @staticmethod
    def _json_safe_summary(summary: dict[str, Any]) -> dict[str, Any]:
        return {
            key: float(value) if isinstance(value, Decimal) else value
            for key, value in summary.items()
        }
