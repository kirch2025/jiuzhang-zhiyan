from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from threading import Lock
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

from .config_store import EncryptedBootstrapStore
from .data_sources.akshare import AkshareAdapter
from .data_sources.base import DataSourceError, RawRow
from .data_sources.tdx import TdxAdapter
from .data_sources.tushare import TushareAdapter
from .database import open_database
from .intraday_market_scheduler import market_session
from .migrations import apply_migrations
from .trading_activity_service import load_trading_activity_contexts

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
TARGET_CACHE_SECONDS = 60.0
TRADING_ACTIVITY_CACHE_SECONDS = 60.0
TARGET_STALE_AFTER_SECONDS = 90
TDX_RETRY_SECONDS = 15.0
TUSHARE_RETRY_SECONDS = 60.0
TUSHARE_PERMISSION_RETRY_SECONDS = 3600.0
AKSHARE_RETRY_SECONDS = 30.0
MAX_TARGET_SECURITIES = 100
ZERO = Decimal("0")
HUNDRED = Decimal("100")


class TargetQuoteError(RuntimeError):
    pass


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _series(row: RawRow, name: str) -> list[Any]:
    value = row.get(name)
    return value if isinstance(value, list) else []


def _event_time(
    date_value: Any,
    time_value: Any,
    received_at: datetime,
) -> datetime | None:
    date_digits = "".join(character for character in str(date_value or "") if character.isdigit())
    time_digits = "".join(character for character in str(time_value or "") if character.isdigit())
    if not time_digits or int(time_digits) == 0:
        return None
    if len(time_digits) >= 13:
        return datetime.fromtimestamp(int(time_digits[:13]) / 1000, SHANGHAI_TZ)
    if len(time_digits) == 10 and time_digits.startswith(("1", "2")):
        return datetime.fromtimestamp(int(time_digits), SHANGHAI_TZ)
    if len(date_digits) < 8:
        date_digits = received_at.strftime("%Y%m%d")
    hhmmss = (
        time_digits[-4:].zfill(4) + "00"
        if len(time_digits) <= 4
        else time_digits[-6:].zfill(6)
    )
    try:
        parsed = datetime.strptime(date_digits[:8] + hhmmss, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return parsed.replace(tzinfo=SHANGHAI_TZ)


def _parse_quote(ts_code: str, row: RawRow, received_at: datetime) -> dict[str, Any] | None:
    dates = [str(value).replace("-", "") for value in _series(row, "Date")]
    closes = [_decimal(value) for value in _series(row, "Close")]
    if len(dates) < 2 or len(closes) < 2:
        return None
    price = closes[-1]
    previous_close = closes[-2]
    if price is None or price <= ZERO or previous_close is None or previous_close <= ZERO:
        return None

    def latest(name: str) -> Decimal | None:
        values = _series(row, name)
        return _decimal(values[-1]) if values else None

    open_price = latest("Open")
    high_price = latest("High")
    low_price = latest("Low")
    volume = latest("Volume")
    amount = latest("Amount")
    if volume is None or volume < ZERO or amount is None or amount < ZERO:
        return None
    if not all(value is not None and value > ZERO for value in (open_price, high_price, low_price)):
        open_price = high_price = low_price = None
    elif (
        low_price is not None
        and high_price is not None
        and open_price is not None
        and (
            low_price > min(open_price, price)
            or high_price < max(open_price, price)
            or low_price > high_price
        )
    ):
        open_price = high_price = low_price = None
    elif (
        low_price is not None
        and high_price is not None
        and open_price is not None
        and (
            low_price > min(open_price, price)
            or high_price < max(open_price, price)
            or low_price > high_price
        )
    ):
        open_price = high_price = low_price = None
    normalized_amount = amount * Decimal("10000")
    vwap = (
        (normalized_amount / volume).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        if volume > ZERO
        else None
    )
    try:
        trade_date = datetime.strptime(dates[-1], "%Y%m%d").date()
    except ValueError:
        return None
    times = _series(row, "Time")
    source_event_time = _event_time(
        dates[-1],
        times[-1] if times else None,
        received_at,
    )
    return {
        "ts_code": ts_code,
        "trade_date": trade_date,
        # captured_at is retained for API compatibility.  Freshness is never
        # inferred from it when the upstream did not expose an event time.
        "captured_at": source_event_time or received_at,
        "source_event_time": source_event_time,
        "received_at": received_at,
        "price": price,
        "previous_close": previous_close,
        "open": open_price,
        "high": high_price,
        "low": low_price,
        "pct_change": ((price / previous_close - Decimal("1")) * HUNDRED).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        ),
        "volume": volume,
        # The local TDX receiver returns Amount in ten-thousand CNY.
        "amount": normalized_amount,
        "vwap": vwap,
        "source": "tdx",
        "source_priority": 1,
        "fallback": False,
        "quality_status": "valid",
    }


def _provider_captured_at(value: Any, checked_at: datetime) -> datetime | None:
    text = str(value or "").strip()
    digits = "".join(character for character in text if character.isdigit())
    if text.isdigit() and len(digits) >= 13:
        return datetime.fromtimestamp(int(digits[:13]) / 1000, SHANGHAI_TZ)
    if text.isdigit() and len(digits) == 10 and digits.startswith(("1", "2")):
        return datetime.fromtimestamp(int(digits), SHANGHAI_TZ)
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%H:%M:%S"):
        try:
            parsed = datetime.strptime(text, pattern)
        except ValueError:
            continue
        if pattern == "%H:%M:%S":
            parsed = datetime.combine(checked_at.date(), parsed.time())
        return parsed.replace(tzinfo=SHANGHAI_TZ)
    return None


def _parse_provider_quote(
    row: RawRow,
    *,
    checked_at: datetime,
    source: str,
    source_priority: int,
) -> dict[str, Any] | None:
    ts_code = str(row.get("ts_code") or row.get("code") or "").upper()
    price = _decimal(row.get("close"))
    previous_close = _decimal(row.get("pre_close"))
    volume = _decimal(row.get("vol"))
    amount = _decimal(row.get("amount"))
    if (
        not ts_code
        or price is None
        or price <= ZERO
        or previous_close is None
        or previous_close <= ZERO
        or volume is None
        or volume < ZERO
        or amount is None
        or amount < ZERO
    ):
        return None
    if str(row.get("volume_unit") or "share") == "hand":
        volume *= HUNDRED
    open_price = _decimal(row.get("open"))
    high_price = _decimal(row.get("high"))
    low_price = _decimal(row.get("low"))
    if not all(value is not None and value > ZERO for value in (open_price, high_price, low_price)):
        open_price = high_price = low_price = None
    source_event_time = _provider_captured_at(row.get("trade_time"), checked_at)
    pct_change = _decimal(row.get("pct_chg"))
    if pct_change is None:
        pct_change = ((price / previous_close - Decimal("1")) * HUNDRED).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )
    vwap = (
        (amount / volume).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        if volume > ZERO
        else None
    )
    return {
        "ts_code": ts_code,
        "trade_date": (source_event_time or checked_at).date(),
        "captured_at": source_event_time or checked_at,
        "source_event_time": source_event_time,
        "received_at": checked_at,
        "price": price,
        "previous_close": previous_close,
        "open": open_price,
        "high": high_price,
        "low": low_price,
        "pct_change": pct_change,
        "volume": volume,
        "amount": amount,
        "vwap": vwap,
        "source": str(row.get("provider") or source),
        "source_priority": source_priority,
        "fallback": source_priority > 1,
        "quality_status": "valid",
    }


class TargetQuoteService:
    """Bounded on-demand quotes for positions, screener Top50 and an open security drawer."""

    def __init__(
        self,
        adapter: TdxAdapter | None = None,
        *,
        cache_seconds: float = TARGET_CACHE_SECONDS,
        tushare_adapter: TushareAdapter | None = None,
        akshare_adapter: AkshareAdapter | None = None,
        enable_external_fallback: bool = False,
    ) -> None:
        self._adapter = adapter or TdxAdapter(timeout_seconds=2.5)
        self._tushare_adapter = tushare_adapter
        self._akshare_adapter = akshare_adapter or AkshareAdapter()
        self._enable_external_fallback = enable_external_fallback
        self._cache_seconds = cache_seconds
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._activity_cache: dict[str, tuple[float, object, dict[str, Any]]] = {}
        self._retry_after = {"tdx": 0.0, "tushare": 0.0, "akshare": 0.0}
        self._lock = Lock()
        self._activity_lock = Lock()

    @staticmethod
    def _remember(
        cache: dict[str, tuple[float, dict[str, Any]]],
        fresh: dict[str, dict[str, Any]],
        quote: dict[str, Any] | None,
    ) -> None:
        if quote is None:
            return
        code = str(quote["ts_code"])
        fresh[code] = quote
        cache[code] = (monotonic(), dict(quote))

    def _fetch_tushare(
        self,
        store: EncryptedBootstrapStore,
        codes: list[str],
        checked_at: datetime,
    ) -> list[RawRow]:
        adapter = self._tushare_adapter
        if adapter is None:
            config = store.raw_data_sources() or {}
            token = str(config.get("tushare_token") or "")
            if not token:
                raise DataSourceError("Tushare实时行情未配置Token")
            adapter = TushareAdapter(token, timeout_seconds=3.0, max_attempts=1)
        return adapter.fetch_realtime_quotes(codes)

    @staticmethod
    def _freshness_seconds(source_priority: int) -> int:
        return TARGET_STALE_AFTER_SECONDS if source_priority in {1, 2, 3} else 0

    def _cache_ttl(self, _quote: dict[str, Any]) -> float:
        return self._cache_seconds

    def _time_state(
        self,
        quote: dict[str, Any],
        *,
        checked_at: datetime,
        session: str,
    ) -> dict[str, Any]:
        event_time = quote.get("source_event_time")
        received_at = quote.get("received_at") or quote.get("captured_at")
        if not isinstance(event_time, datetime):
            return {
                "status": "stale",
                "freshness_status": "unverified",
                "age_seconds": None,
                "transport_latency_ms": None,
            }
        if event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=SHANGHAI_TZ)
        if isinstance(received_at, datetime) and received_at.tzinfo is None:
            received_at = received_at.replace(tzinfo=SHANGHAI_TZ)
        if event_time > checked_at.replace(microsecond=0) and (
            event_time - checked_at
        ).total_seconds() > 5:
            return {
                "status": "stale",
                "freshness_status": "unverified",
                "age_seconds": 0,
                "transport_latency_ms": None,
            }
        age_seconds = max(0, int((checked_at - event_time).total_seconds()))
        transport_latency_ms = (
            max(0, int((received_at - event_time).total_seconds() * 1000))
            if isinstance(received_at, datetime)
            else None
        )
        if event_time.date() != checked_at.date():
            return {
                "status": "stale",
                "freshness_status": "stale",
                "age_seconds": age_seconds,
                "transport_latency_ms": transport_latency_ms,
            }
        if session == "lunch":
            return {
                "status": "ready",
                "freshness_status": "frozen",
                "age_seconds": age_seconds,
                "transport_latency_ms": transport_latency_ms,
            }
        if session == "closed":
            return {
                "status": "ready",
                "freshness_status": "closed",
                "age_seconds": age_seconds,
                "transport_latency_ms": transport_latency_ms,
            }
        if session == "preopen":
            return {
                "status": "ready",
                "freshness_status": "preopen",
                "age_seconds": age_seconds,
                "transport_latency_ms": transport_latency_ms,
            }
        priority = int(quote.get("source_priority") or 99)
        threshold = self._freshness_seconds(priority)
        if threshold == 0 or age_seconds > threshold:
            return {
                "status": "stale",
                "freshness_status": "stale",
                "age_seconds": age_seconds,
                "transport_latency_ms": transport_latency_ms,
            }
        return {
            "status": "ready",
            "freshness_status": (
                "realtime" if priority == 1 and age_seconds <= 5 else "delayed"
            ),
            "age_seconds": age_seconds,
            "transport_latency_ms": transport_latency_ms,
        }

    def _eligible(
        self,
        quote: dict[str, Any],
        *,
        checked_at: datetime,
        session: str,
    ) -> bool:
        return bool(
            self._time_state(
                quote,
                checked_at=checked_at,
                session=session,
            )["status"]
            == "ready"
        )

    @staticmethod
    def _normalize(codes: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(code.strip().upper() for code in codes if code.strip()))
        if not normalized:
            raise TargetQuoteError("至少需要一个证券代码")
        if len(normalized) > MAX_TARGET_SECURITIES:
            raise TargetQuoteError("单次实时行情最多允许100只证券")
        return normalized

    def snapshot(
        self,
        store: EncryptedBootstrapStore,
        codes: list[str],
        *,
        now: datetime | None = None,
        include_trading_activity: bool = False,
    ) -> dict[str, Any]:
        requested = self._normalize(codes)
        checked_at = now or datetime.now(SHANGHAI_TZ)
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=SHANGHAI_TZ)
        session = market_session(checked_at)
        started = monotonic()
        cache_hit_count = 0
        source_errors: list[str] = []

        with self._lock:
            fresh: dict[str, dict[str, Any]] = {}
            provisional: dict[str, dict[str, Any]] = {}
            missing: list[str] = []
            point = monotonic()
            for code in requested:
                cached = self._cache.get(code)
                cached_item = dict(cached[1]) if cached else None
                if (
                    cached
                    and cached_item is not None
                    and point - cached[0] <= self._cache_ttl(cached_item)
                    and self._eligible(
                        cached_item,
                        checked_at=checked_at,
                        session=session,
                    )
                ):
                    fresh[code] = cached_item
                    cache_hit_count += 1
                else:
                    if cached_item is not None:
                        provisional[code] = cached_item
                    missing.append(code)

            if missing and point >= self._retry_after["tdx"]:
                try:
                    raw = self._adapter.fetch_market_data(
                        missing,
                        period="1d",
                        count=2,
                        field_list=[
                            "Date",
                            "Time",
                            "Open",
                            "High",
                            "Low",
                            "Close",
                            "Volume",
                            "Amount",
                        ],
                        fill_data=False,
                    )
                    received_at = checked_at
                    for code in missing:
                        quote = _parse_quote(code, raw.get(code, {}), received_at)
                        if quote is None:
                            continue
                        self._cache[code] = (monotonic(), dict(quote))
                        if self._eligible(
                            quote,
                            checked_at=checked_at,
                            session=session,
                        ):
                            fresh[code] = quote
                        else:
                            provisional[code] = quote
                except DataSourceError as exc:
                    source_errors.append(f"TDX: {exc}")
                    self._retry_after["tdx"] = monotonic() + TDX_RETRY_SECONDS

            missing = [code for code in requested if code not in fresh]
            if (
                missing
                and self._enable_external_fallback
                and point >= self._retry_after["tushare"]
            ):
                try:
                    rows = self._fetch_tushare(store, missing, checked_at)
                    for row in rows:
                        quote = _parse_provider_quote(
                            row,
                            checked_at=checked_at,
                            source="tushare",
                            source_priority=2,
                        )
                        if quote is None:
                            continue
                        code = str(quote["ts_code"])
                        if self._eligible(
                            quote,
                            checked_at=checked_at,
                            session=session,
                        ):
                            self._remember(self._cache, fresh, quote)
                        elif code not in provisional:
                            provisional[code] = quote
                except DataSourceError as exc:
                    source_errors.append(f"Tushare: {exc}")
                    retry_seconds = (
                        TUSHARE_PERMISSION_RETRY_SECONDS
                        if "40203" in str(exc)
                        else TUSHARE_RETRY_SECONDS
                    )
                    self._retry_after["tushare"] = monotonic() + retry_seconds

            missing = [code for code in requested if code not in fresh]
            if (
                missing
                and self._enable_external_fallback
                and point >= self._retry_after["akshare"]
            ):
                try:
                    rows = self._akshare_adapter.fetch_realtime_quotes(missing)
                    for row in rows:
                        quote = _parse_provider_quote(
                            row,
                            checked_at=checked_at,
                            source="akshare",
                            source_priority=3,
                        )
                        if quote is None:
                            continue
                        code = str(quote["ts_code"])
                        if self._eligible(
                            quote,
                            checked_at=checked_at,
                            session=session,
                        ):
                            self._remember(self._cache, fresh, quote)
                        elif code not in provisional:
                            provisional[code] = quote
                except DataSourceError as exc:
                    source_errors.append(f"AKShare: {exc}")
                    self._retry_after["akshare"] = monotonic() + AKSHARE_RETRY_SECONDS

            unresolved = [code for code in requested if code not in fresh]
            for code in unresolved:
                if code in provisional:
                    fresh[code] = provisional[code]
            unresolved = [code for code in requested if code not in fresh]
            if unresolved:
                for item in self._stored_fallback(store, unresolved):
                    fresh[item["ts_code"]] = item

        limits = self._limits(store, list(fresh.values()))
        items: list[dict[str, Any]] = []
        for code in requested:
            quote_item = fresh.get(code)
            if quote_item is None:
                continue
            next_item = dict(quote_item)
            time_state = self._time_state(
                next_item,
                checked_at=checked_at,
                session=session,
            )
            limit = limits.get((code, next_item["trade_date"]), {})
            next_item.update(
                {
                    **time_state,
                    "up_limit": limit.get("up_limit"),
                    "down_limit": limit.get("down_limit"),
                    "limit_source": limit.get("source"),
                }
            )
            items.append(next_item)

        if include_trading_activity and items:
            activity_by_code: dict[str, dict[str, Any]] = {}
            activity_missing: list[dict[str, Any]] = []
            activity_point = monotonic()
            with self._activity_lock:
                for item in items:
                    code = str(item["ts_code"])
                    cached_activity = self._activity_cache.get(code)
                    if (
                        cached_activity
                        and cached_activity[1] == item["trade_date"]
                        and activity_point - cached_activity[0]
                        <= TRADING_ACTIVITY_CACHE_SECONDS
                    ):
                        activity_by_code[code] = dict(cached_activity[2])
                    else:
                        activity_missing.append(item)
            if activity_missing:
                calculated = load_trading_activity_contexts(
                    store,
                    activity_missing,
                    session=session,
                    checked_at=checked_at,
                )
                activity_by_code.update(calculated)
                with self._activity_lock:
                    for code, activity in calculated.items():
                        matching = next(
                            item for item in activity_missing if item["ts_code"] == code
                        )
                        self._activity_cache[code] = (
                            activity_point,
                            matching["trade_date"],
                            dict(activity),
                        )
            for item in items:
                item["trading_activity"] = activity_by_code.get(str(item["ts_code"]))

        if not items:
            status = "unavailable"
        elif len(items) < len(requested) or any(item["status"] != "ready" for item in items):
            status = "partial"
        else:
            status = "ready"
        return {
            "status": status,
            "session": session,
            "captured_at": max((item["captured_at"] for item in items), default=None),
            "requested_count": len(requested),
            "received_count": len(items),
            "cache_hit_count": cache_hit_count,
            "latency_ms": int((monotonic() - started) * 1000),
            "realtime_count": sum(
                1 for item in items if item["freshness_status"] == "realtime"
            ),
            "delayed_count": sum(
                1 for item in items if item["freshness_status"] == "delayed"
            ),
            "unverified_count": sum(
                1 for item in items if item["freshness_status"] == "unverified"
            ),
            "stale_count": sum(
                1 for item in items if item["status"] == "stale"
            ),
            "source_priority": ["tdx", "tushare", "akshare", "stored_snapshot"],
            "source_error": "；".join(source_errors) or None,
            "refresh_after_seconds": 60,
            "items": items,
            "evidence_boundary": (
                "目标证券行情按一分钟节奏先请求通达信；只有来源事件时间、当前交易日和90秒时效门禁均通过时才标记可用。"
                "通达信时间证据不足时依次尝试Tushare与AKShare，落库快照始终标记过期。"
                "量比、换手率与分位证据采用一分钟缓存，避免重复扫描历史及行业截面。"
                "该行情用于人工观察与交易门禁，不改写权威日线、因子、模型排名或自动创建订单。"
            ),
        }

    @staticmethod
    def _stored_fallback(
        store: EncryptedBootstrapStore,
        codes: list[str],
    ) -> list[dict[str, Any]]:
        if not codes:
            return []
        with open_database(store) as connection:
            apply_migrations(connection)
            rows = connection.execute(
                """
                select ts_code, trade_date, captured_at, source_event_time,
                       received_at, transport_latency_ms, freshness_status,
                       price, previous_close,
                       open, high, low, pct_change, volume, amount, source,
                       quality_status
                from intraday_market_quote_current
                where ts_code=any(%s) and quality_status='valid'
                """,
                (codes,),
            ).fetchall()
        return [
            {
                **dict(row),
                "source": str(row["source"]),
                "source_priority": 99,
                "fallback": True,
            }
            for row in rows
        ]

    @staticmethod
    def _limits(
        store: EncryptedBootstrapStore,
        items: list[dict[str, Any]],
    ) -> dict[tuple[str, Any], dict[str, Any]]:
        pairs = {(str(item["ts_code"]), item["trade_date"]) for item in items}
        if not pairs:
            return {}
        codes = sorted({code for code, _ in pairs})
        dates = sorted({trade_date for _, trade_date in pairs})
        with open_database(store) as connection:
            apply_migrations(connection)
            rows = connection.execute(
                """
                select ts_code, trade_date, up_limit, down_limit, source
                from daily_price_limit
                where ts_code=any(%s) and trade_date=any(%s)
                  and quality_status='valid'
                """,
                (codes, dates),
            ).fetchall()
        return {(str(row["ts_code"]), row["trade_date"]): dict(row) for row in rows}


target_quote_service = TargetQuoteService(enable_external_fallback=True)
