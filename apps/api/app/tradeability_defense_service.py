from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

POLICY_VERSION = "jz-tradeability-defense-v1.0.0"
RESULT_BOUNDARY = (
    "主动防御层使用日级历史时点证据识别研究候选池风险，不代表盘口可成交。"
    "卖出仍须结合持仓取得日期执行T+1校验；盘口深度、封板时间和限售解禁"
    "在数据契约验收前保持锁定。"
)

REASON_LABELS: dict[str, tuple[str, str, bool]] = {
    "not_listed": ("当日未上市或已退市", "market", True),
    "listing_stage_first_5": ("上市前5个交易日特殊阶段", "research", True),
    "listing_stage_first_20": ("上市前20个交易日观察阶段", "research", True),
    "st_status_unknown": ("ST状态未知", "data", True),
    "st_risk_warning": ("ST或风险警示", "research", True),
    "suspended": ("当日停牌", "market", True),
    "daily_bar_missing": ("当日行情缺失", "data", True),
    "no_positive_volume": ("当日无正成交量", "liquidity", True),
    "price_limit_unknown": ("涨跌停价格未知", "data", True),
    "buy_blocked_open_up_limit": ("开盘触及涨停，买入受阻", "execution", True),
    "sell_blocked_open_down_limit": ("开盘触及跌停，卖出受阻", "execution", True),
}


class TradeabilityDefenseError(RuntimeError):
    """Raised when active defense evidence cannot be assembled."""


class TradeabilityDefenseService:
    def __init__(self, *, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def snapshot(
        self,
        *,
        trade_date: date | None,
        lookback_days: int,
        minimum_average_amount_cny: Decimal,
        minimum_average_turnover_rate: Decimal | None,
        blocked_only: bool,
        limit: int,
    ) -> dict[str, Any]:
        required_observations = max(5, round(lookback_days * 0.8))
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = connection.execute(
                """
                select id, engine_version, requested_start, requested_end
                from tradeability_calculation_run
                where status='succeeded'
                order by completed_at desc nulls last, started_at desc
                limit 1
                """
            ).fetchone()
            if run is None:
                raise TradeabilityDefenseError("没有成功的可交易性计算运行")
            effective_date = trade_date or run["requested_end"]
            if effective_date < run["requested_start"] or effective_date > run["requested_end"]:
                raise TradeabilityDefenseError("查询日期不在最新成功运行覆盖区间内")

            date_bounds = connection.execute(
                """
                select min(cal_date) as start_date, max(cal_date) as end_date
                from (
                    select cal_date
                    from trade_calendar
                    where exchange='SSE' and is_open=true and cal_date<=%s
                    order by cal_date desc
                    limit %s
                ) selected
                """,
                (effective_date, lookback_days),
            ).fetchone()
            if date_bounds is None or date_bounds["start_date"] is None:
                raise TradeabilityDefenseError("流动性观察窗口没有开放交易日")

            rows = connection.execute(
                """
                with selected_dates as (
                    select cal_date
                    from trade_calendar
                    where exchange='SSE' and is_open=true and cal_date<=%s
                    order by cal_date desc
                    limit %s
                ),
                liquidity as (
                    select
                        bar.ts_code,
                        count(*) filter (
                            where bar.quality_status='valid'
                              and bar.amount is not null
                        )::integer as observation_count,
                        avg(bar.amount) filter (
                            where bar.quality_status='valid'
                              and bar.amount is not null
                        ) as average_amount_cny,
                        avg(metric.turnover_rate) filter (
                            where metric.quality_status='valid'
                              and metric.turnover_rate is not null
                        ) as average_turnover_rate
                    from daily_bar bar
                    join selected_dates dates on dates.cal_date=bar.trade_date
                    left join daily_basic_metric metric
                      on metric.ts_code=bar.ts_code
                     and metric.trade_date=bar.trade_date
                    group by bar.ts_code
                )
                select
                    snapshot.ts_code,
                    master.name as current_name,
                    master.industry,
                    snapshot.exchange,
                    snapshot.trade_date,
                    snapshot.listing_stage,
                    snapshot.can_buy_at_open,
                    snapshot.can_sell_at_open,
                    snapshot.eligible_for_research,
                    snapshot.restriction_reasons,
                    coalesce(liquidity.observation_count, 0) as liquidity_observations,
                    liquidity.average_amount_cny,
                    liquidity.average_turnover_rate,
                    case
                        when bar.ts_code is null or limits.ts_code is null then false
                        else abs(bar.open-limits.up_limit)<=0.0001
                         and abs(bar.high-limits.up_limit)<=0.0001
                         and abs(bar.low-limits.up_limit)<=0.0001
                         and abs(bar.close-limits.up_limit)<=0.0001
                    end as one_word_up_limit,
                    case
                        when bar.ts_code is null or limits.ts_code is null then false
                        else abs(bar.open-limits.down_limit)<=0.0001
                         and abs(bar.high-limits.down_limit)<=0.0001
                         and abs(bar.low-limits.down_limit)<=0.0001
                         and abs(bar.close-limits.down_limit)<=0.0001
                    end as one_word_down_limit
                from daily_tradeability_snapshot snapshot
                join security_master master on master.ts_code=snapshot.ts_code
                left join liquidity on liquidity.ts_code=snapshot.ts_code
                left join daily_bar bar
                  on bar.ts_code=snapshot.ts_code
                 and bar.trade_date=snapshot.trade_date
                left join daily_price_limit limits
                  on limits.ts_code=snapshot.ts_code
                 and limits.trade_date=snapshot.trade_date
                where snapshot.calculation_run_id=%s
                  and snapshot.trade_date=%s
                order by snapshot.ts_code
                """,
                (effective_date, lookback_days, run["id"], effective_date),
            ).fetchall()
            if not rows:
                raise TradeabilityDefenseError("目标交易日没有可交易性快照")

            trend_rows = connection.execute(
                """
                with selected_dates as (
                    select cal_date
                    from trade_calendar
                    where exchange='SSE'
                      and is_open=true
                      and cal_date<=%s
                    order by cal_date desc
                    limit 30
                ),
                authoritative_run as (
                    select
                        dates.cal_date as trade_date,
                        calculation.id as calculation_run_id
                    from selected_dates dates
                    cross join lateral (
                        select candidate.id
                        from tradeability_calculation_run candidate
                        where candidate.status='succeeded'
                          and candidate.engine_version=%s
                          and dates.cal_date between
                              candidate.requested_start and candidate.requested_end
                          and exists (
                              select 1
                              from daily_tradeability_snapshot evidence
                              where evidence.calculation_run_id=candidate.id
                                and evidence.trade_date=dates.cal_date
                          )
                        order by
                            candidate.completed_at desc nulls last,
                            candidate.started_at desc
                        limit 1
                    ) calculation
                ),
                daily as (
                    select
                        authority.trade_date,
                        count(*)::integer as total_count,
                        count(*) filter (
                            where snapshot.eligible_for_research
                        )::integer as research_eligible_count,
                        count(*) filter (
                            where snapshot.can_buy_at_open
                        )::integer as buy_open_allowed_count,
                        count(*) filter (
                            where snapshot.can_sell_at_open
                        )::integer as sell_open_allowed_count
                    from authoritative_run authority
                    join daily_tradeability_snapshot snapshot
                      on snapshot.calculation_run_id=authority.calculation_run_id
                     and snapshot.trade_date=authority.trade_date
                    group by authority.trade_date
                )
                select * from daily order by trade_date
                """,
                (
                    effective_date,
                    run["engine_version"],
                ),
            ).fetchall()

        items = [
            self._item(
                dict(row),
                required_observations=required_observations,
                minimum_average_amount_cny=minimum_average_amount_cny,
                minimum_average_turnover_rate=minimum_average_turnover_rate,
            )
            for row in rows
        ]
        displayed = [item for item in items if not item["defense_buy_allowed"]]
        if not blocked_only:
            displayed = items
        severity_order = {"critical": 0, "warning": 1, "clear": 2}
        displayed.sort(key=lambda item: (severity_order[item["severity"]], item["ts_code"]))
        trend = self._trend([dict(row) for row in trend_rows])
        liquidity_known = sum(
            item["liquidity_observations"] >= required_observations for item in items
        )
        return {
            "calculation_run_id": run["id"],
            "engine_version": run["engine_version"],
            "policy_version": POLICY_VERSION,
            "trade_date": effective_date,
            "liquidity_start_date": date_bounds["start_date"],
            "liquidity_end_date": date_bounds["end_date"],
            "lookback_days": lookback_days,
            "required_observations": required_observations,
            "minimum_average_amount_cny": minimum_average_amount_cny,
            "minimum_average_turnover_rate": minimum_average_turnover_rate,
            "total_count": len(items),
            "research_eligible_count": sum(bool(item["eligible_for_research"]) for item in items),
            "defense_eligible_count": sum(bool(item["defense_buy_allowed"]) for item in items),
            "liquidity_known_count": liquidity_known,
            "liquidity_pass_count": sum(bool(item["liquidity_passed"]) for item in items),
            "one_word_up_limit_count": sum(bool(item["one_word_up_limit"]) for item in items),
            "one_word_down_limit_count": sum(bool(item["one_word_down_limit"]) for item in items),
            "new_listing_stage_count": sum(item["listing_stage"] != "seasoned" for item in items),
            "trend": trend,
            "capabilities": self._capabilities(),
            "items": displayed[:limit],
            "blocked_only": blocked_only,
            "result_boundary": RESULT_BOUNDARY,
        }

    @staticmethod
    def _item(
        row: dict[str, Any],
        *,
        required_observations: int,
        minimum_average_amount_cny: Decimal,
        minimum_average_turnover_rate: Decimal | None,
    ) -> dict[str, Any]:
        observations = int(row["liquidity_observations"] or 0)
        average_amount = row["average_amount_cny"]
        average_turnover = row["average_turnover_rate"]
        liquidity_passed = bool(
            observations >= required_observations
            and average_amount is not None
            and average_amount >= minimum_average_amount_cny
            and (
                minimum_average_turnover_rate is None
                or (
                    average_turnover is not None
                    and average_turnover >= minimum_average_turnover_rate
                )
            )
        )
        reasons: list[dict[str, Any]] = []
        for raw_code in list(row["restriction_reasons"] or []):
            code = str(raw_code)
            label, layer, blocking = REASON_LABELS.get(code, (code, "data", True))
            reasons.append(
                {
                    "code": code,
                    "label": label,
                    "layer": layer,
                    "blocking": blocking,
                    "evidence": f"daily_tradeability_snapshot · {row['trade_date']}",
                }
            )
        if observations < required_observations:
            reasons.append(
                {
                    "code": "liquidity_history_incomplete",
                    "label": "滚动流动性观察不足",
                    "layer": "data",
                    "blocking": True,
                    "evidence": f"有效{observations}日，门槛{required_observations}日",
                }
            )
        elif average_amount is None or average_amount < minimum_average_amount_cny:
            reasons.append(
                {
                    "code": "average_amount_below_threshold",
                    "label": "滚动平均成交额低于策略阈值",
                    "layer": "liquidity",
                    "blocking": True,
                    "evidence": (
                        f"均值{average_amount or Decimal('0')}元，"
                        f"阈值{minimum_average_amount_cny}元"
                    ),
                }
            )
        if (
            observations >= required_observations
            and minimum_average_turnover_rate is not None
            and (average_turnover is None or average_turnover < minimum_average_turnover_rate)
        ):
            reasons.append(
                {
                    "code": "average_turnover_below_threshold",
                    "label": "滚动平均换手率低于策略阈值",
                    "layer": "liquidity",
                    "blocking": True,
                    "evidence": (
                        f"均值{average_turnover or Decimal('0')}%，"
                        f"阈值{minimum_average_turnover_rate}%"
                    ),
                }
            )
        if row["one_word_up_limit"]:
            reasons.append(
                {
                    "code": "one_word_up_limit",
                    "label": "日线确认全天一字涨停",
                    "layer": "execution",
                    "blocking": True,
                    "evidence": "开高低收均等于供应商涨停价",
                }
            )
        if row["one_word_down_limit"]:
            reasons.append(
                {
                    "code": "one_word_down_limit",
                    "label": "日线确认全天一字跌停",
                    "layer": "execution",
                    "blocking": True,
                    "evidence": "开高低收均等于供应商跌停价",
                }
            )
        defense_allowed = bool(
            row["eligible_for_research"]
            and row["can_buy_at_open"]
            and liquidity_passed
            and not row["one_word_up_limit"]
            and not row["one_word_down_limit"]
        )
        critical = bool(
            not row["can_buy_at_open"]
            or not row["can_sell_at_open"]
            or row["one_word_up_limit"]
            or row["one_word_down_limit"]
        )
        return {
            "ts_code": row["ts_code"],
            "current_name": row["current_name"],
            "industry": row["industry"],
            "exchange": row["exchange"],
            "trade_date": row["trade_date"],
            "listing_stage": row["listing_stage"],
            "can_buy_at_open": row["can_buy_at_open"],
            "can_sell_at_open": row["can_sell_at_open"],
            "eligible_for_research": row["eligible_for_research"],
            "defense_buy_allowed": defense_allowed,
            "liquidity_observations": observations,
            "average_amount_cny": average_amount,
            "average_turnover_rate": average_turnover,
            "liquidity_passed": liquidity_passed,
            "one_word_up_limit": row["one_word_up_limit"],
            "one_word_down_limit": row["one_word_down_limit"],
            "severity": "critical" if critical else "warning" if reasons else "clear",
            "reason_chain": reasons,
        }

    @staticmethod
    def _trend(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        previous: int | None = None
        for row in rows:
            eligible = int(row["research_eligible_count"])
            total = int(row["total_count"])
            abrupt_drop = bool(previous and eligible < previous * 0.7)
            result.append(
                {
                    **row,
                    "coverage_ratio": eligible / total if total else 0.0,
                    "abrupt_drop": abrupt_drop,
                }
            )
            previous = eligible
        return result

    @staticmethod
    def _capabilities() -> list[dict[str, str]]:
        return [
            {
                "capability_code": "rolling_liquidity",
                "name": "滚动成交额与换手率",
                "status": "available",
                "evidence": "PostgreSQL治理后的日线成交额 + 每日指标",
                "boundary": "阈值由研究员配置，不代表任意资金规模都可成交。",
            },
            {
                "capability_code": "one_word_limit",
                "name": "一字涨跌停识别",
                "status": "available",
                "evidence": "日线OHLC + 供应商逐日上下限",
                "boundary": "只能确认全天一字板，不能给出盘中封板时刻。",
            },
            {
                "capability_code": "limit_timestamp",
                "name": "触板与封板时间戳",
                "status": "locked",
                "evidence": "尚无合格分钟或逐笔时点数据",
                "boundary": "禁止从日线推算早盘封板或尾盘触板。",
            },
            {
                "capability_code": "order_book_depth",
                "name": "买卖一档与盘口深度",
                "status": "locked",
                "evidence": "尚无Level-2盘口快照",
                "boundary": "未绑定委托数量前也不能声称盘口足以成交。",
            },
            {
                "capability_code": "restricted_share_release",
                "name": "限售股解禁时点",
                "status": "locked",
                "evidence": "公告与股本变动历史时点契约未验收",
                "boundary": "新股交易阶段与限售股解禁是不同规则，禁止混用。",
            },
        ]
