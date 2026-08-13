from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from .persistence import governed_json_value


class SyncJobRepository:
    """Persistence boundary for the durable sync-job lifecycle."""

    def __init__(self, connection: psycopg.Connection[dict[str, Any]]) -> None:
        self.connection = connection

    def create_job(self, job_type: str, parameters: dict[str, Any]) -> UUID:
        job_id = uuid4()
        self.connection.execute(
            """
            insert into sync_job(id, job_type, status, parameters)
            values (%s, %s, 'queued', %s)
            """,
            (job_id, job_type, Jsonb(governed_json_value(parameters))),
        )
        self.connection.commit()
        return job_id

    def mark_job_running(self, job_id: UUID) -> None:
        self.connection.execute(
            """
            update sync_job
            set status = 'running', started_at = now(), error_message = null
            where id = %s
            """,
            (job_id,),
        )
        self.connection.commit()

    def complete_job(
        self,
        job_id: UUID,
        status: str,
        result: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        self.connection.execute(
            """
            update sync_job
            set status = %s,
                result = %s,
                error_message = %s,
                completed_at = now()
            where id = %s
            """,
            (
                status,
                Jsonb(governed_json_value(result)) if result is not None else None,
                error_message,
                job_id,
            ),
        )
        self.connection.commit()

    def get_job(self, job_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select id, job_type, status, parameters, result, error_message,
                   requested_at, started_at, completed_at
            from sync_job
            where id = %s
            """,
            (job_id,),
        ).fetchone()
