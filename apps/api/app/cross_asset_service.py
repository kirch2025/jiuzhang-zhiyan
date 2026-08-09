from datetime import date, timedelta
from typing import Any

import psycopg

EVIDENCE_BOUNDARY = (
    "场内基金、宏观与券商月度金股均为研究证据层：不并入A股证券母表或选股评分。"
    "宏观值缺少官方发布时间时按首次观测日生效；金股仅表示月度名单交集，不构成评级、买卖信号或收益承诺。"
    "期货、港股与海外外汇仅提供独立资产目录：连续合约、行情、复权、汇率换算、衍生品定价和交易能力均保持锁定。"
)

_HIGH_ATTENTION_MACRO_TERMS = (
    "国内生产总值",
    "国民经济运行情况",
    "居民消费价格",
    "工业生产者出厂价格",
    "采购经理指数",
)
_MEDIUM_ATTENTION_MACRO_TERMS = (
    "工业生产",
    "固定资产投资",
    "社会消费品零售",
    "房地产",
    "商品住宅销售价格",
    "能源生产",
)


def classify_macro_release_attention(title: str) -> str:
    """Return a deterministic attention tier, never a market-direction opinion."""
    normalized = title.strip()
    if any(term in normalized for term in _HIGH_ATTENTION_MACRO_TERMS):
        return "high"
    if any(term in normalized for term in _MEDIUM_ATTENTION_MACRO_TERMS):
        return "medium"
    return "routine"


def load_broker_recommendation_board(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    as_of: date,
    recommendation_month: date | None = None,
    broker: str | None = None,
    industry: str | None = None,
    query: str | None = None,
    limit: int = 24,
    offset: int = 0,
) -> dict[str, Any]:
    """Load a point-in-time visible, filterable broker gold-list board."""
    month_rows = connection.execute(
        """
        select distinct recommendation_month
        from broker_monthly_recommendation
        where quality_status='valid'
          and first_observed_on<=%s
          and recommendation_month<=date_trunc('month', %s::date)::date
        order by recommendation_month desc
        """,
        (as_of, as_of),
    ).fetchall()
    available_months = [row["recommendation_month"] for row in month_rows]
    selected_month = (
        recommendation_month.replace(day=1)
        if recommendation_month is not None
        else (available_months[0] if available_months else None)
    )
    if selected_month is None:
        return {
            "as_of": as_of,
            "selected_month": None,
            "available_months": available_months,
            "available_brokers": [],
            "available_industries": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
            "items": [],
            "evidence_boundary": EVIDENCE_BOUNDARY,
        }

    option_row = connection.execute(
        """
        select array_agg(distinct rec.broker order by rec.broker) as brokers,
               array_agg(
                   distinct coalesce(nullif(trim(master.industry), ''), '未分类')
                   order by coalesce(nullif(trim(master.industry), ''), '未分类')
               ) as industries
        from broker_monthly_recommendation rec
        left join security_master master on master.ts_code=rec.ts_code
        where rec.recommendation_month=%s
          and rec.quality_status='valid'
          and rec.first_observed_on<=%s
        """,
        (selected_month, as_of),
    ).fetchone() or {}
    normalized_query = query.strip() if query and query.strip() else None
    normalized_broker = broker.strip() if broker and broker.strip() else None
    normalized_industry = industry.strip() if industry and industry.strip() else None
    rows = connection.execute(
        """
        with visible as (
            select rec.ts_code,
                   rec.security_name,
                   rec.broker,
                   rec.first_observed_on,
                   rec.source,
                   coalesce(nullif(trim(master.industry), ''), '未分类') as industry
            from broker_monthly_recommendation rec
            left join security_master master on master.ts_code=rec.ts_code
            where rec.recommendation_month=%s
              and rec.quality_status='valid'
              and rec.first_observed_on<=%s
        ), grouped as (
            select ts_code,
                   max(security_name) as name,
                   max(industry) as industry,
                   count(distinct broker)::integer as recommendation_count,
                   array_agg(distinct broker order by broker) as brokers,
                   min(first_observed_on) as first_observed_on,
                   array_agg(distinct source order by source) as sources
            from visible
            group by ts_code
        ), filtered as (
            select *
            from grouped
            where (%s::text is null or %s = any(brokers))
              and (%s::text is null or industry=%s)
              and (
                    %s::text is null
                    or ts_code ilike '%%' || %s || '%%'
                    or name ilike '%%' || %s || '%%'
              )
        )
        select *, count(*) over()::integer as total_count
        from filtered
        order by recommendation_count desc, ts_code
        limit %s offset %s
        """,
        (
            selected_month,
            as_of,
            normalized_broker,
            normalized_broker,
            normalized_industry,
            normalized_industry,
            normalized_query,
            normalized_query,
            normalized_query,
            limit,
            offset,
        ),
    ).fetchall()
    total = int(rows[0]["total_count"]) if rows else 0
    items = [{key: value for key, value in row.items() if key != "total_count"} for row in rows]
    return {
        "as_of": as_of,
        "selected_month": selected_month,
        "available_months": available_months,
        "available_brokers": list(option_row.get("brokers") or []),
        "available_industries": list(option_row.get("industries") or []),
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": items,
        "evidence_boundary": EVIDENCE_BOUNDARY,
    }


def load_macro_calendar_cockpit(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    as_of: date,
) -> dict[str, Any]:
    window_row = connection.execute(
        """
        select max(cal_date) as window_end
        from (
            select cal_date
            from trade_calendar
            where exchange='SSE' and is_open=true and cal_date>%s
            order by cal_date
            limit 3
        ) future_open_dates
        """,
        (as_of,),
    ).fetchone()
    window_end = (window_row or {}).get("window_end")
    events: list[dict[str, Any]] = []
    if window_end is not None:
        rows = connection.execute(
            """
            select distinct on (publish_date, title, issuing_org)
                   publish_date, title, issuing_org, data_api, observed_on
            from macro_release_schedule
            where quality_status='valid' and observed_on<=%s
              and publish_date between %s and %s
            order by publish_date, title, issuing_org, observed_on desc
            """,
            (as_of, as_of, window_end),
        ).fetchall()
        events = [
            {
                **row,
                "attention_level": classify_macro_release_attention(
                    str(row["title"])
                ),
                "calendar_status": "scheduled",
            }
            for row in rows
        ]
    return {
        "as_of": as_of,
        "window_end": window_end,
        "window_status": (
            "ready" if window_end is not None else "calendar_unavailable"
        ),
        "priority_rule": "official-release-attention-v1",
        "events": events,
        "evidence_boundary": (
            "发布计划来自已验收宏观日历；计划日不等于数值已经发布。"
            "关注级别仅用于信息排序，不代表利好、利空或交易方向。"
        ),
    }


def load_cross_asset_overview(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    as_of: date,
) -> dict[str, Any]:
    fund_summary = connection.execute(
        """
        select count(*)::integer as fund_count, max(observed_on) as observed_on
        from fund_profile
        where quality_status='valid' and observed_on<=%s
        """,
        (as_of,),
    ).fetchone()
    fund_categories = connection.execute(
        """
        select coalesce(nullif(invest_type, ''), nullif(fund_type, ''), '未分类') as name,
               count(*)::integer as count
        from fund_profile
        where quality_status='valid' and observed_on<=%s
        group by 1 order by count(*) desc, 1 limit 8
        """,
        (as_of,),
    ).fetchall()
    futures_summary = connection.execute(
        """
        select count(*)::integer as contract_count, max(observed_on) as observed_on
        from futures_contract_profile
        where quality_status='valid' and observed_on<=%s
          and (list_date is null or list_date<=%s)
          and (delist_date is null or delist_date>=%s)
        """,
        (as_of, as_of, as_of),
    ).fetchone()
    futures_exchanges = connection.execute(
        """
        select exchange as name, count(*)::integer as count
        from futures_contract_profile
        where quality_status='valid' and observed_on<=%s
          and (list_date is null or list_date<=%s)
          and (delist_date is null or delist_date>=%s)
        group by exchange order by count(*) desc, exchange
        """,
        (as_of, as_of, as_of),
    ).fetchall()
    futures_near_expiry = connection.execute(
        """
        select ts_code, name, exchange, delist_date, last_delivery_date
        from futures_contract_profile
        where quality_status='valid' and observed_on<=%s
          and delist_date between %s and %s
        order by delist_date, exchange, ts_code limit 8
        """,
        (as_of, as_of, as_of + timedelta(days=90)),
    ).fetchall()
    hk_summary = connection.execute(
        """
        select count(*)::integer as security_count, max(observed_on) as observed_on
        from hk_security_profile
        where quality_status='valid' and observed_on<=%s and list_status='L'
        """,
        (as_of,),
    ).fetchone()
    hk_markets = connection.execute(
        """
        select coalesce(nullif(market, ''), '未分类') as name,
               count(*)::integer as count
        from hk_security_profile
        where quality_status='valid' and observed_on<=%s and list_status='L'
        group by 1 order by count(*) desc, 1 limit 8
        """,
        (as_of,),
    ).fetchall()
    fx_summary = connection.execute(
        """
        select count(*)::integer as instrument_count, max(observed_on) as observed_on
        from fx_instrument_profile
        where quality_status='valid' and observed_on<=%s
        """,
        (as_of,),
    ).fetchone()
    fx_classes = connection.execute(
        """
        select classification as name, count(*)::integer as count
        from fx_instrument_profile
        where quality_status='valid' and observed_on<=%s
        group by classification order by count(*) desc, classification
        """,
        (as_of,),
    ).fetchall()
    stability_rows = list(
        connection.execute(
            """
            select observed_on, status, futures_active_count, hk_listed_count,
                   fx_instrument_count, rejected_count, hard_violation_count,
                   futures_change_ratio, hk_change_ratio, fx_change_ratio,
                   issue_codes
            from cross_asset_reference_observation
            where observed_on<=%s
            order by observed_on desc limit 5
            """,
            (as_of,),
        ).fetchall()
    )
    clean_rows: list[dict[str, Any]] = []
    for row in stability_rows:
        if row["status"] != "succeeded" or int(row["hard_violation_count"] or 0):
            break
        clean_rows.append(row)
    observed_span_days = (
        (clean_rows[0]["observed_on"] - clean_rows[-1]["observed_on"]).days
        if len(clean_rows) > 1
        else 0
    )
    latest_stability = stability_rows[0] if stability_rows else None
    stability_status = (
        "blocked"
        if latest_stability
        and (
            latest_stability["status"] != "succeeded"
            or int(latest_stability["hard_violation_count"] or 0) > 0
        )
        else "ready_for_review"
        if len(clean_rows) >= 5 and observed_span_days >= 28
        else "accumulating"
    )
    indicators = connection.execute(
        """
        with visible as (
            select *, row_number() over (
                partition by series_code order by observed_on desc,
                observation_period desc
            ) as rn
            from macro_observation_vintage
            where quality_status='valid'
              and observed_on<=%s
              and coalesce(available_on, observed_on)<=%s
        )
        select series_code, series_name as name, observation_period,
               observed_on, available_on, metric_values as values,
               availability_scope
        from visible where rn=1 order by series_code
        """,
        (as_of, as_of),
    ).fetchall()
    macro_window_row = connection.execute(
        """
        select max(cal_date) as window_end
        from (
            select cal_date
            from trade_calendar
            where exchange='SSE' and is_open=true and cal_date>%s
            order by cal_date
            limit 3
        ) future_open_dates
        """,
        (as_of,),
    ).fetchone()
    macro_window_end = (macro_window_row or {}).get("window_end")
    event_rows = connection.execute(
        """
        select distinct on (publish_date, title, issuing_org)
               publish_date, title, issuing_org, data_api, observed_on
        from macro_release_schedule
        where quality_status='valid' and observed_on<=%s
          and publish_date between %s and %s
        order by publish_date, title, issuing_org, observed_on desc
        """,
        (as_of, as_of, as_of + timedelta(days=14)),
    ).fetchall()
    events = [
        {
            **row,
            "attention_level": classify_macro_release_attention(str(row["title"])),
            "calendar_status": "scheduled",
        }
        for row in event_rows
    ]
    month_row = connection.execute(
        """
        select max(recommendation_month) as recommendation_month
        from broker_monthly_recommendation
        where quality_status='valid' and first_observed_on<=%s
          and recommendation_month<=date_trunc('month', %s::date)::date
        """,
        (as_of, as_of),
    ).fetchone()
    broker_month = month_row["recommendation_month"] if month_row else None
    broker_count = 0
    broker_security_count = 0
    consensus: list[dict[str, Any]] = []
    if broker_month is not None:
        counts = connection.execute(
            """
            select count(distinct broker)::integer as broker_count,
                   count(distinct ts_code)::integer as security_count
            from broker_monthly_recommendation
            where recommendation_month=%s and quality_status='valid'
              and first_observed_on<=%s
            """,
            (broker_month, as_of),
        ).fetchone()
        counts = counts or {"broker_count": 0, "security_count": 0}
        broker_count = int(counts["broker_count"] or 0)
        broker_security_count = int(counts["security_count"] or 0)
        consensus = list(
            connection.execute(
                """
                select ts_code, max(security_name) as name,
                       count(distinct broker)::integer as recommendation_count,
                       array_agg(distinct broker order by broker) as brokers
                from broker_monthly_recommendation
                where recommendation_month=%s and quality_status='valid'
                  and first_observed_on<=%s
                group by ts_code
                order by count(distinct broker) desc, ts_code limit 12
                """,
                (broker_month, as_of),
            ).fetchall()
        )
    fund_count = int((fund_summary or {}).get("fund_count") or 0)
    futures_contract_count = int((futures_summary or {}).get("contract_count") or 0)
    hk_security_count = int((hk_summary or {}).get("security_count") or 0)
    fx_instrument_count = int((fx_summary or {}).get("instrument_count") or 0)
    ready_groups = sum((fund_count > 0, bool(indicators), broker_month is not None))
    status = "ready" if ready_groups == 3 else "partial" if ready_groups else "unavailable"
    phase2_ready_groups = sum(
        (futures_contract_count > 0, hk_security_count > 0, fx_instrument_count > 0)
    )
    phase2_status = (
        "ready"
        if phase2_ready_groups == 3
        else "partial"
        if phase2_ready_groups
        else "unavailable"
    )
    return {
        "status": status,
        "reference_phase2_status": phase2_status,
        "as_of": as_of,
        "fund_count": fund_count,
        "fund_observed_on": (fund_summary or {}).get("observed_on"),
        "fund_categories": list(fund_categories),
        "macro_indicators": list(indicators),
        "macro_events": list(events),
        "macro_cockpit_window_end": macro_window_end,
        "macro_calendar_window_status": (
            "ready" if macro_window_end is not None else "calendar_unavailable"
        ),
        "macro_priority_rule": "official-release-attention-v1",
        "broker_month": broker_month,
        "broker_count": broker_count,
        "broker_security_count": broker_security_count,
        "broker_consensus": consensus,
        "futures_contract_count": futures_contract_count,
        "futures_observed_on": (futures_summary or {}).get("observed_on"),
        "futures_exchanges": list(futures_exchanges),
        "futures_near_expiry": list(futures_near_expiry),
        "hk_security_count": hk_security_count,
        "hk_observed_on": (hk_summary or {}).get("observed_on"),
        "hk_markets": list(hk_markets),
        "fx_instrument_count": fx_instrument_count,
        "fx_observed_on": (fx_summary or {}).get("observed_on"),
        "fx_classes": list(fx_classes),
        "reference_stability": {
            "status": stability_status,
            "clean_observation_count": len(clean_rows),
            "required_observation_count": 5,
            "observed_span_days": observed_span_days,
            "required_span_days": 28,
            "next_stage_locked": True,
            "schedule": "每周最后一个开放交易日19:15，20:00最多补偿一次",
            "latest_observation": latest_stability,
            "observations": stability_rows,
        },
        "evidence_boundary": EVIDENCE_BOUNDARY,
    }
