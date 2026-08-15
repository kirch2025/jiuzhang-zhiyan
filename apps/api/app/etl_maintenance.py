from __future__ import annotations

from typing import Any

from psycopg import sql

ANALYZE_TABLES_BY_JOB: dict[str, tuple[str, ...]] = {
    "foundation_sync": (
        "security_master",
        "security_master_history",
        "trade_calendar",
        "raw_data_record",
        "daily_bar",
        "daily_basic_metric",
    ),
    "daily_backfill": (
        "raw_data_record",
        "daily_bar",
        "daily_basic_metric",
    ),
    "reference_backfill": (
        "raw_data_record",
        "adjustment_factor",
        "trading_halt_event",
    ),
    "dividend_backfill": (
        "raw_data_record",
        "dividend_event",
    ),
    "market_evidence_sync": (
        "daily_price_limit",
        "daily_st_status",
        "security_top_holder",
    ),
    "daily_workflow": (
        "daily_factor_snapshot",
        "daily_factor_processed",
        "daily_linear_factor_score",
        "daily_tradeability_snapshot",
    ),
    "core_market_statistics": (
        "daily_bar",
        "daily_basic_metric",
        "raw_data_record",
        "adjustment_factor",
        "daily_price_limit",
        "fundamental_factor_monthly_snapshot",
        "fundamental_factor_candidate_snapshot",
        "growth_breakout_condition_event",
        "financial_report_metric",
        "security_top_holder",
        "trading_halt_event",
        "daily_st_status",
    ),
}


def analyze_after_bulk_job(connection: Any, job_type: str) -> tuple[str, ...]:
    tables = ANALYZE_TABLES_BY_JOB.get(job_type, ())
    for table in tables:
        connection.execute(sql.SQL("analyze {}").format(sql.Identifier(table)))
    return tables
