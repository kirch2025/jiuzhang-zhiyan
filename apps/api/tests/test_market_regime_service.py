from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app.market_regime_service import MarketRegimeService, build_market_regime

REPOSITORY_SOURCE = Path(__file__).parents[1] / "app" / "data_repository.py"


def regime_row(
    index: int,
    *,
    advancers: int = 60,
    decliners: int = 30,
    flat: int = 10,
    median: str = "0.80",
    limit_known: int = 100,
    limit_up: int = 6,
    limit_down: int = 1,
    downside: int = 2,
) -> dict[str, object]:
    return {
        "trade_date": date(2026, 1, 1) + timedelta(days=index),
        "stock_count": 100,
        "scored_stock_count": 100,
        "advancers": advancers,
        "decliners": decliners,
        "flat": flat,
        "median_pct_change": Decimal(median),
        "total_amount": Decimal("100000000000") + Decimal(index * 1000000000),
        "downside_count": downside,
        "limit_known_count": limit_known,
        "limit_up_count": limit_up,
        "limit_down_count": limit_down,
        "top10_amount_share": Decimal("18.50"),
        "amount_hhi": Decimal("24.60"),
        "price_sources": ["tdx"],
        "limit_sources": ["tushare"],
    }


def test_market_regime_builds_auditable_temperature_without_future_values() -> None:
    rows = [regime_row(index) for index in range(65)]

    result = build_market_regime(rows)

    assert result.trade_date == rows[-1]["trade_date"]
    assert result.score_version == "market-temperature-v1.0"
    assert result.calculation_status == "ready"
    assert result.temperature_score is not None
    assert Decimal("0") <= result.temperature_score <= Decimal("100")
    assert result.score_coverage == Decimal("1.0000")
    assert result.advancers == 60
    assert result.decliners == 30
    assert result.limit_up_count == 6
    assert result.limit_down_count == 1
    assert result.amount_percentile is not None
    assert len(result.history) == 60
    assert all(point.trade_date <= result.trade_date for point in result.history)
    assert result.history[-1].comparable_score == Decimal("58.6")
    assert {component.key for component in result.components} == {
        "breadth",
        "median_return",
        "limit_balance",
        "activity",
        "downside",
    }


def test_market_regime_excludes_incomplete_limit_component_and_discloses_coverage() -> None:
    rows = [regime_row(index, limit_known=70) for index in range(25)]

    result = build_market_regime(rows)

    assert result.calculation_status == "partial"
    assert result.score_coverage == Decimal("0.8500")
    assert result.limit_up_count is None
    assert result.limit_down_count is None
    limit_component = next(
        component for component in result.components if component.key == "limit_balance"
    )
    assert limit_component.available is False
    assert limit_component.score is None
    assert "覆盖70.0%" in limit_component.evidence


def test_market_regime_keeps_activity_unavailable_before_twenty_observations() -> None:
    result = build_market_regime([regime_row(index) for index in range(10)])

    assert result.amount_percentile is None
    assert result.calculation_status == "partial"
    assert result.score_coverage == Decimal("0.8500")
    assert result.history[-1].activity_score is None


def test_market_regime_cache_is_bound_to_authoritative_trade_date() -> None:
    service = MarketRegimeService()
    calls = 0

    def load_rows() -> list[dict[str, object]]:
        nonlocal calls
        calls += 1
        return [regime_row(index) for index in range(25)]

    first = service.snapshot(date(2026, 1, 25), load_rows)
    second = service.snapshot(date(2026, 1, 25), load_rows)

    assert first is second
    assert calls == 1


def test_market_regime_and_heatmap_exclude_nontrading_reference_rows() -> None:
    source = REPOSITORY_SOURCE.read_text(encoding="utf-8")
    heatmap_query = source.split("def market_heatmap_rows", maxsplit=1)[1].split(
        "def market_regime_rows", maxsplit=1
    )[0]
    regime_query = source.split("def market_regime_rows", maxsplit=1)[1].split(
        "def market_kdj_rows", maxsplit=1
    )[0]

    assert "bar.volume > 0" in heatmap_query
    assert "bar.amount > 0" in heatmap_query
    assert "bar.volume > 0" in regime_query
    assert "bar.amount > 0" in regime_query
