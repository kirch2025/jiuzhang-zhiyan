from __future__ import annotations

import os
from typing import Literal, cast

DeploymentMode = Literal["local", "test", "production"]
_TRUE_VALUES = frozenset({"1", "true", "yes"})


def _enabled(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() in _TRUE_VALUES


def deployment_mode() -> DeploymentMode:
    value = os.getenv("JIUZHANG_DEPLOYMENT_MODE", "local").strip().lower()
    if value not in {"local", "test", "production"}:
        raise RuntimeError(
            "JIUZHANG_DEPLOYMENT_MODE must be local, test, or production"
        )
    return cast(DeploymentMode, value)


def security_policy_state() -> dict[str, object]:
    mode = deployment_mode()
    authentication_disabled = _enabled("JIUZHANG_AUTH_DISABLED")
    secure_cookies = _enabled("JIUZHANG_SECURE_COOKIES")
    hsts_enabled = _enabled("JIUZHANG_ENABLE_HSTS")
    operator_token_configured = bool(os.getenv("JIUZHANG_OPERATOR_TOKEN", "").strip())
    operator_token_required = _enabled("JIUZHANG_REQUIRE_OPERATOR_TOKEN")
    violations: list[str] = []
    if mode == "production":
        if authentication_disabled:
            violations.append("authentication_disabled")
        if not secure_cookies:
            violations.append("secure_cookies_disabled")
        if not hsts_enabled:
            violations.append("hsts_disabled")
        if not operator_token_configured:
            violations.append("operator_token_missing")
        if not operator_token_required:
            violations.append("operator_token_not_required_on_loopback")
    return {
        "deployment_mode": mode,
        "authentication_disabled": authentication_disabled,
        "secure_cookies": secure_cookies,
        "hsts_enabled": hsts_enabled,
        "operator_token_configured": operator_token_configured,
        "operator_token_required": operator_token_required,
        "current_mode_valid": not violations,
        "production_ready": mode == "production" and not violations,
        "violations": violations,
    }


def validate_startup_security() -> None:
    state = security_policy_state()
    violations = cast(list[str], state["violations"])
    if violations:
        joined = ", ".join(str(item) for item in violations)
        raise RuntimeError(f"unsafe production security configuration: {joined}")


def secure_cookies_enabled() -> bool:
    return bool(security_policy_state()["secure_cookies"])


def hsts_enabled() -> bool:
    return bool(security_policy_state()["hsts_enabled"])
