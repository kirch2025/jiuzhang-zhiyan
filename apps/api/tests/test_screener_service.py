from datetime import date
from decimal import Decimal

from app.schemas import ScreenerEvaluationRequest
from app.screener_service import PRIMARY_RANKING_MODEL, ScreenerService


class FakeRankingConnection:
    def __init__(self, score_rows: list[dict[str, object]]) -> None:
        self.score_rows = score_rows
        self.calls = 0

    def execute(self, _query: str, _params: object) -> "FakeRankingConnection":
        self.calls += 1
        return self

    def fetchone(self) -> dict[str, object] | None:
        return {"id": "inference-1"} if self.calls == 1 else None

    def fetchall(self) -> list[dict[str, object]]:
        return self.score_rows


def request() -> ScreenerEvaluationRequest:
    return ScreenerEvaluationRequest.model_validate(
        {
            "factors": [
                {"factor_code": "reversal_5", "weight": 60, "orientation": "high"},
                {"factor_code": "volatility_20", "weight": 40, "orientation": "low"},
            ],
            "filters": {
                "minimum_listing_trade_days": 60,
                "exchanges": ["SH", "SZ"],
                "minimum_market_value_yi": 50,
                "maximum_pe_ttm": 30,
                "minimum_amount_yi": 0.5,
            },
        }
    )


def eligible_row() -> dict[str, object]:
    return {
        "listing_age_known": True,
        "listing_trade_day_number": 100,
        "st_status_known": True,
        "is_st": False,
        "is_suspended": False,
        "price_limit_known": True,
        "eligible_for_research": True,
        "total_market_value": Decimal("6000000000"),
        "pe_ttm": Decimal("20"),
        "dividend_yield_ttm": Decimal("2.5"),
        "amount": Decimal("100000000"),
    }


def test_normalizes_factor_weights_without_changing_direction() -> None:
    weights = ScreenerService._normalized_weights(request())
    assert weights == {"reversal_5": 0.6, "volatility_20": 0.4}


def test_unknown_or_st_status_fails_closed() -> None:
    row = eligible_row()
    row["st_status_known"] = False
    assert not ScreenerService._passes_mandatory_gates(row, request())
    row["st_status_known"] = True
    row["is_st"] = True
    assert not ScreenerService._passes_mandatory_gates(row, request())


def test_optional_filters_use_real_units_and_positive_pe() -> None:
    row = eligible_row()
    assert ScreenerService._passes_filters(row, request())
    row["total_market_value"] = Decimal("4900000000")
    assert not ScreenerService._passes_filters(row, request())
    row["total_market_value"] = Decimal("6000000000")
    row["pe_ttm"] = Decimal("-5")
    assert not ScreenerService._passes_filters(row, request())


def test_result_digest_is_stable_and_rank_sensitive() -> None:
    items = [
        {"rank": 1, "ts_code": "000001.SZ", "composite_score": 1.2},
        {"rank": 2, "ts_code": "600000.SH", "composite_score": 0.9},
    ]
    first = ScreenerService._result_digest(items)
    assert first == ScreenerService._result_digest(items)
    items.reverse()
    assert first != ScreenerService._result_digest(items)


def test_lightgbm_is_primary_only_with_complete_filtered_universe_coverage() -> None:
    items = [
        {"ts_code": "000001.SZ", "composite_score": 1.5},
        {"ts_code": "600000.SH", "composite_score": 0.2},
    ]
    connection = FakeRankingConnection(
        [
            {"ts_code": "000001.SZ", "universe_percentile": Decimal("20")},
            {"ts_code": "600000.SH", "universe_percentile": Decimal("90")},
        ]
    )

    result = ScreenerService._apply_primary_ranking(
        connection, date(2026, 8, 7), items
    )

    assert result["ranking_model"] == PRIMARY_RANKING_MODEL
    assert result["mode"] == "lightgbm_primary"
    assert result["coverage_ratio"] == Decimal("1")
    assert [item["ts_code"] for item in items] == ["600000.SH", "000001.SZ"]


def test_incomplete_lightgbm_coverage_fails_closed_to_explicit_factor_fallback() -> None:
    items = [
        {"ts_code": "000001.SZ", "composite_score": 1.5},
        {"ts_code": "600000.SH", "composite_score": 0.2},
    ]
    connection = FakeRankingConnection(
        [{"ts_code": "600000.SH", "universe_percentile": Decimal("90")}]
    )

    result = ScreenerService._apply_primary_ranking(
        connection, date(2026, 8, 7), items
    )

    assert result["ranking_model"] == "linear_factor_fallback"
    assert result["mode"] == "explicit_factor_fallback"
    assert result["coverage_ratio"] == Decimal("0.5")
    assert [item["ts_code"] for item in items] == ["000001.SZ", "600000.SH"]


def test_financial_status_fails_closed_when_report_is_missing() -> None:
    assert (
        ScreenerService._financial_status({}, date(2026, 7, 31))
        == "unavailable"
    )
    assert ScreenerService._financial_risk_flags({}, "unavailable") == [
        "财务报表尚未接入，不能执行基本面核验"
    ]


def test_financial_status_uses_point_in_time_fields_and_detects_divergence() -> None:
    row = {
        "report_period": date(2026, 3, 31),
        "quality_status": "valid",
        "revenue": Decimal("100"),
        "revenue_yoy": Decimal("8"),
        "net_profit_parent": Decimal("10"),
        "net_profit_parent_yoy": Decimal("-3"),
        "operating_cash_flow": Decimal("-2"),
        "debt_to_assets": Decimal("81"),
        "industry": "电气设备",
    }
    status = ScreenerService._financial_status(row, date(2026, 7, 31))
    flags = ScreenerService._financial_risk_flags(row, status)
    assert status == "verified"
    assert "归母净利润为正但经营现金流为负" in flags
    assert "营收增长但归母净利润下降" in flags
    assert "非金融企业资产负债率高于80%" in flags


def test_financial_leverage_rule_does_not_apply_to_banks() -> None:
    row = {"industry": "银行", "debt_to_assets": Decimal("92")}
    assert ScreenerService._financial_risk_flags(row, "verified") == []
