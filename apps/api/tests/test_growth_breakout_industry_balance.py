from __future__ import annotations

from pathlib import Path

from app.growth_breakout_industry_balance_service import (
    DEFINITION,
    GrowthBreakoutIndustryBalanceService,
)
from app.migrations import migration_directory


def _fold(**overrides: object) -> dict[str, object]:
    evidence: dict[str, object] = {
        "observation_months": 24,
        "total_event_count": 1000,
        "average_monthly_events": 40,
        "minimum_industry_count": 5,
        "average_industry_count": 12,
        "maximum_industry_weight": 0.20,
        "balanced_forward_return_20": 0.01,
        "balanced_positive_return_ratio": 0.55,
        "balanced_excess_forward_return_20": 0.008,
        "positive_excess_month_ratio": 0.60,
        "balanced_cost_adjusted_return_20": 0.008,
        "unconstrained_excess_forward_return_20": 0.004,
        "incremental_excess_vs_unconstrained": 0.004,
    }
    evidence.update(overrides)
    return evidence


def test_industry_balance_storage_is_auditable_and_non_production() -> None:
    migration = (
        migration_directory()
        / "0083_growth_breakout_industry_balance_research.sql"
    ).read_text(encoding="utf-8")
    assert "growth_breakout_industry_balance_monthly" in migration
    assert "growth_breakout_industry_balance_summary" in migration
    assert "industry_count >= 5" in migration
    assert "maximum_industry_weight <= 0.20" in migration
    assert "CHECK (production_scoring_changed = false)" in migration


def test_industry_balance_definition_is_pre_registered() -> None:
    assert DEFINITION["minimum_industries_per_month"] == 5
    assert DEFINITION["maximum_industry_weight"] == (
        "20% when the minimum five industries are present"
    )
    assert DEFINITION["threshold_search"] is False
    source = (
        Path(__file__).parents[1]
        / "app"
        / "growth_breakout_industry_balance_service.py"
    ).read_text(encoding="utf-8")
    assert "SOURCE_RESEARCH_VERSION" in source
    assert "industry_l1_code is not null" in source
    assert "production_ranking_changed" in source


def test_industry_balance_candidate_requires_sample_out_improvement() -> None:
    folds = {
        "train": _fold(),
        "validation": _fold(),
        "test": _fold(observation_months=18),
    }
    assert GrowthBreakoutIndustryBalanceService._gate_reasons(folds) == []
    assert GrowthBreakoutIndustryBalanceService._minimum_samples_ready(folds)


def test_industry_balance_rejects_concentrated_or_non_incremental_result() -> None:
    folds = {
        "train": _fold(),
        "validation": _fold(
            maximum_industry_weight=0.25,
            incremental_excess_vs_unconstrained=0,
        ),
        "test": _fold(
            observation_months=11,
            total_event_count=499,
            minimum_industry_count=4,
        ),
    }
    reasons = GrowthBreakoutIndustryBalanceService._gate_reasons(folds)
    assert "concentration:validation_weight_above_20pct" in reasons
    assert "increment:validation_not_above_unconstrained" in reasons
    assert "sample:test_months_below_12" in reasons
    assert "sample:test_events_below_500" in reasons
    assert "diversification:test_industries_below_5" in reasons
