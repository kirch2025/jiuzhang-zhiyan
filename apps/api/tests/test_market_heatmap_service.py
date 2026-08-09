from datetime import date
from decimal import Decimal

from app.market_heatmap_service import MarketHeatmapService, build_market_heatmap


def test_market_heatmap_groups_real_rows_without_changing_values() -> None:
    rows = [
        {
            "trade_date": date(2026, 7, 31),
            "latest_price_date": date(2026, 7, 31),
            "latest_size_date": date(2026, 7, 31),
            "ts_code": "000001.SZ",
            "name": "平安银行",
            "industry": "银行",
            "close": Decimal("12.30"),
            "pct_change": Decimal("1.25"),
            "amount": Decimal("100000000"),
            "circulating_market_value": Decimal("200000000000"),
            "price_source": "tushare",
            "size_source": "tushare",
        },
        {
            "trade_date": date(2026, 7, 31),
            "latest_price_date": date(2026, 7, 31),
            "latest_size_date": date(2026, 7, 31),
            "ts_code": "600000.SH",
            "name": "浦发银行",
            "industry": "银行",
            "close": Decimal("10.20"),
            "pct_change": Decimal("-0.50"),
            "amount": Decimal("80000000"),
            "circulating_market_value": Decimal("150000000000"),
            "price_source": "tushare",
            "size_source": "tushare",
        },
    ]

    result = build_market_heatmap(rows)

    assert result.trade_date == date(2026, 7, 31)
    assert result.latest_inputs_aligned is True
    assert result.stock_count == 2
    assert result.industry_count == 1
    assert result.industries[0].name == "银行"
    assert result.industries[0].amount == Decimal("180000000")
    assert result.industries[0].circulating_market_value == Decimal(
        "350000000000"
    )
    assert result.industries[0].stocks[0].pct_change == Decimal("1.25")


def test_market_heatmap_service_caches_the_authoritative_snapshot() -> None:
    row = {
        "trade_date": date(2026, 7, 31),
        "latest_price_date": date(2026, 7, 31),
        "latest_size_date": date(2026, 7, 31),
        "ts_code": "000001.SZ",
        "name": "银行样本",
        "industry": "银行",
        "close": Decimal("12.30"),
        "pct_change": Decimal("1.25"),
        "amount": Decimal("100000000"),
        "circulating_market_value": Decimal("200000000000"),
        "price_source": "tushare",
        "size_source": "tushare",
    }
    calls = 0

    def loader() -> list[dict[str, object]]:
        nonlocal calls
        calls += 1
        return [row]

    service = MarketHeatmapService(cache_ttl_seconds=60)
    first = service.snapshot(loader)
    second = service.snapshot(loader)

    assert first is second
    assert calls == 1


def test_market_heatmap_reports_lagging_input_dates() -> None:
    row = {
        "trade_date": date(2026, 7, 30),
        "latest_price_date": date(2026, 7, 31),
        "latest_size_date": date(2026, 7, 30),
        "ts_code": "000001.SZ",
        "name": "银行样本",
        "industry": "银行",
        "close": Decimal("12.30"),
        "pct_change": Decimal("1.25"),
        "amount": Decimal("100000000"),
        "circulating_market_value": Decimal("200000000000"),
        "price_source": "tushare",
        "size_source": "tushare",
    }

    result = build_market_heatmap([row])

    assert result.trade_date == date(2026, 7, 30)
    assert result.latest_price_date == date(2026, 7, 31)
    assert result.latest_size_date == date(2026, 7, 30)
    assert result.latest_inputs_aligned is False


def test_market_heatmap_reports_fallback_when_latest_inputs_share_newer_date() -> None:
    row = {
        "trade_date": date(2026, 7, 30),
        "latest_price_date": date(2026, 7, 31),
        "latest_size_date": date(2026, 7, 31),
        "ts_code": "000001.SZ",
        "name": "银行样本",
        "industry": "银行",
        "close": Decimal("12.30"),
        "pct_change": Decimal("1.25"),
        "amount": Decimal("100000000"),
        "circulating_market_value": Decimal("200000000000"),
        "price_source": "tdx",
        "size_source": "tushare",
    }

    result = build_market_heatmap([row])

    assert result.trade_date == date(2026, 7, 30)
    assert result.latest_price_date == date(2026, 7, 31)
    assert result.latest_size_date == date(2026, 7, 31)
    assert result.latest_inputs_aligned is False
