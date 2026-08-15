from __future__ import annotations

from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .manual_trading_service import ManualTradingService
from .migrations import apply_migrations
from .model_friday_action_service import ModelFridayActionService
from .persistence import governed_json_value
from .research_asset_governance_service import canonical_fingerprint

ACCEPTANCE_POLICY_VERSION = "jz-v15-v14-six-criterion-acceptance-v1.0"
RANK_IC_DEGRADATION_TOLERANCE = -0.005
TURNOVER_INCREASE_LIMIT = 1.10


class ModelMondayFreezeError(RuntimeError):
    """Raised when the Monday evidence package cannot be frozen truthfully."""


def _json(value: Any) -> Any:
    return governed_json_value(value)


def _number(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def _dedupe(values: list[Any]) -> list[str]:
    return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


class ModelMondayFreezeService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def state(self) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            return self._state(connection)

    def finalize(self, *, created_by: str) -> dict[str, Any]:
        friday = ModelFridayActionService(self.store).latest()
        if friday is None:
            raise ModelMondayFreezeError("周五收盘三模型共识池尚未形成")
        review = friday.get("ai_review")
        if not review or review.get("status") != "succeeded":
            raise ModelMondayFreezeError("AI二次复核尚未成功完成，禁止冻结周一名单")
        retained = sorted(
            (
                dict(item)
                for item in review.get("items") or []
                if item.get("decision") == "retain" and item.get("review_rank") is not None
            ),
            key=lambda item: int(item["review_rank"]),
        )[:8]
        if not 5 <= len(retained) <= 8:
            raise ModelMondayFreezeError("AI保留名单必须为5至8只，禁止填充或截断为虚假名单")

        manual = ManualTradingService(self.store)
        overview = manual.overview()
        risk = manual.position_risk_manager()

        with open_database(self.store) as connection:
            apply_migrations(connection)
            experiment = connection.execute(
                """
                select * from model_v15_label_experiment
                where status='succeeded'
                order by completed_at desc nulls last, requested_at desc
                limit 1
                """
            ).fetchone()
            if experiment is None or not experiment.get("result_summary"):
                raise ModelMondayFreezeError("V1.5验收证据不完整，禁止形成放行结论")

            acceptance = connection.execute(
                """
                select * from model_v15_acceptance_snapshot
                where experiment_id=%s
                """,
                (experiment["id"],),
            ).fetchone()
            if acceptance is None:
                assessment = self.assess(
                    dict(experiment["result_summary"]),
                    friday.get("gate") or {},
                )
                acceptance_id = uuid4()
                acceptance_fingerprint = canonical_fingerprint(
                    {
                        "policy_version": ACCEPTANCE_POLICY_VERSION,
                        "experiment_id": experiment["id"],
                        "base_artifact_checksum": str(
                            experiment["base_artifact_checksum"]
                        ).strip(),
                        "candidate_artifact_checksum": str(
                            experiment["artifact_checksum"]
                        ).strip(),
                        **assessment,
                    }
                )
                acceptance = connection.execute(
                    """
                    insert into model_v15_acceptance_snapshot(
                        id, experiment_id, policy_version, comparison_windows,
                        criteria, passed_count, failed_count, insufficient_count,
                        decision, disposition, evidence_fingerprint, created_by
                    ) values (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s, %s
                    ) returning *
                    """,
                    (
                        acceptance_id,
                        experiment["id"],
                        ACCEPTANCE_POLICY_VERSION,
                        Jsonb(_json(assessment["comparison_windows"])),
                        Jsonb(_json(assessment["criteria"])),
                        assessment["passed_count"],
                        assessment["failed_count"],
                        assessment["insufficient_count"],
                        assessment["decision"],
                        assessment["disposition"],
                        acceptance_fingerprint,
                        created_by,
                    ),
                ).fetchone()
                assert acceptance is not None

            existing = connection.execute(
                """
                select * from monday_research_freeze
                where acceptance_snapshot_id=%s
                """,
                (acceptance["id"],),
            ).fetchone()
            if existing is None:
                model_versions = self._model_versions(connection, friday)
                readiness = dict(overview.get("operational_readiness") or {})
                readiness_items = list(readiness.get("items") or [])
                blockers = [
                    item
                    for item in readiness_items
                    if item.get("blocking") and item.get("status") != "passed"
                ]
                risk_budget = {
                    "observable_nav_cny": risk.get("observable_nav_cny"),
                    "suggested_total_position_min_rate": risk.get(
                        "suggested_position_min_rate"
                    ),
                    "suggested_total_position_max_rate": risk.get(
                        "suggested_position_max_rate"
                    ),
                    "hard_total_position_limit_rate": risk.get(
                        "total_position_limit_rate"
                    ),
                    "single_position_limit_rate": risk.get(
                        "single_position_limit_rate"
                    ),
                    "industry_position_limit_rate": risk.get(
                        "industry_position_limit_rate"
                    ),
                    "per_trade_risk_budget_rate": risk.get(
                        "per_trade_risk_budget_rate"
                    ),
                    "per_trade_risk_budget_cny": risk.get(
                        "per_trade_risk_budget_cny"
                    ),
                    "automatic_order_allowed": False,
                    "boundary": "风险预算只约束人工决策；不生成、路由或提交订单。",
                }
                data_cutoffs = {
                    "authority_close_date": friday["pool"]["as_of_date"],
                    "factor_trade_date": friday["pool"]["factor_trade_date"],
                    "signal_available_date": friday["pool"]["signal_available_date"],
                    "lightgbm_training_data_cutoff": friday["freeze"]["data_cutoff"],
                    "ai_review_completed_at": review.get("completed_at"),
                    "policy_evidence_status": review.get("policy_evidence_status"),
                }
                observation_mode = (
                    "v15_manual_observation"
                    if acceptance["decision"] == "accepted_for_manual_observation"
                    else "three_model_consensus_only"
                )
                freeze_id = uuid4()
                freeze_fingerprint = canonical_fingerprint(
                    {
                        "acceptance_fingerprint": str(
                            acceptance["evidence_fingerprint"]
                        ).strip(),
                        "source_pool_fingerprint": friday["pool"][
                            "evidence_fingerprint"
                        ],
                        "ai_review_output_hash": review.get("output_hash"),
                        "observation_date": friday["pool"]["signal_available_date"],
                        "observation_mode": observation_mode,
                        "model_versions": model_versions,
                        "data_cutoffs": data_cutoffs,
                        "risk_budget": risk_budget,
                        "retained_codes": [item["ts_code"] for item in retained],
                    }
                )
                existing = connection.execute(
                    """
                    insert into monday_research_freeze(
                        id, acceptance_snapshot_id, source_pool_id,
                        ai_review_run_id, observation_date, observation_mode,
                        model_versions, data_cutoffs, risk_budget, readiness,
                        candidate_count, evidence_fingerprint, created_by
                    ) values (
                        %s, %s, %s,
                        %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s
                    ) returning *
                    """,
                    (
                        freeze_id,
                        acceptance["id"],
                        friday["pool"]["id"],
                        review["id"],
                        friday["pool"]["signal_available_date"],
                        observation_mode,
                        Jsonb(_json(model_versions)),
                        Jsonb(_json(data_cutoffs)),
                        Jsonb(_json(risk_budget)),
                        Jsonb(
                            _json(
                                {
                                    "ready_for_manual_pilot": readiness.get(
                                        "ready_for_manual_pilot", False
                                    ),
                                    "passed_count": readiness.get("passed_count", 0),
                                    "total_count": readiness.get("total_count", 0),
                                    "blocking_items": blockers,
                                    "remaining_actions": [
                                        "周一盘前人工确认券商可用资金",
                                        "周一盘前人工确认当日候选证据冻结",
                                        "每笔提交前读取5分钟内TDX优先行情并执行预检",
                                    ],
                                }
                            )
                        ),
                        len(retained),
                        freeze_fingerprint,
                        created_by,
                    ),
                ).fetchone()
                assert existing is not None

                source_items = {
                    item["ts_code"]: item for item in friday.get("items") or []
                }
                for item in retained:
                    source = source_items.get(item["ts_code"])
                    if source is None:
                        raise ModelMondayFreezeError(
                            f"AI保留项{item['ts_code']}未绑定原始三模型共识证据"
                        )
                    opposing = _dedupe(
                        list(item.get("negative_evidence") or [])
                        + list(item.get("conflicts") or [])
                    )
                    risks = _dedupe(
                        list(source.get("restriction_reasons") or [])
                        + list(item.get("negative_evidence") or [])
                        + list(item.get("missing_evidence") or [])
                        + (
                            ["AI复核置信度不是high，周一必须加强人工核验"]
                            if item.get("confidence") != "high"
                            else []
                        )
                    )
                    connection.execute(
                        """
                        insert into monday_research_freeze_item(
                            freeze_id, observation_rank, ts_code, name, industry,
                            selection_reason, opposing_evidence, risk_items,
                            data_cutoff, model_evidence
                        ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            freeze_id,
                            int(item["review_rank"]),
                            item["ts_code"],
                            item["name"],
                            item.get("industry"),
                            item.get("rationale") or "三模型共识后经AI证据复核保留",
                            Jsonb(opposing),
                            Jsonb(risks),
                            Jsonb(_json(data_cutoffs)),
                            Jsonb(
                                _json(
                                    {
                                        "consensus_rank": source["consensus_rank"],
                                        "lightgbm_rank": source["lightgbm_rank"],
                                        "lightgbm_percentile": source[
                                            "lightgbm_percentile"
                                        ],
                                        "xgboost_rank": source["xgboost_rank"],
                                        "xgboost_percentile": source[
                                            "xgboost_percentile"
                                        ],
                                        "linear_rank": source["linear_rank"],
                                        "linear_percentile": source[
                                            "linear_percentile"
                                        ],
                                        "linear_score": source["linear_score"],
                                        "ai_confidence": item.get("confidence"),
                                        "ai_evidence_references": item.get(
                                            "evidence_references"
                                        )
                                        or [],
                                    }
                                )
                            ),
                        ),
                    )
            connection.commit()
            state = self._state(connection)
            if state is None:
                raise ModelMondayFreezeError("周一冻结快照写入后无法读取")
            return state

    @staticmethod
    def assess(
        summary: dict[str, Any],
        friday_gate: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        windows = {
            "validation": dict(summary.get("validation") or {}),
            "historical_replay": dict(
                summary.get("historical_replay_diagnostic") or {}
            ),
        }

        def metric(window: str, key: str) -> dict[str, float | None]:
            item = dict(windows[window].get(key) or {})
            return {
                "v14": _number(item.get("v14")),
                "v15": _number(item.get("v15")),
                "delta": _number(item.get("delta")),
            }

        validation_spread = metric("validation", "mean_top_bottom_spread")
        replay_spread = metric("historical_replay", "mean_top_bottom_spread")
        cost = {
            name: metric(name, "mean_top20_return_after_cost_proxy")
            for name in windows
        }
        rank_ic = {name: metric(name, "mean_rank_ic") for name in windows}
        turnover = {
            name: metric(name, "five_day_top20_turnover_proxy")
            for name in windows
        }
        spread = {
            "validation": validation_spread,
            "historical_replay": replay_spread,
        }
        spread_flip = bool(
            replay_spread["v14"] is not None
            and replay_spread["v15"] is not None
            and replay_spread["v14"] < 0
            and replay_spread["v15"] > 0
        )
        proxy_cost_improved = sum(
            item["delta"] is not None and item["delta"] > 0 for item in cost.values()
        )
        rank_protected = sum(
            item["delta"] is not None
            and item["delta"] >= RANK_IC_DEGRADATION_TOLERANCE
            for item in rank_ic.values()
        )
        turnover_controlled = sum(
            item["v14"] is not None
            and item["v15"] is not None
            and item["v15"] <= item["v14"] * TURNOVER_INCREASE_LIMIT
            for item in turnover.values()
        )
        def jointly_passes(name: str) -> bool:
            spread_delta = spread[name]["delta"]
            cost_delta = cost[name]["delta"]
            rank_delta = rank_ic[name]["delta"]
            return bool(
                spread_delta is not None
                and spread_delta > 0
                and cost_delta is not None
                and cost_delta > 0
                and rank_delta is not None
                and rank_delta >= RANK_IC_DEGRADATION_TOLERANCE
            )

        jointly_improved = sum(jointly_passes(name) for name in windows)
        v14_drawdown = None
        for item in (friday_gate or {}).get("criteria") or []:
            if item.get("key") == "maximum_drawdown":
                v14_drawdown = item.get("observed")
                break
        criteria = [
            {
                "key": "top_bottom_negative_to_positive",
                "label": "Top-Bottom分层收益由负转正",
                "status": "passed" if spread_flip else "failed",
                "observed": (
                    f"历史回放 {replay_spread['v14']:.4%} → {replay_spread['v15']:.4%}"
                    if replay_spread["v14"] is not None
                    and replay_spread["v15"] is not None
                    else "证据缺失"
                ),
                "threshold": "V1.4<0 且 V1.5>0",
                "detail": "只确认历史回放的负转正事实，不抵消验证窗口退化。",
            },
            {
                "key": "cost_after_active_return",
                "label": "成本后主动收益改善",
                "status": "insufficient",
                "observed": f"Top20成本后绝对收益代理改善 {proxy_cost_improved}/2 窗",
                "threshold": "同基准主动收益在2/2窗口改善",
                "detail": (
                    "当前实验只有成本后Top20绝对收益代理，没有V1.5同基准组合净值，"
                    "禁止冒充主动收益。"
                ),
            },
            {
                "key": "rank_ic_protection",
                "label": "RankIC没有明显退化",
                "status": "passed" if rank_protected == 2 else "failed",
                "observed": (
                    f"保护 {rank_protected}/2 窗；"
                    f"容忍下限 {RANK_IC_DEGRADATION_TOLERANCE:+.3f}"
                ),
                "threshold": "两窗RankIC下降均不低于-0.005",
                "detail": "验证与历史回放RankIC均明显下降，顶部细分标签没有守住排序质量。",
            },
            {
                "key": "maximum_drawdown",
                "label": "最大回撤高于-15%",
                "status": "insufficient",
                "observed": f"V1.4 {v14_drawdown or '已有证据'}；V1.5组合净值未生成",
                "threshold": ">=-15%",
                "detail": "V1.5未形成同成本组合净值，不能用重叠20日远期收益代理回撤。",
            },
            {
                "key": "turnover_not_increased",
                "label": "换手没有显著增加",
                "status": "passed" if turnover_controlled == 2 else "failed",
                "observed": f"受控 {turnover_controlled}/2 窗",
                "threshold": "两窗均<=V1.4的110%",
                "detail": "这里只使用冻结实验的5日Top20换手代理。",
            },
            {
                "key": "multiple_window_consistency",
                "label": "改善同时出现在多个窗口",
                "status": "passed" if jointly_improved >= 2 else "failed",
                "observed": f"经济改善且RankIC受保护 {jointly_improved}/2 窗",
                "threshold": "2/2窗口同时满足",
                "detail": "历史回放的经济代理改善伴随RankIC退化；验证窗口经济与RankIC均未改善。",
            },
        ]
        passed = sum(item["status"] == "passed" for item in criteria)
        failed = sum(item["status"] == "failed" for item in criteria)
        insufficient = sum(item["status"] == "insufficient" for item in criteria)
        accepted = failed == 0 and insufficient == 0
        return {
            "comparison_windows": {
                "validation": {
                    "role": "predeclared_validation",
                    "spread": validation_spread,
                    "cost_proxy": cost["validation"],
                    "rank_ic": rank_ic["validation"],
                    "turnover_proxy": turnover["validation"],
                },
                "historical_replay": {
                    "role": "already_observed_diagnostic",
                    "spread": replay_spread,
                    "cost_proxy": cost["historical_replay"],
                    "rank_ic": rank_ic["historical_replay"],
                    "turnover_proxy": turnover["historical_replay"],
                },
            },
            "criteria": criteria,
            "passed_count": passed,
            "failed_count": failed,
            "insufficient_count": insufficient,
            "decision": (
                "accepted_for_manual_observation"
                if accepted
                else "rejected_consensus_only"
            ),
            "disposition": (
                "冻结V1.5候选，仅进入周一人工实操观察，不宣称正式晋级。"
                if accepted
                else "V1.5停止继续调参；周一仅使用三模型共识池，不以LightGBM单模型决策。"
            ),
        }

    @staticmethod
    def _model_versions(connection: Any, friday: dict[str, Any]) -> dict[str, Any]:
        rows = connection.execute(
            """
            select algorithm_code, model_version
            from daily_challenger_model_score
            where inference_run_id=%s
            group by algorithm_code, model_version
            order by algorithm_code
            """,
            (friday["freeze"]["inference_run_id"],),
        ).fetchall()
        linear = connection.execute(
            """
            select model_version, train_end, completed_at
            from linear_factor_model_run
            where status='succeeded'
            order by completed_at desc nulls last
            limit 1
            """
        ).fetchone()
        versions = {row["algorithm_code"]: row["model_version"] for row in rows}
        return {
            "lightgbm_primary": versions.get("lightgbm_lambdarank"),
            "xgboost_auxiliary": versions.get("xgboost_ranker"),
            "linear_factor_baseline": linear["model_version"] if linear else None,
            "linear_train_end": linear["train_end"] if linear else None,
            "ai_evidence_reviewer": {
                "model_id": friday["ai_review"].get("model_id"),
                "prompt_version": friday["ai_review"].get("prompt_version"),
                "decision_role": "evidence_review_only",
            },
            "v15_candidate": "rejected_by_fixed_acceptance",
        }

    @staticmethod
    def _state(connection: Any) -> dict[str, Any] | None:
        row = connection.execute(
            """
            select monday_snapshot.*, acceptance.experiment_id,
                   acceptance.policy_version, acceptance.comparison_windows,
                   acceptance.criteria, acceptance.passed_count,
                   acceptance.failed_count, acceptance.insufficient_count,
                   acceptance.decision, acceptance.disposition,
                   acceptance.evidence_fingerprint as acceptance_fingerprint,
                   acceptance.created_at as accepted_at
            from monday_research_freeze monday_snapshot
            join model_v15_acceptance_snapshot acceptance
              on acceptance.id=monday_snapshot.acceptance_snapshot_id
            order by monday_snapshot.observation_date desc,
                     monday_snapshot.created_at desc
            limit 1
            """
        ).fetchone()
        if row is None:
            return None
        items = connection.execute(
            """
            select * from monday_research_freeze_item
            where freeze_id=%s
            order by observation_rank
            """,
            (row["id"],),
        ).fetchall()
        return {
            "acceptance": {
                "id": row["acceptance_snapshot_id"],
                "experiment_id": row["experiment_id"],
                "policy_version": row["policy_version"],
                "comparison_windows": row["comparison_windows"],
                "criteria": row["criteria"],
                "passed_count": row["passed_count"],
                "failed_count": row["failed_count"],
                "insufficient_count": row["insufficient_count"],
                "decision": row["decision"],
                "disposition": row["disposition"],
                "evidence_fingerprint": str(row["acceptance_fingerprint"]).strip(),
                "created_at": row["accepted_at"],
            },
            "freeze": {
                "id": row["id"],
                "source_pool_id": row["source_pool_id"],
                "ai_review_run_id": row["ai_review_run_id"],
                "observation_date": row["observation_date"],
                "observation_mode": row["observation_mode"],
                "model_versions": row["model_versions"],
                "data_cutoffs": row["data_cutoffs"],
                "risk_budget": row["risk_budget"],
                "readiness": row["readiness"],
                "candidate_count": row["candidate_count"],
                "evidence_fingerprint": str(row["evidence_fingerprint"]).strip(),
                "created_by": row["created_by"],
                "created_at": row["created_at"],
                "intraday_model_changes_allowed": False,
                "automatic_execution_allowed": False,
            },
            "items": [dict(item) for item in items],
            "boundary": (
                "周一盘中不得改模型、参数、排序口径、观察池或风险预算；"
                "该快照只支持人工研究，券商资金确认、盘前候选确认和逐笔预检仍须人工完成。"
            ),
        }
