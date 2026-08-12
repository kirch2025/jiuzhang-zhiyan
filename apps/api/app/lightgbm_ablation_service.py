from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_service import (
    EARLY_STOPPING_ROUNDS,
    FEATURE_COLUMNS,
    RANKING_EVAL_METRIC,
    ModelResearchService,
    ResearchDataset,
)
from .portfolio_beta_exposure_diagnostic_service import (
    LOOKBACK_DAYS,
    MINIMUM_OBSERVATIONS,
    PortfolioBetaExposureDiagnosticService,
)
from .portfolio_beta_factor_attribution_service import _correlation
from .short_backtest_service import ShortBacktestService

PROTOCOL_VERSION = "jz-lightgbm-single-feature-ablation-v1.0"
MAX_RUNTIME_SECONDS = 300
TWELVE = Decimal("0.000000000001")
ABLATION_CANDIDATES = (
    ("ABL-LIQUIDITY-R1", "liquidity_20_neutralized"),
    ("ABL-SIZE-R1", "size_log_mv_neutralized"),
)
VALIDATION_LIMITS = {
    "mean_rank_ic_delta_floor": -0.02,
    "mean_ndcg_at_20_delta_floor": -0.03,
    "mean_top20_return_after_cost_proxy_delta_floor": -0.005,
    "positive_rank_ic_ratio_delta_floor": -0.05,
}


class LightGBMAblationError(RuntimeError):
    """Raised when the fixed two-candidate ablation cannot remain auditable."""


@dataclass(frozen=True)
class TrainedAblation:
    artifact_payload: bytes
    artifact_checksum: str
    hyperparameters: dict[str, Any]
    validation_metrics: dict[str, Any]
    test_metrics: dict[str, Any]
    scorecard: dict[str, Any]
    feature_importance: list[dict[str, Any]]
    best_tree_count: int


def _metric(value: float | Decimal | None) -> str | None:
    if value is None or not np.isfinite(float(value)):
        return None
    return str(Decimal(str(value)).quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _slice_dataset(dataset: ResearchDataset, indexes: list[int]) -> ResearchDataset:
    return ResearchDataset(
        features=dataset.features[:, indexes],
        returns=dataset.returns,
        relevance=dataset.relevance,
        qids=dataset.qids,
        securities=dataset.securities,
        dates=dataset.dates,
    )


def _metric_deltas(candidate: dict[str, Any], baseline: dict[str, Any]) -> dict[str, str]:
    keys = (
        "mean_rank_ic",
        "mean_ndcg_at_20",
        "mean_top20_return_after_cost_proxy",
        "positive_rank_ic_ratio",
    )
    return {
        key: _metric(float(candidate[key]) - float(baseline[key])) or "0.000000000000"
        for key in keys
    }


def _validation_gate(deltas: dict[str, str]) -> bool:
    return (
        float(deltas["mean_rank_ic"]) >= VALIDATION_LIMITS["mean_rank_ic_delta_floor"]
        and float(deltas["mean_ndcg_at_20"]) >= VALIDATION_LIMITS["mean_ndcg_at_20_delta_floor"]
        and float(deltas["mean_top20_return_after_cost_proxy"])
        >= VALIDATION_LIMITS["mean_top20_return_after_cost_proxy_delta_floor"]
        and float(deltas["positive_rank_ic_ratio"])
        >= VALIDATION_LIMITS["positive_rank_ic_ratio_delta_floor"]
    )


class LightGBMAblationService:
    """Run two fixed single-feature ablations without production side effects."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.model_service = ModelResearchService(self.store)

    def run(self, source_attribution_id: UUID | None = None) -> dict[str, Any]:
        batch_id = uuid4()
        started = time.monotonic()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._load_source(connection, source_attribution_id)
            contract = self._registered_contract(source)
            connection.execute(
                """
                insert into model_lightgbm_ablation_batch(
                    id, protocol_version, status, source_factor_attribution_id,
                    source_research_model_run_id, source_artifact_checksum,
                    evaluation_start, evaluation_end, registered_contract
                ) values (%s, %s, 'running', %s, %s, %s, %s, %s, %s)
                """,
                (
                    batch_id,
                    PROTOCOL_VERSION,
                    source["factor_attribution_id"],
                    source["research_model_run_id"],
                    source["artifact_checksum"],
                    source["evaluation_start"],
                    source["evaluation_end"],
                    Jsonb(contract),
                ),
            )
            connection.commit()

        try:
            with open_database(self.store) as connection:
                parameters = dict(source["run_parameters"])
                dates, split = self.model_service._select_dates(connection, parameters)
                full = self.model_service._load_dataset(connection, dates, parameters, 20)
                train, validation, test = self.model_service._split_dataset(full, split)
                self._verify_source_split(source, train, validation, test)
                feature_columns = [column for _, column in FEATURE_COLUMNS]
                baseline_metrics = dict(source["source_metrics"])
                baseline_validation = dict(baseline_metrics["validation"])
                baseline_test = dict(baseline_metrics["test"])
                items: list[dict[str, Any]] = []
                for candidate_code, removed_feature in ABLATION_CANDIDATES:
                    self._check_timeout(started)
                    keep_indexes = [
                        index
                        for index, column in enumerate(feature_columns)
                        if column != removed_feature
                    ]
                    keep_columns = [feature_columns[index] for index in keep_indexes]
                    trained = self._train(
                        _slice_dataset(train, keep_indexes),
                        _slice_dataset(validation, keep_indexes),
                        _slice_dataset(test, keep_indexes),
                        keep_columns,
                        source,
                    )
                    validation_deltas = _metric_deltas(
                        trained.validation_metrics, baseline_validation
                    )
                    test_deltas = _metric_deltas(trained.test_metrics, baseline_test)
                    gate_passed = _validation_gate(validation_deltas)
                    artifact = {
                        "artifact_format": "lightgbm_text",
                        "artifact_payload": trained.artifact_payload,
                        "artifact_checksum": trained.artifact_checksum,
                        "hyperparameters": trained.hyperparameters,
                    }
                    beta_diagnostic = self._beta_diagnostic(
                        connection,
                        source,
                        artifact,
                        keep_columns,
                        started,
                    )
                    item = {
                        "candidate_code": candidate_code,
                        "removed_feature": removed_feature,
                        "feature_schema": keep_columns,
                        "artifact_checksum": trained.artifact_checksum,
                        "best_tree_count": trained.best_tree_count,
                        "validation_metrics": trained.validation_metrics,
                        "validation_deltas": validation_deltas,
                        "sealed_test_metrics": trained.test_metrics,
                        "sealed_test_deltas": test_deltas,
                        "scorecard": trained.scorecard,
                        "feature_importance": trained.feature_importance,
                        "beta_diagnostic": beta_diagnostic,
                        "validation_gate_passed": gate_passed,
                        "assessment": (
                            "future_observation_candidate" if gate_passed else "validation_rejected"
                        ),
                        "selection_set": "validation",
                        "sealed_test_used_for_selection": False,
                        "post_hoc_beta_used_for_selection": False,
                    }
                    self._save_item(connection, batch_id, item, trained)
                    items.append(item)
                summary = self._summary(source, contract, items)
                fingerprint = hashlib.sha256(_canonical(summary).encode("utf-8")).hexdigest()
                connection.execute(
                    """
                    update model_lightgbm_ablation_batch
                    set status='succeeded', candidate_count=%s, summary=%s,
                        evidence_fingerprint=%s,
                        parameter_search_performed=false,
                        sealed_test_used_for_selection=false,
                        model_promotion_authorized=false,
                        production_ranking_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (len(items), Jsonb(summary), fingerprint, batch_id),
                )
                connection.commit()
            return {
                "batch_id": str(batch_id),
                "status": "succeeded",
                "evidence_fingerprint": fingerprint,
                **summary,
            }
        except Exception as exc:
            self._mark_failed(batch_id, str(exc))
            raise

    @staticmethod
    def _load_source(connection: Any, attribution_id: UUID | None) -> dict[str, Any]:
        row = connection.execute(
            """
            select attribution.id as factor_attribution_id,
                   attribution.source_research_model_run_id as research_model_run_id,
                   attribution.source_backtest_run_id as backtest_run_id,
                   attribution.evaluation_start, attribution.evaluation_end,
                   attribution.attribution,
                   research.parameters as run_parameters,
                   artifact.artifact_checksum, artifact.hyperparameters,
                   result.metrics as source_metrics,
                   backtest.tradeability_run_id
            from backtest_port_beta_factor_attribution_snapshot attribution
            join model_research_run research
              on research.id=attribution.source_research_model_run_id
            join model_research_artifact artifact
              on artifact.run_id=research.id
             and artifact.algorithm_code='lightgbm_lambdarank'
            join model_research_model_result result
              on result.run_id=research.id
             and result.algorithm_code='lightgbm_lambdarank'
            join backtest_run backtest
              on backtest.id=attribution.source_backtest_run_id
            where attribution.status='succeeded'
              and (%s::uuid is null or attribution.id=%s)
            order by attribution.completed_at desc
            limit 1
            """,
            (attribution_id, attribution_id),
        ).fetchone()
        if row is None:
            raise LightGBMAblationError("没有可用于消融研究的成功Beta因子归因快照")
        return dict(row)

    @staticmethod
    def _registered_contract(source: dict[str, Any]) -> dict[str, Any]:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "source_artifact_checksum": str(source["artifact_checksum"]),
            "candidate_budget": 2,
            "candidates": [
                {"candidate_code": code, "removed_feature": feature}
                for code, feature in ABLATION_CANDIDATES
            ],
            "all_other_features_unchanged": True,
            "hyperparameters_frozen_from_source": True,
            "parameter_search_performed": False,
            "training_seed_unchanged": True,
            "split_unchanged": True,
            "selection_set": "validation",
            "sealed_test_used_for_selection": False,
            "post_hoc_beta_used_for_selection": False,
            "validation_limits": VALIDATION_LIMITS,
            "model_promotion_authorized": False,
            "production_ranking_changed": False,
            "automatic_execution_allowed": False,
        }

    @staticmethod
    def _verify_source_split(
        source: dict[str, Any],
        train: ResearchDataset,
        validation: ResearchDataset,
        test: ResearchDataset,
    ) -> None:
        hyperparameters = dict(source["hyperparameters"])
        training = dict(hyperparameters.get("_training") or {})
        expected = dict(training.get("split_fingerprints") or {})
        actual = {
            "train": ModelResearchService._dataset_fingerprint(train),
            "validation": ModelResearchService._dataset_fingerprint(validation),
            "test": ModelResearchService._dataset_fingerprint(test),
        }
        if not expected or actual != expected:
            raise LightGBMAblationError("重新加载的数据切分与冻结主模型血缘不一致")

    def _train(
        self,
        train: ResearchDataset,
        validation: ResearchDataset,
        test: ResearchDataset,
        feature_columns: list[str],
        source: dict[str, Any],
    ) -> TrainedAblation:
        from lightgbm import LGBMRanker, early_stopping

        source_parameters = dict(source["hyperparameters"])
        hyperparameters = {
            key: value for key, value in source_parameters.items() if key != "_training"
        }
        model = LGBMRanker(**hyperparameters)
        model.fit(
            train.features,
            train.relevance,
            group=np.bincount(train.qids).tolist(),
            eval_X=validation.features,
            eval_y=validation.relevance,
            eval_group=[np.bincount(validation.qids).tolist()],
            eval_at=[20, 50],
            callbacks=[
                early_stopping(
                    EARLY_STOPPING_ROUNDS,
                    first_metric_only=True,
                    verbose=False,
                )
            ],
        )
        best_tree_count = int(model.best_iteration_)
        if best_tree_count <= 0:
            raise LightGBMAblationError("消融候选未生成有效Early Stopping树数")
        validation_scores = np.asarray(
            model.predict(validation.features, num_iteration=best_tree_count),
            dtype=np.float64,
        )
        test_scores = np.asarray(
            model.predict(test.features, num_iteration=best_tree_count),
            dtype=np.float64,
        )
        per_day_cap = int(dict(source["run_parameters"])["per_day_cap"])
        validation_metrics = self.model_service._evaluate_period(
            validation, validation_scores, per_day_cap
        )
        test_metrics = self.model_service._evaluate_period(test, test_scores, per_day_cap)
        scorecard = self.model_service._scorecard(validation_metrics, test_metrics)
        raw_importance = np.asarray(model.feature_importances_, dtype=np.float64)
        total_importance = float(np.sum(raw_importance)) or 1.0
        factor_by_column = {column: factor for factor, column in FEATURE_COLUMNS}
        feature_importance = [
            {
                "factor_code": factor_by_column[column],
                "source_column": column,
                "importance": round(float(value / total_importance), 8),
            }
            for column, value in zip(feature_columns, raw_importance, strict=True)
        ]
        payload = model.booster_.model_to_string().encode("utf-8")
        training = {
            "protocol_version": PROTOCOL_VERSION,
            "optimization_metric": RANKING_EVAL_METRIC,
            "best_tree_count": best_tree_count,
            "early_stopping_rounds": EARLY_STOPPING_ROUNDS,
            "selection_set": "validation",
            "sealed_test_used_for_selection": False,
            "parameter_search_performed": False,
            "source_split_fingerprints": dict(
                dict(source["hyperparameters"]).get("_training", {})
            ).get("split_fingerprints", {}),
        }
        return TrainedAblation(
            artifact_payload=payload,
            artifact_checksum=hashlib.sha256(payload).hexdigest(),
            hyperparameters={**hyperparameters, "_training": training},
            validation_metrics=validation_metrics,
            test_metrics=test_metrics,
            scorecard=scorecard,
            feature_importance=feature_importance,
            best_tree_count=best_tree_count,
        )

    def _beta_diagnostic(
        self,
        connection: Any,
        source: dict[str, Any],
        artifact: dict[str, Any],
        feature_columns: list[str],
        started: float,
    ) -> dict[str, Any]:
        correlations: list[float] = []
        dates: list[dict[str, Any]] = []
        for signal_date, execution_date in PortfolioBetaExposureDiagnosticService._signal_dates(
            connection, source["backtest_run_id"]
        ):
            self._check_timeout(started)
            candidates = PortfolioBetaExposureDiagnosticService._ranked_universe(
                connection,
                source["tradeability_run_id"],
                signal_date,
                execution_date,
                artifact,
                feature_columns,
            )
            beta_by_code, _ = ShortBacktestService._candidate_beta_evidence(
                connection,
                signal_date,
                [str(item["ts_code"]) for item in candidates],
                lookback=LOOKBACK_DAYS,
                minimum_observations=MINIMUM_OBSERVATIONS,
            )
            pairs = [
                (float(item["model_score"]), float(beta_by_code[str(item["ts_code"])][0]))
                for item in candidates
                if str(item["ts_code"]) in beta_by_code
            ]
            correlation = _correlation(
                np.asarray([item[0] for item in pairs], dtype=np.float64),
                np.asarray([item[1] for item in pairs], dtype=np.float64),
            )
            if correlation is not None:
                correlations.append(correlation)
            dates.append(
                {
                    "signal_date": signal_date.isoformat(),
                    "beta_complete_count": len(pairs),
                    "model_score_beta_pearson": _metric(correlation),
                }
            )
        source_attribution = dict(source["attribution"])
        baseline = float(source_attribution["aggregate"]["mean_model_score_beta_pearson"])
        candidate = sum(correlations) / len(correlations) if correlations else None
        return {
            "role": "post_hoc_diagnostic_only",
            "used_for_selection": False,
            "baseline_mean_model_score_beta_pearson": _metric(baseline),
            "candidate_mean_model_score_beta_pearson": _metric(candidate),
            "change_toward_higher_beta": _metric(
                candidate - baseline if candidate is not None else None
            ),
            "dates": dates,
        }

    @staticmethod
    def _save_item(
        connection: Any,
        batch_id: UUID,
        item: dict[str, Any],
        trained: TrainedAblation,
    ) -> None:
        connection.execute(
            """
            insert into model_lightgbm_ablation_item(
                batch_id, candidate_code, removed_feature, feature_schema,
                artifact_format, artifact_payload, artifact_checksum,
                hyperparameters, validation_metrics, sealed_test_metrics,
                beta_diagnostic, validation_gate_passed, assessment,
                selection_set, sealed_test_used_for_selection,
                may_replace_primary_model, automatic_execution_allowed
            ) values (
                %s, %s, %s, %s, 'lightgbm_text', %s, %s, %s, %s, %s, %s,
                %s, %s, 'validation', false, false, false
            )
            """,
            (
                batch_id,
                item["candidate_code"],
                item["removed_feature"],
                Jsonb(item["feature_schema"]),
                trained.artifact_payload,
                trained.artifact_checksum,
                Jsonb(trained.hyperparameters),
                Jsonb(
                    {
                        **item["validation_metrics"],
                        "delta_vs_source": item["validation_deltas"],
                        "scorecard": item["scorecard"],
                        "feature_importance": item["feature_importance"],
                    }
                ),
                Jsonb(
                    {
                        **item["sealed_test_metrics"],
                        "delta_vs_source": item["sealed_test_deltas"],
                    }
                ),
                Jsonb(item["beta_diagnostic"]),
                item["validation_gate_passed"],
                item["assessment"],
            ),
        )
        connection.commit()

    @staticmethod
    def _summary(
        source: dict[str, Any], contract: dict[str, Any], items: list[dict[str, Any]]
    ) -> dict[str, Any]:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "source_factor_attribution_id": str(source["factor_attribution_id"]),
            "source_research_model_run_id": str(source["research_model_run_id"]),
            "source_artifact_checksum": str(source["artifact_checksum"]),
            "evaluation_start": source["evaluation_start"].isoformat(),
            "evaluation_end": source["evaluation_end"].isoformat(),
            "registered_contract": contract,
            "future_observation_candidates": [
                item["candidate_code"] for item in items if item["validation_gate_passed"]
            ],
            "items": items,
            "boundaries": {
                "diagnostic_ablation_only": True,
                "parameter_search_performed": False,
                "sealed_test_used_for_selection": False,
                "post_hoc_beta_used_for_selection": False,
                "model_promotion_authorized": False,
                "production_ranking_changed": False,
                "automatic_execution_allowed": False,
            },
        }

    @staticmethod
    def _check_timeout(started: float) -> None:
        if time.monotonic() - started > MAX_RUNTIME_SECONDS:
            raise LightGBMAblationError("LightGBM消融研究超过300秒硬时限，已安全停止")

    def _mark_failed(self, batch_id: UUID, message: str) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update model_lightgbm_ablation_batch
                    set status='failed', error_message=%s,
                        parameter_search_performed=false,
                        sealed_test_used_for_selection=false,
                        model_promotion_authorized=false,
                        production_ranking_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (message[:1000], batch_id),
                )
                connection.commit()
        except Exception:
            return
