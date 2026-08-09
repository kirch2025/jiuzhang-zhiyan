from datetime import date
from decimal import Decimal
from pathlib import Path

from app.market_dragon_tiger_analytics import _outcomes
from app.market_dragon_tiger_service import _freshness_state


def test_dragon_tiger_radar_preserves_point_in_time_and_dedup_contract() -> None:
    source = (
        Path(__file__).parents[1] / "app" / "market_dragon_tiger_service.py"
    ).read_text("utf-8")

    assert "count(distinct d.reason)" in source
    assert "membership.valid_from<=daily.trade_date" in source
    assert "daily.trade_date<membership.valid_to_exclusive" in source
    assert "classification_source=%s" in source
    assert "='机构专用'" in source
    assert "行业待核验" in source
    assert "不与日榜金额二次相加" in source
    assert "sum(d.net_amount)" not in source


def test_dragon_tiger_radar_has_bounded_windows_and_visible_truncation() -> None:
    source = (
        Path(__file__).parents[1] / "app" / "market_dragon_tiger_service.py"
    ).read_text("utf-8")

    assert "window not in (1, 5, 20)" in source
    assert '"events_truncated": len(scope_rows) > 300' in source
    assert '"availability_scope"' not in source or "post_close" in source


def test_dragon_tiger_phase_two_uses_mature_adjusted_hindsight_only() -> None:
    source = (
        Path(__file__).parents[1] / "app" / "market_dragon_tiger_analytics.py"
    ).read_text("utf-8")

    assert "bar.close * factor.adj_factor" in source
    assert "HORIZONS = (1, 3, 5)" in source
    assert "target_index < len(items)" in source
    assert "T+1/T+3/T+5为复权收盘价后验统计" in source
    assert "不是预测胜率或交易信号" in source
    assert "不推断游资" in source
    assert "seat_key<>'机构专用'" in source

    service = (
        Path(__file__).parents[1] / "app" / "market_dragon_tiger_service.py"
    ).read_text("utf-8")
    assert "trade_date<=%s" in service
    assert "analytics_market_latest_date" in service


def test_dragon_tiger_outcomes_do_not_treat_immature_samples_as_zero() -> None:
    rows = [
        {"ts_code": "000001.SZ", "trade_date": date(2026, 7, 1)},
        {"ts_code": "000002.SZ", "trade_date": date(2026, 7, 1)},
    ]
    event_returns = {
        ("000001.SZ", date(2026, 7, 1)): {
            1: Decimal("0.02"),
            3: Decimal("-0.01"),
        },
        ("000002.SZ", date(2026, 7, 1)): {1: Decimal("-0.02")},
    }

    outcomes = _outcomes(rows, event_returns)

    t1, t3, t5 = outcomes
    assert t1["mature_sample_count"] == 2
    assert t1["average_return"] == Decimal("0")
    assert t3["mature_sample_count"] == 1
    assert t3["average_return"] == Decimal("-0.01")
    assert t5["mature_sample_count"] == 0
    assert t5["average_return"] is None
    assert t5["unavailable_count"] == 2


def test_dragon_tiger_freshness_distinguishes_pending_and_not_synced() -> None:
    pending = _freshness_state(
        latest_date=date(2026, 7, 31),
        market_latest_date=date(2026, 8, 3),
        active_count=0,
        batch_rows=[
            {
                "status": "failed",
                "error_message": "security_dragon_tiger_daily返回空数据",
            }
        ],
    )
    not_synced = _freshness_state(
        latest_date=date(2026, 7, 31),
        market_latest_date=date(2026, 8, 3),
        active_count=0,
        batch_rows=[],
    )

    assert pending[0] == "provider_pending"
    assert not_synced[0] == "not_synced"
