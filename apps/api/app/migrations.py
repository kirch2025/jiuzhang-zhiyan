import hashlib
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from threading import RLock
from typing import Any

import psycopg

MIGRATION_LOCK_ID = 932_028_001
# 0117 was first deployed with an unconditional research-only seed row.  Fresh
# databases do not necessarily contain that security, so the corrected SQL
# makes the seed conditional.  Accept only the exact deployed checksum while
# continuing to fail closed for every other historical migration mutation.
LEGACY_MIGRATION_CHECKSUMS: Mapping[str, frozenset[str]] = {
    "0117_terminal_security_successor_evidence": frozenset(
        {"f146adb5962fa3a1522948a4c4e560e770bf08e4ddd4aefdd7f94a23dfceeb93"}
    )
}
_verification_lock = RLock()
_verified_schema_keys: set[tuple[str, str, str, str, str]] = set()


class MigrationError(RuntimeError):
    """Raised when a schema migration cannot be safely applied."""


def migration_directory() -> Path:
    return Path(__file__).resolve().parents[1] / "migrations"


def _validate_schema_name(schema: str) -> str:
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
        raise MigrationError("数据库迁移Schema名称无效")
    return schema


@lru_cache(maxsize=8)
def _manifest_from_snapshot(
    snapshot: tuple[tuple[str, int, int], ...],
) -> dict[str, tuple[Path, str]]:
    files = [Path(item[0]) for item in snapshot]
    return {
        path.stem: (path, hashlib.sha256(path.read_bytes()).hexdigest()) for path in files
    }


def _migration_manifest() -> dict[str, tuple[Path, str]]:
    files = sorted(migration_directory().glob("*.sql"))
    if not files:
        raise MigrationError("未找到数据库迁移文件")
    snapshot = tuple(
        (str(path.resolve()), path.stat().st_mtime_ns, path.stat().st_size)
        for path in files
    )
    return _manifest_from_snapshot(snapshot)


def migration_versions() -> tuple[str, ...]:
    """Return the ordered migration contract used by tests and operators."""

    return tuple(_migration_manifest())


def latest_migration_version() -> str:
    return migration_versions()[-1]


def _verification_key(
    connection: psycopg.Connection[dict[str, Any]],
    schema: str,
    manifest: Mapping[str, tuple[Path, str]],
) -> tuple[str, str, str, str, str] | None:
    info = getattr(connection, "info", None)
    if info is None:
        return None
    host = str(getattr(info, "host", "") or "")
    port = str(getattr(info, "port", "") or "")
    database = str(getattr(info, "dbname", "") or "")
    if not database:
        return None
    digest = hashlib.sha256(
        "|".join(f"{version}:{item[1]}" for version, item in manifest.items()).encode(
            "utf-8"
        )
    ).hexdigest()
    return host, port, database, schema, digest


def clear_migration_verification_cache() -> None:
    with _verification_lock:
        _verified_schema_keys.clear()


def _validate_existing(
    existing: Mapping[str, str],
    manifest: Mapping[str, tuple[Path, str]],
) -> list[str]:
    for version, checksum in existing.items():
        item = manifest.get(version)
        if item is None:
            raise MigrationError(f"数据库包含本地不存在的迁移{version}，禁止继续")
        accepted_checksums = LEGACY_MIGRATION_CHECKSUMS.get(version, frozenset())
        if item[1] != checksum and checksum not in accepted_checksums:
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
    verification_key = _verification_key(connection, schema, manifest)
    if verification_key is not None:
        with _verification_lock:
            if verification_key in _verified_schema_keys:
                return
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
    if verification_key is not None:
        with _verification_lock:
            _verified_schema_keys.add(verification_key)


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

    clear_migration_verification_cache()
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
