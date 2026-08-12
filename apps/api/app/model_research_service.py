from __future__ import annotations

import hashlib
import platform
from dataclasses import dataclass
from datetime import date, datetime, time
from importlib.metadata import version as package_version
from typing import Any, Literal
from uuid import UUID, uuid4

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_runtime import runtime_available
from .research_asset_governance_service import (
    FROZEN_LIFECYCLE_STATUSES,
    canonical_fingerprint,
)

FEATURE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("momentum_20", "momentum_20_neutralized"),
    ("reversal_5", "reversal_5_neutralized"),
    ("volatility_20", "volatility_20_neutralized"),
    ("liquidity_20", "liquidity_20_neutralized"),
    ("size_log_mv", "size_log_mv_neutralized"),
)
LIGHTGBM_ALGORITHMS = (
    "lightgbm_lambdarank_5d",
    "lightgbm_lambdarank",
    "lightgbm_lambdarank_60d",
)
ALGORITHMS = (*LIGHTGBM_ALGORITHMS, "xgboost_ranker")
ALGORITHM_HORIZONS = {
    "lightgbm_lambdarank_5d": 5,
    "lightgbm_lambdarank": 20,
    "lightgbm_lambdarank_60d": 60,
    "xgboost_ranker": 20,
}
LABEL_COLUMNS = {
    5: ("forward_return_5", "label_5_available_date"),
    20: ("forward_return_20", "label_20_available_date"),
    60: ("forward_return_60", "label_60_available_date"),
}
RESEARCH_SEED = 20260808
MINIMUM_AMOUNT_CNY = 20_000_000
ROUND_TRIP_COST_BPS = 30.0
EARLY_STOPPING_ROUNDS = 20
RANKING_EVAL_METRIC = "ndcg@20"
TRAINING_PROTOCOL_VERSION = "jz-ranker-validation-early-stop-v2.0"
EARLY_STOP_DIAGNOSIS_VERSION = "jz-early-stop-diagnosis-v1.0"
LONG_WINDOW_PROFILE_VERSION = "jz-long-window-3y-train-v1.0"
LIGHTGBM_PARAMETERS: dict[str, Any] = {
    "objective": "lambdarank",
    "n_estimators": 180,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "max_depth": 6,
    "min_child_samples": 80,
    "subsample": 0.80,
    "colsample_bytree": 0.80,
    "reg_lambda": 1.0,
    "lambdarank_truncation_level": 23,
    "random_state": RESEARCH_SEED,
    "n_jobs": 4,
    "verbosity": -1,
}
LIGHTGBM_PARAMETER_TRIALS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("P0_BASELINE", {}),
    (
        "P1_COMPACT_REGULARIZED",
        {
            "num_leaves": 15,
            "max_depth": 4,
            "min_child_samples": 120,
            "reg_lambda": 2.0,
        },
    ),
    (
        "P2_BALANCED_SLOW",
        {
            "n_estimators": 260,
            "learning_rate": 0.03,
            "num_leaves": 31,
            "max_depth": 6,
            "min_child_samples": 80,
            "reg_lambda": 2.0,
        },
    ),
    (
        "P3_SHALLOW_DIVERSIFIED",
        {
            "num_leaves": 23,
            "max_depth": 5,
            "min_child_samples": 100,
            "subsample": 0.90,
            "colsample_bytree": 0.70,
            "reg_lambda": 3.0,
        },
    ),
)
PARAMETER_SEARCH_PROTOCOL_VERSION = "jz-lgbm-preregistered-grid-v1.0"
XGBOOST_PARAMETERS: dict[str, Any] = {
    "objective": "rank:ndcg",
    "eval_metric": RANKING_EVAL_METRIC,
    "n_estimators": 180,
    "learning_rate": 0.05,
    "max_depth": 6,
    "min_child_weight": 20,
    "subsample": 0.80,
    "colsample_bytree": 0.80,
    "reg_lambda": 1.0,
    "lambdarank_pair_method": "topk",
    "lambdarank_num_pair_per_sample": 23,
    "early_stopping_rounds": EARLY_STOPPING_ROUNDS,
    "tree_method": "hist",
    "random_state": RESEARCH_SEED,
    "n_jobs": 4,
}


class ModelResearchError(RuntimeError):
    """Raised when a bounded model challenge cannot produce auditable evidence."""


@dataclass(frozen=True)
class ResearchDataset:
    features: np.ndarray[Any, np.dtype[np.float64]]
    returns: np.ndarray[Any, np.dtype[np.float64]]
    relevance: np.ndarray[Any, np.dtype[np.int64]]
    qids: np.ndarray[Any, np.dtype[np.int64]]
    securities: list[str]
    dates: list[date]


def _as_time(value: time | str) -> time:
    return value if isinstance(value, time) else time.fromisoformat(str(value))


def _ranks(values: np.ndarray[Any, np.dtype[np.float64]]) -> np.ndarray[Any, np.dtype[np.float64]]:
    order = np.argsort(values, kind="mergesort")
    ranked = np.empty(len(values), dtype=np.float64)
    ranked[order] = np.arange(len(values), dtype=np.float64)
    return ranked


def _safe_correlation(
    left: np.ndarray[Any, np.dtype[np.float64]],
    right: np.ndarray[Any, np.dtype[np.float64]],
) -> float:
    if len(left) < 2 or float(np.std(left)) == 0 or float(np.std(right)) == 0:
        return 0.0
    return float(np.corrcoef(left, right)[0, 1])


def _relevance_by_date(
    returns: np.ndarray[Any, np.dtype[np.float64]],
    qids: np.ndarray[Any, np.dtype[np.int64]],
) -> np.ndarray[Any, np.dtype[np.int64]]:
    relevance = np.zeros(len(returns), dtype=np.int64)
    for qid in np.unique(qids):
        indexes = np.flatnonzero(qids == qid)
        ranks = _ranks(returns[indexes])
        relevance[indexes] = np.minimum(4, (ranks * 5 / max(1, len(indexes))).astype(np.int64))
    return relevance


def _ndcg_at_k(
    relevance: np.ndarray[Any, np.dtype[np.int64]],
    scores: np.ndarray[Any, np.dtype[np.float64]],
    k: int,
) -> float:
    count = min(k, len(relevance))
    if count == 0:
        return 0.0
    discounts = np.log2(np.arange(2, count + 2, dtype=np.float64))
    predicted = np.argsort(scores)[::-1][:count]
    ideal = np.argsort(relevance)[::-1][:count]
    dcg = float(np.sum((np.power(2.0, relevance[predicted]) - 1.0) / discounts))
    idcg = float(np.sum((np.power(2.0, relevance[ideal]) - 1.0) / discounts))
    return dcg / idcg if idcg else 0.0


def _bounded_score(*conditions: bool) -> int:
    return int(round(100 * sum(1 for condition in conditions if condition) / len(conditions)))


class ModelResearchService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def state(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            control = connection.execute(
                "select * from model_research_control where control_key='default'"
            ).fetchone()
            latest = connection.execute(
                """
                select run.*, job.status as queue_status
                from model_research_run run
                join sync_job job on job.id=run.job_id
                order by run.requested_at desc
                limit 1
                """
            ).fetchone()
            results: list[dict[str, Any]] = []
            if latest:
                results = [
                    dict(row)
                    for row in connection.execute(
                        """
                        select algorithm_code, model_version, status, verdict,
                               metrics, performance_scorecard, feature_importance,
                               artifact_checksum, error_message, calculated_at
                        from model_research_model_result
                        where run_id=%s
                        order by algorithm_code
                        """,
                        (latest["id"],),
                    ).fetchall()
                ]
            latest_inference = connection.execute(
                """
                select inference.*,
                       job.status as queue_status
                from model_research_inference_run inference
                join sync_job job on job.id=inference.job_id
                order by inference.factor_trade_date desc,
                         inference.requested_at desc
                limit 1
                """
            ).fetchone()
            score_summaries: list[dict[str, Any]] = []
            if latest_inference:
                score_summaries = [
                    dict(row)
                    for row in connection.execute(
                        """
                        select algorithm_code, model_version,
                               factor_trade_date, signal_available_date,
                               count(*)::integer as security_count,
                               min(universe_percentile) as minimum_percentile,
                               max(universe_percentile) as maximum_percentile,
                               min(calculated_at) as calculated_at
                        from daily_challenger_model_score
                        where inference_run_id=%s
                        group by algorithm_code, model_version,
                                 factor_trade_date, signal_available_date
                        order by algorithm_code
                        """,
                        (latest_inference["id"],),
                    ).fetchall()
                ]
            return {
                "control": dict(control) if control else {},
                "latest_run": dict(latest) if latest else None,
                "latest_results": results,
                "latest_inference": dict(latest_inference) if latest_inference else None,
                "latest_score_summaries": score_summaries,
                "boundary": (
                    "5日、20日、60日LightGBM使用同一历史时点切分和各自已成熟标签；"
                    "每周期仅运行预注册固定参数预算，以验证集选优，封存测试集不参与选参。"
                    "20日LightGBM仍是候选池正式主排序，5日与60日仅作多周期研究证据；"
                    "最新因子日由冻结制品独立推理。"
                    "自动模式仅允许排队训练、推理和绩效评估；"
                    "模型晋级、组合调仓、买入、卖出和下单全部必须人工决定并在系统外人工执行。"
                ),
            }

    def update_control(self, trigger_mode: Literal["manual", "automatic"]) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                update model_research_control
                set trigger_mode=%s, updated_at=clock_timestamp(),
                    automatic_execution_allowed=false
                where control_key='default'
                """,
                (trigger_mode,),
            )
            connection.commit()
        return self.state()

    def prepare_job(
        self,
        *,
        trigger_mode: Literal["manual", "automatic"],
        requested_by: str,
    ) -> UUID:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            control = connection.execute(
                "select * from model_research_control where control_key='default'"
            ).fetchone()
            if not control:
                raise ModelResearchError("模型研究控制配置不存在")
            active = connection.execute(
                """
                select count(*)::integer as count
                from model_research_run
                where status in ('queued', 'running')
                """
            ).fetchone()
            if active and int(active["count"]) > 0:
                raise ModelResearchError("已有模型研究任务排队或运行，请勿重复启动")
            cutoff = connection.execute(
                """
                select max(label_60_available_date) as data_cutoff
                from daily_forward_return_label
                where forward_return_5 is not null
                  and forward_return_20 is not null
                  and forward_return_60 is not null
                  and label_5_available_date is not null
                  and label_20_available_date is not null
                  and label_60_available_date is not null
                """
            ).fetchone()
            data_cutoff = cutoff["data_cutoff"] if cutoff else None
            if not isinstance(data_cutoff, date):
                raise ModelResearchError("尚无可用于5日、20日、60日共同研究的成熟真实标签")
            if trigger_mode == "automatic":
                exists = connection.execute(
                    """
                    select 1 from model_research_run
                    where trigger_mode='automatic' and data_cutoff=%s
                    limit 1
                    """,
                    (data_cutoff,),
                ).fetchone()
                if exists:
                    raise ModelResearchError("当前数据截止日已完成或已登记自动研究")
            algorithms = [
                code
                for code in list(control["algorithms"] or [])
                if code in ALGORITHMS and runtime_available(code)
            ]
            if not algorithms:
                raise ModelResearchError("LightGBM与XGBoost研究运行时均不可用")
            job_id = uuid4()
            run_id = uuid4()
            purge_trade_days = 60
            parameters = {
                "trigger_mode": trigger_mode,
                "algorithms": algorithms,
                "max_rows": int(control["max_rows"]),
                "max_trade_days": int(control["max_trade_days"]),
                "per_day_cap": int(control["per_day_cap"]),
                "hard_timeout_seconds": int(control["hard_timeout_seconds"]),
                "data_cutoff": data_cutoff.isoformat(),
                "horizons": [5, 20, 60],
                "common_split": True,
                "purge_trade_days": purge_trade_days,
                "parameter_search_protocol": PARAMETER_SEARCH_PROTOCOL_VERSION,
                "training_profile_version": LONG_WINDOW_PROFILE_VERSION,
                "lightgbm_trial_codes": [code for code, _ in LIGHTGBM_PARAMETER_TRIALS],
                "lightgbm_trial_budget_per_horizon": len(LIGHTGBM_PARAMETER_TRIALS),
                "parameter_selection_set": "validation",
                "sealed_test_used_for_selection": False,
                "minimum_amount_cny": MINIMUM_AMOUNT_CNY,
                "round_trip_cost_bps": ROUND_TRIP_COST_BPS,
                "seed": RESEARCH_SEED,
                "automatic_execution_allowed": False,
            }
            if trigger_mode == "automatic":
                program = connection.execute(
                    """
                    select id, lifecycle_status, automatic_schedule_allowed
                    from research_asset
                    where asset_key='program:model-research-challenge'
                    order by updated_at desc
                    limit 1
                    """
                ).fetchone()
                if program is None:
                    raise ModelResearchError("模型研究计划尚未登记，自动调度已冻结")
                if (
                    str(program["lifecycle_status"]) in FROZEN_LIFECYCLE_STATUSES
                    or not program["automatic_schedule_allowed"]
                ):
                    raise ModelResearchError("模型研究计划当前不允许自动调度")
                execution_fingerprint = canonical_fingerprint(
                    {
                        "program": "model_research_challenge",
                        "data_cutoff": data_cutoff,
                        "algorithms": algorithms,
                        "parameters": parameters,
                    }
                )
                claim_id = uuid4()
                claimed = connection.execute(
                    """
                    insert into research_execution_claim(
                        id, asset_id, execution_kind, evidence_fingerprint,
                        claim_status, requested_by
                    ) values (%s, %s, 'bounded_model_training', %s,
                              'claimed', %s)
                    on conflict(asset_id, execution_kind, evidence_fingerprint)
                    do nothing
                    returning id
                    """,
                    (
                        claim_id,
                        program["id"],
                        execution_fingerprint,
                        requested_by,
                    ),
                ).fetchone()
                if claimed is None:
                    raise ModelResearchError("相同证据指纹的自动模型研究已经登记")
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters)
                values (%s, 'model_research_challenge', 'queued', %s)
                """,
                (job_id, Jsonb(parameters)),
            )
            connection.execute(
                """
                insert into model_research_run(
                    id, job_id, trigger_mode, status, stage, progress_percent,
                    data_cutoff, purge_trade_days, parameters, requested_by,
                    live_trade_authorized, automatic_execution_allowed
                ) values (
                    %s, %s, %s, 'queued', 'waiting_for_worker', 0,
                    %s, %s, %s, %s, false, false
                )
                """,
                (
                    run_id,
                    job_id,
                    trigger_mode,
                    data_cutoff,
                    purge_trade_days,
                    Jsonb(parameters),
                    requested_by,
                ),
            )
            if trigger_mode == "automatic":
                connection.execute(
                    """
                    update research_execution_claim
                    set claim_status='queued', source_execution_id=%s
                    where id=%s
                    """,
                    (str(run_id), claim_id),
                )
            connection.commit()
            return run_id

    def schedule_if_due(self, checked_at: datetime) -> UUID | None:
        state = self.state()["control"]
        if state.get("trigger_mode") != "automatic":
            return None
        scheduled = _as_time(state.get("scheduled_time") or "09:30")
        if checked_at.weekday() != int(state.get("weekly_day", 5)):
            return None
        schedule_frequency = str(state.get("schedule_frequency") or "weekly")
        if schedule_frequency == "monthly" and checked_at.day > 7:
            return None
        if checked_at.timetz().replace(tzinfo=None) < scheduled:
            return None
        try:
            return self.prepare_job(trigger_mode="automatic", requested_by="bounded_scheduler")
        except ModelResearchError:
            return None

    def prepare_inference_job(
        self,
        *,
        requested_by: str,
        model_run_id: UUID | None = None,
        force_refresh: bool = False,
    ) -> UUID | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            if model_run_id is None:
                model_run = connection.execute(
                    """
                    select run.id, run.parameters
                    from model_research_run run
                    where run.status='succeeded'
                      and exists (
                        select 1 from model_research_artifact artifact
                        where artifact.run_id=run.id
                          and artifact.lifecycle_status='research_candidate'
                      )
                    order by run.completed_at desc
                    limit 1
                    """
                ).fetchone()
            else:
                model_run = connection.execute(
                    """
                    select run.id, run.parameters
                    from model_research_run run
                    where run.id=%s and run.status='succeeded'
                    """,
                    (model_run_id,),
                ).fetchone()
            if model_run is None:
                return None
            feature_columns = [column for _, column in FEATURE_COLUMNS]
            completeness = " and ".join(
                f"processed.{column} is not null" for column in feature_columns
            )
            factor_row = connection.execute(
                f"""
                select processed.trade_date,
                       max(processed.signal_available_date) as signal_available_date,
                       count(*)::integer as security_count
                from daily_factor_processed processed
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                 and bar.quality_status='valid'
                where processed.trade_date=(select max(trade_date) from daily_factor_processed)
                  and bar.amount >= %s
                  and {completeness}
                group by processed.trade_date
                """,
                (MINIMUM_AMOUNT_CNY,),
            ).fetchone()
            if factor_row is None or factor_row["signal_available_date"] is None:
                raise ModelResearchError("最新因子日尚无完整的挑战模型推理输入")
            existing = connection.execute(
                """
                select id, status from model_research_inference_run
                where model_run_id=%s and factor_trade_date=%s
                  and status in ('queued', 'running', 'succeeded')
                limit 1
                """,
                (model_run["id"], factor_row["trade_date"]),
            ).fetchone()
            if existing and (
                not force_refresh or existing["status"] in {"queued", "running"}
            ):
                return UUID(str(existing["id"]))
            job_id = uuid4()
            inference_id = uuid4()
            parameters = dict(model_run["parameters"] or {})
            job_parameters = {
                "inference_run_id": str(inference_id),
                "model_run_id": str(model_run["id"]),
                "factor_trade_date": factor_row["trade_date"].isoformat(),
                "signal_available_date": factor_row["signal_available_date"].isoformat(),
                "per_day_cap": int(parameters.get("per_day_cap", 570)),
                "inference_universe_cap": 6000,
                "expected_security_count": int(factor_row["security_count"]),
                "minimum_amount_cny": int(
                    parameters.get("minimum_amount_cny", MINIMUM_AMOUNT_CNY)
                ),
                "hard_timeout_seconds": 300,
                "automatic_execution_allowed": False,
            }
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters)
                values (%s, 'model_research_inference', 'queued', %s)
                """,
                (job_id, Jsonb(job_parameters)),
            )
            connection.execute(
                """
                insert into model_research_inference_run(
                    id, job_id, model_run_id, status, stage, progress_percent,
                    factor_trade_date, signal_available_date, requested_by,
                    automatic_execution_allowed
                ) values (%s, %s, %s, 'queued', 'waiting_for_worker', 0,
                          %s, %s, %s, false)
                """,
                (
                    inference_id,
                    job_id,
                    model_run["id"],
                    factor_row["trade_date"],
                    factor_row["signal_available_date"],
                    requested_by,
                ),
            )
            connection.commit()
            return inference_id

    def schedule_inference_if_due(self, checked_at: datetime) -> UUID | None:
        control = self.state()["control"]
        if not bool(control.get("daily_inference_enabled", True)):
            return None
        scheduled = _as_time(control.get("daily_inference_time") or "18:10")
        if checked_at.timetz().replace(tzinfo=None) < scheduled:
            return None
        try:
            return self.prepare_inference_job(requested_by="daily_inference_scheduler")
        except ModelResearchError:
            return None

    def run_inference_job(self, job_id: UUID) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                inference = connection.execute(
                    """
                    select inference.*, job.parameters
                    from model_research_inference_run inference
                    join sync_job job on job.id=inference.job_id
                    where inference.job_id=%s for update of inference
                    """,
                    (job_id,),
                ).fetchone()
                if inference is None:
                    raise ModelResearchError("挑战模型推理运行不存在")
                parameters = dict(inference["parameters"] or {})
                connection.execute(
                    """
                    update model_research_inference_run
                    set status='running', stage='loading_latest_factor_cross_section',
                        progress_percent=10, started_at=clock_timestamp(),
                        error_message=null
                    where job_id=%s
                    """,
                    (job_id,),
                )
                connection.commit()
                rows = self._load_inference_rows(connection, inference, parameters)
                feature_columns = [column for _, column in FEATURE_COLUMNS]
                features = np.asarray(
                    [[float(row[column]) for column in feature_columns] for row in rows],
                    dtype=np.float64,
                )
                input_payload = [
                    [row["ts_code"], *[float(row[column]) for column in feature_columns]]
                    for row in rows
                ]
                input_fingerprint = hashlib.sha256(
                    repr(input_payload).encode("utf-8")
                ).hexdigest()
                artifacts = connection.execute(
                    """
                    select artifact.*
                    from model_research_artifact artifact
                    join model_research_model_result result
                      on result.run_id=artifact.run_id
                     and result.algorithm_code=artifact.algorithm_code
                     and result.status='succeeded'
                    where artifact.run_id=%s
                      and artifact.lifecycle_status='research_candidate'
                    order by artifact.algorithm_code
                    """,
                    (inference["model_run_id"],),
                ).fetchall()
                if not artifacts:
                    raise ModelResearchError("挑战模型制品不存在，不能执行最新日推理")
                score_rows: list[tuple[Any, ...]] = []
                for artifact in artifacts:
                    scores = self._predict_artifact(dict(artifact), features)
                    order = np.argsort(scores, kind="mergesort")[::-1]
                    rank_by_index = np.empty(len(scores), dtype=np.int64)
                    rank_by_index[order] = np.arange(1, len(scores) + 1, dtype=np.int64)
                    denominator = max(1, len(scores) - 1)
                    for index, row in enumerate(rows):
                        percentile = 100.0 * (len(scores) - int(rank_by_index[index])) / denominator
                        score_rows.append(
                            (
                                inference["id"],
                                inference["model_run_id"],
                                artifact["algorithm_code"],
                                artifact["model_version"],
                                row["ts_code"],
                                inference["factor_trade_date"],
                                inference["signal_available_date"],
                                float(scores[index]),
                                int(rank_by_index[index]),
                                round(percentile, 8),
                                len(scores),
                                artifact["artifact_checksum"],
                                input_fingerprint,
                            )
                        )
                connection.execute(
                    "delete from daily_challenger_model_score where inference_run_id=%s",
                    (inference["id"],),
                )
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        insert into daily_challenger_model_score(
                            inference_run_id, model_run_id, algorithm_code,
                            model_version, ts_code, factor_trade_date,
                            signal_available_date, raw_score, universe_rank,
                            universe_percentile, universe_count,
                            artifact_checksum, input_fingerprint
                        ) values (%s, %s, %s, %s, %s, %s, %s,
                                  %s, %s, %s, %s, %s, %s)
                        """,
                        score_rows,
                    )
                security_count = len(rows)
                expected_security_count = int(
                    parameters.get("expected_security_count", security_count)
                )
                connection.execute(
                    """
                    update model_research_inference_run
                    set status='succeeded', stage='latest_scores_ready',
                        progress_percent=100, algorithm_count=%s,
                        security_count=%s, score_row_count=%s,
                        coverage_ratio=%s, input_fingerprint=%s,
                        completed_at=clock_timestamp(),
                        automatic_execution_allowed=false
                    where id=%s
                    """,
                    (
                        len(artifacts),
                        security_count,
                        len(score_rows),
                        security_count / max(1, expected_security_count),
                        input_fingerprint,
                        inference["id"],
                    ),
                )
                connection.execute(
                    """
                    update sync_job set status='succeeded',
                        completed_at=clock_timestamp(), result=%s
                    where id=%s
                    """,
                    (
                        Jsonb(
                            {
                                "inference_run_id": str(inference["id"]),
                                "factor_trade_date": str(inference["factor_trade_date"]),
                                "signal_available_date": str(
                                    inference["signal_available_date"]
                                ),
                                "algorithm_count": len(artifacts),
                                "security_count": security_count,
                                "score_row_count": len(score_rows),
                                "automatic_execution_allowed": False,
                            }
                        ),
                        job_id,
                    ),
                )
                connection.commit()
        except Exception as exc:
            self._mark_inference_failed(job_id, str(exc))

    @staticmethod
    def _load_inference_rows(
        connection: psycopg.Connection[dict[str, Any]],
        inference: Any,
        parameters: dict[str, Any],
    ) -> list[Any]:
        columns = [column for _, column in FEATURE_COLUMNS]
        selected = ", ".join(f"processed.{column}" for column in columns)
        completeness = " and ".join(
            f"processed.{column} is not null" for column in columns
        )
        rows = connection.execute(
            f"""
            select processed.ts_code, {selected}
            from daily_factor_processed processed
            join daily_bar bar
              on bar.ts_code=processed.ts_code
             and bar.trade_date=processed.trade_date
             and bar.quality_status='valid'
            where processed.trade_date=%s
              and processed.signal_available_date=%s
              and bar.amount >= %s
              and {completeness}
            order by bar.amount desc, processed.ts_code
            limit %s
            """,
            (
                inference["factor_trade_date"],
                inference["signal_available_date"],
                int(parameters.get("minimum_amount_cny", MINIMUM_AMOUNT_CNY)),
                int(parameters.get("inference_universe_cap", 6000)),
            ),
        ).fetchall()
        expected_security_count = int(parameters.get("expected_security_count", len(rows)))
        minimum = max(100, int(expected_security_count * 0.80))
        if len(rows) < minimum:
            raise ModelResearchError(
                f"最新因子日推理样本仅{len(rows)}只，低于同口径最低覆盖{minimum}只"
            )
        return list(rows)

    @staticmethod
    def _predict_artifact(
        artifact: dict[str, Any],
        features: np.ndarray[Any, np.dtype[np.float64]],
    ) -> np.ndarray[Any, np.dtype[np.float64]]:
        payload = bytes(artifact["artifact_payload"])
        stored_parameters = dict(artifact.get("hyperparameters") or {})
        training = dict(stored_parameters.get("_training") or {})
        best_tree_count = int(training.get("best_tree_count") or 0)
        if artifact["artifact_format"] == "lightgbm_text":
            from lightgbm import Booster as LightGBMBooster

            lightgbm_model = LightGBMBooster(model_str=payload.decode("utf-8"))
            if best_tree_count > 0:
                predictions = lightgbm_model.predict(
                    features,
                    num_iteration=best_tree_count,
                )
            else:
                predictions = lightgbm_model.predict(features)
            return np.asarray(
                predictions,
                dtype=np.float64,
            )
        if artifact["artifact_format"] == "xgboost_ubj":
            from xgboost import Booster as XGBoostBooster
            from xgboost import DMatrix

            xgboost_model = XGBoostBooster()
            xgboost_model.load_model(bytearray(payload))
            if best_tree_count > 0:
                predictions = xgboost_model.predict(
                    DMatrix(features),
                    iteration_range=(0, best_tree_count),
                )
            else:
                predictions = xgboost_model.predict(DMatrix(features))
            return np.asarray(
                predictions,
                dtype=np.float64,
            )
        raise ModelResearchError(f"未知模型制品格式：{artifact['artifact_format']}")

    def run_job(self, job_id: UUID) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                run = connection.execute(
                    "select * from model_research_run where job_id=%s for update",
                    (job_id,),
                ).fetchone()
                if not run:
                    raise ModelResearchError("模型研究运行记录不存在")
                parameters = dict(run["parameters"] or {})
                connection.execute(
                    """
                    update model_research_run
                    set status='running', stage='selecting_point_in_time_dates',
                        progress_percent=5, started_at=clock_timestamp(),
                        heartbeat_at=clock_timestamp(), error_message=null
                    where job_id=%s
                    """,
                    (job_id,),
                )
                connection.commit()
                dates, split = self._select_dates(connection, parameters)
                self._progress(connection, job_id, "loading_bounded_real_data", 12)
                datasets: dict[int, ResearchDataset] = {
                    20: self._load_dataset(connection, dates, parameters, 20)
                }
                reference_train, reference_validation, reference_test = self._split_dataset(
                    datasets[20], split
                )
                self._record_split(
                    connection,
                    job_id,
                    datasets[20],
                    reference_train,
                    reference_validation,
                    reference_test,
                )
                algorithms = list(parameters.get("algorithms") or [])
                assessments: list[str] = []
                succeeded = 0
                for index, algorithm_code in enumerate(algorithms):
                    progress = 25 + int(index * 60 / max(1, len(algorithms)))
                    self._progress(connection, job_id, f"training_{algorithm_code}", progress)
                    try:
                        horizon_days = ALGORITHM_HORIZONS[algorithm_code]
                        if horizon_days not in datasets:
                            datasets[horizon_days] = self._load_dataset(
                                connection,
                                dates,
                                parameters,
                                horizon_days,
                            )
                        train, validation, test = self._split_dataset(
                            datasets[horizon_days], split
                        )
                        result = self._train_and_evaluate(
                            algorithm_code,
                            train,
                            validation,
                            test,
                            int(parameters["per_day_cap"]),
                        )
                        self._save_result(connection, UUID(str(run["id"])), algorithm_code, result)
                        assessments.append(str(result["verdict"]))
                        succeeded += 1
                    except Exception as exc:
                        self._save_failed_result(
                            connection,
                            UUID(str(run["id"])),
                            algorithm_code,
                            str(exc),
                        )
                if succeeded == 0:
                    raise ModelResearchError("所有挑战模型均训练失败，请查看逐模型错误证据")
                overall = (
                    "promising"
                    if "promising" in assessments
                    else "weak"
                    if all(item == "weak" for item in assessments)
                    else "mixed"
                )
                connection.execute(
                    """
                    update model_research_run
                    set status='succeeded', stage='evidence_ready', progress_percent=100,
                        model_result_count=%s, assessment=%s,
                        heartbeat_at=clock_timestamp(), completed_at=clock_timestamp(),
                        live_trade_authorized=false, automatic_execution_allowed=false
                    where job_id=%s
                    """,
                    (succeeded, overall, job_id),
                )
                connection.execute(
                    """
                    update sync_job
                    set status='succeeded', completed_at=clock_timestamp(),
                        result=%s
                    where id=%s
                    """,
                    (
                        Jsonb(
                            {
                                "research_run_id": str(run["id"]),
                                "model_result_count": succeeded,
                                "assessment": overall,
                                "automatic_execution_allowed": False,
                            }
                        ),
                        job_id,
                    ),
                )
                connection.execute(
                    """
                    update research_execution_claim
                    set claim_status='succeeded', completed_at=clock_timestamp()
                    where execution_kind='bounded_model_training'
                      and source_execution_id=%s
                      and claim_status in ('claimed', 'queued', 'running')
                    """,
                    (str(run["id"]),),
                )
                connection.commit()
            try:
                self.prepare_inference_job(
                    requested_by="post_training",
                    model_run_id=UUID(str(run["id"])),
                )
            except Exception:
                # The durable training result has already committed. A transient
                # inference-enqueue failure must not rewrite it as a failed model run;
                # the independent daily scheduler will retry the enqueue.
                pass
        except Exception as exc:
            self._mark_failed(job_id, str(exc))

    def reconcile_run(self, run_id: UUID) -> bool:
        """Finalize a batch when model evidence committed before the final status write."""
        with open_database(self.store) as connection:
            run = connection.execute(
                "select * from model_research_run where id=%s for update",
                (run_id,),
            ).fetchone()
            if not run or run["status"] == "succeeded":
                return bool(run and run["status"] == "succeeded")
            expected = len(list(dict(run["parameters"] or {}).get("algorithms") or []))
            results = connection.execute(
                """
                select verdict from model_research_model_result
                where run_id=%s and status='succeeded'
                """,
                (run_id,),
            ).fetchall()
            if expected == 0 or len(results) != expected:
                return False
            verdicts = [str(row["verdict"]) for row in results]
            overall = (
                "promising"
                if "promising" in verdicts
                else "weak"
                if all(item == "weak" for item in verdicts)
                else "mixed"
            )
            connection.execute(
                """
                update model_research_run
                set status='succeeded', stage='evidence_ready', progress_percent=100,
                    model_result_count=%s, assessment=%s, error_message=null,
                    heartbeat_at=clock_timestamp(), completed_at=clock_timestamp(),
                    live_trade_authorized=false, automatic_execution_allowed=false
                where id=%s
                """,
                (len(results), overall, run_id),
            )
            connection.execute(
                """
                update sync_job
                set status='succeeded', error_message=null,
                    completed_at=clock_timestamp(), result=%s
                where id=%s
                """,
                (
                    Jsonb(
                        {
                            "research_run_id": str(run_id),
                            "model_result_count": len(results),
                            "assessment": overall,
                            "automatic_execution_allowed": False,
                            "reconciled_after_result_commit": True,
                        }
                    ),
                    run["job_id"],
                ),
            )
            connection.execute(
                """
                update research_execution_claim
                set claim_status='succeeded', completed_at=clock_timestamp()
                where execution_kind='bounded_model_training'
                  and source_execution_id=%s
                  and claim_status in ('claimed', 'queued', 'running')
                """,
                (str(run_id),),
            )
            connection.commit()
            return True

    def _select_dates(
        self,
        connection: psycopg.Connection[dict[str, Any]],
        parameters: dict[str, Any],
    ) -> tuple[list[date], dict[str, set[date]]]:
        rows = connection.execute(
            """
            select distinct factor_trade_date
            from daily_forward_return_label
            where forward_return_5 is not null
              and forward_return_20 is not null
              and forward_return_60 is not null
              and label_5_available_date is not null
              and label_20_available_date is not null
              and label_60_available_date is not null
              and label_5_available_date <= %s
              and label_20_available_date <= %s
              and label_60_available_date <= %s
              and factor_trade_date <= %s
            order by factor_trade_date desc
            limit %s
            """,
            (
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                int(parameters["max_trade_days"]),
            ),
        ).fetchall()
        dates = sorted(row["factor_trade_date"] for row in rows)
        purge = int(parameters.get("purge_trade_days", 20))
        if len(dates) < 220:
            raise ModelResearchError("可用交易日少于220日，无法完成隔离训练、验证和测试")
        usable = len(dates) - purge * 2
        train_days = max(120, int(usable * 0.60))
        remaining = usable - train_days
        validation_days = remaining // 2
        train_dates = dates[:train_days]
        validation_start = train_days + purge
        validation_dates = dates[validation_start : validation_start + validation_days]
        test_start = validation_start + validation_days + purge
        test_dates = dates[test_start:]
        if min(len(train_dates), len(validation_dates), len(test_dates)) < 30:
            raise ModelResearchError("时间隔离后验证期或测试期不足30个交易日")
        return dates, {
            "train": set(train_dates),
            "validation": set(validation_dates),
            "test": set(test_dates),
        }

    def _load_dataset(
        self,
        connection: psycopg.Connection[dict[str, Any]],
        dates: list[date],
        parameters: dict[str, Any],
        horizon_days: int = 20,
    ) -> ResearchDataset:
        if horizon_days not in LABEL_COLUMNS:
            raise ModelResearchError(f"不支持的未来收益周期：{horizon_days}日")
        return_column, available_column = LABEL_COLUMNS[horizon_days]
        connection.execute("select set_config(%s, %s, true)", ("statement_timeout", "120000"))
        rows = connection.execute(
            f"""
            with eligible as (
                select processed.ts_code, processed.trade_date,
                       processed.momentum_20_neutralized,
                       processed.reversal_5_neutralized,
                       processed.volatility_20_neutralized,
                       processed.liquidity_20_neutralized,
                       processed.size_log_mv_neutralized,
                       label.{return_column} as target_return,
                       row_number() over (
                           partition by processed.trade_date
                           order by bar.amount desc, processed.ts_code
                       ) as liquidity_rank
                from daily_factor_processed processed
                join daily_forward_return_label label
                  on label.ts_code=processed.ts_code
                 and label.factor_trade_date=processed.trade_date
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                where processed.trade_date = any(%s)
                  and processed.signal_available_date <= label.entry_date
                  and label.label_5_available_date <= %s
                  and label.label_20_available_date <= %s
                  and label.label_60_available_date <= %s
                  and label.{available_column} <= %s
                  and label.forward_return_5 is not null
                  and label.forward_return_20 is not null
                  and label.forward_return_60 is not null
                  and label.{return_column} is not null
                  and bar.amount >= %s
                  and processed.momentum_20_neutralized is not null
                  and processed.reversal_5_neutralized is not null
                  and processed.volatility_20_neutralized is not null
                  and processed.liquidity_20_neutralized is not null
                  and processed.size_log_mv_neutralized is not null
            )
            select * from eligible
            where liquidity_rank <= %s
            order by trade_date, ts_code
            limit %s
            """,
            (
                dates,
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                int(parameters["minimum_amount_cny"]),
                int(parameters["per_day_cap"]),
                int(parameters["max_rows"]),
            ),
        ).fetchall()
        if len(rows) < 20_000:
            raise ModelResearchError("满足流动性与完整性约束的真实样本少于20,000行")
        feature_names = [column for _, column in FEATURE_COLUMNS]
        features = np.asarray(
            [[float(row[column]) for column in feature_names] for row in rows],
            dtype=np.float64,
        )
        returns = np.asarray([float(row["target_return"]) for row in rows], dtype=np.float64)
        ordered_dates = sorted({row["trade_date"] for row in rows})
        date_to_qid = {item: index for index, item in enumerate(ordered_dates)}
        qids = np.asarray([date_to_qid[row["trade_date"]] for row in rows], dtype=np.int64)
        relevance = _relevance_by_date(returns, qids)
        return ResearchDataset(
            features=features,
            returns=returns,
            relevance=relevance,
            qids=qids,
            securities=[str(row["ts_code"]) for row in rows],
            dates=[row["trade_date"] for row in rows],
        )

    @staticmethod
    def _subset(
        dataset: ResearchDataset,
        indexes: np.ndarray[Any, np.dtype[np.int64]],
    ) -> ResearchDataset:
        raw_qids = dataset.qids[indexes]
        unique_qids = list(dict.fromkeys(int(value) for value in raw_qids))
        qid_map = {value: index for index, value in enumerate(unique_qids)}
        normalized_qids = np.asarray([qid_map[int(value)] for value in raw_qids], dtype=np.int64)
        return ResearchDataset(
            features=dataset.features[indexes],
            returns=dataset.returns[indexes],
            relevance=dataset.relevance[indexes],
            qids=normalized_qids,
            securities=[dataset.securities[int(index)] for index in indexes],
            dates=[dataset.dates[int(index)] for index in indexes],
        )

    def _split_dataset(
        self,
        dataset: ResearchDataset,
        split: dict[str, set[date]],
    ) -> tuple[ResearchDataset, ResearchDataset, ResearchDataset]:
        subsets: list[ResearchDataset] = []
        for period in ("train", "validation", "test"):
            indexes = np.asarray(
                [index for index, item in enumerate(dataset.dates) if item in split[period]],
                dtype=np.int64,
            )
            if len(indexes) < 2_000:
                raise ModelResearchError(f"{period}真实样本不足2,000行")
            subsets.append(self._subset(dataset, indexes))
        return subsets[0], subsets[1], subsets[2]

    def _record_split(
        self,
        connection: psycopg.Connection[dict[str, Any]],
        job_id: UUID,
        full: ResearchDataset,
        train: ResearchDataset,
        validation: ResearchDataset,
        test: ResearchDataset,
    ) -> None:
        connection.execute(
            """
            update model_research_run
            set stage='dataset_ready', progress_percent=25,
                sample_row_count=%s, train_row_count=%s,
                validation_row_count=%s, test_row_count=%s,
                train_start=%s, train_end=%s,
                validation_start=%s, validation_end=%s,
                test_start=%s, test_end=%s,
                heartbeat_at=clock_timestamp()
            where job_id=%s
            """,
            (
                len(full.features),
                len(train.features),
                len(validation.features),
                len(test.features),
                min(train.dates),
                max(train.dates),
                min(validation.dates),
                max(validation.dates),
                min(test.dates),
                max(test.dates),
                job_id,
            ),
        )
        connection.commit()

    def _train_and_evaluate(
        self,
        algorithm_code: str,
        train: ResearchDataset,
        validation: ResearchDataset,
        test: ResearchDataset,
        per_day_cap: int,
    ) -> dict[str, Any]:
        train_groups = np.bincount(train.qids).tolist()
        parameter_trials: list[dict[str, Any]] = []
        if algorithm_code in LIGHTGBM_ALGORITHMS:
            from lightgbm import LGBMRanker, early_stopping

            model = None
            hyperparameters: dict[str, Any] = {}
            selected_score = float("-inf")
            selected_trial_code = ""
            for trial_order, (trial_code, overrides) in enumerate(
                LIGHTGBM_PARAMETER_TRIALS,
                start=1,
            ):
                trial_parameters = {**LIGHTGBM_PARAMETERS, **overrides}
                try:
                    candidate: Any = LGBMRanker(**trial_parameters)
                    candidate.fit(
                        train.features,
                        train.relevance,
                        group=train_groups,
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
                    validation_score = float(
                        candidate.best_score_.get("valid_0", {}).get(
                            RANKING_EVAL_METRIC,
                            0.0,
                        )
                    )
                    best_tree_count = int(candidate.best_iteration_)
                    parameter_trials.append(
                        {
                            "trial_code": trial_code,
                            "trial_order": trial_order,
                            "parameters": trial_parameters,
                            "optimization_metric": RANKING_EVAL_METRIC,
                            "validation_score": round(validation_score, 10),
                            "best_tree_count": best_tree_count,
                            "selected": False,
                            "test_used_for_selection": False,
                            "status": "succeeded",
                        }
                    )
                    if validation_score > selected_score:
                        selected_score = validation_score
                        selected_trial_code = trial_code
                        hyperparameters = trial_parameters
                        model = candidate
                except Exception as exc:
                    parameter_trials.append(
                        {
                            "trial_code": trial_code,
                            "trial_order": trial_order,
                            "parameters": trial_parameters,
                            "optimization_metric": RANKING_EVAL_METRIC,
                            "validation_score": None,
                            "best_tree_count": None,
                            "selected": False,
                            "test_used_for_selection": False,
                            "status": "failed",
                            "error_message": str(exc)[:1000],
                        }
                    )
            if model is None:
                raise ModelResearchError(
                    f"{algorithm_code}的预注册有限参数试验全部失败"
                )
            for trial in parameter_trials:
                trial["selected"] = trial["trial_code"] == selected_trial_code
        elif algorithm_code == "xgboost_ranker":
            from xgboost import XGBRanker

            hyperparameters = XGBOOST_PARAMETERS
            model = XGBRanker(**hyperparameters)
            model.fit(
                train.features,
                train.relevance,
                qid=train.qids,
                eval_set=[(validation.features, validation.relevance)],
                eval_qid=[validation.qids],
                verbose=False,
            )
        else:
            raise ModelResearchError(f"不支持的研究算法：{algorithm_code}")

        training = self._training_diagnostics(
            algorithm_code,
            model,
            train,
            validation,
            test,
            hyperparameters,
        )
        best_tree_count = int(training["best_tree_count"])
        if algorithm_code in LIGHTGBM_ALGORITHMS:
            prediction_arguments: dict[str, Any] = {"num_iteration": best_tree_count}
        else:
            prediction_arguments = {"iteration_range": (0, best_tree_count)}
        validation_scores = np.asarray(
            model.predict(validation.features, **prediction_arguments),
            dtype=np.float64,
        )
        test_scores = np.asarray(
            model.predict(test.features, **prediction_arguments),
            dtype=np.float64,
        )
        validation_metrics = self._evaluate_period(validation, validation_scores, per_day_cap)
        test_metrics = self._evaluate_period(test, test_scores, per_day_cap)
        scorecard = self._scorecard(validation_metrics, test_metrics)
        composite = int(scorecard["composite_score"])
        verdict = "promising" if composite >= 75 else "mixed" if composite >= 50 else "weak"
        raw_importance = np.asarray(model.feature_importances_, dtype=np.float64)
        total_importance = float(np.sum(raw_importance)) or 1.0
        importance = [
            {"factor_code": factor, "importance": round(float(value / total_importance), 8)}
            for (factor, _), value in zip(FEATURE_COLUMNS, raw_importance, strict=True)
        ]
        payload = {
            "algorithm_code": algorithm_code,
            "horizon_days": ALGORITHM_HORIZONS[algorithm_code],
            "seed": RESEARCH_SEED,
            "feature_set": [factor for factor, _ in FEATURE_COLUMNS],
            "validation": validation_metrics,
            "test": test_metrics,
            "training": training,
            "scorecard": scorecard,
            "verdict": verdict,
            "importance": importance,
            "parameter_search": {
                "protocol_version": PARAMETER_SEARCH_PROTOCOL_VERSION,
                "bounded": True,
                "trial_budget": len(LIGHTGBM_PARAMETER_TRIALS)
                if algorithm_code in LIGHTGBM_ALGORITHMS
                else 1,
                "selection_set": "validation",
                "test_used_for_selection": False,
                "selected_trial_code": selected_trial_code
                if algorithm_code in LIGHTGBM_ALGORITHMS
                else "XGB_FIXED",
                "trials": parameter_trials,
            },
        }
        if algorithm_code in LIGHTGBM_ALGORITHMS:
            artifact_format = "lightgbm_text"
            artifact_payload = model.booster_.model_to_string().encode("utf-8")
        else:
            artifact_format = "xgboost_ubj"
            artifact_payload = bytes(model.get_booster().save_raw(raw_format="ubj"))
        checksum = hashlib.sha256(artifact_payload).hexdigest()
        return {
            **payload,
            "artifact_checksum": checksum,
            "artifact_format": artifact_format,
            "artifact_payload": artifact_payload,
            "hyperparameters": {
                **hyperparameters,
                "_training": training,
            },
        }

    @staticmethod
    def _dataset_fingerprint(dataset: ResearchDataset) -> str:
        digest = hashlib.sha256()
        digest.update(str(dataset.features.shape).encode("ascii"))
        for trade_date, security, qid in zip(
            dataset.dates,
            dataset.securities,
            dataset.qids,
            strict=True,
        ):
            digest.update(
                f"{trade_date.isoformat()}|{security}|{int(qid)}\n".encode()
            )
        return digest.hexdigest()

    @classmethod
    def _training_diagnostics(
        cls,
        algorithm_code: str,
        model: Any,
        train: ResearchDataset,
        validation: ResearchDataset,
        test: ResearchDataset,
        hyperparameters: dict[str, Any],
    ) -> dict[str, Any]:
        if algorithm_code in LIGHTGBM_ALGORITHMS:
            history = list(
                model.evals_result_.get("valid_0", {}).get(RANKING_EVAL_METRIC, [])
            )
            native_best_iteration = int(model.best_iteration_)
            best_tree_count = native_best_iteration
            best_score = float(
                model.best_score_.get("valid_0", {}).get(RANKING_EVAL_METRIC, 0.0)
            )
            maximum_iterations = int(hyperparameters["n_estimators"])
            iteration_origin = "one_based"
        elif algorithm_code == "xgboost_ranker":
            history = list(
                model.evals_result().get("validation_0", {}).get(RANKING_EVAL_METRIC, [])
            )
            native_best_iteration = int(model.best_iteration)
            best_tree_count = native_best_iteration + 1
            best_score = float(model.best_score)
            maximum_iterations = int(XGBOOST_PARAMETERS["n_estimators"])
            iteration_origin = "zero_based"
        else:
            raise ModelResearchError(f"不支持的研究算法：{algorithm_code}")
        if not history or best_tree_count <= 0:
            raise ModelResearchError(f"{algorithm_code}未生成可审计的验证集早停轨迹")
        history_values = np.asarray(history, dtype=np.float64)
        best_history_index = min(max(best_tree_count - 1, 0), len(history_values) - 1)
        first_score = float(history_values[0])
        last_score = float(history_values[-1])
        best_history_score = float(history_values[best_history_index])
        score_range = float(np.ptp(history_values))
        score_std = float(np.std(history_values))
        best_iteration_ratio = best_tree_count / max(1, maximum_iterations)
        if best_tree_count <= 2 and last_score < best_history_score:
            diagnosis_code = "early_peak_then_degradation"
            next_action = "expand_history_before_model_complexity"
        elif best_tree_count <= 2:
            diagnosis_code = "early_validation_plateau"
            next_action = "expand_history_and_review_label_signal"
        elif len(history_values) < maximum_iterations:
            diagnosis_code = "ordinary_early_stopping"
            next_action = "retain_bounded_parameter_protocol"
        else:
            diagnosis_code = "iteration_budget_reached"
            next_action = "preregister_iteration_budget_review"
        early_stop_diagnosis = {
            "version": EARLY_STOP_DIAGNOSIS_VERSION,
            "diagnosis_code": diagnosis_code,
            "next_action": next_action,
            "automatic_parameter_change_allowed": False,
            "best_iteration_ratio": round(best_iteration_ratio, 8),
            "first_validation_score": round(first_score, 10),
            "best_history_score": round(best_history_score, 10),
            "last_validation_score": round(last_score, 10),
            "score_range": round(score_range, 10),
            "score_std": round(score_std, 10),
            "post_best_score_change": round(last_score - best_history_score, 10),
            "train_target_std": round(float(np.std(train.returns)), 10),
            "validation_target_std": round(float(np.std(validation.returns)), 10),
            "train_relevance_levels": int(len(np.unique(train.relevance))),
            "validation_relevance_levels": int(len(np.unique(validation.relevance))),
            "interpretation_boundary": (
                "This diagnosis describes the validation trajectory only. "
                "It does not prove a single cause and cannot trigger tuning, promotion, or trading."
            ),
        }
        runtime_package = (
            "lightgbm" if algorithm_code in LIGHTGBM_ALGORITHMS else "xgboost"
        )
        return {
            "protocol_version": TRAINING_PROTOCOL_VERSION,
            "optimization_metric": RANKING_EVAL_METRIC,
            "evaluation_set": "validation",
            "validation_api": (
                "eval_X_eval_y"
                if algorithm_code in LIGHTGBM_ALGORITHMS
                else "eval_set_eval_qid"
            ),
            "test_used_for_training": False,
            "early_stopping_rounds": EARLY_STOPPING_ROUNDS,
            "maximum_iterations": maximum_iterations,
            "iterations_evaluated": len(history),
            "native_best_iteration": native_best_iteration,
            "native_iteration_origin": iteration_origin,
            "best_tree_count": best_tree_count,
            "best_validation_score": round(best_score, 10),
            "stopped_early": len(history) < maximum_iterations,
            "early_stop_diagnosis": early_stop_diagnosis,
            "train_rows": len(train.features),
            "validation_rows": len(validation.features),
            "test_rows": len(test.features),
            "train_groups": len(np.unique(train.qids)),
            "validation_groups": len(np.unique(validation.qids)),
            "test_groups": len(np.unique(test.qids)),
            "runtime": {
                "python_version": platform.python_version(),
                "numpy_version": np.__version__,
                "library": runtime_package,
                "library_version": package_version(runtime_package),
            },
            "train_start": min(train.dates).isoformat(),
            "train_end": max(train.dates).isoformat(),
            "validation_start": min(validation.dates).isoformat(),
            "validation_end": max(validation.dates).isoformat(),
            "test_start": min(test.dates).isoformat(),
            "test_end": max(test.dates).isoformat(),
            "split_fingerprints": {
                "train": cls._dataset_fingerprint(train),
                "validation": cls._dataset_fingerprint(validation),
                "test": cls._dataset_fingerprint(test),
            },
        }

    def _evaluate_period(
        self,
        dataset: ResearchDataset,
        scores: np.ndarray[Any, np.dtype[np.float64]],
        per_day_cap: int,
    ) -> dict[str, Any]:
        daily_ic: list[float] = []
        daily_ndcg: list[float] = []
        daily_top: list[float] = []
        daily_spread: list[float] = []
        top_sets: list[set[str]] = []
        unique_qids = np.unique(dataset.qids)
        for qid in unique_qids:
            indexes = np.flatnonzero(dataset.qids == qid)
            period_scores = scores[indexes]
            period_returns = dataset.returns[indexes]
            daily_ic.append(_safe_correlation(_ranks(period_scores), _ranks(period_returns)))
            daily_ndcg.append(_ndcg_at_k(dataset.relevance[indexes], period_scores, 20))
            order = np.argsort(period_scores)[::-1]
            top_indexes = indexes[order[: min(20, len(order))]]
            bottom_indexes = indexes[order[-min(20, len(order)) :]]
            top_return = float(np.mean(dataset.returns[top_indexes]))
            bottom_return = float(np.mean(dataset.returns[bottom_indexes]))
            daily_top.append(top_return)
            daily_spread.append(top_return - bottom_return)
            top_sets.append({dataset.securities[int(index)] for index in top_indexes})
        turnovers: list[float] = []
        for previous, current in zip(top_sets[::5], top_sets[5::5], strict=False):
            denominator = max(1, min(len(previous), len(current)))
            turnovers.append(1.0 - len(previous & current) / denominator)
        mean_ic = float(np.mean(daily_ic))
        ic_std = float(np.std(daily_ic, ddof=1)) if len(daily_ic) > 1 else 0.0
        mean_turnover = float(np.mean(turnovers)) if turnovers else 0.0
        mean_top = float(np.mean(daily_top))
        return {
            "sample_rows": len(dataset.features),
            "trade_days": len(unique_qids),
            "coverage_ratio": round(
                len(dataset.features) / max(1, len(unique_qids) * per_day_cap),
                8,
            ),
            "mean_rank_ic": round(mean_ic, 8),
            "rank_ic_ir": round(mean_ic / ic_std, 8) if ic_std else 0.0,
            "positive_rank_ic_ratio": round(float(np.mean(np.asarray(daily_ic) > 0)), 8),
            "mean_ndcg_at_20": round(float(np.mean(daily_ndcg)), 8),
            "mean_top20_forward_return": round(mean_top, 8),
            "mean_top_bottom_spread": round(float(np.mean(daily_spread)), 8),
            "five_day_top20_turnover_proxy": round(mean_turnover, 8),
            "mean_top20_return_after_cost_proxy": round(
                mean_top - mean_turnover * ROUND_TRIP_COST_BPS / 10_000,
                8,
            ),
        }

    @staticmethod
    def _scorecard(validation: dict[str, Any], test: dict[str, Any]) -> dict[str, Any]:
        prediction = _bounded_score(
            float(validation["mean_rank_ic"]) > 0,
            float(test["mean_rank_ic"]) > 0,
            float(validation["mean_ndcg_at_20"]) >= 0.55,
            float(test["mean_ndcg_at_20"]) >= 0.55,
        )
        stability = _bounded_score(
            float(validation["positive_rank_ic_ratio"]) >= 0.52,
            float(test["positive_rank_ic_ratio"]) >= 0.52,
            float(validation["rank_ic_ir"]) > 0,
            float(test["rank_ic_ir"]) > 0,
        )
        portfolio_proxy = _bounded_score(
            float(validation["mean_top_bottom_spread"]) > 0,
            float(test["mean_top_bottom_spread"]) > 0,
            float(validation["mean_top20_return_after_cost_proxy"]) > 0,
            float(test["mean_top20_return_after_cost_proxy"]) > 0,
        )
        tradability = _bounded_score(
            float(validation["coverage_ratio"]) >= 0.80,
            float(test["coverage_ratio"]) >= 0.80,
            float(validation["five_day_top20_turnover_proxy"]) <= 0.80,
            float(test["five_day_top20_turnover_proxy"]) <= 0.80,
        )
        composite = int(round((prediction + stability + portfolio_proxy + tradability) / 4))
        return {
            "prediction_quality": prediction,
            "cross_period_stability": stability,
            "portfolio_return_proxy": portfolio_proxy,
            "tradability_proxy": tradability,
            "composite_score": composite,
            "formula_version": "jz-ml-scorecard-v1.0",
            "boundary": "绩效分数来自预注册阈值，不等于盈利概率，也不授权模型晋级或交易。",
        }

    def _save_result(
        self,
        connection: psycopg.Connection[dict[str, Any]],
        run_id: UUID,
        algorithm_code: str,
        result: dict[str, Any],
    ) -> None:
        connection.execute(
            """
            insert into model_research_model_result(
                run_id, algorithm_code, model_version, status, verdict,
                metrics, performance_scorecard, feature_importance,
                artifact_checksum, may_replace_champion,
                automatic_execution_allowed
            ) values (
                %s, %s, %s, 'succeeded', %s, %s, %s, %s, %s, false, false
            )
            on conflict (run_id, algorithm_code) do update
            set model_version=excluded.model_version, status='succeeded',
                verdict=excluded.verdict, metrics=excluded.metrics,
                performance_scorecard=excluded.performance_scorecard,
                feature_importance=excluded.feature_importance,
                artifact_checksum=excluded.artifact_checksum,
                error_message=null, calculated_at=clock_timestamp(),
                may_replace_champion=false, automatic_execution_allowed=false
            """,
            (
                run_id,
                algorithm_code,
                f"jz-{algorithm_code}-research-v1.3",
                result["verdict"],
                Jsonb(
                    {
                        "validation": result["validation"],
                        "test": result["test"],
                        "training": result["training"],
                        "horizon_days": result["horizon_days"],
                        "parameter_search": result["parameter_search"],
                    }
                ),
                Jsonb(result["scorecard"]),
                Jsonb(result["importance"]),
                result["artifact_checksum"],
            ),
        )
        connection.execute(
            """
            insert into model_research_artifact(
                run_id, algorithm_code, model_version, artifact_format,
                artifact_payload, artifact_checksum, feature_schema,
                hyperparameters, training_data_cutoff, lifecycle_status,
                may_replace_champion, automatic_execution_allowed
            )
            select %s, %s, %s, %s, %s, %s, %s, %s,
                   run.data_cutoff, 'research_candidate', false, false
            from model_research_run run where run.id=%s
            on conflict (run_id, algorithm_code) do update
            set model_version=excluded.model_version,
                artifact_format=excluded.artifact_format,
                artifact_payload=excluded.artifact_payload,
                artifact_checksum=excluded.artifact_checksum,
                feature_schema=excluded.feature_schema,
                hyperparameters=excluded.hyperparameters,
                training_data_cutoff=excluded.training_data_cutoff,
                lifecycle_status='research_candidate',
                may_replace_champion=false,
                automatic_execution_allowed=false,
                created_at=clock_timestamp()
            """,
            (
                run_id,
                algorithm_code,
                f"jz-{algorithm_code}-research-v1.3",
                result["artifact_format"],
                result["artifact_payload"],
                result["artifact_checksum"],
                Jsonb(
                    [
                        {"factor_code": factor, "source_column": column, "position": index}
                        for index, (factor, column) in enumerate(FEATURE_COLUMNS)
                    ]
                ),
                Jsonb(result["hyperparameters"]),
                run_id,
            ),
        )
        connection.execute(
            """
            delete from model_research_parameter_trial
            where run_id=%s and algorithm_code=%s
            """,
            (run_id, algorithm_code),
        )
        for trial in result["parameter_search"]["trials"]:
            connection.execute(
                """
                insert into model_research_parameter_trial(
                    run_id, algorithm_code, horizon_days, trial_code,
                    trial_order, parameters, optimization_metric,
                    validation_score, best_tree_count, selected,
                    test_used_for_selection, status, error_message
                ) values (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, false, %s, %s
                )
                """,
                (
                    run_id,
                    algorithm_code,
                    result["horizon_days"],
                    trial["trial_code"],
                    trial["trial_order"],
                    Jsonb(trial["parameters"]),
                    trial["optimization_metric"],
                    trial.get("validation_score"),
                    trial.get("best_tree_count"),
                    bool(trial.get("selected")),
                    trial["status"],
                    trial.get("error_message"),
                ),
            )
        connection.commit()

    @staticmethod
    def _save_failed_result(
        connection: psycopg.Connection[dict[str, Any]],
        run_id: UUID,
        algorithm_code: str,
        message: str,
    ) -> None:
        connection.execute(
            """
            insert into model_research_model_result(
                run_id, algorithm_code, model_version, status,
                error_message, may_replace_champion, automatic_execution_allowed
            ) values (%s, %s, %s, 'failed', %s, false, false)
            on conflict (run_id, algorithm_code) do update
            set status='failed', error_message=excluded.error_message,
                calculated_at=clock_timestamp(), may_replace_champion=false,
                automatic_execution_allowed=false
            """,
            (run_id, algorithm_code, f"jz-{algorithm_code}-research-v1.0", message[:2000]),
        )
        connection.commit()

    @staticmethod
    def _progress(
        connection: psycopg.Connection[dict[str, Any]],
        job_id: UUID,
        stage: str,
        progress: int,
    ) -> None:
        connection.execute(
            """
            update model_research_run
            set stage=%s, progress_percent=%s, heartbeat_at=clock_timestamp()
            where job_id=%s
            """,
            (stage, progress, job_id),
        )
        connection.commit()

    def _mark_failed(self, job_id: UUID, message: str) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update model_research_run
                    set status='failed', stage='failed', error_message=%s,
                        heartbeat_at=clock_timestamp(), completed_at=clock_timestamp(),
                        live_trade_authorized=false, automatic_execution_allowed=false
                    where job_id=%s
                    """,
                    (message[:2000], job_id),
                )
                connection.execute(
                    """
                    update sync_job
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (message[:2000], job_id),
                )
                connection.execute(
                    """
                    update research_execution_claim claim
                    set claim_status='failed', completed_at=clock_timestamp()
                    from model_research_run run
                    where run.job_id=%s
                      and claim.execution_kind='bounded_model_training'
                      and claim.source_execution_id=run.id::text
                      and claim.claim_status in ('claimed', 'queued', 'running')
                    """,
                    (job_id,),
                )
                connection.commit()
        except Exception:
            return

    def _mark_inference_failed(self, job_id: UUID, message: str) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update model_research_inference_run
                    set status='failed', stage='failed', error_message=%s,
                        completed_at=clock_timestamp(),
                        automatic_execution_allowed=false
                    where job_id=%s
                    """,
                    (message[:2000], job_id),
                )
                connection.execute(
                    """
                    update sync_job
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (message[:2000], job_id),
                )
                connection.commit()
        except Exception:
            return
