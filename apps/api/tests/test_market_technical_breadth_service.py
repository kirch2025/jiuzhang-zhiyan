from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.market_technical_breadth_service import (
    MarketTechnicalBreadthError,
    MarketTechnicalBreadthService,
    build_market_technical_breadth,
)

TRADE_DATE = date(2026, 7, 31)


def kdj_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    start = TRADE_DATE - timedelta(days=79)
    for stock_index in range(10):
        rising = stock_index < 5
        for offset in range(80):
            close = Decimal(offset + 20 if rising else 120 - offset)
            rows.append(
                {
                    "ts_code": f"{stock_index:06d}.SZ",
                    "trade_date": start + timedelta(days=offset),
                    "adjusted_high": close + Decimal("1"),
                    "adjusted_low": close - Decimal("1"),
                    "adjusted_close": close,
                    "price_source": "tdx",
                    "eligible_count": 10,
                }
            )
    return rows


def industry_rows() -> list[dict[str, object]]:
    return [
        {
            "industry": "半导体",
            "eligible_stock_count": 20,
            "calculated_stock_count": 19,
            "median_bandwidth": Decimal("0.0821"),
            "median_bandwidth_percentile": Decimal("0.1260"),
            "compression_share": Decimal("0.6842"),
            "expansion_share": Decimal("0.0526"),
            "median_bandwidth_change_5d": Decimal("-0.0041"),
        },
        {
            "industry": "样本不足行业",
            "eligible_stock_count": 8,
            "calculated_stock_count": 8,
            "median_bandwidth": Decimal("0.1000"),
            "median_bandwidth_percentile": Decimal("0.5000"),
            "compression_share": Decimal("0.2500"),
            "expansion_share": Decimal("0.2500"),
            "median_bandwidth_change_5d": Decimal("0.0010"),
        },
    ]


def test_builds_kdj_distribution_and_industry_compression_without_guessing() -> None:
    result = build_market_technical_breadth(
        TRADE_DATE,
        kdj_rows(),
        industry_rows(),
    )

    assert result.trade_date == TRADE_DATE
    assert result.kdj.calculation_status == "ready"
    assert result.kdj.calculated_stock_count == 10
    assert result.kdj.coverage == Decimal("1.0000")
    assert result.kdj.oversold_count == 5
    assert result.kdj.overbought_count == 5
    assert sum(item.stock_count for item in result.kdj.bins) == 10
    assert result.price_sources == ["tdx"]
    assert result.bollinger_calculation_status == "ready"
    assert result.industries[0].name == "半导体"
    assert result.industries[0].available is True
    insufficient = next(
        item for item in result.industries if item.name == "样本不足行业"
    )
    assert insufficient.available is False


def test_keeps_kdj_unavailable_when_sixty_observation_gate_is_not_met() -> None:
    rows = kdj_rows()[:20]
    for row in rows:
        row["eligible_count"] = 1

    result = build_market_technical_breadth(TRADE_DATE, rows, [])

    assert result.kdj.calculation_status == "unavailable"
    assert result.kdj.calculated_stock_count == 0
    assert result.kdj.median_k is None
    assert all(item.stock_count == 0 for item in result.kdj.bins)


def test_rejects_missing_authoritative_kdj_inputs() -> None:
    with pytest.raises(MarketTechnicalBreadthError):
        build_market_technical_breadth(TRADE_DATE, [], industry_rows())


def test_technical_breadth_cache_reloads_only_when_trade_date_changes() -> None:
    service = MarketTechnicalBreadthService()
    kdj_calls = 0
    industry_calls = 0

    def load_kdj() -> list[dict[str, object]]:
        nonlocal kdj_calls
        kdj_calls += 1
        return kdj_rows()

    def load_industries() -> list[dict[str, object]]:
        nonlocal industry_calls
        industry_calls += 1
        return industry_rows()

    first = service.snapshot(TRADE_DATE, load_kdj, load_industries)
    second = service.snapshot(TRADE_DATE, load_kdj, load_industries)

    assert first is second
    assert kdj_calls == 1
    assert industry_calls == 1
