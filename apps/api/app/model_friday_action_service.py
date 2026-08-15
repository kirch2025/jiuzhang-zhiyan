from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_evidence_service import UnifiedModelEvidenceService
from .persistence import governed_json_value
from .research_asset_governance_service import canonical_fingerprint
from .schemas import ScreenerAiReviewRequest
from .screener_ai_review_service import ScreenerAiReviewService
from .sync_job_repository import SyncJobRepository

PRIMARY_MODEL = "lightgbm_lambdarank"
AUXILIARY_MODEL = "xgboost_ranker"
POLICY_VERSION = "jz-friday-three-model-consensus-v1.0"
STRICT_TOP_N = 30
EXTENDED_TOP_N = 100
SOURCE_LIMIT = 20


class ModelFridayActionError(RuntimeError):
    """Raised when the Friday close evidence cannot be frozen truthfully."""


def _safe(value: Any) -> Any:
    return governed_json_value(value)


class ModelFridayActionService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def prepare(self, *, created_by: str) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._source_state(connection)
            existing = connection.execute(
                """
                select pool.id
                from model_consensus_observation_pool pool
                join model_research_freeze_snapshot snapshot
                  on snapshot.id=pool.freeze_snapshot_id
                where snapshot.model_run_id=%s
                  and snapshot.inference_run_id=%s
                  and snapshot.algorithm_code=%s
                  and snapshot.artifact_checksum=%s
                order by pool.created_at desc
                limit 1
                """,
                (
                    source["model_run_id"],
                    source["inference_run_id"],
                    PRIMARY_MODEL,
                    source["artifact_checksum"],
                ),
            ).fetchone()
            if existing:
                return self._load_state(connection, UUID(str(existing["id"])))

            model_evidence = UnifiedModelEvidenceService._snapshot(connection)
            freeze_payload = _safe(
                {
                    "model_run_id": source["model_run_id"],
                    "inference_run_id": source["inference_run_id"],
                    "algorithm_code": PRIMARY_MODEL,
                    "model_version": source["model_version"],
                    "artifact_checksum": source["artifact_checksum"],
                    "data_cutoff": source["data_cutoff"],
                    "factor_trade_date": source["factor_trade_date"],
                    "signal_available_date": source["signal_available_date"],
                    "parameters": source["parameters"],
                    "split_contract": source["split_contract"],
                    "input_fingerprint": source["input_fingerprint"],
                }
            )
            freeze_fingerprint = canonical_fingerprint(freeze_payload)
            freeze_id = uuid4()
            connection.execute(
                """
                insert into model_research_freeze_snapshot(
                    id, model_run_id, inference_run_id, algorithm_code,
                    model_version, artifact_checksum, data_cutoff,
                    factor_trade_date, signal_available_date, parameters,
                    split_contract, input_fingerprint, evidence_fingerprint,
                    freeze_reason, created_by, automatic_execution_allowed
                ) values (
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, false
                )
                """,
                (
                    freeze_id,
                    source["model_run_id"],
                    source["inference_run_id"],
                    PRIMARY_MODEL,
                    source["model_version"],
                    source["artifact_checksum"],
                    source["data_cutoff"],
                    source["factor_trade_date"],
                    source["signal_available_date"],
                    Jsonb(_safe(source["parameters"])),
                    Jsonb(_safe(source["split_contract"])),
                    source["input_fingerprint"],
                    freeze_fingerprint,
                    "2026-08-14收盘后冻结V1.4基线；相同截止日不得以重复训练虚增晋级证据。",
                    created_by,
                ),
            )

            criteria = list(model_evidence["promotion_gate"]["criteria"])
            status_counts = {
                status: sum(1 for item in criteria if item["status"] == status)
                for status in ("passed", "failed", "insufficient")
            }
            gate_payload = _safe(
                {
                    "freeze_fingerprint": freeze_fingerprint,
                    "gate_status": model_evidence["promotion_gate"]["status"],
                    "criteria": criteria,
                    "next_action": model_evidence["promotion_gate"]["next_action"],
                }
            )
            gate_fingerprint = canonical_fingerprint(gate_payload)
            gate_id = uuid4()
            connection.execute(
                """
                insert into model_promotion_gate_snapshot(
                    id, freeze_snapshot_id, gate_status, passed_count,
                    failed_count, insufficient_count, criteria, next_action,
                    evidence_fingerprint, automatic_release_allowed
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, false)
                """,
                (
                    gate_id,
                    freeze_id,
                    model_evidence["promotion_gate"]["status"],
                    status_counts["passed"],
                    status_counts["failed"],
                    status_counts["insufficient"],
                    Jsonb(_safe(criteria)),
                    model_evidence["promotion_gate"]["next_action"],
                    gate_fingerprint,
                ),
            )

            data_quality = self._data_quality(connection, source["factor_trade_date"])
            top30_evidence = self._top30_evidence(
                connection,
                source["inference_run_id"],
                source["factor_trade_date"],
            )
            candidates = self._consensus_candidates(
                connection,
                source["inference_run_id"],
                source["factor_trade_date"],
            )
            strict_overlap_count = int(
                top30_evidence["strict_overlap_count"]
            )
            strict_eligible_count = int(
                top30_evidence["strict_eligible_count"]
            )
            if len(candidates) < 5:
                raise ModelFridayActionError(
                    "扩展三模型共识池不足5只，禁止伪造AI二次复核名单"
                )

            selection_policy = {
                "strict_definition": (
                    "LightGBM Top30 AND XGBoost Top30 AND linear_score>0 "
                    "AND authoritative_tradeability=true"
                ),
                "strict_result": (
                    f"overlap={strict_overlap_count}; eligible={strict_eligible_count}"
                ),
                "extended_definition": (
                    "LightGBM Top100 AND XGBoost Top100 AND linear_score>0 "
                    "AND authoritative_tradeability=true"
                ),
                "extended_cap": SOURCE_LIMIT,
                "ranking": "mean(lightgbm_percentile,xgboost_percentile,linear_percentile)",
                "fallback_is_explicit": True,
                "automatic_execution_allowed": False,
            }
            item_payload = [
                {
                    "ts_code": row["ts_code"],
                    "lightgbm_rank": row["lightgbm_rank"],
                    "xgboost_rank": row["xgboost_rank"],
                    "linear_rank": row["linear_rank"],
                    "consensus_score": row["consensus_score"],
                }
                for row in candidates
            ]
            pool_payload = _safe(
                {
                    "freeze_fingerprint": freeze_fingerprint,
                    "gate_fingerprint": gate_fingerprint,
                    "factor_trade_date": source["factor_trade_date"],
                    "signal_available_date": source["signal_available_date"],
                    "top30_evidence": top30_evidence,
                    "selection_policy": selection_policy,
                    "data_quality": data_quality,
                    "items": item_payload,
                }
            )
            pool_fingerprint = canonical_fingerprint(pool_payload)
            pool_id = uuid4()
            screener_run_id = uuid4()
            result_digest = canonical_fingerprint(
                _safe({"pool_fingerprint": pool_fingerprint, "items": item_payload})
            )
            connection.execute(
                """
                insert into screener_evaluation_run(
                    id, status, snapshot_id, as_of_date, factor_trade_date,
                    signal_available_date, preprocessing_version, request,
                    listed_universe_count, factor_complete_count,
                    tradeability_pass_count, filter_pass_count, result_count,
                    result_digest, ranking_model, ranking_policy_version,
                    ranking_inference_run_id, primary_model_coverage,
                    ranking_fallback_reason
                ) values (
                    %s, 'succeeded', %s, %s, %s,
                    %s, %s, %s,
                    %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, 1, %s
                )
                """,
                (
                    screener_run_id,
                    pool_fingerprint,
                    source["factor_trade_date"],
                    source["factor_trade_date"],
                    source["signal_available_date"],
                    "jz-factor-research-v1.0.0",
                    Jsonb(
                        {
                            "source": "friday_three_model_consensus",
                            "pool_id": str(pool_id),
                            "target_count": 8,
                            "manual_only": True,
                        }
                    ),
                    data_quality["daily_bar_valid"],
                    data_quality["factor_rows"],
                    data_quality["tradeability_eligible"],
                    len(candidates),
                    len(candidates),
                    result_digest,
                    "three_model_consensus_observation",
                    POLICY_VERSION,
                    source["inference_run_id"],
                    (
                        "严格Top30三模型可用交集不足8只；显式扩展为双模型Top100、"
                        "线性正向且权威可交易的人工观察池。"
                    ),
                ),
            )
            for index, row in enumerate(candidates, start=1):
                factor_values = {
                    "momentum_20": row.get("momentum_20"),
                    "reversal_5": row.get("reversal_5"),
                    "volatility_20": row.get("volatility_20"),
                    "liquidity_20": row.get("liquidity_20"),
                    "size_log_mv": row.get("size_log_mv"),
                }
                evidence = {
                    "consensus_policy": POLICY_VERSION,
                    "model_scores": {
                        "lightgbm_rank": row["lightgbm_rank"],
                        "lightgbm_percentile": row["lightgbm_percentile"],
                        "xgboost_rank": row["xgboost_rank"],
                        "xgboost_percentile": row["xgboost_percentile"],
                        "linear_rank": row["linear_rank"],
                        "linear_percentile": row["linear_percentile"],
                        "linear_score": row["linear_score"],
                        "consensus_score": row["consensus_score"],
                    },
                    "restriction_reasons": row["restriction_reasons"],
                    "observation_signals": [
                        "lightgbm_and_xgboost_top100",
                        "linear_factor_positive",
                        "authoritative_tradeability_passed",
                    ],
                    "strict_top30_overlap": row["strict_top30_overlap"],
                    "freeze_fingerprint": freeze_fingerprint,
                    "automatic_execution_allowed": False,
                }
                connection.execute(
                    """
                    insert into screener_evaluation_result(
                        run_id, rank, ts_code, composite_score,
                        factor_values, factor_contributions, evidence,
                        primary_model_score, auxiliary_factor_score
                    ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        screener_run_id,
                        index,
                        row["ts_code"],
                        row["consensus_score"],
                        Jsonb(_safe(factor_values)),
                        Jsonb({}),
                        Jsonb(_safe(evidence)),
                        row["lightgbm_percentile"],
                        row["linear_score"],
                    ),
                )

            connection.execute(
                """
                insert into model_consensus_observation_pool(
                    id, freeze_snapshot_id, gate_snapshot_id, screener_run_id,
                    as_of_date, factor_trade_date, signal_available_date,
                    policy_version, strict_overlap_count, strict_eligible_count,
                    candidate_count, target_count, top30_evidence,
                    selection_policy, data_quality, evidence_fingerprint,
                    created_by, automatic_execution_allowed
                ) values (
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, 8, %s,
                    %s, %s, %s,
                    %s, false
                )
                """,
                (
                    pool_id,
                    freeze_id,
                    gate_id,
                    screener_run_id,
                    source["factor_trade_date"],
                    source["factor_trade_date"],
                    source["signal_available_date"],
                    POLICY_VERSION,
                    strict_overlap_count,
                    strict_eligible_count,
                    len(candidates),
                    Jsonb(_safe(top30_evidence)),
                    Jsonb(_safe(selection_policy)),
                    Jsonb(_safe(data_quality)),
                    pool_fingerprint,
                    created_by,
                ),
            )
            for index, row in enumerate(candidates, start=1):
                connection.execute(
                    """
                    insert into model_consensus_observation_item(
                        pool_id, consensus_rank, ts_code,
                        lightgbm_rank, lightgbm_percentile,
                        xgboost_rank, xgboost_percentile,
                        linear_rank, linear_percentile, linear_score,
                        consensus_score, strict_top30_overlap,
                        tradeability_eligible, restriction_reasons, evidence
                    ) values (
                        %s, %s, %s,
                        %s, %s,
                        %s, %s,
                        %s, %s, %s,
                        %s, %s,
                        true, %s, %s
                    )
                    """,
                    (
                        pool_id,
                        index,
                        row["ts_code"],
                        row["lightgbm_rank"],
                        row["lightgbm_percentile"],
                        row["xgboost_rank"],
                        row["xgboost_percentile"],
                        row["linear_rank"],
                        row["linear_percentile"],
                        row["linear_score"],
                        row["consensus_score"],
                        row["strict_top30_overlap"],
                        Jsonb(_safe(row["restriction_reasons"])),
                        Jsonb(
                            _safe(
                                {
                                    "name": row["name"],
                                    "industry": row["industry"],
                                    "factor_values": {
                                        "momentum_20": row.get("momentum_20"),
                                        "reversal_5": row.get("reversal_5"),
                                        "volatility_20": row.get("volatility_20"),
                                        "liquidity_20": row.get("liquidity_20"),
                                        "size_log_mv": row.get("size_log_mv"),
                                    },
                                }
                            )
                        ),
                    ),
                )
            connection.commit()
            return self._load_state(connection, pool_id)

    def latest(self) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select id
                from model_consensus_observation_pool
                order by factor_trade_date desc, created_at desc
                limit 1
                """
            ).fetchone()
            return self._load_state(connection, UUID(str(row["id"]))) if row else None

    def review_latest(self) -> dict[str, Any]:
        state = self.latest()
        if state is None:
            raise ModelFridayActionError("尚未形成可复核的周五收盘共识池")
        ScreenerAiReviewService(self.store).generate(
            UUID(str(state["pool"]["screener_run_id"])),
            ScreenerAiReviewRequest(target_count=state["pool"]["target_count"]),
        )
        refreshed = self.latest()
        if refreshed is None:
            raise ModelFridayActionError("AI复核完成后观察池状态丢失")
        return refreshed

    def enqueue_review_latest(self) -> dict[str, Any]:
        state = self.latest()
        if state is None:
            raise ModelFridayActionError("尚未形成可复核的周五收盘共识池")
        if state.get("ai_review") and state["ai_review"].get("status") == "succeeded":
            raise ModelFridayActionError("当前周五共识池的AI复核已经完成")
        pool_id = UUID(str(state["pool"]["id"]))
        with open_database(self.store) as connection:
            apply_migrations(connection)
            active = connection.execute(
                """
                select id, status
                from sync_job
                where job_type='model_friday_ai_review'
                  and parameters->>'pool_id'=%s
                  and status in ('queued', 'running')
                order by requested_at desc
                limit 1
                """,
                (str(pool_id),),
            ).fetchone()
            if active:
                return {
                    "job_id": active["id"],
                    "pool_id": pool_id,
                    "status": active["status"],
                }
            job_id = SyncJobRepository(connection).create_job(
                "model_friday_ai_review",
                {
                    "pool_id": str(pool_id),
                    "target_count": int(state["pool"]["target_count"]),
                    "hard_timeout_seconds": 180,
                    "automatic_execution_allowed": False,
                },
            )
            return {"job_id": job_id, "pool_id": pool_id, "status": "queued"}

    @staticmethod
    def _source_state(connection: Any) -> dict[str, Any]:
        row = connection.execute(
            """
            select run.id as model_run_id, run.data_cutoff,
                   run.parameters as run_parameters,
                   run.train_start, run.train_end,
                   run.validation_start, run.validation_end,
                   run.test_start, run.test_end, run.purge_trade_days,
                   inference.id as inference_run_id,
                   inference.factor_trade_date,
                   inference.signal_available_date,
                   inference.input_fingerprint,
                   artifact.model_version, artifact.artifact_checksum,
                   artifact.hyperparameters, artifact.feature_schema
            from model_research_run run
            join model_research_inference_run inference
              on inference.model_run_id=run.id
             and inference.status='succeeded'
            join model_research_artifact artifact
              on artifact.run_id=run.id
             and artifact.algorithm_code=%s
            where run.status='succeeded'
            order by inference.factor_trade_date desc,
                     inference.completed_at desc nulls last
            limit 1
            """,
            (PRIMARY_MODEL,),
        ).fetchone()
        if row is None:
            raise ModelFridayActionError("当前没有可冻结的LightGBM成功制品与推理批次")
        if not row.get("input_fingerprint"):
            raise ModelFridayActionError("最新模型推理缺少输入指纹，禁止冻结")
        hyperparameters = dict(row.get("hyperparameters") or {})
        training_contract = dict(hyperparameters.get("_training") or {})
        return {
            **dict(row),
            "parameters": {
                "run": dict(row.get("run_parameters") or {}),
                "lightgbm": hyperparameters,
                "feature_schema": row.get("feature_schema") or {},
            },
            "split_contract": {
                "train_start": row["train_start"],
                "train_end": row["train_end"],
                "validation_start": row["validation_start"],
                "validation_end": row["validation_end"],
                "test_start": row["test_start"],
                "test_end": row["test_end"],
                "purge_trade_days": row["purge_trade_days"],
                "historical_test_role": (row["run_parameters"] or {}).get(
                    "historical_test_role"
                ),
                "split_fingerprints": training_contract.get("split_fingerprints", {}),
                "sampling_protocol": training_contract.get("sampling_evidence", {}),
            },
        }

    @staticmethod
    def _data_quality(connection: Any, factor_date: date) -> dict[str, Any]:
        row = connection.execute(
            """
            with tradeability as (
                select *
                from tradeability_calculation_run
                where status='succeeded'
                  and governance_status='ready'
                  and readiness_passed=true
                  and requested_start<=%s
                  and requested_end>=%s
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            select
                (select count(*) from daily_bar
                 where trade_date=%s and quality_status='valid')::integer
                    as daily_bar_valid,
                (select count(*) from adjustment_factor
                 where trade_date=%s and quality_status='valid')::integer
                    as adjustment_valid,
                (select count(*) from daily_basic_metric
                 where trade_date=%s and quality_status='valid')::integer
                    as daily_basic_valid,
                (select count(*) from daily_price_limit
                 where trade_date=%s and quality_status='valid')::integer
                    as price_limit_valid,
                (select count(*) from trading_halt_event
                 where trade_date=%s and quality_status='valid')::integer
                    as halt_valid,
                (select count(*) from daily_factor_processed
                 where trade_date=%s)::integer as factor_rows,
                (select count(*) from daily_linear_factor_score
                 where trade_date=%s)::integer as linear_rows,
                (select max(announcement_date) from financial_report_metric
                 where known_at<=%s and quality_status in ('valid', 'partial'))
                    as financial_latest_announcement,
                (select eligible_research_row_count from tradeability)
                    as tradeability_eligible,
                (select id from tradeability) as tradeability_run_id,
                (select count(*) from data_quality_issue
                 where status='open' and disposition='action_required')::integer
                    as core_open_issue_count
            """,
            (
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                factor_date,
            ),
        ).fetchone()
        if row is None or row.get("tradeability_run_id") is None:
            raise ModelFridayActionError("8月14日权威可交易性快照尚未就绪")
        result = dict(row)
        result["status"] = (
            "ready"
            if int(result.get("core_open_issue_count") or 0) == 0
            and int(result.get("daily_bar_valid") or 0) > 0
            and int(result.get("adjustment_valid") or 0) > 0
            and int(result.get("daily_basic_valid") or 0) > 0
            and int(result.get("price_limit_valid") or 0) > 0
            and int(result.get("factor_rows") or 0) > 0
            and int(result.get("linear_rows") or 0) > 0
            else "blocked"
        )
        if result["status"] != "ready":
            raise ModelFridayActionError("收盘核心数据存在阻断，禁止生成周一观察池")
        return result

    @staticmethod
    def _top30_evidence(
        connection: Any,
        inference_run_id: UUID,
        factor_date: date,
    ) -> dict[str, Any]:
        rows = connection.execute(
            """
            with linear as (
                select score.ts_code, score.model_score
                from daily_linear_factor_score score
                where score.trade_date=%s
                  and score.model_version=(
                      select model_version
                      from linear_factor_model_run
                      where status='succeeded'
                      order by completed_at desc nulls last
                      limit 1
                  )
            ), latest_tradeability as (
                select id
                from tradeability_calculation_run
                where status='succeeded'
                  and governance_status='ready'
                  and readiness_passed=true
                  and requested_start<=%s
                  and requested_end>=%s
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            select score.algorithm_code, score.ts_code, security.name,
                   security.industry, score.universe_rank,
                   score.universe_percentile,
                   linear.model_score,
                   coalesce(tradeability.eligible_for_research, false)
                       as tradeability_eligible
            from daily_challenger_model_score score
            join security_master security on security.ts_code=score.ts_code
            left join linear on linear.ts_code=score.ts_code
            left join latest_tradeability latest on true
            left join daily_tradeability_snapshot tradeability
              on tradeability.calculation_run_id=latest.id
             and tradeability.trade_date=%s
             and tradeability.ts_code=score.ts_code
            where score.inference_run_id=%s
              and score.algorithm_code in (%s, %s)
              and score.universe_rank<=%s
            order by score.algorithm_code, score.universe_rank
            """,
            (
                factor_date,
                factor_date,
                factor_date,
                factor_date,
                inference_run_id,
                PRIMARY_MODEL,
                AUXILIARY_MODEL,
                STRICT_TOP_N,
            ),
        ).fetchall()
        by_model = {
            code: [
                {
                    "rank": int(item["universe_rank"]),
                    "ts_code": item["ts_code"],
                    "name": item["name"],
                    "industry": item["industry"],
                    "percentile": item["universe_percentile"],
                    "linear_score": item["model_score"],
                    "tradeability_eligible": bool(item["tradeability_eligible"]),
                }
                for item in rows
                if item["algorithm_code"] == code
            ]
            for code in (PRIMARY_MODEL, AUXILIARY_MODEL)
        }
        lightgbm_codes = {item["ts_code"] for item in by_model[PRIMARY_MODEL]}
        xgboost_codes = {item["ts_code"] for item in by_model[AUXILIARY_MODEL]}
        overlap = lightgbm_codes & xgboost_codes
        row_by_code = {item["ts_code"]: item for item in rows}
        eligible = {
            code
            for code in overlap
            if float(row_by_code[code].get("model_score") or 0) > 0
            and bool(row_by_code[code].get("tradeability_eligible"))
        }
        return {
            "lightgbm_top30": by_model[PRIMARY_MODEL],
            "xgboost_top30": by_model[AUXILIARY_MODEL],
            "strict_overlap_count": len(overlap),
            "strict_eligible_count": len(eligible),
            "strict_overlap_codes": sorted(overlap),
            "strict_eligible_codes": sorted(eligible),
        }

    @staticmethod
    def _consensus_candidates(
        connection: Any,
        inference_run_id: UUID,
        factor_date: date,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            with lightgbm as (
                select ts_code, universe_rank as lightgbm_rank,
                       universe_percentile as lightgbm_percentile
                from daily_challenger_model_score
                where inference_run_id=%s and algorithm_code=%s
            ), xgboost as (
                select ts_code, universe_rank as xgboost_rank,
                       universe_percentile as xgboost_percentile
                from daily_challenger_model_score
                where inference_run_id=%s and algorithm_code=%s
            ), linear as (
                select score.ts_code, score.model_score,
                       row_number() over (
                           order by score.model_score desc, score.ts_code
                       )::integer as linear_rank,
                       (percent_rank() over (
                           order by score.model_score asc
                       ) * 100)::numeric(12,8) as linear_percentile
                from daily_linear_factor_score score
                where score.trade_date=%s
                  and score.model_version=(
                      select model_version
                      from linear_factor_model_run
                      where status='succeeded'
                      order by completed_at desc nulls last
                      limit 1
                  )
            ), latest_tradeability as (
                select id
                from tradeability_calculation_run
                where status='succeeded'
                  and governance_status='ready'
                  and readiness_passed=true
                  and requested_start<=%s
                  and requested_end>=%s
                order by completed_at desc nulls last, started_at desc
                limit 1
            )
            select security.ts_code, security.name, security.industry,
                   lightgbm.lightgbm_rank,
                   lightgbm.lightgbm_percentile,
                   xgboost.xgboost_rank, xgboost.xgboost_percentile,
                   linear.linear_rank, linear.linear_percentile,
                   linear.model_score as linear_score,
                   round((lightgbm.lightgbm_percentile
                         + xgboost.xgboost_percentile
                         + linear.linear_percentile) / 3, 8)
                       as consensus_score,
                   (lightgbm.lightgbm_rank<=%s
                    and xgboost.xgboost_rank<=%s) as strict_top30_overlap,
                   tradeability.restriction_reasons,
                   processed.momentum_20_neutralized as momentum_20,
                   processed.reversal_5_neutralized as reversal_5,
                   processed.volatility_20_neutralized as volatility_20,
                   processed.liquidity_20_neutralized as liquidity_20,
                   processed.size_log_mv_neutralized as size_log_mv
            from lightgbm
            join xgboost using(ts_code)
            join linear using(ts_code)
            join security_master security using(ts_code)
            join daily_factor_processed processed
              on processed.ts_code=security.ts_code
             and processed.trade_date=%s
            join latest_tradeability latest on true
            join daily_tradeability_snapshot tradeability
              on tradeability.calculation_run_id=latest.id
             and tradeability.trade_date=%s
             and tradeability.ts_code=security.ts_code
            where lightgbm.lightgbm_rank<=%s
              and xgboost.xgboost_rank<=%s
              and linear.model_score>0
              and tradeability.eligible_for_research=true
            order by consensus_score desc,
                     lightgbm.lightgbm_rank+xgboost.xgboost_rank,
                     security.ts_code
            limit %s
            """,
            (
                inference_run_id,
                PRIMARY_MODEL,
                inference_run_id,
                AUXILIARY_MODEL,
                factor_date,
                factor_date,
                factor_date,
                STRICT_TOP_N,
                STRICT_TOP_N,
                factor_date,
                factor_date,
                EXTENDED_TOP_N,
                EXTENDED_TOP_N,
                SOURCE_LIMIT,
            ),
        ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _load_state(connection: Any, pool_id: UUID) -> dict[str, Any]:
        row = connection.execute(
            """
            select pool.*, snapshot.model_run_id, snapshot.inference_run_id,
                   snapshot.algorithm_code, snapshot.model_version,
                   snapshot.artifact_checksum, snapshot.data_cutoff,
                   snapshot.parameters, snapshot.split_contract,
                   snapshot.input_fingerprint,
                   snapshot.evidence_fingerprint as freeze_fingerprint,
                   snapshot.freeze_reason, snapshot.created_at as frozen_at,
                   gate.gate_status, gate.passed_count, gate.failed_count,
                   gate.insufficient_count, gate.criteria, gate.next_action,
                   gate.evidence_fingerprint as gate_fingerprint,
                   gate.captured_at
            from model_consensus_observation_pool pool
            join model_research_freeze_snapshot snapshot
              on snapshot.id=pool.freeze_snapshot_id
            join model_promotion_gate_snapshot gate
              on gate.id=pool.gate_snapshot_id
            where pool.id=%s
            """,
            (pool_id,),
        ).fetchone()
        if row is None:
            raise ModelFridayActionError("周五收盘观察池不存在")
        items = connection.execute(
            """
            select item.*, security.name, security.industry
            from model_consensus_observation_item item
            join security_master security on security.ts_code=item.ts_code
            where item.pool_id=%s
            order by item.consensus_rank
            """,
            (pool_id,),
        ).fetchall()
        review = connection.execute(
            """
            select *
            from screener_ai_review_run
            where screener_run_id=%s
            order by completed_at desc
            limit 1
            """,
            (row["screener_run_id"],),
        ).fetchone()
        review_items: list[dict[str, Any]] = []
        if review:
            review_items = [
                dict(item)
                for item in connection.execute(
                    """
                    select review_item.*, security.name, security.industry
                    from screener_ai_review_item review_item
                    join security_master security
                      on security.ts_code=review_item.ts_code
                    where review_item.review_run_id=%s
                    order by review_item.review_rank nulls last,
                             review_item.original_rank
                    """,
                    (review["id"],),
                ).fetchall()
            ]
        return {
            "freeze": {
                "id": row["freeze_snapshot_id"],
                "model_run_id": row["model_run_id"],
                "inference_run_id": row["inference_run_id"],
                "algorithm_code": row["algorithm_code"],
                "model_version": row["model_version"],
                "artifact_checksum": str(row["artifact_checksum"]).strip(),
                "data_cutoff": row["data_cutoff"],
                "factor_trade_date": row["factor_trade_date"],
                "signal_available_date": row["signal_available_date"],
                "parameters": row["parameters"],
                "split_contract": row["split_contract"],
                "input_fingerprint": str(row["input_fingerprint"]).strip(),
                "evidence_fingerprint": str(row["freeze_fingerprint"]).strip(),
                "freeze_reason": row["freeze_reason"],
                "frozen_at": row["frozen_at"],
            },
            "gate": {
                "id": row["gate_snapshot_id"],
                "status": row["gate_status"],
                "passed_count": row["passed_count"],
                "failed_count": row["failed_count"],
                "insufficient_count": row["insufficient_count"],
                "criteria": row["criteria"],
                "next_action": row["next_action"],
                "evidence_fingerprint": str(row["gate_fingerprint"]).strip(),
                "captured_at": row["captured_at"],
            },
            "pool": {
                "id": row["id"],
                "screener_run_id": row["screener_run_id"],
                "as_of_date": row["as_of_date"],
                "factor_trade_date": row["factor_trade_date"],
                "signal_available_date": row["signal_available_date"],
                "policy_version": row["policy_version"],
                "strict_overlap_count": row["strict_overlap_count"],
                "strict_eligible_count": row["strict_eligible_count"],
                "candidate_count": row["candidate_count"],
                "target_count": row["target_count"],
                "top30_evidence": row["top30_evidence"],
                "selection_policy": row["selection_policy"],
                "data_quality": row["data_quality"],
                "evidence_fingerprint": str(row["evidence_fingerprint"]).strip(),
                "created_at": row["created_at"],
            },
            "items": [dict(item) for item in items],
            "ai_review": (
                {
                    **dict(review),
                    "candidate_fingerprint": (
                        str(review["candidate_fingerprint"]).strip()
                        if review.get("candidate_fingerprint")
                        else None
                    ),
                    "evidence_hash": str(review["evidence_hash"]).strip(),
                    "output_hash": (
                        str(review["output_hash"]).strip()
                        if review.get("output_hash")
                        else None
                    ),
                    "items": review_items,
                }
                if review
                else None
            ),
            "automatic_execution_allowed": False,
            "boundary": (
                "该快照只形成周一人工观察池。严格Top30交集和扩展Top100共识分开披露；"
                "AI只能压缩证据清单，不能生成买卖、仓位、价格或订单指令。"
            ),
        }
