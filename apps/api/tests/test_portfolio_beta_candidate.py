from decimal import Decimal

from app.migrations import migration_directory
from app.portfolio_beta_candidate_service import (
    COMPARISON_VERSION,
    PortfolioBetaCandidateService,
)
from app.short_backtest_service import ShortBacktestService


def _candidate(rank: int, beta: str) -> dict[str, object]:
    return {
        "ts_code": f"{rank:06d}.SZ",
        "model_score": 100.0 - rank,
        "universe_rank": rank,
        "beta_60": Decimal(beta),
        "beta_observations": 60,
        "can_buy_at_open": True,
        "restriction_reasons": [],
    }


def test_port_beta_r1_uses_minimum_replacements_without_changing_rank() -> None:
    candidates = [
        *[_candidate(rank, "0.50") for rank in range(1, 31)],
        *[_candidate(rank, "1.50") for rank in range(31, 61)],
    ]

    selected, audit = ShortBacktestService._beta_constrained_codes(
        candidates,
        {
            "target_size": 30,
            "beta_candidate_pool_size": 60,
            "portfolio_beta_floor": "0.80",
            "beta_lookback_trade_days": 60,
            "beta_minimum_observations": 40,
        },
    )

    assert audit["baseline_portfolio_beta"] == Decimal("0.50")
    assert audit["candidate_portfolio_beta"] == Decimal("0.80")
    assert audit["replacement_count"] == 9
    assert audit["constraint_satisfied"] is True
    assert len(selected) == 30
    assert all(int(code[:6]) <= 60 for code in selected)
    assert [item["universe_rank"] for item in candidates] == list(range(1, 61))


def test_port_beta_r1_does_not_replace_when_baseline_already_meets_floor() -> None:
    candidates = [_candidate(rank, "0.95") for rank in range(1, 61)]

    selected, audit = ShortBacktestService._beta_constrained_codes(
        candidates,
        {
            "target_size": 30,
            "beta_candidate_pool_size": 60,
            "portfolio_beta_floor": "0.80",
        },
    )

    assert selected == {f"{rank:06d}.SZ" for rank in range(1, 31)}
    assert audit["replacement_count"] == 0
    assert audit["constraint_satisfied"] is True


def test_port_beta_contract_is_pit_non_trading_and_single_variable() -> None:
    migration = (
        migration_directory() / "0097_port_beta_r1_research.sql"
    ).read_text("utf-8")
    short_source = (
        migration_directory().parent / "app" / "short_backtest_service.py"
    ).read_text("utf-8")
    service_source = (
        migration_directory().parent
        / "app"
        / "portfolio_beta_candidate_service.py"
    ).read_text("utf-8")
    center_source = (
        migration_directory().parent / "app" / "backtest_center_service.py"
    ).read_text("utf-8")

    assert COMPARISON_VERSION == "jz-port-beta-r1-comparison-v1.0"
    assert "backtest_beta_constraint_audit" in migration
    assert "model_parameter_changed = false" in migration
    assert "ranking_changed = false" in migration
    assert "cal_date<=%s" in short_source
    assert '"raw_model_ranking_changed": False' in service_source
    assert '"positive_return_required": False' in service_source
    assert '"automatic_execution": False' in service_source
    assert "if code in holdings or code not in desired:" in short_source
    assert '"latest_port_beta_comparison"' in center_source


def test_port_beta_assessment_uses_integrity_constraint_and_relative_evidence() -> None:
    evidence = {
        "integrity_ready": True,
        "constraint_audit": {"all_rebalances_satisfied": True},
        "delta": {
            "active_return": "0.010000000000",
            "maximum_drawdown": "-0.010000000000",
        },
        "candidate": {"total_return": "-0.050000000000"},
    }

    assert PortfolioBetaCandidateService._assessment(evidence) == "promising"
