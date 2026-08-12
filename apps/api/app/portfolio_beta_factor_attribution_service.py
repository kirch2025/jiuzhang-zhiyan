from __future__ import annotations

import hashlib
import json
import math
import time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_service import FEATURE_COLUMNS
from .portfolio_beta_exposure_diagnostic_service import (
    LOOKBACK_DAYS,
    MINIMUM_OBSERVATIONS,
    PortfolioBetaExposureDiagnosticService,
)
from .short_backtest_service import ShortBacktestService

ATTRIBUTION_VERSION = "jz-port-beta-factor-attribution-v1.0"
MAX_RUNTIME_SECONDS = 180
TWELVE = Decimal("0.000000000001")
FEATURE_LABELS = {
    "momentum_20_neutralized": "20日动量",
    "reversal_5_neutralized": "5日反转",
    "volatility_20_neutralized": "20日波动率",
    "liquidity_20_neutralized": "20日流动性",
    "size_log_mv_neutralized": "对数总市值",
}


class PortfolioBetaFactorAttributionError(RuntimeError):
    """Raised when frozen-model beta attribution cannot remain auditable."""


def _metric(value: float | Decimal | None) -> str | None:
    if value is None or not math.isfinite(float(value)):
        return None
    return str(Decimal(str(value)).quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _rankdata(
    values: np.ndarray[Any, np.dtype[np.float64]],
) -> np.ndarray[Any, np.dtype[np.float64]]:
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=np.float64)
    cursor = 0
    while cursor < len(values):
        end = cursor + 1
        while end < len(values) and values[order[end]] == values[order[cursor]]:
            end += 1
        ranks[order[cursor:end]] = (cursor + end - 1) / 2.0 + 1.0
        cursor = end
    return ranks


def _correlation(
    left: np.ndarray[Any, np.dtype[np.float64]], right: np.ndarray[Any, np.dtype[np.float64]]
) -> float | None:
    if len(left) < 3 or len(right) != len(left):
        return None
    if math.isclose(float(np.std(left)), 0.0) or math.isclose(float(np.std(right)), 0.0):
        return None
    value = float(np.corrcoef(left, right)[0, 1])
    return value if math.isfinite(value) else None


def _spearman(
    left: np.ndarray[Any, np.dtype[np.float64]], right: np.ndarray[Any, np.dtype[np.float64]]
) -> float | None:
    return _correlation(_rankdata(left), _rankdata(right))


def _mean_metric(items: list[dict[str, Any]], key: str) -> str | None:
    values = [float(item[key]) for item in items if item.get(key) is not None]
    return _metric(sum(values) / len(values) if values else None)


def _date_attribution(
    candidates: list[dict[str, Any]],
    contributions: np.ndarray[Any, np.dtype[np.float64]],
) -> dict[str, Any]:
    feature_columns = [column for _, column in FEATURE_COLUMNS]
    eligible_indexes = [
        index for index, item in enumerate(candidates) if item.get("beta_60") is not None
    ]
    if len(eligible_indexes) < 120:
        raise PortfolioBetaFactorAttributionError("Beta完整样本少于120只，禁止生成归因")
    beta = np.asarray(
        [float(candidates[index]["beta_60"]) for index in eligible_indexes],
        dtype=np.float64,
    )
    model_score = np.asarray(
        [float(candidates[index]["model_score"]) for index in eligible_indexes],
        dtype=np.float64,
    )
    selected_contributions = contributions[eligible_indexes, : len(feature_columns)]
    mean_absolute = np.mean(np.abs(selected_contributions), axis=0)
    total_absolute = float(np.sum(mean_absolute))
    factors: list[dict[str, Any]] = []
    for feature_index, column in enumerate(feature_columns):
        values = np.asarray(
            [float(candidates[index][column]) for index in eligible_indexes],
            dtype=np.float64,
        )
        shap_values = selected_contributions[:, feature_index]
        shap_beta_pearson = _correlation(shap_values, beta)
        direction = (
            "low_beta"
            if shap_beta_pearson is not None and shap_beta_pearson <= -0.05
            else "high_beta"
            if shap_beta_pearson is not None and shap_beta_pearson >= 0.05
            else "neutral"
        )
        factors.append(
            {
                "feature": column,
                "label": FEATURE_LABELS[column],
                "raw_beta_pearson": _metric(_correlation(values, beta)),
                "raw_beta_spearman": _metric(_spearman(values, beta)),
                "feature_score_pearson": _metric(_correlation(values, model_score)),
                "shap_beta_pearson": _metric(shap_beta_pearson),
                "shap_beta_spearman": _metric(_spearman(shap_values, beta)),
                "mean_absolute_shap": _metric(float(mean_absolute[feature_index])),
                "importance_share": _metric(
                    float(mean_absolute[feature_index]) / total_absolute
                    if total_absolute > 0
                    else None
                ),
                "tilt_direction": direction,
            }
        )
    return {
        "beta_complete_count": len(eligible_indexes),
        "beta_coverage": _metric(len(eligible_indexes) / len(candidates)),
        "model_score_beta_pearson": _metric(_correlation(model_score, beta)),
        "model_score_beta_spearman": _metric(_spearman(model_score, beta)),
        "factors": factors,
    }


class PortfolioBetaFactorAttributionService:
    """Attribute frozen LightGBM beta tilt without changing any decision state."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self, source_diagnostic_id: UUID | None = None) -> dict[str, Any]:
        snapshot_id = uuid4()
        started = time.monotonic()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._load_source(connection, source_diagnostic_id)
            connection.execute(
                """
                insert into backtest_port_beta_factor_attribution_snapshot(
                    id, attribution_version, status,
                    source_exposure_diagnostic_id, source_port_beta_batch_id,
                    source_research_model_run_id, source_backtest_run_id,
                    evaluation_start, evaluation_end
                ) values (%s, %s, 'running', %s, %s, %s, %s, %s, %s)
                """,
                (
                    snapshot_id,
                    ATTRIBUTION_VERSION,
                    source["exposure_diagnostic_id"],
                    source["port_beta_batch_id"],
                    source["research_model_run_id"],
                    source["backtest_run_id"],
                    source["evaluation_start"],
                    source["evaluation_end"],
                ),
            )
            connection.commit()

        try:
            with open_database(self.store) as connection:
                artifact = PortfolioBetaExposureDiagnosticService._artifact(
                    connection, source["research_model_run_id"], "lightgbm_lambdarank"
                )
                dates: list[dict[str, Any]] = []
                for (
                    signal_date,
                    execution_date,
                ) in PortfolioBetaExposureDiagnosticService._signal_dates(
                    connection, source["backtest_run_id"]
                ):
                    if time.monotonic() - started > MAX_RUNTIME_SECONDS:
                        raise PortfolioBetaFactorAttributionError(
                            "Beta因子归因超过180秒硬时限，已安全停止"
                        )
                    candidates = PortfolioBetaExposureDiagnosticService._ranked_universe(
                        connection,
                        source["tradeability_run_id"],
                        signal_date,
                        execution_date,
                        artifact,
                    )
                    beta_by_code, observations = ShortBacktestService._candidate_beta_evidence(
                        connection,
                        signal_date,
                        [str(item["ts_code"]) for item in candidates],
                        lookback=LOOKBACK_DAYS,
                        minimum_observations=MINIMUM_OBSERVATIONS,
                    )
                    for item in candidates:
                        evidence = beta_by_code.get(str(item["ts_code"]))
                        if evidence is not None:
                            item["beta_60"] = evidence[0]
                            item["beta_observations"] = evidence[1]
                        else:
                            item["beta_observations"] = observations.get(str(item["ts_code"]), 0)
                    contributions = self._predict_contributions(artifact, candidates)
                    dates.append(
                        {
                            "signal_date": signal_date.isoformat(),
                            "execution_date": execution_date.isoformat(),
                            **_date_attribution(candidates, contributions),
                        }
                    )
                attribution = self._aggregate(source, artifact, dates)
                fingerprint = hashlib.sha256(_canonical(attribution).encode("utf-8")).hexdigest()
                connection.execute(
                    """
                    update backtest_port_beta_factor_attribution_snapshot
                    set status='succeeded', signal_date_count=%s, attribution=%s,
                        evidence_fingerprint=%s, model_parameter_changed=false,
                        raw_score_changed=false, ranking_changed=false,
                        portfolio_membership_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (len(dates), Jsonb(attribution), fingerprint, snapshot_id),
                )
                connection.commit()
            return {
                "snapshot_id": str(snapshot_id),
                "status": "succeeded",
                "evidence_fingerprint": fingerprint,
                **attribution,
            }
        except Exception as exc:
            self._mark_failed(snapshot_id, str(exc))
            raise

    @staticmethod
    def _load_source(connection: Any, diagnostic_id: UUID | None) -> dict[str, Any]:
        row = connection.execute(
            """
            select diagnostic.id as exposure_diagnostic_id,
                   diagnostic.source_port_beta_batch_id as port_beta_batch_id,
                   diagnostic.source_research_model_run_id as research_model_run_id,
                   diagnostic.source_backtest_run_id as backtest_run_id,
                   diagnostic.evaluation_start, diagnostic.evaluation_end,
                   run.tradeability_run_id
            from backtest_port_beta_exposure_diagnostic_snapshot diagnostic
            join backtest_run run on run.id=diagnostic.source_backtest_run_id
            where diagnostic.status='succeeded'
              and (%s::uuid is null or diagnostic.id=%s)
            order by diagnostic.completed_at desc
            limit 1
            """,
            (diagnostic_id, diagnostic_id),
        ).fetchone()
        if row is None:
            raise PortfolioBetaFactorAttributionError("没有可归因的Beta暴露诊断快照")
        return dict(row)

    @staticmethod
    def _predict_contributions(
        artifact: dict[str, Any], candidates: list[dict[str, Any]]
    ) -> np.ndarray[Any, np.dtype[np.float64]]:
        if artifact["artifact_format"] != "lightgbm_text":
            raise PortfolioBetaFactorAttributionError("Beta归因仅支持冻结LightGBM制品")
        from lightgbm import Booster as LightGBMBooster

        columns = [column for _, column in FEATURE_COLUMNS]
        features = np.asarray(
            [[float(item[column]) for column in columns] for item in candidates],
            dtype=np.float64,
        )
        parameters = dict(artifact.get("hyperparameters") or {})
        training = dict(parameters.get("_training") or {})
        best_tree_count = int(training.get("best_tree_count") or 0)
        model = LightGBMBooster(model_str=bytes(artifact["artifact_payload"]).decode("utf-8"))
        kwargs: dict[str, Any] = {"pred_contrib": True}
        if best_tree_count > 0:
            kwargs["num_iteration"] = best_tree_count
        contributions = np.asarray(model.predict(features, **kwargs), dtype=np.float64)
        if contributions.ndim != 2 or contributions.shape[1] != len(columns) + 1:
            raise PortfolioBetaFactorAttributionError("LightGBM贡献矩阵维度不符合冻结特征契约")
        return contributions

    @staticmethod
    def _aggregate(
        source: dict[str, Any], artifact: dict[str, Any], dates: list[dict[str, Any]]
    ) -> dict[str, Any]:
        factor_rows: dict[str, list[dict[str, Any]]] = {column: [] for _, column in FEATURE_COLUMNS}
        for item in dates:
            for factor in item["factors"]:
                factor_rows[str(factor["feature"])].append(factor)
        factors: list[dict[str, Any]] = []
        for _, column in FEATURE_COLUMNS:
            rows = factor_rows[column]
            low_count = sum(row["tilt_direction"] == "low_beta" for row in rows)
            high_count = sum(row["tilt_direction"] == "high_beta" for row in rows)
            factors.append(
                {
                    "feature": column,
                    "label": FEATURE_LABELS[column],
                    "mean_raw_beta_pearson": _mean_metric(rows, "raw_beta_pearson"),
                    "mean_feature_score_pearson": _mean_metric(rows, "feature_score_pearson"),
                    "mean_shap_beta_pearson": _mean_metric(rows, "shap_beta_pearson"),
                    "mean_shap_beta_spearman": _mean_metric(rows, "shap_beta_spearman"),
                    "mean_importance_share": _mean_metric(rows, "importance_share"),
                    "low_beta_date_count": low_count,
                    "high_beta_date_count": high_count,
                    "neutral_date_count": len(rows) - low_count - high_count,
                }
            )
        factors.sort(
            key=lambda item: (
                float(item["mean_shap_beta_pearson"] or 0),
                -float(item["mean_importance_share"] or 0),
            )
        )
        model_pearsons = [
            float(item["model_score_beta_pearson"])
            for item in dates
            if item.get("model_score_beta_pearson") is not None
        ]
        threshold_count = max(1, math.ceil(len(dates) * 2 / 3))
        low_beta_drivers = [
            item["feature"]
            for item in factors
            if item["low_beta_date_count"] >= threshold_count
            and float(item["mean_shap_beta_pearson"] or 0) <= -0.05
        ]
        findings = []
        if low_beta_drivers:
            findings.append("persistent_feature_low_beta_transmission")
        if model_pearsons and sum(model_pearsons) / len(model_pearsons) <= -0.05:
            findings.append("persistent_model_score_low_beta_tilt")
        if not low_beta_drivers and "persistent_model_score_low_beta_tilt" in findings:
            findings.append("distributed_or_interaction_driven_tilt")
        if not findings:
            findings.append("no_persistent_low_beta_driver_confirmed")
        return {
            "attribution_version": ATTRIBUTION_VERSION,
            "source_exposure_diagnostic_id": str(source["exposure_diagnostic_id"]),
            "source_port_beta_batch_id": str(source["port_beta_batch_id"]),
            "source_research_model_run_id": str(source["research_model_run_id"]),
            "source_backtest_run_id": str(source["backtest_run_id"]),
            "evaluation_start": source["evaluation_start"].isoformat(),
            "evaluation_end": source["evaluation_end"].isoformat(),
            "signal_date_count": len(dates),
            "artifact_checksum": str(artifact["artifact_checksum"]),
            "method": {
                "beta": "60日历史时点个股收益对A股等权基准Beta",
                "feature_values": "冻结模型实际使用的5项中性化因子",
                "model_contribution": "冻结LightGBM pred_contrib逐证券贡献",
                "driver_threshold": "至少三分之二观察日SHAP-Beta相关<=-0.05",
            },
            "aggregate": {
                "mean_model_score_beta_pearson": _metric(
                    sum(model_pearsons) / len(model_pearsons) if model_pearsons else None
                ),
                "low_beta_drivers": low_beta_drivers,
                "findings": findings,
                "factors": factors,
            },
            "dates": dates,
            "boundaries": {
                "association_not_causation": True,
                "read_only_diagnostic": True,
                "model_parameter_changed": False,
                "raw_score_changed": False,
                "ranking_changed": False,
                "portfolio_membership_changed": False,
                "automatic_execution_allowed": False,
            },
        }

    def _mark_failed(self, snapshot_id: UUID, message: str) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_port_beta_factor_attribution_snapshot
                    set status='failed', error_message=%s,
                        model_parameter_changed=false, raw_score_changed=false,
                        ranking_changed=false, portfolio_membership_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (message[:1000], snapshot_id),
                )
                connection.commit()
        except Exception:
            return
