from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import sql

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .sync_job_repository import SyncJobRepository

DOMAIN_JOB_TABLES = {
    "factor_calculation": "factor_calculation_run",
    "factor_research": "factor_research_run",
    "linear_model": "linear_factor_model_run",
    "turnover_control": "turnover_control_model_run",
    "score_stability": "score_stability_model_run",
    "executable_portfolio": "executable_portfolio_model_run",
    "terminal_positions": "terminal_position_resolution_run",
    "portfolio_nav": "portfolio_nav_run",
    "broker_execution": "broker_execution_run",
    "research_advancement": "research_advancement_run",
    "forward_advancement": "forward_advancement_run",
    "forward_stability": "forward_stability_run",
    "risk_monitor": "risk_monitor_run",
    "tradeability": "tradeability_calculation_run",
}
DOMAIN_JOB_TYPES = frozenset(DOMAIN_JOB_TABLES)


def enqueue_domain_run(
    *,
    store: EncryptedBootstrapStore,
    job_type: str,
    run_id: UUID,
    parameters: dict[str, Any],
) -> UUID:
    if job_type not in DOMAIN_JOB_TYPES:
        raise ValueError(f"Unsupported durable domain job type: {job_type}")
    payload = {"run_id": str(run_id), **parameters}
    with open_database(store) as connection:
        apply_migrations(connection)
        return SyncJobRepository(connection).create_job(job_type, payload)


def finalize_domain_job(*, job_id: UUID, job_type: str, run_id: UUID) -> None:
    table = DOMAIN_JOB_TABLES[job_type]
    with open_database() as connection:
        row = connection.execute(
            sql.SQL("select status, error_message from {} where id=%s").format(
                sql.Identifier(table)
            ),
            (run_id,),
        ).fetchone()
        repository = SyncJobRepository(connection)
        if row is not None and row["status"] == "succeeded":
            repository.complete_job(
                job_id,
                "succeeded",
                {"run_id": str(run_id), "domain_status": "succeeded"},
            )
            return
        domain_status = str(row["status"] if row else "missing")
        error_message = str(row.get("error_message") or "") if row else ""
        repository.complete_job(
            job_id,
            "failed",
            {"run_id": str(run_id), "domain_status": domain_status},
            error_message or f"Domain run completed with status {domain_status}",
        )
