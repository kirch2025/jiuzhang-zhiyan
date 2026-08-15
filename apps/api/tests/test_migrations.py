from __future__ import annotations

import hashlib
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app import migrations
from app.migrations import MigrationError


class _Result:
    def __init__(
        self,
        *,
        one: dict[str, Any] | None = None,
        many: list[dict[str, Any]] | None = None,
    ):
        self._one = one
        self._many = many or []

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _Connection:
    def __init__(self, results: list[_Result]):
        self.results = results
        self.statements: list[str] = []

    def execute(self, statement: str, *_args: Any, **_kwargs: Any) -> _Result:
        self.statements.append(statement.strip())
        return self.results.pop(0) if self.results else _Result()

    def transaction(self) -> nullcontext[None]:
        return nullcontext()


class _RealisticConnection(_Connection):
    info = SimpleNamespace(host="127.0.0.1", port=5432, dbname="cache-test")


def _manifest_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "migrations"
    directory.mkdir()
    (directory / "0001_initial.sql").write_text("select 1;", encoding="utf-8")
    return directory


def test_default_migration_check_never_executes_ddl(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = _manifest_dir(tmp_path)
    checksum = hashlib.sha256((directory / "0001_initial.sql").read_bytes()).hexdigest()
    monkeypatch.setattr(migrations, "migration_directory", lambda: directory)
    connection = _Connection(
        [
            _Result(one={"relation": "schema_migration"}),
            _Result(many=[{"version": "0001_initial", "checksum": checksum}]),
        ]
    )

    assert migrations.apply_migrations(connection) == []
    assert all("create table" not in statement.lower() for statement in connection.statements)
    assert all("pg_advisory" not in statement.lower() for statement in connection.statements)


def test_repeated_runtime_migration_check_uses_process_verification_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    migrations.clear_migration_verification_cache()
    directory = _manifest_dir(tmp_path)
    checksum = hashlib.sha256((directory / "0001_initial.sql").read_bytes()).hexdigest()
    monkeypatch.setattr(migrations, "migration_directory", lambda: directory)
    connection = _RealisticConnection(
        [
            _Result(one={"relation": "schema_migration"}),
            _Result(many=[{"version": "0001_initial", "checksum": checksum}]),
        ]
    )

    assert migrations.apply_migrations(connection) == []
    first_statement_count = len(connection.statements)
    assert migrations.apply_migrations(connection) == []

    assert first_statement_count == 2
    assert len(connection.statements) == first_statement_count


def test_default_migration_check_fails_closed_when_pending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(migrations, "migration_directory", lambda: _manifest_dir(tmp_path))
    connection = _Connection(
        [
            _Result(one={"relation": "schema_migration"}),
            _Result(many=[]),
        ]
    )

    with pytest.raises(MigrationError, match="未应用迁移"):
        migrations.apply_migrations(connection)


def test_explicit_migration_command_is_the_only_ddl_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(migrations, "migration_directory", lambda: _manifest_dir(tmp_path))
    connection = _Connection([_Result(), _Result(), _Result(many=[]), _Result(), _Result()])

    assert migrations.apply_migrations(connection, allow_changes=True) == ["0001_initial"]
    assert any("pg_advisory_xact_lock" in statement for statement in connection.statements)
    assert any(
        "create table if not exists public.schema_migration" in statement
        for statement in connection.statements
    )


def test_migration_schema_identifier_is_strictly_bounded() -> None:
    connection = _Connection([])

    with pytest.raises(MigrationError, match="Schema名称无效"):
        migrations.apply_migrations(connection, schema="public; drop schema public")


def test_unknown_target_migration_fails_before_database_access(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(migrations, "migration_directory", lambda: _manifest_dir(tmp_path))
    connection = _Connection([])

    with pytest.raises(MigrationError, match="目标迁移0000_missing不存在"):
        migrations.apply_migrations(
            connection,
            allow_changes=True,
            target_version="0000_missing",
        )


def test_known_corrected_migration_accepts_only_exact_legacy_checksum() -> None:
    version = "0117_terminal_security_successor_evidence"
    current_checksum = "b" * 64
    legacy_checksum = next(iter(migrations.LEGACY_MIGRATION_CHECKSUMS[version]))
    manifest = {version: (Path("0117.sql"), current_checksum)}

    assert migrations._validate_existing({version: legacy_checksum}, manifest) == []
    with pytest.raises(MigrationError, match="校验和不一致"):
        migrations._validate_existing({version: "c" * 64}, manifest)


def test_latest_migration_version_comes_from_ordered_manifest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        migrations,
        "_migration_manifest",
        lambda: {
            "0001_initial": (Path("0001.sql"), "a" * 64),
            "0002_next": (Path("0002.sql"), "b" * 64),
        },
    )

    assert migrations.migration_versions() == ("0001_initial", "0002_next")
    assert migrations.latest_migration_version() == "0002_next"


def test_screener_ai_review_migration_is_append_only_and_manual_only() -> None:
    sql = (
        migrations.migration_directory() / "0116_screener_ai_candidate_review.sql"
    ).read_text(encoding="utf-8")

    assert "CREATE TABLE IF NOT EXISTS screener_ai_review_run" in sql
    assert "CREATE TABLE IF NOT EXISTS screener_ai_review_item" in sql
    assert "target_count BETWEEN 5 AND 10" in sql
    assert "source_candidate_count BETWEEN 1 AND 20" in sql
    assert "automatic_execution_allowed = false" in sql
    assert "BEFORE UPDATE OR DELETE ON screener_ai_review_run" in sql
    assert "BEFORE UPDATE OR DELETE ON screener_ai_review_item" in sql


def test_screener_ai_review_status_events_and_semantic_reuse_are_append_only() -> None:
    sql = (
        migrations.migration_directory() / "0120_screener_ai_review_runtime_status.sql"
    ).read_text(encoding="utf-8")

    assert "candidate_fingerprint" in sql
    assert "reused_from_review_id" in sql
    assert "CREATE TABLE IF NOT EXISTS screener_ai_review_attempt_event" in sql
    assert "status IN ('running', 'succeeded', 'failed')" in sql
    assert "BEFORE UPDATE OR DELETE ON screener_ai_review_attempt_event" in sql
