from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.forward_stability_service import (
    ForwardStabilityConfig,
    ForwardStabilityError,
    ForwardStabilityService,
    _compounded,
)


def _risk_day(index: int, value: Decimal) -> dict[str, object]:
    return {
        "trade_date": date(2026, 7, 2) + timedelta(days=index),
        "observable_return": value,
        "universe_equal_weight_return": Decimal("0"),
        "active_return": value,
        "one_way_turnover": Decimal("0.01"),
        "drawdown": Decimal("-0.02"),
        "cash_weight": Decimal("0.08"),
        "maximum_security_weight": Decimal("0.02"),
        "top10_weight": Decimal("0.15"),
        "factor_coverage_weight": Decimal("0.99"),
        "momentum_20_exposure": value,
        "reversal_5_exposure": value,
        "volatility_20_exposure": value,
        "liquidity_20_exposure": value,
        "size_log_mv_exposure": value,
        "terminal_unresolved_count": 1,
    }


def test_compounded_return_uses_multiplicative_path() -> None:
    assert _compounded([Decimal("0.10"), Decimal("-0.10")]) == Decimal(
        "-0.01"
    )


def test_five_day_period_is_complete_and_not_calendar_claim() -> None:
    run_id = uuid4()
    forward = [_risk_day(index, Decimal("0.01")) for index in range(5)]
    rows = ForwardStabilityService._period_rows(
        run_id,
        forward,
        {},
        ForwardStabilityConfig(),
    )
    weekly = next(row for row in rows if row[1] == "weekly_5d")
    monthly = next(row for row in rows if row[1] == "monthly_20d")

    assert weekly[5:8] == (5, 5, True)
    assert monthly[5:8] == (5, 20, False)
    assert weekly[8] == Decimal("0.051010050100")


def test_non_preregistered_thresholds_are_rejected() -> None:
    with pytest.raises(ForwardStabilityError):
        ForwardStabilityConfig(drift_threshold=Decimal("2")).validate()


def test_risk_monitor_keeps_root_forward_boundary_across_account_extensions() -> None:
    source = (
        Path(__file__).resolve().parents[1] / "app" / "risk_monitor_service.py"
    ).read_text("utf-8")

    assert "where root.parent_broker_run_id is null" in source
    assert "root.opening_snapshot_date" in source
    assert "root.evaluation_end" in source
