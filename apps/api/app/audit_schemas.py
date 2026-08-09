from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

AuditCategory = Literal["configuration", "data", "research", "gate", "ai", "security"]
AuditOutcome = Literal["succeeded", "failed", "denied"]
AuditSeverity = Literal["info", "warning", "critical"]


class PlatformAuditEventItem(BaseModel):
    id: int
    event_id: UUID
    occurred_at: datetime
    username: str | None
    role_code: str | None
    category: AuditCategory
    action: str
    outcome: AuditOutcome
    severity: AuditSeverity
    method: str
    path: str
    status_code: int
    duration_ms: str
    client_host: str | None
    target_type: str | None
    target_id: str | None
    data_cutoff: date | None
    run_id: UUID | None
    model_version: str | None
    detail: dict[str, object]
    previous_hash: str | None
    event_hash: str


class PlatformAuditEventListResponse(BaseModel):
    items: list[PlatformAuditEventItem]
    total: int
    limit: int
    offset: int


class AuditCategorySummaryItem(BaseModel):
    category: AuditCategory
    total: int
    failed: int
    denied: int
    latest_at: datetime | None


class PlatformAuditOverviewState(BaseModel):
    total_events: int
    events_24h: int
    failed_24h: int
    denied_24h: int
    critical_open: int
    latest_at: datetime | None
    categories: list[AuditCategorySummaryItem]


class PlatformAuditIntegrityState(BaseModel):
    checked_events: int
    valid: bool
    first_invalid_id: int | None = None
    latest_hash: str | None = Field(default=None, min_length=64, max_length=64)
    checked_at: datetime
