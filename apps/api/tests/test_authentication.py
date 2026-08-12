from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.auth_middleware import required_permission
from app.auth_service import (
    AuthPrincipal,
    PasswordPolicyError,
    token_digest,
    validate_password_policy,
)


def principal(*permissions: str) -> AuthPrincipal:
    return AuthPrincipal(
        id=uuid4(),
        username="researcher",
        display_name="研究员",
        role_code="quant_researcher",
        role_name="量化研究员",
        permissions=frozenset(permissions),
        must_change_password=False,
        session_id=uuid4(),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def test_password_policy_requires_length_case_digit_and_symbol() -> None:
    validate_password_policy("Research$2026", "admin")
    with pytest.raises(PasswordPolicyError):
        validate_password_policy("password123", "admin")
    with pytest.raises(PasswordPolicyError):
        validate_password_policy("Admin$Password2026", "admin")


def test_session_tokens_are_stored_as_one_way_digests() -> None:
    raw = "a-session-token-that-must-not-be-stored"
    digest = token_digest(raw)
    assert raw not in digest
    assert len(digest) == 64


def test_role_permissions_fail_closed() -> None:
    user = principal("research.read", "research.execute")
    assert user.permits("research.read") is True
    assert user.permits("data.manage") is False
    assert principal("*").permits("user.manage") is True


def test_mutating_routes_have_explicit_permission_boundaries() -> None:
    assert required_permission("/api/v1/audit/events", "GET") == "audit.read"
    assert required_permission("/api/v1/system/database", "PUT") == "system.configure"
    assert required_permission("/api/v1/system/automation/daily-sync", "PUT") == "automation.manage"
    assert (
        required_permission("/api/v1/system/automation/workflows", "POST")
        == "automation.manage"
    )
    assert required_permission("/api/v1/data/sync", "POST") == "data.manage"
    assert required_permission("/api/v1/ai/strategy-analysis", "POST") == "ai.execute"
    assert required_permission("/api/v1/models/forward-advancement", "POST") == "research.execute"
    assert required_permission("/api/v1/auth/change-password", "POST") is None
