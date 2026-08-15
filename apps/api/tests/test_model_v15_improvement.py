from pathlib import Path

import numpy as np

from app.model_research_service import (
    TOP_REFINED_RELEVANCE_PROTOCOL,
    _relevance_by_date,
)
from app.model_v15_improvement_service import ModelV15ImprovementService

ROOT = Path(__file__).resolve().parents[1]


def test_top_refined_label_only_splits_the_original_top_twenty_percent() -> None:
    returns = np.arange(100, dtype=np.float64)
    qids = np.zeros(100, dtype=np.int64)

    relevance = _relevance_by_date(
        returns,
        qids,
        protocol=TOP_REFINED_RELEVANCE_PROTOCOL,
    )

    assert np.bincount(relevance, minlength=7).tolist() == [20, 20, 20, 20, 10, 5, 5]


def test_v15_validation_rule_rejects_a_replay_only_improvement() -> None:
    base = {
        "validation": {
            "mean_rank_ic": 0.05,
            "mean_ndcg_at_20": 0.40,
            "mean_top_bottom_spread": 0.04,
            "mean_top20_return_after_cost_proxy": 0.03,
            "five_day_top20_turnover_proxy": 0.65,
        },
        "test": {
            "mean_rank_ic": 0.08,
            "mean_ndcg_at_20": 0.40,
            "mean_top_bottom_spread": -0.01,
            "mean_top20_return_after_cost_proxy": 0.03,
            "five_day_top20_turnover_proxy": 0.65,
        },
    }
    candidate = {
        "validation": {
            "mean_rank_ic": -0.06,
            "mean_ndcg_at_20": 0.20,
            "mean_top_bottom_spread": 0.02,
            "mean_top20_return_after_cost_proxy": 0.029,
            "five_day_top20_turnover_proxy": 0.59,
        },
        "test": {
            "mean_rank_ic": -0.01,
            "mean_ndcg_at_20": 0.18,
            "mean_top_bottom_spread": 0.03,
            "mean_top20_return_after_cost_proxy": 0.038,
            "five_day_top20_turnover_proxy": 0.57,
        },
    }

    summary = ModelV15ImprovementService._result_summary(base, candidate)

    assert summary["hypothesis_supported_on_validation"] is False
    assert summary["promotion_allowed"] is False
    assert summary["candidate_disposition"] == "reject_or_rethink_label_before_any_new_change"
    assert "不计为未触碰测试" in summary["historical_replay_boundary"]


def test_v15_database_and_worker_contract_stay_research_only() -> None:
    migration = (ROOT / "migrations" / "0122_model_v15_top_label_experiment.sql").read_text(
        "utf-8"
    )
    worker = (ROOT / "app" / "sync_worker.py").read_text("utf-8")
    router = (ROOT / "app" / "model_evidence_router.py").read_text("utf-8")

    assert "20d_cross_section_relevance_label" in migration
    assert "may_replace_champion=false" in migration
    assert "automatic_execution_allowed=false" in migration
    assert '"model_v15_label_experiment"' in worker
    assert "/api/v1/research/model-improvement-workbench/prepare" in router
