from __future__ import annotations

from pathlib import Path

from app.growth_breakout_condition_research_service import (
    CONDITIONS,
    GrowthBreakoutConditionResearchService,
)
from app.migrations import migration_directory


def _fold(**overrides: object) -> dict[str, object]:
    evidence: dict[str, object] = {
        "observation_months": 24,
        "total_event_count": 1000,
        "average_monthly_events": 40,
        "evidence_coverage_ratio": 0.99,
        "mean_excess_forward_return_20": 0.01,
        "incremental_excess_vs_parent": 0.005,
        "positive_excess_month_ratio": 0.60,
        "mean_cost_adjusted_return_20": 0.01,
        "positive_return_ratio": 0.55,
        "maximum_industry_share": 0.20,
    }
    evidence.update(overrides)
    return evidence


def test_condition_storage_is_auditable_and_non_production() -> None:
    migration = (
        migration_directory() / "0082_growth_breakout_conditioned_research.sql"
    ).read_text(encoding="utf-8")
    for table in (
        "growth_breakout_condition_evidence",
        "growth_breakout_condition_event",
        "growth_breakout_condition_monthly_evaluation",
        "growth_breakout_condition_research_summary",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in migration
    assert "CHECK (production_scoring_changed = false)" in migration
    assert "financial_known_at IS NULL OR financial_known_at <= trade_date" in migration


def test_conditions_are_fixed_and_do_not_search_thresholds() -> None:
    assert set(CONDITIONS) == {
        "market_support",
        "industry_relative_strength",
        "financial_quality_guard",
        "full_confirmation",
    }
    source = (
        Path(__file__).parents[1]
        / "app"
        / "growth_breakout_condition_research_service.py"
    ).read_text(encoding="utf-8")
    assert "breadth_ratio>=0.50" in source
    assert "industry.constituent_count>=5" in source
    assert "financial.net_profit_parent>0" in source
    assert "production_ranking_changed" in source


def test_condition_candidate_requires_incremental_sample_out_value() -> None:
    folds = {
        "train": _fold(),
        "validation": _fold(),
        "test": _fold(observation_months=18),
    }
    assert GrowthBreakoutConditionResearchService._gate_reasons(
        "market_support", folds
    ) == []
    assert GrowthBreakoutConditionResearchService._minimum_samples_ready(folds)


def test_condition_gate_rejects_non_incremental_or_sparse_result() -> None:
    folds = {
        "train": _fold(),
        "validation": _fold(incremental_excess_vs_parent=0),
        "test": _fold(observation_months=11, total_event_count=499),
    }
    reasons = GrowthBreakoutConditionResearchService._gate_reasons(
        "market_support", folds
    )
    assert "increment:validation_not_above_parent" in reasons
    assert "sample:test_months_below_12" in reasons
    assert "sample:test_events_below_500" in reasons


def test_financial_conditions_fail_closed_on_training_coverage() -> None:
    folds = {
        "train": _fold(evidence_coverage_ratio=0.79),
        "validation": _fold(),
        "test": _fold(observation_months=18),
    }
    reasons = GrowthBreakoutConditionResearchService._gate_reasons(
        "financial_quality_guard", folds
    )
    assert "coverage:train_financial_below_80pct" in reasons
