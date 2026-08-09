from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

from .market_dragon_tiger_analytics import build_market_dragon_tiger_analytics
from .schemas import MarketDragonTigerState

ANALYSIS_WINDOW = 20
CLASSIFICATION_SOURCE = "SW2021"
UNCLASSIFIED_INDUSTRY = "行业待核验"
ZERO = Decimal("0")


class MarketDragonTigerError(RuntimeError):
    pass


def _freshness_state(
    *,
    latest_date: date,
    market_latest_date: date | None,
    active_count: int,
    batch_rows: list[dict[str, Any]],
) -> tuple[str, str]:
    if market_latest_date is None or latest_date >= market_latest_date:
        return "updated", "龙虎榜与行情日期已对齐"
    if active_count:
        return "syncing", f"正在同步{market_latest_date}龙虎榜与席位数据"
    if not batch_rows:
        return "not_synced", f"{market_latest_date}盘后龙虎榜尚未触发同步"
    errors = " ".join(str(row.get("error_message") or "") for row in batch_rows)
    if "返回空数据" in errors:
        return "provider_pending", f"{market_latest_date}供应商榜单尚未发布，等待有界重试"
    if any(str(row.get("status")) == "failed" for row in batch_rows):
        return "sync_failed", f"{market_latest_date}龙虎榜同步失败，需要查看批次证据"
    return "sync_failed", f"{market_latest_date}批次已完成，但未形成完整有效龙虎榜证据"


def _decimal(value: Any) -> Decimal:
    return ZERO if value is None else Decimal(value)


def _uuid_values(values: Any) -> set[UUID]:
    return {UUID(str(value)) for value in values or []}


def load_market_dragon_tiger(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    window: int,
    as_of: date | None = None,
    industry: str | None = None,
    ts_code: str | None = None,
) -> MarketDragonTigerState:
    if window not in (1, 5, 20):
        raise MarketDragonTigerError("龙虎榜窗口仅支持1、5或20个交易日")

    latest_row = connection.execute(
        """
        select max(trade_date) as trade_date
        from security_dragon_tiger_daily
        where quality_status='valid' and (%s::date is null or trade_date<=%s)
        """,
        (as_of, as_of),
    ).fetchone()
    latest_date = latest_row["trade_date"] if latest_row else None
    if latest_date is None:
        raise MarketDragonTigerError("当前尚无通过质量门禁的龙虎榜数据")

    date_rows = connection.execute(
        """
        select distinct trade_date
        from security_dragon_tiger_daily
        where quality_status='valid' and trade_date<=%s
        order by trade_date desc
        limit %s
        """,
        (latest_date, ANALYSIS_WINDOW),
    ).fetchall()
    analysis_trade_dates = [row["trade_date"] for row in date_rows]
    trade_dates = analysis_trade_dates[:window]
    if not trade_dates:
        raise MarketDragonTigerError("所选窗口内没有龙虎榜数据")

    daily_rows = connection.execute(
        """
        with daily as (
            select d.ts_code, d.trade_date,
                   coalesce(max(d.name), max(m.name), d.ts_code) as name,
                   case when count(distinct d.close)<=1 then max(d.close) end as close,
                   case when count(distinct d.pct_change)<=1
                       then max(d.pct_change) end as pct_change,
                   case when count(distinct d.turnover_rate)<=1
                       then max(d.turnover_rate) end as turnover_rate,
                   case when count(distinct d.amount)<=1 then max(d.amount) end as amount,
                   case when count(distinct d.l_sell)<=1 then max(d.l_sell) end as l_sell,
                   case when count(distinct d.l_buy)<=1 then max(d.l_buy) end as l_buy,
                   case when count(distinct d.net_amount)<=1
                       then max(d.net_amount) end as net_amount,
                   case when count(distinct d.net_rate)<=1
                       then max(d.net_rate) end as net_rate,
                   array_agg(distinct d.reason order by d.reason) as reasons,
                   count(distinct d.reason)::integer as reason_count,
                   array_agg(distinct d.source order by d.source) as sources,
                   array_agg(distinct d.source_batch_id) as source_batch_ids,
                   (
                       count(distinct d.close)>1
                       or count(distinct d.pct_change)>1
                       or count(distinct d.amount)>1
                       or count(distinct d.l_sell)>1
                       or count(distinct d.l_buy)>1
                       or count(distinct d.net_amount)>1
                   ) as daily_value_conflict
            from security_dragon_tiger_daily d
            left join security_master m on m.ts_code=d.ts_code
            where d.quality_status='valid' and d.trade_date=any(%s)
            group by d.ts_code, d.trade_date
        )
        select daily.*,
               case when industry.membership_count=1 then industry.l1_code end
                   as industry_code,
               case when industry.membership_count=1 then industry.l1_name end
                   as industry_name,
               coalesce(industry.membership_count, 0)::integer as membership_count,
               coalesce(industry.source_batch_ids, array[]::uuid[])
                   as industry_source_batch_ids
        from daily
        left join lateral (
            select count(distinct membership.l1_code)::integer as membership_count,
                   min(membership.l1_code) as l1_code,
                   min(membership.l1_name) as l1_name,
                   array_agg(distinct membership.source_batch_id)
                       as source_batch_ids
            from security_industry_membership membership
            where membership.classification_source=%s
              and membership.ts_code=daily.ts_code
              and membership.valid_from<=daily.trade_date
              and (
                  membership.valid_to_exclusive is null
                  or daily.trade_date<membership.valid_to_exclusive
              )
        ) industry on true
        order by daily.trade_date desc, abs(daily.net_amount) desc nulls last,
                 daily.ts_code
        """,
        (analysis_trade_dates, CLASSIFICATION_SOURCE),
    ).fetchall()

    seat_summary_rows = connection.execute(
        """
        with deduplicated as (
            select ts_code, trade_date, side,
                   regexp_replace(btrim(exalter), '\\s+', '', 'g') as seat_key,
                   case when count(distinct net_buy)<=1 then max(net_buy) end
                       as net_buy,
                   count(distinct net_buy)>1 as seat_value_conflict
            from security_dragon_tiger_seat
            where quality_status='valid' and trade_date=any(%s)
            group by ts_code, trade_date, side,
                     regexp_replace(btrim(exalter), '\\s+', '', 'g')
        ), summary as (
        select ts_code, trade_date, count(*)::integer as seat_count,
               count(*) filter (where seat_key='机构专用')::integer
                   as institutional_seat_count,
               coalesce(sum(net_buy) filter (where seat_key='机构专用'), 0)
                   as institutional_net_amount,
               count(*) filter (where seat_value_conflict)::integer
                   as seat_value_conflict_count
        from deduplicated
        group by ts_code, trade_date
        )
        select summary.*, lineage.sources, lineage.source_batch_ids
        from summary
        left join lateral (
            select array_agg(distinct source order by source) as sources,
                   array_agg(distinct source_batch_id) as source_batch_ids
            from security_dragon_tiger_seat raw
            where raw.quality_status='valid'
              and raw.ts_code=summary.ts_code
              and raw.trade_date=summary.trade_date
        ) lineage on true
        """,
        (analysis_trade_dates,),
    ).fetchall()
    seat_summaries = {
        (row["ts_code"], row["trade_date"]): row for row in seat_summary_rows
    }

    all_batch_ids: set[UUID] = set()
    all_sources: set[str] = set()
    enriched: list[dict[str, Any]] = []
    for row in daily_rows:
        seat = seat_summaries.get((row["ts_code"], row["trade_date"]), {})
        industry_name = row.get("industry_name") or UNCLASSIFIED_INDUSTRY
        daily_batch_ids = _uuid_values(row.get("source_batch_ids"))
        industry_batch_ids = _uuid_values(row.get("industry_source_batch_ids"))
        seat_batch_ids = _uuid_values(seat.get("source_batch_ids"))
        all_batch_ids.update(daily_batch_ids | industry_batch_ids | seat_batch_ids)
        all_sources.update(str(source) for source in row.get("sources") or [])
        all_sources.update(str(source) for source in seat.get("sources") or [])
        enriched.append(
            {
                **row,
                "industry_name": industry_name,
                "seat_count": int(seat.get("seat_count") or 0),
                "institutional_seat_count": int(
                    seat.get("institutional_seat_count") or 0
                ),
                "institutional_net_amount": _decimal(
                    seat.get("institutional_net_amount")
                ),
                "seat_value_conflict_count": int(
                    seat.get("seat_value_conflict_count") or 0
                ),
                "source_batch_ids": sorted(daily_batch_ids, key=str),
            }
        )

    visible_dates = set(trade_dates)
    visible_rows = [row for row in enriched if row["trade_date"] in visible_dates]
    industry_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in visible_rows:
        industry_groups[row["industry_name"]].append(row)

    industry_items: list[dict[str, Any]] = []
    for industry_name, rows in industry_groups.items():
        net_amount = sum((_decimal(row.get("net_amount")) for row in rows), ZERO)
        industry_items.append(
            {
                "industry_code": rows[0].get("industry_code"),
                "industry_name": industry_name,
                "event_count": len(rows),
                "security_count": len({row["ts_code"] for row in rows}),
                "net_amount": net_amount,
                "institutional_net_amount": sum(
                    (row["institutional_net_amount"] for row in rows), ZERO
                ),
                "net_buy_count": sum(
                    1 for row in rows if _decimal(row.get("net_amount")) > ZERO
                ),
                "net_sell_count": sum(
                    1 for row in rows if _decimal(row.get("net_amount")) < ZERO
                ),
                "latest_trade_date": max(row["trade_date"] for row in rows),
            }
        )
    industry_items.sort(
        key=lambda item: (abs(item["net_amount"]), item["event_count"]), reverse=True
    )

    selected_industry = industry.strip() if industry and industry.strip() else None
    scope_rows = [
        row
        for row in visible_rows
        if selected_industry is None or row["industry_name"] == selected_industry
    ]
    scope_rows.sort(
        key=lambda row: (row["trade_date"], abs(_decimal(row.get("net_amount")))),
        reverse=True,
    )
    selected_code = ts_code.strip().upper() if ts_code and ts_code.strip() else None

    seats: list[dict[str, Any]] = []
    if selected_code:
        seats = connection.execute(
            """
            with deduplicated as (
                select trade_date, side,
                       regexp_replace(btrim(exalter), '\\s+', '', 'g') as seat_key,
                       max(exalter) as exalter,
                       case when count(distinct buy_amount)<=1
                           then max(buy_amount) end as buy_amount,
                       case when count(distinct buy_rate)<=1
                           then max(buy_rate) end as buy_rate,
                       case when count(distinct sell_amount)<=1
                           then max(sell_amount) end as sell_amount,
                       case when count(distinct sell_rate)<=1
                           then max(sell_rate) end as sell_rate,
                       case when count(distinct net_buy)<=1
                           then max(net_buy) end as net_buy,
                       string_agg(distinct reason, '；' order by reason) as reason,
                       array_to_string(array_agg(distinct source order by source), '+')
                           as source,
                       (array_agg(distinct source_batch_id))[1] as source_batch_id
                from security_dragon_tiger_seat
                where quality_status='valid' and trade_date=any(%s) and ts_code=%s
                group by trade_date, side,
                         regexp_replace(btrim(exalter), '\\s+', '', 'g')
            )
            select trade_date, exalter, side, buy_amount, buy_rate, sell_amount,
                   sell_rate, net_buy, reason, source, source_batch_id,
                   seat_key='机构专用' as is_institutional
            from deduplicated
            order by trade_date desc, side, abs(net_buy) desc nulls last, exalter
            limit 160
            """,
            (trade_dates, selected_code),
        ).fetchall()
        for row in seats:
            all_batch_ids.add(UUID(str(row["source_batch_id"])))
            all_sources.add(str(row["source"]))

    batch_completed_at = None
    if all_batch_ids:
        batch_row = connection.execute(
            """
            select max(completed_at) as completed_at
            from data_batch
            where id=any(%s)
            """,
            (list(all_batch_ids),),
        ).fetchone()
        batch_completed_at = batch_row["completed_at"] if batch_row else None

    market_date_row = connection.execute(
        """
        select max(trade_date) as trade_date
        from daily_bar
        where quality_status='valid'
        """
    ).fetchone()
    market_latest_date = market_date_row["trade_date"] if market_date_row else None
    freshness_batch_rows: list[dict[str, Any]] = []
    freshness_active_count = 0
    if market_latest_date and latest_date < market_latest_date:
        active_row = connection.execute(
            """
            select count(*) as active_count
            from sync_job
            where job_type='market_evidence_sync'
              and status in ('queued', 'running')
              and parameters->'datasets' ? 'dragon_tiger'
              and parameters->>'end_date'=%s
            """,
            (market_latest_date.isoformat(),),
        ).fetchone()
        freshness_active_count = int(active_row["active_count"] or 0) if active_row else 0
        freshness_batch_rows = list(
            connection.execute(
                """
                select dataset, status, error_message
                from data_batch
                where dataset in (
                    'security_dragon_tiger_daily',
                    'security_dragon_tiger_seat'
                )
                  and requested_start=%s and requested_end=%s
                order by started_at desc
                limit 4
                """,
                (market_latest_date, market_latest_date),
            ).fetchall()
        )
    freshness_status, freshness_message = _freshness_state(
        latest_date=latest_date,
        market_latest_date=market_latest_date,
        active_count=freshness_active_count,
        batch_rows=freshness_batch_rows,
    )
    analytics_market_date_row = connection.execute(
        """
        select max(trade_date) as trade_date
        from daily_bar
        where quality_status='valid'
          and (%s::date is null or trade_date<=%s)
        """,
        (as_of, as_of),
    ).fetchone()
    analytics_market_latest_date = (
        analytics_market_date_row["trade_date"]
        if analytics_market_date_row
        else None
    )
    analytics = build_market_dragon_tiger_analytics(
        connection,
        rows=enriched,
        trade_dates=analysis_trade_dates,
        market_latest_date=analytics_market_latest_date,
    )

    matched_count = sum(1 for row in scope_rows if row["membership_count"] == 1)
    unmatched_count = len(scope_rows) - matched_count
    coverage = (
        Decimal(matched_count) / Decimal(len(scope_rows)) if scope_rows else ZERO
    )
    warnings: list[str] = []
    if unmatched_count:
        warnings.append(
            f"{unmatched_count}个证券日未获得唯一SW2021历史行业，已归入行业待核验。"
        )
    conflict_count = sum(1 for row in scope_rows if row["daily_value_conflict"])
    if conflict_count:
        warnings.append(
            f"{conflict_count}个证券日的多原因记录存在数值冲突，页面已标记，"
            "冲突日榜数值未进入金额汇总。"
        )
    seat_conflict_count = sum(
        row["seat_value_conflict_count"] for row in scope_rows
    )
    if seat_conflict_count:
        warnings.append(
            f"{seat_conflict_count}个去重席位存在数值冲突，席位金额保持未知。"
        )
    if market_latest_date and latest_date < market_latest_date:
        warnings.append(
            f"龙虎榜截止{latest_date}，晚于该日的行情尚无对应收盘后榜单。"
        )

    event_items = [
        {
            "ts_code": row["ts_code"],
            "name": row["name"],
            "trade_date": row["trade_date"],
            "industry_code": row.get("industry_code"),
            "industry_name": row["industry_name"],
            "close": row.get("close"),
            "pct_change": row.get("pct_change"),
            "turnover_rate": row.get("turnover_rate"),
            "amount": row.get("amount"),
            "l_sell": row.get("l_sell"),
            "l_buy": row.get("l_buy"),
            "net_amount": row.get("net_amount"),
            "net_rate": row.get("net_rate"),
            "reasons": list(row.get("reasons") or []),
            "reason_count": int(row.get("reason_count") or 0),
            "seat_count": row["seat_count"],
            "institutional_net_amount": row["institutional_net_amount"],
            "daily_value_conflict": bool(row["daily_value_conflict"]),
            "source": "+".join(str(source) for source in row.get("sources") or []),
            "source_batch_ids": row["source_batch_ids"],
        }
        for row in scope_rows[:300]
    ]

    return MarketDragonTigerState.model_validate(
        {
            "as_of": latest_date,
            "start_date": min(trade_dates),
            "window": window,
            "trade_dates": trade_dates,
            "market_latest_trade_date": market_latest_date,
            "freshness_status": freshness_status,
            "freshness_message": freshness_message,
            "latest_batch_completed_at": batch_completed_at,
            "sources": sorted(all_sources),
            "source_batch_ids": sorted(all_batch_ids, key=str),
            "industry_coverage_ratio": coverage,
            "event_returned_count": min(len(scope_rows), 300),
            "events_truncated": len(scope_rows) > 300,
            "warnings": warnings,
            "selected_industry": selected_industry,
            "selected_ts_code": selected_code,
            "summary": {
                "event_count": len(scope_rows),
                "security_count": len({row["ts_code"] for row in scope_rows}),
                "industry_count": len({row["industry_name"] for row in scope_rows}),
                "net_amount": sum(
                    (_decimal(row.get("net_amount")) for row in scope_rows), ZERO
                ),
                "institutional_net_amount": sum(
                    (row["institutional_net_amount"] for row in scope_rows), ZERO
                ),
                "institutional_security_count": len(
                    {
                        row["ts_code"]
                        for row in scope_rows
                        if row["institutional_seat_count"] > 0
                    }
                ),
                "industry_matched_count": matched_count,
                "industry_unmatched_count": unmatched_count,
            },
            "industries": industry_items,
            "events": event_items,
            "seats": seats,
            "analytics": analytics,
            "evidence_boundary": (
                "仅展示收盘后发布且通过质量门禁的龙虎榜与席位记录；同一证券日的多上榜原因先合并，"
                "日榜金额不重复累计，冲突值不进入金额汇总。行业按事件日有效的SW2021历史成员关系归属；席位只用于钻取，"
                "不与日榜金额二次相加。机构专用仅按席位原文精确识别，不推断游资身份。"
            ),
        }
    )
