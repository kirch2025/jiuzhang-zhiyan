from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

PRIMARY_MODEL = "lightgbm_lambdarank"
PROMOTION_MINIMUM_WINDOWS = 3
PROMOTION_MINIMUM_POSITIVE_ACTIVE_RATIO = Decimal("0.666667")
PROMOTION_MAXIMUM_DRAWDOWN = Decimal("-0.15")
PROMOTION_MAXIMUM_TURNOVER_MULTIPLE = Decimal("1.10")


class UnifiedModelEvidenceService:
    """Build one read-only model/evidence contract shared by every research workspace."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def current(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            return self._snapshot(connection)

    @classmethod
    def _snapshot(cls, connection: Any) -> dict[str, Any]:
        tracks = connection.execute(
            """
            select algorithm_code, algorithm_name, role, research_status
            from model_research_track
            order by algorithm_code
            """
        ).fetchall()
        latest_run = connection.execute(
            """
            select id, status, assessment, data_cutoff
            from model_research_run
            order by completed_at desc nulls last, requested_at desc
            limit 1
            """
        ).fetchone()
        model_results = (
            connection.execute(
                """
                select algorithm_code, model_version, status, verdict, metrics
                from model_research_model_result
                where run_id=%s
                order by algorithm_code
                """,
                (latest_run["id"],),
            ).fetchall()
            if latest_run
            else []
        )
        artifacts = (
            connection.execute(
                """
                select algorithm_code, model_version, lifecycle_status
                from model_research_artifact
                where run_id=%s
                order by algorithm_code
                """,
                (latest_run["id"],),
            ).fetchall()
            if latest_run
            else []
        )
        latest_inference = connection.execute(
            """
            select status, factor_trade_date, coverage_ratio
            from model_research_inference_run
            order by completed_at desc nulls last, requested_at desc
            limit 1
            """
        ).fetchone()
        release = connection.execute(
            """
            select release_slot, release_version, model_run_id,
                   algorithm_code, artifact_checksum, effective_from
            from production_release_pointer
            where release_slot='primary_selection_model'
            """
        ).fetchone()
        linear_run = connection.execute(
            """
            select model_version, status, governance_status, validation_gate_passed
            from linear_factor_model_run
            order by completed_at desc nulls last, started_at desc
            limit 1
            """
        ).fetchone()
        comparison = connection.execute(
            """
            select id, evaluation_start, evaluation_end, status, comparison_version
            from backtest_model_comparison_batch
            order by completed_at desc nulls last, started_at desc
            limit 1
            """
        ).fetchone()
        comparison_items = (
            connection.execute(
                """
                select signal_source, total_return, benchmark_return, active_return,
                       maximum_drawdown, turnover, transaction_cost_cny,
                       point_in_time_violation_count,
                       accounting_identity_break_count
                from backtest_model_comparison_item
                where batch_id=%s
                order by signal_source
                """,
                (comparison["id"],),
            ).fetchall()
            if comparison
            else []
        )
        stability = connection.execute(
            """
            select id, source_research_model_run_id, stability_version,
                   training_end, evaluation_start, evaluation_end,
                   window_count, succeeded_window_count, assessment,
                   summary, completed_at
            from backtest_model_stability_batch
            where status='succeeded'
            order by completed_at desc
            limit 1
            """
        ).fetchone()

        result_by_code = {str(row["algorithm_code"]): row for row in model_results}
        artifact_by_code = {str(row["algorithm_code"]): row for row in artifacts}
        release_code = str(release["algorithm_code"]) if release else None
        models: list[dict[str, Any]] = []
        for track in tracks:
            code = str(track["algorithm_code"])
            result = result_by_code.get(code)
            artifact = artifact_by_code.get(code)
            if code == PRIMARY_MODEL:
                declared_role = "primary"
            elif code == "linear_factor":
                declared_role = "baseline"
            else:
                declared_role = "auxiliary"
            latest_verdict = result.get("verdict") if result else None
            model_version = result.get("model_version") if result else None
            artifact_status = artifact.get("lifecycle_status") if artifact else None
            if code == "linear_factor" and linear_run:
                latest_verdict = linear_run.get("governance_status")
                model_version = linear_run.get("model_version")
                artifact_status = "deterministic_baseline"
            models.append(
                {
                    "algorithm_code": code,
                    "algorithm_name": str(track["algorithm_name"]),
                    "declared_role": declared_role,
                    "registry_role": track["role"],
                    "research_status": track["research_status"],
                    "latest_verdict": latest_verdict,
                    "artifact_status": artifact_status,
                    "model_version": model_version,
                    "active_for_ranking": code == release_code,
                }
            )

        primary = next(item for item in models if item["algorithm_code"] == PRIMARY_MODEL)
        auxiliary = [item for item in models if item["algorithm_code"] != PRIMARY_MODEL]
        execution_status = cls._execution_status(latest_run, latest_inference)
        data_status = cls._data_status(comparison_items)
        statistical_status = cls._statistical_status(primary["latest_verdict"])
        economic_status = cls._economic_status(comparison_items)
        release_status = "released" if release_code == PRIMARY_MODEL else "not_released"
        promotion_gate = cls._promotion_gate(
            latest_run=latest_run,
            primary_result=result_by_code.get(PRIMARY_MODEL),
            stability=stability,
        )
        confidence = cls._confidence(
            release_status=release_status,
            data_status=data_status,
            statistical_status=statistical_status,
            economic_status=economic_status,
        )
        summary_parts = [
            "LightGBM研究候选" if release_status == "not_released" else "LightGBM主排序已发布",
            "统计排序证据较好" if statistical_status == "promising" else "统计证据待复核",
            "成本后经济效果尚未证明" if economic_status == "not_proven" else "成本后证据待更新",
        ]
        if economic_status == "positive":
            summary_parts[-1] = "成本后比较为正"
        summary_parts.append(
            "个人研究晋级门禁已满足"
            if promotion_gate["status"] == "eligible"
            else (
                "个人研究晋级门禁未达标"
                if promotion_gate["status"] == "not_eligible"
                else "个人研究晋级证据积累中"
            )
        )

        return {
            "generated_at": datetime.now(UTC),
            "evidence_cutoff": latest_run.get("data_cutoff") if latest_run else None,
            "factor_trade_date": (
                latest_inference.get("factor_trade_date") if latest_inference else None
            ),
            "execution_status": execution_status,
            "data_evidence_status": data_status,
            "statistical_evidence_status": statistical_status,
            "economic_evidence_status": economic_status,
            "release_status": release_status,
            "confidence": confidence,
            "summary": " · ".join(summary_parts),
            "primary_model": primary,
            "auxiliary_models": auxiliary,
            "comparison": {
                "batch_id": comparison.get("id") if comparison else None,
                "evaluation_start": comparison.get("evaluation_start") if comparison else None,
                "evaluation_end": comparison.get("evaluation_end") if comparison else None,
                "comparison_version": comparison.get("comparison_version") if comparison else None,
                "status": comparison.get("status") if comparison else None,
                "items": list(comparison_items),
            },
            "promotion_gate": promotion_gate,
            "automatic_model_replacement_allowed": False,
            "automatic_execution_allowed": False,
            "usage_boundary": (
                "主模型只影响研究候选排序；XGBoost与线性因子用于独立核验、解释和显式降级。"
                "统计证据、成本后经济证据与发布权限分别表达，任何模型均不自动调仓或下单。"
            ),
        }

    @classmethod
    def _promotion_gate(
        cls,
        *,
        latest_run: dict[str, Any] | None,
        primary_result: dict[str, Any] | None,
        stability: dict[str, Any] | None,
    ) -> dict[str, Any]:
        summary = dict(stability.get("summary") or {}) if stability else {}
        model_summary = {
            str(item.get("signal_source")): item
            for item in summary.get("model_summary", [])
            if isinstance(item, dict)
        }
        primary = model_summary.get(PRIMARY_MODEL, {})
        baseline = model_summary.get("linear_factor", {})
        test_metrics = (
            dict(primary_result.get("metrics") or {}).get("test", {})
            if primary_result
            else {}
        )
        window_count = int(stability.get("window_count") or 0) if stability else 0
        succeeded_window_count = (
            int(stability.get("succeeded_window_count") or 0) if stability else 0
        )
        current_model_run_matched = bool(
            latest_run
            and stability
            and str(stability.get("source_research_model_run_id"))
            == str(latest_run.get("id"))
        )

        criteria: list[dict[str, Any]] = []

        def add(
            key: str,
            label: str,
            status: str,
            observed: Any,
            threshold: str,
            detail: str,
        ) -> None:
            criteria.append(
                {
                    "key": key,
                    "label": label,
                    "status": status,
                    "observed": observed,
                    "threshold": threshold,
                    "detail": detail,
                }
            )

        add(
            "current_frozen_run",
            "当前冻结模型",
            "passed" if current_model_run_matched else "insufficient",
            current_model_run_matched,
            "稳定性批次必须绑定当前研究模型运行",
            "旧模型窗口只能作为历史参考，不能替当前制品晋级。",
        )
        add(
            "nonoverlap_windows",
            "非重叠窗口",
            "passed" if succeeded_window_count >= PROMOTION_MINIMUM_WINDOWS else "insufficient",
            succeeded_window_count,
            f">={PROMOTION_MINIMUM_WINDOWS}个成功窗口",
            "至少覆盖三个独立窗口，避免单一行情阶段决定结论。",
        )
        integrity_ready = bool(
            summary.get("integrity_ready")
            and summary.get("same_cost_and_tradeability_required")
        )
        add(
            "integrity",
            "历史时点与同成本",
            "passed" if integrity_ready else ("failed" if stability else "insufficient"),
            integrity_ready if stability else None,
            "PIT违规=0、会计恒等式破坏=0、同成本同可交易域",
            "数据完整性失败属于硬失败，不以收益结果抵消。",
        )

        positive_ratio = cls._decimal_or_none(primary.get("positive_active_ratio"))
        add(
            "positive_active_ratio",
            "正超额窗口占比",
            (
                "insufficient"
                if positive_ratio is None or window_count < PROMOTION_MINIMUM_WINDOWS
                else (
                    "passed"
                    if positive_ratio >= PROMOTION_MINIMUM_POSITIVE_ACTIVE_RATIO
                    else "failed"
                )
            ),
            positive_ratio,
            ">=66.67%",
            "成本后相对基准的正超额必须跨窗口稳定出现。",
        )
        median_active = cls._decimal_or_none(primary.get("median_active_return"))
        add(
            "median_active_return",
            "成本后超额中位数",
            (
                "insufficient"
                if median_active is None
                else ("passed" if median_active > 0 else "failed")
            ),
            median_active,
            ">0",
            "只认可统一费用和执行假设下的窗口中位数。",
        )
        beat_linear_ratio = cls._decimal_or_none(primary.get("beat_linear_ratio"))
        add(
            "beat_linear_ratio",
            "超过线性基线",
            (
                "insufficient"
                if beat_linear_ratio is None or window_count < PROMOTION_MINIMUM_WINDOWS
                else (
                    "passed"
                    if beat_linear_ratio >= PROMOTION_MINIMUM_POSITIVE_ACTIVE_RATIO
                    else "failed"
                )
            ),
            beat_linear_ratio,
            ">=66.67%窗口",
            "LightGBM必须在相同日期、可交易域和成本下超过线性基线。",
        )
        worst_drawdown = cls._decimal_or_none(primary.get("worst_maximum_drawdown"))
        add(
            "maximum_drawdown",
            "最差窗口回撤",
            (
                "insufficient"
                if worst_drawdown is None
                else (
                    "passed"
                    if worst_drawdown >= PROMOTION_MAXIMUM_DRAWDOWN
                    else "failed"
                )
            ),
            worst_drawdown,
            ">=-15%",
            "回撤约束独立于收益门槛。",
        )
        primary_turnover = cls._decimal_or_none(primary.get("median_turnover"))
        baseline_turnover = cls._decimal_or_none(baseline.get("median_turnover"))
        turnover_limit = (
            baseline_turnover * PROMOTION_MAXIMUM_TURNOVER_MULTIPLE
            if baseline_turnover is not None
            else None
        )
        add(
            "turnover_budget",
            "换手预算",
            (
                "insufficient"
                if primary_turnover is None or turnover_limit is None
                else ("passed" if primary_turnover <= turnover_limit else "failed")
            ),
            primary_turnover,
            "<=线性基线中位换手的110%",
            "避免用更激进换手换取表面排序优势。",
        )
        top_bottom_spread = cls._decimal_or_none(test_metrics.get("mean_top_bottom_spread"))
        add(
            "historical_replay_semantics",
            "历史重放语义",
            "passed",
            top_bottom_spread,
            "明确标注为已观察诊断，不冒充未触碰测试",
            "负分层收益仍是重要风险提示，但该区间已被观察，不能再作为封存测试或独立晋级证据。",
        )

        statuses = {item["status"] for item in criteria}
        gate_status = (
            "eligible"
            if statuses == {"passed"}
            else ("not_eligible" if "failed" in statuses else "observing")
        )
        return {
            "status": gate_status,
            "eligible_for_manual_release": gate_status == "eligible",
            "stability_batch_id": stability.get("id") if stability else None,
            "stability_version": stability.get("stability_version") if stability else None,
            "window_count": window_count,
            "succeeded_window_count": succeeded_window_count,
            "current_model_run_matched": current_model_run_matched,
            "criteria": criteria,
            "next_action": (
                "证据已满足个人研究的人工发布复核条件；仍需手工确认制品指纹与回滚点。"
                if gate_status == "eligible"
                else "冻结当前参数，补足绑定当前制品的三个前瞻非重叠窗口；历史重放只保留诊断含义。"
            ),
        }

    @staticmethod
    def _decimal_or_none(value: Any) -> Decimal | None:
        if value is None:
            return None
        try:
            return Decimal(str(value))
        except (ValueError, ArithmeticError):
            return None

    @staticmethod
    def _execution_status(
        latest_run: dict[str, Any] | None,
        latest_inference: dict[str, Any] | None,
    ) -> str:
        statuses = {
            str(row.get("status"))
            for row in (latest_run, latest_inference)
            if row is not None
        }
        if not statuses:
            return "unavailable"
        if "failed" in statuses:
            return "failed"
        if statuses.intersection({"queued", "running"}):
            return "running"
        return "ready" if statuses == {"succeeded"} else "unavailable"

    @staticmethod
    def _data_status(items: list[dict[str, Any]]) -> str:
        if not items:
            return "unknown"
        violations = sum(int(item["point_in_time_violation_count"] or 0) for item in items)
        breaks = sum(int(item["accounting_identity_break_count"] or 0) for item in items)
        return "ready" if violations == 0 and breaks == 0 else "blocked"

    @staticmethod
    def _statistical_status(verdict: Any) -> str:
        value = str(verdict or "").lower()
        if value == "promising":
            return "promising"
        if value == "mixed":
            return "mixed"
        if value == "weak":
            return "weak"
        return "unknown"

    @staticmethod
    def _economic_status(items: list[dict[str, Any]]) -> str:
        primary = next(
            (item for item in items if item["signal_source"] == PRIMARY_MODEL),
            None,
        )
        if primary is None or primary.get("active_return") is None:
            return "unknown"
        return (
            "positive"
            if Decimal(primary["active_return"]) > 0
            and Decimal(primary["total_return"] or 0) > 0
            else "not_proven"
        )

    @staticmethod
    def _confidence(
        *,
        release_status: str,
        data_status: str,
        statistical_status: str,
        economic_status: str,
    ) -> str:
        if (
            release_status == "released"
            and data_status == "ready"
            and statistical_status == "promising"
            and economic_status == "positive"
        ):
            return "high"
        if data_status == "ready" and statistical_status == "promising":
            return "medium"
        return "low"
