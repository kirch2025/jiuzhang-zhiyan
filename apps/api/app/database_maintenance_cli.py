from __future__ import annotations

import argparse

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .etl_maintenance import ANALYZE_TABLES_BY_JOB, analyze_after_bulk_job
from .migrations import apply_migrations


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="九章智研PostgreSQL受控统计信息维护"
    )
    parser.add_argument(
        "--job-type",
        choices=sorted(ANALYZE_TABLES_BY_JOB),
        default="core_market_statistics",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    with open_database(EncryptedBootstrapStore()) as connection:
        apply_migrations(connection)
        tables = ANALYZE_TABLES_BY_JOB[args.job_type]
        missing: list[str] = []
        for table in tables:
            privilege = connection.execute(
                "select has_table_privilege(current_user, %s, 'maintain') as allowed",
                (f"public.{table}",),
            ).fetchone()
            if privilege is None or not bool(privilege["allowed"]):
                missing.append(table)
        if missing:
            raise RuntimeError(
                "数据库运行角色缺少MAINTAIN权限：" + "、".join(missing)
            )
        tables = analyze_after_bulk_job(connection, args.job_type)
        connection.commit()
    print(f"PostgreSQL statistics refreshed: {', '.join(tables)}")


if __name__ == "__main__":
    main()
