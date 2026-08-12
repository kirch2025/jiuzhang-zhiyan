from datetime import date, timedelta
from decimal import Decimal

from app.security_technical_service import build_security_technical_position


def technical_rows(count: int = 280) -> list[dict[str, object]]:
    start = date(2025, 1, 1)
    rows: list[dict[str, object]] = []
    for index in range(count):
        close = (
            Decimal("100")
            + Decimal(index) / Decimal("10")
            + Decimal(index % 11 - 5) / Decimal("20")
        )
        rows.append(
            {
                "ts_code": "000001.SZ",
                "trade_date": start + timedelta(days=index),
                "hfq_close": close,
                "hfq_open": close - Decimal("0.2"),
                "hfq_high": close + Decimal("0.5"),
                "hfq_low": close - Decimal("0.5"),
                "amount": Decimal("100000000") + Decimal(index * 10000),
                "adj_factor": Decimal("2"),
                "liquidity_20": Decimal("2.35"),
                "is_suspended": False,
                "has_positive_volume": True,
                "observed_tradeable": True,
                "factor_version": "base-factor-v1.0",
                "quality_status": "valid",
                "price_source": "tushare",
            }
        )
    return rows


def test_builds_auditable_percent_b_and_bandwidth_history() -> None:
    rows = technical_rows()
    cutoff = rows[-1]["trade_date"]

    result = build_security_technical_position("000001.SZ", cutoff, rows)

    assert result.status == "ready"
    assert result.trade_date == cutoff
    assert result.inputs_aligned is True
    assert result.history_count == 252
    assert len(result.history) == 120
    assert result.percent_b is not None
    assert result.upper_band is not None
    assert result.middle_band is not None
    assert result.lower_band is not None
    assert result.upper_band > result.middle_band > result.lower_band
    assert result.bandwidth_percentile_252 is not None
    assert result.bandwidth_change_percentile_252 is not None
    assert result.liquidity_evidence_ready is True
    assert result.price_source == "tushare"
    assert len(result.indicator_series) == 280
    assert result.indicator_series[-1].ma60 is not None
    assert result.indicator_series[-1].macd_dif is not None
    assert result.indicator_series[-1].kdj_k is not None
    assert result.indicator_series[-1].rsi14 is not None
    assert result.resonance is not None
    assert len(result.resonance.items) == 5
    assert result.indicator_suite_version == "security-technical-suite-v1.0.0"
    assert "不代表估值" in result.evidence_boundary


def test_fails_closed_when_research_cutoff_and_factor_date_are_not_aligned() -> None:
    rows = technical_rows()
    cutoff = rows[-1]["trade_date"] + timedelta(days=1)

    result = build_security_technical_position("000001.SZ", cutoff, rows)

    assert result.status == "unavailable"
    assert result.inputs_aligned is False
    assert result.percent_b is None
    assert "未对齐" in (result.unavailable_reason or "")


def test_fails_closed_when_bandwidth_history_is_short() -> None:
    rows = technical_rows(80)
    cutoff = rows[-1]["trade_date"]

    result = build_security_technical_position("000001.SZ", cutoff, rows)

    assert result.status == "unavailable"
    assert result.history == []
    assert "不足120" in (result.unavailable_reason or "")
