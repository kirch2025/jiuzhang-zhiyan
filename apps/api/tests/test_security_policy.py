from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.security_headers import SecurityHeadersMiddleware
from app.security_policy import security_policy_state, validate_startup_security


def test_local_security_policy_is_valid_without_production_secrets(monkeypatch) -> None:
    monkeypatch.setenv("JIUZHANG_DEPLOYMENT_MODE", "local")
    monkeypatch.setenv("JIUZHANG_AUTH_DISABLED", "true")
    monkeypatch.delenv("JIUZHANG_OPERATOR_TOKEN", raising=False)

    state = security_policy_state()

    assert state["current_mode_valid"] is True
    assert state["production_ready"] is False
    assert state["violations"] == []
    validate_startup_security()


def test_production_security_policy_fails_closed(monkeypatch) -> None:
    monkeypatch.setenv("JIUZHANG_DEPLOYMENT_MODE", "production")
    monkeypatch.setenv("JIUZHANG_AUTH_DISABLED", "true")
    monkeypatch.delenv("JIUZHANG_SECURE_COOKIES", raising=False)
    monkeypatch.delenv("JIUZHANG_ENABLE_HSTS", raising=False)
    monkeypatch.delenv("JIUZHANG_OPERATOR_TOKEN", raising=False)
    monkeypatch.delenv("JIUZHANG_REQUIRE_OPERATOR_TOKEN", raising=False)

    state = security_policy_state()

    assert state["current_mode_valid"] is False
    assert state["production_ready"] is False
    assert state["violations"] == [
        "authentication_disabled",
        "secure_cookies_disabled",
        "hsts_disabled",
        "operator_token_missing",
        "operator_token_not_required_on_loopback",
    ]
    try:
        validate_startup_security()
    except RuntimeError as exc:
        assert "unsafe production security configuration" in str(exc)
    else:
        raise AssertionError("production startup must reject an unsafe policy")


def test_production_security_policy_accepts_complete_configuration(monkeypatch) -> None:
    monkeypatch.setenv("JIUZHANG_DEPLOYMENT_MODE", "production")
    monkeypatch.setenv("JIUZHANG_AUTH_DISABLED", "false")
    monkeypatch.setenv("JIUZHANG_SECURE_COOKIES", "true")
    monkeypatch.setenv("JIUZHANG_ENABLE_HSTS", "true")
    monkeypatch.setenv("JIUZHANG_OPERATOR_TOKEN", "operator-test-token")
    monkeypatch.setenv("JIUZHANG_REQUIRE_OPERATOR_TOKEN", "true")

    state = security_policy_state()

    assert state["current_mode_valid"] is True
    assert state["production_ready"] is True
    assert state["violations"] == []
    validate_startup_security()


def test_security_headers_cover_success_and_hsts(monkeypatch) -> None:
    monkeypatch.setenv("JIUZHANG_ENABLE_HSTS", "true")
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/probe")
    def probe() -> dict[str, str]:
        return {"status": "ok"}

    response = TestClient(app).get("/probe")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Strict-Transport-Security"].startswith("max-age=31536000")
