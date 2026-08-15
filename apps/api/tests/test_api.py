import os
from pathlib import Path

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config_store import EncryptedBootstrapStore
from app.credential_probe import probe_mimo, probe_tushare
from app.main import app, get_store
from app.schemas import AiModelInput, DatabaseConnectionInput, DataSourcesInput


def test_health() -> None:
    client = TestClient(app)
    response = client.get("/health", headers={"X-Request-ID": "test-request-001"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "test-request-001"
    assert response.json() == {
        "status": "ok",
        "service": "jiuzhang-api",
        "version": "0.1.0",
    }


def test_readiness_allows_initial_configuration(tmp_path: Path) -> None:
    store = EncryptedBootstrapStore(
        tmp_path,
        Fernet.generate_key().decode("ascii"),
    )
    app.dependency_overrides[get_store] = lambda: store
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["checks"] == {
        "encrypted_settings": "ready",
        "postgresql": "unconfigured",
        "data_sources": "unconfigured",
        "ai_model": "unconfigured",
        "security_policy": "ready",
    }


def test_readiness_rejects_unreadable_encrypted_settings(tmp_path: Path) -> None:
    store = EncryptedBootstrapStore(
        tmp_path,
        Fernet.generate_key().decode("ascii"),
    )
    (tmp_path / "bootstrap-config.json").write_text(
        '{"version":1,"ciphertext":"invalid","updated_at":"now"}',
        encoding="utf-8",
    )
    app.dependency_overrides[get_store] = lambda: store
    try:
        response = TestClient(app).get("/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "System settings or PostgreSQL readiness check failed"
    )


def test_sprint_1b_routes_are_exposed() -> None:
    paths = TestClient(app).get("/openapi.json").json()["paths"]

    assert "/api/v1/system/data-sources/tdx-health" in paths
    assert "/api/v1/system/access-policy" in paths
    assert "/api/v1/system/metrics" in paths
    assert "/api/v1/system/task-runner" in paths
    assert "/api/v1/research/snapshot/current" in paths
    assert "/api/v1/system/automation/daily-sync" in paths
    assert "/api/v1/system/automation/workflows" in paths
    assert "/api/v1/market/indices/realtime" in paths
    assert "/api/v1/market/heatmap" in paths
    assert "/api/v1/market/company-geography" in paths
    assert "/api/v1/market/dragon-tiger" in paths
    assert "/api/v1/market/regime" in paths
    assert "/api/v1/market/capital-flow" in paths
    assert "/api/v1/data/sync/daily-backfill" in paths
    assert "/api/v1/data/sync/reference-backfill" in paths
    assert "/api/v1/data/sync/dividend-backfill" in paths
    assert "/api/v1/data/sync/market-evidence" in paths
    assert "/api/v1/data/quality/summary" in paths
    assert "/api/v1/data/coverage" in paths
    assert "/api/v1/market/securities/{ts_code}/adjustment-factors" in paths
    assert "/api/v1/market/securities/{ts_code}/dividends" in paths
    assert "/api/v1/market/securities/{ts_code}/trading-halts" in paths
    assert "/api/v1/factors/calculate" in paths
    assert "/api/v1/factors/overview" in paths
    assert "/api/v1/factors/definitions" in paths
    assert "/api/v1/screener/configuration" in paths
    assert "/api/v1/screener/evaluate" in paths
    assert "/api/v1/screener/evaluations/{run_id}/financial-quality" in paths
    assert "/api/v1/screener/evaluations/{run_id}/ai-review" in paths
    assert "/api/v1/screener/evaluations/{run_id}/ai-review/status" in paths
    assert "/api/v1/factors/securities/{ts_code}" in paths
    assert "/api/v1/factors/research/calculate" in paths
    assert "/api/v1/factors/research/overview" in paths
    assert "/api/v1/factors/research/evaluations" in paths
    assert "/api/v1/factors/research/evaluations/{factor_code}" in paths
    assert "/api/v1/models/linear/calculate" in paths
    assert "/api/v1/models/linear/overview" in paths
    assert "/api/v1/models/linear/weights" in paths
    assert "/api/v1/models/linear/metrics" in paths
    assert "/api/v1/models/linear/portfolio" in paths
    assert "/api/v1/models/linear/rebalances" in paths
    assert (
        "/api/v1/models/linear/rebalances/{signal_trade_date}/constituents"
        in paths
    )
    assert "/api/v1/models/turnover-control/calculate" in paths
    assert "/api/v1/models/turnover-control/overview" in paths
    assert "/api/v1/models/turnover-control/metrics" in paths
    assert "/api/v1/models/turnover-control/rebalances" in paths
    assert (
        "/api/v1/models/turnover-control/"
        "rebalances/{signal_trade_date}/constituents"
        in paths
    )
    assert "/api/v1/models/score-stability/calculate" in paths
    assert "/api/v1/models/score-stability/runs/{run_id}" in paths
    assert "/api/v1/models/score-stability/overview" in paths
    assert "/api/v1/models/score-stability/metrics" in paths
    assert "/api/v1/models/score-stability/rebalances" in paths
    assert (
        "/api/v1/models/score-stability/"
        "rebalances/{signal_trade_date}/constituents"
        in paths
    )
    assert "/api/v1/models/executable-portfolio/calculate" in paths
    assert "/api/v1/models/executable-portfolio/runs/{run_id}" in paths
    assert "/api/v1/models/executable-portfolio/overview" in paths
    assert "/api/v1/models/executable-portfolio/metrics" in paths
    assert "/api/v1/models/executable-portfolio/rebalances" in paths
    assert (
        "/api/v1/models/executable-portfolio/"
        "rebalances/{signal_trade_date}/constituents"
        in paths
    )
    assert (
        "/api/v1/models/executable-portfolio/"
        "rebalances/{signal_trade_date}/orders"
        in paths
    )
    assert "/api/v1/models/terminal-positions/calculate" in paths
    assert "/api/v1/models/terminal-positions/runs/{run_id}" in paths
    assert "/api/v1/models/terminal-positions/overview" in paths
    assert "/api/v1/models/terminal-positions/episodes" in paths
    assert (
        "/api/v1/models/terminal-positions/"
        "episodes/{ts_code}/{acquired_trade_date}/retries"
        in paths
    )
    assert "/api/v1/models/portfolio-nav/calculate" in paths
    assert "/api/v1/models/portfolio-nav/runs/{run_id}" in paths
    assert "/api/v1/models/portfolio-nav/overview" in paths
    assert "/api/v1/models/portfolio-nav/daily" in paths
    assert (
        "/api/v1/models/portfolio-nav/daily/{trade_date}/positions"
        in paths
    )
    assert (
        "/api/v1/models/portfolio-nav/daily/{trade_date}/trades"
        in paths
    )
    assert "/api/v1/models/portfolio-nav/corporate-actions" in paths
    assert "/api/v1/models/broker-execution/calculate" in paths
    assert "/api/v1/models/broker-execution/runs/{run_id}" in paths
    assert "/api/v1/models/broker-execution/overview" in paths
    assert "/api/v1/models/broker-execution/daily" in paths
    assert (
        "/api/v1/models/broker-execution/daily/{trade_date}/positions"
        in paths
    )
    assert (
        "/api/v1/models/broker-execution/daily/{trade_date}/orders"
        in paths
    )
    assert "/api/v1/models/broker-execution/corporate-actions" in paths
    assert "/api/v1/models/risk-monitor/calculate" in paths
    assert "/api/v1/models/risk-monitor/runs/{run_id}" in paths
    assert "/api/v1/models/risk-monitor/overview" in paths
    assert "/api/v1/models/risk-monitor/daily" in paths
    assert "/api/v1/models/risk-monitor/alerts" in paths
    assert "/api/v1/models/risk-monitor/alert-summary" in paths
    assert "/api/v1/models/research-freshness" in paths
    assert "/api/v1/models/research-advancement/calculate" in paths
    assert "/api/v1/models/research-advancement/runs/{run_id}" in paths
    assert "/api/v1/data/tradeability/calculate" in paths
    assert "/api/v1/data/tradeability/runs/{run_id}" in paths
    assert "/api/v1/data/tradeability/overview" in paths
    assert "/api/v1/data/tradeability/snapshots" in paths
    assert "/api/v1/data/tradeability/orders/check" in paths
    assert "/api/v1/data/tradeability/defense" in paths
    assert "/api/v1/ai/strategy-analysis" in paths
    assert "/api/v1/ai/strategy-analysis/latest" in paths
    assert "/api/v1/ai/security-analysis" in paths
    assert "/api/v1/ai/security-analysis/latest" in paths
    assert "/api/v1/data/sync/jobs" in paths
    assert "/api/v1/data/batches" in paths
    assert "/api/v1/data/quality/issues" in paths
    assert "/api/v1/market/securities" in paths
    assert "/api/v1/market/securities/{ts_code}/daily" in paths
    assert "/api/v1/market/securities/{ts_code}/research-profile" in paths
    assert "/api/v1/market/securities/{ts_code}/financials" in paths
    assert "/api/v1/market/intraday/readiness" in paths
    assert "/api/v1/market/intraday/state" in paths


def test_runtime_metrics_are_sanitized_and_reject_invalid_request_ids(tmp_path: Path) -> None:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    app.dependency_overrides[get_store] = lambda: store
    client = TestClient(app)
    try:
        response = client.get("/health", headers={"X-Request-ID": "not valid / secret"})
        metrics = client.get("/api/v1/system/metrics")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "not valid / secret"
    assert len(response.headers["X-Request-ID"]) == 32
    assert metrics.status_code == 200
    payload = metrics.json()
    assert payload["request_count"] >= 2
    assert payload["server_error_count"] >= 0
    assert set(payload["database_pool"]) == {
        "pool_count",
        "pool_size",
        "pool_available",
        "requests_waiting",
        "requests_errors",
    }
    assert payload["durable_queue"] == {"queued": 0, "running": 0, "failed_24h": 0}
    assert payload["database_available"] is False


def test_encrypted_store_never_returns_password(tmp_path: Path) -> None:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    state = store.save_database(
        DatabaseConnectionInput(
            host="postgres.internal",
            username="jiuzhang_app",
            password="never-return-this",
            database="jiuzhang_zhiyan",
        )
    )

    assert state.configured is True
    assert state.password_configured is True
    assert "password" not in state.model_dump()
    assert "never-return-this" not in (tmp_path / "bootstrap-config.json").read_text("utf-8")


def test_migration_database_credential_is_separate_and_encrypted(tmp_path: Path) -> None:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    config = DatabaseConnectionInput(
        host="postgres.internal",
        username="jiuzhang_migrator",
        password="migration-password-never-returned",
        database="jiuzhang_zhiyan",
    )

    store.save_migration_database(config)

    raw = store.raw_migration_database()
    assert raw is not None
    assert raw["username"] == "jiuzhang_migrator"
    encrypted = (tmp_path / "database-migration.json").read_text("utf-8")
    assert "migration-password-never-returned" not in encrypted


def test_empty_database_state(tmp_path: Path) -> None:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    app.dependency_overrides[get_store] = lambda: store
    try:
        response = TestClient(app).get("/api/v1/system/database")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["configured"] is False


def test_automation_schedule_is_encrypted_and_returned_without_secrets(
    tmp_path: Path,
) -> None:
    store = EncryptedBootstrapStore(
        tmp_path,
        Fernet.generate_key().decode("ascii"),
    )
    app.dependency_overrides[get_store] = lambda: store
    try:
        saved = TestClient(app).put(
            "/api/v1/system/automation/daily-sync",
            json={
                "enabled": True,
                "timezone": "Asia/Shanghai",
                "primary_time": "17:30",
                "retry_time": "19:00",
                "max_attempts": 2,
                "advance_research": True,
            },
        )
        loaded = TestClient(app).get("/api/v1/system/automation/daily-sync")
    finally:
        app.dependency_overrides.clear()

    assert saved.status_code == 200
    assert saved.json()["configured"] is True
    assert loaded.status_code == 200
    assert loaded.json()["primary_time"] == "17:30"
    stored = (tmp_path / "automation-schedule.json").read_text("utf-8")
    assert "17:30" not in stored
    assert "Asia/Shanghai" not in stored


def test_master_key_is_created_automatically(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("JIUZHANG_MASTER_KEY", raising=False)
    store = EncryptedBootstrapStore(tmp_path)
    store.save_database(
        DatabaseConnectionInput(
            host="postgres.internal",
            username="jiuzhang_app",
            password="protected-password",
            database="jiuzhang_zhiyan",
        )
    )

    key_path = tmp_path / ("master-key.dpapi" if os.name == "nt" else "master.key")
    assert key_path.exists()
    assert b"protected-password" not in key_path.read_bytes()

    reloaded = EncryptedBootstrapStore(tmp_path).state()
    assert reloaded.configured is True
    assert reloaded.password_configured is True


def test_data_source_and_ai_secrets_are_encrypted_and_never_returned(
    tmp_path: Path,
) -> None:
    store = EncryptedBootstrapStore(tmp_path, Fernet.generate_key().decode("ascii"))
    data_state = store.save_data_sources(
        DataSourcesInput(
            tushare_token="test-tushare-token-protected",
            tdx_access_key="TDX-test-access-key-protected",
        )
    )
    ai_state = store.save_ai_model(
        AiModelInput(
            base_url="https://token-plan-cn.xiaomimimo.com/v1",
            model="mimo-v2.5-pro",
            api_key="tp-test-key-protected",
        )
    )

    assert data_state.configured is True
    assert data_state.tushare_token_configured is True
    assert data_state.tdx_access_key_configured is True
    assert "test-tushare-token-protected" not in data_state.model_dump_json()
    assert ai_state.configured is True
    assert ai_state.api_key_configured is True
    assert "api_key" not in ai_state.model_dump()

    data_file = (tmp_path / "data-sources.json").read_text("utf-8")
    ai_file = (tmp_path / "ai-model.json").read_text("utf-8")
    assert "test-tushare-token-protected" not in data_file
    assert "TDX-test-access-key-protected" not in data_file
    assert "tp-test-key-protected" not in ai_file


def test_external_credential_probes_do_not_expose_secrets() -> None:
    data_config = DataSourcesInput(
        tushare_token="test-tushare-token-protected",
        tdx_access_key="TDX-test-access-key-protected",
    )
    ai_config = AiModelInput(
        base_url="https://token-plan-cn.xiaomimimo.com/v1",
        model="mimo-v2.5-pro",
        api_key="tp-test-key-protected",
    )

    tushare_transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 0, "data": {"fields": [], "items": []}})
    )
    mimo_transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"data": [{"id": "mimo-v2.5-pro"}]})
    )
    tushare_result = probe_tushare(data_config, tushare_transport)
    mimo_result = probe_mimo(ai_config, mimo_transport)

    assert tushare_result.ok is True
    assert mimo_result.ok is True
    combined = tushare_result.model_dump_json() + mimo_result.model_dump_json()
    assert "test-tushare-token-protected" not in combined
    assert "tp-test-key-protected" not in combined
