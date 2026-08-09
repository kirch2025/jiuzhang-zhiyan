from __future__ import annotations

from pathlib import Path

import numpy as np

from app.model_research_service import (
    ModelResearchService,
    _ndcg_at_k,
    _relevance_by_date,
)


def test_relevance_is_bounded_and_calculated_within_each_trade_date() -> None:
    returns = np.asarray([0.01, 0.02, 0.03, 0.04, 0.05] * 2, dtype=np.float64)
    qids = np.asarray([0] * 5 + [1] * 5, dtype=np.int64)

    relevance = _relevance_by_date(returns, qids)

    assert relevance.tolist() == [0, 1, 2, 3, 4] * 2


def test_ndcg_rewards_the_correct_cross_sectional_order() -> None:
    relevance = np.asarray([0, 1, 2, 3, 4], dtype=np.int64)
    correct = np.asarray([0, 1, 2, 3, 4], dtype=np.float64)
    reversed_scores = correct[::-1]

    assert _ndcg_at_k(relevance, correct, 5) == 1.0
    assert _ndcg_at_k(relevance, reversed_scores, 5) < 1.0


def test_scorecard_is_multidimensional_not_profit_only() -> None:
    validation = {
        "mean_rank_ic": 0.03,
        "mean_ndcg_at_20": 0.60,
        "positive_rank_ic_ratio": 0.55,
        "rank_ic_ir": 0.20,
        "mean_top_bottom_spread": -0.01,
        "mean_top20_return_after_cost_proxy": -0.01,
        "coverage_ratio": 0.90,
        "five_day_top20_turnover_proxy": 0.70,
    }
    test = dict(validation)

    scorecard = ModelResearchService._scorecard(validation, test)

    assert scorecard["prediction_quality"] == 100
    assert scorecard["cross_period_stability"] == 100
    assert scorecard["portfolio_return_proxy"] == 0
    assert scorecard["tradability_proxy"] == 100
    assert scorecard["composite_score"] == 75
    assert "不等于盈利概率" in scorecard["boundary"]


def test_daily_inference_contract_separates_mature_labels_from_latest_scores() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0068_challenger_model_artifacts_and_daily_scores.sql"
    ).read_text("utf-8")
    retry_migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0069_challenger_inference_retry_contract.sql"
    ).read_text("utf-8")

    assert "model_research_artifact" in migration
    assert "model_research_inference_run" in migration
    assert "daily_challenger_model_score" in migration
    assert "signal_available_date" in migration
    assert "CHECK (automatic_execution_allowed = false)" in migration
    assert "UNIQUE (model_run_id, factor_trade_date)" in migration
    assert "DROP CONSTRAINT IF EXISTS" in retry_migration
    assert "model_research_inference_retry_lookup_idx" in retry_migration
    full_universe_migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0070_challenger_full_universe_inference.sql"
    ).read_text("utf-8")
    assert "PRIMARY KEY (inference_run_id, algorithm_code, ts_code)" in full_universe_migration
