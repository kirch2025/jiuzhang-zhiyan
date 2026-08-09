from collections import defaultdict
from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from threading import Lock
from typing import Any, Literal

from .schemas import (
    MarketBollingerIndustryItem,
    MarketKdjBreadthState,
    MarketKdjDistributionBin,
    MarketTechnicalBreadthState,
)


class MarketTechnicalBreadthError(RuntimeError):
    pass


ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
FOUR_DECIMALS = Decimal("0.0001")
TWO_DECIMALS = Decimal("0.01")
KDJ_MINIMUM_OBSERVATIONS = 60
INDUSTRY_MINIMUM_STOCKS = 10
INDUSTRY_MINIMUM_COVERAGE = Decimal("0.80")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _ratio(numerator: int, denominator: int) -> Decimal:
    if denominator <= 0:
        return ZERO
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        FOUR_DECIMALS,
        rounding=ROUND_HALF_UP,
    )


def _status(coverage: Decimal) -> Literal["ready", "partial", "unavailable"]:
    if coverage >= Decimal("0.95"):
        return "ready"
    if coverage >= Decimal("0.80"):
        return "partial"
    return "unavailable"


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    midpoint = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[midpoint]
    return (ordered[midpoint - 1] + ordered[midpoint]) / Decimal("2")


def _build_kdj(
    trade_date: date,
    rows: list[dict[str, Any]],
) -> tuple[MarketKdjBreadthState, list[str]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    sources: set[str] = set()
    eligible_count = 0
    for row in rows:
        grouped[str(row["ts_code"])].append(row)
        eligible_count = max(eligible_count, int(row.get("eligible_count") or 0))
        if row.get("price_source"):
            sources.add(str(row["price_source"]))

    k_values: list[Decimal] = []
    for observations in grouped.values():
        observations.sort(key=lambda item: item["trade_date"])
        if (
            len(observations) < KDJ_MINIMUM_OBSERVATIONS
            or observations[-1]["trade_date"] != trade_date
        ):
            continue
        k_value = Decimal("50")
        d_value = Decimal("50")
        for index in range(8, len(observations)):
            window = observations[index - 8 : index + 1]
            highest = max(_decimal(item["adjusted_high"]) for item in window)
            lowest = min(_decimal(item["adjusted_low"]) for item in window)
            close = _decimal(observations[index]["adjusted_close"])
            rsv = (
                Decimal("50")
                if highest == lowest
                else (close - lowest) / (highest - lowest) * HUNDRED
            )
            k_value = (Decimal("2") * k_value + rsv) / Decimal("3")
            d_value = (Decimal("2") * d_value + k_value) / Decimal("3")
        k_values.append(min(HUNDRED, max(ZERO, k_value)))

    calculated_count = len(k_values)
    if eligible_count == 0:
        eligible_count = len(grouped)
    coverage = _ratio(calculated_count, eligible_count)
    bin_counts = [0] * 10
    for value in k_values:
        index = min(9, max(0, int(value // Decimal("10"))))
        bin_counts[index] += 1
    bins = [
        MarketKdjDistributionBin(
            lower=index * 10,
            upper=(index + 1) * 10,
            label=f"{index * 10}–{(index + 1) * 10}",
            stock_count=count,
            share=_ratio(count, calculated_count),
        )
        for index, count in enumerate(bin_counts)
    ]
    oversold_count = sum(1 for value in k_values if value < Decimal("20"))
    overbought_count = sum(1 for value in k_values if value > Decimal("80"))
    median_k = _median(k_values)
    return (
        MarketKdjBreadthState(
            calculation_status=_status(coverage),
            eligible_stock_count=eligible_count,
            calculated_stock_count=calculated_count,
            coverage=coverage,
            median_k=(
                median_k.quantize(TWO_DECIMALS, rounding=ROUND_HALF_UP)
                if median_k is not None
                else None
            ),
            oversold_count=oversold_count,
            oversold_share=_ratio(oversold_count, calculated_count),
            overbought_count=overbought_count,
            overbought_share=_ratio(overbought_count, calculated_count),
            bins=bins,
        ),
        sorted(sources),
    )


def _build_industries(
    rows: list[dict[str, Any]],
) -> tuple[
    list[MarketBollingerIndustryItem],
    Literal["ready", "partial", "unavailable"],
]:
    items: list[MarketBollingerIndustryItem] = []
    total_eligible = 0
    total_calculated = 0
    for row in rows:
        eligible = int(row["eligible_stock_count"])
        calculated = int(row["calculated_stock_count"])
        coverage = _ratio(calculated, eligible)
        total_eligible += eligible
        total_calculated += calculated
        available = (
            eligible >= INDUSTRY_MINIMUM_STOCKS
            and calculated >= INDUSTRY_MINIMUM_STOCKS
            and coverage >= INDUSTRY_MINIMUM_COVERAGE
        )
        items.append(
            MarketBollingerIndustryItem(
                name=str(row["industry"]),
                eligible_stock_count=eligible,
                calculated_stock_count=calculated,
                coverage=coverage,
                available=available,
                median_bandwidth=(
                    _decimal(row["median_bandwidth"]).quantize(
                        FOUR_DECIMALS,
                        rounding=ROUND_HALF_UP,
                    )
                    if row.get("median_bandwidth") is not None
                    else None
                ),
                median_bandwidth_percentile=(
                    _decimal(row["median_bandwidth_percentile"]).quantize(
                        FOUR_DECIMALS,
                        rounding=ROUND_HALF_UP,
                    )
                    if row.get("median_bandwidth_percentile") is not None
                    else None
                ),
                compression_share=(
                    _decimal(row["compression_share"]).quantize(
                        FOUR_DECIMALS,
                        rounding=ROUND_HALF_UP,
                    )
                    if row.get("compression_share") is not None
                    else None
                ),
                expansion_share=(
                    _decimal(row["expansion_share"]).quantize(
                        FOUR_DECIMALS,
                        rounding=ROUND_HALF_UP,
                    )
                    if row.get("expansion_share") is not None
                    else None
                ),
                median_bandwidth_change_5d=(
                    _decimal(row["median_bandwidth_change_5d"]).quantize(
                        FOUR_DECIMALS,
                        rounding=ROUND_HALF_UP,
                    )
                    if row.get("median_bandwidth_change_5d") is not None
                    else None
                ),
            )
        )
    items.sort(
        key=lambda item: (
            not item.available,
            item.median_bandwidth_percentile
            if item.median_bandwidth_percentile is not None
            else ONE,
            item.name,
        )
    )
    return items, _status(_ratio(total_calculated, total_eligible))


def build_market_technical_breadth(
    trade_date: date,
    kdj_rows: list[dict[str, Any]],
    industry_rows: list[dict[str, Any]],
) -> MarketTechnicalBreadthState:
    if not kdj_rows:
        raise MarketTechnicalBreadthError("尚无可用于技术广度计算的权威日线与复权数据")
    kdj, sources = _build_kdj(trade_date, kdj_rows)
    industries, bollinger_status = _build_industries(industry_rows)
    return MarketTechnicalBreadthState(
        trade_date=trade_date,
        price_sources=sources,
        kdj=kdj,
        bollinger_calculation_status=bollinger_status,
        industries=industries,
    )


class MarketTechnicalBreadthService:
    def __init__(self) -> None:
        self._cached: MarketTechnicalBreadthState | None = None
        self._lock = Lock()

    def snapshot(
        self,
        trade_date: date,
        kdj_loader: Callable[[], list[dict[str, Any]]],
        industry_loader: Callable[[], list[dict[str, Any]]],
    ) -> MarketTechnicalBreadthState:
        with self._lock:
            if (
                self._cached is not None
                and self._cached.trade_date == trade_date
            ):
                return self._cached
            result = build_market_technical_breadth(
                trade_date,
                kdj_loader(),
                industry_loader(),
            )
            self._cached = result
            return result
