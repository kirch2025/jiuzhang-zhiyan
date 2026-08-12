from __future__ import annotations

from decimal import Decimal

from app.growth_breakout_research_service import GrowthBreakoutResearchService
from app.migrations import migration_directory


def _fold(**overrides: object) -> dict[str, object]:
    evidence: dict[str, object] = {
        "observation_months": 24,
        "average_coverage": "0.90",
        "mean_rank_ic": 0.03,
        "positive_rank_ic_ratio": 0.60,
        "mean_industry_rank_ic": 0.02,
        "mean_q5_q1_spread": 0.01,
        "mean_cost_adjusted_top_return": 0.01,
        "mean_size_correlation": 0.10,
        "mean_volatility_correlation": 0.20,
    }
    evidence.update(overrides)
    return evidence


def test_growth_breakout_research_storage_is_isolated_from_production() -> None:
    migration = (
        migration_directory() / "0080_growth_breakout_candidate_research.sql"
    ).read_text(encoding="utf-8")

    for table in (
        "growth_breakout_research_run",
        "growth_breakout_monthly_snapshot",
        "growth_breakout_monthly_evaluation",
        "growth_breakout_research_summary",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in migration
    assert "CHECK (production_scoring_changed = false)" in migration
    assert "CHECK (evaluation_available_date > trade_date)" in migration
    assert "live_trade" not in migration.lower()


def test_growth_breakout_candidate_requires_all_validation_and_test_gates() -> None:
    folds = {"validation": _fold(), "test": _fold(observation_months=18)}
    assert GrowthBreakoutResearchService._gate_reasons(folds) == []

    folds["test"] = _fold(observation_months=18, mean_rank_ic=0.009)
    assert GrowthBreakoutResearchService._gate_reasons(folds) == [
        "rank_ic:test_below_0_01"
    ]


def test_growth_breakout_gate_rejects_collinearity_and_cost_failure() -> None:
    folds = {
        "validation": _fold(mean_size_correlation=0.50),
        "test": _fold(
            observation_months=18,
            mean_volatility_correlation=-0.80,
            mean_cost_adjusted_top_return=0,
        ),
    }
    reasons = GrowthBreakoutResearchService._gate_reasons(folds)
    assert "collinearity:validation_size_abs_at_least_0_50" in reasons
    assert "collinearity:test_volatility_abs_at_least_0_80" in reasons
    assert "cost:test_top_return_not_positive" in reasons


def test_growth_breakout_json_evidence_converts_decimal_without_float_drift() -> None:
    payload = GrowthBreakoutResearchService._json_safe(
        {"coverage": Decimal("0.900000000001")}
    )
    assert payload == {"coverage": "0.900000000001"}
