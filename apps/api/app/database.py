from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .config_store import EncryptedBootstrapStore


class DatabaseUnavailableError(RuntimeError):
    """Raised when the authoritative PostgreSQL connection is unavailable."""


@contextmanager
def open_database(
    store: EncryptedBootstrapStore | None = None,
    config_override: dict[str, Any] | None = None,
) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    config = config_override or (store or EncryptedBootstrapStore()).raw_database()
    if config is None:
        raise DatabaseUnavailableError("PostgreSQL尚未配置")
    try:
        connection = psycopg.connect(
            host=config["host"],
            port=config["port"],
            user=config["username"],
            password=config["password"],
            dbname=config["database"],
            sslmode=config["sslmode"],
            connect_timeout=8,
            row_factory=dict_row,
        )
    except psycopg.Error as exc:
        raise DatabaseUnavailableError("无法连接权威PostgreSQL数据库") from exc
    try:
        with connection:
            yield connection
    finally:
        connection.close()
