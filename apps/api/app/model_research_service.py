from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any, Literal
from uuid import UUID, uuid4

import numpy as np
import psycopg
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_runtime import runtime_available

FEATURE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("momentum_20", "momentum_20_neutralized"),
    ("reversal_5", "reversal_5_neutralized"),
    ("volatility_20", "volatility_20_neutralized"),
    ("liquidity_20", "liquidity_20_neutralized"),
    ("size_log_mv", "size_log_mv_neutralized"),
)
ALGORITHMS = ("lightgbm_lambdarank", "xgboost_ranker")
RESEARCH_SEED = 20260808
MINIMUM_AMOUNT_CNY = 20_000_000
ROUND_TRIP_COST_BPS = 30.0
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
    "random_state": RESEARCH_SEED,
    "n_jobs": 4,
    "verbosity": -1,
}
XGBOOST_PARAMETERS: dict[str, Any] = {
    "objective": "rank:ndcg",
    "n_estimators": 180,
    "learning_rate": 0.05,
    "max_depth": 6,
    "min_child_weight": 20,
    "subsample": 0.80,
    "colsample_bytree": 0.80,
    "reg_lambda": 1.0,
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
                    "历史测试只使用已成熟20日标签；最新因子日由冻结制品独立推理。"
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
                select max(label_20_available_date) as data_cutoff
                from daily_forward_return_label
                where forward_return_20 is not null
                  and label_20_available_date is not null
                """
            ).fetchone()
            data_cutoff = cutoff["data_cutoff"] if cutoff else None
            if not isinstance(data_cutoff, date):
                raise ModelResearchError("尚无可用于20日标签研究的真实数据")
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
            parameters = {
                "trigger_mode": trigger_mode,
                "algorithms": algorithms,
                "max_rows": int(control["max_rows"]),
                "max_trade_days": int(control["max_trade_days"]),
                "per_day_cap": int(control["per_day_cap"]),
                "hard_timeout_seconds": int(control["hard_timeout_seconds"]),
                "data_cutoff": data_cutoff.isoformat(),
                "purge_trade_days": 20,
                "minimum_amount_cny": MINIMUM_AMOUNT_CNY,
                "round_trip_cost_bps": ROUND_TRIP_COST_BPS,
                "seed": RESEARCH_SEED,
                "automatic_execution_allowed": False,
            }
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
                    data_cutoff, parameters, requested_by,
                    live_trade_authorized, automatic_execution_allowed
                ) values (
                    %s, %s, %s, 'queued', 'waiting_for_worker', 0,
                    %s, %s, %s, false, false
                )
                """,
                (run_id, job_id, trigger_mode, data_cutoff, Jsonb(parameters), requested_by),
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
        if artifact["artifact_format"] == "lightgbm_text":
            from lightgbm import Booster as LightGBMBooster

            lightgbm_model = LightGBMBooster(model_str=payload.decode("utf-8"))
            return np.asarray(lightgbm_model.predict(features), dtype=np.float64)
        if artifact["artifact_format"] == "xgboost_ubj":
            from xgboost import Booster as XGBoostBooster
            from xgboost import DMatrix

            xgboost_model = XGBoostBooster()
            xgboost_model.load_model(bytearray(payload))
            return np.asarray(xgboost_model.predict(DMatrix(features)), dtype=np.float64)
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
                dataset = self._load_dataset(connection, dates, parameters)
                train, validation, test = self._split_dataset(dataset, split)
                self._record_split(connection, job_id, dataset, train, validation, test)
                algorithms = list(parameters.get("algorithms") or [])
                assessments: list[str] = []
                succeeded = 0
                for index, algorithm_code in enumerate(algorithms):
                    progress = 30 + index * 30
                    self._progress(connection, job_id, f"training_{algorithm_code}", progress)
                    try:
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
            where forward_return_20 is not null
              and label_20_available_date is not null
              and label_20_available_date <= %s
              and factor_trade_date <= %s
            order by factor_trade_date desc
            limit %s
            """,
            (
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
    ) -> ResearchDataset:
        connection.execute("select set_config(%s, %s, true)", ("statement_timeout", "120000"))
        rows = connection.execute(
            """
            with eligible as (
                select processed.ts_code, processed.trade_date,
                       processed.momentum_20_neutralized,
                       processed.reversal_5_neutralized,
                       processed.volatility_20_neutralized,
                       processed.liquidity_20_neutralized,
                       processed.size_log_mv_neutralized,
                       label.forward_return_20,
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
                  and label.label_20_available_date <= %s
                  and label.forward_return_20 is not null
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
        returns = np.asarray([float(row["forward_return_20"]) for row in rows], dtype=np.float64)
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
        if algorithm_code == "lightgbm_lambdarank":
            from lightgbm import LGBMRanker, early_stopping

            hyperparameters = LIGHTGBM_PARAMETERS
            model: Any = LGBMRanker(**hyperparameters)
            model.fit(
                train.features,
                train.relevance,
                group=train_groups,
                eval_set=[(validation.features, validation.relevance)],
                eval_group=[np.bincount(validation.qids).tolist()],
                eval_at=[20],
                callbacks=[early_stopping(20, verbose=False)],
            )
        elif algorithm_code == "xgboost_ranker":
            from xgboost import XGBRanker

            hyperparameters = XGBOOST_PARAMETERS
            model = XGBRanker(**hyperparameters)
            model.fit(train.features, train.relevance, qid=train.qids, verbose=False)
        else:
            raise ModelResearchError(f"不支持的研究算法：{algorithm_code}")

        validation_scores = np.asarray(model.predict(validation.features), dtype=np.float64)
        test_scores = np.asarray(model.predict(test.features), dtype=np.float64)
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
            "seed": RESEARCH_SEED,
            "feature_set": [factor for factor, _ in FEATURE_COLUMNS],
            "validation": validation_metrics,
            "test": test_metrics,
            "scorecard": scorecard,
            "verdict": verdict,
            "importance": importance,
        }
        if algorithm_code == "lightgbm_lambdarank":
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
            "hyperparameters": hyperparameters,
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
                f"jz-{algorithm_code}-research-v1.1",
                result["verdict"],
                Jsonb({"validation": result["validation"], "test": result["test"]}),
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
                f"jz-{algorithm_code}-research-v1.1",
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
