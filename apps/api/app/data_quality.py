import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

TS_CODE_PATTERN = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")
HK_TS_CODE_PATTERN = re.compile(r"^[A-Z0-9]{5,12}\.HK$")
FUTURES_EXCHANGES = {"CFFEX", "DCE", "CZCE", "SHFE", "INE", "GFEX"}


@dataclass(frozen=True)
class QualityIssue:
    rule_code: str
    severity: str
    details: dict[str, Any]


@dataclass(frozen=True)
class NormalizedResult:
    row: dict[str, Any] | None
    issues: list[QualityIssue]


def _date(value: Any, field: str, issues: list[QualityIssue]) -> date | None:
    if value in (None, ""):
        return None
    text = str(value)
    for format_string in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, format_string).date()
        except ValueError:
            continue
    issues.append(
        QualityIssue(
            rule_code="INVALID_DATE",
            severity="error",
            details={"field": field},
        )
    )
    return None


def _decimal(value: Any, field: str, issues: list[QualityIssue]) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        number = Decimal("NaN")
    if not number.is_finite():
        issues.append(
            QualityIssue(
                rule_code="INVALID_NUMBER",
                severity="error",
                details={"field": field},
            )
        )
        return None
    return number


def _event_key(value: dict[str, Any]) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_security(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    symbol = str(row.get("symbol") or "").strip()
    name = str(row.get("name") or "").strip()
    exchange = str(row.get("exchange") or "").strip()
    list_status = str(row.get("list_status") or "").strip()
    list_date = _date(row.get("list_date"), "list_date", issues)

    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    for field, value in (
        ("symbol", symbol),
        ("name", name),
        ("exchange", exchange),
        ("list_status", list_status),
    ):
        if not value:
            issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": field}))

    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "symbol": symbol,
            "name": name,
            "area": str(row.get("area") or "").strip() or None,
            "industry": str(row.get("industry") or "").strip() or None,
            "market": str(row.get("market") or "").strip() or None,
            "exchange": exchange,
            "list_status": list_status,
            "list_date": list_date,
            "delist_date": _date(row.get("delist_date"), "delist_date", issues),
            "asset_class": "stock",
        },
        issues,
    )


def normalize_company_profile(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    company_name = str(row.get("com_name") or "").strip()
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {"ts_code": ts_code}))
    if not company_name:
        issues.append(
            QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "com_name"})
        )
    registered_capital = _decimal(row.get("reg_capital"), "reg_capital", issues)
    employees: int | None = None
    if row.get("employees") not in (None, ""):
        employee_number = _decimal(row.get("employees"), "employees", issues)
        if employee_number is not None and employee_number >= 0:
            employees = int(employee_number)
        else:
            issues.append(
                QualityIssue("INVALID_COMPANY_EMPLOYEE_COUNT", "error", {})
            )
    if registered_capital is not None and registered_capital < 0:
        issues.append(QualityIssue("INVALID_REGISTERED_CAPITAL", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "observed_on": observed_on,
            "company_name": company_name,
            "legal_representative": str(row.get("chairman") or "").strip() or None,
            "general_manager": str(row.get("manager") or "").strip() or None,
            "registered_capital_wan": registered_capital,
            "setup_date": _date(row.get("setup_date"), "setup_date", issues),
            "province": str(row.get("province") or "").strip() or None,
            "city": str(row.get("city") or "").strip() or None,
            "website": str(row.get("website") or "").strip() or None,
            "employees": employees,
            "main_business": str(row.get("main_business") or "").strip() or None,
        },
        issues,
    )


def _metric_strings(
    row: dict[str, Any],
    fields: tuple[str, ...],
    issues: list[QualityIssue],
) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for field in fields:
        value = _decimal(row.get(field), field, issues)
        values[field] = str(value) if value is not None else None
    return values


def normalize_fund_profile(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    name = str(row.get("name") or "").strip()
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_FUND_TS_CODE", "error", {"ts_code": ts_code}))
    if not name:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "name"}))
    issue_amount = _decimal(row.get("issue_amount"), "issue_amount", issues)
    management_fee = _decimal(row.get("m_fee"), "m_fee", issues)
    custodian_fee = _decimal(row.get("c_fee"), "c_fee", issues)
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "name": name,
            "market": str(row.get("market") or "").strip() or None,
            "management": str(row.get("management") or "").strip() or None,
            "custodian": str(row.get("custodian") or "").strip() or None,
            "fund_type": str(row.get("fund_type") or "").strip() or None,
            "invest_type": str(row.get("invest_type") or "").strip() or None,
            "list_date": _date(row.get("list_date"), "list_date", issues),
            "delist_date": _date(row.get("delist_date"), "delist_date", issues),
            "status": str(row.get("status") or "").strip() or None,
            "benchmark": str(row.get("benchmark") or "").strip() or None,
            "issue_amount": issue_amount,
            "management_fee": management_fee,
            "custodian_fee": custodian_fee,
            "observed_on": observed_on,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_futures_contract_profile(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip().upper()
    symbol = str(row.get("symbol") or "").strip().upper()
    exchange = str(row.get("exchange") or "").strip().upper()
    name = str(row.get("name") or "").strip()
    if not ts_code or "." not in ts_code:
        issues.append(QualityIssue("INVALID_FUTURES_TS_CODE", "error", {}))
    for field, value in (("symbol", symbol), ("name", name)):
        if not value:
            issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": field}))
    if exchange not in FUTURES_EXCHANGES:
        issues.append(QualityIssue("INVALID_FUTURES_EXCHANGE", "error", {"exchange": exchange}))
    normalized = {
        "ts_code": ts_code,
        "symbol": symbol,
        "exchange": exchange,
        "name": name,
        "futures_code": str(row.get("fut_code") or "").strip().upper() or None,
        "multiplier": _decimal(row.get("multiplier"), "multiplier", issues),
        "trade_unit": str(row.get("trade_unit") or "").strip() or None,
        "per_unit": _decimal(row.get("per_unit"), "per_unit", issues),
        "quote_unit": str(row.get("quote_unit") or "").strip() or None,
        "quote_unit_description": str(row.get("quote_unit_desc") or "").strip() or None,
        "delivery_mode_description": str(row.get("d_mode_desc") or "").strip() or None,
        "list_date": _date(row.get("list_date"), "list_date", issues),
        "delist_date": _date(row.get("delist_date"), "delist_date", issues),
        "delivery_month": str(row.get("d_month") or "").strip() or None,
        "last_delivery_date": _date(row.get("last_ddate"), "last_ddate", issues),
        "trade_time_description": str(row.get("trade_time_desc") or "").strip() or None,
        "observed_on": observed_on,
        "quality_status": "valid",
    }
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(normalized, issues)


def normalize_hk_security_profile(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip().upper()
    name = str(row.get("name") or "").strip()
    list_status = str(row.get("list_status") or "L").strip().upper()
    if not HK_TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_HK_TS_CODE", "error", {"ts_code": ts_code}))
    if not name:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "name"}))
    if list_status not in {"L", "D", "P"}:
        issues.append(QualityIssue("INVALID_LIST_STATUS", "error", {"list_status": list_status}))
    normalized = {
        "ts_code": ts_code,
        "name": name,
        "full_name": str(row.get("fullname") or "").strip() or None,
        "english_name": str(row.get("enname") or "").strip() or None,
        "chinese_spell": str(row.get("cn_spell") or "").strip() or None,
        "market": str(row.get("market") or "").strip() or None,
        "list_status": list_status,
        "list_date": _date(row.get("list_date"), "list_date", issues),
        "delist_date": _date(row.get("delist_date"), "delist_date", issues),
        "trade_unit": _decimal(row.get("trade_unit"), "trade_unit", issues),
        "isin": str(row.get("isin") or "").strip() or None,
        "currency": str(row.get("curr_type") or "").strip().upper() or None,
        "observed_on": observed_on,
        "quality_status": "valid",
    }
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(normalized, issues)


def normalize_fx_instrument_profile(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip().upper()
    name = str(row.get("name") or "").strip()
    classification = str(row.get("classify") or "").strip().upper()
    exchange = str(row.get("exchange") or "").strip().upper()
    for field, value in (
        ("ts_code", ts_code),
        ("name", name),
        ("classification", classification),
        ("exchange", exchange),
    ):
        if not value:
            issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": field}))
    min_unit = _decimal(row.get("min_unit"), "min_unit", issues)
    max_unit = _decimal(row.get("max_unit"), "max_unit", issues)
    if min_unit is not None and max_unit is not None and min_unit > max_unit:
        issues.append(QualityIssue("INVALID_UNIT_RANGE", "error", {}))
    normalized = {
        "ts_code": ts_code,
        "name": name,
        "classification": classification,
        "exchange": exchange,
        "min_unit": min_unit,
        "max_unit": max_unit,
        "pip": _decimal(row.get("pip"), "pip", issues),
        "pip_cost": _decimal(row.get("pip_cost"), "pip_cost", issues),
        "target_spread": _decimal(row.get("traget_spread"), "traget_spread", issues),
        "min_stop_distance": _decimal(row.get("min_stop_distance"), "min_stop_distance", issues),
        "trading_hours": str(row.get("trading_hours") or "").strip() or None,
        "break_time": str(row.get("break_time") or "").strip() or None,
        "observed_on": observed_on,
        "quality_status": "valid",
    }
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(normalized, issues)


def normalize_macro_schedule(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    publish_date = _date(row.get("publish_date"), "publish_date", issues)
    title = str(row.get("title") or "").strip()
    issuing_org = str(row.get("issuing_org") or "").strip()
    if publish_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "publish_date"}))
    if not title:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "title"}))
    if not issuing_org:
        issuing_org = "未披露发布机构"
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "publish_date": publish_date,
            "title": title,
            "issuing_org": issuing_org,
            "release_month": str(row.get("month") or "").strip() or None,
            "data_api": str(row.get("data_api") or "").strip() or None,
            "observed_on": observed_on,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_cn_gdp(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    period = str(row.get("quarter") or "").strip()
    if not period:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "quarter"}))
    values = _metric_strings(
        row,
        ("gdp", "gdp_yoy", "pi", "pi_yoy", "si", "si_yoy", "ti", "ti_yoy"),
        issues,
    )
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "series_code": "CN_GDP",
            "series_name": "国内生产总值",
            "observation_period": period,
            "available_on": None,
            "observed_on": observed_on,
            "metric_values": values,
            "availability_scope": "observation_snapshot",
            "quality_status": "valid",
        },
        issues,
    )


def normalize_shibor(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    observation_date = _date(row.get("date"), "date", issues)
    if observation_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "date"}))
    values = _metric_strings(row, ("on", "1w", "2w", "1m", "3m", "6m", "9m", "1y"), issues)
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    assert observation_date is not None
    return NormalizedResult(
        {
            "series_code": "SHIBOR",
            "series_name": "上海银行间同业拆放利率",
            "observation_period": observation_date.isoformat(),
            "available_on": observation_date,
            "observed_on": observation_date,
            "metric_values": values,
            "availability_scope": "official_observation_date",
            "quality_status": "valid",
        },
        issues,
    )


def normalize_broker_recommendation(
    row: dict[str, Any],
    *,
    observed_on: date,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    month = str(row.get("month") or "").strip()
    try:
        recommendation_month = datetime.strptime(month, "%Y%m").date().replace(day=1)
    except ValueError:
        recommendation_month = None
        issues.append(QualityIssue("INVALID_MONTH", "error", {"field": "month"}))
    broker = str(row.get("broker") or "").strip()
    ts_code = str(row.get("ts_code") or "").strip()
    name = str(row.get("name") or "").strip()
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {"ts_code": ts_code}))
    for field, value in (("broker", broker), ("name", name)):
        if not value:
            issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": field}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "recommendation_month": recommendation_month,
            "broker": broker,
            "ts_code": ts_code,
            "security_name": name,
            "first_observed_on": observed_on,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_trade_calendar(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    exchange = str(row.get("exchange") or "").strip()
    cal_date = _date(row.get("cal_date"), "cal_date", issues)
    pretrade_date = _date(row.get("pretrade_date"), "pretrade_date", issues)
    raw_open = row.get("is_open")
    if raw_open not in (0, 1, "0", "1", False, True):
        issues.append(QualityIssue("INVALID_OPEN_FLAG", "error", {}))
    if not exchange:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "exchange"}))
    if cal_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "cal_date"}))
    if cal_date and pretrade_date and pretrade_date > cal_date:
        issues.append(QualityIssue("PRETRADE_AFTER_CAL_DATE", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "exchange": exchange,
            "cal_date": cal_date,
            "is_open": raw_open in (1, "1", True),
            "pretrade_date": pretrade_date,
        },
        issues,
    )


def normalize_daily_bar(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    numbers = {
        field: _decimal(row.get(source), source, issues)
        for field, source in (
            ("open", "open"),
            ("high", "high"),
            ("low", "low"),
            ("close", "close"),
            ("pre_close", "pre_close"),
            ("price_change", "change"),
            ("pct_change", "pct_chg"),
            ("volume_hands", "vol"),
            ("amount_thousand", "amount"),
        )
    }
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if trade_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "trade_date"}))

    required = ("open", "high", "low", "close", "volume_hands", "amount_thousand")
    for field in required:
        if numbers[field] is None:
            issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": field}))

    if all(numbers[field] is not None for field in ("open", "high", "low", "close")):
        open_price = numbers["open"]
        high = numbers["high"]
        low = numbers["low"]
        close = numbers["close"]
        assert open_price is not None and high is not None and low is not None and close is not None
        if min(open_price, high, low, close) < 0:
            issues.append(QualityIssue("NEGATIVE_PRICE", "error", {}))
        if high < low or not (low <= open_price <= high) or not (low <= close <= high):
            issues.append(QualityIssue("INVALID_OHLC_RELATION", "error", {}))

    for field in ("volume_hands", "amount_thousand"):
        value = numbers[field]
        if value is not None and value < 0:
            issues.append(QualityIssue("NEGATIVE_TURNOVER", "error", {"field": field}))

    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)

    volume_hands = numbers["volume_hands"]
    amount_thousand = numbers["amount_thousand"]
    assert volume_hands is not None and amount_thousand is not None
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "open": numbers["open"],
            "high": numbers["high"],
            "low": numbers["low"],
            "close": numbers["close"],
            "pre_close": numbers["pre_close"],
            "price_change": numbers["price_change"],
            "pct_change": numbers["pct_change"],
            "volume": volume_hands * Decimal("100"),
            "amount": amount_thousand * Decimal("1000"),
            "quality_status": "valid",
        },
        issues,
    )


def normalize_adjustment_factor(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    adj_factor = _decimal(row.get("adj_factor"), "adj_factor", issues)
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if trade_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "trade_date"}))
    if adj_factor is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "adj_factor"}))
    elif adj_factor <= 0:
        issues.append(QualityIssue("NON_POSITIVE_ADJ_FACTOR", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "adj_factor": adj_factor,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_daily_basic_metric(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    source_fields = {
        field: _decimal(row.get(field), field, issues)
        for field in (
            "close",
            "turnover_rate",
            "turnover_rate_f",
            "volume_ratio",
            "pe_ttm",
            "pb",
            "ps_ttm",
            "dv_ttm",
            "total_share",
            "float_share",
            "free_share",
            "total_mv",
            "circ_mv",
        )
    }
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if trade_date is None:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "trade_date"},
            )
        )
    for field in (
        "turnover_rate",
        "turnover_rate_f",
        "volume_ratio",
        "pb",
        "dv_ttm",
        "total_share",
        "float_share",
        "free_share",
        "total_mv",
        "circ_mv",
    ):
        value = source_fields[field]
        if value is not None and value < 0:
            issues.append(
                QualityIssue(
                    "NEGATIVE_DAILY_BASIC_VALUE",
                    "error",
                    {"field": field},
                )
            )
    close = source_fields["close"]
    if close is not None and close <= 0:
        issues.append(QualityIssue("NON_POSITIVE_PRICE", "error", {"field": "close"}))
    total_mv = source_fields["total_mv"]
    if total_mv is None or total_mv <= 0:
        issues.append(
            QualityIssue(
                "REQUIRED_POSITIVE_MARKET_VALUE",
                "error",
                {"field": "total_mv"},
            )
        )
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    assert total_mv is not None
    unit_multiplier = Decimal("10000")
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "close": close,
            "turnover_rate": source_fields["turnover_rate"],
            "turnover_rate_free": source_fields["turnover_rate_f"],
            "volume_ratio": source_fields["volume_ratio"],
            "pe_ttm": source_fields["pe_ttm"],
            "pb": source_fields["pb"],
            "ps_ttm": source_fields["ps_ttm"],
            "dividend_yield_ttm": source_fields["dv_ttm"],
            "total_share": (
                source_fields["total_share"] * unit_multiplier
                if source_fields["total_share"] is not None
                else None
            ),
            "float_share": (
                source_fields["float_share"] * unit_multiplier
                if source_fields["float_share"] is not None
                else None
            ),
            "free_share": (
                source_fields["free_share"] * unit_multiplier
                if source_fields["free_share"] is not None
                else None
            ),
            "total_market_value": total_mv * unit_multiplier,
            "circulating_market_value": (
                source_fields["circ_mv"] * unit_multiplier
                if source_fields["circ_mv"] is not None
                else None
            ),
            "quality_status": "valid",
        },
        issues,
    )


def normalize_trading_halt(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    suspend_type = str(row.get("suspend_type") or "").strip().upper()
    timing = str(row.get("suspend_timing") or "").strip() or None
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if trade_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "trade_date"}))
    if suspend_type not in {"S", "R"}:
        issues.append(QualityIssue("INVALID_SUSPEND_TYPE", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    event = {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "suspend_type": suspend_type,
        "suspend_timing": timing,
    }
    return NormalizedResult(
        event
        | {
            "event_key": _event_key(event),
            "known_at": trade_date,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_price_limit(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    pre_close = _decimal(row.get("pre_close"), "pre_close", issues)
    up_limit = _decimal(row.get("up_limit"), "up_limit", issues)
    down_limit = _decimal(row.get("down_limit"), "down_limit", issues)
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if trade_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "trade_date"}))
    if pre_close is not None and pre_close <= 0:
        issues.append(QualityIssue("INVALID_PRICE_LIMIT", "error", {"field": "pre_close"}))
    unbounded = (
        up_limit is not None
        and down_limit is not None
        and up_limit >= Decimal("9999")
        and down_limit <= 0
    )
    if unbounded:
        up_limit = None
        down_limit = None
    for field, value in (("up_limit", up_limit), ("down_limit", down_limit)):
        if not unbounded and (value is None or value <= 0):
            issues.append(QualityIssue("INVALID_PRICE_LIMIT", "error", {"field": field}))
    if up_limit is not None and down_limit is not None and down_limit >= up_limit:
        issues.append(QualityIssue("INVALID_PRICE_LIMIT_RANGE", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "pre_close": pre_close,
            "up_limit": up_limit,
            "down_limit": down_limit,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_st_status(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    security_name = str(row.get("name") or "").strip()
    st_type = str(row.get("type") or "").strip()
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if trade_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "trade_date"}))
    if not security_name:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "name"}))
    if not st_type:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "type"}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "security_name": security_name,
            "st_type": st_type,
            "st_type_name": str(row.get("type_name") or "").strip() or None,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_dividend_event(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    date_fields = {
        field: _date(row.get(field), field, issues)
        for field in (
            "end_date",
            "ann_date",
            "record_date",
            "ex_date",
            "pay_date",
            "div_listdate",
            "imp_ann_date",
            "base_date",
        )
    }
    numeric_fields = {
        field: _decimal(row.get(field), field, issues)
        for field in (
            "stk_div",
            "stk_bo_rate",
            "stk_co_rate",
            "cash_div",
            "cash_div_tax",
            "base_share",
        )
    }
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if date_fields["end_date"] is None:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "end_date"},
            )
        )
    known_at = date_fields["ann_date"] or date_fields["imp_ann_date"]
    if known_at is None:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "ann_date_or_imp_ann_date"},
            )
        )
    elif date_fields["ann_date"] is None:
        issues.append(
            QualityIssue(
                "ANNOUNCEMENT_DATE_FALLBACK",
                "warning",
                {"known_at_field": "imp_ann_date"},
            )
        )
    for field, numeric_value in numeric_fields.items():
        if numeric_value is not None and numeric_value < 0:
            issues.append(
                QualityIssue(
                    "NEGATIVE_CORPORATE_ACTION_VALUE",
                    "error",
                    {"field": field},
                )
            )
    ann_date = date_fields["ann_date"]
    for field in ("record_date", "ex_date", "pay_date", "div_listdate"):
        event_date = date_fields[field]
        if known_at and event_date and event_date < known_at:
            issues.append(
                QualityIssue(
                    "EVENT_DATE_BEFORE_ANNOUNCEMENT",
                    "warning",
                    {"field": field},
                )
            )
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    event = {
        "ts_code": ts_code,
        "end_date": date_fields["end_date"],
        "ann_date": ann_date,
        "known_at": known_at,
        "div_proc": str(row.get("div_proc") or "").strip() or None,
        **numeric_fields,
        **{
            field: date_fields[field]
            for field in (
                "record_date",
                "ex_date",
                "pay_date",
                "div_listdate",
                "imp_ann_date",
                "base_date",
            )
        },
        "quality_status": "valid",
    }
    return NormalizedResult(event | {"event_key": _event_key(event)}, issues)


def _required_security_date(
    row: dict[str, Any],
    date_field: str,
) -> tuple[str, date | None, list[QualityIssue]]:
    issues: list[QualityIssue] = []
    ts_code = str(row.get("ts_code") or "").strip()
    target_date = _date(row.get(date_field), date_field, issues)
    if not TS_CODE_PATTERN.fullmatch(ts_code):
        issues.append(QualityIssue("INVALID_TS_CODE", "error", {}))
    if target_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": date_field}))
    return ts_code, target_date, issues


def normalize_security_moneyflow(row: dict[str, Any]) -> NormalizedResult:
    ts_code, trade_date, issues = _required_security_date(row, "trade_date")
    fields = (
        "buy_sm_amount",
        "sell_sm_amount",
        "buy_md_amount",
        "sell_md_amount",
        "buy_lg_amount",
        "sell_lg_amount",
        "buy_elg_amount",
        "sell_elg_amount",
        "net_mf_amount",
    )
    values = {field: _decimal(row.get(field), field, issues) for field in fields}
    # Tushare资金流金额单位为万元；库内统一为元，避免前端混用单位。
    values = {
        field: value * Decimal("10000") if value is not None else None
        for field, value in values.items()
    }
    for field, numeric_value in values.items():
        if field != "net_mf_amount" and numeric_value is not None and numeric_value < 0:
            issues.append(
                QualityIssue(
                    "NEGATIVE_MONEYFLOW_GROSS_AMOUNT",
                    "error",
                    {"field": field},
                )
            )
    if all(value is None for value in values.values()):
        issues.append(
            QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "moneyflow_amounts"})
        )
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {"ts_code": ts_code, "trade_date": trade_date, **values, "quality_status": "valid"},
        issues,
    )


def _normalize_market_group_moneyflow(
    row: dict[str, Any],
    *,
    code_field: str,
    name_field: str,
) -> NormalizedResult:
    issues: list[QualityIssue] = []
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    group_code = str(row.get("ts_code") or "").strip()
    group_name = str(
        row.get(name_field) or row.get("industry") or row.get("name") or ""
    ).strip()
    if trade_date is None or not group_code or not group_name:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "trade_date_or_group_identity"},
            )
        )
    money_values = {
        target: _decimal(row.get(source), source, issues)
        for target, source in {
            "gross_inflow_yuan": "net_buy_amount",
            "gross_outflow_yuan": "net_sell_amount",
            "net_inflow_yuan": "net_amount",
        }.items()
    }
    # The provider publishes THS group-flow amounts in CNY 100 million.
    money_values = {
        field: value * Decimal("100000000") if value is not None else None
        for field, value in money_values.items()
    }
    company_count_value = _decimal(row.get("company_num"), "company_num", issues)
    if company_count_value is not None and company_count_value < 0:
        issues.append(QualityIssue("NEGATIVE_COMPANY_COUNT", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "trade_date": trade_date,
            code_field: group_code,
            name_field: group_name,
            "lead_stock_name": str(row.get("lead_stock") or "").strip() or None,
            "close": _decimal(
                row.get("close") or row.get("industry_index"), "close", issues
            ),
            "pct_change": _decimal(row.get("pct_change"), "pct_change", issues),
            "company_count": (
                int(company_count_value) if company_count_value is not None else None
            ),
            "lead_stock_pct_change": _decimal(
                row.get("pct_change_stock"), "pct_change_stock", issues
            ),
            "lead_stock_close": _decimal(
                row.get("close_price"), "close_price", issues
            ),
            **money_values,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_industry_moneyflow(row: dict[str, Any]) -> NormalizedResult:
    return _normalize_market_group_moneyflow(
        row,
        code_field="industry_code",
        name_field="industry_name",
    )


def normalize_concept_moneyflow(row: dict[str, Any]) -> NormalizedResult:
    return _normalize_market_group_moneyflow(
        row,
        code_field="concept_code",
        name_field="concept_name",
    )


def normalize_concept_master(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    concept_code = str(row.get("ts_code") or "").strip()
    concept_name = str(row.get("name") or "").strip()
    list_date = _date(row.get("list_date"), "list_date", issues)
    count = _decimal(row.get("count"), "count", issues)
    if not concept_code or not concept_name:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "concept"}))
    if count is not None and count < 0:
        issues.append(QualityIssue("NEGATIVE_CONSTITUENT_COUNT", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "concept_code": concept_code,
            "concept_name": concept_name,
            "constituent_count": int(count) if count is not None else None,
            "exchange_id": str(row.get("exchange") or "").strip() or None,
            "list_date": list_date,
            "concept_type": str(row.get("type") or "").strip() or None,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_concept_membership(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    concept_code = str(row.get("concept_code") or "").strip()
    candidates = (
        str(row.get("con_code") or "").strip(),
        str(row.get("code") or "").strip(),
        str(row.get("ts_code") or "").strip(),
    )
    ts_code = next((value for value in candidates if TS_CODE_PATTERN.fullmatch(value)), "")
    if not concept_code or not ts_code:
        issues.append(
            QualityIssue("INVALID_CONCEPT_MEMBERSHIP", "error", {"field": "concept_or_security"})
        )
    in_date = _date(row.get("in_date"), "in_date", issues)
    out_date = _date(row.get("out_date"), "out_date", issues)
    if in_date is not None and out_date is not None and out_date < in_date:
        issues.append(QualityIssue("INVALID_MEMBERSHIP_RANGE", "error", {}))
    weight = _decimal(row.get("weight"), "weight", issues)
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    raw_current = str(row.get("is_new") or "").strip().upper()
    return NormalizedResult(
        {
            "concept_code": concept_code,
            "ts_code": ts_code,
            "member_name": str(row.get("con_name") or row.get("name") or "").strip()
            or None,
            "weight": weight,
            "in_date": in_date,
            "out_date": out_date,
            "is_current": raw_current == "Y" if raw_current else out_date is None,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_pledge_snapshot(row: dict[str, Any], observed_on: date) -> NormalizedResult:
    ts_code, end_date, issues = _required_security_date(row, "end_date")
    fields = {
        "unrestricted_pledged_shares": "unrest_pledge",
        "restricted_pledged_shares": "rest_pledge",
        "total_shares": "total_share",
        "pledge_ratio": "pledge_ratio",
    }
    values = {
        target: _decimal(row.get(source), source, issues)
        for target, source in fields.items()
    }
    for field in ("unrestricted_pledged_shares", "restricted_pledged_shares", "total_shares"):
        current_value = values[field]
        if current_value is not None:
            values[field] = current_value * Decimal("10000")
    pledge_count = _decimal(row.get("pledge_count"), "pledge_count", issues)
    if any(value is not None and value < 0 for value in values.values()):
        issues.append(QualityIssue("NEGATIVE_PLEDGE_VALUE", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "end_date": end_date,
            "observed_on": observed_on,
            "pledge_count": int(pledge_count) if pledge_count is not None else None,
            **values,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_repurchase_event(row: dict[str, Any]) -> NormalizedResult:
    ts_code, announcement_date, issues = _required_security_date(row, "ann_date")
    value = {
        "ts_code": ts_code,
        "announcement_date": announcement_date,
        "end_date": _date(row.get("end_date"), "end_date", issues),
        "process": str(row.get("proc") or "").strip() or None,
        "expiry_date": _date(row.get("exp_date"), "exp_date", issues),
        "volume": _decimal(row.get("vol"), "vol", issues),
        "amount_yuan": _decimal(row.get("amount"), "amount", issues),
        "high_limit": _decimal(row.get("high_limit"), "high_limit", issues),
        "low_limit": _decimal(row.get("low_limit"), "low_limit", issues),
        "quality_status": "valid",
    }
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(value | {"event_key": _event_key(value)}, issues)


def normalize_holder_trade_event(row: dict[str, Any]) -> NormalizedResult:
    ts_code, announcement_date, issues = _required_security_date(row, "ann_date")
    holder_name = str(row.get("holder_name") or "").strip()
    direction_raw = str(row.get("in_de") or "").strip().upper()
    direction = (
        "increase"
        if direction_raw == "IN"
        else "decrease"
        if direction_raw == "DE"
        else ""
    )
    if not holder_name or not direction:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "holder_or_direction"},
            )
        )
    value = {
        "ts_code": ts_code,
        "announcement_date": announcement_date,
        "holder_name": holder_name,
        "holder_type": str(row.get("holder_type") or "").strip() or None,
        "direction": direction,
        "change_volume": _decimal(row.get("change_vol"), "change_vol", issues),
        "change_ratio": _decimal(row.get("change_ratio"), "change_ratio", issues),
        "after_share": _decimal(row.get("after_share"), "after_share", issues),
        "after_ratio": _decimal(row.get("after_ratio"), "after_ratio", issues),
        "average_price": _decimal(row.get("avg_price"), "avg_price", issues),
        "total_share": _decimal(row.get("total_share"), "total_share", issues),
        "begin_date": _date(row.get("begin_date"), "begin_date", issues),
        "close_date": _date(row.get("close_date"), "close_date", issues),
        "quality_status": "valid",
    }
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(value | {"event_key": _event_key(value)}, issues)


def normalize_shareholder_number(row: dict[str, Any]) -> NormalizedResult:
    ts_code, announcement_date, issues = _required_security_date(row, "ann_date")
    report_period = _date(row.get("end_date"), "end_date", issues)
    holder_count = _decimal(row.get("holder_num"), "holder_num", issues)
    if report_period is None or holder_count is None:
        missing_fields = [
            field
            for field, value in (
                ("end_date", report_period),
                ("holder_num", holder_count),
            )
            if value is None
        ]
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {
                    "field": "end_date_or_holder_num",
                    "missing_fields": missing_fields,
                },
            )
        )
    elif holder_count <= 0 or holder_count != holder_count.to_integral_value():
        issues.append(
            QualityIssue("INVALID_SHAREHOLDER_COUNT", "error", {})
        )
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    assert holder_count is not None
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "announcement_date": announcement_date,
            "report_period": report_period,
            "holder_count": int(holder_count),
            "quality_status": "valid",
        },
        issues,
    )


def normalize_top_holder(
    row: dict[str, Any],
    *,
    holder_scope: str,
) -> NormalizedResult:
    ts_code, announcement_date, issues = _required_security_date(row, "ann_date")
    report_period = _date(row.get("end_date"), "end_date", issues)
    holder_name = str(row.get("holder_name") or "").strip()
    hold_amount = _decimal(row.get("hold_amount"), "hold_amount", issues)
    hold_ratio = _decimal(row.get("hold_ratio"), "hold_ratio", issues)
    if holder_scope not in {"total", "float"}:
        issues.append(QualityIssue("INVALID_HOLDER_SCOPE", "error", {}))
    if report_period is None or not holder_name:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "end_date_or_holder_name"},
            )
        )
    if hold_amount is None and hold_ratio is None:
        issues.append(
            QualityIssue(
                "REQUIRED_FIELD_MISSING",
                "error",
                {"field": "hold_amount_or_hold_ratio"},
            )
        )
    if hold_amount is not None and hold_amount < 0:
        issues.append(QualityIssue("NEGATIVE_HOLDER_AMOUNT", "error", {}))
    if hold_ratio is not None and (hold_ratio < 0 or hold_ratio > 100):
        issues.append(QualityIssue("HOLDER_RATIO_OUT_OF_RANGE", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "holder_scope": holder_scope,
            "announcement_date": announcement_date,
            "report_period": report_period,
            "holder_name": holder_name,
            "hold_amount": hold_amount,
            "hold_ratio": hold_ratio,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_security_margin(row: dict[str, Any]) -> NormalizedResult:
    ts_code, trade_date, issues = _required_security_date(row, "trade_date")
    mappings = {
        "financing_balance": "rzye",
        "securities_lending_balance": "rqye",
        "securities_lending_balance_volume": "rqyl",
        "financing_buy": "rzmre",
        "securities_lending_sell_volume": "rqmcl",
        "financing_repay": "rzche",
        "securities_lending_repay_volume": "rqchl",
        "margin_balance": "rzrqye",
    }
    values = {
        target: _decimal(row.get(source), source, issues) for target, source in mappings.items()
    }
    for field, value in values.items():
        if value is not None and value < 0:
            issues.append(QualityIssue("NEGATIVE_MARGIN_VALUE", "error", {"field": field}))
    if all(value is None for value in values.values()):
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "margin_values"}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "ts_code": ts_code,
            "trade_date": trade_date,
            "exchange_id": str(row.get("exchange_id") or "").strip() or None,
            **values,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_index_weight(row: dict[str, Any]) -> NormalizedResult:
    issues: list[QualityIssue] = []
    index_code = str(row.get("index_code") or "").strip()
    con_code = str(row.get("con_code") or "").strip()
    trade_date = _date(row.get("trade_date"), "trade_date", issues)
    weight = _decimal(row.get("weight"), "weight", issues)
    if not index_code or not TS_CODE_PATTERN.fullmatch(con_code):
        issues.append(QualityIssue("INVALID_SECURITY_CODE", "error", {}))
    if trade_date is None or weight is None:
        issues.append(
            QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "trade_date_or_weight"})
        )
    elif weight < 0 or weight > 100:
        issues.append(QualityIssue("INDEX_WEIGHT_OUT_OF_RANGE", "error", {}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    return NormalizedResult(
        {
            "index_code": index_code,
            "ts_code": con_code,
            "con_code": con_code,
            "trade_date": trade_date,
            "weight": weight,
            "quality_status": "valid",
        },
        issues,
    )


def normalize_disclosure_schedule(row: dict[str, Any]) -> NormalizedResult:
    ts_code, announcement_date, issues = _required_security_date(row, "ann_date")
    report_period = _date(row.get("end_date"), "end_date", issues)
    planned_date = _date(row.get("modify_date") or row.get("pre_date"), "planned_date", issues)
    actual_date = _date(row.get("actual_date"), "actual_date", issues)
    previous_date = _date(row.get("pre_date"), "pre_date", issues)
    if report_period is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "end_date"}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    value = {
        "ts_code": ts_code,
        "announcement_date": announcement_date,
        "report_period": report_period,
        "planned_date": planned_date,
        "actual_date": actual_date,
        "previous_date": previous_date,
        "quality_status": "valid",
    }
    return NormalizedResult(value | {"event_key": _event_key(value)}, issues)


def normalize_share_float_event(row: dict[str, Any]) -> NormalizedResult:
    ts_code, announcement_date, issues = _required_security_date(row, "ann_date")
    float_date = _date(row.get("float_date"), "float_date", issues)
    float_share = _decimal(row.get("float_share"), "float_share", issues)
    float_ratio = _decimal(row.get("float_ratio"), "float_ratio", issues)
    if float_date is None:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "float_date"}))
    for field, numeric_value in (
        ("float_share", float_share),
        ("float_ratio", float_ratio),
    ):
        if numeric_value is not None and numeric_value < 0:
            issues.append(QualityIssue("NEGATIVE_SHARE_FLOAT_VALUE", "error", {"field": field}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    event_value = {
        "ts_code": ts_code,
        "announcement_date": announcement_date,
        "float_date": float_date,
        "float_share": float_share,
        "float_ratio": float_ratio,
        "holder_name": str(row.get("holder_name") or "").strip() or None,
        "share_type": str(row.get("share_type") or "").strip() or None,
        "quality_status": "valid",
    }
    return NormalizedResult(
        event_value | {"event_key": _event_key(event_value)},
        issues,
    )


def normalize_dragon_tiger_daily(row: dict[str, Any]) -> NormalizedResult:
    ts_code, trade_date, issues = _required_security_date(row, "trade_date")
    reason = str(row.get("reason") or "").strip()
    numeric_fields = {
        field: _decimal(row.get(field), field, issues)
        for field in (
            "close",
            "pct_change",
            "turnover_rate",
            "amount",
            "l_sell",
            "l_buy",
            "l_amount",
            "net_amount",
            "net_rate",
            "amount_rate",
        )
    }
    if not reason:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "reason"}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    value = {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "name": str(row.get("name") or "").strip() or None,
        **numeric_fields,
        "reason": reason,
        "quality_status": "valid",
    }
    return NormalizedResult(value | {"event_key": _event_key(value)}, issues)


def normalize_dragon_tiger_seat(row: dict[str, Any]) -> NormalizedResult:
    ts_code, trade_date, issues = _required_security_date(row, "trade_date")
    side_raw = str(row.get("side") or "").strip()
    side = (
        "buy"
        if side_raw in {"0", "buy", "BUY", "买入"}
        else "sell"
        if side_raw in {"1", "sell", "SELL", "卖出"}
        else ""
    )
    exalter = str(row.get("exalter") or "").strip()
    numeric_fields = {
        target: _decimal(row.get(source), source, issues)
        for target, source in {
            "buy_amount": "buy",
            "buy_rate": "buy_rate",
            "sell_amount": "sell",
            "sell_rate": "sell_rate",
            "net_buy": "net_buy",
        }.items()
    }
    if not side or not exalter:
        issues.append(QualityIssue("REQUIRED_FIELD_MISSING", "error", {"field": "side_or_exalter"}))
    if any(issue.severity == "error" for issue in issues):
        return NormalizedResult(None, issues)
    value = {
        "ts_code": ts_code,
        "trade_date": trade_date,
        "exalter": exalter,
        "side": side,
        **numeric_fields,
        "reason": str(row.get("reason") or "").strip() or None,
        "quality_status": "valid",
    }
    return NormalizedResult(value | {"event_key": _event_key(value)}, issues)
