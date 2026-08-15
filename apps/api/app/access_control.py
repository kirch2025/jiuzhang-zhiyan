from __future__ import annotations

import hmac
import json
import logging
import os
import time
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response

from .security_policy import security_policy_state

MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "testclient"})
TOKEN_HEADER = "x-jiuzhang-operator-token"


def mutation_authorized(
    *,
    client_host: str | None,
    supplied_token: str | None,
    configured_token: str | None,
    require_token_on_loopback: bool,
) -> bool:
    is_loopback = client_host in LOOPBACK_HOSTS
    if is_loopback and not require_token_on_loopback:
        return True
    if not configured_token or not supplied_token:
        return False
    return hmac.compare_digest(supplied_token, configured_token)


def access_policy_state() -> dict[str, object]:
    configured_token = os.getenv("JIUZHANG_OPERATOR_TOKEN", "").strip()
    require_local = os.getenv("JIUZHANG_REQUIRE_OPERATOR_TOKEN", "false").lower()
    return {
        "mode": "operator_token" if configured_token else "local_trusted",
        "operator_token_configured": bool(configured_token),
        "loopback_mutations_allowed": require_local not in {"1", "true", "yes"},
        "remote_mutations_allowed": bool(configured_token),
        **security_policy_state(),
    }


def _audit_logger() -> logging.Logger:
    logger = logging.getLogger("jiuzhang.operation_audit")
    if logger.handlers:
        return logger
    log_root = Path(__file__).resolve().parents[3] / "var" / "logs"
    log_root.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_root / "api-operation-audit.jsonl",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


class AccessBoundaryMiddleware(BaseHTTPMiddleware):
    """Protect mutations and record metadata without logging bodies or secrets."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        started = time.perf_counter()
        client_host = request.client.host if request.client else None
        denied = False
        if request.method in MUTATING_METHODS:
            configured_token = os.getenv("JIUZHANG_OPERATOR_TOKEN", "").strip() or None
            require_local = os.getenv("JIUZHANG_REQUIRE_OPERATOR_TOKEN", "false").lower() in {
                "1",
                "true",
                "yes",
            }
            if not mutation_authorized(
                client_host=client_host,
                supplied_token=request.headers.get(TOKEN_HEADER),
                configured_token=configured_token,
                require_token_on_loopback=require_local,
            ):
                denied = True
                response: Response = JSONResponse(
                    status_code=403,
                    content={"detail": "写操作被安全边界拒绝：远程访问必须配置操作员令牌"},
                )
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)

        if request.method in MUTATING_METHODS:
            _audit_logger().info(
                json.dumps(
                    {
                        "occurred_at": datetime.now(UTC).isoformat(),
                        "method": request.method,
                        "path": request.url.path,
                        "client_host": client_host,
                        "status_code": response.status_code,
                        "denied": denied,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            )
        response.headers["X-Jiuzhang-Access-Mode"] = str(access_policy_state()["mode"])
        return response
