from typing import Any

from app.etl_maintenance import ANALYZE_TABLES_BY_JOB, analyze_after_bulk_job


class _Connection:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    def execute(self, statement: Any) -> None:
        self.statements.append(statement)


def test_bulk_jobs_analyze_only_their_bounded_tables() -> None:
    connection = _Connection()

    tables = analyze_after_bulk_job(connection, "daily_backfill")

    assert tables == ("raw_data_record", "daily_bar", "daily_basic_metric")
    assert len(connection.statements) == 3


def test_non_data_job_skips_analyze() -> None:
    connection = _Connection()

    assert analyze_after_bulk_job(connection, "model_research_inference") == ()
    assert connection.statements == []


def test_foundation_sync_refreshes_planner_statistics_for_core_market_tables() -> None:
    assert "daily_bar" in ANALYZE_TABLES_BY_JOB["foundation_sync"]
    assert "daily_basic_metric" in ANALYZE_TABLES_BY_JOB["foundation_sync"]
    assert ANALYZE_TABLES_BY_JOB["core_market_statistics"][:2] == (
        "daily_bar", "daily_basic_metric"
    )
    assert "raw_data_record" in ANALYZE_TABLES_BY_JOB["core_market_statistics"]
    assert "financial_report_metric" in ANALYZE_TABLES_BY_JOB["core_market_statistics"]
    assert ANALYZE_TABLES_BY_JOB["market_evidence_sync"] == (
        "daily_price_limit",
        "daily_st_status",
        "security_top_holder",
    )
