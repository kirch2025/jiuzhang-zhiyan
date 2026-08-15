from app.database_performance_cli import (
    BENCHMARKS,
    STATEMENT_METRICS_SQL,
    plan_summary,
    safe_ratio,
    statistics_attention,
)


def test_safe_ratio_handles_empty_denominator() -> None:
    assert safe_ratio(10, 20) == 0.5
    assert safe_ratio(0, 0) is None


def test_plan_summary_keeps_io_and_latency_evidence() -> None:
    summary = plan_summary(
        {
            "Planning Time": 0.2,
            "Execution Time": 3.5,
            "Plan": {
                "Node Type": "Index Scan",
                "Actual Rows": 10,
                "Shared Hit Blocks": 12,
                "Shared Read Blocks": 2,
            },
        }
    )

    assert summary == {
        "planning_ms": 0.2,
        "execution_ms": 3.5,
        "node": "Index Scan",
        "rows": 10,
        "shared_hit_blocks": 12,
        "shared_read_blocks": 2,
        "temp_read_blocks": 0,
        "temp_written_blocks": 0,
    }


def test_benchmarks_cover_security_and_cross_section_paths() -> None:
    assert set(BENCHMARKS) == {
        "daily_bar_security_240",
        "daily_bar_cross_section",
        "factor_cross_section",
    }
    assert "explain" not in " ".join(BENCHMARKS.values()).lower()


def test_statement_metrics_do_not_export_query_text() -> None:
    assert "queryid" in STATEMENT_METRICS_SQL
    assert "total_exec_time" in STATEMENT_METRICS_SQL
    assert "temp_blks_written" in STATEMENT_METRICS_SQL
    assert "query," not in STATEMENT_METRICS_SQL


def test_statistics_attention_flags_large_never_analyzed_relation() -> None:
    result = statistics_attention(
        [
            {
                "relname": "daily_bar",
                "total_bytes": 1024 * 1024 * 1024,
                "estimated_rows": 5543,
                "modified_since_analyze": 0,
                "last_analyze": None,
                "last_autoanalyze": None,
            }
        ]
    )

    assert result[0]["relation"] == "daily_bar"
    assert result[0]["status"] == "never_analyzed"
