from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from threading import Lock
from time import monotonic
from typing import Any

from .schemas import (
    MarketHeatmapIndustryItem,
    MarketHeatmapState,
    MarketHeatmapStockItem,
)


class MarketHeatmapError(RuntimeError):
    pass


class MarketHeatmapService:
    def __init__(self, *, cache_ttl_seconds: float = 55.0) -> None:
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cache_deadline = 0.0
        self._cached: MarketHeatmapState | None = None
        self._lock = Lock()

    def snapshot(
        self,
        row_loader: Callable[[], list[dict[str, Any]]],
    ) -> MarketHeatmapState:
        with self._lock:
            if self._cached is not None and monotonic() < self._cache_deadline:
                return self._cached
            result = build_market_heatmap(row_loader())
            self._cached = result
            self._cache_deadline = monotonic() + self._cache_ttl_seconds
            return result


def build_market_heatmap(rows: list[dict[str, Any]]) -> MarketHeatmapState:
    if not rows:
        raise MarketHeatmapError("尚无可用于市场热力图的权威日线和市值数据")

    grouped: dict[str, list[MarketHeatmapStockItem]] = defaultdict(list)
    unclassified = 0
    price_sources: set[str] = set()
    size_sources: set[str] = set()
    for row in rows:
        industry = str(row.get("industry") or "").strip()
        if not industry:
            industry = "未分类"
            unclassified += 1
        price_sources.add(str(row["price_source"]))
        size_sources.add(str(row["size_source"]))
        grouped[industry].append(
            MarketHeatmapStockItem(
                ts_code=str(row["ts_code"]),
                name=str(row["name"]),
                close=Decimal(row["close"]),
                pct_change=Decimal(row["pct_change"]),
                amount=Decimal(row["amount"]),
                circulating_market_value=Decimal(row["circulating_market_value"]),
            )
        )

    industries: list[MarketHeatmapIndustryItem] = []
    for industry, stocks in grouped.items():
        stocks.sort(key=lambda item: item.amount, reverse=True)
        industries.append(
            MarketHeatmapIndustryItem(
                name=industry,
                stock_count=len(stocks),
                amount=sum((item.amount for item in stocks), Decimal("0")),
                circulating_market_value=sum(
                    (item.circulating_market_value for item in stocks),
                    Decimal("0"),
                ),
                stocks=stocks,
            )
        )
    industries.sort(key=lambda item: item.amount, reverse=True)

    return MarketHeatmapState(
        trade_date=rows[0]["trade_date"],
        latest_price_date=rows[0]["latest_price_date"],
        latest_size_date=rows[0]["latest_size_date"],
        latest_inputs_aligned=(
            rows[0]["trade_date"] == rows[0]["latest_price_date"]
            and rows[0]["trade_date"] == rows[0]["latest_size_date"]
        ),
        stock_count=sum(item.stock_count for item in industries),
        industry_count=len(industries),
        unclassified_stock_count=unclassified,
        price_sources=sorted(price_sources),
        size_sources=sorted(size_sources),
        industries=industries,
    )
