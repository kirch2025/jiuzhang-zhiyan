import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psycopg

MIGRATION_LOCK_ID = 932_028_001


class MigrationError(RuntimeError):
    """Raised when a schema migration cannot be safely applied."""


def migration_directory() -> Path:
    return Path(__file__).resolve().parents[1] / "migrations"


def _validate_schema_name(schema: str) -> str:
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
        raise MigrationError("数据库迁移Schema名称无效")
    return schema


def _migration_manifest() -> dict[str, tuple[Path, str]]:
    files = sorted(migration_directory().glob("*.sql"))
    if not files:
        raise MigrationError("未找到数据库迁移文件")
    return {
        path.stem: (path, hashlib.sha256(path.read_bytes()).hexdigest()) for path in files
    }


def _validate_existing(
    existing: Mapping[str, str],
    manifest: Mapping[str, tuple[Path, str]],
) -> list[str]:
    for version, checksum in existing.items():
        item = manifest.get(version)
        if item is None:
            raise MigrationError(f"数据库包含本地不存在的迁移{version}，禁止继续")
        if item[1] != checksum:
            raise MigrationError(f"迁移{version}校验和不一致，禁止继续")
    return [version for version in manifest if version not in existing]


def verify_migrations(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    schema: str = "public",
) -> None:
    """Verify the deployed schema without requiring any DDL privilege."""

    manifest = _migration_manifest()
    schema = _validate_schema_name(schema)
    try:
        relation = connection.execute(
            "select to_regclass(%s) as relation",
            (f"{schema}.schema_migration",),
        ).fetchone()
        if relation is None or relation["relation"] is None:
            raise MigrationError("数据库尚未初始化，请先执行 tools/harness.ps1 migrate")
        existing_rows = connection.execute(
            f"select version, checksum from {schema}.schema_migration"
        ).fetchall()
    except psycopg.Error as exc:
        raise MigrationError("数据库迁移状态校验失败") from exc

    existing = {str(row["version"]): str(row["checksum"]) for row in existing_rows}
    pending = _validate_existing(existing, manifest)
    if pending:
        preview = "、".join(pending[:3])
        suffix = "等" if len(pending) > 3 else ""
        raise MigrationError(
            f"数据库存在未应用迁移：{preview}{suffix}；请先执行 tools/harness.ps1 migrate"
        )


def apply_migrations(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    allow_changes: bool = False,
    schema: str = "public",
    target_version: str | None = None,
) -> list[str]:
    """Validate by default; mutate the schema only from an explicit operator command."""

    if not allow_changes:
        verify_migrations(connection, schema=schema)
        return []

    manifest = _migration_manifest()
    schema = _validate_schema_name(schema)
    if target_version is not None and target_version not in manifest:
        raise MigrationError(f"目标迁移{target_version}不存在")
    applied: list[str] = []

    try:
        with connection.transaction():
            connection.execute("select pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_ID,))
            connection.execute(
                "select set_config('search_path', %s, true)",
                (f"{schema},public",),
            )
            connection.execute(
                f"""
                create table if not exists {schema}.schema_migration (
                    version text primary key,
                    checksum text not null,
                    applied_at timestamptz not null default now()
                )
                """
            )
            existing_rows = connection.execute(
                f"select version, checksum from {schema}.schema_migration"
            ).fetchall()
            existing = {str(row["version"]): str(row["checksum"]) for row in existing_rows}
            pending = _validate_existing(existing, manifest)
            if target_version is not None:
                ordered_versions = list(manifest)
                target_index = ordered_versions.index(target_version)
                allowed_versions = set(ordered_versions[: target_index + 1])
                pending = [version for version in pending if version in allowed_versions]

            for version in pending:
                path, checksum = manifest[version]
                sql = path.read_text("utf-8")
                connection.execute(sql, prepare=False)
                connection.execute(
                    f"insert into {schema}.schema_migration(version, checksum) "
                    "values (%s, %s)",
                    (version, checksum),
                )
                applied.append(version)
    except psycopg.Error as exc:
        raise MigrationError("数据库迁移执行失败") from exc
    return applied
