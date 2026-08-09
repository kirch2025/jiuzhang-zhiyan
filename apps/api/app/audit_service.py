from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .audit_schemas import (
    AuditCategory,
    AuditCategorySummaryItem,
    AuditOutcome,
    AuditSeverity,
    PlatformAuditEventItem,
    PlatformAuditEventListResponse,
    PlatformAuditIntegrityState,
    PlatformAuditOverviewState,
)
from .auth_service import AuthPrincipal
from .config_store import EncryptedBootstrapStore
from .database import open_database

AUDIT_LOCK_KEY = 749221036
SENSITIVE_DETAIL_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "api_key",
        "token",
        "access_key",
        "session",
        "cookie",
        "authorization",
        "csrf",
    }
)


class AuditTrailError(RuntimeError):
    """Raised when the append-only audit ledger is unavailable or invalid."""


def sanitize_detail(value: object) -> object:
    if isinstance(value, dict):
        clean: dict[str, object] = {}
        for raw_key, item in value.items():
            key = str(raw_key)
            lowered = key.lower()
            if any(secret in lowered for secret in SENSITIVE_DETAIL_KEYS):
                clean[key] = "[REDACTED]"
            else:
                clean[key] = sanitize_detail(item)
        return clean
    if isinstance(value, (list, tuple, set)):
        return [sanitize_detail(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def classify_operation(path: str) -> tuple[AuditCategory, str, str | None]:
    if path.startswith("/api/v1/system/"):
        return "configuration", path.removeprefix("/api/v1/").replace("/", "."), "setting"
    if path.startswith("/api/v1/data/"):
        return "data", path.removeprefix("/api/v1/").replace("/", "."), "data_job"
    if path.startswith("/api/v1/ai/"):
        return "ai", path.removeprefix("/api/v1/").replace("/", "."), "ai_analysis"
    if "tradeability" in path or "forward-advancement" in path:
        return "gate", path.removeprefix("/api/v1/").replace("/", "."), "research_gate"
    if path.startswith("/api/v1/auth/"):
        return "security", path.removeprefix("/api/v1/").replace("/", "."), "identity"
    return "research", path.removeprefix("/api/v1/").replace("/", "."), "research_run"


class PlatformAuditService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def ensure_available(self) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute("select 1 from platform_audit_event limit 1")
        except Exception as exc:
            raise AuditTrailError("统一审计账本不可用") from exc

    def append(
        self,
        *,
        principal: AuthPrincipal | None,
        category: AuditCategory,
        action: str,
        outcome: AuditOutcome,
        severity: AuditSeverity,
        method: str,
        path: str,
        status_code: int,
        duration_ms: Decimal,
        client_host: str | None,
        target_type: str | None = None,
        target_id: str | None = None,
        data_cutoff: date | None = None,
        run_id: UUID | None = None,
        model_version: str | None = None,
        detail: dict[str, object] | None = None,
    ) -> UUID:
        event_id = uuid4()
        occurred_at = datetime.now(UTC)
        safe_detail = sanitize_detail(detail or {})
        assert isinstance(safe_detail, dict)
        payload = {
            "event_id": str(event_id),
            "occurred_at": occurred_at.isoformat(),
            "actor_user_id": str(principal.id) if principal else None,
            "username": principal.username if principal else None,
            "role_code": principal.role_code if principal else None,
            "category": category,
            "action": action,
            "outcome": outcome,
            "severity": severity,
            "method": method,
            "path": path,
            "status_code": status_code,
            "duration_ms": str(duration_ms),
            "client_host": client_host,
            "target_type": target_type,
            "target_id": target_id,
            "data_cutoff": data_cutoff.isoformat() if data_cutoff else None,
            "run_id": str(run_id) if run_id else None,
            "model_version": model_version,
            "detail": safe_detail,
        }
        payload_json = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        try:
            with open_database(self.store) as connection:
                connection.execute("select pg_advisory_xact_lock(%s)", (AUDIT_LOCK_KEY,))
                previous = connection.execute(
                    "select event_hash from platform_audit_event order by id desc limit 1"
                ).fetchone()
                previous_hash = str(previous["event_hash"]) if previous else None
                event_hash = hashlib.sha256(
                    f"{previous_hash or ''}{payload_json}".encode()
                ).hexdigest()
                connection.execute(
                    """
                    insert into platform_audit_event(
                        event_id, occurred_at, actor_user_id, username, role_code,
                        category, action, outcome, severity, method, path,
                        status_code, duration_ms, client_host, target_type, target_id,
                        data_cutoff, run_id, model_version, detail, payload_json,
                        previous_hash, event_hash
                    ) values (
                        %(event_id)s, %(occurred_at)s, %(actor_user_id)s, %(username)s,
                        %(role_code)s, %(category)s, %(action)s, %(outcome)s,
                        %(severity)s, %(method)s, %(path)s, %(status_code)s,
                        %(duration_ms)s, %(client_host)s, %(target_type)s,
                        %(target_id)s, %(data_cutoff)s, %(run_id)s, %(model_version)s,
                        %(detail)s, %(payload_json)s, %(previous_hash)s, %(event_hash)s
                    )
                    """,
                    {
                        **payload,
                        "event_id": event_id,
                        "occurred_at": occurred_at,
                        "actor_user_id": principal.id if principal else None,
                        "duration_ms": duration_ms,
                        "data_cutoff": data_cutoff,
                        "run_id": run_id,
                        "detail": Jsonb(safe_detail),
                        "payload_json": payload_json,
                        "previous_hash": previous_hash,
                        "event_hash": event_hash,
                    },
                )
        except Exception as exc:
            raise AuditTrailError("统一审计事件写入失败") from exc
        return event_id

    def list_events(
        self,
        *,
        category: AuditCategory | None,
        outcome: AuditOutcome | None,
        username: str | None,
        search: str | None,
        limit: int,
        offset: int,
    ) -> PlatformAuditEventListResponse:
        clauses: list[str] = []
        parameters: list[object] = []
        if category:
            clauses.append("category=%s")
            parameters.append(category)
        if outcome:
            clauses.append("outcome=%s")
            parameters.append(outcome)
        if username:
            clauses.append("lower(username)=lower(%s)")
            parameters.append(username)
        if search:
            clauses.append(
                "(action ilike %s or coalesce(target_id, '') ilike %s "
                "or coalesce(model_version, '') ilike %s)"
            )
            pattern = f"%{search}%"
            parameters.extend((pattern, pattern, pattern))
        where = f"where {' and '.join(clauses)}" if clauses else ""
        with open_database(self.store) as connection:
            total_row = connection.execute(
                f"select count(*)::integer as count from platform_audit_event {where}",
                parameters,
            ).fetchone()
            rows = connection.execute(
                f"""
                select id, event_id, occurred_at, username, role_code, category,
                       action, outcome, severity, method, path, status_code,
                       duration_ms::text, client_host, target_type, target_id,
                       data_cutoff, run_id, model_version, detail,
                       previous_hash, event_hash
                from platform_audit_event
                {where}
                order by occurred_at desc, id desc
                limit %s offset %s
                """,
                [*parameters, limit, offset],
            ).fetchall()
        return PlatformAuditEventListResponse(
            items=[PlatformAuditEventItem.model_validate(row) for row in rows],
            total=int(total_row["count"]) if total_row else 0,
            limit=limit,
            offset=offset,
        )

    def overview(self) -> PlatformAuditOverviewState:
        with open_database(self.store) as connection:
            totals = connection.execute(
                """
                select count(*)::integer as total_events,
                       count(*) filter (
                           where occurred_at>=clock_timestamp()-interval '24 hours'
                       )::integer as events_24h,
                       count(*) filter (
                           where occurred_at>=clock_timestamp()-interval '24 hours'
                             and outcome='failed'
                       )::integer as failed_24h,
                       count(*) filter (
                           where occurred_at>=clock_timestamp()-interval '24 hours'
                             and outcome='denied'
                       )::integer as denied_24h,
                       count(*) filter (
                           where occurred_at>=clock_timestamp()-interval '24 hours'
                             and severity='critical'
                       )::integer as critical_open,
                       max(occurred_at) as latest_at
                from platform_audit_event
                """
            ).fetchone()
            categories = connection.execute(
                """
                select category, count(*)::integer as total,
                       count(*) filter (where outcome='failed')::integer as failed,
                       count(*) filter (where outcome='denied')::integer as denied,
                       max(occurred_at) as latest_at
                from platform_audit_event
                group by category order by category
                """
            ).fetchall()
        assert totals is not None
        return PlatformAuditOverviewState(
            **totals,
            categories=[AuditCategorySummaryItem.model_validate(row) for row in categories],
        )

    def verify_integrity(self) -> PlatformAuditIntegrityState:
        with open_database(self.store) as connection:
            rows = connection.execute(
                "select id, payload_json, previous_hash, event_hash "
                "from platform_audit_event order by id"
            ).fetchall()
        previous_hash: str | None = None
        first_invalid_id: int | None = None
        for row in rows:
            expected = hashlib.sha256(
                f"{previous_hash or ''}{row['payload_json']}".encode()
            ).hexdigest()
            if row["previous_hash"] != previous_hash or row["event_hash"] != expected:
                first_invalid_id = int(row["id"])
                break
            previous_hash = str(row["event_hash"])
        return PlatformAuditIntegrityState(
            checked_events=len(rows),
            valid=first_invalid_id is None,
            first_invalid_id=first_invalid_id,
            latest_hash=previous_hash,
            checked_at=datetime.now(UTC),
        )
