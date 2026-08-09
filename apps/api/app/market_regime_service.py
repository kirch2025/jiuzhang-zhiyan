from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from threading import Lock
from typing import Any, Literal

from .schemas import (
    MarketRegimeComponentItem,
    MarketRegimeHistoryItem,
    MarketRegimeState,
)


class MarketRegimeError(RuntimeError):
    pass


ZERO = Decimal("0")
ONE = Decimal("1")
FIFTY = Decimal("50")
HUNDRED = Decimal("100")
ONE_DECIMAL = Decimal("0.1")
FOUR_DECIMALS = Decimal("0.0001")

COMPONENT_WEIGHTS = {
    "breadth": Decimal("30"),
    "median_return": Decimal("25"),
    "limit_balance": Decimal("15"),
    "activity": Decimal("15"),
    "downside": Decimal("15"),
}
COMPARABLE_COMPONENT_KEYS = {"breadth", "median_return", "downside"}
COMPARABLE_WEIGHT = Decimal("70")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _clamp(value: Decimal) -> Decimal:
    return min(HUNDRED, max(ZERO, value))


def _score(value: Decimal) -> Decimal:
    return _clamp(value).quantize(ONE_DECIMAL, rounding=ROUND_HALF_UP)


def _ratio(numerator: int | Decimal, denominator: int | Decimal) -> Decimal:
    denominator_decimal = _decimal(denominator)
    if denominator_decimal == ZERO:
        return ZERO
    return (_decimal(numerator) / denominator_decimal).quantize(
        FOUR_DECIMALS,
        rounding=ROUND_HALF_UP,
    )


def _temperature_label(score: Decimal | None) -> str:
    if score is None:
        return "暂不可计算"
    if score < Decimal("20"):
        return "显著偏冷"
    if score < Decimal("40"):
        return "偏冷"
    if score <= Decimal("60"):
        return "均衡"
    if score <= Decimal("80"):
        return "偏热"
    return "显著偏热"


def _activity_percentile(rows: list[dict[str, Any]], index: int) -> Decimal | None:
    window = rows[max(0, index - 59) : index + 1]
    if len(window) < 20:
        return None
    current = _decimal(rows[index]["total_amount"])
    rank = sum(1 for row in window if _decimal(row["total_amount"]) <= current)
    return _score(Decimal(rank) / Decimal(len(window)) * HUNDRED)


def _components(
    row: dict[str, Any],
    activity_score: Decimal | None,
) -> tuple[list[MarketRegimeComponentItem], Decimal, Decimal | None]:
    stock_count = int(row["stock_count"])
    advancers = int(row["advancers"])
    decliners = int(row["decliners"])
    flat = int(row["flat"])
    median_return = _decimal(row["median_pct_change"])
    downside_ratio = _ratio(int(row["downside_count"]), stock_count)
    limit_known_count = int(row["limit_known_count"])
    limit_coverage = _ratio(limit_known_count, stock_count)
    limit_available = limit_coverage >= Decimal("0.95")
    limit_up = int(row["limit_up_count"])
    limit_down = int(row["limit_down_count"])
    limit_total = limit_up + limit_down

    breadth_balance = _ratio(advancers - decliners, stock_count)
    breadth_score = _score(FIFTY + FIFTY * breadth_balance)
    median_score = _score(FIFTY + Decimal("15") * median_return)
    limit_score = (
        _score(
            FIFTY
            if limit_total == 0
            else FIFTY + FIFTY * _ratio(limit_up - limit_down, limit_total)
        )
        if limit_available
        else None
    )
    downside_score = _score(FIFTY - Decimal("500") * downside_ratio)

    components = [
        MarketRegimeComponentItem(
            key="breadth",
            label="市场广度",
            score=breadth_score,
            weight=COMPONENT_WEIGHTS["breadth"],
            available=True,
            evidence=f"上涨{advancers} / 下跌{decliners} / 平盘{flat}",
        ),
        MarketRegimeComponentItem(
            key="median_return",
            label="收益中位数",
            score=median_score,
            weight=COMPONENT_WEIGHTS["median_return"],
            available=True,
            evidence=f"全市场涨跌幅中位数 {median_return:+.2f}%",
        ),
        MarketRegimeComponentItem(
            key="limit_balance",
            label="涨跌停平衡",
            score=limit_score,
            weight=COMPONENT_WEIGHTS["limit_balance"],
            available=limit_available,
            evidence=(f"涨停{limit_up} / 跌停{limit_down} · 覆盖{limit_coverage * HUNDRED:.1f}%"),
        ),
        MarketRegimeComponentItem(
            key="activity",
            label="成交活跃度",
            score=activity_score,
            weight=COMPONENT_WEIGHTS["activity"],
            available=activity_score is not None,
            evidence=(
                f"近60个可用交易日第{activity_score:.1f}百分位"
                if activity_score is not None
                else "可用历史不足20个交易日"
            ),
        ),
        MarketRegimeComponentItem(
            key="downside",
            label="下跌压力反向分",
            score=downside_score,
            weight=COMPONENT_WEIGHTS["downside"],
            available=True,
            evidence=f"跌幅不高于-5%的证券占比 {downside_ratio * HUNDRED:.2f}%",
        ),
    ]

    available_weight = sum(
        (component.weight for component in components if component.available),
        ZERO,
    )
    coverage = (available_weight / HUNDRED).quantize(
        FOUR_DECIMALS,
        rounding=ROUND_HALF_UP,
    )
    if available_weight < Decimal("75"):
        return components, coverage, None
    weighted_score = (
        sum(
            (
                component.score * component.weight
                for component in components
                if component.available and component.score is not None
            ),
            ZERO,
        )
        / available_weight
    )
    return components, coverage, _score(weighted_score)


def _comparable_score(components: list[MarketRegimeComponentItem]) -> Decimal:
    weighted_score = sum(
        (
            component.score * component.weight
            for component in components
            if component.key in COMPARABLE_COMPONENT_KEYS
            and component.available
            and component.score is not None
        ),
        ZERO,
    )
    return _score(weighted_score / COMPARABLE_WEIGHT)


class MarketRegimeService:
    def __init__(self) -> None:
        self._cached: MarketRegimeState | None = None
        self._lock = Lock()

    def snapshot(
        self,
        trade_date: date,
        row_loader: Callable[[], list[dict[str, Any]]],
    ) -> MarketRegimeState:
        with self._lock:
            if self._cached is not None and self._cached.trade_date == trade_date:
                return self._cached
            result = build_market_regime(row_loader())
            self._cached = result
            return result


def build_market_regime(rows: list[dict[str, Any]]) -> MarketRegimeState:
    if not rows:
        raise MarketRegimeError("尚无可用于市场状态诊断的权威市场截面")

    history: list[MarketRegimeHistoryItem] = []
    scored: list[tuple[list[MarketRegimeComponentItem], Decimal, Decimal | None]] = []
    for index, row in enumerate(rows):
        activity_score = _activity_percentile(rows, index)
        components, coverage, temperature = _components(row, activity_score)
        scored.append((components, coverage, temperature))
        history.append(
            MarketRegimeHistoryItem(
                trade_date=row["trade_date"],
                temperature_score=temperature,
                comparable_score=_comparable_score(components),
                breadth_score=components[0].score or FIFTY,
                activity_score=activity_score,
                median_pct_change=_decimal(row["median_pct_change"]),
                total_amount=_decimal(row["total_amount"]),
                advancers=int(row["advancers"]),
                decliners=int(row["decliners"]),
                flat=int(row["flat"]),
            )
        )

    current = rows[-1]
    components, score_coverage, temperature_score = scored[-1]
    previous_amount = _decimal(rows[-2]["total_amount"]) if len(rows) > 1 else ZERO
    total_amount = _decimal(current["total_amount"])
    amount_change_pct = (
        ((total_amount / previous_amount - ONE) * HUNDRED).quantize(
            ONE_DECIMAL,
            rounding=ROUND_HALF_UP,
        )
        if previous_amount > ZERO
        else None
    )
    stock_count = int(current["stock_count"])
    advancers = int(current["advancers"])
    decliners = int(current["decliners"])
    limit_coverage = _ratio(int(current["limit_known_count"]), stock_count)
    calculation_status: Literal["ready", "partial", "unavailable"] = (
        "unavailable"
        if temperature_score is None
        else "ready"
        if score_coverage == ONE
        else "partial"
    )

    return MarketRegimeState(
        trade_date=current["trade_date"],
        calculation_status=calculation_status,
        temperature_score=temperature_score,
        temperature_label=_temperature_label(temperature_score),
        stock_count=stock_count,
        scored_stock_count=int(current["scored_stock_count"]),
        score_coverage=score_coverage,
        total_amount=total_amount,
        amount_change_pct=amount_change_pct,
        amount_percentile=history[-1].activity_score,
        advancers=advancers,
        decliners=decliners,
        flat=int(current["flat"]),
        advance_decline_ratio=(_ratio(advancers, decliners) if decliners > 0 else None),
        breadth_balance=_ratio(advancers - decliners, stock_count),
        median_pct_change=_decimal(current["median_pct_change"]),
        limit_up_count=(
            int(current["limit_up_count"]) if limit_coverage >= Decimal("0.95") else None
        ),
        limit_down_count=(
            int(current["limit_down_count"]) if limit_coverage >= Decimal("0.95") else None
        ),
        limit_data_coverage=limit_coverage,
        top10_amount_share=_decimal(current["top10_amount_share"]),
        amount_hhi=_decimal(current["amount_hhi"]),
        downside_ratio=_ratio(int(current["downside_count"]), stock_count),
        price_sources=sorted(str(item) for item in (current["price_sources"] or [])),
        limit_sources=sorted(str(item) for item in (current["limit_sources"] or [])),
        components=components,
        history=history[-60:],
    )
