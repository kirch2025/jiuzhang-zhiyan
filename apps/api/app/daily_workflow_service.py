from __future__ import annotations

from datetime import datetime, time
from typing import Any, Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .data_repository import DataRepository
from .data_sync import FoundationSyncService
from .database import open_database
from .fundamental_factor_current_service import (
    FundamentalFactorCurrentService,
)
from .industry_leader_observation_service import IndustryLeaderObservationService
from .intraday_market_service import IntradayMarketShadowService
from .migrations import apply_migrations
from .schemas import (
    DailyWorkflowRequest,
    FoundationDataset,
    FoundationSyncRequest,
    MarketEvidenceDataset,
    MarketEvidenceSyncRequest,
)

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
MIDDAY_START = time(11, 30)
MIDDAY_END = time(13, 0)
POST_CLOSE_START = time(15, 30)
DRAGON_TIGER_READY_AT = time(18, 0)
CAPITAL_READY_AT = time(18, 15)
WorkflowJobStatus = Literal["queued", "running", "succeeded", "partial", "failed"]


class DailyWorkflowError(RuntimeError):
    pass


def _local_now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(SHANGHAI_TZ)
    if current.tzinfo is None:
        return current.replace(tzinfo=SHANGHAI_TZ)
    return current.astimezone(SHANGHAI_TZ)


def _checkpoint(
    code: str,
    name: str,
    status: str,
    detail: str,
    *,
    child_job_id: UUID | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "code": code,
        "name": name,
        "status": status,
        "detail": detail,
        "child_job_id": str(child_job_id) if child_job_id else None,
    }
    payload.update(extra or {})
    return payload


DATASET_NAMES = {
    "security_master": "证券主数据",
    "security_company_profile_snapshot": "公司资料快照",
    "trade_calendar_sse": "上交所交易日历",
    "trade_calendar_szse": "深交所交易日历",
    "daily_bar": "权威日线",
    "daily_basic": "每日指标",
    "adjustment_factor": "复权因子",
    "trading_halt": "停牌状态",
    "price_limit": "涨跌停价格",
    "st_status": "ST状态",
    "security_moneyflow_daily": "个股资金",
    "market_industry_moneyflow_daily": "行业资金",
    "market_concept_moneyflow_daily": "概念资金",
}


class DailyWorkflowService:
    """Durable, bounded orchestration for midday and post-close data work.

    The workflow is a parent ``sync_job``. Existing ingestion services remain the
    only writers for market datasets, so the workflow never invents completion or
    bypasses provider availability windows.
    """

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def prepare_job(
        self,
        request: DailyWorkflowRequest,
        *,
        now: datetime | None = None,
    ) -> tuple[UUID, WorkflowJobStatus, bool]:
        checked_at = _local_now(now)
        self._validate_window(request, checked_at)
        parameters = request.model_dump(mode="json")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select id, status, result
                from sync_job
                where job_type='daily_workflow'
                  and parameters->>'workflow_type'=%s
                  and parameters->>'target_trade_date'=%s
                order by requested_at desc, id desc
                limit 1
                """,
                (request.workflow_type, request.target_trade_date.isoformat()),
            ).fetchone()
            if row is not None:
                status = str(row["status"])
                if status in {"queued", "running", "succeeded"} and not request.force:
                    return UUID(str(row["id"])), cast(WorkflowJobStatus, status), True
                result = dict(row.get("result") or {})
                next_action_raw = result.get("next_action_at")
                next_action = (
                    datetime.fromisoformat(str(next_action_raw))
                    if next_action_raw
                    else None
                )
                due_to_resume = bool(
                    status == "partial"
                    and result.get("workflow_state") == "waiting_source"
                    and (next_action is None or checked_at >= _local_now(next_action))
                )
                automatic_retry = bool(
                    request.trigger == "automatic"
                    and (request.schedule_attempt or 1) > 1
                    and status in {"partial", "failed"}
                )
                if request.force or due_to_resume or automatic_retry:
                    connection.execute(
                        """
                        update sync_job
                        set status='queued', parameters=%s, error_message=null,
                            started_at=null, completed_at=null
                        where id=%s
                        """,
                        (Jsonb(parameters), row["id"]),
                    )
                    connection.commit()
                    return UUID(str(row["id"])), "queued", True
                return UUID(str(row["id"])), cast(WorkflowJobStatus, status), True
            try:
                job_id = DataRepository(connection).create_job(
                    "daily_workflow", parameters
                )
                return job_id, "queued", False
            except psycopg.errors.UniqueViolation:
                connection.rollback()
                concurrent = connection.execute(
                    """
                    select id, status
                    from sync_job
                    where job_type='daily_workflow'
                      and parameters->>'workflow_type'=%s
                      and parameters->>'target_trade_date'=%s
                      and status in ('queued', 'running')
                    order by requested_at desc, id desc
                    limit 1
                    """,
                    (
                        request.workflow_type,
                        request.target_trade_date.isoformat(),
                    ),
                ).fetchone()
                if concurrent is None:
                    raise
                return (
                    UUID(str(concurrent["id"])),
                    cast(WorkflowJobStatus, str(concurrent["status"])),
                    True,
                )

    def run_job(self, job_id: UUID, request: DailyWorkflowRequest) -> None:
        checked_at = _local_now()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                repository.mark_job_running(job_id)
            if request.workflow_type == "midday_snapshot":
                self._run_midday(job_id, request, checked_at)
            else:
                self._run_post_close(job_id, request, checked_at)
        except Exception as exc:
            self._complete(
                job_id,
                "failed",
                self._result(
                    request,
                    workflow_state="failed",
                    stage="failed",
                    progress=0,
                    message=f"工作流失败：{type(exc).__name__}: {str(exc)[:240]}",
                    checkpoints=[],
                ),
                error_message=str(exc)[:1200],
            )

    def _run_midday(
        self,
        job_id: UUID,
        request: DailyWorkflowRequest,
        checked_at: datetime,
    ) -> None:
        checkpoints = [
            _checkpoint("calendar", "交易日与时间窗", "succeeded", "开放交易日午间窗口已确认")
        ]
        self._progress(
            job_id,
            self._result(
                request,
                workflow_state="running",
                stage="capture_market_snapshot",
                progress=10,
                message="正在采集午间最后一笔全市场合格快照",
                checkpoints=checkpoints,
            ),
        )
        snapshot_id = IntradayMarketShadowService(store=self.store).refresh(checked_at)
        with open_database(self.store) as connection:
            row = connection.execute(
                """
                select status, coverage_ratio, valid_security_count,
                       capture_completed_at, error_summary
                from intraday_market_snapshot_run where id=%s
                """,
                (snapshot_id,),
            ).fetchone()
        if row is None or str(row["status"]) != "succeeded":
            raise DailyWorkflowError("午间快照未通过覆盖率与时间偏差门禁")
        coverage = float(row.get("coverage_ratio") or 0)
        checkpoints.append(
            _checkpoint(
                "market_snapshot",
                "全市场午间快照",
                "succeeded",
                f"覆盖率 {coverage:.1%}，有效证券 {int(row.get('valid_security_count') or 0):,} 只",
            )
        )
        checkpoints.append(
            _checkpoint(
                "scope_lock",
                "研究口径锁定",
                "succeeded",
                "仅更新盘中参考层，不写权威日线、不训练模型、不改变候选排名",
            )
        )
        self._complete(
            job_id,
            "succeeded",
            self._result(
                request,
                workflow_state="succeeded",
                stage="completed",
                progress=100,
                message="午间快照已通过门禁，可用于驾驶舱、持仓和候选叠加观察",
                checkpoints=checkpoints,
                extra={"snapshot_run_id": str(snapshot_id)},
            ),
        )

    def _run_post_close(
        self,
        job_id: UUID,
        request: DailyWorkflowRequest,
        checked_at: datetime,
    ) -> None:
        previous = self._existing_result(job_id)
        checkpoints = list(previous.get("checkpoints") or [])
        checkpoints = [item for item in checkpoints if item.get("status") == "succeeded"]
        completed_codes = {str(item.get("code")) for item in checkpoints}
        if "calendar" not in completed_codes:
            checkpoints.append(
                _checkpoint(
                    "calendar",
                    "交易日与时间窗",
                    "succeeded",
                    "目标交易日与盘后执行边界已确认",
                )
            )
        checkpoints = [
            item for item in checkpoints if item.get("code") != "external_http"
        ]
        checkpoints.append(
            _checkpoint(
                "external_http",
                "外部网络策略",
                "succeeded",
                "运行时直连放行；不做前置网络探测，按实际子任务结果验收",
            )
        )
        self._progress(
            job_id,
            self._result(
                request,
                workflow_state="running",
                stage="foundation_sync",
                progress=5,
                message="正在同步权威日线、交易状态、因子输入并推进受控研究",
                checkpoints=checkpoints,
            ),
        )

        foundation_status, foundation_id = self._ensure_foundation(request)
        foundation_diagnostics = self._job_diagnostics(foundation_id)
        checkpoints = [item for item in checkpoints if item.get("code") != "foundation"]
        checkpoints.append(
            _checkpoint(
                "foundation",
                "盘后基础同步",
                foundation_status,
                self._checkpoint_detail(
                    "权威日线与研究输入已处理",
                    foundation_diagnostics,
                ),
                child_job_id=foundation_id,
                extra=foundation_diagnostics,
            )
        )
        if foundation_status == "failed":
            raise DailyWorkflowError("盘后基础同步失败")

        if "fundamental_candidates" not in {
            str(item.get("code")) for item in checkpoints
        }:
            try:
                candidate_result = FundamentalFactorCurrentService(
                    store=self.store
                ).run()
                candidate_ready = bool(
                    candidate_result.get("read_only_observation_ready")
                )
                checkpoints.append(
                    _checkpoint(
                        "fundamental_candidates",
                        "盈利改善候选截面",
                        "succeeded" if candidate_ready else "partial",
                        (
                            "统一截止PIT候选Top50已完成，仅供人工观察"
                            if candidate_ready
                            else "当前候选已计算，但覆盖率或血缘门禁未全部通过"
                        ),
                        extra={
                            "current_run_id": candidate_result.get("run_id"),
                            "completion_percent": 100 if candidate_ready else 0,
                        },
                    )
                )
            except Exception as exc:
                checkpoints.append(
                    _checkpoint(
                        "fundamental_candidates",
                        "盈利改善候选截面",
                        "failed",
                        f"当前截面计算失败：{type(exc).__name__}: {str(exc)[:160]}",
                        extra={"completion_percent": 0},
                    )
                )

        if request.advance_research and "industry_leader_top10_weekly_draft" not in {
            str(item.get("code")) for item in checkpoints
        }:
            try:
                leader_result = IndustryLeaderObservationService(
                    store=self.store
                ).ensure_weekly_draft(
                    requested_by=f"daily_workflow:{request.trigger}"
                )
                leader_ready = (
                    leader_result.get("readiness_status") == "research_only"
                    and int(
                        dict(leader_result).get("summary", {}).get(
                            "selected_per_industry"
                        )
                        or 0
                    )
                    == 10
                )
                checkpoints.append(
                    _checkpoint(
                        "industry_leader_top10_weekly_draft",
                        "行业龙头Top10周度草稿",
                        "succeeded" if leader_ready else "partial",
                        (
                            "本周Top10观察草稿已就绪，等待人工确认启用"
                            if leader_ready
                            else "Top10草稿已计算，但覆盖率或行业数门禁未通过"
                        ),
                        extra={
                            "observation_run_id": leader_result.get("id"),
                            "completion_percent": 100 if leader_ready else 0,
                        },
                    )
                )
            except Exception as exc:
                checkpoints.append(
                    _checkpoint(
                        "industry_leader_top10_weekly_draft",
                        "行业龙头Top10周度草稿",
                        "failed",
                        f"当前截面计算失败：{type(exc).__name__}: {str(exc)[:160]}",
                        extra={"completion_percent": 0},
                    )
                )

        current_time = checked_at.timetz().replace(tzinfo=None)
        if "dragon_tiger" not in {str(item.get("code")) for item in checkpoints}:
            if current_time < DRAGON_TIGER_READY_AT:
                self._wait_for_source(
                    job_id,
                    request,
                    checkpoints,
                    progress=60,
                    stage="waiting_dragon_tiger",
                    message="基础数据已完成，等待18:00龙虎榜供应商窗口",
                    next_time=DRAGON_TIGER_READY_AT,
                )
                return
            status, child_id = self._run_evidence(
                request,
                ["dragon_tiger"],
            )
            diagnostics = self._job_diagnostics(child_id)
            checkpoints.append(
                _checkpoint(
                    "dragon_tiger",
                    "龙虎榜证据",
                    status,
                    self._checkpoint_detail("18:00盘后证据已处理", diagnostics),
                    child_job_id=child_id,
                    extra=diagnostics,
                )
            )

        if "capital" not in {str(item.get("code")) for item in checkpoints}:
            if current_time < CAPITAL_READY_AT:
                self._wait_for_source(
                    job_id,
                    request,
                    checkpoints,
                    progress=75,
                    stage="waiting_capital",
                    message="龙虎榜已处理，等待18:15资金证据供应商窗口",
                    next_time=CAPITAL_READY_AT,
                )
                return
            status, child_id = self._run_evidence(
                request,
                ["moneyflow", "industry_moneyflow", "concept_moneyflow"],
            )
            diagnostics = self._job_diagnostics(child_id)
            checkpoints.append(
                _checkpoint(
                    "capital",
                    "资金证据",
                    status,
                    self._checkpoint_detail(
                        "个股、行业与概念资金证据已处理",
                        diagnostics,
                    ),
                    child_job_id=child_id,
                    extra=diagnostics,
                )
            )

        failed_or_partial = [
            item
            for item in checkpoints
            if item.get("status") not in {"succeeded", "skipped"}
        ]
        checkpoints.append(
            _checkpoint(
                "next_morning_margin",
                "次晨两融",
                "scheduled",
                "08:45独立补齐，不计入今晚100%进度",
            )
        )
        if failed_or_partial:
            progress = self._workflow_progress(checkpoints)
            missing = self._workflow_missing_summary(failed_or_partial)
            self._complete(
                job_id,
                "partial",
                self._result(
                    request,
                    workflow_state="partial",
                    stage="completed_with_gaps",
                    progress=progress,
                    message=f"盘后核心数据可用，但{missing}；可仅补齐失败数据集",
                    checkpoints=checkpoints,
                ),
            )
            return
        self._complete(
            job_id,
            "succeeded",
            self._result(
                request,
                workflow_state="succeeded",
                stage="completed",
                progress=100,
                message=(
                    "盘后收口已完成；权威日线、盈利改善只读候选、行业龙头Top10周度草稿、"
                    "龙虎榜和资金证据已对齐"
                ),
                checkpoints=checkpoints,
            ),
        )

    def _ensure_foundation(self, request: DailyWorkflowRequest) -> tuple[str, UUID]:
        with open_database(self.store) as connection:
            existing = connection.execute(
                """
                select id, status, result from sync_job
                where job_type='foundation_sync'
                  and coalesce(result->>'daily_trade_date', parameters->>'daily_trade_date')=%s
                  and status in ('succeeded', 'partial')
                order by completed_at desc nulls last, requested_at desc
                limit 1
                """,
                (request.target_trade_date.isoformat(),),
            ).fetchone()
        if existing is not None and str(existing["status"]) == "succeeded":
            return "succeeded", UUID(str(existing["id"]))
        retry_datasets: list[FoundationDataset] | None = None
        if existing is not None and str(existing["status"]) == "partial":
            retry_datasets = [
                cast(FoundationDataset, str(item.get("dataset")))
                for item in list((existing.get("result") or {}).get("datasets") or [])
                if item.get("status") in {"failed", "partial"} and item.get("dataset")
            ]
        child_request = FoundationSyncRequest(
            daily_trade_date=request.target_trade_date,
            advance_research=request.advance_research,
            trigger=request.trigger,
            schedule_attempt=request.schedule_attempt,
            retry_datasets=retry_datasets or None,
        )
        service = FoundationSyncService(store=self.store)
        child_id = service.prepare_job(child_request)
        service.run_job(child_id, child_request)
        return self._job_status(child_id), child_id

    def _job_diagnostics(self, job_id: UUID) -> dict[str, Any]:
        with open_database(self.store) as connection:
            row = connection.execute(
                "select result, error_message from sync_job where id=%s",
                (job_id,),
            ).fetchone()
        result = dict(row.get("result") or {}) if row else {}
        datasets = list(result.get("datasets") or [])
        counted = [item for item in datasets if item.get("status") != "skipped"]
        completed = sum(item.get("status") == "succeeded" for item in counted)
        failed = [
            str(item.get("dataset"))
            for item in counted
            if item.get("status") in {"failed", "partial"} and item.get("dataset")
        ]
        error = str((row or {}).get("error_message") or result.get("error_summary") or "")
        if "ConnectError" in error:
            error_kind = "Tushare网络连接失败"
        elif "业务错误代码" in error:
            error_kind = "供应商权限或业务错误"
        elif error:
            error_kind = error[:120]
        else:
            error_kind = None
        return {
            "completed_datasets": completed,
            "total_datasets": len(counted),
            "completion_percent": (
                round(completed * 100 / len(counted)) if counted else 100
            ),
            "failed_datasets": failed,
            "error_summary": error_kind,
        }

    @staticmethod
    def _checkpoint_detail(success_text: str, diagnostics: dict[str, Any]) -> str:
        failed = list(diagnostics.get("failed_datasets") or [])
        if not failed:
            return success_text
        names = [DATASET_NAMES.get(code, code) for code in failed]
        reason = diagnostics.get("error_summary")
        suffix = f"；{reason}" if reason else ""
        return f"缺口{len(names)}项：{'、'.join(names)}{suffix}"

    @staticmethod
    def _workflow_progress(checkpoints: list[dict[str, Any]]) -> int:
        weights = {
            "calendar": 5,
            "foundation": 45,
            "fundamental_candidates": 10,
            "dragon_tiger": 15,
            "capital": 25,
        }
        earned = 0.0
        for item in checkpoints:
            weight = weights.get(str(item.get("code")), 0)
            if item.get("status") in {"succeeded", "skipped"}:
                earned += weight
            elif weight:
                earned += weight * float(item.get("completion_percent") or 0) / 100
        return min(99, max(0, round(earned)))

    @staticmethod
    def _workflow_missing_summary(checkpoints: list[dict[str, Any]]) -> str:
        missing = sum(len(item.get("failed_datasets") or []) for item in checkpoints)
        return f"仍有{missing}个数据集缺口" if missing else "仍有未完成检查点"

    def _run_evidence(
        self,
        request: DailyWorkflowRequest,
        datasets: list[MarketEvidenceDataset],
    ) -> tuple[str, UUID]:
        with open_database(self.store) as connection:
            repository = DataRepository(connection)
            existing = connection.execute(
                """
                select id from sync_job
                where job_type='market_evidence_sync'
                  and parameters->>'end_date'=%s
                  and status='succeeded'
                  and parameters->'datasets' @> %s
                order by completed_at desc nulls last, requested_at desc
                limit 1
                """,
                (request.target_trade_date.isoformat(), Jsonb(datasets)),
            ).fetchone()
            rows_ready = repository.market_evidence_rows_ready(
                request.target_trade_date,
                datasets,
            )
        if existing is not None and rows_ready:
            return "succeeded", UUID(str(existing["id"]))
        child_request = MarketEvidenceSyncRequest(
            start_date=request.target_trade_date,
            end_date=request.target_trade_date,
            max_trade_days=1,
            datasets=datasets,
            force=request.force,
            trigger=request.trigger,
            schedule_attempt=request.schedule_attempt,
        )
        service = FoundationSyncService(store=self.store)
        child_id = service.prepare_market_evidence_job(child_request)
        service.run_market_evidence_sync(child_id, child_request)
        status = self._job_status(child_id)
        if status == "succeeded":
            with open_database(self.store) as connection:
                rows_ready = DataRepository(connection).market_evidence_rows_ready(
                    request.target_trade_date,
                    datasets,
                )
            if not rows_ready:
                status = "partial"
        return status, child_id

    def reconcile_waiting_workflows(self) -> int:
        """Promote waiting parents after the existing bounded schedulers finish."""
        with open_database(self.store) as connection:
            apply_migrations(connection)
            rows = connection.execute(
                """
                select id, parameters, result
                from sync_job
                where job_type='daily_workflow' and status='partial'
                  and result->>'workflow_state'='waiting_source'
                  and requested_at >= clock_timestamp() - interval '7 days'
                order by requested_at
                """
            ).fetchall()
            promoted = 0
            for row in rows:
                parameters = dict(row.get("parameters") or {})
                target = str(parameters.get("target_trade_date") or "")
                if not target:
                    continue
                foundation = self._latest_scope_status(connection, target, "foundation")
                dragon = self._latest_scope_status(connection, target, "dragon_tiger")
                capital = self._latest_scope_status(connection, target, "capital")
                if not all(value == "succeeded" for value in (foundation, dragon, capital)):
                    continue
                repository = DataRepository(connection)
                target_date = datetime.fromisoformat(target).date()
                if not repository.market_evidence_rows_ready(
                    target_date,
                    ["dragon_tiger"],
                ):
                    continue
                if not repository.market_evidence_rows_ready(
                    target_date,
                    ["moneyflow", "industry_moneyflow", "concept_moneyflow"],
                ):
                    continue
                result = dict(row.get("result") or {})
                checkpoints = [
                    item
                    for item in list(result.get("checkpoints") or [])
                    if item.get("code") not in {"dragon_tiger", "capital", "next_morning_margin"}
                ]
                checkpoints.extend(
                    [
                        _checkpoint(
                            "dragon_tiger",
                            "龙虎榜证据",
                            "succeeded",
                            "18:00自动链路已对齐",
                        ),
                        _checkpoint(
                            "capital",
                            "资金证据",
                            "succeeded",
                            "18:15自动链路已对齐",
                        ),
                        _checkpoint(
                            "next_morning_margin",
                            "次晨两融",
                            "scheduled",
                            "08:45独立补齐，不计入今晚100%进度",
                        ),
                    ]
                )
                result.update(
                    {
                        "workflow_state": "succeeded",
                        "stage": "completed",
                        "progress_percent": 100,
                        "message": "盘后收口已由自动补偿链路完成并对齐",
                        "checkpoints": checkpoints,
                        "next_action_at": None,
                        "updated_at": datetime.now(SHANGHAI_TZ).isoformat(),
                    }
                )
                connection.execute(
                    """
                    update sync_job set status='succeeded', result=%s,
                        error_message=null, completed_at=clock_timestamp()
                    where id=%s and status='partial'
                    """,
                    (Jsonb(result), row["id"]),
                )
                promoted += 1
            connection.commit()
            return promoted

    @staticmethod
    def _latest_scope_status(
        connection: psycopg.Connection[dict[str, Any]], target: str, scope: str
    ) -> str | None:
        if scope == "foundation":
            condition = (
                "job_type='foundation_sync' and "
                "coalesce(result->>'daily_trade_date', "
                "parameters->>'daily_trade_date')=%s"
            )
        elif scope == "dragon_tiger":
            condition = (
                "job_type='market_evidence_sync' and parameters->>'end_date'=%s "
                "and parameters->'datasets' ? 'dragon_tiger'"
            )
        else:
            condition = (
                "job_type='market_evidence_sync' and parameters->>'end_date'=%s "
                "and parameters->'datasets' ? 'moneyflow' "
                "and parameters->'datasets' ? 'industry_moneyflow' "
                "and parameters->'datasets' ? 'concept_moneyflow'"
            )
        row = connection.execute(
            f"select status from sync_job where {condition} "
            "order by requested_at desc, id desc limit 1",
            (target,),
        ).fetchone()
        return str(row["status"]) if row else None

    def _validate_window(
        self, request: DailyWorkflowRequest, checked_at: datetime
    ) -> None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            is_open = bool(
                DataRepository(connection).open_trade_dates(
                    request.target_trade_date,
                    request.target_trade_date,
                )
            )
        if not is_open:
            raise DailyWorkflowError("目标日期不是开放交易日")
        local_time = checked_at.timetz().replace(tzinfo=None)
        if request.target_trade_date == checked_at.date():
            if request.workflow_type == "midday_snapshot" and not (
                MIDDAY_START <= local_time < MIDDAY_END
            ):
                raise DailyWorkflowError("午间快照仅允许在11:30至13:00执行")
            if request.workflow_type == "post_close_closeout" and local_time < POST_CLOSE_START:
                raise DailyWorkflowError("盘后基础收口仅允许在15:30后执行")

    def _wait_for_source(
        self,
        job_id: UUID,
        request: DailyWorkflowRequest,
        checkpoints: list[dict[str, Any]],
        *,
        progress: int,
        stage: str,
        message: str,
        next_time: time,
    ) -> None:
        next_action = datetime.combine(
            request.target_trade_date,
            next_time,
            tzinfo=SHANGHAI_TZ,
        )
        self._complete(
            job_id,
            "partial",
            self._result(
                request,
                workflow_state="waiting_source",
                stage=stage,
                progress=progress,
                message=message,
                checkpoints=checkpoints,
                next_action_at=next_action,
            ),
        )

    def _job_status(self, job_id: UUID) -> str:
        with open_database(self.store) as connection:
            row = DataRepository(connection).get_job(job_id)
        return str(row["status"]) if row else "failed"

    def _existing_result(self, job_id: UUID) -> dict[str, Any]:
        with open_database(self.store) as connection:
            row = DataRepository(connection).get_job(job_id)
        return dict(row.get("result") or {}) if row else {}

    def _progress(self, job_id: UUID, result: dict[str, Any]) -> None:
        with open_database(self.store) as connection:
            DataRepository(connection).update_job_progress(job_id, result)

    def _complete(
        self,
        job_id: UUID,
        status: str,
        result: dict[str, Any],
        *,
        error_message: str | None = None,
    ) -> None:
        with open_database(self.store) as connection:
            DataRepository(connection).complete_job(
                job_id,
                status,
                result,
                error_message=error_message,
            )

    @staticmethod
    def _result(
        request: DailyWorkflowRequest,
        *,
        workflow_state: str,
        stage: str,
        progress: int,
        message: str,
        checkpoints: list[dict[str, Any]],
        next_action_at: datetime | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "workflow_type": request.workflow_type,
            "target_trade_date": request.target_trade_date.isoformat(),
            "workflow_state": workflow_state,
            "stage": stage,
            "progress_percent": progress,
            "message": message,
            "checkpoints": checkpoints,
            "next_action_at": next_action_at.isoformat() if next_action_at else None,
            "updated_at": datetime.now(SHANGHAI_TZ).isoformat(),
            **(extra or {}),
        }
