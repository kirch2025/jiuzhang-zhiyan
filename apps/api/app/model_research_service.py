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
MODEL_RESEARCH_VERSION = "v1.4"
SAMPLE_ALIGNMENT_CANDIDATE = "V1.4-SAMPLE-ALIGN"
FIVE_BUCKET_RELEVANCE_PROTOCOL = "jz-cross-section-five-bucket-v1.0"
TOP_REFINED_RELEVANCE_PROTOCOL = "jz-cross-section-top-refined-seven-level-v1.0"
SAMPLING_PROTOCOL_VERSION = "jz-stratified-cross-section-sample-v1.0"
FULL_UNIVERSE_EVALUATION_VERSION = "jz-full-eligible-universe-eval-v1.0"
DISTRIBUTION_ALIGNMENT_VERSION = "jz-train-inference-alignment-v1.0"
PRIMARY_FIXED_TRIAL_CODE = "P3_SHALLOW_DIVERSIFIED"
FULL_UNIVERSE_CHUNK_DAYS = 20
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
    industry_keys: list[str] | None = None
    size_buckets: np.ndarray[Any, np.dtype[np.int64]] | None = None
    liquidity_buckets: np.ndarray[Any, np.dtype[np.int64]] | None = None
    eligible_universe_sizes: dict[date, int] | None = None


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
    *,
    protocol: str = FIVE_BUCKET_RELEVANCE_PROTOCOL,
) -> np.ndarray[Any, np.dtype[np.int64]]:
    relevance = np.zeros(len(returns), dtype=np.int64)
    for qid in np.unique(qids):
        indexes = np.flatnonzero(qids == qid)
        ranks = _ranks(returns[indexes])
        if protocol == FIVE_BUCKET_RELEVANCE_PROTOCOL:
            relevance[indexes] = np.minimum(
                4,
                (ranks * 5 / max(1, len(indexes))).astype(np.int64),
            )
        elif protocol == TOP_REFINED_RELEVANCE_PROTOCOL:
            percentiles = ranks / max(1, len(indexes))
            relevance[indexes] = np.select(
                [
                    percentiles < 0.20,
                    percentiles < 0.40,
                    percentiles < 0.60,
                    percentiles < 0.80,
                    percentiles < 0.90,
                    percentiles < 0.95,
                ],
                [0, 1, 2, 3, 4, 5],
                default=6,
            ).astype(np.int64)
        else:
            raise ModelResearchError(f"未知排序标签协议：{protocol}")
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


def _population_stability_index(
    reference: np.ndarray[Any, np.dtype[np.float64]],
    current: np.ndarray[Any, np.dtype[np.float64]],
    *,
    bin_count: int = 10,
) -> float:
    reference = reference[np.isfinite(reference)]
    current = current[np.isfinite(current)]
    if len(reference) < 2 or len(current) < 2:
        return 0.0
    quantiles = np.unique(
        np.quantile(reference, np.linspace(0.0, 1.0, bin_count + 1))
    )
    if len(quantiles) <= 2:
        center = float(np.median(reference))
        spread = max(abs(center), 1.0) * 1e-9
        edges = np.asarray(
            [float("-inf"), center - spread, center + spread, float("inf")],
            dtype=np.float64,
        )
    else:
        edges = np.concatenate(
            (
                np.asarray([float("-inf")]),
                quantiles[1:-1],
                np.asarray([float("inf")]),
            )
        )
    reference_counts = np.histogram(reference, bins=edges)[0].astype(np.float64)
    current_counts = np.histogram(current, bins=edges)[0].astype(np.float64)
    epsilon = 1e-6
    reference_share = np.maximum(reference_counts / len(reference), epsilon)
    current_share = np.maximum(current_counts / len(current), epsilon)
    return float(
        np.sum((current_share - reference_share) * np.log(current_share / reference_share))
    )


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
            maturity = connection.execute(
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
            ).fetchone() or {}
            latest_mature_data_cutoff = maturity.get("data_cutoff")
            horizon_clocks: dict[str, dict[str, Any]] = {}
            for role, horizon_days in (("primary_20d", 20), ("auxiliary_60d", 60)):
                clock = connection.execute(
                    f"""
                    select max(factor_trade_date) filter(
                               where forward_return_{horizon_days} is not null
                                 and label_{horizon_days}_available_date<=current_date
                           ) as mature_factor_date,
                           max(label_{horizon_days}_available_date) filter(
                               where forward_return_{horizon_days} is not null
                                 and label_{horizon_days}_available_date<=current_date
                           ) as evidence_available_date,
                           count(*) filter(
                               where forward_return_{horizon_days} is not null
                                 and label_{horizon_days}_available_date<=current_date
                           )::bigint as mature_row_count
                    from daily_forward_return_label
                    """
                ).fetchone() or {}
                horizon_clocks[role] = {
                    "horizon_days": horizon_days,
                    "mature_factor_date": clock.get("mature_factor_date"),
                    "evidence_available_date": clock.get("evidence_available_date"),
                    "mature_row_count": int(clock.get("mature_row_count") or 0),
                    "independent_clock": True,
                }
            latest_run_cutoff = latest.get("data_cutoff") if latest else None
            new_research_available = bool(
                latest_mature_data_cutoff
                and (
                    latest_run_cutoff is None
                    or latest_mature_data_cutoff > latest_run_cutoff
                )
            )
            return {
                "control": dict(control) if control else {},
                "latest_run": dict(latest) if latest else None,
                "latest_results": results,
                "latest_inference": dict(latest_inference) if latest_inference else None,
                "latest_score_summaries": score_summaries,
                "latest_mature_data_cutoff": latest_mature_data_cutoff,
                "horizon_clocks": horizon_clocks,
                "new_research_available": new_research_available,
                "repeat_run_block_reason": (
                    None
                    if new_research_available or latest is None
                    else (
                        f"数据截止{latest_run_cutoff}已存在成功冻结候选；"
                        "相同截止日重复运行不会增加晋级证据"
                    )
                ),
                "boundary": (
                    "20日主模型与60日辅助模型分别显示自身成熟样本时钟；"
                    "完整多周期挑战仍使用同一历史时点切分和各自已成熟标签。"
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
            exists = connection.execute(
                """
                select id
                from model_research_run
                where status='succeeded' and data_cutoff=%s
                order by completed_at desc
                limit 1
                """,
                (data_cutoff,),
            ).fetchone()
            if exists:
                raise ModelResearchError(
                    f"数据截止{data_cutoff.isoformat()}已存在成功冻结候选；"
                    "相同截止日重复运行不会增加晋级证据"
                )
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
                "candidate_code": SAMPLE_ALIGNMENT_CANDIDATE,
                "model_research_version": MODEL_RESEARCH_VERSION,
                "sampling_protocol": SAMPLING_PROTOCOL_VERSION,
                "evaluation_universe_protocol": FULL_UNIVERSE_EVALUATION_VERSION,
                "distribution_alignment_protocol": DISTRIBUTION_ALIGNMENT_VERSION,
                "primary_fixed_trial_code": PRIMARY_FIXED_TRIAL_CODE,
                "isolated_change": "training_cross_section_sampling_only",
                "historical_test_role": "historical_replay_not_sealed",
                "lightgbm_trial_codes": [code for code, _ in LIGHTGBM_PARAMETER_TRIALS],
                "lightgbm_trial_budget_per_horizon": len(LIGHTGBM_PARAMETER_TRIALS),
                "primary_lightgbm_trial_budget": 1,
                "parameter_selection_set": "validation",
                "sealed_test_used_for_selection": False,
                "minimum_amount_cny": MINIMUM_AMOUNT_CNY,
                "round_trip_cost_bps": ROUND_TRIP_COST_BPS,
                "seed": RESEARCH_SEED,
                "full_universe_chunk_days": FULL_UNIVERSE_CHUNK_DAYS,
                "production_release_change_allowed": False,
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
                latest_inference_distribution = self._load_latest_inference_distribution(
                    connection,
                    parameters,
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
                        fixed_trial_code = (
                            str(parameters.get("primary_fixed_trial_code"))
                            if algorithm_code == "lightgbm_lambdarank"
                            else None
                        )
                        result = self._train_and_evaluate(
                            algorithm_code,
                            train,
                            validation,
                            test,
                            int(parameters["per_day_cap"]),
                            fixed_lightgbm_trial_code=fixed_trial_code,
                        )
                        runtime_model = result.pop("_runtime_model")
                        result["sampling_evidence"] = self._sampling_evidence(train)
                        result["distribution_alignment"] = (
                            self._distribution_alignment_evidence(
                                train,
                                latest_inference_distribution,
                            )
                        )
                        result["evaluation_contract"] = {
                            "protocol_version": FULL_UNIVERSE_EVALUATION_VERSION,
                            "historical_test_role": str(
                                parameters.get(
                                    "historical_test_role",
                                    "historical_replay_not_sealed",
                                )
                            ),
                            "test_used_for_training": False,
                            "test_used_for_selection": False,
                            "production_release_change_allowed": False,
                        }
                        if algorithm_code in {
                            "lightgbm_lambdarank",
                            "xgboost_ranker",
                        }:
                            sampled_validation = result["validation"]
                            sampled_test = result["test"]
                            best_tree_count = int(
                                result["training"]["best_tree_count"]
                            )
                            self._progress(
                                connection,
                                job_id,
                                f"full_universe_validation_{algorithm_code}",
                                min(90, progress + 8),
                            )
                            result["validation"] = self._evaluate_full_universe(
                                connection,
                                model=runtime_model,
                                algorithm_code=algorithm_code,
                                best_tree_count=best_tree_count,
                                dates=split["validation"],
                                parameters=parameters,
                                horizon_days=horizon_days,
                            )
                            self._progress(
                                connection,
                                job_id,
                                f"full_universe_historical_replay_{algorithm_code}",
                                min(94, progress + 12),
                            )
                            result["test"] = self._evaluate_full_universe(
                                connection,
                                model=runtime_model,
                                algorithm_code=algorithm_code,
                                best_tree_count=best_tree_count,
                                dates=split["test"],
                                parameters=parameters,
                                horizon_days=horizon_days,
                            )
                            result["sampled_validation"] = sampled_validation
                            result["sampled_test"] = sampled_test
                            result["scorecard"] = self._scorecard(
                                result["validation"], result["test"]
                            )
                            composite = int(result["scorecard"]["composite_score"])
                            result["verdict"] = (
                                "promising"
                                if composite >= 75
                                else "mixed"
                                if composite >= 50
                                else "weak"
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
            with eligible_base as (
                select processed.ts_code, processed.trade_date,
                       processed.momentum_20_neutralized,
                       processed.reversal_5_neutralized,
                       processed.volatility_20_neutralized,
                       processed.liquidity_20_neutralized,
                       processed.size_log_mv_neutralized,
                       snapshot.liquidity_20 as raw_liquidity_20,
                       snapshot.size_log_mv as raw_size_log_mv,
                       label.{return_column} as target_return,
                       case
                           when industry.membership_count=1 then industry.l1_code
                           when industry.membership_count>1 then 'AMBIGUOUS'
                           else 'UNCLASSIFIED'
                       end as industry_key,
                       count(*) over (
                           partition by processed.trade_date
                       )::integer as eligible_universe_size
                from daily_factor_processed processed
                join daily_factor_snapshot snapshot
                  on snapshot.ts_code=processed.ts_code
                 and snapshot.trade_date=processed.trade_date
                join daily_forward_return_label label
                  on label.ts_code=processed.ts_code
                 and label.factor_trade_date=processed.trade_date
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                 and bar.quality_status='valid'
                left join lateral (
                    select count(*)::integer as membership_count,
                           min(membership.l1_code) as l1_code
                    from security_industry_membership membership
                    where membership.classification_source='SW2021'
                      and membership.ts_code=processed.ts_code
                      and membership.valid_from<=processed.trade_date
                      and (
                          membership.valid_to_exclusive is null
                          or processed.trade_date<membership.valid_to_exclusive
                      )
                ) industry on true
                where processed.trade_date = any(%s)
                  and processed.signal_available_date <= label.entry_date
                  and snapshot.signal_available_date <= label.entry_date
                  and label.label_5_available_date <= %s
                  and label.label_20_available_date <= %s
                  and label.label_60_available_date <= %s
                  and label.{available_column} <= %s
                  and label.forward_return_5 is not null
                  and label.forward_return_20 is not null
                  and label.forward_return_60 is not null
                  and label.{return_column} is not null
                  and bar.amount >= %s
                  and snapshot.liquidity_20 is not null
                  and snapshot.size_log_mv is not null
                  and processed.momentum_20_neutralized is not null
                  and processed.reversal_5_neutralized is not null
                  and processed.volatility_20_neutralized is not null
                  and processed.liquidity_20_neutralized is not null
                  and processed.size_log_mv_neutralized is not null
            ), bucketed as (
                select eligible_base.*,
                       ntile(3) over (
                           partition by trade_date
                           order by raw_size_log_mv, ts_code
                       )::integer as size_bucket,
                       ntile(3) over (
                           partition by trade_date
                           order by raw_liquidity_20, ts_code
                       )::integer as liquidity_bucket
                from eligible_base
            ), stratum_positioned as (
                select bucketed.*,
                       row_number() over (
                           partition by trade_date, industry_key,
                                        size_bucket, liquidity_bucket
                           order by md5(
                               ts_code || '|' || trade_date::text || '|' || %s::text
                           ), ts_code
                       )::integer as stratum_rank,
                       count(*) over (
                           partition by trade_date, industry_key,
                                        size_bucket, liquidity_bucket
                       )::integer as stratum_size
                from bucketed
            ), proportionally_ranked as (
                select stratum_positioned.*,
                       row_number() over (
                           partition by trade_date
                           order by
                               (stratum_rank - 0.5)::double precision
                                   / nullif(stratum_size, 0),
                               industry_key, size_bucket, liquidity_bucket,
                               md5(
                                   ts_code || '|' || trade_date::text || '|' || %s::text
                               ),
                               ts_code
                       )::integer as proportional_sample_rank
                from stratum_positioned
            )
            select * from proportionally_ranked
            where proportional_sample_rank <= %s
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
                int(parameters.get("seed", RESEARCH_SEED)),
                int(parameters.get("seed", RESEARCH_SEED)),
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
        eligible_universe_sizes: dict[date, int] = {}
        for row in rows:
            trade_date = row["trade_date"]
            eligible_universe_sizes[trade_date] = max(
                eligible_universe_sizes.get(trade_date, 0),
                int(row["eligible_universe_size"]),
            )
        return ResearchDataset(
            features=features,
            returns=returns,
            relevance=relevance,
            qids=qids,
            securities=[str(row["ts_code"]) for row in rows],
            dates=[row["trade_date"] for row in rows],
            industry_keys=[str(row["industry_key"]) for row in rows],
            size_buckets=np.asarray(
                [int(row["size_bucket"]) for row in rows], dtype=np.int64
            ),
            liquidity_buckets=np.asarray(
                [int(row["liquidity_bucket"]) for row in rows], dtype=np.int64
            ),
            eligible_universe_sizes=eligible_universe_sizes,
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
            industry_keys=(
                [dataset.industry_keys[int(index)] for index in indexes]
                if dataset.industry_keys is not None
                else None
            ),
            size_buckets=(
                dataset.size_buckets[indexes]
                if dataset.size_buckets is not None
                else None
            ),
            liquidity_buckets=(
                dataset.liquidity_buckets[indexes]
                if dataset.liquidity_buckets is not None
                else None
            ),
            eligible_universe_sizes=(
                {
                    item: dataset.eligible_universe_sizes[item]
                    for item in set(dataset.dates[int(index)] for index in indexes)
                    if item in dataset.eligible_universe_sizes
                }
                if dataset.eligible_universe_sizes is not None
                else None
            ),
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

    @staticmethod
    def _sampling_evidence(dataset: ResearchDataset) -> dict[str, Any]:
        daily_counts: dict[date, int] = {}
        for item in dataset.dates:
            daily_counts[item] = daily_counts.get(item, 0) + 1
        expected_rows = (
            sum(dataset.eligible_universe_sizes.get(item, 0) for item in daily_counts)
            if dataset.eligible_universe_sizes is not None
            else len(dataset.features)
        )
        industry_counts: dict[str, int] = {}
        for industry_key in dataset.industry_keys or []:
            industry_counts[industry_key] = industry_counts.get(industry_key, 0) + 1
        size_counts = (
            {
                str(bucket): int(np.sum(dataset.size_buckets == bucket))
                for bucket in np.unique(dataset.size_buckets)
            }
            if dataset.size_buckets is not None
            else {}
        )
        liquidity_counts = (
            {
                str(bucket): int(np.sum(dataset.liquidity_buckets == bucket))
                for bucket in np.unique(dataset.liquidity_buckets)
            }
            if dataset.liquidity_buckets is not None
            else {}
        )
        maximum_industry_share = (
            max(industry_counts.values()) / len(dataset.features)
            if industry_counts and len(dataset.features)
            else 0.0
        )
        return {
            "protocol_version": SAMPLING_PROTOCOL_VERSION,
            "method": "pit_industry_x_size_tercile_x_liquidity_tercile_proportional",
            "deterministic_seed": RESEARCH_SEED,
            "sample_rows": len(dataset.features),
            "eligible_rows": expected_rows,
            "sampling_coverage_ratio": round(
                len(dataset.features) / max(1, expected_rows), 8
            ),
            "trade_days": len(daily_counts),
            "minimum_rows_per_day": min(daily_counts.values()) if daily_counts else 0,
            "maximum_rows_per_day": max(daily_counts.values()) if daily_counts else 0,
            "mean_rows_per_day": round(
                float(np.mean(list(daily_counts.values()))) if daily_counts else 0.0,
                8,
            ),
            "industry_count": len(industry_counts),
            "maximum_sampled_industry_share": round(maximum_industry_share, 8),
            "unclassified_rows": industry_counts.get("UNCLASSIFIED", 0),
            "ambiguous_rows": industry_counts.get("AMBIGUOUS", 0),
            "size_bucket_rows": size_counts,
            "liquidity_bucket_rows": liquidity_counts,
            "selection_or_promotion_allowed": False,
        }

    @staticmethod
    def _distribution_alignment_evidence(
        train: ResearchDataset,
        latest: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if latest is None:
            return {
                "protocol_version": DISTRIBUTION_ALIGNMENT_VERSION,
                "status": "unavailable",
                "used_for_training": False,
                "used_for_selection": False,
                "release_allowed": False,
                "reason": "latest_complete_inference_cross_section_unavailable",
            }
        current_features = np.asarray(latest["features"], dtype=np.float64)
        feature_psi = {
            factor_code: round(
                _population_stability_index(
                    train.features[:, index], current_features[:, index]
                ),
                8,
            )
            for index, (factor_code, _) in enumerate(FEATURE_COLUMNS)
        }
        maximum_psi = max(feature_psi.values(), default=0.0)
        mean_psi = float(np.mean(list(feature_psi.values()))) if feature_psi else 0.0
        coverage_ratio = float(latest["coverage_ratio"])
        if coverage_ratio < 0.99 or maximum_psi > 0.25:
            status = "drift"
        elif maximum_psi > 0.10:
            status = "monitor"
        else:
            status = "stable"
        training_industries = set(train.industry_keys or [])
        current_industries = set(latest.get("industry_keys") or [])
        industry_overlap_ratio = (
            len(training_industries & current_industries) / len(current_industries)
            if current_industries
            else 0.0
        )
        return {
            "protocol_version": DISTRIBUTION_ALIGNMENT_VERSION,
            "status": status,
            "latest_factor_trade_date": latest["factor_trade_date"].isoformat(),
            "latest_signal_available_date": latest["signal_available_date"].isoformat(),
            "training_rows": len(train.features),
            "inference_rows": len(current_features),
            "expected_inference_rows": int(latest["expected_security_count"]),
            "inference_coverage_ratio": round(coverage_ratio, 8),
            "feature_psi": feature_psi,
            "maximum_feature_psi": round(maximum_psi, 8),
            "mean_feature_psi": round(mean_psi, 8),
            "training_industry_count": len(training_industries),
            "inference_industry_count": len(current_industries),
            "industry_overlap_ratio": round(industry_overlap_ratio, 8),
            "thresholds": {"stable_maximum": 0.10, "monitor_maximum": 0.25},
            "used_for_training": False,
            "used_for_selection": False,
            "release_allowed": False,
            "interpretation_boundary": (
                "PSI describes distribution difference only; it does not prove causality "
                "and cannot authorize tuning, promotion, or trading."
            ),
        }

    @staticmethod
    def _load_latest_inference_distribution(
        connection: psycopg.Connection[dict[str, Any]],
        parameters: dict[str, Any],
    ) -> dict[str, Any] | None:
        feature_columns = [column for _, column in FEATURE_COLUMNS]
        selected = ", ".join(f"processed.{column}" for column in feature_columns)
        completeness = " and ".join(
            f"processed.{column} is not null" for column in feature_columns
        )
        rows = connection.execute(
            f"""
            with latest as (
                select max(trade_date) as trade_date
                from daily_factor_processed
            ), eligible as (
                select processed.ts_code, processed.trade_date,
                       processed.signal_available_date, {selected},
                       case
                           when industry.membership_count=1 then industry.l1_code
                           when industry.membership_count>1 then 'AMBIGUOUS'
                           else 'UNCLASSIFIED'
                       end as industry_key,
                       count(*) over ()::integer as expected_security_count
                from daily_factor_processed processed
                join latest on latest.trade_date=processed.trade_date
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                 and bar.quality_status='valid'
                left join lateral (
                    select count(*)::integer as membership_count,
                           min(membership.l1_code) as l1_code
                    from security_industry_membership membership
                    where membership.classification_source='SW2021'
                      and membership.ts_code=processed.ts_code
                      and membership.valid_from<=processed.trade_date
                      and (
                          membership.valid_to_exclusive is null
                          or processed.trade_date<membership.valid_to_exclusive
                      )
                ) industry on true
                where bar.amount >= %s
                  and {completeness}
            )
            select * from eligible
            order by ts_code
            limit %s
            """,
            (
                int(parameters.get("minimum_amount_cny", MINIMUM_AMOUNT_CNY)),
                int(parameters.get("inference_universe_cap", 6000)),
            ),
        ).fetchall()
        if not rows:
            return None
        expected_security_count = int(rows[0]["expected_security_count"])
        signal_available_date = max(row["signal_available_date"] for row in rows)
        return {
            "factor_trade_date": rows[0]["trade_date"],
            "signal_available_date": signal_available_date,
            "expected_security_count": expected_security_count,
            "coverage_ratio": len(rows) / max(1, expected_security_count),
            "features": np.asarray(
                [
                    [float(row[column]) for column in feature_columns]
                    for row in rows
                ],
                dtype=np.float64,
            ),
            "industry_keys": [str(row["industry_key"]) for row in rows],
        }

    @staticmethod
    def _load_full_evaluation_chunk(
        connection: psycopg.Connection[dict[str, Any]],
        dates: list[date],
        parameters: dict[str, Any],
        horizon_days: int,
        relevance_protocol: str = FIVE_BUCKET_RELEVANCE_PROTOCOL,
    ) -> ResearchDataset:
        return_column, available_column = LABEL_COLUMNS[horizon_days]
        feature_columns = [column for _, column in FEATURE_COLUMNS]
        selected = ", ".join(f"processed.{column}" for column in feature_columns)
        completeness = " and ".join(
            f"processed.{column} is not null" for column in feature_columns
        )
        connection.execute(
            "select set_config(%s, %s, true)",
            ("statement_timeout", "120000"),
        )
        rows = connection.execute(
            f"""
            select processed.ts_code, processed.trade_date, {selected},
                   label.{return_column} as target_return,
                   count(*) over (
                       partition by processed.trade_date
                   )::integer as eligible_universe_size
            from daily_factor_processed processed
            join daily_forward_return_label label
              on label.ts_code=processed.ts_code
             and label.factor_trade_date=processed.trade_date
            join daily_bar bar
              on bar.ts_code=processed.ts_code
             and bar.trade_date=processed.trade_date
             and bar.quality_status='valid'
            where processed.trade_date=any(%s)
              and processed.signal_available_date<=label.entry_date
              and label.label_5_available_date<=%s
              and label.label_20_available_date<=%s
              and label.label_60_available_date<=%s
              and label.{available_column}<=%s
              and label.forward_return_5 is not null
              and label.forward_return_20 is not null
              and label.forward_return_60 is not null
              and label.{return_column} is not null
              and bar.amount>=%s
              and {completeness}
            order by processed.trade_date, processed.ts_code
            """,
            (
                dates,
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                parameters["data_cutoff"],
                int(parameters["minimum_amount_cny"]),
            ),
        ).fetchall()
        observed_dates = {row["trade_date"] for row in rows}
        missing_dates = sorted(set(dates) - observed_dates)
        if missing_dates:
            preview = "、".join(item.isoformat() for item in missing_dates[:3])
            raise ModelResearchError(f"完整市场评价缺少交易日：{preview}")
        returns = np.asarray(
            [float(row["target_return"]) for row in rows], dtype=np.float64
        )
        ordered_dates = sorted(observed_dates)
        date_to_qid = {item: index for index, item in enumerate(ordered_dates)}
        qids = np.asarray(
            [date_to_qid[row["trade_date"]] for row in rows], dtype=np.int64
        )
        eligible_universe_sizes: dict[date, int] = {}
        for row in rows:
            trade_date = row["trade_date"]
            eligible_universe_sizes[trade_date] = max(
                eligible_universe_sizes.get(trade_date, 0),
                int(row["eligible_universe_size"]),
            )
        return ResearchDataset(
            features=np.asarray(
                [
                    [float(row[column]) for column in feature_columns]
                    for row in rows
                ],
                dtype=np.float64,
            ),
            returns=returns,
            relevance=_relevance_by_date(
                returns,
                qids,
                protocol=relevance_protocol,
            ),
            qids=qids,
            securities=[str(row["ts_code"]) for row in rows],
            dates=[row["trade_date"] for row in rows],
            eligible_universe_sizes=eligible_universe_sizes,
        )

    @staticmethod
    def _predict_runtime_model(
        model: Any,
        algorithm_code: str,
        features: np.ndarray[Any, np.dtype[np.float64]],
        best_tree_count: int,
    ) -> np.ndarray[Any, np.dtype[np.float64]]:
        prediction_arguments: dict[str, Any] = (
            {"num_iteration": best_tree_count}
            if algorithm_code in LIGHTGBM_ALGORITHMS
            else {"iteration_range": (0, best_tree_count)}
        )
        return np.asarray(
            model.predict(features, **prediction_arguments), dtype=np.float64
        )

    @staticmethod
    def _daily_metric_rows(
        dataset: ResearchDataset,
        scores: np.ndarray[Any, np.dtype[np.float64]],
        fallback_expected_rows: int | None = None,
    ) -> list[dict[str, Any]]:
        daily_rows: list[dict[str, Any]] = []
        for qid in np.unique(dataset.qids):
            indexes = np.flatnonzero(dataset.qids == qid)
            period_scores = scores[indexes]
            period_returns = dataset.returns[indexes]
            order = np.argsort(period_scores)[::-1]
            top_indexes = indexes[order[: min(20, len(order))]]
            bottom_indexes = indexes[order[-min(20, len(order)) :]]
            top_return = float(np.mean(dataset.returns[top_indexes]))
            bottom_return = float(np.mean(dataset.returns[bottom_indexes]))
            trade_date = dataset.dates[int(indexes[0])]
            expected_rows = (
                dataset.eligible_universe_sizes.get(trade_date, len(indexes))
                if dataset.eligible_universe_sizes is not None
                else fallback_expected_rows or len(indexes)
            )
            daily_rows.append(
                {
                    "trade_date": trade_date,
                    "sample_rows": len(indexes),
                    "expected_rows": expected_rows,
                    "rank_ic": _safe_correlation(
                        _ranks(period_scores), _ranks(period_returns)
                    ),
                    "ndcg_at_20": _ndcg_at_k(
                        dataset.relevance[indexes], period_scores, 20
                    ),
                    "top_return": top_return,
                    "spread": top_return - bottom_return,
                    "top_set": {
                        dataset.securities[int(index)] for index in top_indexes
                    },
                }
            )
        return daily_rows

    @staticmethod
    def _summarize_daily_metrics(
        daily_rows: list[dict[str, Any]],
        *,
        universe_scope: str,
    ) -> dict[str, Any]:
        if not daily_rows:
            raise ModelResearchError("评价期未生成任何逐日指标")
        ordered = sorted(daily_rows, key=lambda item: item["trade_date"])
        turnovers: list[float] = []
        top_sets = [set(row["top_set"]) for row in ordered]
        for previous, current in zip(top_sets[::5], top_sets[5::5], strict=False):
            denominator = max(1, min(len(previous), len(current)))
            turnovers.append(1.0 - len(previous & current) / denominator)
        daily_ic = np.asarray([float(row["rank_ic"]) for row in ordered])
        daily_ndcg = np.asarray([float(row["ndcg_at_20"]) for row in ordered])
        daily_top = np.asarray([float(row["top_return"]) for row in ordered])
        daily_spread = np.asarray([float(row["spread"]) for row in ordered])
        sample_rows = sum(int(row["sample_rows"]) for row in ordered)
        expected_rows = sum(int(row["expected_rows"]) for row in ordered)
        mean_ic = float(np.mean(daily_ic))
        ic_std = float(np.std(daily_ic, ddof=1)) if len(daily_ic) > 1 else 0.0
        mean_turnover = float(np.mean(turnovers)) if turnovers else 0.0
        mean_top = float(np.mean(daily_top))
        return {
            "protocol_version": FULL_UNIVERSE_EVALUATION_VERSION,
            "universe_scope": universe_scope,
            "sample_rows": sample_rows,
            "expected_rows": expected_rows,
            "trade_days": len(ordered),
            "coverage_ratio": round(sample_rows / max(1, expected_rows), 8),
            "mean_rank_ic": round(mean_ic, 8),
            "rank_ic_ir": round(mean_ic / ic_std, 8) if ic_std else 0.0,
            "positive_rank_ic_ratio": round(float(np.mean(daily_ic > 0)), 8),
            "mean_ndcg_at_20": round(float(np.mean(daily_ndcg)), 8),
            "mean_top20_forward_return": round(mean_top, 8),
            "mean_top_bottom_spread": round(float(np.mean(daily_spread)), 8),
            "five_day_top20_turnover_proxy": round(mean_turnover, 8),
            "mean_top20_return_after_cost_proxy": round(
                mean_top - mean_turnover * ROUND_TRIP_COST_BPS / 10_000,
                8,
            ),
        }

    def _evaluate_full_universe(
        self,
        connection: psycopg.Connection[dict[str, Any]],
        *,
        model: Any,
        algorithm_code: str,
        best_tree_count: int,
        dates: set[date],
        parameters: dict[str, Any],
        horizon_days: int,
        relevance_protocol: str = FIVE_BUCKET_RELEVANCE_PROTOCOL,
    ) -> dict[str, Any]:
        ordered_dates = sorted(dates)
        chunk_days = max(
            1,
            int(parameters.get("full_universe_chunk_days", FULL_UNIVERSE_CHUNK_DAYS)),
        )
        daily_rows: list[dict[str, Any]] = []
        for start in range(0, len(ordered_dates), chunk_days):
            chunk = ordered_dates[start : start + chunk_days]
            dataset = self._load_full_evaluation_chunk(
                connection,
                chunk,
                parameters,
                horizon_days,
                relevance_protocol,
            )
            scores = self._predict_runtime_model(
                model,
                algorithm_code,
                dataset.features,
                best_tree_count,
            )
            daily_rows.extend(self._daily_metric_rows(dataset, scores))
        return self._summarize_daily_metrics(
            daily_rows,
            universe_scope="full_eligible_market",
        )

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
        *,
        fixed_lightgbm_trial_code: str | None = None,
    ) -> dict[str, Any]:
        train_groups = np.bincount(train.qids).tolist()
        parameter_trials: list[dict[str, Any]] = []
        configured_trials = LIGHTGBM_PARAMETER_TRIALS
        if algorithm_code in LIGHTGBM_ALGORITHMS:
            from lightgbm import LGBMRanker, early_stopping

            model = None
            hyperparameters: dict[str, Any] = {}
            selected_score = float("-inf")
            selected_trial_code = ""
            if fixed_lightgbm_trial_code is not None:
                configured_trials = tuple(
                    item
                    for item in LIGHTGBM_PARAMETER_TRIALS
                    if item[0] == fixed_lightgbm_trial_code
                )
                if not configured_trials:
                    raise ModelResearchError(
                        f"未注册的固定LightGBM参数组：{fixed_lightgbm_trial_code}"
                    )
            for trial_order, (trial_code, overrides) in enumerate(
                configured_trials,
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
                "trial_budget": len(configured_trials)
                if algorithm_code in LIGHTGBM_ALGORITHMS
                else 1,
                "fixed_trial_code": fixed_lightgbm_trial_code,
                "isolated_variable": (
                    "training_cross_section_sampling_only"
                    if fixed_lightgbm_trial_code is not None
                    else None
                ),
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
                "_sampling_protocol": SAMPLING_PROTOCOL_VERSION,
                "_evaluation_universe_protocol": FULL_UNIVERSE_EVALUATION_VERSION,
            },
            "_runtime_model": model,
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
        return self._summarize_daily_metrics(
            self._daily_metric_rows(
                dataset,
                scores,
                fallback_expected_rows=per_day_cap,
            ),
            universe_scope="bounded_research_sample",
        )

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
                f"jz-{algorithm_code}-research-{MODEL_RESEARCH_VERSION}",
                result["verdict"],
                Jsonb(
                    {
                        "validation": result["validation"],
                        "test": result["test"],
                        "sampled_validation": result.get("sampled_validation"),
                        "sampled_test": result.get("sampled_test"),
                        "training": result["training"],
                        "horizon_days": result["horizon_days"],
                        "parameter_search": result["parameter_search"],
                        "sampling_evidence": result.get("sampling_evidence"),
                        "distribution_alignment": result.get(
                            "distribution_alignment"
                        ),
                        "evaluation_contract": result.get("evaluation_contract"),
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
                f"jz-{algorithm_code}-research-{MODEL_RESEARCH_VERSION}",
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
