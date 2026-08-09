import hashlib
from pathlib import Path
from typing import Any

import psycopg

MIGRATION_LOCK_ID = 932_028_001


class MigrationError(RuntimeError):
    """Raised when a schema migration cannot be safely applied."""


def migration_directory() -> Path:
    return Path(__file__).resolve().parents[1] / "migrations"


def apply_migrations(connection: psycopg.Connection[dict[str, Any]]) -> list[str]:
    applied: list[str] = []
    files = sorted(migration_directory().glob("*.sql"))
    if not files:
        raise MigrationError("未找到数据库迁移文件")

    try:
        with connection.transaction():
            connection.execute("select pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_ID,))
            connection.execute(
                """
                create table if not exists schema_migration (
                    version text primary key,
                    checksum text not null,
                    applied_at timestamptz not null default now()
                )
                """
            )
            existing_rows = connection.execute(
                "select version, checksum from schema_migration"
            ).fetchall()
            existing = {str(row["version"]): str(row["checksum"]) for row in existing_rows}

            for path in files:
                version = path.stem
                sql = path.read_text("utf-8")
                checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
                if version in existing:
                    if existing[version] != checksum:
                        raise MigrationError(f"迁移{version}校验和不一致，禁止继续")
                    continue
                connection.execute(sql, prepare=False)
                connection.execute(
                    "insert into schema_migration(version, checksum) values (%s, %s)",
                    (version, checksum),
                )
                applied.append(version)
    except psycopg.Error as exc:
        raise MigrationError("数据库迁移执行失败") from exc
    return applied
