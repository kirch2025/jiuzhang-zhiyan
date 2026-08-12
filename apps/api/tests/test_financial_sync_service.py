from datetime import date
from decimal import Decimal

from app.financial_sync_service import FinancialReportSyncService


def test_financial_merge_rejects_reports_announced_after_research_cutoff() -> None:
    income = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20260630",
            "ann_date": "20260820",
            "total_revenue": 200,
            "n_income_attr_p": 20,
        },
        {
            "ts_code": "000001.SZ",
            "end_date": "20260331",
            "ann_date": "20260425",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        },
    ]
    cashflow = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20260331",
            "ann_date": "20260426",
            "n_cashflow_act": 8,
        }
    ]
    indicators = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20260331",
            "ann_date": "20260427",
            "tr_yoy": 5,
            "netprofit_yoy": 3,
            "roe": 2,
        }
    ]

    result = FinancialReportSyncService._merge_security_reports(
        "000001.SZ",
        income,
        cashflow,
        indicators,
        as_of_date=date(2026, 7, 31),
        quarter_limit=8,
        annual_years=5,
    )

    assert [item["report_period"] for item in result] == [date(2026, 3, 31)]
    assert result[0]["known_at"] == date(2026, 4, 27)
    assert result[0]["operating_cash_flow_to_net_profit"] == Decimal("0.8")
    assert result[0]["quality_status"] == "valid"


def test_financial_merge_uses_balance_sheet_only_after_its_announcement() -> None:
    income = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20260331",
            "ann_date": "20260420",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        }
    ]
    balance = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20260331",
            "ann_date": "20260425",
            "money_cap": 30,
            "total_assets": 500,
            "total_liab": 200,
            "st_borr": 20,
            "lt_borr": 40,
        }
    ]

    result = FinancialReportSyncService._merge_security_reports(
        "000001.SZ",
        income,
        [],
        [],
        balance_rows=balance,
        as_of_date=date(2026, 7, 31),
        quarter_limit=8,
        annual_years=5,
    )

    assert result[0]["known_at"] == date(2026, 4, 25)
    assert result[0]["cash_and_equivalents"] == Decimal("30")
    assert result[0]["total_assets"] == Decimal("500")
    assert result[0]["total_liabilities"] == Decimal("200")


def test_financial_merge_keeps_annual_reports_outside_recent_quarter_window() -> None:
    rows = [
        {
            "ts_code": "600000.SH",
            "end_date": period,
            "ann_date": announcement,
            "total_revenue": 100,
            "n_income_attr_p": 10,
        }
        for period, announcement in (
            ("20260331", "20260420"),
            ("20251231", "20260320"),
            ("20250930", "20251020"),
            ("20250630", "20250820"),
            ("20250331", "20250420"),
            ("20241231", "20250320"),
        )
    ]

    result = FinancialReportSyncService._merge_security_reports(
        "600000.SH",
        rows,
        [],
        [],
        as_of_date=date(2026, 7, 31),
        quarter_limit=2,
        annual_years=5,
    )

    periods = [item["report_period"] for item in result]
    assert date(2026, 3, 31) in periods
    assert date(2025, 12, 31) in periods
    assert date(2024, 12, 31) in periods
    assert date(2025, 9, 30) not in periods
    assert all(item["quality_status"] == "partial" for item in result)


def test_financial_merge_prefers_revised_consolidated_statement_on_same_date() -> None:
    income = [
        {
            "ts_code": "600000.SH",
            "end_date": "20251231",
            "ann_date": "20260320",
            "report_type": "6",
            "update_flag": "0",
            "total_revenue": 90,
            "n_income_attr_p": 9,
        },
        {
            "ts_code": "600000.SH",
            "end_date": "20251231",
            "ann_date": "20260320",
            "report_type": "1",
            "update_flag": "1",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        },
    ]

    result = FinancialReportSyncService._merge_security_reports(
        "600000.SH",
        income,
        [],
        [],
        as_of_date=date(2026, 7, 31),
        quarter_limit=8,
        annual_years=5,
    )

    assert result[0]["revenue"] == Decimal("100")
    assert result[0]["raw_evidence"]["income_supplier_report_type"] == "1"


def test_financial_target_periods_are_bounded_and_deduplicated() -> None:
    periods = FinancialReportSyncService._target_periods(
        date(2026, 7, 31),
        quarter_limit=8,
        annual_years=5,
    )

    assert len(periods) == 11
    assert periods[0] == date(2026, 6, 30)
    assert date(2021, 12, 31) in periods
    assert date(2020, 12, 31) not in periods
    assert len(periods) == len(set(periods))


def test_financial_historical_periods_are_explicit_and_bounded() -> None:
    periods = FinancialReportSyncService._historical_periods(
        date(2020, 3, 31),
        date(2022, 12, 31),
    )
    assert len(periods) == 12
    assert periods[0] == date(2020, 3, 31)
    assert periods[-1] == date(2022, 12, 31)


def test_financial_history_preserves_original_and_revised_versions() -> None:
    income = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20200331",
            "ann_date": "20200428",
            "report_type": "1",
            "update_flag": "0",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        },
        {
            "ts_code": "000001.SZ",
            "end_date": "20200331",
            "ann_date": "20210428",
            "report_type": "1",
            "update_flag": "1",
            "total_revenue": 120,
            "n_income_attr_p": 12,
        },
    ]
    cashflow = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20200331",
            "ann_date": "20200427",
            "report_type": "1",
            "n_cashflow_act": 8,
        }
    ]
    indicators = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20200331",
            "ann_date": "20200429",
            "report_type": "1",
            "roe": 5,
        },
        {
            "ts_code": "000001.SZ",
            "end_date": "20200331",
            "ann_date": "20210501",
            "report_type": "1",
            "roe": 6,
        },
    ]

    metrics, unknown_count = (
        FinancialReportSyncService._merge_market_period_versions(
            date(2020, 3, 31),
            income,
            cashflow,
            indicators,
            known_securities={"000001.SZ"},
            observation_cutoff=date(2022, 12, 31),
        )
    )

    by_known_at = {item["known_at"]: item for item in metrics}
    assert unknown_count == 0
    assert date(2020, 4, 29) in by_known_at
    assert by_known_at[date(2020, 4, 29)]["net_profit_parent"] == Decimal("10")
    assert date(2021, 4, 28) in by_known_at
    assert by_known_at[date(2021, 4, 28)]["net_profit_parent"] == Decimal("12")
    assert date(2021, 5, 1) in by_known_at
    assert by_known_at[date(2021, 5, 1)]["roe"] == Decimal("6")
    assert all(item["raw_evidence"]["point_in_time_version"] for item in metrics)


def test_financial_market_merge_filters_unknown_security_and_future_disclosure() -> None:
    income = [
        {
            "ts_code": "000001.SZ",
            "end_date": "20260331",
            "ann_date": "20260425",
            "report_type": "1",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        },
        {
            "ts_code": "999999.SZ",
            "end_date": "20260331",
            "ann_date": "20260425",
            "report_type": "1",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        },
        {
            "ts_code": "600000.SH",
            "end_date": "20260331",
            "ann_date": "20260801",
            "report_type": "1",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        },
    ]

    metrics, unknown_count = FinancialReportSyncService._merge_market_period(
        date(2026, 3, 31),
        income,
        [],
        [],
        known_securities={"000001.SZ", "600000.SH"},
        as_of_date=date(2026, 7, 31),
    )

    assert [metric["ts_code"] for metric in metrics] == ["000001.SZ"]
    assert unknown_count == 1


def test_financial_market_merge_resolves_authoritative_security_alias() -> None:
    income = [
        {
            "ts_code": "839729.BJ",
            "end_date": "20260331",
            "ann_date": "20260425",
            "report_type": "1",
            "total_revenue": 100,
            "n_income_attr_p": 10,
        }
    ]
    cashflow = [
        {
            "ts_code": "839729.BJ",
            "end_date": "20260331",
            "ann_date": "20260426",
            "report_type": "1",
            "n_cashflow_act": 8,
        }
    ]

    metrics, unknown_count = FinancialReportSyncService._merge_market_period(
        date(2026, 3, 31),
        income,
        cashflow,
        [],
        known_securities={"920729.BJ"},
        as_of_date=date(2026, 7, 31),
        security_aliases={"839729.BJ": "920729.BJ"},
    )

    assert unknown_count == 0
    assert metrics[0]["ts_code"] == "920729.BJ"
    assert metrics[0]["quality_status"] == "valid"
    assert metrics[0]["raw_evidence"]["income_source_ts_code"] == "839729.BJ"
