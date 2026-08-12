from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .research_snapshot_service import ResearchSnapshotService

OBSERVATION_VERSION = "jz-industry-leader-pit-v1.1-top6"
MINIMUM_COVERAGE = Decimal("0.80")
MINIMUM_INDUSTRIES = 20
SELECTED_PER_INDUSTRY = 6


class IndustryLeaderObservationError(RuntimeError):
    """Raised when the point-in-time industry observation cannot be built."""


class IndustryLeaderObservationService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def latest(self, *, as_of_date: date | None = None) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            parameters: tuple[Any, ...] = ()
            predicate = ""
            if as_of_date is not None:
                predicate = "where as_of_date=%s"
                parameters = (as_of_date,)
            row = connection.execute(
                f"""
                select * from industry_leader_observation_run
                {predicate}
                order by as_of_date desc, completed_at desc nulls last,
                         started_at desc
                limit 1
                """,
                parameters,
            ).fetchone()
            if not row:
                return None
            leaders = connection.execute(
                """
                select result.ts_code, security.name, result.industry_l1_code,
                       result.industry_l1_name, result.industry_member_count,
                       result.industry_rank, result.scale_percentile,
                       result.profitability_percentile,
                       result.liquidity_percentile, result.composite_score,
                       result.total_market_value, result.roe,
                       result.average_amount_20, result.report_period,
                       result.report_known_at, result.selected_for_observation
                from industry_leader_observation_result result
                join security_master security on security.ts_code=result.ts_code
                where result.run_id=%s and result.selected_for_observation=true
                order by result.industry_l1_name, result.industry_rank, result.ts_code
                """,
                (row["id"],),
            ).fetchall()
            performance = self._manual_performance(connection, row["id"])
            return {
                **dict(row),
                "leaders": [dict(item) for item in leaders],
                "manual_performance": performance,
            }

    @staticmethod
    def _manual_performance(connection: Any, run_id: Any) -> dict[str, Any]:
        counts = connection.execute(
            """
            select
                (select count(*)::integer from manual_pretrade_check
                 where research_template_code='industry_leader') as precheck_count,
                (select count(*)::integer from manual_pretrade_check
                 where research_template_code='industry_leader'
                   and research_observation_run_id=%s) as current_run_precheck_count,
                (select count(*)::integer from manual_trade_fill
                 where research_template_code='industry_leader') as direct_fill_count,
                (select count(*)::integer from manual_trade_fill
                 where research_template_code='industry_leader'
                   and research_observation_run_id=%s) as current_run_fill_count,
                (select count(distinct research_observation_run_id)::integer
                 from manual_trade_fill
                 where research_template_code='industry_leader')
                    as observation_run_count,
                (select count(distinct lot.ts_code)::integer
                 from manual_position_lot lot
                 join manual_trade_fill buy_fill on buy_fill.id=lot.buy_fill_id
                 where buy_fill.research_template_code='industry_leader'
                   and lot.remaining_share_quantity>0) as open_security_count
            """,
            (run_id, run_id),
        ).fetchone() or {}
        pnl = connection.execute(
            """
            with attributed_lots as (
                select lot.*
                from manual_position_lot lot
                join manual_trade_fill buy_fill on buy_fill.id=lot.buy_fill_id
                where buy_fill.research_template_code='industry_leader'
            ), latest_marks as (
                select distinct on (bar.ts_code) bar.ts_code, bar.trade_date, bar.close
                from daily_bar bar
                join attributed_lots lot on lot.ts_code=bar.ts_code
                where bar.quality_status='valid'
                order by bar.ts_code, bar.trade_date desc
            ), open_value as (
                select
                    coalesce(sum(
                        lot.cost_basis_cny * lot.remaining_share_quantity
                        / lot.original_share_quantity
                    ), 0) as open_cost,
                    coalesce(sum(mark.close * lot.remaining_share_quantity), 0)
                        as open_market_value
                from attributed_lots lot
                left join latest_marks mark on mark.ts_code=lot.ts_code
                where lot.remaining_share_quantity>0
            ), realized as (
                select count(*)::integer as realized_allocation_count,
                       coalesce(sum(
                    (
                        sell.gross_amount_cny - sell.commission_cny
                        - sell.stamp_duty_cny - sell.other_fee_cny
                    ) * allocation.allocated_share_quantity / sell.share_quantity
                    - allocation.allocated_cost_basis_cny
                ), 0) as realized_pnl
                from attributed_lots lot
                join manual_trade_lot_allocation allocation
                  on allocation.position_lot_id=lot.id
                join manual_trade_fill sell on sell.id=allocation.sell_fill_id
            )
            select open_value.open_cost, open_value.open_market_value,
                   open_value.open_market_value-open_value.open_cost
                       as unrealized_pnl,
                   realized.realized_pnl, realized.realized_allocation_count
            from open_value cross join realized
            """,
        ).fetchone() or {}
        precheck_count = int(counts.get("precheck_count") or 0)
        direct_fill_count = int(counts.get("direct_fill_count") or 0)
        current_run_precheck_count = int(counts.get("current_run_precheck_count") or 0)
        current_run_fill_count = int(counts.get("current_run_fill_count") or 0)
        observation_run_count = int(counts.get("observation_run_count") or 0)
        open_security_count = int(counts.get("open_security_count") or 0)
        realized_allocation_count = int(pnl.get("realized_allocation_count") or 0)
        realized_pnl = Decimal(str(pnl.get("realized_pnl") or 0))
        status = (
            "realized_observation"
            if realized_allocation_count > 0
            else "open_observation"
            if open_security_count or direct_fill_count
            else "no_manual_evidence"
        )
        return {
            "status": status,
            "precheck_count": precheck_count,
            "direct_fill_count": direct_fill_count,
            "current_run_precheck_count": current_run_precheck_count,
            "current_run_fill_count": current_run_fill_count,
            "observation_run_count": observation_run_count,
            "open_security_count": open_security_count,
            "realized_allocation_count": realized_allocation_count,
            "open_cost_cny": pnl.get("open_cost") or Decimal("0"),
            "open_market_value_cny": pnl.get("open_market_value") or Decimal("0"),
            "unrealized_pnl_cny": pnl.get("unrealized_pnl") or Decimal("0"),
            "realized_pnl_cny": realized_pnl,
            "profitability_required_for_manual_release": False,
            "automatic_execution_allowed": False,
            "boundary": (
                "只统计带有行业龙头观察批次血缘的人工成交；充值取现不计入收益，"
                "系统不创建、路由或提交订单。"
            ),
        }

    def run(self, *, requested_by: str = "manual_harness") -> dict[str, Any]:
        snapshot = ResearchSnapshotService(store=self.store).current()
        as_of_date = snapshot.get("as_of_date")
        if not isinstance(as_of_date, date):
            raise IndustryLeaderObservationError("统一研究快照尚无可用截止日")
        run_id = uuid4()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                signal_row = connection.execute(
                    """
                    select max(signal_available_date) as signal_available_date
                    from daily_factor_snapshot
                    where trade_date=%s and quality_status='valid'
                    """,
                    (as_of_date,),
                ).fetchone()
                signal_available_date = (
                    signal_row["signal_available_date"] if signal_row else None
                )
                if not isinstance(signal_available_date, date):
                    raise IndustryLeaderObservationError("研究截止日缺少可用因子快照")
                connection.execute(
                    """
                    insert into industry_leader_observation_run(
                        id, observation_version, as_of_date,
                        signal_available_date, status, requested_by
                    ) values (%s, %s, %s, %s, 'running', %s)
                    """,
                    (
                        run_id,
                        OBSERVATION_VERSION,
                        as_of_date,
                        signal_available_date,
                        requested_by,
                    ),
                )
                connection.commit()

                universe_count = self._universe_count(connection, as_of_date)
                inserted = self._materialize(connection, run_id, as_of_date)
                stats = connection.execute(
                    """
                    select count(*)::integer as scored_count,
                           count(distinct industry_l1_code)::integer as industry_count,
                           count(*) filter (where selected_for_observation)::integer
                               as selected_count,
                           min(report_known_at) as earliest_report_known_at,
                           max(report_known_at) as latest_report_known_at
                    from industry_leader_observation_result where run_id=%s
                    """,
                    (run_id,),
                ).fetchone()
                if not stats:
                    raise IndustryLeaderObservationError("行业观察池汇总记录缺失")
                scored_count = int(stats["scored_count"] or 0)
                if inserted != scored_count:
                    raise IndustryLeaderObservationError("行业观察池写入计数不一致")
                industry_count = int(stats["industry_count"] or 0)
                coverage = (
                    Decimal(scored_count) / Decimal(universe_count)
                    if universe_count
                    else Decimal("0")
                )
                readiness = (
                    "research_only"
                    if coverage >= MINIMUM_COVERAGE
                    and industry_count >= MINIMUM_INDUSTRIES
                    else "not_ready"
                )
                summary = {
                    "observation_version": OBSERVATION_VERSION,
                    "as_of_date": as_of_date.isoformat(),
                    "signal_available_date": signal_available_date.isoformat(),
                    "universe_count": universe_count,
                    "scored_count": scored_count,
                    "industry_count": industry_count,
                    "selected_count": int(stats["selected_count"] or 0),
                    "coverage_ratio": str(coverage.quantize(Decimal("0.00000001"))),
                    "readiness_status": readiness,
                    "weights": {"scale": 35, "profitability": 35, "liquidity": 30},
                    "selected_per_industry": SELECTED_PER_INDUSTRY,
                    "profitability_definition": "公告日PIT最近一期ROE，行业内百分位",
                    "scale_definition": "研究截止日总市值，行业内百分位",
                    "liquidity_definition": "截至研究截止日最近20个交易日平均成交额，行业内百分位",
                    "ranking_affected": False,
                    "automatic_execution_allowed": False,
                    "boundary": (
                        "行业龙头观察池只按SW2021历史有效成员做行业内比较。"
                        "它不改变通用候选池、20日LightGBM主排序或其他模板；"
                        "只开放人工实操观察与核验，不生成、路由或提交交易指令。"
                    ),
                }
                fingerprint = hashlib.sha256(
                    json.dumps(summary, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    update industry_leader_observation_run
                    set status='succeeded', universe_count=%s, scored_count=%s,
                        industry_count=%s, coverage_ratio=%s,
                        readiness_status=%s, summary=%s,
                        evidence_fingerprint=%s,
                        completed_at=clock_timestamp(), ranking_affected=false,
                        automatic_execution_allowed=false
                    where id=%s
                    """,
                    (
                        universe_count,
                        scored_count,
                        industry_count,
                        coverage,
                        readiness,
                        Jsonb(summary),
                        fingerprint,
                        run_id,
                    ),
                )
                connection.commit()
                return {**summary, "id": str(run_id), "evidence_fingerprint": fingerprint}
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    @staticmethod
    def _universe_count(connection: Any, as_of_date: date) -> int:
        row = connection.execute(
            """
            with recent_dates as (
                select cal_date from trade_calendar
                where exchange='SSE' and is_open=true and cal_date<=%s
                order by cal_date desc limit 20
            ), liquidity as (
                select bar.ts_code, avg(bar.amount) as average_amount_20
                from daily_bar bar join recent_dates on recent_dates.cal_date=bar.trade_date
                where bar.quality_status='valid' and bar.amount>0
                group by bar.ts_code having count(*)=20
            )
            select count(*)::integer as count
            from daily_factor_snapshot factor
            join security_master security on security.ts_code=factor.ts_code
            join daily_basic_metric metric
              on metric.ts_code=factor.ts_code and metric.trade_date=factor.trade_date
            join liquidity on liquidity.ts_code=factor.ts_code
            join lateral (
                select count(*)::integer as membership_count
                from security_industry_membership membership
                where membership.classification_source='SW2021'
                  and membership.ts_code=factor.ts_code
                  and membership.valid_from<=factor.trade_date
                  and (membership.valid_to_exclusive is null
                       or factor.trade_date<membership.valid_to_exclusive)
            ) industry on true
            where factor.trade_date=%s and factor.quality_status='valid'
              and factor.observed_tradeable=true
              and security.exchange in ('SSE', 'SZSE')
              and metric.total_market_value>0
              and liquidity.average_amount_20>0
              and industry.membership_count=1
            """,
            (as_of_date, as_of_date),
        ).fetchone()
        return int(row["count"] or 0)

    @staticmethod
    def _materialize(connection: Any, run_id: Any, as_of_date: date) -> int:
        cursor = connection.execute(
            """
            insert into industry_leader_observation_result(
                run_id, ts_code, industry_l1_code, industry_l1_name,
                industry_member_count, industry_rank, scale_percentile,
                profitability_percentile, liquidity_percentile,
                composite_score, total_market_value, roe, average_amount_20,
                report_period, report_known_at, report_source_batch_id,
                selected_for_observation
            )
            with recent_dates as (
                select cal_date from trade_calendar
                where exchange='SSE' and is_open=true and cal_date<=%s
                order by cal_date desc limit 20
            ), liquidity as (
                select bar.ts_code, avg(bar.amount) as average_amount_20
                from daily_bar bar join recent_dates on recent_dates.cal_date=bar.trade_date
                where bar.quality_status='valid' and bar.amount>0
                group by bar.ts_code having count(*)=20
            ), source as materialized (
                select factor.ts_code, membership.l1_code, membership.l1_name,
                       metric.total_market_value, liquidity.average_amount_20,
                       financial.roe, financial.report_period,
                       financial.known_at, financial.source_batch_id
                from daily_factor_snapshot factor
                join security_master security on security.ts_code=factor.ts_code
                join daily_basic_metric metric
                  on metric.ts_code=factor.ts_code and metric.trade_date=factor.trade_date
                join liquidity on liquidity.ts_code=factor.ts_code
                join lateral (
                    select min(member.l1_code) as l1_code,
                           min(member.l1_name) as l1_name,
                           count(*)::integer as membership_count
                    from security_industry_membership member
                    where member.classification_source='SW2021'
                      and member.ts_code=factor.ts_code
                      and member.valid_from<=factor.trade_date
                      and (member.valid_to_exclusive is null
                           or factor.trade_date<member.valid_to_exclusive)
                ) membership on membership.membership_count=1
                join lateral (
                    select report.roe, report.report_period, report.known_at,
                           report.source_batch_id
                    from financial_report_metric report
                    where report.ts_code=factor.ts_code
                      and report.report_period<=factor.trade_date
                      and report.known_at<=factor.trade_date
                      and report.quality_status in ('valid', 'partial')
                      and report.roe is not null
                      and report.source_batch_id is not null
                    order by report.report_period desc, report.known_at desc,
                             report.updated_at desc
                    limit 1
                ) financial on true
                where factor.trade_date=%s and factor.quality_status='valid'
                  and factor.observed_tradeable=true
                  and security.exchange in ('SSE', 'SZSE')
                  and metric.total_market_value>0
                  and liquidity.average_amount_20>0
            ), scored as materialized (
                select source.*,
                       count(*) over (partition by l1_code)::integer as member_count,
                       percent_rank() over (
                           partition by l1_code order by total_market_value
                       )*100 as scale_percentile,
                       percent_rank() over (
                           partition by l1_code order by roe
                       )*100 as profitability_percentile,
                       percent_rank() over (
                           partition by l1_code order by average_amount_20
                       )*100 as liquidity_percentile
                from source
            ), ranked as (
                select scored.*,
                       0.35*scale_percentile
                       +0.35*profitability_percentile
                       +0.30*liquidity_percentile as composite_score,
                       row_number() over (
                           partition by l1_code
                           order by (
                               0.35*scale_percentile
                               +0.35*profitability_percentile
                               +0.30*liquidity_percentile
                           ) desc, ts_code
                       )::integer as industry_rank
                from scored
            )
            select %s, ts_code, l1_code, l1_name, member_count, industry_rank,
                   scale_percentile, profitability_percentile,
                   liquidity_percentile, composite_score, total_market_value,
                   roe, average_amount_20, report_period, known_at,
                   source_batch_id, industry_rank<=%s
            from ranked
            """,
            (as_of_date, as_of_date, run_id, SELECTED_PER_INDUSTRY),
        )
        return int(cursor.rowcount or 0)

    def _mark_failed(self, run_id: Any, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update industry_leader_observation_run
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], run_id),
                )
                connection.commit()
        except Exception:
            return
