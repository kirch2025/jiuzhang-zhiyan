from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest

from app.data_sources.akshare import AkshareAdapter
from app.data_sources.base import DataSourceError
from app.data_sources.tdx import TdxAdapter
from app.data_sources.tushare import TushareAdapter
from app.schemas import TargetQuoteBatchState
from app.target_quote_service import TargetQuoteService

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


class FakeTdxAdapter:
    def __init__(self, *, failing: bool = False) -> None:
        self.calls = 0
        self.failing = failing
        self.last_options: dict[str, Any] = {}

    def fetch_market_data(
        self,
        stock_list: list[str],
        **options: Any,
    ) -> dict[str, dict[str, Any]]:
        self.calls += 1
        self.last_options = options
        if self.failing:
            raise DataSourceError("tdx unavailable")
        return {
            code: {
                "Date": ["2026-08-11", "2026-08-12"],
                "Time": ["0", "100000"],
                "Open": ["10.00", "10.20"],
                "High": ["10.20", "10.60"],
                "Low": ["9.90", "10.10"],
                "Close": ["10.10", "10.50"],
                "Volume": ["1000", "2000"],
                "Amount": ["1.01", "2.10"],
            }
            for code in stock_list
        }


class FakeRealtimeAdapter:
    def __init__(self, *, source: str, failing: bool = False) -> None:
        self.source = source
        self.failing = failing
        self.calls = 0

    def fetch_realtime_quotes(self, stock_list: list[str]) -> list[dict[str, Any]]:
        self.calls += 1
        if self.failing:
            raise DataSourceError(f"{self.source} unavailable")
        return [
            {
                "ts_code": code,
                "close": "10.50",
                "pre_close": "10.10",
                "open": "10.20",
                "high": "10.60",
                "low": "10.10",
                "vol": "2000",
                "amount": "21000",
                "pct_chg": "3.960396",
                "trade_time": "2026-08-12 10:00:00",
                "provider": self.source,
                "volume_unit": "share",
            }
            for code in stock_list
        ]


def test_target_quotes_use_tdx_and_two_second_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = FakeTdxAdapter()
    service = TargetQuoteService(adapter=cast(TdxAdapter, adapter), cache_seconds=2)
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])
    now = datetime(2026, 8, 12, 10, 0, tzinfo=SHANGHAI_TZ)

    first = service.snapshot(cast(Any, object()), ["600000.SH"], now=now)
    second = service.snapshot(cast(Any, object()), ["600000.SH"], now=now)

    assert adapter.calls == 1
    assert first["status"] == "ready"
    assert first["items"][0]["price"] == pytest.approx(10.5)
    assert str(first["items"][0]["amount"]) == "21000.00"
    assert str(first["items"][0]["vwap"]) == "10.500000"
    assert first["items"][0]["source_priority"] == 1
    assert first["items"][0]["freshness_status"] == "realtime"
    assert first["items"][0]["source_event_time"] == now
    assert adapter.last_options["fill_data"] is False
    assert "Time" in adapter.last_options["field_list"]
    assert second["cache_hit_count"] == 1
    assert TargetQuoteBatchState.model_validate(first).items[0].freshness_status == "realtime"


def test_target_quotes_default_to_one_minute_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeTdxAdapter()
    service = TargetQuoteService(adapter=cast(TdxAdapter, adapter))
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])
    first_at = datetime(2026, 8, 12, 10, 0, tzinfo=SHANGHAI_TZ)

    first = service.snapshot(cast(Any, object()), ["600000.SH"], now=first_at)
    cached = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=first_at + timedelta(seconds=59),
    )

    assert adapter.calls == 1
    assert first["refresh_after_seconds"] == 60
    assert cached["cache_hit_count"] == 1
    assert cached["items"][0]["status"] == "ready"
    assert cached["items"][0]["freshness_status"] == "delayed"
    assert cached["items"][0]["age_seconds"] == 59


def test_target_quotes_only_load_activity_when_explicitly_requested(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeTdxAdapter()
    service = TargetQuoteService(adapter=cast(TdxAdapter, adapter), cache_seconds=2)
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])
    calls: list[list[dict[str, Any]]] = []

    def fake_activity(_store: Any, items: list[dict[str, Any]], **_: Any) -> dict[str, Any]:
        calls.append(items)
        return {"600000.SH": {"status": "ready"}}

    monkeypatch.setattr("app.target_quote_service.load_trading_activity_contexts", fake_activity)
    now = datetime(2026, 8, 12, 10, 0, tzinfo=SHANGHAI_TZ)

    lightweight = service.snapshot(cast(Any, object()), ["600000.SH"], now=now)
    enriched = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=now,
        include_trading_activity=True,
    )
    cached_enriched = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=now + timedelta(seconds=3),
        include_trading_activity=True,
    )

    assert len(calls) == 1
    assert calls[0][0]["ts_code"] == "600000.SH"
    assert "trading_activity" not in lightweight["items"][0]
    assert enriched["items"][0]["trading_activity"] == {"status": "ready"}
    assert cached_enriched["items"][0]["trading_activity"] == {"status": "ready"}


def test_target_quotes_mark_stored_fallback_stale_during_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = FakeTdxAdapter(failing=True)
    service = TargetQuoteService(adapter=cast(TdxAdapter, adapter))
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(
        service,
        "_stored_fallback",
        lambda _store, _codes: [
            {
                "ts_code": "600000.SH",
                "trade_date": datetime(2026, 8, 12).date(),
                "captured_at": datetime(2026, 8, 12, 9, 59, 40, tzinfo=SHANGHAI_TZ),
                "price": "10.40",
                "previous_close": "10.10",
                "open": "10.20",
                "high": "10.50",
                "low": "10.10",
                "pct_change": "2.970297",
                "volume": "1800",
                "amount": "18000",
                "vwap": "10.00",
                "source": "tdx",
                "source_priority": 99,
                "fallback": True,
                "quality_status": "valid",
            }
        ],
    )

    state = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=datetime(2026, 8, 12, 10, 0, tzinfo=SHANGHAI_TZ),
    )

    assert state["status"] == "partial"
    assert state["source_error"] == "TDX: tdx unavailable"
    assert state["items"][0]["status"] == "stale"
    assert state["items"][0]["fallback"] is True


def test_target_quotes_fall_back_to_tushare_without_marking_fresh_quote_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tdx = FakeTdxAdapter(failing=True)
    tushare = FakeRealtimeAdapter(source="tushare")
    akshare = FakeRealtimeAdapter(source="akshare_sina")
    service = TargetQuoteService(
        adapter=cast(TdxAdapter, tdx),
        tushare_adapter=cast(TushareAdapter, tushare),
        akshare_adapter=cast(AkshareAdapter, akshare),
        enable_external_fallback=True,
    )
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])

    state = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=datetime(2026, 8, 12, 10, 0, 30, tzinfo=SHANGHAI_TZ),
    )

    assert state["status"] == "ready"
    assert state["source_error"] == "TDX: tdx unavailable"
    assert state["items"][0]["source"] == "tushare"
    assert state["items"][0]["source_priority"] == 2
    assert state["items"][0]["age_seconds"] == 30
    assert state["items"][0]["freshness_status"] == "delayed"
    assert tushare.calls == 1
    assert akshare.calls == 0


def test_target_quotes_fall_back_to_akshare_after_tushare_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tdx = FakeTdxAdapter(failing=True)
    tushare = FakeRealtimeAdapter(source="tushare", failing=True)
    akshare = FakeRealtimeAdapter(source="akshare_sina")
    service = TargetQuoteService(
        adapter=cast(TdxAdapter, tdx),
        tushare_adapter=cast(TushareAdapter, tushare),
        akshare_adapter=cast(AkshareAdapter, akshare),
        enable_external_fallback=True,
    )
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])

    state = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=datetime(2026, 8, 12, 10, 0, 30, tzinfo=SHANGHAI_TZ),
    )

    assert state["status"] == "ready"
    assert state["source_error"] == "TDX: tdx unavailable；Tushare: tushare unavailable"
    assert state["items"][0]["source"] == "akshare_sina"
    assert state["items"][0]["source_priority"] == 3
    assert state["items"][0]["status"] == "ready"
    assert state["items"][0]["freshness_status"] == "delayed"
    assert akshare.calls == 1


def test_target_quotes_reject_tdx_without_event_time_and_use_verifiable_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tdx = FakeTdxAdapter()
    tushare = FakeRealtimeAdapter(source="tushare")
    service = TargetQuoteService(
        adapter=cast(TdxAdapter, tdx),
        tushare_adapter=cast(TushareAdapter, tushare),
        enable_external_fallback=True,
    )
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])
    original_fetch = tdx.fetch_market_data

    def no_event_time(stock_list: list[str], **options: Any) -> dict[str, dict[str, Any]]:
        payload = original_fetch(stock_list, **options)
        for row in payload.values():
            row["Time"] = ["0", "0"]
        return payload

    monkeypatch.setattr(tdx, "fetch_market_data", no_event_time)
    now = datetime(2026, 8, 12, 10, 0, tzinfo=SHANGHAI_TZ)

    state = service.snapshot(cast(Any, object()), ["600000.SH"], now=now)

    assert state["status"] == "ready"
    assert state["items"][0]["source"] == "tushare"
    assert state["items"][0]["source_event_time"] == now
    assert state["unverified_count"] == 0


def test_target_quotes_never_treat_missing_provider_time_as_fresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tdx = FakeTdxAdapter(failing=True)
    tushare = FakeRealtimeAdapter(source="tushare")
    akshare = FakeRealtimeAdapter(source="akshare_sina")
    service = TargetQuoteService(
        adapter=cast(TdxAdapter, tdx),
        tushare_adapter=cast(TushareAdapter, tushare),
        akshare_adapter=cast(AkshareAdapter, akshare),
        enable_external_fallback=True,
    )
    monkeypatch.setattr(service, "_limits", lambda _store, _items: {})
    monkeypatch.setattr(service, "_stored_fallback", lambda _store, _codes: [])
    original_tushare = tushare.fetch_realtime_quotes
    original_akshare = akshare.fetch_realtime_quotes

    def without_time(
        original: Any,
        stock_list: list[str],
    ) -> list[dict[str, Any]]:
        rows = original(stock_list)
        for row in rows:
            row.pop("trade_time", None)
        return rows

    monkeypatch.setattr(
        tushare,
        "fetch_realtime_quotes",
        lambda stock_list: without_time(original_tushare, stock_list),
    )
    monkeypatch.setattr(
        akshare,
        "fetch_realtime_quotes",
        lambda stock_list: without_time(original_akshare, stock_list),
    )

    state = service.snapshot(
        cast(Any, object()),
        ["600000.SH"],
        now=datetime(2026, 8, 12, 10, 0, 30, tzinfo=SHANGHAI_TZ),
    )

    assert state["status"] == "partial"
    assert state["items"][0]["status"] == "stale"
    assert state["items"][0]["freshness_status"] == "unverified"
    assert state["items"][0]["age_seconds"] is None
    assert state["unverified_count"] == 1
