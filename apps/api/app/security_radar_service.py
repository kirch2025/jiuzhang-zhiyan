from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

import psycopg

from .data_repository import DataRepository
from .shareholder_structure_service import load_security_shareholder_structure

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
SCORE_QUANTUM = Decimal("0.1")
VERSION = "jz-security-radar-research-v1.0"


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _clamp(value: Decimal, lower: Decimal = ZERO, upper: Decimal = HUNDRED) -> Decimal:
    return max(lower, min(upper, value))


def _score(value: Decimal) -> Decimal:
    return _clamp(value).quantize(SCORE_QUANTUM, rounding=ROUND_HALF_UP)


def _percentile(
    target: Decimal | None,
    values: list[Decimal],
    *,
    higher_is_better: bool,
) -> Decimal | None:
    if target is None or not values:
        return None
    rank = Decimal(sum(1 for value in values if value <= target)) / Decimal(len(values))
    result = rank * HUNDRED
    return _score(result if higher_is_better else HUNDRED - result)


def _fixed_range(
    value: Decimal | None,
    *,
    lower: Decimal,
    upper: Decimal,
    higher_is_better: bool = True,
) -> Decimal | None:
    if value is None or upper <= lower:
        return None
    ratio = _clamp((value - lower) / (upper - lower), ZERO, ONE)
    return _score((ratio if higher_is_better else ONE - ratio) * HUNDRED)


def _dimension(
    *,
    code: str,
    label: str,
    as_of: date | None,
    inputs: list[dict[str, Any]],
    target_tab: str,
    summary: str,
    limitations: list[str],
    forced_status: Literal["research_only"] | None = None,
) -> dict[str, Any]:
    total_weight = sum((_decimal(item["weight"]) or ZERO for item in inputs), ZERO)
    available = [item for item in inputs if item.get("score") is not None]
    available_weight = sum(
        (_decimal(item["weight"]) or ZERO for item in available),
        ZERO,
    )
    completeness = (
        _score(available_weight / total_weight * HUNDRED) if total_weight else ZERO
    )
    score = None
    if available_weight > ZERO and completeness >= Decimal("60"):
        score = _score(
            sum(
                (_decimal(item["score"]) or ZERO)
                * (_decimal(item["weight"]) or ZERO)
                for item in available
            )
            / available_weight
        )
    status: Literal["ready", "partial", "unavailable", "research_only"]
    if forced_status:
        status = forced_status if score is not None else "unavailable"
    elif score is None:
        status = "unavailable"
    elif completeness >= Decimal("90"):
        status = "ready"
    else:
        status = "partial"
    return {
        "code": code,
        "label": label,
        "score": score,
        "evidence_completeness": completeness,
        "status": status,
        "as_of": as_of,
        "target_tab": target_tab,
        "inputs": inputs,
        "evidence_summary": summary,
        "limitations": limitations,
    }


def _financial_rows(
    connection: psycopg.Connection[dict[str, Any]],
    cutoff: date,
) -> list[dict[str, Any]]:
    return list(
        connection.execute(
            """
            select distinct on (metric.ts_code)
                   metric.ts_code, security.industry, metric.known_at,
                   metric.roe, metric.revenue_yoy,
                   metric.net_profit_parent, metric.net_profit_parent_yoy,
                   metric.operating_cash_flow_to_net_profit,
                   metric.debt_to_assets
            from financial_report_metric metric
            join security_master security using(ts_code)
            where security.list_status='L'
              and security.asset_class='stock'
              and metric.known_at<=%s
              and metric.quality_status in ('valid', 'partial')
            order by metric.ts_code, metric.known_at desc,
                     metric.report_period desc, metric.updated_at desc
            """,
            (cutoff,),
        ).fetchall()
    )


def _valuation_rows(
    connection: psycopg.Connection[dict[str, Any]],
    trade_date: date,
) -> list[dict[str, Any]]:
    return list(
        connection.execute(
            """
            select metric.ts_code, security.industry, metric.pe_ttm,
                   metric.pb, metric.ps_ttm, metric.dividend_yield_ttm
            from daily_basic_metric metric
            join security_master security using(ts_code)
            where metric.trade_date=%s
              and metric.quality_status='valid'
              and security.list_status='L'
              and security.asset_class='stock'
            """,
            (trade_date,),
        ).fetchall()
    )


def _capital_rows(
    connection: psycopg.Connection[dict[str, Any]],
    cutoff: date,
) -> list[dict[str, Any]]:
    return list(
        connection.execute(
            """
            with flow_dates as (
                select trade_date,
                       row_number() over(order by trade_date desc) as sequence
                from (
                    select distinct trade_date
                    from security_moneyflow_daily
                    where trade_date<=%s
                    order by trade_date desc
                    limit 20
                ) dates
            ), flow as (
                select money.ts_code,
                       max(money.trade_date) as moneyflow_date,
                       sum(money.net_mf_amount) filter (
                           where dates.sequence<=5
                       ) / nullif(sum(abs(bar.amount)) filter (
                           where dates.sequence<=5
                       ), 0) as moneyflow_ratio_5d,
                       sum(money.net_mf_amount) /
                           nullif(sum(abs(bar.amount)), 0) as moneyflow_ratio_20d
                from security_moneyflow_daily money
                join flow_dates dates using(trade_date)
                join daily_bar bar using(ts_code, trade_date)
                where money.quality_status='valid'
                  and bar.quality_status='valid'
                group by money.ts_code
            ), margin_ranked as (
                select margin.ts_code, margin.trade_date,
                       margin.financing_balance,
                       row_number() over(
                           partition by margin.ts_code
                           order by margin.trade_date desc
                       ) as sequence
                from security_margin_daily margin
                where margin.trade_date<=%s
                  and margin.quality_status='valid'
            ), margin as (
                select ts_code, max(trade_date) filter (where sequence=1) as margin_date,
                       (max(financing_balance) filter (where sequence=1) -
                        max(financing_balance) filter (where sequence=6)) /
                       nullif(abs(max(financing_balance) filter (where sequence=6)), 0)
                           as financing_balance_change_5d
                from margin_ranked
                where sequence<=6
                group by ts_code
            )
            select flow.*, margin.margin_date,
                   margin.financing_balance_change_5d
            from flow left join margin using(ts_code)
            """,
            (cutoff, cutoff),
        ).fetchall()
    )


def _financial_dimension(
    rows: list[dict[str, Any]],
    ts_code: str,
    industry: str,
    financial_industry: bool,
) -> dict[str, Any]:
    target = next((row for row in rows if row["ts_code"] == ts_code), None)
    peers = [row for row in rows if row.get("industry") == industry]
    if len(peers) < 20:
        peers = rows
    definitions = [
        ("roe", "ROE", Decimal("0.25")),
        ("revenue_yoy", "营收同比", Decimal("0.20")),
        ("net_profit_parent_yoy", "归母净利润同比", Decimal("0.20")),
    ]
    if financial_industry:
        definitions = [
            ("roe", "ROE", Decimal("0.40")),
            ("revenue_yoy", "营收同比", Decimal("0.30")),
            ("net_profit_parent_yoy", "归母净利润同比", Decimal("0.30")),
        ]
    else:
        definitions.extend(
            [
                ("operating_cash_flow_to_net_profit", "经营现金流/净利润", Decimal("0.20")),
                ("debt_to_assets", "资产负债率", Decimal("0.15")),
            ]
        )
    inputs = []
    for code, label, weight in definitions:
        value = _decimal(target.get(code)) if target else None
        if (
            code == "operating_cash_flow_to_net_profit"
            and target
            and (_decimal(target.get("net_profit_parent")) or ZERO) <= ZERO
        ):
            value = None
        values = [
            item
            for item in (
                _decimal(row.get(code))
                for row in peers
                if code != "operating_cash_flow_to_net_profit"
                or (_decimal(row.get("net_profit_parent")) or ZERO) > ZERO
            )
            if item is not None
        ]
        inputs.append(
            {
                "code": code,
                "label": label,
                "value": value,
                "score": _percentile(
                    value,
                    values,
                    higher_is_better=code != "debt_to_assets",
                ),
                "weight": weight,
                "available": value is not None,
            }
        )
    return _dimension(
        code="financial",
        label="财务",
        as_of=target.get("known_at") if target else None,
        inputs=inputs,
        target_tab="financial",
        summary="最新已知财报指标按同行业上市公司横截面分位评分。",
        limitations=(
            ["金融行业仅使用ROE与增长指标，尚缺净息差、不良率和资本充足率。"]
            if financial_industry
            else ["中报和季报金额保持累计口径，不推导未经验证的单季度值。"]
        ),
    )


def _valuation_dimension(
    rows: list[dict[str, Any]],
    valuation: dict[str, Any] | None,
    ts_code: str,
    industry: str,
    financial_industry: bool,
) -> dict[str, Any]:
    target = next((row for row in rows if row["ts_code"] == ts_code), None)
    peers = [row for row in rows if row.get("industry") == industry]
    if len(peers) < 20:
        peers = rows
    definitions = (
        [
            ("pe_ttm", "PE TTM", Decimal("0.30"), "pe_percentile_252", False),
            ("pb", "PB", Decimal("0.45"), "pb_percentile_252", False),
            (
                "dividend_yield_ttm",
                "股息率TTM",
                Decimal("0.25"),
                "dividend_yield_percentile_252",
                True,
            ),
        ]
        if financial_industry
        else [
            ("pe_ttm", "PE TTM", Decimal("0.30"), "pe_percentile_252", False),
            ("pb", "PB", Decimal("0.30"), "pb_percentile_252", False),
            ("ps_ttm", "PS TTM", Decimal("0.20"), None, False),
            (
                "dividend_yield_ttm",
                "股息率TTM",
                Decimal("0.20"),
                "dividend_yield_percentile_252",
                True,
            ),
        ]
    )
    inputs = []
    for code, label, weight, history_code, higher in definitions:
        value = _decimal(target.get(code)) if target else None
        valid = value is not None and (code not in {"pe_ttm", "pb", "ps_ttm"} or value > ZERO)
        values = [
            item
            for item in (_decimal(row.get(code)) for row in peers)
            if item is not None and (code not in {"pe_ttm", "pb", "ps_ttm"} or item > ZERO)
        ]
        industry_score = _percentile(value if valid else None, values, higher_is_better=higher)
        history_value = (
            _decimal(valuation.get(history_code))
            if valuation and history_code
            else None
        )
        history_score = (
            _score(history_value * HUNDRED if higher else (ONE - history_value) * HUNDRED)
            if history_value is not None
            else None
        )
        component_score = industry_score
        if industry_score is not None and history_score is not None:
            component_score = _score(
                industry_score * Decimal("0.70")
                + history_score * Decimal("0.30")
            )
        inputs.append(
            {
                "code": code,
                "label": label,
                "value": value,
                "score": component_score,
                "weight": weight,
                "available": component_score is not None,
            }
        )
    return _dimension(
        code="valuation",
        label="估值",
        as_of=valuation.get("trade_date") if valuation else None,
        inputs=inputs,
        target_tab="financial",
        summary="结合同行业横截面与自身252日历史分位；低估值和高股息方向得分较高。",
        limitations=["负PE、非正PB/PS保持缺失，不解释为极低估值。"],
    )


def _technical_dimension(rows: list[dict[str, Any]]) -> dict[str, Any]:
    lookup = {str(row["factor_code"]): row for row in rows}
    definitions = [
        ("momentum_20", "20日动量", Decimal("0.30"), True),
        ("reversal_5", "5日反转", Decimal("0.20"), True),
        ("volatility_20", "20日波动率", Decimal("0.25"), False),
        ("liquidity_20", "20日流动性", Decimal("0.25"), True),
    ]
    inputs = []
    for code, label, weight, higher in definitions:
        row = lookup.get(code)
        percentile = _decimal(row.get("cross_section_percentile")) if row else None
        inputs.append(
            {
                "code": code,
                "label": label,
                "value": _decimal(row.get("exposure")) if row else None,
                "score": (
                    _score(percentile if higher else HUNDRED - percentile)
                    if percentile is not None
                    else None
                ),
                "weight": weight,
                "available": percentile is not None,
            }
        )
    factor_date = next((row.get("trade_date") for row in rows if row.get("trade_date")), None)
    return _dimension(
        code="technical",
        label="技术",
        as_of=factor_date,
        inputs=inputs,
        target_tab="technical",
        summary="使用同日中性化因子横截面分位，低波方向已反向处理。",
        limitations=["只描述量价状态，不包含盘中盘口，也不预测后续涨跌。"],
    )


def _capital_dimension(rows: list[dict[str, Any]], ts_code: str, cutoff: date) -> dict[str, Any]:
    target = next((row for row in rows if row["ts_code"] == ts_code), None)
    definitions = [
        ("moneyflow_ratio_5d", "5日净流入强度", Decimal("0.40")),
        ("moneyflow_ratio_20d", "20日净流入强度", Decimal("0.35")),
        ("financing_balance_change_5d", "5日融资余额变化", Decimal("0.25")),
    ]
    inputs = []
    for code, label, weight in definitions:
        value = _decimal(target.get(code)) if target else None
        values = [
            item
            for item in (_decimal(row.get(code)) for row in rows)
            if item is not None
        ]
        inputs.append(
            {
                "code": code,
                "label": label,
                "value": value,
                "score": _percentile(value, values, higher_is_better=True),
                "weight": weight,
                "available": value is not None,
            }
        )
    evidence_date = target.get("moneyflow_date") if target else None
    result = _dimension(
        code="capital",
        label="资金",
        as_of=evidence_date,
        inputs=inputs,
        target_tab="capital",
        summary="资金净流按同期成交额归一化，并与全市场横截面比较；两融仅用于覆盖标的。",
        limitations=["供应商资金分档为盘后口径。", "收盘买卖五档尚未归档，不参与评分。"],
    )
    if result["score"] is not None and evidence_date and evidence_date < cutoff:
        result["status"] = "partial"
        result["limitations"].append("资金证据日期早于行情研究截止日。")
    return result


def _shareholder_dimension(
    connection: psycopg.Connection[dict[str, Any]],
    ts_code: str,
    cutoff: date,
) -> dict[str, Any]:
    state = load_security_shareholder_structure(connection, ts_code=ts_code, as_of=cutoff)
    values = [
        (
            "holder_count_change_ratio",
            "股东户数变动",
            _decimal(state.get("holder_count_change_ratio")),
            Decimal("0.30"),
        ),
        (
            "identifiable_institution_holding_ratio",
            "可识别机构持股",
            _decimal(state.get("identifiable_institution_holding_ratio")),
            Decimal("0.25"),
        ),
        (
            "identifiable_institution_count",
            "前十机构数",
            _decimal(state.get("identifiable_institution_count")),
            Decimal("0.20"),
        ),
        (
            "institution_increase_count",
            "连续两期增持机构数",
            _decimal(state.get("institution_increase_count")),
            Decimal("0.25"),
        ),
    ]
    inputs = []
    for code, label, value, weight in values:
        if code == "holder_count_change_ratio":
            component = _fixed_range(
                value,
                lower=Decimal("-0.10"),
                upper=Decimal("0.10"),
                higher_is_better=False,
            )
        elif code == "identifiable_institution_holding_ratio":
            component = _fixed_range(value, lower=ZERO, upper=Decimal("20"))
        elif code == "identifiable_institution_count":
            component = _fixed_range(value, lower=ZERO, upper=Decimal("5"))
        else:
            component = _fixed_range(value, lower=ZERO, upper=Decimal("3"))
        inputs.append(
            {
                "code": code,
                "label": label,
                "value": value,
                "score": component,
                "weight": weight,
                "available": value is not None,
            }
        )
    return _dimension(
        code="shareholder",
        label="股东",
        as_of=state.get("latest_known_at"),
        inputs=inputs,
        target_tab="financial",
        summary="仅使用公告日在研究截止日前的股东户数和前十大流通股东证据。",
        limitations=[
            "机构身份来自可审计名称规则，不是供应商官方标签。",
            "第一大股东不等于控股股东；生产评分权重保持0。",
        ],
        forced_status="research_only",
    )


def load_security_research_radar(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    ts_code: str,
    cutoff: date,
) -> dict[str, Any]:
    repository = DataRepository(connection)
    profile = repository.security_research_profile(ts_code)
    if profile is None:
        raise LookupError("证券主数据不存在")
    industry = str(profile.get("industry") or "未分类")
    financial_industry = any(
        name in industry for name in ("银行", "证券", "保险", "多元金融")
    )
    financial_evidence = repository.security_financial_evidence(ts_code, cutoff, 12)
    valuation = financial_evidence.get("valuation")
    valuation_date = valuation.get("trade_date") if valuation else None
    dimensions = [
        _financial_dimension(
            _financial_rows(connection, cutoff),
            ts_code,
            industry,
            financial_industry,
        ),
        _valuation_dimension(
            _valuation_rows(connection, valuation_date) if valuation_date else [],
            valuation,
            ts_code,
            industry,
            financial_industry,
        ),
        _technical_dimension(repository.security_factor_percentiles(ts_code)),
        _capital_dimension(_capital_rows(connection, cutoff), ts_code, cutoff),
        _shareholder_dimension(connection, ts_code, cutoff),
    ]
    available_count = sum(1 for item in dimensions if item["score"] is not None)
    all_dimension_evidence_ready = all(
        item["status"] in {"ready", "research_only"} for item in dimensions
    )
    status = (
        "ready"
        if available_count == 5 and all_dimension_evidence_ready
        else "partial"
        if available_count
        else "unavailable"
    )
    return {
        "ts_code": ts_code,
        "as_of": cutoff,
        "status": status,
        "score_version": VERSION,
        "production_scoring_enabled": False,
        "composite_score": None,
        "dimensions": dimensions,
        "evidence_boundary": (
            "五维分数仅用于研究画像：财务与估值按行业横截面，技术使用中性化因子分位，"
            "资金使用盘后资金分档与次晨两融，股东使用公告日在先证据。"
            "缺失项保持为空；不计算综合总分，不形成评级、买卖建议或正式选股权重。"
        ),
    }
