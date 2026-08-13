from __future__ import annotations

import hashlib
from contextlib import nullcontext
from pathlib import Path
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
