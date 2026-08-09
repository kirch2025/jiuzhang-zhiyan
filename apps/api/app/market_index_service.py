from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

from .data_sources.base import DataSourceError, RawRow
from .data_sources.tdx import TdxAdapter
from .runtime_policy import MARKET_INDEX_CACHE_SECONDS
from .schemas import (
    MarketIndexHistoryPoint,
    MarketIndexTickerItem,
    MarketIndexTickerState,
)

INDEX_UNIVERSE: tuple[tuple[str, str], ...] = (
    ("000001.SH", "上证指数"),
    ("399001.SZ", "深证成指"),
    ("399006.SZ", "创业板指"),
    ("000300.SH", "沪深300"),
    ("000905.SH", "中证500"),
    ("000852.SH", "中证1000"),
    ("000688.SH", "科创50"),
    ("899050.BJ", "北证50"),
)

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def _decimal_series(row: RawRow, field: str) -> list[Decimal]:
    values = row.get(field)
    if not isinstance(values, list):
        raise DataSourceError(f"通达信指数行情缺少{field}序列")
    try:
        return [Decimal(str(value)) for value in values]
    except (InvalidOperation, ValueError) as exc:
        raise DataSourceError(f"通达信指数行情{field}格式无效") from exc


def _date_series(row: RawRow) -> list[datetime]:
    values = row.get("Date")
    if not isinstance(values, list):
        raise DataSourceError("通达信指数行情缺少Date序列")
    try:
        return [datetime.strptime(str(value), "%Y%m%d") for value in values]
    except ValueError as exc:
        raise DataSourceError("通达信指数行情Date格式无效") from exc


def _is_intraday(now: datetime, latest_date: datetime) -> bool:
    return (
        latest_date.date() == now.date()
        and now.weekday() < 5
        and time(9, 30) <= now.time() <= time(15, 0)
    )


class MarketIndexService:
    """Serve a short-lived, read-only TDX snapshot for important A-share indices."""

    def __init__(
        self,
        adapter: TdxAdapter | None = None,
        *,
        cache_ttl_seconds: float = MARKET_INDEX_CACHE_SECONDS,
    ) -> None:
        self._adapter = adapter or TdxAdapter()
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cache_deadline = 0.0
        self._cached: MarketIndexTickerState | None = None
        self._lock = Lock()

    def snapshot(self) -> MarketIndexTickerState:
        with self._lock:
            if self._cached is not None and monotonic() < self._cache_deadline:
                return self._cached

            rows = self._adapter.fetch_daily(
                [code for code, _ in INDEX_UNIVERSE],
                count=40,
                field_list=["Date", "Time", "Close"],
            )
            items: list[MarketIndexTickerItem] = []
            for code, name in INDEX_UNIVERSE:
                row = rows.get(code)
                if row is None or str(row.get("ErrorId", "0")) != "0":
                    continue
                try:
                    closes = _decimal_series(row, "Close")
                    dates = _date_series(row)
                except DataSourceError:
                    continue
                if len(closes) < 2 or len(dates) < 2 or closes[-2] == 0:
                    continue
                change = closes[-1] - closes[-2]
                items.append(
                    MarketIndexTickerItem(
                        code=code,
                        name=name,
                        price=closes[-1].quantize(Decimal("0.01")),
                        change=change.quantize(Decimal("0.01")),
                        change_pct=(change / closes[-2] * 100).quantize(Decimal("0.01")),
                        trade_date=dates[-1].date(),
                        history=[
                            MarketIndexHistoryPoint(
                                trade_date=trade_date.date(),
                                close=close.quantize(Decimal("0.01")),
                            )
                            for trade_date, close in zip(dates, closes, strict=False)
                        ],
                    )
                )

            if not items:
                raise DataSourceError("通达信未返回可用的重要指数行情")

            now = datetime.now(SHANGHAI_TZ)
            latest_date = max(item.trade_date for item in items)
            result = MarketIndexTickerState(
                status="ok" if len(items) == len(INDEX_UNIVERSE) else "partial",
                snapshot_type=(
                    "intraday"
                    if _is_intraday(
                        now,
                        datetime.combine(latest_date, time.min),
                    )
                    else "close"
                ),
                as_of=now,
                data_date=latest_date,
                requested_count=len(INDEX_UNIVERSE),
                received_count=len(items),
                items=items,
            )
            self._cached = result
            self._cache_deadline = monotonic() + self._cache_ttl_seconds
            return result
