from datetime import date

import numpy as np

from app.lightgbm_ablation_service import (
    ABLATION_CANDIDATES,
    PROTOCOL_VERSION,
    _metric_deltas,
    _slice_dataset,
    _validation_gate,
)
from app.migrations import migration_directory
from app.model_research_service import ResearchDataset


def test_ablation_budget_and_candidates_are_fixed() -> None:
    assert PROTOCOL_VERSION == "jz-lightgbm-single-feature-ablation-v1.0"
    assert ABLATION_CANDIDATES == (
        ("ABL-LIQUIDITY-R1", "liquidity_20_neutralized"),
        ("ABL-SIZE-R1", "size_log_mv_neutralized"),
    )


def test_slice_dataset_removes_only_registered_feature_column() -> None:
    dataset = ResearchDataset(
        features=np.asarray([[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]], dtype=np.float64),
        returns=np.asarray([0.1, 0.2], dtype=np.float64),
        relevance=np.asarray([0, 1], dtype=np.int64),
        qids=np.asarray([0, 0], dtype=np.int64),
        securities=["000001.SZ", "000002.SZ"],
        dates=[date(2026, 1, 1), date(2026, 1, 1)],
    )

    sliced = _slice_dataset(dataset, [0, 1, 2, 4])

    assert sliced.features.tolist() == [[1.0, 2.0, 3.0, 5.0], [6.0, 7.0, 8.0, 10.0]]
    assert sliced.returns is dataset.returns
    assert sliced.securities is dataset.securities


def test_validation_gate_uses_only_preregistered_validation_deltas() -> None:
    baseline = {
        "mean_rank_ic": 0.10,
        "mean_ndcg_at_20": 0.40,
        "mean_top20_return_after_cost_proxy": 0.02,
        "positive_rank_ic_ratio": 0.60,
    }
    passing = {
        "mean_rank_ic": 0.081,
        "mean_ndcg_at_20": 0.371,
        "mean_top20_return_after_cost_proxy": 0.0151,
        "positive_rank_ic_ratio": 0.551,
    }
    failing = {**passing, "mean_rank_ic": 0.079}

    assert _validation_gate(_metric_deltas(passing, baseline)) is True
    assert _validation_gate(_metric_deltas(failing, baseline)) is False


def test_ablation_database_contract_blocks_promotion_and_test_selection() -> None:
    migration = (migration_directory() / "0100_lightgbm_single_feature_ablation.sql").read_text(
        "utf-8"
    )
    service = (migration_directory().parent / "app" / "lightgbm_ablation_service.py").read_text(
        "utf-8"
    )

    assert "candidate_count BETWEEN 0 AND 2" in migration
    assert "parameter_search_performed = false" in migration
    assert "sealed_test_used_for_selection = false" in migration
    assert "model_promotion_authorized = false" in migration
    assert "production_ranking_changed = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert '"post_hoc_beta_used_for_selection": False' in service
    assert '"parameter_search_performed": False' in service
