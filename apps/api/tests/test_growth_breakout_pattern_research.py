from __future__ import annotations

from pathlib import Path

from app.growth_breakout_pattern_research_service import (
    GrowthBreakoutPatternResearchService,
)
from app.migrations import migration_directory


def _fold(**overrides: object) -> dict[str, object]:
    evidence: dict[str, object] = {
        "observation_months": 24,
        "total_event_count": 1000,
        "average_monthly_events": 40,
        "mean_excess_forward_return_20": 0.01,
        "positive_excess_month_ratio": 0.60,
        "mean_cost_adjusted_return_20": 0.01,
        "positive_return_ratio": 0.55,
        "maximum_industry_share": 0.20,
    }
    evidence.update(overrides)
    return evidence


def test_pattern_event_storage_is_sparse_auditable_and_non_production() -> None:
    migration = (
        migration_directory() / "0081_growth_breakout_pattern_event_research.sql"
    ).read_text(encoding="utf-8")
    for table in (
        "growth_breakout_pattern_event",
        "growth_breakout_pattern_monthly_evaluation",
        "growth_breakout_pattern_research_summary",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in migration
    assert "CHECK (production_scoring_changed = false)" in migration
    assert "CHECK (evaluation_available_date > trade_date)" in migration
    assert "first signal per security and calendar month" in migration


def test_pattern_scan_reuses_verified_volume_ratio_without_heavy_bar_join() -> None:
    source = (
        Path(__file__).parents[1] / "app" / "growth_breakout_pattern_research_service.py"
    ).read_text(encoding="utf-8")
    build_events = source.split("def _build_events", 1)[1].split("def _evaluate", 1)[0]
    assert "metric.volume_ratio" in build_events
    assert "join daily_bar" not in build_events
    assert "join adjustment_factor" not in build_events
    assert "join daily_factor_processed" not in build_events
    assert "connection.rollback()" in source


def test_pattern_scan_uses_bounded_security_batches() -> None:
    securities = [f"{index:06d}.SZ" for index in range(901)]
    batches = GrowthBreakoutPatternResearchService._security_batches(securities)
    assert [len(batch) for batch in batches] == [300, 300, 300, 1]
    assert batches[0][0] == "000000.SZ"
    assert batches[-1][-1] == "000900.SZ"


def test_pattern_market_benchmark_is_precomputed_once_per_run() -> None:
    source = (
        Path(__file__).parents[1] / "app" / "growth_breakout_pattern_research_service.py"
    ).read_text(encoding="utf-8")
    assert "create temporary table tmp_growth_breakout_market_benchmark" in source


def test_pattern_candidate_requires_all_validation_and_test_gates() -> None:
    folds = {"validation": _fold(), "test": _fold(observation_months=18)}
    assert GrowthBreakoutPatternResearchService._gate_reasons(folds) == []
    assert GrowthBreakoutPatternResearchService._minimum_samples_ready(folds)


def test_pattern_gate_rejects_negative_excess_and_industry_concentration() -> None:
    folds = {
        "validation": _fold(mean_excess_forward_return_20=0),
        "test": _fold(observation_months=18, maximum_industry_share=0.36),
    }
    reasons = GrowthBreakoutPatternResearchService._gate_reasons(folds)
    assert "excess:validation_mean_not_positive" in reasons
    assert "concentration:test_industry_share_above_35pct" in reasons


def test_pattern_gate_fails_closed_for_sparse_samples() -> None:
    folds = {
        "validation": _fold(total_event_count=499),
        "test": _fold(observation_months=11, total_event_count=499),
    }
    assert not GrowthBreakoutPatternResearchService._minimum_samples_ready(folds)
    reasons = GrowthBreakoutPatternResearchService._gate_reasons(folds)
    assert "sample:validation_events_below_500" in reasons
    assert "sample:test_months_below_12" in reasons
