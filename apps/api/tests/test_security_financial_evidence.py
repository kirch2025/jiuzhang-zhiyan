from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]


def test_security_financial_repository_enforces_point_in_time_boundary() -> None:
    repository = (API_ROOT / "app" / "data_repository.py").read_text("utf-8")

    assert "def security_financial_evidence(" in repository
    assert "from financial_report_metric" in repository
    assert "report_period<=%s" in repository
    assert "known_at<=%s" in repository
    assert "quality_status in ('valid', 'partial')" in repository
    assert "distinct on (report_period)" in repository
    assert "from daily_basic_metric" in repository
    assert "trade_date<=%s" in repository
    assert "limit 252" in repository


def test_security_financial_contract_discloses_cumulative_and_missing_boundaries() -> None:
    main = (API_ROOT / "app" / "main.py").read_text("utf-8")
    schemas = (API_ROOT / "app" / "schemas.py").read_text("utf-8")

    assert '"/api/v1/market/securities/{ts_code}/financials"' in main
    assert "中报和季报金额为年内累计口径" in main
    assert "财务缺失不以零值、当前报表或模拟数据填充" in main
    assert "class SecurityFinancialState" in schemas
    assert "cumulative_interim_values: bool = True" in schemas
    assert 'Literal["ready", "partial", "unavailable"]' in schemas
