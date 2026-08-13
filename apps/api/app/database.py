from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from threading import RLock
from typing import Any, cast

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .config_store import EncryptedBootstrapStore


class DatabaseUnavailableError(RuntimeError):
    """Raised when the authoritative PostgreSQL connection is unavailable."""


DatabaseConnection = psycopg.Connection[dict[str, Any]]
DatabasePool = ConnectionPool[DatabaseConnection]

_pool_lock = RLock()
_pools: dict[str, DatabasePool] = {}


def _bounded_size(name: str, default: int, *, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return min(maximum, max(minimum, value))


def _pool_key(config: Mapping[str, Any]) -> str:
    identity = {
        "host": str(config["host"]),
        "port": int(config["port"]),
        "username": str(config["username"]),
        "database": str(config["database"]),
        "sslmode": str(config["sslmode"]),
        "credential_digest": hashlib.sha256(
            str(config["password"]).encode("utf-8")
        ).hexdigest(),
    }
    return hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _pool_for(config: Mapping[str, Any]) -> DatabasePool:
    key = _pool_key(config)
    with _pool_lock:
        existing = _pools.get(key)
        if existing is not None:
            return existing

        min_size = _bounded_size("JIUZHANG_DB_POOL_MIN_SIZE", 1, minimum=0, maximum=8)
        max_size = _bounded_size("JIUZHANG_DB_POOL_MAX_SIZE", 8, minimum=1, maximum=32)
        min_size = min(min_size, max_size)
        pool = cast(
            DatabasePool,
            ConnectionPool(
                conninfo="",
                kwargs={
                    "host": str(config["host"]),
                    "port": int(config["port"]),
                    "user": str(config["username"]),
                    "password": str(config["password"]),
                    "dbname": str(config["database"]),
                    "sslmode": str(config["sslmode"]),
                    "connect_timeout": 8,
                    "row_factory": dict_row,
                    "application_name": os.getenv(
                        "JIUZHANG_DB_APPLICATION_NAME", "jiuzhang-api"
                    ),
                },
                min_size=min_size,
                max_size=max_size,
                timeout=8.0,
                max_idle=300.0,
                max_lifetime=1800.0,
                check=ConnectionPool.check_connection,
                name=f"jiuzhang-{key[:10]}",
                open=True,
            ),
        )
        _pools[key] = pool
        return pool


@contextmanager
def open_database(
    store: EncryptedBootstrapStore | None = None,
    config_override: dict[str, Any] | None = None,
) -> Iterator[DatabaseConnection]:
    config = config_override or (store or EncryptedBootstrapStore()).raw_database()
    if config is None:
        raise DatabaseUnavailableError("PostgreSQL尚未配置")
    try:
        pool = _pool_for(config)
        connection = pool.getconn(timeout=8.0)
    except (psycopg.Error, PoolTimeout) as exc:
        raise DatabaseUnavailableError("无法连接权威PostgreSQL数据库") from exc
    try:
        with connection:
            yield connection
    finally:
        pool.putconn(connection)


def database_pool_snapshot() -> dict[str, int]:
    """Return aggregate non-secret pool metrics for readiness and operations."""

    aggregate = {
        "pool_count": 0,
        "pool_size": 0,
        "pool_available": 0,
        "requests_waiting": 0,
        "requests_errors": 0,
    }
    with _pool_lock:
        pools = list(_pools.values())
    aggregate["pool_count"] = len(pools)
    for pool in pools:
        stats = pool.get_stats()
        aggregate["pool_size"] += int(stats.get("pool_size", 0))
        aggregate["pool_available"] += int(stats.get("pool_available", 0))
        aggregate["requests_waiting"] += int(stats.get("requests_waiting", 0))
        aggregate["requests_errors"] += int(stats.get("requests_errors", 0))
    return aggregate


def close_database_pools() -> None:
    """Close every process-local pool, including pools using rotated credentials."""

    with _pool_lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close()
