from datetime import date

from app.security_chip_service import build_security_chip_state


def test_builds_verified_supplier_chip_distribution() -> None:
    cutoff = date(2026, 8, 7)
    state = build_security_chip_state(
        "002760.SZ",
        cutoff,
        [
            {
                "ts_code": "002760.SZ",
                "trade_date": "20260807",
                "his_low": 4.1,
                "his_high": 28.2,
                "cost_5pct": 15.2,
                "cost_15pct": 15.8,
                "cost_50pct": 17.1,
                "cost_85pct": 18.4,
                "cost_95pct": 19.2,
                "weight_avg": 17.05,
                "winner_rate": 62.4,
            }
        ],
        [
            {"ts_code": "002760.SZ", "trade_date": "20260807", "price": 17.0, "percent": 4.5},
            {"ts_code": "002760.SZ", "trade_date": "20260807", "price": 17.2, "percent": 3.8},
        ],
    )

    assert state.status == "ready"
    assert state.trade_date == cutoff
    assert state.model_estimate is True
    assert len(state.distribution) == 2
    assert state.distribution[0].price > state.distribution[1].price
    assert "不是账户级真实持仓" in state.evidence_boundary


def test_fails_closed_when_supplier_cutoff_is_missing() -> None:
    state = build_security_chip_state(
        "002760.SZ",
        date(2026, 8, 7),
        [{"trade_date": "20260806", "weight_avg": 17, "winner_rate": 50}],
        [{"trade_date": "20260806", "price": 17, "percent": 100}],
    )

    assert state.status == "unavailable"
    assert state.distribution == []
    assert "该截止日" in (state.unavailable_reason or "")
