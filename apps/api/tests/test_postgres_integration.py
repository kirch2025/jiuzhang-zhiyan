from __future__ import annotations

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config_store import EncryptedBootstrapStore
from app.database import close_database_pools, database_pool_snapshot, open_database
from app.migrations import apply_migrations, latest_migration_version, verify_migrations

pytestmark = pytest.mark.postgres_integration


def _required_config(store: EncryptedBootstrapStore, *, migration: bool) -> dict[str, object]:
    config = store.raw_migration_database() if migration else store.raw_database()
    if config is not None:
        return config
    if os.getenv("JIUZHANG_REQUIRE_POSTGRES_INTEGRATION") == "1":
        pytest.fail("真实PostgreSQL集成测试已设为必需，但受保护数据库配置不存在")
    pytest.skip("真实PostgreSQL配置未提供")


def _connect(config: dict[str, object], *, autocommit: bool = False):
    return psycopg.connect(
        host=str(config["host"]),
        port=int(config["port"]),
        user=str(config["username"]),
        password=str(config["password"]),
        dbname=str(config["database"]),
        sslmode=str(config["sslmode"]),
        connect_timeout=8,
        autocommit=autocommit,
        row_factory=dict_row,
    )


def test_full_migration_chain_runs_in_isolated_schema_and_cleans_up() -> None:
    store = EncryptedBootstrapStore()
    migration_config = _required_config(store, migration=True)
    schema = f"jz_integration_{uuid4().hex}"

    with _connect(migration_config, autocommit=True) as connection:
        connection.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
        try:
            before_correction = apply_migrations(
                connection,
                allow_changes=True,
                schema=schema,
                target_version="0047_governance_metric_semantics",
            )
            batch_id = uuid4()
            connection.execute(
                sql.SQL(
                    "insert into {}.data_batch("
                    "id, source, dataset, mode, status"
                    ") values (%s, 'integration_fixture', 'security_master', "
                    "'bootstrap', 'succeeded')"
                ).format(sql.Identifier(schema)),
                (batch_id,),
            )
            connection.execute(
                sql.SQL(
                    "insert into {}.security_master("
                    "ts_code, symbol, name, exchange, list_status, source, source_batch_id"
                    ") values ("
                    "'001872.SZ', '001872', '招商港口', 'SZSE', 'L', "
                    "'integration_fixture', %s)"
                ).format(sql.Identifier(schema)),
                (batch_id,),
            )
            connection.execute(
                sql.SQL(
                    "insert into {}.security_code_alias("
                    "alias_code, canonical_ts_code, valid_from, valid_to, "
                    "source, source_batch_id, metadata"
                    ") values ("
                    "'000022.SZ', '001872.SZ', date '1993-05-05', "
                    "date '2018-12-20', 'integration_fixture', %s, "
                    "%s)"
                ).format(sql.Identifier(schema)),
                (batch_id, Jsonb({"fixture": True})),
            )
            after_correction = apply_migrations(
                connection,
                allow_changes=True,
                schema=schema,
            )
            applied = [*before_correction, *after_correction]
            verify_migrations(connection, schema=schema)
            table_count = connection.execute(
                """
                select count(*)::integer as table_count
                from pg_tables
                where schemaname=%s
                """,
                (schema,),
            ).fetchone()
            release_count = connection.execute(
                sql.SQL("select count(*)::integer as release_count from {}.{} ").format(
                    sql.Identifier(schema), sql.Identifier("production_release_pointer")
                )
            ).fetchone()

            assert applied[0] == "0001_sprint1a_foundation"
            assert applied[-1] == latest_migration_version()
            corrected_alias = connection.execute(
                sql.SQL(
                    "select valid_to from {}.security_code_alias "
                    "where alias_code='000022.SZ' and canonical_ts_code='001872.SZ'"
                ).format(sql.Identifier(schema))
            ).fetchone()
            assert corrected_alias is not None
            assert corrected_alias["valid_to"].isoformat() == "2018-12-25"
            assert table_count is not None and int(table_count["table_count"]) >= 150
            assert release_count is not None and int(release_count["release_count"]) == 0
        finally:
            connection.execute(
                sql.SQL("drop schema if exists {} cascade").format(sql.Identifier(schema))
            )


def test_runtime_role_is_read_only_for_schema_and_release_governance() -> None:
    store = EncryptedBootstrapStore()
    runtime_config = _required_config(store, migration=False)

    with _connect(runtime_config) as connection:
        verify_migrations(connection)
        privileges = connection.execute(
            """
            select current_user as role_name,
                   has_schema_privilege(current_user, 'public', 'create') as schema_create,
                   has_table_privilege(
                       current_user, 'public.schema_migration', 'insert'
                   ) as migration_insert,
                   has_table_privilege(
                       current_user, 'public.production_release_pointer', 'insert'
                   ) as release_insert,
                   has_table_privilege(
                       current_user, 'public.daily_bar', 'maintain'
                   ) as daily_bar_maintain,
                   has_table_privilege(
                       current_user, 'public.financial_report_metric', 'maintain'
                   ) as financial_report_maintain
            """
        ).fetchone()

    assert privileges is not None
    assert privileges["role_name"] == "jiuzhang_app"
    assert privileges["schema_create"] is False
    assert privileges["migration_insert"] is False
    assert privileges["release_insert"] is False
    assert privileges["daily_bar_maintain"] is True
    assert privileges["financial_report_maintain"] is True


def test_runtime_connections_are_reused_through_the_bounded_pool() -> None:
    store = EncryptedBootstrapStore()
    _required_config(store, migration=False)
    close_database_pools()
    try:
        with open_database(store) as connection:
            first = connection.execute("select current_user as role_name").fetchone()
        with open_database(store) as connection:
            second = connection.execute("select current_user as role_name").fetchone()
        snapshot = database_pool_snapshot()
    finally:
        close_database_pools()

    assert first is not None and first["role_name"] == "jiuzhang_app"
    assert second is not None and second["role_name"] == "jiuzhang_app"
    assert snapshot["pool_count"] == 1
    assert 1 <= snapshot["pool_size"] <= 8


def test_database_query_errors_remain_typed_and_are_not_masked_as_connectivity() -> None:
    store = EncryptedBootstrapStore()
    _required_config(store, migration=False)
    close_database_pools()
    try:
        with pytest.raises(psycopg.errors.UndefinedTable):
            with open_database(store) as connection:
                connection.execute("select * from table_that_must_not_exist")
    finally:
        close_database_pools()
