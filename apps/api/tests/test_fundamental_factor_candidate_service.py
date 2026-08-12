from datetime import date
from decimal import Decimal

from app.fundamental_factor_candidate_service import (
    CANDIDATES,
    FundamentalFactorCandidateService,
)
from app.migrations import migration_directory


def test_candidate_contract_keeps_production_and_execution_disabled() -> None:
    migration = (
        migration_directory()
        / "0088_fundamental_candidate_cost_backtest.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent
        / "app"
        / "fundamental_factor_candidate_service.py"
    ).read_text("utf-8")

    assert set(CANDIDATES) == {
        "profit_growth_acceleration_pit",
        "earnings_improvement_composite_pit",
    }
    assert "'draft'" in migration
    assert "production_weight = 0" in migration
    assert "production_ranking_enabled = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert '"production_scoring_enabled": False' in service
    assert '"profit_not_required_for_evidence_release": True' in service
    assert "earnings-improvement%%'" in service


def test_cost_backtest_uses_top_portfolio_turnover_and_explicit_cost() -> None:
    rows = [
        {
            "factor_code": "profit_growth_acceleration_pit",
            "snapshot_date": date(2026, 1, 30),
            "evaluation_available_date": date(2026, 3, 2),
            "ts_code": "000001.SZ",
            "forward_return_20": Decimal("0.10"),
        },
        {
            "factor_code": "profit_growth_acceleration_pit",
            "snapshot_date": date(2026, 1, 30),
            "evaluation_available_date": date(2026, 3, 2),
            "ts_code": "000002.SZ",
            "forward_return_20": Decimal("0.00"),
        },
        {
            "factor_code": "profit_growth_acceleration_pit",
            "snapshot_date": date(2026, 2, 27),
            "evaluation_available_date": date(2026, 3, 27),
            "ts_code": "000002.SZ",
            "forward_return_20": Decimal("0.04"),
        },
        {
            "factor_code": "profit_growth_acceleration_pit",
            "snapshot_date": date(2026, 2, 27),
            "evaluation_available_date": date(2026, 3, 27),
            "ts_code": "000003.SZ",
            "forward_return_20": Decimal("0.02"),
        },
    ]

    periods = FundamentalFactorCandidateService._calculate_periods(rows)[
        "profit_growth_acceleration_pit"
    ]

    assert periods[0]["turnover"] == Decimal("1")
    assert periods[0]["gross_return"] == Decimal("0.05")
    assert periods[0]["transaction_cost_rate"] == Decimal("0.0030")
    assert periods[0]["net_return"] == Decimal("0.0470")
    assert periods[1]["turnover"] == Decimal("0.5")
    assert periods[1]["gross_return"] == Decimal("0.03")
    assert periods[1]["transaction_cost_rate"] == Decimal("0.00150")


def test_cost_evidence_release_does_not_require_positive_return() -> None:
    periods = [
        {
            "gross_nav": Decimal("0.9"),
            "cumulative_net_value": Decimal("0.8"),
            "drawdown": Decimal("-0.2"),
            "turnover": Decimal("0.5"),
            "transaction_cost_cny": Decimal("1500"),
            "net_return": Decimal("-0.01"),
        }
        for _ in range(24)
    ]

    summary = FundamentalFactorCandidateService._summarize_periods(
        "earnings_improvement_composite_pit", periods, 0, 0
    )

    assert summary["net_compound_return"] == Decimal("-0.2")
    assert summary["evidence_status"] == "evidence_ready"
    assert summary["profit_required_for_evidence_release"] is False
    assert summary["production_scoring_changed"] is False
