from pathlib import Path

from app.audit_service import classify_operation, sanitize_detail


def test_audit_detail_redacts_secret_like_fields_recursively() -> None:
    result = sanitize_detail(
        {
            "changed_fields": ["model", "api_key"],
            "api_key": "must-not-survive",
            "nested": {"session_token": "must-not-survive", "status": "ready"},
        }
    )
    assert result == {
        "changed_fields": ["model", "api_key"],
        "api_key": "[REDACTED]",
        "nested": {"session_token": "[REDACTED]", "status": "ready"},
    }


def test_operation_categories_cover_platform_risk_domains() -> None:
    assert classify_operation("/api/v1/system/database")[0] == "configuration"
    assert classify_operation("/api/v1/data/sync/foundation")[0] == "data"
    assert classify_operation("/api/v1/ai/security-analysis")[0] == "ai"
    assert classify_operation("/api/v1/models/tradeability")[0] == "gate"
    assert classify_operation("/api/v1/models/linear-factor")[0] == "research"


def test_audit_migration_is_append_only_and_hash_chained() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0036_platform_audit_trail.sql"
    ).read_text("utf-8")
    assert "platform_audit_event" in migration
    assert "payload_json" in migration
    assert "previous_hash" in migration
    assert "event_hash" in migration
    assert "BEFORE UPDATE OR DELETE" in migration
    assert "append-only" in migration


def test_audit_source_never_reads_request_bodies() -> None:
    middleware = (
        Path(__file__).resolve().parents[1] / "app" / "audit_middleware.py"
    ).read_text("utf-8")
    assert "request.body" not in middleware
    assert "request.json" not in middleware
    assert "X-Jiuzhang-Audit-Event" in middleware

