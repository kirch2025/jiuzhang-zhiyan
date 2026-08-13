import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from threading import Event, Lock, Thread
from typing import Any, Literal
from zoneinfo import ZoneInfo

from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .daily_workflow_service import (
    MIDDAY_END,
    DailyWorkflowError,
    DailyWorkflowService,
)
from .data_repository import DataRepository
from .data_sync import FoundationSyncService
from .database import DatabaseUnavailableError, open_database
from .migrations import MigrationError, apply_migrations
from .schemas import (
    DailyWorkflowRequest,
    MarketEvidenceDataset,
    MarketEvidenceSyncRequest,
)
from .system_settings_schemas import AutomationScheduleInput, AutomationScheduleState

logger = logging.getLogger(__name__)

DecisionAction = Literal["run", "skip", "wait"]
CHECK_INTERVAL_SECONDS = 60.0
RETRY_COOLDOWN = timedelta(minutes=30)
DRAGON_TIGER_PRIMARY_TIME = time(18, 0)
DRAGON_TIGER_RETRY_TIME = time(19, 0)
DRAGON_TIGER_MAX_ATTEMPTS = 2
CROSS_ASSET_REFERENCE_PRIMARY_TIME = time(19, 15)
CROSS_ASSET_REFERENCE_RETRY_TIME = time(20, 0)
CROSS_ASSET_REFERENCE_MAX_ATTEMPTS = 2
POST_CLOSE_CAPITAL_PRIMARY_TIME = time(18, 15)
POST_CLOSE_CAPITAL_RETRY_TIME = time(19, 15)
NEXT_MORNING_MARGIN_PRIMARY_TIME = time(8, 45)
NEXT_MORNING_MARGIN_RETRY_TIME = time(9, 20)
LINKAGE_REFERENCE_PRIMARY_TIME = time(19, 30)
LINKAGE_REFERENCE_RETRY_TIME = time(20, 15)
EVIDENCE_MAX_ATTEMPTS = 2


def capital_schedule_window(
    *,
    now: datetime,
    target_trade_date: date,
) -> tuple[time, time, str]:
    """Choose the normal post-close window or the next-open-day catch-up window."""
    if target_trade_date < now.date():
        return (
            NEXT_MORNING_MARGIN_PRIMARY_TIME,
            NEXT_MORNING_MARGIN_RETRY_TIME,
            "盘后资金证据次晨追补",
        )
    return (
        POST_CLOSE_CAPITAL_PRIMARY_TIME,
        POST_CLOSE_CAPITAL_RETRY_TIME,
        "盘后资金证据同步",
    )


def evidence_schedule_decision(
    *,
    now: datetime,
    enabled: bool,
    calendar_ready: bool,
    dependency_ready: bool,
    primary: time,
    retry: time,
    target_succeeded: bool,
    active_count: int,
    automatic_attempt_count: int,
    last_automatic_completed_at: datetime | None,
    label: str,
    calendar_skip_reason: str,
    dependency_wait_reason: str,
) -> tuple[DecisionAction, str, int | None, datetime | None]:
    """Apply one common, bounded policy to secondary evidence schedules."""
    local_time = now.timetz().replace(tzinfo=None)
    primary_at = datetime.combine(now.date(), primary, tzinfo=now.tzinfo)
    retry_at = datetime.combine(now.date(), retry, tzinfo=now.tzinfo)
    if not enabled:
        return "skip", f"自动同步已关闭，{label}不执行", None, None
    if not calendar_ready:
        return "skip", calendar_skip_reason, None, None
    if local_time < primary:
        return "wait", f"等待{primary.strftime('%H:%M')}{label}", None, primary_at
    if not dependency_ready:
        return "wait", dependency_wait_reason, None, None
    if target_succeeded:
        return "skip", f"{label}已完成", None, None
    if active_count > 0:
        return "wait", f"已有{label}任务运行，禁止重复创建", None, None
    allowed_attempts = 1
    next_check_at: datetime | None = retry_at
    if local_time >= retry:
        allowed_attempts = EVIDENCE_MAX_ATTEMPTS
        next_check_at = None
    if automatic_attempt_count >= EVIDENCE_MAX_ATTEMPTS:
        return "skip", f"{label}自动尝试已达2次硬上限", None, None
    if automatic_attempt_count >= allowed_attempts:
        return (
            "wait",
            f"首次{label}未就绪，等待{retry.strftime('%H:%M')}有界补偿",
            None,
            next_check_at,
        )
    if last_automatic_completed_at is not None:
        completed = last_automatic_completed_at
        if completed.tzinfo is None:
            completed = completed.replace(tzinfo=UTC)
        cooldown_until = completed.astimezone(now.tzinfo) + RETRY_COOLDOWN
        if now < cooldown_until:
            return "wait", f"{label}上次尝试刚结束，处于重试冷却期", None, cooldown_until
    return "run", f"创建{label}任务", automatic_attempt_count + 1, None


def schedule_decision(
    *,
    now: datetime,
    config: AutomationScheduleInput,
    today_is_open: bool,
    target_succeeded: bool,
    active_count: int,
    automatic_attempt_count: int,
    last_automatic_completed_at: datetime | None,
) -> tuple[DecisionAction, str, int | None, datetime | None]:
    primary = time.fromisoformat(config.primary_time)
    retry = time.fromisoformat(config.retry_time)
    local_time = now.timetz().replace(tzinfo=None)
    primary_at = datetime.combine(now.date(), primary, tzinfo=now.tzinfo)
    retry_at = datetime.combine(now.date(), retry, tzinfo=now.tzinfo)

    if not config.enabled:
        return "skip", "自动同步已关闭", None, None
    if local_time < primary:
        return "wait", "等待收盘后首次执行", None, primary_at
    if not today_is_open:
        return "skip", "今日不是开放交易日，自动任务跳过", None, None
    if target_succeeded:
        return "skip", "今日权威数据与研究证据已完成", None, None
    if active_count > 0:
        return "wait", "已有基础同步任务运行，禁止重复创建", None, None

    allowed_attempts = 1
    next_check_at: datetime | None = retry_at
    if config.max_attempts > 1 and local_time >= retry:
        allowed_attempts = 2
        next_check_at = None
    if automatic_attempt_count >= config.max_attempts:
        return "skip", "今日自动尝试已达硬上限，等待人工处置", None, None
    if automatic_attempt_count >= allowed_attempts:
        return "wait", "首次任务未完成，等待有界重试窗口", None, next_check_at
    if last_automatic_completed_at is not None:
        completed = last_automatic_completed_at
        if completed.tzinfo is None:
            completed = completed.replace(tzinfo=UTC)
        completed_local = completed.astimezone(now.tzinfo)
        cooldown_until = completed_local + RETRY_COOLDOWN
        if now < cooldown_until:
            return "wait", "上次尝试刚结束，处于重试冷却期", None, cooldown_until
    return (
        "run",
        "创建收盘后权威数据同步与研究推进任务",
        automatic_attempt_count + 1,
        None,
    )


def dragon_tiger_schedule_decision(
    *,
    now: datetime,
    enabled: bool,
    today_is_open: bool,
    target_succeeded: bool,
    active_count: int,
    automatic_attempt_count: int,
    last_automatic_completed_at: datetime | None,
) -> tuple[DecisionAction, str, int | None, datetime | None]:
    local_time = now.timetz().replace(tzinfo=None)
    primary_at = datetime.combine(
        now.date(), DRAGON_TIGER_PRIMARY_TIME, tzinfo=now.tzinfo
    )
    retry_at = datetime.combine(
        now.date(), DRAGON_TIGER_RETRY_TIME, tzinfo=now.tzinfo
    )
    if not enabled:
        return "skip", "自动同步已关闭，龙虎榜盘后任务不执行", None, None
    if local_time < DRAGON_TIGER_PRIMARY_TIME:
        return "wait", "等待18:00龙虎榜盘后首次同步", None, primary_at
    if not today_is_open:
        return "skip", "今日不是开放交易日，龙虎榜盘后任务跳过", None, None
    if target_succeeded:
        return "skip", "今日龙虎榜与席位数据已更新", None, None
    if active_count > 0:
        return "wait", "已有当日龙虎榜同步任务运行，禁止重复创建", None, None

    allowed_attempts = 1
    next_check_at: datetime | None = retry_at
    if local_time >= DRAGON_TIGER_RETRY_TIME:
        allowed_attempts = DRAGON_TIGER_MAX_ATTEMPTS
        next_check_at = None
    if automatic_attempt_count >= DRAGON_TIGER_MAX_ATTEMPTS:
        return "skip", "今日龙虎榜自动尝试已达2次硬上限", None, None
    if automatic_attempt_count >= allowed_attempts:
        return "wait", "首次龙虎榜同步未就绪，等待19:00有界重试", None, next_check_at
    if last_automatic_completed_at is not None:
        completed = last_automatic_completed_at
        if completed.tzinfo is None:
            completed = completed.replace(tzinfo=UTC)
        cooldown_until = completed.astimezone(now.tzinfo) + RETRY_COOLDOWN
        if now < cooldown_until:
            return "wait", "龙虎榜上次尝试刚结束，处于重试冷却期", None, cooldown_until
    return (
        "run",
        "创建当日龙虎榜与席位盘后同步任务",
        automatic_attempt_count + 1,
        None,
    )


def cross_asset_reference_schedule_decision(
    *,
    now: datetime,
    enabled: bool,
    today_is_open: bool,
    is_week_close: bool,
    target_succeeded: bool,
    active_count: int,
    automatic_attempt_count: int,
    last_automatic_completed_at: datetime | None,
) -> tuple[DecisionAction, str, int | None, datetime | None]:
    local_time = now.timetz().replace(tzinfo=None)
    primary_at = datetime.combine(
        now.date(), CROSS_ASSET_REFERENCE_PRIMARY_TIME, tzinfo=now.tzinfo
    )
    retry_at = datetime.combine(
        now.date(), CROSS_ASSET_REFERENCE_RETRY_TIME, tzinfo=now.tzinfo
    )
    if not enabled:
        return "skip", "自动同步已关闭，跨市场目录周度观察不执行", None, None
    if not today_is_open or not is_week_close:
        return "skip", "今日不是本周最后一个开放交易日", None, None
    if local_time < CROSS_ASSET_REFERENCE_PRIMARY_TIME:
        return "wait", "等待19:15跨市场目录周度观察", None, primary_at
    if target_succeeded:
        return "skip", "本周跨市场目录观察已通过", None, None
    if active_count > 0:
        return "wait", "已有跨市场目录观察任务运行，禁止重复创建", None, None

    allowed_attempts = 1
    next_check_at: datetime | None = retry_at
    if local_time >= CROSS_ASSET_REFERENCE_RETRY_TIME:
        allowed_attempts = CROSS_ASSET_REFERENCE_MAX_ATTEMPTS
        next_check_at = None
    if automatic_attempt_count >= CROSS_ASSET_REFERENCE_MAX_ATTEMPTS:
        return "skip", "本周目录观察自动尝试已达2次硬上限", None, None
    if automatic_attempt_count >= allowed_attempts:
        return "wait", "首次目录观察未通过，等待20:00有界补偿", None, next_check_at
    if last_automatic_completed_at is not None:
        completed = last_automatic_completed_at
        if completed.tzinfo is None:
            completed = completed.replace(tzinfo=UTC)
        cooldown_until = completed.astimezone(now.tzinfo) + RETRY_COOLDOWN
        if now < cooldown_until:
            return "wait", "上次目录观察刚结束，处于重试冷却期", None, cooldown_until
    return (
        "run",
        "创建跨市场目录周度稳定性观察任务",
        automatic_attempt_count + 1,
        None,
    )


class DailySyncScheduler:
    def __init__(
        self,
        store_factory: Callable[[], EncryptedBootstrapStore],
        *,
        check_interval_seconds: float = CHECK_INTERVAL_SECONDS,
    ) -> None:
        self._store_factory = store_factory
        self._check_interval_seconds = check_interval_seconds
        self._stop = Event()
        self._wake = Event()
        self._state_lock = Lock()
        self._run_lock = Lock()
        self._thread: Thread | None = None
        self._runtime: dict[str, Any] = {
            "last_check_at": None,
            "last_decision": "自动调度尚未启动",
            "last_job_id": None,
            "last_target_trade_date": None,
            "next_check_at": None,
            "last_error": None,
            "midday_last_decision": "午间快照调度尚未启动",
            "midday_last_job_id": None,
            "midday_last_target_trade_date": None,
            "midday_next_check_at": None,
            "midday_last_error": None,
            "evidence_last_decision": "龙虎榜盘后调度尚未启动",
            "evidence_last_job_id": None,
            "evidence_last_target_trade_date": None,
            "evidence_next_check_at": None,
            "evidence_last_error": None,
            "reference_last_decision": "跨市场目录周度观察尚未启动",
            "reference_last_job_id": None,
            "reference_last_target_date": None,
            "reference_next_check_at": None,
            "reference_last_error": None,
            "capital_last_decision": "盘后资金证据调度尚未启动",
            "capital_last_job_id": None,
            "capital_last_target_trade_date": None,
            "capital_next_check_at": None,
            "capital_last_error": None,
            "margin_last_decision": "次晨两融证据调度尚未启动",
            "margin_last_job_id": None,
            "margin_last_target_trade_date": None,
            "margin_next_check_at": None,
            "margin_last_error": None,
            "linkage_last_decision": "指数与概念参考调度尚未启动",
            "linkage_last_job_id": None,
            "linkage_last_target_date": None,
            "linkage_next_check_at": None,
            "linkage_last_error": None,
        }

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._wake.clear()
        self._thread = Thread(
            target=self._loop,
            name="jiuzhang-daily-sync-scheduler",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        self.run_once()
        while not self._stop.is_set():
            self._wake.wait(self._check_interval_seconds)
            self._wake.clear()
            if self._stop.is_set():
                break
            self.run_once()

    def _update_runtime(self, **values: Any) -> None:
        with self._state_lock:
            self._runtime.update(values)

    def snapshot(
        self,
        store: EncryptedBootstrapStore | None = None,
    ) -> AutomationScheduleState:
        store = store or self._store_factory()
        try:
            config_state = store.automation_schedule_state()
        except ConfigStoreError as exc:
            logger.warning("Automation schedule read failed, fallback default state: %s", exc)
            config_state = AutomationScheduleState(last_error=str(exc))
        with self._state_lock:
            runtime = dict(self._runtime)
        payload = config_state.model_dump()
        payload.update(runtime)
        payload["scheduler_running"] = self.running
        return AutomationScheduleState.model_validate(payload)

    def run_once(self, now: datetime | None = None) -> None:
        if not self._run_lock.acquire(blocking=False):
            return
        try:
            self._run_once(now)
        finally:
            self._run_lock.release()

    def _run_once(self, now: datetime | None = None) -> None:
        checked_at = now or datetime.now(ZoneInfo("Asia/Shanghai"))
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        self._update_runtime(last_check_at=checked_at, last_error=None)
        try:
            store = self._store_factory()
            try:
                raw_config = store.raw_automation_schedule()
            except ConfigStoreError as exc:
                logger.warning(
                    "Automation schedule raw read failed, fallback to defaults: %s",
                    exc,
                )
                self._update_runtime(
                    last_decision="自动任务配置读取失败，暂时使用默认配置运行",
                    last_error=str(exc),
                    next_check_at=None,
                )
                raw_config = {}
            config = (
                AutomationScheduleInput.model_validate(raw_config)
                if raw_config
                else AutomationScheduleInput()
            )
            if not config.enabled:
                self._update_runtime(
                    last_decision="自动同步已关闭",
                    next_check_at=None,
                )
                return
            with open_database(store) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                today = checked_at.date()
                today_is_open = bool(repository.open_trade_dates(today, today))
                previous_dates = repository.open_trade_dates(
                    today - timedelta(days=45),
                    today - timedelta(days=1),
                )
                previous_trade_date = previous_dates[-1] if previous_dates else None
                week_end = today + timedelta(days=6 - today.weekday())
                later_open_dates = (
                    repository.open_trade_dates(today + timedelta(days=1), week_end)
                    if today < week_end
                    else []
                )
                is_week_close = today_is_open and not later_open_dates
                evidence = repository.foundation_sync_automation_state(today)
                workflow_evidence = connection.execute(
                    """
                    select
                        count(*) filter (where status in ('queued', 'running'))::integer
                            as active_count,
                        count(*) filter (where status='succeeded')::integer
                            as succeeded_count,
                        count(distinct parameters->>'schedule_attempt') filter (
                            where parameters->>'trigger'='automatic'
                        )::integer as automatic_attempt_count,
                        max(completed_at) filter (
                            where parameters->>'trigger'='automatic'
                        ) as last_automatic_completed_at
                    from sync_job
                    where job_type='daily_workflow'
                      and parameters->>'workflow_type'='post_close_closeout'
                      and parameters->>'target_trade_date'=%s
                    """,
                    (today.isoformat(),),
                ).fetchone() or {}
                latest_daily_trade_date = repository.latest_daily_trade_date()
            foundation_succeeded = bool(evidence["target_succeeded"])
            workflow_succeeded = int(workflow_evidence.get("succeeded_count") or 0) > 0
            self._schedule_midday_workflow(
                store=store,
                checked_at=checked_at,
                today_is_open=today_is_open,
                config=config,
            )
            action, reason, attempt, next_check = schedule_decision(
                now=checked_at,
                config=config,
                today_is_open=today_is_open,
                # The closeout is complete only when its parent workflow has
                # succeeded. A reusable foundation job alone must not suppress
                # dragon-tiger and capital evidence stages.
                target_succeeded=workflow_succeeded,
                active_count=(
                    int(evidence["active_count"])
                    + int(workflow_evidence.get("active_count") or 0)
                ),
                automatic_attempt_count=int(
                    workflow_evidence.get("automatic_attempt_count") or 0
                ),
                # Retry accounting is scoped to the parent workflow. Legacy
                # foundation attempts remain reusable evidence but must not
                # consume the closeout workflow's bounded retry budget.
                last_automatic_completed_at=workflow_evidence.get(
                    "last_automatic_completed_at"
                ),
            )
            self._update_runtime(
                last_decision=reason,
                last_target_trade_date=today if today_is_open else None,
                next_check_at=next_check,
            )
            if action == "run" and attempt is not None:
                request = DailyWorkflowRequest(
                    workflow_type="post_close_closeout",
                    target_trade_date=today,
                    trigger="automatic",
                    schedule_attempt=attempt,
                    advance_research=config.advance_research,
                )
                service = DailyWorkflowService(store=store)
                job_id, job_status, _ = service.prepare_job(request, now=checked_at)
                self._update_runtime(
                    last_job_id=job_id,
                    last_decision=(
                        f"盘后收口第{attempt}次尝试已"
                        f"{('入队' if job_status == 'queued' else job_status)}"
                    ),
                )
            self._schedule_next_morning_margin(
                store=store,
                checked_at=checked_at,
                today_is_open=today_is_open,
                target_trade_date=previous_trade_date,
                enabled=config.enabled,
            )
            capital_target_trade_date = (
                today
                if (
                    today_is_open
                    and checked_at.timetz().replace(tzinfo=None)
                    >= POST_CLOSE_CAPITAL_PRIMARY_TIME
                )
                else previous_trade_date
            )
            capital_dependency_ready = bool(
                capital_target_trade_date is not None
                and latest_daily_trade_date is not None
                and latest_daily_trade_date >= capital_target_trade_date
            )
            self._schedule_post_close_capital(
                store=store,
                checked_at=checked_at,
                target_trade_date=capital_target_trade_date,
                calendar_ready=today_is_open,
                dependency_ready=capital_dependency_ready,
                enabled=config.enabled,
            )
            self._schedule_dragon_tiger(
                store=store,
                checked_at=checked_at,
                today=today,
                today_is_open=today_is_open,
                enabled=config.enabled,
            )
            self._schedule_linkage_reference(
                store=store,
                checked_at=checked_at,
                today=today,
                today_is_open=today_is_open,
                is_week_close=is_week_close,
                foundation_succeeded=foundation_succeeded,
                enabled=config.enabled,
            )
            self._schedule_cross_asset_reference(
                store=store,
                checked_at=checked_at,
                today=today,
                today_is_open=today_is_open,
                is_week_close=is_week_close,
                enabled=config.enabled,
            )
            DailyWorkflowService(store=store).reconcile_waiting_workflows()
        except (
            ConfigStoreError,
            DatabaseUnavailableError,
            MigrationError,
            ValueError,
        ) as exc:
            logger.warning("Daily sync scheduler check failed: %s", exc)
            self._update_runtime(
                last_decision="自动调度检查失败，等待下次有界检查",
                last_error=str(exc),
                next_check_at=None,
            )
        except Exception as exc:
            logger.exception("Unexpected daily sync scheduler failure")
            self._update_runtime(
                last_decision="自动调度发生未预期错误，已熔断至下次检查",
                last_error=str(exc),
                next_check_at=None,
            )

    def _schedule_midday_workflow(
        self,
        *,
        store: EncryptedBootstrapStore,
        checked_at: datetime,
        today_is_open: bool,
        config: AutomationScheduleInput,
    ) -> None:
        midday_time = time.fromisoformat(config.midday_time)
        current = checked_at.timetz().replace(tzinfo=None)
        next_check = datetime.combine(checked_at.date(), midday_time, tzinfo=checked_at.tzinfo)
        if not config.enabled or not config.midday_enabled:
            self._update_runtime(
                midday_last_decision="午间快照自动任务已关闭",
                midday_next_check_at=None,
            )
            return
        if not today_is_open:
            self._update_runtime(
                midday_last_decision="今日不是开放交易日，午间快照跳过",
                midday_last_target_trade_date=None,
                midday_next_check_at=None,
            )
            return
        if current < midday_time:
            self._update_runtime(
                midday_last_decision=f"等待{config.midday_time}午间快照",
                midday_last_target_trade_date=checked_at.date(),
                midday_next_check_at=next_check,
                midday_last_error=None,
            )
            return
        if current >= MIDDAY_END:
            self._update_runtime(
                midday_last_decision="午间窗口已结束，保留最后合格快照",
                midday_last_target_trade_date=checked_at.date(),
                midday_next_check_at=None,
            )
            return
        try:
            request = DailyWorkflowRequest(
                workflow_type="midday_snapshot",
                target_trade_date=checked_at.date(),
                trigger="automatic",
                schedule_attempt=1,
            )
            job_id, job_status, reused = DailyWorkflowService(store=store).prepare_job(
                request,
                now=checked_at,
            )
            labels = {
                "queued": "已入队",
                "running": "执行中",
                "succeeded": "已完成",
                "partial": "存在缺口",
            }
            self._update_runtime(
                midday_last_job_id=job_id,
                midday_last_target_trade_date=checked_at.date(),
                midday_last_decision=(
                    f"午间快照{labels.get(job_status, job_status)}"
                    + ("（复用当日任务）" if reused else "")
                ),
                midday_next_check_at=None,
                midday_last_error=None,
            )
        except DailyWorkflowError as exc:
            self._update_runtime(
                midday_last_decision="午间快照未创建",
                midday_last_error=str(exc),
                midday_next_check_at=None,
            )

    def _schedule_next_morning_margin(
        self,
        *,
        store: EncryptedBootstrapStore,
        checked_at: datetime,
        today_is_open: bool,
        target_trade_date: date | None,
        enabled: bool,
    ) -> None:
        try:
            if target_trade_date is None:
                self._update_runtime(
                    margin_last_decision="尚无可用的上一开放交易日",
                    margin_last_target_trade_date=None,
                    margin_next_check_at=None,
                )
                return
            datasets: list[MarketEvidenceDataset] = ["margin_detail"]
            with open_database(store) as connection:
                evidence = DataRepository(
                    connection
                ).market_evidence_automation_state(target_trade_date, datasets)
            action, reason, attempt, next_check = evidence_schedule_decision(
                now=checked_at,
                enabled=enabled,
                calendar_ready=today_is_open,
                dependency_ready=True,
                primary=NEXT_MORNING_MARGIN_PRIMARY_TIME,
                retry=NEXT_MORNING_MARGIN_RETRY_TIME,
                target_succeeded=bool(evidence["target_succeeded"]),
                active_count=int(evidence["active_count"]),
                automatic_attempt_count=int(evidence["automatic_attempt_count"]),
                last_automatic_completed_at=evidence["last_automatic_completed_at"],
                label="次晨两融证据同步",
                calendar_skip_reason="今日不是开放交易日，次晨两融任务跳过",
                dependency_wait_reason="等待上一交易日权威日线",
            )
            self._update_runtime(
                margin_last_decision=reason,
                margin_last_target_trade_date=target_trade_date,
                margin_next_check_at=next_check,
                margin_last_error=None,
            )
            if action != "run" or attempt is None:
                return
            request = MarketEvidenceSyncRequest(
                start_date=target_trade_date,
                end_date=target_trade_date,
                max_trade_days=1,
                datasets=datasets,
                force=False,
                trigger="automatic",
                schedule_attempt=attempt,
            )
            job_id = FoundationSyncService(store=store).prepare_market_evidence_job(
                request
            )
            self._update_runtime(
                margin_last_job_id=job_id,
                margin_last_decision=f"次晨两融证据第{attempt}次尝试已入队",
            )
        except Exception as exc:
            logger.exception("Next-morning margin scheduler failure")
            self._update_runtime(
                margin_last_decision="次晨两融证据调度失败",
                margin_last_error=str(exc),
                margin_next_check_at=None,
            )

    def _schedule_post_close_capital(
        self,
        *,
        store: EncryptedBootstrapStore,
        checked_at: datetime,
        target_trade_date: date | None,
        calendar_ready: bool,
        dependency_ready: bool,
        enabled: bool,
    ) -> None:
        datasets: list[MarketEvidenceDataset] = [
            "moneyflow",
            "industry_moneyflow",
            "concept_moneyflow",
        ]
        try:
            if target_trade_date is None:
                self._update_runtime(
                    capital_last_decision="尚无可用的资金证据目标交易日",
                    capital_last_target_trade_date=None,
                    capital_next_check_at=None,
                )
                return
            primary, retry, label = capital_schedule_window(
                now=checked_at,
                target_trade_date=target_trade_date,
            )
            with open_database(store) as connection:
                evidence = DataRepository(
                    connection
                ).market_evidence_automation_state(target_trade_date, datasets)
            action, reason, attempt, next_check = evidence_schedule_decision(
                now=checked_at,
                enabled=enabled,
                calendar_ready=calendar_ready,
                dependency_ready=dependency_ready,
                primary=primary,
                retry=retry,
                target_succeeded=bool(evidence["target_succeeded"]),
                active_count=int(evidence["active_count"]),
                automatic_attempt_count=int(evidence["automatic_attempt_count"]),
                last_automatic_completed_at=evidence["last_automatic_completed_at"],
                label=label,
                calendar_skip_reason="今日不是开放交易日，资金证据任务跳过",
                dependency_wait_reason="等待目标交易日权威日线后再同步资金证据",
            )
            self._update_runtime(
                capital_last_decision=reason,
                capital_last_target_trade_date=target_trade_date,
                capital_next_check_at=next_check,
                capital_last_error=None,
            )
            if action != "run" or attempt is None:
                return
            request = MarketEvidenceSyncRequest(
                start_date=target_trade_date,
                end_date=target_trade_date,
                max_trade_days=1,
                datasets=datasets,
                force=False,
                trigger="automatic",
                schedule_attempt=attempt,
            )
            job_id = FoundationSyncService(store=store).prepare_market_evidence_job(
                request
            )
            self._update_runtime(
                capital_last_job_id=job_id,
                capital_last_decision=f"{label}第{attempt}次尝试已入队",
            )
        except Exception as exc:
            logger.exception("Post-close capital scheduler failure")
            self._update_runtime(
                capital_last_decision="盘后资金证据调度失败",
                capital_last_error=str(exc),
                capital_next_check_at=None,
            )

    def _schedule_linkage_reference(
        self,
        *,
        store: EncryptedBootstrapStore,
        checked_at: datetime,
        today: date,
        today_is_open: bool,
        is_week_close: bool,
        foundation_succeeded: bool,
        enabled: bool,
    ) -> None:
        datasets: list[MarketEvidenceDataset] = [
            "index_weight",
            "concept_membership",
        ]
        try:
            with open_database(store) as connection:
                evidence = DataRepository(
                    connection
                ).market_evidence_automation_state(today, datasets)
            action, reason, attempt, next_check = evidence_schedule_decision(
                now=checked_at,
                enabled=enabled,
                calendar_ready=today_is_open and is_week_close,
                dependency_ready=foundation_succeeded,
                primary=LINKAGE_REFERENCE_PRIMARY_TIME,
                retry=LINKAGE_REFERENCE_RETRY_TIME,
                target_succeeded=bool(evidence["target_succeeded"]),
                active_count=int(evidence["active_count"]),
                automatic_attempt_count=int(evidence["automatic_attempt_count"]),
                last_automatic_completed_at=evidence["last_automatic_completed_at"],
                label="指数权重与概念成分周度刷新",
                calendar_skip_reason="今日不是本周最后一个开放交易日",
                dependency_wait_reason="等待周末权威日线主链完成后再刷新关联参考",
            )
            self._update_runtime(
                linkage_last_decision=reason,
                linkage_last_target_date=today if is_week_close else None,
                linkage_next_check_at=next_check,
                linkage_last_error=None,
            )
            if action != "run" or attempt is None:
                return
            request = MarketEvidenceSyncRequest(
                start_date=today,
                end_date=today,
                max_trade_days=1,
                datasets=datasets,
                force=False,
                trigger="automatic",
                schedule_attempt=attempt,
            )
            job_id = FoundationSyncService(store=store).prepare_market_evidence_job(
                request
            )
            self._update_runtime(
                linkage_last_job_id=job_id,
                linkage_last_decision=f"关联参考周度刷新第{attempt}次尝试已入队",
            )
        except Exception as exc:
            logger.exception("Linkage reference scheduler failure")
            self._update_runtime(
                linkage_last_decision="指数与概念参考调度失败",
                linkage_last_error=str(exc),
                linkage_next_check_at=None,
            )

    def _schedule_dragon_tiger(
        self,
        *,
        store: EncryptedBootstrapStore,
        checked_at: datetime,
        today: date,
        today_is_open: bool,
        enabled: bool,
    ) -> None:
        try:
            with open_database(store) as connection:
                repository = DataRepository(connection)
                evidence = repository.dragon_tiger_automation_state(today)
            action, reason, attempt, next_check = dragon_tiger_schedule_decision(
                now=checked_at,
                enabled=enabled,
                today_is_open=today_is_open,
                target_succeeded=bool(evidence["target_succeeded"]),
                active_count=int(evidence["active_count"]),
                automatic_attempt_count=int(evidence["automatic_attempt_count"]),
                last_automatic_completed_at=evidence["last_automatic_completed_at"],
            )
            self._update_runtime(
                evidence_last_decision=reason,
                evidence_last_target_trade_date=today if today_is_open else None,
                evidence_next_check_at=next_check,
                evidence_last_error=None,
            )
            if action != "run" or attempt is None:
                return
            request = MarketEvidenceSyncRequest(
                start_date=today,
                end_date=today,
                max_trade_days=1,
                datasets=["dragon_tiger"],
                force=False,
                trigger="automatic",
                schedule_attempt=attempt,
            )
            service = FoundationSyncService(store=store)
            job_id = service.prepare_market_evidence_job(request)
            self._update_runtime(
                evidence_last_job_id=job_id,
                evidence_last_decision=f"龙虎榜自动同步第{attempt}次尝试已入队",
            )
        except Exception as exc:
            logger.exception("Dragon-tiger post-close scheduler failure")
            self._update_runtime(
                evidence_last_decision="龙虎榜盘后调度失败，等待下次有界检查",
                evidence_last_error=str(exc),
                evidence_next_check_at=None,
            )

    def _schedule_cross_asset_reference(
        self,
        *,
        store: EncryptedBootstrapStore,
        checked_at: datetime,
        today: date,
        today_is_open: bool,
        is_week_close: bool,
        enabled: bool,
    ) -> None:
        try:
            with open_database(store) as connection:
                repository = DataRepository(connection)
                evidence = repository.cross_asset_reference_automation_state(today)
            action, reason, attempt, next_check = (
                cross_asset_reference_schedule_decision(
                    now=checked_at,
                    enabled=enabled,
                    today_is_open=today_is_open,
                    is_week_close=is_week_close,
                    target_succeeded=bool(evidence["target_succeeded"]),
                    active_count=int(evidence["active_count"]),
                    automatic_attempt_count=int(evidence["automatic_attempt_count"]),
                    last_automatic_completed_at=evidence[
                        "last_automatic_completed_at"
                    ],
                )
            )
            self._update_runtime(
                reference_last_decision=reason,
                reference_last_target_date=today if is_week_close else None,
                reference_next_check_at=next_check,
                reference_last_error=None,
            )
            if action != "run" or attempt is None:
                return
            request = MarketEvidenceSyncRequest(
                start_date=today,
                end_date=today,
                max_trade_days=1,
                datasets=["cross_asset_phase2"],
                force=True,
                trigger="automatic",
                schedule_attempt=attempt,
            )
            service = FoundationSyncService(store=store)
            job_id = service.prepare_market_evidence_job(request)
            self._update_runtime(
                reference_last_job_id=job_id,
                reference_last_decision=f"目录周度观察第{attempt}次尝试已入队",
            )
        except Exception as exc:
            logger.exception("Cross-asset reference scheduler failure")
            self._update_runtime(
                reference_last_decision="跨市场目录周度观察调度失败",
                reference_last_error=str(exc),
                reference_next_check_at=None,
            )
daily_sync_scheduler = DailySyncScheduler(EncryptedBootstrapStore)
