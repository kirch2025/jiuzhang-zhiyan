from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

ZERO = Decimal("0")
INSTITUTION_RULE_VERSION = "jz-holder-name-rule-v1"
INSTITUTION_KEYWORDS = (
    "基金",
    "全国社保",
    "社会保障基金",
    "保险",
    "资产管理",
    "养老金",
    "企业年金",
    "年金计划",
    "证券投资",
    "投资组合",
    "QFII",
    "中央汇金",
)
NOMINEE_NAMES = ("香港中央结算有限公司",)


def _normalized_holder_name(value: str) -> str:
    return re.sub(r"[\s（）()]", "", value).upper()


def _is_identifiable_institution(holder_name: str) -> bool:
    normalized = _normalized_holder_name(holder_name)
    if any(_normalized_holder_name(name) == normalized for name in NOMINEE_NAMES):
        return False
    return any(keyword.upper() in normalized for keyword in INSTITUTION_KEYWORDS)


def _visible_holder_numbers(
    connection: psycopg.Connection[dict[str, Any]],
    ts_code: str,
    as_of: date,
) -> list[dict[str, Any]]:
    return list(
        connection.execute(
            """
            with versions as (
                select number.*,
                       row_number() over (
                           partition by report_period
                           order by announcement_date desc, updated_at desc
                       ) as version_rank
                from security_shareholder_number number
                where ts_code=%s and announcement_date<=%s
                  and report_period<=%s and quality_status='valid'
            )
            select ts_code, announcement_date, report_period, holder_count,
                   source, source_batch_id
            from versions where version_rank=1
            order by report_period desc, announcement_date desc
            limit 12
            """,
            (ts_code, as_of, as_of),
        ).fetchall()
    )


def _visible_top_holders(
    connection: psycopg.Connection[dict[str, Any]],
    ts_code: str,
    as_of: date,
) -> list[dict[str, Any]]:
    return list(
        connection.execute(
            """
            with visible as (
                select holder.*,
                       max(announcement_date) over (
                           partition by holder_scope, report_period
                       ) as latest_announcement_date
                from security_top_holder holder
                where ts_code=%s and announcement_date<=%s
                  and report_period<=%s and quality_status='valid'
            ), periods as (
                select holder_scope, report_period,
                       dense_rank() over (
                           partition by holder_scope order by report_period desc
                       ) as period_rank
                from visible
                where announcement_date=latest_announcement_date
                group by holder_scope, report_period
            )
            select visible.ts_code, visible.holder_scope,
                   visible.announcement_date, visible.report_period,
                   visible.holder_name, visible.hold_amount,
                   visible.hold_ratio, visible.source,
                   visible.source_batch_id
            from visible
            join periods using (holder_scope, report_period)
            where visible.announcement_date=visible.latest_announcement_date
              and periods.period_rank<=2
            order by visible.holder_scope, visible.report_period desc,
                     visible.hold_ratio desc nulls last,
                     visible.hold_amount desc nulls last,
                     visible.holder_name
            """,
            (ts_code, as_of, as_of),
        ).fetchall()
    )


def load_security_shareholder_structure(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    ts_code: str,
    as_of: date,
) -> dict[str, Any]:
    numbers = _visible_holder_numbers(connection, ts_code, as_of)
    holder_rows = _visible_top_holders(connection, ts_code, as_of)
    enriched_holders = [
        dict(row)
        | {
            "identifiable_institution": _is_identifiable_institution(
                str(row["holder_name"])
            ),
            "classification_rule": INSTITUTION_RULE_VERSION,
        }
        for row in holder_rows
    ]

    float_periods = sorted(
        {
            row["report_period"]
            for row in enriched_holders
            if row["holder_scope"] == "float"
        },
        reverse=True,
    )
    total_periods = sorted(
        {
            row["report_period"]
            for row in enriched_holders
            if row["holder_scope"] == "total"
        },
        reverse=True,
    )
    latest_float_period = float_periods[0] if float_periods else None
    previous_float_period = float_periods[1] if len(float_periods) > 1 else None
    latest_total_period = total_periods[0] if total_periods else None
    latest_float = [
        row
        for row in enriched_holders
        if row["holder_scope"] == "float"
        and row["report_period"] == latest_float_period
    ]
    previous_float = [
        row
        for row in enriched_holders
        if row["holder_scope"] == "float"
        and row["report_period"] == previous_float_period
    ]
    latest_total = [
        row
        for row in enriched_holders
        if row["holder_scope"] == "total"
        and row["report_period"] == latest_total_period
    ]

    institutions = [
        row for row in latest_float if row["identifiable_institution"]
    ]
    known_ratios = [
        Decimal(row["hold_ratio"])
        for row in institutions
        if row.get("hold_ratio") is not None
    ]
    previous_by_name = {
        _normalized_holder_name(str(row["holder_name"])): row
        for row in previous_float
        if row["identifiable_institution"]
    }
    increase_count = 0
    new_count = 0
    for row in institutions:
        previous = previous_by_name.get(
            _normalized_holder_name(str(row["holder_name"]))
        )
        if previous is None:
            new_count += 1
            continue
        current_amount = row.get("hold_amount")
        previous_amount = previous.get("hold_amount")
        if (
            current_amount is not None
            and previous_amount is not None
            and Decimal(current_amount) > Decimal(previous_amount)
        ):
            increase_count += 1

    holder_count_change_ratio = None
    if len(numbers) >= 2 and int(numbers[1]["holder_count"]) > 0:
        holder_count_change_ratio = (
            Decimal(int(numbers[0]["holder_count"]))
            / Decimal(int(numbers[1]["holder_count"]))
            - Decimal("1")
        )
    first_holder = max(
        latest_total,
        key=lambda row: Decimal(row.get("hold_ratio") or ZERO),
        default=None,
    )
    known_dates = [
        row["announcement_date"] for row in [*numbers, *enriched_holders]
    ]
    latest_known_at = max(known_dates) if known_dates else None
    status = (
        "ready"
        if len(numbers) >= 2 and latest_float and previous_float
        else "partial"
        if numbers or enriched_holders
        else "unavailable"
    )
    source_batch_ids = sorted(
        {
            UUID(str(row["source_batch_id"]))
            for row in [*numbers, *enriched_holders]
        },
        key=str,
    )
    return {
        "ts_code": ts_code,
        "as_of": as_of,
        "status": status,
        "latest_known_at": latest_known_at,
        "staleness_days": (
            (as_of - latest_known_at).days if latest_known_at else None
        ),
        "holder_numbers": numbers,
        "latest_float_report_period": latest_float_period,
        "previous_float_report_period": previous_float_period,
        "top_float_holders": latest_float,
        "top_total_holders": latest_total,
        "holder_count_change_ratio": holder_count_change_ratio,
        "identifiable_institution_holding_ratio": (
            sum(known_ratios, ZERO) if known_ratios else None
        ),
        "identifiable_institution_count": len(institutions),
        "institution_ratio_coverage_count": len(known_ratios),
        "institution_increase_count": increase_count,
        "new_identifiable_institution_count": new_count,
        "first_shareholder_holding_ratio": (
            first_holder.get("hold_ratio") if first_holder else None
        ),
        "first_shareholder_name": (
            first_holder.get("holder_name") if first_holder else None
        ),
        "controlling_shareholder_metric_status": "locked",
        "institution_classification_rule": INSTITUTION_RULE_VERSION,
        "production_weight": Decimal("0"),
        "research_weight_ceiling": Decimal("0.20"),
        "source_batch_ids": source_batch_ids,
        "evidence_boundary": (
            "只使用公告日不晚于研究截止日的股东户数和前十大股东记录。"
            "机构仅按可审计名称规则识别，香港中央结算等名义持有人不计入；"
            "增持家数只统计连续两期均在前十大流通股东且持股数量增加的可识别机构。"
            "第一大股东不等同于控股股东，控股股东稳定性因子保持锁定。"
        ),
    }


def load_shareholder_factor_readiness(
    connection: psycopg.Connection[dict[str, Any]],
) -> dict[str, Any]:
    row = connection.execute(
        """
        select
            (select count(*) from security_master
             where asset_class='stock' and list_status='L') as universe_count,
            (select count(distinct ts_code) from security_shareholder_number
             where quality_status='valid') as number_security_count,
            (select count(distinct ts_code) from security_top_holder
             where holder_scope='float' and quality_status='valid')
                as float_holder_security_count,
            (select max(announcement_date) from security_shareholder_number
             where quality_status='valid') as latest_number_announcement,
            (select max(announcement_date) from security_top_holder
             where quality_status='valid') as latest_holder_announcement
        """
    ).fetchone() or {}
    universe_count = int(row.get("universe_count") or 0)
    number_count = int(row.get("number_security_count") or 0)
    float_count = int(row.get("float_holder_security_count") or 0)
    coverage = (
        Decimal(min(number_count, float_count)) / Decimal(universe_count)
        if universe_count
        else ZERO
    )
    readiness = "research_only" if coverage >= Decimal("0.50") else "not_ready"
    factors = [
        ("holder_count_change", "股东户数变动比例"),
        ("identifiable_institution_ratio", "可识别机构持股比例"),
        ("top10_institution_count", "前十大流通股东机构数"),
        ("institution_increase_count", "连续两期可识别机构增持家数"),
    ]
    return {
        "status": readiness,
        "universe_count": universe_count,
        "number_security_count": number_count,
        "float_holder_security_count": float_count,
        "coverage_ratio": coverage,
        "latest_number_announcement": row.get("latest_number_announcement"),
        "latest_holder_announcement": row.get("latest_holder_announcement"),
        "production_scoring_enabled": False,
        "production_weight": ZERO,
        "research_weight_ceiling": Decimal("0.20"),
        "institution_classification_rule": INSTITUTION_RULE_VERSION,
        "factors": [
            {
                "factor_code": code,
                "factor_name": name,
                "readiness_status": readiness,
                "reason": (
                    "尚未完成全市场覆盖、IC、分层收益和样本外稳定性验证"
                ),
            }
            for code, name in factors
        ],
        "locked_capabilities": ["控股股东持股比例", "正式20%生产评分"],
    }
