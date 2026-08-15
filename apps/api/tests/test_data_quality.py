from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from app.data_quality import (
    QualityIssue,
    normalize_adjustment_factor,
    normalize_daily_bar,
    normalize_daily_basic_metric,
    normalize_dividend_event,
    normalize_price_limit,
    normalize_security,
    normalize_st_status,
    normalize_trade_calendar,
    normalize_trading_halt,
)
from app.data_repository import (
    _json_safe,
    quality_issue_disposition,
    quality_issues_are_quarantined,
)
from app.data_sync import FoundationSyncService
from app.migrations import migration_directory


def test_quality_issue_disposition_separates_phase_one_scope() -> None:
    missing = QualityIssue("SECURITY_NOT_FOUND", "error", {"ts_code": "839719.BJ"})
    b_share = QualityIssue("SECURITY_NOT_FOUND", "error", {"ts_code": "900906.SH"})
    warning = QualityIssue("ANNOUNCEMENT_DATE_FALLBACK", "warning", {})
    actionable = QualityIssue("INVALID_TS_CODE", "error", {})

    assert quality_issue_disposition("trading_halt", "839719.BJ|20230101", missing) == (
        "out_of_scope",
        "PHASE1_EXCLUDES_BSE_NEEQ",
    )
    assert quality_issue_disposition("adjustment_factor", "900906.SH|20180101", b_share) == (
        "out_of_scope",
        "PHASE1_EXCLUDES_B_SHARE",
    )
    assert quality_issue_disposition("dividend_event", "000001.SZ|20260101", warning) == (
        "review_required",
        "SOURCE_SEMANTICS_REVIEW_REQUIRED",
    )
    assert quality_issue_disposition("security_master", "T600018.SH", actionable) == (
        "review_required",
        "SUPPLIER_IDENTIFIER_ANOMALY_QUARANTINED",
    )


def test_quality_issue_disposition_scopes_supplier_semantics_without_silent_repair() -> None:
    negative_margin = QualityIssue(
        "NEGATIVE_MARGIN_VALUE",
        "error",
        {"ts_code": "000990.SZ", "field": "rqchl", "value": "-131960"},
    )
    malformed_membership = QualityIssue(
        "INVALID_CONCEPT_MEMBERSHIP",
        "error",
        {"ts_code": "885540.TI"},
    )

    assert quality_issue_disposition(
        "security_margin_daily", "000990.SZ|20260731", negative_margin
    ) == ("review_required", "SOURCE_NEGATIVE_MARGIN_SEMANTICS_REVIEW")
    assert quality_issue_disposition(
        "market_concept_membership", "885540.TI|885540.TI", malformed_membership
    ) == ("review_required", "SUPPLIER_MEMBERSHIP_ANOMALY_QUARANTINED")


def test_missing_supplier_shareholder_count_is_reviewable_and_non_blocking() -> None:
    missing_holder_count = QualityIssue(
        "REQUIRED_FIELD_MISSING",
        "error",
        {
            "field": "end_date_or_holder_num",
            "missing_fields": ["holder_num"],
        },
    )

    assert quality_issue_disposition(
        "security_shareholder_number",
        "000001.SZ|20260810|20260630",
        missing_holder_count,
    ) == ("review_required", "SUPPLIER_SHAREHOLDER_COUNT_MISSING")
    assert quality_issues_are_quarantined(
        "security_shareholder_number",
        "000001.SZ|20260810|20260630",
        [missing_holder_count],
    )

    missing_report_period = QualityIssue(
        "REQUIRED_FIELD_MISSING",
        "error",
        {
            "field": "end_date_or_holder_num",
            "missing_fields": ["end_date"],
        },
    )
    assert quality_issue_disposition(
        "security_shareholder_number",
        "000001.SZ|20260810|",
        missing_report_period,
    ) == ("action_required", None)


def test_quarantined_supplier_identifier_does_not_block_batch_completion() -> None:
    assert FoundationSyncService._batch_completion_status(1, 1) == ("succeeded", 0)
    assert FoundationSyncService._batch_completion_status(2, 1) == ("partial", 1)


def test_reviewed_quality_issue_migration_preserves_auditable_quarantine() -> None:
    migration = (
        migration_directory() / "0113_quality_issue_review_lifecycle.sql"
    ).read_text("utf-8")

    assert "status = 'acknowledged'" in migration
    assert "reviewed_at" in migration
    assert "reviewed_by" in migration
    assert "review_note" in migration
    assert "raw_data_record" in migration
    assert "DELETE FROM DATA_QUALITY_ISSUE" not in migration.upper()
    assert "UPDATE SECURITY_SHAREHOLDER_NUMBER" not in migration.upper()


def test_only_fully_quarantined_rejected_row_is_non_blocking() -> None:
    quarantined = QualityIssue("INVALID_TS_CODE", "error", {"ts_code": "T600018.SH"})
    blocking = QualityIssue("MISSING_NAME", "error", {"ts_code": "T600018.SH"})

    assert quality_issues_are_quarantined(
        "security_master", "T600018.SH", [quarantined]
    )
    assert not quality_issues_are_quarantined(
        "security_master", "T600018.SH", [quarantined, blocking]
    )


def test_repository_json_boundary_preserves_dates_decimals_and_identifiers() -> None:
    payload = _json_safe(
        {
            "trade_date": date(2026, 8, 10),
            "completed_at": datetime(2026, 8, 10, 17, 0, tzinfo=UTC),
            "amount": Decimal("123.4500"),
            "job_id": UUID("00000000-0000-0000-0000-000000000001"),
            "datasets": ("daily_bar", "daily_basic"),
        }
    )

    assert payload == {
        "trade_date": "2026-08-10",
        "completed_at": "2026-08-10T17:00:00+00:00",
        "amount": "123.4500",
        "job_id": "00000000-0000-0000-0000-000000000001",
        "datasets": ["daily_bar", "daily_basic"],
    }


def test_foundation_result_serializes_research_freshness_date() -> None:
    assert FoundationSyncService._json_safe_date(date(2026, 8, 10)) == "2026-08-10"
    assert FoundationSyncService._json_safe_date("2026-08-10") == "2026-08-10"


def test_daily_bar_normalization_preserves_decimal_and_converts_units() -> None:
    result = normalize_daily_bar(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260729",
            "open": "12.10",
            "high": "12.50",
            "low": "12.00",
            "close": "12.30",
            "pre_close": "12.00",
            "change": "0.30",
            "pct_chg": "2.50",
            "vol": "123.45",
            "amount": "456.78",
        }
    )

    assert result.issues == []
    assert result.row is not None
    assert result.row["trade_date"] == date(2026, 7, 29)
    assert result.row["close"] == Decimal("12.30")
    assert result.row["volume"] == Decimal("12345.00")
    assert result.row["amount"] == Decimal("456780.00")


def test_daily_bar_rejects_invalid_ohlc_relation() -> None:
    result = normalize_daily_bar(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260729",
            "open": "12.10",
            "high": "12.00",
            "low": "11.90",
            "close": "12.30",
            "vol": "1",
            "amount": "1",
        }
    )

    assert result.row is None
    assert "INVALID_OHLC_RELATION" in {issue.rule_code for issue in result.issues}


def test_security_and_calendar_normalization() -> None:
    security = normalize_security(
        {
            "ts_code": "600000.SH",
            "symbol": "600000",
            "name": "浦发银行",
            "exchange": "SSE",
            "list_status": "L",
            "list_date": "19991110",
        }
    )
    calendar = normalize_trade_calendar(
        {
            "exchange": "SSE",
            "cal_date": "20260729",
            "is_open": 1,
            "pretrade_date": "20260728",
        }
    )

    assert security.row is not None
    assert security.row["asset_class"] == "stock"
    assert calendar.row is not None
    assert calendar.row["is_open"] is True


def test_adjustment_factor_requires_positive_decimal() -> None:
    valid = normalize_adjustment_factor(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260729",
            "adj_factor": "148.432",
        }
    )
    invalid = normalize_adjustment_factor(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260729",
            "adj_factor": "0",
        }
    )

    assert valid.row is not None
    assert valid.row["adj_factor"] == Decimal("148.432")
    assert invalid.row is None
    assert "NON_POSITIVE_ADJ_FACTOR" in {
        issue.rule_code for issue in invalid.issues
    }


def test_daily_basic_normalizes_tushare_units_without_binary_float() -> None:
    result = normalize_daily_basic_metric(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260729",
            "close": "12.30",
            "turnover_rate": "1.25",
            "total_share": "100.5",
            "total_mv": "1234.56",
            "circ_mv": "1000.00",
        }
    )

    assert result.row is not None
    assert result.row["total_share"] == Decimal("1005000.0")
    assert result.row["total_market_value"] == Decimal("12345600.00")
    assert result.row["circulating_market_value"] == Decimal("10000000.00")


def test_corporate_actions_preserve_point_in_time_dates() -> None:
    dividend = normalize_dividend_event(
        {
            "ts_code": "000001.SZ",
            "end_date": "20251231",
            "ann_date": "20260320",
            "div_proc": "实施",
            "cash_div_tax": "0.20",
            "record_date": "20260610",
            "ex_date": "20260611",
            "pay_date": "20260611",
        }
    )
    halt = normalize_trading_halt(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260729",
            "suspend_timing": "09:30-10:30",
            "suspend_type": "S",
        }
    )

    assert dividend.row is not None
    assert dividend.row["known_at"] == date(2026, 3, 20)
    assert len(dividend.row["event_key"]) == 64
    assert halt.row is not None
    assert halt.row["known_at"] == date(2026, 7, 29)
    assert len(halt.row["event_key"]) == 64


def test_dividend_uses_implementation_announcement_when_ann_date_is_absent() -> None:
    result = normalize_dividend_event(
        {
            "ts_code": "000001.SZ",
            "end_date": "20250630",
            "ann_date": None,
            "div_proc": "实施",
            "imp_ann_date": "20250930",
            "cash_div_tax": "0.10",
        }
    )

    assert result.row is not None
    assert result.row["ann_date"] is None
    assert result.row["known_at"] == date(2025, 9, 30)
    assert "ANNOUNCEMENT_DATE_FALLBACK" in {
        issue.rule_code for issue in result.issues
    }


def test_tradeability_inputs_preserve_decimal_and_daily_st_state() -> None:
    price_limit = normalize_price_limit(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20240530",
            "pre_close": "10.00",
            "up_limit": "11.00",
            "down_limit": "9.00",
        }
    )
    st_status = normalize_st_status(
        {
            "ts_code": "000001.SZ",
            "name": "ST示例",
            "trade_date": "20240530",
            "type": "ST",
            "type_name": "风险警示板",
        }
    )

    assert price_limit.row is not None
    assert price_limit.row["up_limit"] == Decimal("11.00")
    assert st_status.row is not None
    assert st_status.row["trade_date"] == date(2024, 5, 30)
    assert st_status.row["st_type"] == "ST"


def test_price_limit_accepts_optional_pre_close_and_unbounded_sentinel() -> None:
    optional_pre_close = normalize_price_limit(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20240530",
            "pre_close": None,
            "up_limit": "11.00",
            "down_limit": "9.00",
        }
    )
    unbounded = normalize_price_limit(
        {
            "ts_code": "920002.BJ",
            "trade_date": "20240530",
            "pre_close": None,
            "up_limit": "99999.99",
            "down_limit": "0",
        }
    )

    assert optional_pre_close.row is not None
    assert optional_pre_close.row["pre_close"] is None
    assert unbounded.row is not None
    assert unbounded.row["up_limit"] is None
    assert unbounded.row["down_limit"] is None
