from __future__ import annotations

import json
import logging
import re
import time
from contextvars import ContextVar, Token
from threading import Lock
from typing import Any, TypedDict
from uuid import uuid4

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

# Reuse the server's configured error logger: unlike Uvicorn's access formatter,
# it accepts ordinary structured messages and is captured by the service manager.
logger = logging.getLogger("uvicorn.error")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,128}$")
request_id_context: ContextVar[str | None] = ContextVar("jiuzhang_request_id", default=None)


class RuntimeMetricsSnapshot(TypedDict):
    request_count: int
    server_error_count: int
    average_duration_ms: float
    maximum_duration_ms: float


class RuntimeMetrics:
    """Bounded, process-local HTTP metrics without user or security identifiers."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._request_count = 0
        self._error_count = 0
        self._duration_total_ms = 0.0
        self._duration_max_ms = 0.0

    def observe(self, *, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self._request_count += 1
            if status_code >= 500:
                self._error_count += 1
            self._duration_total_ms += duration_ms
            self._duration_max_ms = max(self._duration_max_ms, duration_ms)

    def snapshot(self) -> RuntimeMetricsSnapshot:
        with self._lock:
            average = (
                self._duration_total_ms / self._request_count if self._request_count else 0.0
            )
            return {
                "request_count": self._request_count,
                "server_error_count": self._error_count,
                "average_duration_ms": round(average, 2),
                "maximum_duration_ms": round(self._duration_max_ms, 2),
            }


runtime_metrics = RuntimeMetrics()


def _request_id(request: Request) -> str:
    candidate = request.headers.get("X-Request-ID", "").strip()
    if REQUEST_ID_PATTERN.fullmatch(candidate):
        return candidate
    return uuid4().hex


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach one correlation ID and emit one sanitized structured receipt per request."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        request_id = _request_id(request)
        request.state.request_id = request_id
        token: Token[str | None] = request_id_context.set(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            runtime_metrics.observe(status_code=status_code, duration_ms=duration_ms)
            route = request.scope.get("route")
            route_path = getattr(route, "path", request.url.path)
            event: dict[str, Any] = {
                "event": "http_request_completed",
                "request_id": request_id,
                "method": request.method,
                "route": route_path,
                "status_code": status_code,
                "duration_ms": duration_ms,
            }
            logger.info(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
            request_id_context.reset(token)
