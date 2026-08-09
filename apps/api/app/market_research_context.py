from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from math import sqrt
from typing import Any

from .schemas import MarketIndexTickerState

FACTOR_META: dict[str, tuple[str, str]] = {
    "momentum_20": ("20日动量", "分位越高表示当前中性化动量暴露越高，不代表未来收益更高。"),
    "reversal_5": ("5日反转", "分位越高表示短周期反转暴露越高，不构成方向判断。"),
    "volatility_20": ("20日波动", "分位越高表示相对波动更高，通常同时意味着更高风险。"),
    "liquidity_20": ("20日流动性", "分位越高表示相对流动性暴露更高。"),
    "size_log_mv": ("规模", "分位越高表示更偏大市值风格。"),
}

STYLE_META: dict[str, tuple[str, str, str]] = {
    "momentum_20": ("动量", "低动量", "高动量"),
    "reversal_5": ("反转", "低反转", "高反转"),
    "volatility_20": ("波动", "低波", "高波"),
    "liquidity_20": ("流动性", "低流动性", "高流动性"),
    "size_log_mv": ("规模", "小市值", "大市值"),
}

RATING_FACTOR_CODES = frozenset(FACTOR_META)
RATING_CONTRACT_VERSION = "jz-quant-rating-20d-contract-v1"


def enrich_factor_percentiles(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in rows:
        factor_code = str(row["factor_code"])
        label, interpretation = FACTOR_META[factor_code]
        result.append({**dict(row), "label": label, "interpretation": interpretation})
    return result


def enrich_market_style(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in rows:
        factor_code = str(row["factor_code"])
        label, low_label, high_label = STYLE_META[factor_code]
        result.append(
            {
                **dict(row),
                "label": label,
                "low_label": low_label,
                "high_label": high_label,
            }
        )
    return result


def build_quant_research_rating(
    profile: Mapping[str, Any],
    percentiles: Iterable[Mapping[str, Any]],
    rating_evidence: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a research-only 20-day rating from frozen historical evidence."""

    rows = list(percentiles)
    ready_codes = {
        str(row.get("factor_code"))
        for row in rows
        if row.get("factor_code") in RATING_FACTOR_CODES
        and row.get("cross_section_percentile") is not None
        and row.get("history_percentile_252") is not None
    }
    input_coverage = (
        Decimal(len(ready_codes)) / Decimal(len(RATING_FACTOR_CODES))
    ).quantize(Decimal("0.0001"))

    blockers: list[str] = []
    if profile.get("factor_trade_date") is None:
        blockers.append("缺少因子日")
    if profile.get("signal_available_date") is None:
        blockers.append("缺少信号可用日")
    if input_coverage < Decimal("1"):
        blockers.append("五项因子的横截面与252日历史分位尚未完整")
    if profile.get("eligible_for_research") is not True:
        blockers.append("可交易性研究门禁未通过")
    if rating_evidence is None:
        blockers.append("缺少同日冻结线性模型评分")

    metrics = dict(rating_evidence.get("metrics") or {}) if rating_evidence else {}
    validation = dict(metrics.get("validation") or {})
    test = dict(metrics.get("test") or {})
    predictive_validation_ready = all(
        value is not None
        for value in (
            validation.get("mean_rank_ic"),
            validation.get("positive_rank_ic_ratio"),
            test.get("mean_rank_ic"),
            test.get("positive_rank_ic_ratio"),
        )
    ) and bool(
        float(validation["mean_rank_ic"]) > 0
        and float(validation["positive_rank_ic_ratio"]) > 0.5
        and float(test["mean_rank_ic"]) > 0
        and float(test["positive_rank_ic_ratio"]) > 0.5
    )
    if rating_evidence is not None and not predictive_validation_ready:
        blockers.append("冻结模型未通过验证期与测试期的方向稳定性门槛")

    percentile = (
        Decimal(str(rating_evidence["universe_percentile"]))
        if rating_evidence and rating_evidence.get("universe_percentile") is not None
        else None
    )
    rating: str | None = None
    display_label = "暂不评级"
    status = "unrated"
    if not blockers and percentile is not None:
        status = "research_live"
        if percentile >= Decimal("95"):
            rating, display_label = "strong_buy", "强烈买入"
        elif percentile >= Decimal("80"):
            rating, display_label = "buy", "买入"
        elif percentile <= Decimal("5"):
            rating, display_label = "strong_sell", "强烈卖出"
        elif percentile <= Decimal("20"):
            rating, display_label = "sell", "卖出"
        else:
            rating, display_label = "neutral", "中性"

    execution_performance_passed = bool(
        rating_evidence and rating_evidence.get("validation_gate_passed") is True
    )
    warnings: list[str] = []
    if rating_evidence and not execution_performance_passed:
        warnings.append("历史排序关系可用于研究评级，但成本后组合绩效未通过模型替换门槛")
    warnings.append("评级仅使用上一交易日冻结证据，盘中行情只参与人工执行核验")

    contribution_rows: list[dict[str, Any]] = []
    for item in list(rating_evidence.get("contributions") or []) if rating_evidence else []:
        factor_code = str(item["factor_code"])
        exposure = Decimal(str(item.get("exposure") or 0))
        weight = Decimal(str(item.get("weight") or 0))
        contribution = (exposure * weight).quantize(Decimal("0.000001"))
        contribution_rows.append(
            {
                "factor_code": factor_code,
                "label": FACTOR_META.get(factor_code, (factor_code, ""))[0],
                "contribution": contribution,
                "evidence_date": profile.get("factor_trade_date"),
            }
        )
    positives = sorted(
        (item for item in contribution_rows if item["contribution"] > 0),
        key=lambda item: item["contribution"],
        reverse=True,
    )[:3]
    negatives = sorted(
        (item for item in contribution_rows if item["contribution"] < 0),
        key=lambda item: item["contribution"],
    )[:3]

    confidence = "unavailable"
    if status == "research_live":
        confidence = "high" if execution_performance_passed else "medium"

    return {
        "status": status,
        "rating": rating,
        "display_label": display_label,
        "horizon_trading_days": 20,
        "score": percentile,
        "universe_percentile": percentile,
        "universe_count": int(rating_evidence.get("universe_count") or 0) if rating_evidence else 0,
        "confidence": confidence,
        "input_coverage": input_coverage,
        "factor_date": profile.get("factor_trade_date"),
        "signal_available_date": profile.get("signal_available_date"),
        "model_version": (
            str(rating_evidence.get("model_version") or RATING_CONTRACT_VERSION)
            if rating_evidence
            else RATING_CONTRACT_VERSION
        ),
        "model_run_id": str(rating_evidence.get("calculation_run_id")) if rating_evidence else None,
        "calibration_state": (
            "historically_validated"
            if predictive_validation_ready
            else "pending_historical_validation"
        ),
        "release_scope": "research_only",
        "execution_performance_passed": execution_performance_passed,
        "automatic_ordering_enabled": False,
        "positive_contributors": positives,
        "negative_contributors": negatives,
        "challenger_scores": dict(rating_evidence.get("challenger_scores") or {})
        if rating_evidence
        else {},
        "blocking_reasons": blockers,
        "warnings": warnings,
        "methodology": (
            "冻结线性模型使用训练期方向稳定的因子权重生成20日横截面排序；"
            "五档评级按同日全市场模型分位映射。"
        ),
        "evidence_boundary": (
            "这是研究评级而非收益承诺；中性表示模型分位居中，缺失或门禁失败仍显示暂不评级。"
            "成本后组合绩效未放行不阻断研究评级，但必须作为风险提示展示。"
        ),
    }


def _return_series(points: Iterable[tuple[date, Decimal]]) -> dict[date, float]:
    ordered = sorted(points, key=lambda item: item[0])
    values: dict[date, float] = {}
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if previous[1] != 0:
            values[current[0]] = float(current[1] / previous[1] - Decimal("1"))
    return values


def _pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) < 20 or len(left) != len(right):
        return None
    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)
    covariance = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right, strict=True)
    )
    left_scale = sqrt(sum((value - left_mean) ** 2 for value in left))
    right_scale = sqrt(sum((value - right_mean) ** 2 for value in right))
    if left_scale == 0 or right_scale == 0:
        return None
    return round(covariance / (left_scale * right_scale), 4)


def index_correlations(
    stock_rows: Iterable[Mapping[str, Any]],
    snapshot: MarketIndexTickerState,
) -> list[dict[str, Any]]:
    stock_points = [
        (row["trade_date"], Decimal(str(row["close"])))
        for row in stock_rows
        if row.get("trade_date") is not None and row.get("close") is not None
    ]
    stock_returns = _return_series(stock_points)
    stock_date = max((point[0] for point in stock_points), default=None)
    result: list[dict[str, Any]] = []
    for item in snapshot.items:
        index_returns = _return_series((point.trade_date, point.close) for point in item.history)
        overlap = sorted(set(stock_returns) & set(index_returns))
        correlation = _pearson(
            [stock_returns[trade_date] for trade_date in overlap],
            [index_returns[trade_date] for trade_date in overlap],
        )
        result.append(
            {
                "code": item.code,
                "name": item.name,
                "correlation": correlation,
                "sample_count": len(overlap),
                "stock_data_date": stock_date,
                "index_data_date": item.trade_date,
                "source": "PostgreSQL daily_bar + TDX index daily",
                "status": "available" if correlation is not None else "insufficient_overlap",
            }
        )
    return result


def verified_dividend_events(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in rows:
        event_date = row.get("ex_date") or row.get("record_date") or row["known_at"]
        cash = row.get("cash_div_tax") or row.get("cash_div")
        stock = row.get("stk_div")
        detail_parts = []
        if cash is not None:
            detail_parts.append(f"每股派现 {Decimal(str(cash)).normalize()} 元")
        if stock is not None and Decimal(str(stock)) != 0:
            detail_parts.append(f"每股送转 {Decimal(str(stock)).normalize()} 股")
        result.append(
            {
                "event_key": row["event_key"],
                "title": "除权除息" if row.get("ex_date") else "分红方案披露",
                "known_at": row["known_at"],
                "event_date": event_date,
                "source": row["source"],
                "quality_status": row["quality_status"],
                "detail": " · ".join(detail_parts) or (row.get("div_proc") or "分红事件"),
            }
        )
    return result
