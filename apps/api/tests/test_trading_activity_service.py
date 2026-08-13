from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.trading_activity_service import build_trading_activity

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


def test_intraday_activity_uses_elapsed_trading_minutes_and_decimal_shares() -> None:
    state = build_trading_activity(
        {
            "ts_code": "600000.SH",
            "trade_date": date(2026, 8, 13),
            "volume": Decimal("1000000"),
            "pct_change": Decimal("1.20"),
        },
        authority={
            "trade_date": date(2026, 8, 12),
            "turnover_rate": Decimal("1.00"),
            "turnover_rate_free": Decimal("2.00"),
            "volume_ratio": Decimal("1.10"),
            "float_share": Decimal("100000000"),
            "free_share": Decimal("50000000"),
            "share_basis_date": date(2026, 8, 12),
        },
        history=[Decimal("0.50"), Decimal("1.00"), Decimal("1.50")],
        peers=[Decimal("0.80"), Decimal("1.00"), Decimal("1.20")],
        recent_volumes=[Decimal("1000000")] * 5,
        session="open",
        checked_at=datetime(2026, 8, 13, 10, 30, tzinfo=SHANGHAI_TZ),
    )

    assert state["phase"] == "intraday_estimate"
    assert state["session_progress"] == Decimal("25.0")
    assert state["turnover_rate"] == Decimal("1.0000")
    assert state["turnover_rate_free"] == Decimal("2.0000")
    assert state["volume_ratio"] == Decimal("4.00")
    assert state["turnover_percentile_252"] == Decimal("50.0")
    assert state["industry_turnover_percentile"] == Decimal("50.0")
    assert state["price_volume_direction"] == "bullish"
    assert state["status"] == "ready"


def test_authority_activity_does_not_manufacture_missing_free_turnover() -> None:
    state = build_trading_activity(
        {
            "ts_code": "601225.SH",
            "trade_date": date(2026, 8, 12),
            "volume": Decimal("34310592"),
            "pct_change": Decimal("0.30"),
        },
        authority={
            "trade_date": date(2026, 8, 12),
            "turnover_rate": Decimal("0.3539"),
            "turnover_rate_free": None,
            "volume_ratio": None,
            "float_share": Decimal("9695000000"),
            "free_share": None,
            "share_basis_date": date(2026, 8, 12),
        },
        history=[Decimal("0.20"), Decimal("0.3539"), Decimal("0.80")],
        peers=[Decimal("0.10"), Decimal("0.3539")],
        recent_volumes=[Decimal("40000000")] * 5,
        session="closed",
        checked_at=datetime(2026, 8, 12, 19, 0, tzinfo=SHANGHAI_TZ),
    )

    assert state["phase"] == "authority"
    assert state["turnover_rate"] == Decimal("0.3539")
    assert state["turnover_rate_free"] is None
    assert state["volume_ratio"] is None
    assert state["status"] == "partial"


def test_post_close_quote_waiting_for_daily_basic_is_not_labeled_intraday() -> None:
    state = build_trading_activity(
        {
            "ts_code": "601225.SH",
            "trade_date": date(2026, 8, 13),
            "volume": Decimal("30000000"),
            "pct_change": Decimal("0.80"),
        },
        authority={
            "trade_date": date(2026, 8, 12),
            "turnover_rate": Decimal("0.35"),
            "turnover_rate_free": Decimal("0.80"),
            "volume_ratio": Decimal("0.70"),
            "float_share": Decimal("9000000000"),
            "free_share": Decimal("3000000000"),
            "share_basis_date": date(2026, 8, 12),
        },
        history=[Decimal("0.20"), Decimal("0.35"), Decimal("0.80")],
        peers=[Decimal("0.10"), Decimal("0.35")],
        recent_volumes=[Decimal("40000000")] * 5,
        session="closed",
        checked_at=datetime(2026, 8, 13, 16, 0, tzinfo=SHANGHAI_TZ),
    )

    assert state["phase"] == "post_close_estimate"
    assert state["session_progress"] == Decimal("100.0")
    assert state["volume_ratio"] == Decimal("0.75")
