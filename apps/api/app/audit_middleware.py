from __future__ import annotations

import logging
import time
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response

from .audit_schemas import AuditOutcome, AuditSeverity
from .audit_service import AuditTrailError, PlatformAuditService, classify_operation
from .auth_service import AuthPrincipal

logger = logging.getLogger(__name__)
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SKIPPED_PATHS = frozenset(
    {
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/change-password",
    }
)


class AuditTrailMiddleware(BaseHTTPMiddleware):
    """Append one sanitized receipt for every authenticated mutation."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        path = request.url.path
        if request.method not in MUTATING_METHODS or path in SKIPPED_PATHS:
            return await call_next(request)

        principal = getattr(request.state, "auth_principal", None)
        if not isinstance(principal, AuthPrincipal):
            return await call_next(request)

        service = PlatformAuditService()
        try:
            await run_in_threadpool(service.ensure_available)
        except AuditTrailError:
            return JSONResponse(
                status_code=503,
                content={"detail": "统一审计账本不可用，写操作已安全阻断"},
            )

        started = time.perf_counter()
        response = await call_next(request)
        duration = Decimal(str(round((time.perf_counter() - started) * 1000, 2)))
        category, action, target_type = classify_operation(path)
        detail = getattr(request.state, "audit_detail", {})
        request_id = getattr(request.state, "request_id", None)
        target_id = getattr(request.state, "audit_target_id", None)
        data_cutoff = getattr(request.state, "audit_data_cutoff", None)
        run_id = getattr(request.state, "audit_run_id", None)
        model_version = getattr(request.state, "audit_model_version", None)
        if not isinstance(detail, dict):
            detail = {}
        if isinstance(request_id, str):
            detail = {**detail, "request_id": request_id}
        if not isinstance(data_cutoff, date):
            data_cutoff = None
        if not isinstance(run_id, UUID):
            run_id = None
        outcome: AuditOutcome = "succeeded" if response.status_code < 400 else "failed"
        severity: AuditSeverity = (
            "critical"
            if response.status_code >= 500
            else ("warning" if response.status_code >= 400 else "info")
        )
        try:
            event_id = await run_in_threadpool(
                service.append,
                principal=principal,
                category=category,
                action=action,
                outcome=outcome,
                severity=severity,
                method=request.method,
                path=path,
                status_code=response.status_code,
                duration_ms=duration,
                client_host=request.client.host if request.client else None,
                target_type=target_type,
                target_id=str(target_id) if target_id is not None else None,
                data_cutoff=data_cutoff,
                run_id=run_id,
                model_version=str(model_version) if model_version else None,
                detail=detail,
            )
            response.headers["X-Jiuzhang-Audit-Event"] = str(event_id)
        except AuditTrailError:
            logger.exception("platform audit receipt failed path=%s", path)
            response.headers["X-Jiuzhang-Audit-Event"] = "failed"
        return response
