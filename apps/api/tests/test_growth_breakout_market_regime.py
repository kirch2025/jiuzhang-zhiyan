from __future__ import annotations

from pathlib import Path

from app.growth_breakout_market_regime_service import (
    COMMON_DEFINITION,
    REGIMES,
    GrowthBreakoutMarketRegimeService,
)
from app.migrations import migration_directory


def _fold(**overrides: object) -> dict[str, object]:
    evidence: dict[str, object] = {
        "observation_months": 24,
        "total_event_count": 1000,
        "average_monthly_events": 40,
        "average_selection_ratio": 0.25,
        "market_evidence_coverage_ratio": 0.99,
        "mean_forward_return_20": 0.01,
        "positive_return_ratio": 0.55,
        "mean_excess_forward_return_20": 0.008,
        "positive_excess_month_ratio": 0.60,
        "mean_cost_adjusted_return_20": 0.008,
        "parent_mean_excess_forward_return_20": 0.004,
        "incremental_excess_vs_parent": 0.004,
        "minimum_industry_count": 10,
        "maximum_industry_share": 0.20,
    }
    evidence.update(overrides)
    return evidence


def test_market_regime_storage_is_auditable_and_non_production() -> None:
    migration = (
        migration_directory()
        / "0084_growth_breakout_market_regime_research.sql"
    ).read_text(encoding="utf-8")
    assert "growth_breakout_market_regime_monthly" in migration
    assert "growth_breakout_market_regime_summary" in migration
    assert "market_evidence_coverage_ratio" in migration
    assert "CHECK (production_scoring_changed = false)" in migration


def test_market_regimes_are_mutually_exclusive_and_not_searched() -> None:
    assert set(REGIMES) == {
        "broad_risk_on",
        "trend_pullback",
        "breadth_rebound",
        "risk_off",
    }
    assert COMMON_DEFINITION["threshold_search"] is False
    source = (
        Path(__file__).parents[1]
        / "app"
        / "growth_breakout_market_regime_service.py"
    ).read_text(encoding="utf-8")
    for expression in (
        "market_breadth_ratio>=0.50",
        "market_breadth_ratio<0.50",
        "market_median_momentum_20>0",
        "market_median_momentum_20<=0",
    ):
        assert expression in source
    assert "production_ranking_changed" in source


def test_market_regime_candidate_requires_sample_out_value() -> None:
    folds = {
        "train": _fold(),
        "validation": _fold(),
        "test": _fold(observation_months=18),
    }
    assert GrowthBreakoutMarketRegimeService._gate_reasons(folds) == []
    assert GrowthBreakoutMarketRegimeService._minimum_samples_ready(folds)


def test_market_regime_rejects_sparse_or_unstable_result() -> None:
    folds = {
        "train": _fold(),
        "validation": _fold(
            market_evidence_coverage_ratio=0.94,
            incremental_excess_vs_parent=0,
            maximum_industry_share=0.41,
        ),
        "test": _fold(observation_months=11, total_event_count=499),
    }
    reasons = GrowthBreakoutMarketRegimeService._gate_reasons(folds)
    assert "coverage:validation_market_below_95pct" in reasons
    assert "increment:validation_not_above_parent" in reasons
    assert "concentration:validation_industry_above_40pct" in reasons
    assert "sample:test_months_below_12" in reasons
    assert "sample:test_events_below_500" in reasons
