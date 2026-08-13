from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.config_store import EncryptedBootstrapStore
from app.migrations import verify_migrations
from app.system_settings_schemas import DatabaseConnectionInput

ROLE_LOCK_ID = 932_028_002
APP_ROLE = "jiuzhang_app"
MIGRATOR_ROLE = "jiuzhang_migrator"
READ_ONLY_RUNTIME_TABLES = ("schema_migration", "production_release_pointer")
APPEND_ONLY_TABLES = (
    "auth_audit_event",
    "backtest_beta_constraint_audit",
    "backtest_beta_soft_adjustment_audit",
    "backtest_order_audit",
    "broker_execution_order_audit",
    "executable_portfolio_order_audit",
    "forward_shadow_order_audit",
    "platform_audit_event",
    "portfolio_nav_corporate_action_audit",
    "portfolio_nav_trade_audit",
)


def _role_statement(role: str, password: str, *, exists: bool) -> sql.Composed:
    action = sql.SQL("alter role") if exists else sql.SQL("create role")
    return sql.SQL("{} {} login password {} nosuperuser nocreatedb nocreaterole "
                   "noinherit noreplication nobypassrls").format(
        action,
        sql.Identifier(role),
        sql.Literal(password),
    )


def _config(raw: dict[str, Any], *, username: str, password: str) -> DatabaseConnectionInput:
    return DatabaseConnectionInput(
        host=str(raw["host"]),
        port=int(raw["port"]),
        username=username,
        password=password,
        database=str(raw["database"]),
        sslmode=str(raw["sslmode"]),
    )


def _connect(config: DatabaseConnectionInput) -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(
        host=config.host,
        port=config.port,
        user=config.username,
        password=config.password.get_secret_value(),
        dbname=config.database,
        sslmode=config.sslmode,
        connect_timeout=8,
        row_factory=dict_row,
    )


def _transfer_public_objects(
    connection: psycopg.Connection[dict[str, Any]],
) -> None:
    objects = connection.execute(
        """
        select c.relname, c.relkind
        from pg_class c
        join pg_namespace n on n.oid = c.relnamespace
        where n.nspname = 'public'
          and c.relkind in ('r', 'p', 'S', 'v', 'm')
          and pg_get_userbyid(c.relowner) <> %s
          and (
              c.relkind <> 'S'
              or not exists (
                  select 1
                  from pg_depend d
                  where d.objid = c.oid
                    and d.deptype in ('a', 'i')
              )
          )
        order by c.relkind, c.relname
        """,
        (MIGRATOR_ROLE,),
    ).fetchall()
    kind_sql = {
        "r": sql.SQL("table"),
        "p": sql.SQL("table"),
        "S": sql.SQL("sequence"),
        "v": sql.SQL("view"),
        "m": sql.SQL("materialized view"),
    }
    for item in objects:
        connection.execute(
            sql.SQL("alter {} {}.{} owner to {}").format(
                kind_sql[str(item["relkind"])],
                sql.Identifier("public"),
                sql.Identifier(str(item["relname"])),
                sql.Identifier(MIGRATOR_ROLE),
            )
        )

    functions = connection.execute(
        """
        select p.proname, pg_get_function_identity_arguments(p.oid) as arguments
        from pg_proc p
        join pg_namespace n on n.oid = p.pronamespace
        where n.nspname = 'public'
          and pg_get_userbyid(p.proowner) <> %s
        order by p.proname, arguments
        """,
        (MIGRATOR_ROLE,),
    ).fetchall()
    for item in functions:
        connection.execute(
            sql.SQL("alter function {}.{}({}) owner to {}").format(
                sql.Identifier("public"),
                sql.Identifier(str(item["proname"])),
                sql.SQL(str(item["arguments"])),
                sql.Identifier(MIGRATOR_ROLE),
            )
        )


def _grant_runtime_privileges(
    connection: psycopg.Connection[dict[str, Any]],
    database: str,
) -> None:
    connection.execute(
        sql.SQL("revoke all on database {} from public").format(sql.Identifier(database))
    )
    connection.execute(
        sql.SQL("grant connect, temporary on database {} to {}, {}").format(
            sql.Identifier(database), sql.Identifier(APP_ROLE), sql.Identifier(MIGRATOR_ROLE)
        )
    )
    connection.execute("revoke create on schema public from public")
    connection.execute(
        sql.SQL("grant usage on schema public to {}").format(sql.Identifier(APP_ROLE))
    )
    connection.execute(
        sql.SQL(
            "grant select, insert, update, delete, truncate on all tables "
            "in schema public to {}"
        ).format(sql.Identifier(APP_ROLE))
    )
    connection.execute(
        sql.SQL("grant usage, select, update on all sequences in schema public to {}").format(
            sql.Identifier(APP_ROLE)
        )
    )
    connection.execute(
        sql.SQL("grant execute on all functions in schema public to {}").format(
            sql.Identifier(APP_ROLE)
        )
    )
    connection.execute(
        sql.SQL(
            "alter default privileges for role {} in schema public "
            "grant select, insert, update, delete, truncate on tables to {}"
        ).format(sql.Identifier(MIGRATOR_ROLE), sql.Identifier(APP_ROLE))
    )
    connection.execute(
        sql.SQL(
            "alter default privileges for role {} in schema public "
            "grant usage, select, update on sequences to {}"
        ).format(sql.Identifier(MIGRATOR_ROLE), sql.Identifier(APP_ROLE))
    )
    connection.execute(
        sql.SQL(
            "alter default privileges for role {} in schema public "
            "grant execute on functions to {}"
        ).format(sql.Identifier(MIGRATOR_ROLE), sql.Identifier(APP_ROLE))
    )
    protected_tables = (*READ_ONLY_RUNTIME_TABLES, *APPEND_ONLY_TABLES)
    for table in protected_tables:
        connection.execute(
            sql.SQL("revoke update, delete, truncate on table {}.{} from {}").format(
                sql.Identifier("public"),
                sql.Identifier(table),
                sql.Identifier(APP_ROLE),
            )
        )
    for table in READ_ONLY_RUNTIME_TABLES:
        connection.execute(
            sql.SQL("revoke insert on table public.{} from {}").format(
                sql.Identifier(table), sql.Identifier(APP_ROLE)
            )
        )


def provision(config_dir: Path) -> dict[str, object]:
    store = EncryptedBootstrapStore(config_dir)
    admin = store.raw_database()
    if admin is None:
        raise RuntimeError("PostgreSQL尚未配置")
    app_password = secrets.token_urlsafe(48)
    migrator_password = secrets.token_urlsafe(48)
    app_config = _config(admin, username=APP_ROLE, password=app_password)
    migrator_config = _config(admin, username=MIGRATOR_ROLE, password=migrator_password)

    with psycopg.connect(
        host=admin["host"],
        port=admin["port"],
        user=admin["username"],
        password=admin["password"],
        dbname=admin["database"],
        sslmode=admin["sslmode"],
        connect_timeout=8,
        row_factory=dict_row,
    ) as connection:
        current = connection.execute(
            "select current_user, current_database() as database, "
            "usesuper from pg_user where usename = current_user"
        ).fetchone()
        if current is None or not bool(current["usesuper"]):
            raise RuntimeError("首次拆分数据库角色必须使用现有PostgreSQL超级用户")
        existing_roles = {
            str(row["rolname"])
            for row in connection.execute(
                "select rolname from pg_roles where rolname = any(%s)",
                ([APP_ROLE, MIGRATOR_ROLE],),
            ).fetchall()
        }
        with connection.transaction():
            connection.execute("select pg_advisory_xact_lock(%s)", (ROLE_LOCK_ID,))
            connection.execute(
                _role_statement(APP_ROLE, app_password, exists=APP_ROLE in existing_roles)
            )
            connection.execute(
                _role_statement(
                    MIGRATOR_ROLE,
                    migrator_password,
                    exists=MIGRATOR_ROLE in existing_roles,
                )
            )
            database = str(current["database"])
            connection.execute(
                sql.SQL("alter database {} owner to {}").format(
                    sql.Identifier(database), sql.Identifier(MIGRATOR_ROLE)
                )
            )
            connection.execute(
                sql.SQL("alter schema public owner to {}").format(
                    sql.Identifier(MIGRATOR_ROLE)
                )
            )
            _transfer_public_objects(connection)
            _grant_runtime_privileges(connection, database)

    with _connect(app_config) as connection:
        verify_migrations(connection)
        privileges = connection.execute(
            """
            select
                has_schema_privilege(current_user, 'public', 'create') as schema_create,
                has_table_privilege(
                    current_user, 'public.schema_migration', 'insert'
                ) as migration_insert,
                has_table_privilege(
                    current_user, 'public.platform_audit_event', 'update'
                ) as audit_update
            """
        ).fetchone()
        if privileges is None or any(bool(value) for value in privileges.values()):
            raise RuntimeError("应用角色权限收敛验证失败")

    with _connect(migrator_config) as connection:
        verify_migrations(connection)
        can_create = connection.execute(
            "select has_schema_privilege(current_user, 'public', 'create') as allowed"
        ).fetchone()
        if can_create is None or not bool(can_create["allowed"]):
            raise RuntimeError("迁移角色DDL权限验证失败")

    store.save_migration_database(migrator_config)
    store.save_database(app_config)
    return {
        "status": "ok",
        "app_role": APP_ROLE,
        "migrator_role": MIGRATOR_ROLE,
        "app_superuser": False,
        "app_schema_create": False,
        "migration_config_encrypted": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Split Jiuzhang PostgreSQL runtime and DDL roles.")
    parser.add_argument("--config-dir", type=Path, default=ROOT / "var" / "config")
    args = parser.parse_args()
    result = provision(args.config_dir.resolve())
    for key, value in result.items():
        print(f"{key}={str(value).lower() if isinstance(value, bool) else value}")


if __name__ == "__main__":
    main()
