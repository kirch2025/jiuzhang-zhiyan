from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import date
from statistics import mean, median
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_evidence_service import UnifiedModelEvidenceService
from .model_research_service import (
    LIGHTGBM_PARAMETERS,
    PRIMARY_FIXED_TRIAL_CODE,
    TOP_REFINED_RELEVANCE_PROTOCOL,
    ModelResearchService,
    _relevance_by_date,
)
from .persistence import governed_json_value
from .research_asset_governance_service import canonical_fingerprint
from .short_backtest_service import ShortBacktestService

EXPERIMENT_CODE = "V1.5-TOP-LABEL-ONLY"
CANDIDATE_MODEL_VERSION = "jz-lightgbm_lambdarank-research-v1.5-candidate"
REVIEW_PLAN_VERSION = "jz-artifact-forward-review-3x20-v1.0"
DISAGREEMENT_VERSION = "jz-lgbm-xgb-top30-exposure-v1.0"
PRIMARY_MODEL = "lightgbm_lambdarank"
AUXILIARY_MODEL = "xgboost_ranker"
WINDOW_TRADE_DAYS = 20
REQUIRED_WINDOWS = 3


class ModelV15ImprovementError(RuntimeError):
    """Raised when the bounded V1.5 single-variable experiment is unsafe."""


def _json(value: Any) -> Any:
    return governed_json_value(value)


def _canonical(value: Any) -> str:
    return json.dumps(
        _json(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


class ModelV15ImprovementService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.research = ModelResearchService(self.store)

    def state(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            return self._state(connection)

    def prepare(self, *, requested_by: str) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._source(connection)
            self._ensure_review_plan(connection, source, requested_by)
            self._ensure_disagreement_snapshot(connection, source, requested_by)
            existing = connection.execute(
                """
                select id, job_id, status
                from model_v15_label_experiment
                where base_model_run_id=%s and label_protocol_version=%s
                """,
                (source["base_model_run_id"], TOP_REFINED_RELEVANCE_PROTOCOL),
            ).fetchone()
            if existing is not None:
                connection.commit()
                return self._state(connection)

            job_id = uuid4()
            experiment_id = uuid4()
            label_definition = self._label_definition()
            split_contract = self._split_contract(source)
            input_fingerprint = str(source.get("input_fingerprint") or "").strip()
            if len(input_fingerprint) != 64:
                input_fingerprint = canonical_fingerprint(
                    {
                        "base_model_run_id": source["base_model_run_id"],
                        "base_artifact_checksum": source["base_artifact_checksum"],
                        "split_contract": split_contract,
                    }
                )
            job_parameters = {
                "experiment_id": str(experiment_id),
                "base_model_run_id": str(source["base_model_run_id"]),
                "experiment_code": EXPERIMENT_CODE,
                "only_changed_variable": "20d_cross_section_relevance_label",
                "automatic_execution_allowed": False,
            }
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters)
                values (%s, 'model_v15_label_experiment', 'queued', %s)
                """,
                (job_id, Jsonb(job_parameters)),
            )
            connection.execute(
                """
                insert into model_v15_label_experiment(
                    id, job_id, base_model_run_id, base_model_version,
                    base_artifact_checksum, candidate_model_version,
                    experiment_code, label_protocol_version, label_definition,
                    feature_schema, fixed_hyperparameters, split_contract,
                    frozen_input_fingerprint, only_changed_variable,
                    status, stage, progress_percent, requested_by,
                    may_replace_champion, automatic_execution_allowed
                ) values (
                    %s, %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, '20d_cross_section_relevance_label',
                    'queued', 'waiting_for_worker', 0, %s,
                    false, false
                )
                """,
                (
                    experiment_id,
                    job_id,
                    source["base_model_run_id"],
                    source["base_model_version"],
                    source["base_artifact_checksum"],
                    CANDIDATE_MODEL_VERSION,
                    EXPERIMENT_CODE,
                    TOP_REFINED_RELEVANCE_PROTOCOL,
                    Jsonb(label_definition),
                    Jsonb(_json(source["feature_schema"])),
                    Jsonb(_json(source["hyperparameters"])),
                    Jsonb(_json(split_contract)),
                    input_fingerprint,
                    requested_by,
                ),
            )
            connection.commit()
            return self._state(connection)

    def run_job(self, job_id: UUID) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                experiment = connection.execute(
                    """
                    select * from model_v15_label_experiment
                    where job_id=%s for update
                    """,
                    (job_id,),
                ).fetchone()
                if experiment is None:
                    raise ModelV15ImprovementError("V1.5单变量实验不存在")
                connection.execute(
                    """
                    update sync_job
                    set status='running', started_at=coalesce(started_at, clock_timestamp()),
                        completed_at=null, error_message=null
                    where id=%s
                    """,
                    (job_id,),
                )
                self._progress(connection, job_id, "loading_frozen_v14_sample", 8)
                source = self._source(
                    connection,
                    base_model_run_id=UUID(str(experiment["base_model_run_id"])),
                )
                self._assert_frozen_contract(experiment, source)
                parameters = dict(source["parameters"] or {})
                dates, split = self.research._select_dates(connection, parameters)
                self._assert_split_dates(source, split)
                dataset = self.research._load_dataset(
                    connection,
                    dates,
                    parameters,
                    20,
                )
                refined = replace(
                    dataset,
                    relevance=_relevance_by_date(
                        dataset.returns,
                        dataset.qids,
                        protocol=TOP_REFINED_RELEVANCE_PROTOCOL,
                    ),
                )
                train, validation, replay = self.research._split_dataset(refined, split)
                self._assert_split_fingerprints(source, train, validation, replay)
                self._progress(connection, job_id, "training_top_refined_label_only", 30)
                result = self.research._train_and_evaluate(
                    PRIMARY_MODEL,
                    train,
                    validation,
                    replay,
                    int(parameters["per_day_cap"]),
                    fixed_lightgbm_trial_code=PRIMARY_FIXED_TRIAL_CODE,
                )
                runtime_model = result.pop("_runtime_model")
                result["parameter_search"]["isolated_variable"] = (
                    "20d_cross_section_relevance_label"
                )
                result["evaluation_contract"] = {
                    "historical_replay_role": "diagnostic_already_observed",
                    "untouched_test_claimed": False,
                    "historical_replay_used_for_selection": False,
                    "promotion_evidence_source": "prospective_artifact_bound_windows_only",
                    "production_release_change_allowed": False,
                }
                self._progress(connection, job_id, "full_market_validation", 56)
                sampled_validation = result["validation"]
                sampled_replay = result["test"]
                best_tree_count = int(result["training"]["best_tree_count"])
                result["validation"] = self.research._evaluate_full_universe(
                    connection,
                    model=runtime_model,
                    algorithm_code=PRIMARY_MODEL,
                    best_tree_count=best_tree_count,
                    dates=split["validation"],
                    parameters=parameters,
                    horizon_days=20,
                    relevance_protocol=TOP_REFINED_RELEVANCE_PROTOCOL,
                )
                self._progress(connection, job_id, "historical_replay_diagnostic", 78)
                result["test"] = self.research._evaluate_full_universe(
                    connection,
                    model=runtime_model,
                    algorithm_code=PRIMARY_MODEL,
                    best_tree_count=best_tree_count,
                    dates=split["test"],
                    parameters=parameters,
                    horizon_days=20,
                    relevance_protocol=TOP_REFINED_RELEVANCE_PROTOCOL,
                )
                result["sampled_validation"] = sampled_validation
                result["sampled_test"] = sampled_replay
                result["scorecard"] = self.research._scorecard(
                    result["validation"],
                    result["test"],
                )
                result["hyperparameters"]["_label_protocol"] = (
                    TOP_REFINED_RELEVANCE_PROTOCOL
                )
                result["hyperparameters"]["_only_changed_variable"] = (
                    "20d_cross_section_relevance_label"
                )
                base_metrics = dict(source["base_metrics"] or {})
                result_summary = self._result_summary(base_metrics, result)
                evidence = {
                    "experiment_code": EXPERIMENT_CODE,
                    "base_artifact_checksum": source["base_artifact_checksum"],
                    "candidate_artifact_checksum": result["artifact_checksum"],
                    "label_protocol": TOP_REFINED_RELEVANCE_PROTOCOL,
                    "split_contract": self._split_contract(source),
                    "result_summary": result_summary,
                }
                evidence_fingerprint = hashlib.sha256(
                    _canonical(evidence).encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    update model_v15_label_experiment
                    set status='succeeded', stage='candidate_evidence_ready',
                        progress_percent=100, metrics=%s,
                        performance_scorecard=%s, feature_importance=%s,
                        artifact_format=%s, artifact_payload=%s,
                        artifact_checksum=%s, result_summary=%s,
                        evidence_fingerprint=%s, error_message=null,
                        completed_at=clock_timestamp(), may_replace_champion=false,
                        automatic_execution_allowed=false
                    where job_id=%s
                    """,
                    (
                        Jsonb(
                            _json(
                                {
                                    "validation": result["validation"],
                                    "historical_replay": result["test"],
                                    "sampled_validation": sampled_validation,
                                    "sampled_historical_replay": sampled_replay,
                                    "training": result["training"],
                                    "parameter_search": result["parameter_search"],
                                    "evaluation_contract": result["evaluation_contract"],
                                }
                            )
                        ),
                        Jsonb(_json(result["scorecard"])),
                        Jsonb(_json(result["importance"])),
                        result["artifact_format"],
                        result["artifact_payload"],
                        result["artifact_checksum"],
                        Jsonb(_json(result_summary)),
                        evidence_fingerprint,
                        job_id,
                    ),
                )
                connection.execute(
                    """
                    update sync_job
                    set status='succeeded', completed_at=clock_timestamp(),
                        result=%s, error_message=null
                    where id=%s
                    """,
                    (
                        Jsonb(
                            {
                                "experiment_id": str(experiment["id"]),
                                "candidate_model_version": CANDIDATE_MODEL_VERSION,
                                "candidate_artifact_checksum": result["artifact_checksum"],
                                "forward_observation_required": True,
                                "automatic_execution_allowed": False,
                            }
                        ),
                        job_id,
                    ),
                )
                connection.commit()
        except Exception as exc:
            self._mark_failed(job_id, str(exc))
            raise

    @staticmethod
    def _label_definition() -> dict[str, Any]:
        return {
            "target": "20_trading_day_forward_return",
            "scope": "daily_cross_section",
            "levels": [
                {"level": 0, "percentile": "[0,20%)"},
                {"level": 1, "percentile": "[20,40%)"},
                {"level": 2, "percentile": "[40,60%)"},
                {"level": 3, "percentile": "[60,80%)"},
                {"level": 4, "percentile": "[80,90%)"},
                {"level": 5, "percentile": "[90,95%)"},
                {"level": 6, "percentile": "[95,100%]"},
            ],
            "v14_top20_change": "split_into_top10_top5_top5",
            "feature_change": False,
            "hyperparameter_change": False,
            "date_split_change": False,
            "portfolio_rule_change": False,
        }

    @staticmethod
    def _source(
        connection: Any,
        base_model_run_id: UUID | None = None,
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            select run.id as base_model_run_id, run.data_cutoff,
                   run.train_start, run.train_end,
                   run.validation_start, run.validation_end,
                   run.test_start, run.test_end, run.parameters,
                   artifact.model_version as base_model_version,
                   artifact.artifact_checksum as base_artifact_checksum,
                   artifact.feature_schema, artifact.hyperparameters,
                   result.metrics as base_metrics,
                   inference.id as inference_run_id,
                   inference.factor_trade_date,
                   inference.signal_available_date,
                   frozen_snapshot.input_fingerprint
            from model_research_run run
            join model_research_artifact artifact
              on artifact.run_id=run.id
             and artifact.algorithm_code='lightgbm_lambdarank'
             and artifact.lifecycle_status='research_candidate'
            join model_research_model_result result
              on result.run_id=run.id
             and result.algorithm_code='lightgbm_lambdarank'
             and result.status='succeeded'
            join lateral (
                select item.id, item.factor_trade_date,
                       item.signal_available_date
                from model_research_inference_run item
                where item.model_run_id=run.id and item.status='succeeded'
                order by item.factor_trade_date desc, item.completed_at desc
                limit 1
            ) inference on true
            left join lateral (
                select snapshot.input_fingerprint
                from model_research_freeze_snapshot snapshot
                where snapshot.model_run_id=run.id
                  and snapshot.inference_run_id=inference.id
                  and snapshot.algorithm_code='lightgbm_lambdarank'
                order by snapshot.created_at desc
                limit 1
            ) frozen_snapshot on true
            where run.status='succeeded'
              and (%s::uuid is null or run.id=%s)
            order by run.completed_at desc
            limit 1
            """,
            (base_model_run_id, base_model_run_id),
        ).fetchone()
        if row is None:
            raise ModelV15ImprovementError("当前没有可绑定的V1.4冻结主模型制品")
        return dict(row)

    @staticmethod
    def _split_contract(source: dict[str, Any]) -> dict[str, Any]:
        training = dict(source["hyperparameters"] or {}).get("_training", {})
        return {
            "train": [source["train_start"], source["train_end"]],
            "validation": [source["validation_start"], source["validation_end"]],
            "historical_replay": [source["test_start"], source["test_end"]],
            "purge_trade_days": int(dict(source["parameters"])["purge_trade_days"]),
            "split_fingerprints": training.get("split_fingerprints", {}),
            "historical_replay_role": "diagnostic_already_observed",
        }

    @staticmethod
    def _assert_frozen_contract(experiment: Any, source: dict[str, Any]) -> None:
        if str(experiment["base_artifact_checksum"]).strip() != str(
            source["base_artifact_checksum"]
        ).strip():
            raise ModelV15ImprovementError("V1.4制品校验和已变化，拒绝继续实验")
        expected_schema = _canonical(experiment["feature_schema"])
        if expected_schema != _canonical(source["feature_schema"]):
            raise ModelV15ImprovementError("特征Schema已变化，不再属于单变量实验")
        base_hyperparameters = dict(source["hyperparameters"] or {})
        for key, expected in LIGHTGBM_PARAMETERS.items():
            actual = base_hyperparameters.get(key)
            if actual != expected and not (
                key
                in {
                    "num_leaves",
                    "max_depth",
                    "min_child_samples",
                    "subsample",
                    "colsample_bytree",
                    "reg_lambda",
                }
                and actual
                == {
                    "num_leaves": 23,
                    "max_depth": 5,
                    "min_child_samples": 100,
                    "subsample": 0.90,
                    "colsample_bytree": 0.70,
                    "reg_lambda": 3.0,
                }[key]
            ):
                raise ModelV15ImprovementError(f"冻结参数{key}与P3基线不一致")

    @staticmethod
    def _assert_split_dates(source: dict[str, Any], split: dict[str, set[date]]) -> None:
        expected = {
            "train": (source["train_start"], source["train_end"]),
            "validation": (source["validation_start"], source["validation_end"]),
            "test": (source["test_start"], source["test_end"]),
        }
        for key, (start, end) in expected.items():
            observed = (min(split[key]), max(split[key]))
            if observed != (start, end):
                raise ModelV15ImprovementError(f"{key}日期边界漂移，拒绝继续实验")

    def _assert_split_fingerprints(
        self,
        source: dict[str, Any],
        train: Any,
        validation: Any,
        replay: Any,
    ) -> None:
        expected = dict(source["hyperparameters"] or {}).get("_training", {}).get(
            "split_fingerprints", {}
        )
        observed = {
            "train": self.research._dataset_fingerprint(train),
            "validation": self.research._dataset_fingerprint(validation),
            "test": self.research._dataset_fingerprint(replay),
        }
        if expected and observed != expected:
            raise ModelV15ImprovementError("训练样本指纹与V1.4不一致，拒绝伪装单变量实验")

    @staticmethod
    def _result_summary(
        base_metrics: dict[str, Any],
        candidate: dict[str, Any],
    ) -> dict[str, Any]:
        baseline_validation = dict(base_metrics.get("validation") or {})
        baseline_replay = dict(base_metrics.get("test") or {})
        candidate_validation = dict(candidate["validation"])
        candidate_replay = dict(candidate["test"])
        keys = (
            "mean_rank_ic",
            "mean_ndcg_at_20",
            "mean_top_bottom_spread",
            "mean_top20_return_after_cost_proxy",
            "five_day_top20_turnover_proxy",
        )

        def comparison(base: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
            return {
                key: {
                    "v14": _float(base.get(key)),
                    "v15": _float(new.get(key)),
                    "delta": (
                        round(float(new[key]) - float(base[key]), 10)
                        if base.get(key) is not None and new.get(key) is not None
                        else None
                    ),
                }
                for key in keys
            }

        validation = comparison(baseline_validation, candidate_validation)
        replay = comparison(baseline_replay, candidate_replay)
        validation_spread = validation["mean_top_bottom_spread"]
        validation_cost = validation["mean_top20_return_after_cost_proxy"]
        validation_rank_ic = validation["mean_rank_ic"]
        hypothesis_supported = bool(
            validation_spread["v15"] is not None
            and validation_spread["delta"] is not None
            and validation_spread["v15"] > 0
            and validation_spread["delta"] > 0
            and validation_cost["v15"] is not None
            and validation_cost["delta"] is not None
            and validation_cost["v15"] > 0
            and validation_cost["delta"] > 0
            and validation_rank_ic["delta"] is not None
            and validation_rank_ic["delta"] >= -0.005
        )
        return {
            "hypothesis": "细分原Top20标签是否改善顶部识别和成本后经济代理",
            "validation": validation,
            "historical_replay_diagnostic": replay,
            "hypothesis_supported_on_validation": hypothesis_supported,
            "candidate_disposition": (
                "retain_for_prospective_observation"
                if hypothesis_supported
                else "reject_or_rethink_label_before_any_new_change"
            ),
            "promotion_allowed": False,
            "reason": (
                "验证期同时改善正向分层收益和成本后Top20代理，RankIC未显著退化；仍须绑定制品前瞻复核。"
                if hypothesis_supported
                else (
                    "验证期没有同时满足分层收益、成本后Top20代理和RankIC保护条件，"
                    "不应叠加调参掩盖原因。"
                )
            ),
            "historical_replay_boundary": (
                "历史重放已被观察，只显示诊断方向，不计为未触碰测试或晋级门槛。"
            ),
        }

    def _ensure_review_plan(
        self,
        connection: Any,
        source: dict[str, Any],
        created_by: str,
    ) -> None:
        exists = connection.execute(
            """
            select id from model_artifact_forward_review_plan
            where artifact_checksum=%s and plan_version=%s
            """,
            (source["base_artifact_checksum"], REVIEW_PLAN_VERSION),
        ).fetchone()
        if exists is not None:
            return
        future_rows = connection.execute(
            """
            select cal_date from trade_calendar
            where exchange='SSE' and is_open=true
              and cal_date >= %s
            order by cal_date
            limit %s
            """,
            (
                source["signal_available_date"],
                WINDOW_TRADE_DAYS * REQUIRED_WINDOWS,
            ),
        ).fetchall()
        future_dates = [row["cal_date"] for row in future_rows]
        windows: list[dict[str, Any]] = []
        for sequence in range(1, REQUIRED_WINDOWS + 1):
            offset = (sequence - 1) * WINDOW_TRADE_DAYS
            known = future_dates[offset : offset + WINDOW_TRADE_DAYS]
            windows.append(
                {
                    "sequence_number": sequence,
                    "observation_positions": [offset + 1, offset + WINDOW_TRADE_DAYS],
                    "resolved_start": known[0] if known else None,
                    "resolved_end": known[-1] if len(known) == WINDOW_TRADE_DAYS else None,
                    "resolved_trade_days": len(known),
                    "status": (
                        "calendar_resolved"
                        if len(known) == WINDOW_TRADE_DAYS
                        else "partially_resolved"
                        if known
                        else "awaiting_calendar"
                    ),
                }
            )
        payload = {
            "source_model_run_id": source["base_model_run_id"],
            "model_version": source["base_model_version"],
            "artifact_checksum": str(source["base_artifact_checksum"]).strip(),
            "signal_available_date": source["signal_available_date"],
            "windows": windows,
            "same_cost_and_tradeability_required": True,
            "minimum_successful_windows": REQUIRED_WINDOWS,
            "no_overlap": True,
            "retraining_during_plan": False,
        }
        connection.execute(
            """
            insert into model_artifact_forward_review_plan(
                id, source_model_run_id, model_version, artifact_checksum,
                plan_version, signal_available_date, window_trade_days,
                required_window_count, windows, resolved_calendar_through,
                status, binding_fingerprint, created_by,
                automatic_promotion_allowed
            ) values (
                %s, %s, %s, %s,
                %s, %s, 20,
                3, %s, %s,
                'awaiting_observations', %s, %s,
                false
            )
            """,
            (
                uuid4(),
                source["base_model_run_id"],
                source["base_model_version"],
                source["base_artifact_checksum"],
                REVIEW_PLAN_VERSION,
                source["signal_available_date"],
                Jsonb(_json(windows)),
                max(future_dates) if future_dates else None,
                canonical_fingerprint(payload),
                created_by,
            ),
        )

    def _ensure_disagreement_snapshot(
        self,
        connection: Any,
        source: dict[str, Any],
        created_by: str,
    ) -> None:
        exists = connection.execute(
            """
            select id from model_top30_disagreement_snapshot
            where inference_run_id=%s and diagnostic_version=%s
            """,
            (source["inference_run_id"], DISAGREEMENT_VERSION),
        ).fetchone()
        if exists is not None:
            return
        rows = connection.execute(
            """
            with lightgbm as (
                select score.ts_code,
                       score.universe_rank::integer as lightgbm_rank
                from daily_challenger_model_score score
                where score.inference_run_id=%s
                  and score.algorithm_code='lightgbm_lambdarank'
                  and score.factor_trade_date=%s
            ), xgboost as (
                select score.ts_code,
                       score.universe_rank::integer as xgboost_rank
                from daily_challenger_model_score score
                where score.inference_run_id=%s
                  and score.algorithm_code='xgboost_ranker'
                  and score.factor_trade_date=%s
            )
            select lightgbm.ts_code, security.name,
                   lightgbm.lightgbm_rank, xgboost.xgboost_rank,
                   snapshot.size_log_mv, snapshot.liquidity_20,
                   case
                       when industry.membership_count=1 then industry.l1_code
                       when industry.membership_count>1 then 'AMBIGUOUS'
                       else 'UNCLASSIFIED'
                   end as industry_code
            from lightgbm
            join xgboost using(ts_code)
            join security_master security using(ts_code)
            join daily_factor_snapshot snapshot
              on snapshot.ts_code=lightgbm.ts_code
             and snapshot.trade_date=%s
            left join lateral (
                select count(*)::integer as membership_count,
                       min(membership.l1_code) as l1_code
                from security_industry_membership membership
                where membership.classification_source='SW2021'
                  and membership.ts_code=lightgbm.ts_code
                  and membership.valid_from<=%s
                  and (
                      membership.valid_to_exclusive is null
                      or %s<membership.valid_to_exclusive
                  )
            ) industry on true
            where lightgbm.lightgbm_rank<=30 or xgboost.xgboost_rank<=30
            order by least(lightgbm.lightgbm_rank, xgboost.xgboost_rank),
                     lightgbm.ts_code
            """,
            (
                source["inference_run_id"],
                source["factor_trade_date"],
                source["inference_run_id"],
                source["factor_trade_date"],
                source["factor_trade_date"],
                source["factor_trade_date"],
                source["factor_trade_date"],
            ),
        ).fetchall()
        codes = [str(row["ts_code"]) for row in rows]
        beta_by_code, observations = ShortBacktestService._candidate_beta_evidence(
            connection,
            source["factor_trade_date"],
            codes,
            lookback=60,
            minimum_observations=40,
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            code = str(row["ts_code"])
            beta = beta_by_code.get(code)
            lgbm_rank = int(row["lightgbm_rank"])
            xgb_rank = int(row["xgboost_rank"])
            bucket = (
                "overlap"
                if lgbm_rank <= 30 and xgb_rank <= 30
                else "lightgbm_only"
                if lgbm_rank <= 30
                else "xgboost_only"
            )
            items.append(
                {
                    "ts_code": code,
                    "name": row["name"],
                    "bucket": bucket,
                    "lightgbm_rank": lgbm_rank,
                    "xgboost_rank": xgb_rank,
                    "industry_code": row["industry_code"],
                    "size_log_mv": _float(row["size_log_mv"]),
                    "liquidity_20": _float(row["liquidity_20"]),
                    "beta_60": _float(beta[0]) if beta is not None else None,
                    "beta_observations": (
                        int(beta[1]) if beta is not None else int(observations.get(code, 0))
                    ),
                }
            )
        buckets = {
            name: self._exposure_summary(
                [item for item in items if item["bucket"] == name]
            )
            for name in ("overlap", "lightgbm_only", "xgboost_only")
        }
        lgbm_only = buckets["lightgbm_only"]
        xgb_only = buckets["xgboost_only"]
        summary = {
            "strict_overlap_count": buckets["overlap"]["security_count"],
            "lightgbm_only_count": lgbm_only["security_count"],
            "xgboost_only_count": xgb_only["security_count"],
            "buckets": buckets,
            "lightgbm_minus_xgboost": {
                key: (
                    round(float(lgbm_only[key]) - float(xgb_only[key]), 8)
                    if lgbm_only.get(key) is not None and xgb_only.get(key) is not None
                    else None
                )
                for key in ("mean_size_log_mv", "mean_liquidity_20", "mean_beta_60")
            },
            "interpretation_boundary": (
                "行业、规模、流动性和Beta只用于解释Top30分歧；诊断不改变任何模型排名。"
            ),
        }
        evidence = {
            "inference_run_id": source["inference_run_id"],
            "factor_trade_date": source["factor_trade_date"],
            "summary": summary,
            "items": items,
        }
        connection.execute(
            """
            insert into model_top30_disagreement_snapshot(
                id, source_model_run_id, inference_run_id,
                factor_trade_date, diagnostic_version, item_count,
                summary, items, evidence_fingerprint, created_by,
                ranking_changed, automatic_execution_allowed
            ) values (
                %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s,
                false, false
            )
            """,
            (
                uuid4(),
                source["base_model_run_id"],
                source["inference_run_id"],
                source["factor_trade_date"],
                DISAGREEMENT_VERSION,
                len(items),
                Jsonb(_json(summary)),
                Jsonb(_json(items)),
                canonical_fingerprint(evidence),
                created_by,
            ),
        )

    @staticmethod
    def _exposure_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        def values(key: str) -> list[float]:
            return [float(item[key]) for item in items if item.get(key) is not None]

        industries: dict[str, int] = {}
        for item in items:
            code = str(item.get("industry_code") or "UNCLASSIFIED")
            industries[code] = industries.get(code, 0) + 1
        size = values("size_log_mv")
        liquidity = values("liquidity_20")
        beta = values("beta_60")
        return {
            "security_count": len(items),
            "mean_size_log_mv": round(mean(size), 8) if size else None,
            "median_size_log_mv": round(median(size), 8) if size else None,
            "mean_liquidity_20": round(mean(liquidity), 8) if liquidity else None,
            "median_liquidity_20": round(median(liquidity), 8) if liquidity else None,
            "mean_beta_60": round(mean(beta), 8) if beta else None,
            "median_beta_60": round(median(beta), 8) if beta else None,
            "beta_coverage": round(len(beta) / max(1, len(items)), 8),
            "top_industries": [
                {"industry_code": key, "count": count}
                for key, count in sorted(
                    industries.items(),
                    key=lambda item: (-item[1], item[0]),
                )[:5]
            ],
        }

    @staticmethod
    def _clocks(connection: Any) -> dict[str, Any]:
        clocks: dict[str, Any] = {}
        for role, horizon in (("primary_20d", 20), ("auxiliary_60d", 60)):
            row = connection.execute(
                f"""
                select max(factor_trade_date) filter(
                           where forward_return_{horizon} is not null
                             and label_{horizon}_available_date<=current_date
                       ) as mature_factor_date,
                       max(label_{horizon}_available_date) filter(
                           where forward_return_{horizon} is not null
                             and label_{horizon}_available_date<=current_date
                       ) as evidence_available_date,
                       count(*) filter(
                           where forward_return_{horizon} is not null
                             and label_{horizon}_available_date<=current_date
                       )::bigint as mature_row_count
                from daily_forward_return_label
                """
            ).fetchone()
            clocks[role] = {
                "role": "20日主模型" if horizon == 20 else "60日辅助模型",
                "horizon_days": horizon,
                "mature_factor_date": row["mature_factor_date"] if row else None,
                "evidence_available_date": row["evidence_available_date"] if row else None,
                "mature_row_count": int(row["mature_row_count"] or 0) if row else 0,
                "independent_clock": True,
            }
        return clocks

    def _state(self, connection: Any) -> dict[str, Any]:
        experiment = connection.execute(
            """
            select id, job_id, base_model_run_id, base_model_version,
                   base_artifact_checksum, candidate_model_version,
                   experiment_code, label_protocol_version, label_definition,
                   split_contract, only_changed_variable, status, stage,
                   progress_percent, metrics, performance_scorecard,
                   feature_importance, artifact_checksum, result_summary,
                   evidence_fingerprint, error_message, requested_by,
                   requested_at, started_at, completed_at
            from model_v15_label_experiment
            order by requested_at desc limit 1
            """
        ).fetchone()
        review_plan = connection.execute(
            """
            select id, source_model_run_id, model_version, artifact_checksum,
                   plan_version, signal_available_date, window_trade_days,
                   required_window_count, windows, resolved_calendar_through,
                   status, binding_fingerprint, created_at
            from model_artifact_forward_review_plan
            order by created_at desc limit 1
            """
        ).fetchone()
        disagreement = connection.execute(
            """
            select id, source_model_run_id, inference_run_id,
                   factor_trade_date, diagnostic_version, item_count,
                   summary, evidence_fingerprint, created_at
            from model_top30_disagreement_snapshot
            order by factor_trade_date desc, created_at desc limit 1
            """
        ).fetchone()
        v14_attribution = connection.execute(
            """
            select id, source_model_run_id, source_model_comparison_batch_id,
                   model_version, artifact_checksum, diagnostic_version,
                   status, diagnostic, evidence_fingerprint, created_at
            from model_v14_economic_attribution_snapshot
            order by created_at desc limit 1
            """
        ).fetchone()
        v14_horizon_comparison = connection.execute(
            """
            select id, comparison_version, rule_code, status,
                   source_attribution_snapshot_id,
                   source_model_comparison_batch_id,
                   source_research_model_run_id,
                   baseline_backtest_run_id, candidate_backtest_run_id,
                   evaluation_start, evaluation_end, only_changed_variable,
                   registered_contract, summary, evidence_fingerprint,
                   assessment, error_message, started_at, completed_at
            from backtest_v14_horizon_comparison
            order by started_at desc limit 1
            """
        ).fetchone()
        model_evidence = UnifiedModelEvidenceService._snapshot(connection)
        gate = dict(model_evidence["promotion_gate"])
        criteria = list(gate.get("criteria") or [])
        gate["passed_count"] = sum(item["status"] == "passed" for item in criteria)
        gate["failed_count"] = sum(item["status"] == "failed" for item in criteria)
        gate["insufficient_count"] = sum(
            item["status"] == "insufficient" for item in criteria
        )
        return {
            "clocks": self._clocks(connection),
            "current_gate": gate,
            "experiment": dict(experiment) if experiment else None,
            "v14_review_plan": dict(review_plan) if review_plan else None,
            "top30_disagreement": dict(disagreement) if disagreement else None,
            "v14_attribution": dict(v14_attribution) if v14_attribution else None,
            "v14_horizon_comparison": (
                dict(v14_horizon_comparison) if v14_horizon_comparison else None
            ),
            "automatic_execution_allowed": False,
            "boundary": (
                "V1.5只改变20日横截面排序标签；V1.4制品继续冻结。"
                "历史重放只作诊断，晋级只接受绑定制品的三个前瞻非重叠窗口，"
                "任何结果均不自动发布、不调仓、不下单。"
            ),
        }

    @staticmethod
    def _progress(connection: Any, job_id: UUID, stage: str, progress: int) -> None:
        connection.execute(
            """
            update model_v15_label_experiment
            set status='running', stage=%s, progress_percent=%s,
                started_at=coalesce(started_at, clock_timestamp())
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
                    update model_v15_label_experiment
                    set status='failed', stage='failed', error_message=%s,
                        completed_at=clock_timestamp()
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
