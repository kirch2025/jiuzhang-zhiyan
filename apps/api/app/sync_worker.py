from __future__ import annotations

import json
import logging
import multiprocessing
import os
import signal
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from .backtest_center_service import BacktestCenterService
from .config_store import EncryptedBootstrapStore
from .daily_workflow_service import DailyWorkflowService
from .data_sync import FoundationSyncService
from .database import DatabaseUnavailableError, close_database_pools, open_database
from .domain_job_dispatcher import execute_domain_job
from .durable_task_queue import DOMAIN_JOB_TYPES
from .etl_maintenance import analyze_after_bulk_job
from .migrations import MigrationError, apply_migrations
from .model_friday_action_service import ModelFridayActionService
from .model_research_service import ModelResearchService
from .model_v15_improvement_service import ModelV15ImprovementService
from .read_model_service import (
    BACKTEST_READINESS_MODEL,
    OperationalReadModelService,
)
from .schemas import (
    BacktestCenterReadinessState,
    DailyBackfillRequest,
    DailyWorkflowRequest,
    DividendBackfillRequest,
    FoundationSyncRequest,
    MarketEvidenceSyncRequest,
    ReferenceBackfillRequest,
)
from .sync_job_repository import SyncJobRepository

SUPPORTED_JOB_TYPES = DOMAIN_JOB_TYPES | frozenset(
    {
        "foundation_sync",
        "daily_backfill",
        "reference_backfill",
        "dividend_backfill",
        "market_evidence_sync",
        "model_research_challenge",
        "model_research_inference",
        "model_friday_ai_review",
        "model_v15_label_experiment",
        "daily_workflow",
    }
)
RUN_ROOT = Path(__file__).resolve().parents[3] / "var" / "run"
HEARTBEAT_PATH = RUN_ROOT / "sync-worker.heartbeat.json"
POLL_SECONDS = 3.0
DEFAULT_TIMEOUT_SECONDS = 3600
READ_MODEL_REFRESH_JOB_TYPES = frozenset(
    {
        "foundation_sync",
        "daily_backfill",
        "reference_backfill",
        "dividend_backfill",
        "market_evidence_sync",
        "daily_workflow",
    }
)
logger = logging.getLogger("jiuzhang.worker")


def _log_event(event: str, **detail: object) -> None:
    logger.info(
        json.dumps(
            {"event": event, "service": "sync-worker", **detail},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )


def read_worker_heartbeat() -> dict[str, Any]:
    try:
        payload = json.loads(HEARTBEAT_PATH.read_text(encoding="utf-8"))
        age_seconds = max(0.0, time.time() - HEARTBEAT_PATH.stat().st_mtime)
    except (OSError, ValueError, TypeError):
        return {
            "status": "offline",
            "state": "unavailable",
            "pid": None,
            "job_id": None,
            "heartbeat_at": None,
        }
    return {
        "status": "healthy" if age_seconds <= 10 else "stale",
        "state": str(payload.get("state") or "unknown"),
        "pid": payload.get("pid"),
        "job_id": payload.get("job_id"),
        "heartbeat_at": payload.get("updated_at"),
    }


def _claim_next_job() -> dict[str, Any] | None:
    with open_database() as connection:
        row = connection.execute(
            """
            select id, job_type, parameters
            from sync_job
            where status='queued' and job_type = any(%s)
            order by requested_at, id
            for update skip locked
            limit 1
            """,
            (list(sorted(SUPPORTED_JOB_TYPES)),),
        ).fetchone()
        if row is None:
            return None
        claimed = connection.execute(
            """
            update sync_job
            set status='running', started_at=clock_timestamp(),
                completed_at=null, error_message=null
            where id=%s and status='queued'
            returning id, job_type, parameters
            """,
            (row["id"],),
        ).fetchone()
        connection.commit()
        return dict(claimed) if claimed else None


def _fail_job(job_id: UUID, message: str) -> None:
    try:
        with open_database() as connection:
            connection.execute(
                """
                update sync_job
                set status='failed', error_message=%s,
                    completed_at=clock_timestamp()
                where id=%s and status in ('queued', 'running')
                """,
                (message[:2000], job_id),
            )
            connection.commit()
    except (DatabaseUnavailableError, MigrationError):
        return


def _recover_stale_jobs(timeout_seconds: int) -> None:
    with open_database() as connection:
        connection.execute(
            """
            update sync_job
            set status='failed',
                error_message='同步工作进程中断；任务未自动重放，请核对批次后手动重试',
                completed_at=clock_timestamp()
            where status='running' and job_type = any(%s)
              and started_at < clock_timestamp() - make_interval(secs => %s)
            """,
            (list(sorted(SUPPORTED_JOB_TYPES)), timeout_seconds),
        )
        connection.commit()


def _execute_job(job: dict[str, Any]) -> None:
    job_id = UUID(str(job["id"]))
    parameters = dict(job.get("parameters") or {})
    job_type = str(job["job_type"])
    if job_type in DOMAIN_JOB_TYPES:
        execute_domain_job(job_id, job_type, parameters)
        return
    if job_type == "model_research_challenge":
        ModelResearchService(store=EncryptedBootstrapStore()).run_job(job_id)
        return
    if job_type == "model_research_inference":
        ModelResearchService(store=EncryptedBootstrapStore()).run_inference_job(job_id)
        return
    if job_type == "model_friday_ai_review":
        state = ModelFridayActionService(store=EncryptedBootstrapStore()).review_latest()
        with open_database() as connection:
            SyncJobRepository(connection).complete_job(
                job_id,
                "succeeded",
                {
                    "pool_id": str(state["pool"]["id"]),
                    "review_id": str(state["ai_review"]["id"]),
                    "retained_count": int(state["ai_review"]["retained_count"]),
                    "evidence_hash": state["ai_review"]["evidence_hash"],
                    "automatic_execution_allowed": False,
                },
            )
        return
    if job_type == "model_v15_label_experiment":
        ModelV15ImprovementService(store=EncryptedBootstrapStore()).run_job(job_id)
        return
    if job_type == "daily_workflow":
        DailyWorkflowService(store=EncryptedBootstrapStore()).run_job(
            job_id,
            DailyWorkflowRequest.model_validate(parameters),
        )
        return
    service = FoundationSyncService(store=EncryptedBootstrapStore())
    if job_type == "foundation_sync":
        service.run_job(job_id, FoundationSyncRequest.model_validate(parameters))
    elif job_type == "daily_backfill":
        service.run_daily_backfill(
            job_id,
            DailyBackfillRequest.model_validate(parameters),
        )
    elif job_type == "reference_backfill":
        service.run_reference_backfill(
            job_id,
            ReferenceBackfillRequest.model_validate(parameters),
        )
    elif job_type == "dividend_backfill":
        service.run_dividend_backfill(
            job_id,
            DividendBackfillRequest.model_validate(parameters),
        )
    elif job_type == "market_evidence_sync":
        service.run_market_evidence_sync(
            job_id,
            MarketEvidenceSyncRequest.model_validate(parameters),
        )
    else:
        raise ValueError(f"Unsupported durable sync job type: {job_type}")


def _write_heartbeat(*, state: str, job_id: UUID | None = None) -> None:
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    payload = {
        "service": "sync-worker",
        "pid": os.getpid(),
        "state": state,
        "job_id": str(job_id) if job_id else None,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    temporary = HEARTBEAT_PATH.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    temporary.replace(HEARTBEAT_PATH)


def _refresh_operational_read_models(job_id: UUID, job_type: str) -> None:
    if job_type not in READ_MODEL_REFRESH_JOB_TYPES:
        return
    try:
        with open_database() as connection:
            row = connection.execute(
                "select status from sync_job where id=%s",
                (job_id,),
            ).fetchone()
            if row is None or str(row["status"]) not in {"succeeded", "partial"}:
                return
            analyzed_tables = analyze_after_bulk_job(connection, job_type)
            service = OperationalReadModelService(connection)
            service.data_overview(force=True)
            service.technical_breadth(force=True)
            backtest_readiness = BacktestCenterReadinessState.model_validate(
                BacktestCenterService().readiness()
            )
            service.snapshots.save(
                BACKTEST_READINESS_MODEL,
                backtest_readiness.model_dump(mode="json"),
                data_as_of=None,
                refresh_duration_ms=Decimal("0"),
            )
        _log_event(
            "operational_read_models_refreshed",
            job_id=str(job_id),
            job_type=job_type,
            analyzed_tables=list(analyzed_tables),
        )
    except Exception as exc:  # The source job remains authoritative and successful.
        _log_event(
            "operational_read_model_refresh_failed",
            job_id=str(job_id),
            job_type=job_type,
            error_type=type(exc).__name__,
        )


def main() -> int:
    multiprocessing.freeze_support()
    logging.basicConfig(
        level=getattr(
            logging,
            os.getenv("JIUZHANG_LOG_LEVEL", "INFO").strip().upper(),
            logging.INFO,
        ),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stopping = False

    def request_stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    timeout_seconds = max(
        60,
        int(os.getenv("JIUZHANG_SYNC_JOB_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)),
    )
    initialized = False
    next_recovery_at = 0.0
    next_model_schedule_at = 0.0
    next_model_inference_at = 0.0
    while not stopping:
        try:
            if not initialized:
                with open_database() as connection:
                    apply_migrations(connection)
                initialized = True
            if time.monotonic() >= next_recovery_at:
                _recover_stale_jobs(timeout_seconds)
                next_recovery_at = time.monotonic() + 60
            if time.monotonic() >= next_model_schedule_at:
                checked_at = datetime.now(ZoneInfo("Asia/Shanghai"))
                ModelResearchService().schedule_if_due(checked_at)
                next_model_schedule_at = time.monotonic() + 60
            if time.monotonic() >= next_model_inference_at:
                checked_at = datetime.now(ZoneInfo("Asia/Shanghai"))
                ModelResearchService().schedule_inference_if_due(checked_at)
                next_model_inference_at = time.monotonic() + 60
            job = _claim_next_job()
        except (DatabaseUnavailableError, MigrationError):
            _write_heartbeat(state="waiting-for-database")
            time.sleep(POLL_SECONDS)
            continue
        if job is None:
            _write_heartbeat(state="idle")
            time.sleep(POLL_SECONDS)
            continue

        job_id = UUID(str(job["id"]))
        job_type = str(job["job_type"])
        job_parameters = dict(job.get("parameters") or {})
        job_timeout_seconds = min(
            timeout_seconds,
            max(120, int(job_parameters.get("hard_timeout_seconds", timeout_seconds))),
        )
        process = multiprocessing.Process(target=_execute_job, args=(job,))
        process.start()
        _log_event(
            "durable_job_started",
            job_id=str(job_id),
            job_type=job_type,
            child_pid=process.pid,
            timeout_seconds=job_timeout_seconds,
        )
        deadline = time.monotonic() + job_timeout_seconds
        while process.is_alive() and not stopping and time.monotonic() < deadline:
            _write_heartbeat(state="running", job_id=job_id)
            process.join(timeout=POLL_SECONDS)
        worker_outcome = "completed"
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
            worker_outcome = "timed_out"
            _fail_job(
                job_id,
                f"任务超过硬时限 {job_timeout_seconds} 秒，工作进程已终止",
            )
        elif process.exitcode not in {0, None}:
            worker_outcome = "process_failed"
            _fail_job(job_id, f"同步工作进程异常退出，代码 {process.exitcode}")
        _log_event(
            "durable_job_process_finished",
            job_id=str(job_id),
            job_type=job_type,
            outcome=worker_outcome,
            exit_code=process.exitcode,
        )
        if worker_outcome == "completed":
            _refresh_operational_read_models(job_id, job_type)
        _write_heartbeat(state="idle")

    close_database_pools()
    HEARTBEAT_PATH.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
