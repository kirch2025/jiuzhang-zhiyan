from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .research_snapshot_service import ResearchSnapshotService

OBSERVATION_VERSION = "jz-industry-leader-pit-v1.2-top10-weekly"
MINIMUM_COVERAGE = Decimal("0.80")
MINIMUM_INDUSTRIES = 20
SELECTED_PER_INDUSTRY = 10


class IndustryLeaderObservationError(RuntimeError):
    """Raised when the point-in-time industry observation cannot be built."""


class IndustryLeaderObservationService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def latest(
        self,
        *,
        as_of_date: date | None = None,
        lifecycle_status: str | None = None,
    ) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            parameters: list[Any] = []
            predicates: list[str] = []
            if as_of_date is not None:
                predicates.append("as_of_date=%s")
                parameters.append(as_of_date)
            if lifecycle_status is not None:
                predicates.append("lifecycle_status=%s")
                parameters.append(lifecycle_status)
            predicate = f"where {' and '.join(predicates)}" if predicates else ""
            row = connection.execute(
                f"""
                select * from industry_leader_observation_run
                {predicate}
                order by as_of_date desc, completed_at desc nulls last,
                         started_at desc
                limit 1
                """,
                tuple(parameters),
            ).fetchone()
            if not row:
                return None
            return self._load(connection, row)

    def latest_active(self) -> dict[str, Any] | None:
        return self.latest(lifecycle_status="active")

    def latest_draft_current_week(self) -> dict[str, Any] | None:
        _, signal_available_date = self._current_target_dates()
        if signal_available_date is None:
            return None
        with open_database(self.store) as connection:
            apply_migrations(connection)
            week_start = self._week_start(signal_available_date)
            row = connection.execute(
                """
                select * from industry_leader_observation_run
                where lifecycle_status='draft' and status='succeeded'
                  and effective_week_start=%s
                order by completed_at desc nulls last, started_at desc
                limit 1
                """,
                (week_start,),
            ).fetchone()
            return self._load(connection, row) if row else None

    @classmethod
    def _load(cls, connection: Any, row: Any) -> dict[str, Any]:
        leader_rows = connection.execute(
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
        leaders = [dict(item) for item in leader_rows]
        # 龙虎榜与券商月度推荐仅作为时点证据展示，不参与行业龙头排名、
        # 名单成员选择或综合分计算。复用智能选股的统一证据口径，避免
        # 两个页面对“最近20个交易日”和“当月”的解释发生漂移。
        from .screener_service import ScreenerService

        ScreenerService._attach_market_evidence(
            connection,
            row["as_of_date"],
            row.get("signal_available_date"),
            leaders,
        )
        performance = cls._manual_performance(connection, row["id"])
        weekly_comparison = cls._weekly_comparison(connection, row, leaders)
        return {
            **dict(row),
            "leaders": leaders,
            "weekly_comparison": weekly_comparison,
            "manual_performance": performance,
        }

    @staticmethod
    def _weekly_comparison(
        connection: Any,
        row: Any,
        leaders: list[Any],
    ) -> dict[str, Any]:
        if row.get("lifecycle_status") != "draft":
            return {}
        active = connection.execute(
            """
            select id from industry_leader_observation_run
            where lifecycle_status='active' and status='succeeded' and id<>%s
            limit 1
            """,
            (row["id"],),
        ).fetchone()
        if active is None:
            return {
                "entered_count": len(leaders),
                "retained_count": 0,
                "exited_count": 0,
                "previous_ranks": {},
                "exited": [],
            }
        previous = connection.execute(
            """
            select result.ts_code, security.name, result.industry_l1_name,
                   result.industry_rank
            from industry_leader_observation_result result
            join security_master security on security.ts_code=result.ts_code
            where result.run_id=%s and result.selected_for_observation=true
            """,
            (active["id"],),
        ).fetchall()
        previous_by_code = {str(item["ts_code"]): dict(item) for item in previous}
        current_codes = {str(item["ts_code"]) for item in leaders}
        retained = current_codes.intersection(previous_by_code)
        exited = [
            item
            for ts_code, item in previous_by_code.items()
            if ts_code not in current_codes
        ]
        return {
            "entered_count": len(current_codes - set(previous_by_code)),
            "retained_count": len(retained),
            "exited_count": len(exited),
            "previous_ranks": {
                ts_code: int(previous_by_code[ts_code]["industry_rank"])
                for ts_code in retained
            },
            "exited": exited,
        }

    def latest_current(self) -> dict[str, Any] | None:
        """Return the explicitly activated weekly batch, never an implicit draft."""
        return self.latest_active()

    @staticmethod
    def _week_start(value: date) -> date:
        return value - timedelta(days=value.weekday())

    def _current_target_dates(self) -> tuple[date | None, date | None]:
        snapshot = ResearchSnapshotService(store=self.store).current()
        as_of_date = snapshot.get("as_of_date")
        if not isinstance(as_of_date, date):
            return None, None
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
        signal_available_date = signal_row.get("signal_available_date") if signal_row else None
        return (
            as_of_date,
            signal_available_date if isinstance(signal_available_date, date) else None,
        )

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
                effective_week_start = self._week_start(signal_available_date)
                connection.execute(
                    """
                    insert into industry_leader_observation_run(
                        id, observation_version, as_of_date,
                        signal_available_date, status, requested_by,
                        lifecycle_status, effective_week_start
                    ) values (%s, %s, %s, %s, 'running', %s, 'draft', %s)
                    """,
                    (
                        run_id,
                        OBSERVATION_VERSION,
                        as_of_date,
                        signal_available_date,
                        requested_by,
                        effective_week_start,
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
                    "effective_week_start": effective_week_start.isoformat(),
                    "membership_refresh_policy": "weekly_manual_activation",
                    "profitability_definition": "公告日PIT最近一期ROE，行业内百分位",
                    "scale_definition": "研究截止日总市值，行业内百分位",
                    "liquidity_definition": "截至研究截止日最近20个交易日平均成交额，行业内百分位",
                    "ranking_affected": False,
                    "automatic_execution_allowed": False,
                    "boundary": (
                        "行业龙头观察池只按SW2021历史有效成员做行业内比较。"
                        "它不改变通用候选池、20日LightGBM主排序或其他模板；"
                        "周度草稿必须人工确认后才替换当前观察池；"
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
                connection.execute(
                    """
                    update industry_leader_observation_run
                    set lifecycle_status='superseded', superseded_by=%s
                    where effective_week_start=%s and lifecycle_status='draft'
                      and status='succeeded' and id<>%s
                    """,
                    (run_id, effective_week_start, run_id),
                )
                connection.commit()
                return {
                    **summary,
                    "id": str(run_id),
                    "lifecycle_status": "draft",
                    "evidence_fingerprint": fingerprint,
                }
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    def ensure_weekly_draft(
        self,
        *,
        requested_by: str = "daily_workflow",
    ) -> dict[str, Any]:
        existing = self.latest_draft_current_week()
        if existing is not None:
            return existing
        active = self.latest_active()
        if active is not None:
            summary = dict(active.get("summary") or {})
            _, target_signal_date = self._current_target_dates()
            signal_week = active.get("effective_week_start")
            if (
                isinstance(target_signal_date, date)
                and isinstance(signal_week, date)
                and signal_week == self._week_start(target_signal_date)
                and int(summary.get("selected_per_industry") or 0)
                == SELECTED_PER_INDUSTRY
            ):
                return active
        self.run(requested_by=requested_by)
        draft = self.latest_draft_current_week()
        if draft is None:
            raise IndustryLeaderObservationError("周度Top10草稿生成后无法读取")
        return draft

    def activate(
        self,
        run_id: Any,
        *,
        approved_by: str,
        reason: str,
    ) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select * from industry_leader_observation_run
                where id=%s and status='succeeded'
                  and readiness_status='research_only'
                for update
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                raise IndustryLeaderObservationError("待启用的周度草稿不存在或证据未就绪")
            summary = dict(row.get("summary") or {})
            if (
                row.get("lifecycle_status") != "draft"
                or int(summary.get("selected_per_industry") or 0)
                != SELECTED_PER_INDUSTRY
            ):
                raise IndustryLeaderObservationError("仅允许启用已核验的周度Top10草稿")
            connection.execute(
                """
                update industry_leader_observation_run
                set lifecycle_status='superseded', superseded_by=%s
                where lifecycle_status='active' and id<>%s
                """,
                (run_id, run_id),
            )
            connection.execute(
                """
                update industry_leader_observation_run
                set lifecycle_status='active', activated_by=%s,
                    activated_at=clock_timestamp(), activation_reason=%s,
                    superseded_by=null
                where id=%s
                """,
                (approved_by, reason.strip(), run_id),
            )
            connection.commit()
        active = self.latest_active()
        if active is None or str(active.get("id")) != str(run_id):
            raise IndustryLeaderObservationError("周度Top10草稿启用后状态复核失败")
        return active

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
