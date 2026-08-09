from __future__ import annotations

import hmac
import os
from decimal import Decimal

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response

from .audit_service import AuditTrailError, PlatformAuditService
from .auth_service import (
    CSRF_HEADER,
    SESSION_COOKIE,
    AuthenticationError,
    AuthPrincipal,
    AuthService,
)
from .database import DatabaseUnavailableError

CSRF_COOKIE = "jiuzhang_csrf"
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PUBLIC_PATHS = frozenset({"/health", "/ready", "/api/v1/auth/login"})
PASSWORD_CHANGE_PATHS = frozenset(
    {
        "/api/v1/auth/me",
        "/api/v1/auth/logout",
        "/api/v1/auth/change-password",
    }
)


def authentication_disabled() -> bool:
    return os.getenv("JIUZHANG_AUTH_DISABLED", "false").lower() in {"1", "true", "yes"}


def required_permission(path: str, method: str) -> str | None:
    if path.startswith("/api/v1/audit/"):
        return "audit.read"
    if method not in MUTATING_METHODS:
        if path.startswith("/api/v1/auth/admin/"):
            return "user.manage"
        return None
    if path in PASSWORD_CHANGE_PATHS:
        return None
    if path.startswith("/api/v1/auth/admin/"):
        return "user.manage"
    if path.startswith("/api/v1/system/automation"):
        return "automation.manage"
    if path.startswith("/api/v1/system/"):
        return "system.configure"
    if path.startswith("/api/v1/data/"):
        return "data.manage"
    if path.startswith("/api/v1/ai/"):
        return "ai.execute"
    return "research.execute"


def current_principal(request: Request) -> AuthPrincipal:
    principal = getattr(request.state, "auth_principal", None)
    if not isinstance(principal, AuthPrincipal):
        raise AuthenticationError("登录会话无效")
    return principal


class AuthenticationMiddleware(BaseHTTPMiddleware):
    """Require server-side sessions, CSRF validation and RBAC for API access."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        path = request.url.path
        if (
            authentication_disabled()
            or request.method == "OPTIONS"
            or path in PUBLIC_PATHS
            or (not path.startswith("/api/") and path not in {"/docs", "/openapi.json", "/redoc"})
        ):
            return await call_next(request)

        raw_token = request.cookies.get(SESSION_COOKIE)
        if not raw_token:
            return self._error(401, "请先登录九章智研")
        try:
            principal = AuthService().authenticate_session(raw_token)
        except (AuthenticationError, DatabaseUnavailableError):
            response = self._error(401, "登录会话无效或已过期")
            response.delete_cookie(SESSION_COOKIE, path="/")
            response.delete_cookie(CSRF_COOKIE, path="/")
            return response

        request.state.auth_principal = principal
        if principal.must_change_password and path not in PASSWORD_CHANGE_PATHS:
            return self._error(428, "首次登录必须先修改密码")

        if request.method in MUTATING_METHODS and path != "/api/v1/auth/login":
            csrf_header = request.headers.get(CSRF_HEADER)
            csrf_cookie = request.cookies.get(CSRF_COOKIE)
            if (
                not csrf_header
                or not csrf_cookie
                or not hmac.compare_digest(csrf_header, csrf_cookie)
                or not AuthService().csrf_valid(principal.session_id, csrf_header)
            ):
                await self._record_denied(request, principal, "security.csrf.denied")
                return self._error(403, "请求安全校验失败，请刷新页面后重试")

        permission = required_permission(path, request.method)
        if permission and not principal.permits(permission):
            await self._record_denied(
                request,
                principal,
                "security.permission.denied",
                {"required_permission": permission},
            )
            return self._error(403, "当前账号没有执行此操作的权限")
        return await call_next(request)

    @staticmethod
    async def _record_denied(
        request: Request,
        principal: AuthPrincipal,
        action: str,
        detail: dict[str, object] | None = None,
    ) -> None:
        try:
            await run_in_threadpool(
                PlatformAuditService().append,
                principal=principal,
                category="security",
                action=action,
                outcome="denied",
                severity="warning",
                method=request.method,
                path=request.url.path,
                status_code=403,
                duration_ms=Decimal("0"),
                client_host=request.client.host if request.client else None,
                target_type="permission",
                detail=detail or {},
            )
        except AuditTrailError:
            return

    @staticmethod
    def _error(status_code: int, detail: str) -> JSONResponse:
        return JSONResponse(status_code=status_code, content={"detail": detail})
