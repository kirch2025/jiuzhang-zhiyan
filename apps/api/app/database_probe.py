from collections.abc import Callable

import psycopg

from .system_settings_schemas import ConnectionTestResult, DatabaseConnectionInput


def test_database_connection(
    config: DatabaseConnectionInput,
    connector: Callable[..., psycopg.Connection[tuple[object, ...]]] = psycopg.connect,
) -> ConnectionTestResult:
    try:
        with connector(
            host=config.host,
            port=config.port,
            user=config.username,
            password=config.password.get_secret_value(),
            dbname=config.database,
            sslmode=config.sslmode,
            connect_timeout=5,
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("select current_setting('server_version')")
                row = cursor.fetchone()
        version = str(row[0]) if row else None
        return ConnectionTestResult(ok=True, message="连接成功", server_version=version)
    except psycopg.Error:
        return ConnectionTestResult(
            ok=False,
            message="连接失败，请检查地址、端口、凭据、数据库和网络策略",
        )
