from datetime import date, timedelta
from decimal import Decimal

import httpx
import pandas as pd
import pytest

from app.data_sources.akshare import AkshareAdapter
from app.data_sources.base import DataSourceError
from app.data_sources.router import DataSourceFailoverError, DataSourceRouter
from app.data_sources.tdx import TdxAdapter
from app.data_sync import FoundationSyncService


def test_router_switches_tdx_to_tushare_and_records_attempts() -> None:
    called: list[str] = []
    router = DataSourceRouter(["tdx", "tushare", "akshare"])

    def tdx() -> list[dict[str, object]]:
        called.append("tdx")
        raise RuntimeError("collector unavailable")

    def tushare() -> list[dict[str, object]]:
        called.append("tushare")
        return [{"ts_code": "000001.SZ"}]

    result = router.fetch(
        "daily_bar",
        {"tdx": tdx, "tushare": tushare, "akshare": lambda: []},
    )

    assert result.source == "tushare"
    assert result.switched is True
    assert called == ["tdx", "tushare"]
    assert [attempt.status for attempt in result.attempts] == [
        "failed",
        "selected",
    ]


def test_router_circuit_breaker_is_scoped_to_dataset() -> None:
    calls: list[str] = []
    router = DataSourceRouter(["tdx", "tushare", "akshare"])

    with pytest.raises(DataSourceFailoverError):
        router.fetch(
            "daily_bar",
            {"tdx": lambda: (_ for _ in ()).throw(RuntimeError("down"))},
        )

    result = router.fetch(
        "trade_calendar",
        {"tdx": lambda: calls.append("tdx") or [{"cal_date": "20260731"}]},
    )

    assert result.source == "tdx"
    assert calls == ["tdx"]


def test_router_switches_when_primary_fails_quality_validator() -> None:
    router = DataSourceRouter(["tdx", "tushare", "akshare"])

    def validate(rows: list[dict[str, object]]) -> None:
        if rows[0].get("close") is None:
            raise DataSourceError("missing close")

    result = router.fetch(
        "daily_bar",
        {
            "tdx": lambda: [{"close": None}],
            "tushare": lambda: [{"close": 10.2}],
        },
        validator=validate,
    )

    assert result.source == "tushare"
    assert [attempt.status for attempt in result.attempts] == [
        "failed",
        "selected",
    ]


def test_tdx_daily_bar_adapter_maps_base_units_to_raw_contract() -> None:
    adapter = TdxAdapter(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "result": {
                        "ErrorId": 0,
                        "Value": {
                            "000001.SZ": {
                                "Date": ["20260731"],
                                "Open": ["10.00"],
                                "High": ["10.50"],
                                "Low": ["9.90"],
                                "Close": ["10.20"],
                                "LastClose": ["10.00"],
                                "Volume": [10000],
                                "Amount": ["10.2"],
                            }
                        },
                    }
                },
            )
        )
    )

    rows = adapter.fetch_daily_bars(["000001.SZ"], date(2026, 7, 31))

    assert len(rows) == 1
    assert str(rows[0]["vol"]) == "100"
    assert Decimal(str(rows[0]["amount"])) == Decimal("102")
    assert str(rows[0]["pct_chg"]) == "2.00"


def test_daily_bar_route_rejects_missing_authoritative_return_fields() -> None:
    row = {
        "ts_code": "000001.SZ",
        "trade_date": "20260731",
        "open": "10.00",
        "high": "10.50",
        "low": "9.90",
        "close": "10.20",
        "pre_close": None,
        "change": None,
        "pct_chg": None,
        "vol": "100",
        "amount": "102",
    }

    with pytest.raises(DataSourceError, match="昨收与涨跌幅完整性门禁未通过"):
        FoundationSyncService._validate_daily_routed_rows([row], 1)


def test_daily_bar_route_accepts_complete_authoritative_return_fields() -> None:
    row = {
        "ts_code": "000001.SZ",
        "trade_date": "20260731",
        "open": "10.00",
        "high": "10.50",
        "low": "9.90",
        "close": "10.20",
        "pre_close": "10.00",
        "change": "0.20",
        "pct_chg": "2.00",
        "vol": "100",
        "amount": "102",
    }

    FoundationSyncService._validate_daily_routed_rows([row], 1)


def test_daily_bar_route_fails_over_when_tdx_return_fields_are_missing() -> None:
    base = {
        "ts_code": "000001.SZ",
        "trade_date": "20260731",
        "open": "10.00",
        "high": "10.50",
        "low": "9.90",
        "close": "10.20",
        "vol": "100",
        "amount": "102",
    }
    tdx_row = {
        **base,
        "pre_close": None,
        "change": None,
        "pct_chg": None,
    }
    tushare_row = {
        **base,
        "pre_close": "10.00",
        "change": "0.20",
        "pct_chg": "2.00",
    }
    router = DataSourceRouter(["tdx", "tushare", "akshare"])

    result = router.fetch(
        "daily_bar",
        {
            "tdx": lambda: [tdx_row],
            "tushare": lambda: [tushare_row],
        },
        validator=lambda rows: FoundationSyncService._validate_daily_routed_rows(
            rows,
            1,
        ),
    )

    assert result.source == "tushare"
    assert [attempt.status for attempt in result.attempts] == ["failed", "selected"]


class _FakeAkshare:
    def __init__(self, latest_open: date) -> None:
        self.latest_open = latest_open

    def tool_trade_date_hist_sina(self) -> pd.DataFrame:
        return pd.DataFrame({"trade_date": [self.latest_open]})

    def stock_zh_a_spot_em(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "代码": "000001",
                    "名称": "平安银行",
                    "最新价": 10.2,
                    "今开": 10.0,
                    "最高": 10.5,
                    "最低": 9.9,
                    "昨收": 10.0,
                    "涨跌额": 0.2,
                    "涨跌幅": 2.0,
                    "成交量": 100,
                    "成交额": 102000,
                }
            ]
        )


def test_akshare_daily_fallback_is_latest_open_day_only() -> None:
    latest_open = date.today() - timedelta(days=1)
    adapter = AkshareAdapter(_FakeAkshare(latest_open))

    rows = adapter.fetch_daily(latest_open)

    assert rows[0]["ts_code"] == "000001.SZ"
    assert str(rows[0]["amount"]) == "102"
    with pytest.raises(DataSourceError):
        adapter.fetch_daily(latest_open - timedelta(days=1))
