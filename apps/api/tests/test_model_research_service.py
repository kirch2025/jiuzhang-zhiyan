from __future__ import annotations

import warnings
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest
from lightgbm.basic import LGBMDeprecationWarning

from app.model_research_service import (
    ALGORITHM_HORIZONS,
    LIGHTGBM_ALGORITHMS,
    LIGHTGBM_PARAMETER_TRIALS,
    LIGHTGBM_PARAMETERS,
    MODEL_RESEARCH_VERSION,
    PRIMARY_FIXED_TRIAL_CODE,
    SAMPLING_PROTOCOL_VERSION,
    XGBOOST_PARAMETERS,
    ModelResearchService,
    ResearchDataset,
    _ndcg_at_k,
    _population_stability_index,
    _relevance_by_date,
)


def _synthetic_rank_dataset(
    *,
    start: date,
    inverse_target: bool = False,
    seed: int,
) -> ResearchDataset:
    rng = np.random.default_rng(seed)
    group_count = 18
    rows_per_group = 30
    row_count = group_count * rows_per_group
    features = rng.normal(size=(row_count, 5)).astype(np.float64)
    direction = -1.0 if inverse_target else 1.0
    returns = (
        direction * features[:, 0]
        + 0.25 * features[:, 1]
        + rng.normal(scale=0.05, size=row_count)
    ).astype(np.float64)
    qids = np.repeat(np.arange(group_count, dtype=np.int64), rows_per_group)
    dates = [
        start + timedelta(days=int(group))
        for group in qids
    ]
    return ResearchDataset(
        features=features,
        returns=returns,
        relevance=_relevance_by_date(returns, qids),
        qids=qids,
        securities=[f"{index:06d}.SZ" for index in range(row_count)],
        dates=dates,
    )


def test_rankers_explicitly_optimize_and_validate_the_same_top20_boundary() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "model_research_service.py"
    ).read_text("utf-8")

    assert LIGHTGBM_PARAMETERS["lambdarank_truncation_level"] == 23
    assert XGBOOST_PARAMETERS["eval_metric"] == "ndcg@20"
    assert XGBOOST_PARAMETERS["lambdarank_pair_method"] == "topk"
    assert XGBOOST_PARAMETERS["lambdarank_num_pair_per_sample"] == 23
    assert XGBOOST_PARAMETERS["early_stopping_rounds"] == 20
    assert "eval_at=[20, 50]" in source
    assert "eval_X=validation.features" in source
    assert "eval_y=validation.relevance" in source
    assert "eval_set=[(validation.features, validation.relevance)]" in source
    assert "eval_qid=[validation.qids]" in source


def test_monthly_scheduler_only_runs_on_first_configured_weekday(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = ModelResearchService()
    expected = uuid4()
    monkeypatch.setattr(
        service,
        "state",
        lambda: {
            "control": {
                "trigger_mode": "automatic",
                "schedule_frequency": "monthly",
                "weekly_day": 5,
                "scheduled_time": "09:30",
            }
        },
    )
    monkeypatch.setattr(service, "prepare_job", lambda **_: expected)

    assert service.schedule_if_due(datetime(2026, 8, 1, 9, 29)) is None
    assert service.schedule_if_due(datetime(2026, 8, 1, 9, 30)) == expected
    assert service.schedule_if_due(datetime(2026, 8, 8, 9, 30)) is None


def test_long_window_profile_is_bounded_and_promotion_stays_manual() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0095_long_window_model_lifecycle.sql"
    ).read_text("utf-8")

    assert "max_trade_days=1400" in migration
    assert "per_day_cap=300" in migration
    assert "max_rows=420000" in migration
    assert "hard_timeout_seconds=3600" in migration
    assert "schedule_frequency='monthly'" in migration
    assert "quarterly_manual_review_required=true" in migration
    assert "automatic_execution_allowed=false" in migration


def test_xgboost_uses_validation_early_stopping_and_persists_best_tree_lineage() -> None:
    service = ModelResearchService()
    train = _synthetic_rank_dataset(start=date(2024, 1, 1), seed=1)
    validation = _synthetic_rank_dataset(
        start=date(2025, 1, 1), inverse_target=True, seed=2
    )
    test = _synthetic_rank_dataset(start=date(2026, 1, 1), seed=3)

    xgboost = service._train_and_evaluate(
        "xgboost_ranker", train, validation, test, per_day_cap=30
    )
    training = xgboost["training"]

    assert training["evaluation_set"] == "validation"
    assert training["test_used_for_training"] is False
    assert training["optimization_metric"] == "ndcg@20"
    assert training["native_iteration_origin"] == "zero_based"
    assert training["best_tree_count"] == training["native_best_iteration"] + 1
    assert 0 < training["best_tree_count"] <= training["iterations_evaluated"]
    assert training["iterations_evaluated"] < training["maximum_iterations"]
    assert training["stopped_early"] is True
    assert training["validation_api"] == "eval_set_eval_qid"
    assert training["runtime"]["library"] == "xgboost"
    assert training["runtime"]["library_version"]
    diagnosis = training["early_stop_diagnosis"]
    assert diagnosis["version"] == "jz-early-stop-diagnosis-v1.0"
    assert diagnosis["automatic_parameter_change_allowed"] is False
    assert diagnosis["diagnosis_code"]
    assert diagnosis["next_action"]
    assert xgboost["hyperparameters"]["_training"] == training

    reloaded_scores = service._predict_artifact(
        {
            "artifact_format": xgboost["artifact_format"],
            "artifact_payload": xgboost["artifact_payload"],
            "hyperparameters": xgboost["hyperparameters"],
        },
        test.features,
    )
    assert len(reloaded_scores) == len(test.features)
    assert np.all(np.isfinite(reloaded_scores))


def test_lightgbm_and_xgboost_share_identical_split_fingerprints() -> None:
    service = ModelResearchService()
    train = _synthetic_rank_dataset(start=date(2024, 1, 1), seed=11)
    validation = _synthetic_rank_dataset(start=date(2025, 1, 1), seed=12)
    test = _synthetic_rank_dataset(start=date(2026, 1, 1), seed=13)

    lightgbm = service._train_and_evaluate(
        "lightgbm_lambdarank", train, validation, test, per_day_cap=30
    )
    xgboost = service._train_and_evaluate(
        "xgboost_ranker", train, validation, test, per_day_cap=30
    )

    assert (
        lightgbm["training"]["split_fingerprints"]
        == xgboost["training"]["split_fingerprints"]
    )
    assert lightgbm["training"]["optimization_metric"] == "ndcg@20"
    assert xgboost["training"]["optimization_metric"] == "ndcg@20"
    assert lightgbm["training"]["test_used_for_training"] is False
    assert xgboost["training"]["test_used_for_training"] is False
    parameter_search = lightgbm["parameter_search"]
    assert parameter_search["bounded"] is True
    assert parameter_search["trial_budget"] == 4
    assert parameter_search["selection_set"] == "validation"
    assert parameter_search["test_used_for_selection"] is False
    assert len(parameter_search["trials"]) == len(LIGHTGBM_PARAMETER_TRIALS)
    assert sum(bool(trial["selected"]) for trial in parameter_search["trials"]) == 1
    assert all(trial["test_used_for_selection"] is False for trial in parameter_search["trials"])


def test_v14_primary_candidate_locks_p3_to_isolate_sampling_change() -> None:
    service = ModelResearchService()
    train = _synthetic_rank_dataset(start=date(2024, 1, 1), seed=211)
    validation = _synthetic_rank_dataset(start=date(2025, 1, 1), seed=212)
    test = _synthetic_rank_dataset(start=date(2026, 1, 1), seed=213)

    result = service._train_and_evaluate(
        "lightgbm_lambdarank",
        train,
        validation,
        test,
        per_day_cap=30,
        fixed_lightgbm_trial_code=PRIMARY_FIXED_TRIAL_CODE,
    )

    search = result["parameter_search"]
    assert MODEL_RESEARCH_VERSION == "v1.4"
    assert search["trial_budget"] == 1
    assert search["fixed_trial_code"] == "P3_SHALLOW_DIVERSIFIED"
    assert search["isolated_variable"] == "training_cross_section_sampling_only"
    assert [trial["trial_code"] for trial in search["trials"]] == [
        "P3_SHALLOW_DIVERSIFIED"
    ]
    assert search["trials"][0]["selected"] is True


def test_v14_sampling_query_is_pit_stratified_and_deterministic() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "model_research_service.py"
    ).read_text("utf-8")

    assert SAMPLING_PROTOCOL_VERSION == "jz-stratified-cross-section-sample-v1.0"
    assert "membership.classification_source='SW2021'" in source
    assert "membership.valid_from<=processed.trade_date" in source
    assert "processed.trade_date<membership.valid_to_exclusive" in source
    assert "ntile(3) over" in source
    assert "raw_size_log_mv" in source
    assert "raw_liquidity_20" in source
    assert "stratum_rank - 0.5" in source
    assert "proportional_sample_rank <= %s" in source
    assert "historical_replay_not_sealed" in source
    assert "production_release_pointer" not in source


def test_sampling_evidence_reports_true_sample_to_eligible_coverage() -> None:
    dataset = _synthetic_rank_dataset(start=date(2024, 1, 1), seed=301)
    unique_dates = sorted(set(dataset.dates))
    dataset = ResearchDataset(
        features=dataset.features,
        returns=dataset.returns,
        relevance=dataset.relevance,
        qids=dataset.qids,
        securities=dataset.securities,
        dates=dataset.dates,
        industry_keys=["I1" if index % 2 else "I2" for index in range(len(dataset.dates))],
        size_buckets=np.tile(np.asarray([1, 2, 3]), len(dataset.dates) // 3),
        liquidity_buckets=np.tile(
            np.asarray([3, 2, 1]), len(dataset.dates) // 3
        ),
        eligible_universe_sizes={item: 60 for item in unique_dates},
    )

    evidence = ModelResearchService._sampling_evidence(dataset)

    assert evidence["protocol_version"] == SAMPLING_PROTOCOL_VERSION
    assert evidence["sample_rows"] == 540
    assert evidence["eligible_rows"] == 1080
    assert evidence["sampling_coverage_ratio"] == 0.5
    assert evidence["minimum_rows_per_day"] == 30
    assert evidence["maximum_rows_per_day"] == 30
    assert evidence["industry_count"] == 2
    assert evidence["selection_or_promotion_allowed"] is False


def test_psi_is_small_for_same_distribution_and_flags_shift() -> None:
    reference = np.linspace(-2.0, 2.0, 1000, dtype=np.float64)
    same = reference.copy()
    shifted = reference + 3.0

    assert _population_stability_index(reference, same) < 1e-8
    assert _population_stability_index(reference, shifted) > 0.25


def test_lightgbm_family_has_explicit_5_20_60_day_research_tracks() -> None:
    assert LIGHTGBM_ALGORITHMS == (
        "lightgbm_lambdarank_5d",
        "lightgbm_lambdarank",
        "lightgbm_lambdarank_60d",
    )
    assert [ALGORITHM_HORIZONS[code] for code in LIGHTGBM_ALGORITHMS] == [5, 20, 60]

    label_source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "factor_research_service.py"
    ).read_text("utf-8")
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0091_multi_horizon_lightgbm_research.sql"
    ).read_text("utf-8")
    assert "forward_return_60" in label_source
    assert "label_60_available_date" in label_source
    assert "model_research_parameter_trial" in migration
    assert "test_used_for_selection=false" in migration


def test_lightgbm_family_uses_supported_validation_api_and_records_runtime() -> None:
    service = ModelResearchService()
    train = _synthetic_rank_dataset(start=date(2024, 1, 1), seed=101)
    validation = _synthetic_rank_dataset(start=date(2025, 1, 1), seed=102)
    test = _synthetic_rank_dataset(start=date(2026, 1, 1), seed=103)

    with warnings.catch_warnings():
        warnings.simplefilter("error", LGBMDeprecationWarning)
        results = {
            code: service._train_and_evaluate(
                code, train, validation, test, per_day_cap=30
            )
            for code in LIGHTGBM_ALGORITHMS
        }

    split_fingerprints = {
        tuple(sorted(result["training"]["split_fingerprints"].items()))
        for result in results.values()
    }
    assert len(split_fingerprints) == 1
    for result in results.values():
        training = result["training"]
        assert training["validation_api"] == "eval_X_eval_y"
        assert training["runtime"]["library"] == "lightgbm"
        assert training["runtime"]["library_version"].startswith("4.7.")
        assert training["runtime"]["python_version"]
        assert training["runtime"]["numpy_version"]
        assert training["test_used_for_training"] is False
        diagnosis = training["early_stop_diagnosis"]
        assert 0 < diagnosis["best_iteration_ratio"] <= 1
        assert diagnosis["train_relevance_levels"] > 1
        assert diagnosis["validation_relevance_levels"] > 1
        assert result["hyperparameters"]["_training"] == training


def test_fair_backtest_loads_best_tree_metadata_with_the_artifact() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "short_backtest_service.py"
    ).read_text("utf-8")

    assert "select artifact_format, artifact_payload, hyperparameters" in source
    assert "ModelResearchService._predict_artifact(dict(artifact), features)" in source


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
