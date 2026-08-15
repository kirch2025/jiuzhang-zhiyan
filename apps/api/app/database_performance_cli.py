from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config_store import EncryptedBootstrapStore
from .database import open_database

DATABASE_SQL = """
    select current_setting('server_version') as server_version,
           pg_database_size(current_database()) as database_size_bytes,
           numbackends, xact_commit, xact_rollback,
           blks_read, blks_hit, temp_files, temp_bytes, deadlocks,
           stats_reset
    from pg_stat_database
    where datname=current_database()
"""

SETTINGS_SQL = """
    select name, setting, unit
    from pg_settings
    where name in (
        'shared_buffers', 'effective_cache_size', 'work_mem',
        'maintenance_work_mem', 'max_connections', 'random_page_cost',
        'effective_io_concurrency', 'shared_preload_libraries',
        'track_io_timing', 'log_temp_files'
    )
    order by name
"""

LARGEST_RELATIONS_SQL = """
    select c.relname,
           pg_total_relation_size(c.oid) as total_bytes,
           pg_relation_size(c.oid) as table_bytes,
           pg_indexes_size(c.oid) as index_bytes,
           coalesce(s.n_live_tup, 0) as estimated_rows,
           coalesce(s.n_dead_tup, 0) as dead_rows,
           coalesce(s.seq_scan, 0) as seq_scan,
           coalesce(s.idx_scan, 0) as idx_scan,
           coalesce(s.n_mod_since_analyze, 0) as modified_since_analyze,
           s.last_analyze,
           s.last_autoanalyze,
           coalesce(s.analyze_count, 0) as analyze_count,
           coalesce(s.autoanalyze_count, 0) as autoanalyze_count,
           s.last_autovacuum
    from pg_class c
    join pg_namespace n on n.oid=c.relnamespace
    left join pg_stat_user_tables s on s.relid=c.oid
    where n.nspname='public' and c.relkind='r'
    order by pg_total_relation_size(c.oid) desc
    limit 20
"""

UNUSED_LARGE_INDEXES_SQL = """
    select indexrelname, relname,
           pg_relation_size(indexrelid) as bytes,
           idx_scan
    from pg_stat_user_indexes
    where idx_scan=0
      and pg_relation_size(indexrelid) >= 10485760
    order by pg_relation_size(indexrelid) desc
    limit 20
"""

STATEMENT_METRICS_SQL = """
    select queryid, calls,
           round(total_exec_time::numeric, 3) as total_exec_time_ms,
           round(mean_exec_time::numeric, 3) as mean_exec_time_ms,
           rows, shared_blks_hit, shared_blks_read,
           temp_blks_read, temp_blks_written,
           wal_bytes
    from pg_stat_statements
    where dbid=(select oid from pg_database where datname=current_database())
    order by total_exec_time desc
    limit 20
"""

BENCHMARKS = {
    "daily_bar_security_240": """
        select ts_code, trade_date, close, amount
        from daily_bar
        where ts_code='600519.SH'
        order by trade_date desc
        limit 240
    """,
    "daily_bar_cross_section": """
        select ts_code, close, pct_change, amount
        from daily_bar
        where trade_date=(select max(trade_date) from daily_bar)
    """,
    "factor_cross_section": """
        select ts_code, trade_date, momentum_20_neutralized
        from daily_factor_processed
        where trade_date=(select max(trade_date) from daily_factor_processed)
    """,
}


def safe_ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 6)


def plan_summary(payload: dict[str, Any]) -> dict[str, Any]:
    plan = payload["Plan"]
    return {
        "planning_ms": payload.get("Planning Time"),
        "execution_ms": payload.get("Execution Time"),
        "node": plan.get("Node Type"),
        "rows": plan.get("Actual Rows"),
        "shared_hit_blocks": plan.get("Shared Hit Blocks", 0),
        "shared_read_blocks": plan.get("Shared Read Blocks", 0),
        "temp_read_blocks": plan.get("Temp Read Blocks", 0),
        "temp_written_blocks": plan.get("Temp Written Blocks", 0),
    }


def statistics_attention(relations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag large or highly modified tables whose planner evidence needs attention."""

    attention: list[dict[str, Any]] = []
    for relation in relations:
        estimated_rows = int(relation.get("estimated_rows") or 0)
        modified = int(relation.get("modified_since_analyze") or 0)
        total_bytes = int(relation.get("total_bytes") or 0)
        never_analyzed = (
            relation.get("last_analyze") is None
            and relation.get("last_autoanalyze") is None
            and total_bytes >= 100 * 1024 * 1024
        )
        modification_ratio = safe_ratio(modified, estimated_rows)
        heavily_modified = modification_ratio is not None and modification_ratio >= 0.20
        if never_analyzed or heavily_modified:
            attention.append(
                {
                    "relation": relation.get("relname"),
                    "status": "never_analyzed" if never_analyzed else "heavily_modified",
                    "estimated_rows": estimated_rows,
                    "modified_since_analyze": modified,
                    "modification_ratio": modification_ratio,
                    "last_analyze": relation.get("last_analyze"),
                    "last_autoanalyze": relation.get("last_autoanalyze"),
                }
            )
    return attention


def capture_snapshot(*, include_explain: bool = True) -> dict[str, Any]:
    with open_database(EncryptedBootstrapStore()) as connection:
        database = dict(connection.execute(DATABASE_SQL).fetchone() or {})
        settings = [dict(row) for row in connection.execute(SETTINGS_SQL).fetchall()]
        extensions = [
            dict(row)
            for row in connection.execute(
                "select extname, extversion from pg_extension order by extname"
            ).fetchall()
        ]
        extension_names = {str(item["extname"]) for item in extensions}
        statement_metrics = (
            [dict(row) for row in connection.execute(STATEMENT_METRICS_SQL).fetchall()]
            if "pg_stat_statements" in extension_names
            else []
        )
        largest_relations = [
            dict(row) for row in connection.execute(LARGEST_RELATIONS_SQL).fetchall()
        ]
        unused_large_indexes = [
            dict(row) for row in connection.execute(UNUSED_LARGE_INDEXES_SQL).fetchall()
        ]
        plans: dict[str, dict[str, Any]] = {}
        if include_explain:
            for name, query in BENCHMARKS.items():
                row = connection.execute(
                    f"explain (analyze, buffers, format json) {query}"
                ).fetchone()
                if row:
                    plans[name] = plan_summary(row["QUERY PLAN"][0])

    blocks_read = int(database.get("blks_read") or 0)
    blocks_hit = int(database.get("blks_hit") or 0)
    commits = int(database.get("xact_commit") or 0)
    rollbacks = int(database.get("xact_rollback") or 0)
    return {
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "database": database,
        "derived": {
            "cache_hit_ratio": safe_ratio(blocks_hit, blocks_hit + blocks_read),
            "rollback_ratio": safe_ratio(rollbacks, commits + rollbacks),
        },
        "settings": settings,
        "extensions": extensions,
        "statement_metrics_without_query_text": statement_metrics,
        "largest_relations": largest_relations,
        "statistics_attention": statistics_attention(largest_relations),
        "unused_large_indexes_review_only": unused_large_indexes,
        "benchmarks": plans,
        "boundary": (
            "只读单次诊断；索引零扫描为复核候选，不构成删除授权；执行时间不是并发P95或容量承诺。"
        ),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="九章智研PostgreSQL只读性能快照")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--skip-explain", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    snapshot = capture_snapshot(include_explain=not args.skip_explain)
    content = json.dumps(snapshot, ensure_ascii=False, indent=2, default=str)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content + "\n", encoding="utf-8")
        print(f"PostgreSQL performance snapshot: {args.output}")
        return
    print(content)


if __name__ == "__main__":
    main()
