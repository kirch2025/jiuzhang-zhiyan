from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas import ScreenerEvaluationRequest
from app.screener_service import PRIMARY_RANKING_MODEL, ScreenerError, ScreenerService


class FakeRankingConnection:
    def __init__(self, score_rows: list[dict[str, object]]) -> None:
        self.score_rows = score_rows
        self.calls = 0
        self.parameters: list[object] = []

    def execute(self, _query: str, params: object) -> "FakeRankingConnection":
        self.calls += 1
        self.parameters.append(params)
        return self

    def fetchone(self) -> dict[str, object] | None:
        return (
            {
                "id": "inference-1",
                "model_run_id": "model-run-released",
                "algorithm_code": PRIMARY_RANKING_MODEL,
                "artifact_checksum": "a" * 64,
            }
            if self.calls == 1
            else None
        )

    def fetchall(self) -> list[dict[str, object]]:
        return self.score_rows


class FakeEvidenceResult:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[dict[str, object]]:
        return self.rows


class FakeEvidenceConnection:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def execute(self, _query: str, _params: object) -> FakeEvidenceResult:
        return FakeEvidenceResult(self.rows)


class FakePrimaryModelStateConnection:
    def __init__(self, row: dict[str, object]) -> None:
        self.row = row
        self.params: object = None

    def execute(self, _query: str, params: object) -> "FakePrimaryModelStateConnection":
        self.params = params
        return self

    def fetchone(self) -> dict[str, object]:
        return self.row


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


def test_governed_rejection_is_audited_without_changing_the_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = ScreenerService()
    recorded: dict[str, object] = {}

    def reject(_request: ScreenerEvaluationRequest) -> dict[str, object]:
        raise ScreenerError("目标因子日没有成功快照")

    def record(
        _request: ScreenerEvaluationRequest,
        *,
        status: str,
        error_code: str,
        error_message: str,
    ) -> None:
        recorded.update(
            status=status,
            error_code=error_code,
            error_message=error_message,
        )

    monkeypatch.setattr(service, "_evaluate", reject)
    monkeypatch.setattr(service, "_record_failed_attempt", record)

    with pytest.raises(ScreenerError, match="目标因子日没有成功快照"):
        service.evaluate(request())

    assert recorded == {
        "status": "rejected",
        "error_code": "governed_rejection",
        "error_message": "目标因子日没有成功快照",
    }


def test_unexpected_screener_failure_persists_only_the_exception_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = ScreenerService()
    recorded: dict[str, object] = {}

    def fail(_request: ScreenerEvaluationRequest) -> dict[str, object]:
        raise RuntimeError("internal detail must stay out of the audit receipt")

    def record(
        _request: ScreenerEvaluationRequest,
        *,
        status: str,
        error_code: str,
        error_message: str,
    ) -> None:
        recorded.update(
            status=status,
            error_code=error_code,
            error_message=error_message,
        )

    monkeypatch.setattr(service, "_evaluate", fail)
    monkeypatch.setattr(service, "_record_failed_attempt", record)

    with pytest.raises(RuntimeError, match="internal detail"):
        service.evaluate(request())

    assert recorded == {
        "status": "failed",
        "error_code": "screener_internal_error",
        "error_message": "RuntimeError",
    }


def test_primary_model_state_does_not_confuse_candidate_with_release() -> None:
    connection = FakePrimaryModelStateConnection(
        {
            "registry_role": "challenger",
            "research_status": "research_ready",
            "candidate_model_run_id": "candidate-run",
            "candidate_model_version": "jz-lightgbm-research-v1.3",
            "candidate_artifact_status": "research_candidate",
            "release_version": None,
            "released_model_run_id": None,
            "released_artifact_checksum": None,
            "effective_from": None,
        }
    )

    state = ScreenerService._primary_model_state(connection)

    assert connection.params == (PRIMARY_RANKING_MODEL,)
    assert state["designated_role"] == "primary_ranking"
    assert state["registry_role"] == "challenger"
    assert state["candidate_artifact_status"] == "research_candidate"
    assert state["release_status"] == "not_released"
    assert state["active_for_ranking"] is False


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

    result = ScreenerService._apply_primary_ranking(connection, date(2026, 8, 7), items)

    assert result["ranking_model"] == PRIMARY_RANKING_MODEL
    assert result["mode"] == "lightgbm_primary"
    assert result["coverage_ratio"] == Decimal("1")
    assert [item["ts_code"] for item in items] == ["600000.SH", "000001.SZ"]
    assert connection.parameters[0] == (
        date(2026, 8, 7),
        PRIMARY_RANKING_MODEL,
        PRIMARY_RANKING_MODEL,
    )
    assert connection.parameters[1] == (
        "inference-1",
        "model-run-released",
        PRIMARY_RANKING_MODEL,
        "a" * 64,
        ["000001.SZ", "600000.SH"],
    )


def test_incomplete_lightgbm_coverage_fails_closed_to_explicit_factor_fallback() -> None:
    items = [
        {"ts_code": "000001.SZ", "composite_score": 1.5},
        {"ts_code": "600000.SH", "composite_score": 0.2},
    ]
    connection = FakeRankingConnection(
        [{"ts_code": "600000.SH", "universe_percentile": Decimal("90")}]
    )

    result = ScreenerService._apply_primary_ranking(connection, date(2026, 8, 7), items)

    assert result["ranking_model"] == "linear_factor_fallback"
    assert result["mode"] == "explicit_factor_fallback"
    assert result["coverage_ratio"] == Decimal("0.5")
    assert [item["ts_code"] for item in items] == ["000001.SZ", "600000.SH"]


def test_market_evidence_does_not_change_candidate_order_or_score() -> None:
    items = [
        {"ts_code": "000001.SZ", "rank": 1, "composite_score": 1.5},
        {"ts_code": "300750.SZ", "rank": 2, "composite_score": 0.2},
    ]
    connection = FakeEvidenceConnection(
        [
            {
                "ts_code": "000001.SZ",
                "dragon_tiger_status": "not_listed",
                "dragon_tiger_days_20": 0,
                "dragon_tiger_latest_date": None,
                "broker_recommendation_status": "not_recommended",
                "broker_recommendation_month": date(2026, 8, 1),
                "broker_recommendation_count": 0,
                "brokers": [],
                "shareholder_count_status": "available",
                "shareholder_count_latest": 90000,
                "shareholder_count_previous": 100000,
                "shareholder_count_change_ratio": Decimal("-0.1"),
                "shareholder_count_announcement_date": date(2026, 7, 31),
                "shareholder_count_report_period": date(2026, 6, 30),
            },
            {
                "ts_code": "300750.SZ",
                "dragon_tiger_status": "listed",
                "dragon_tiger_days_20": 2,
                "dragon_tiger_latest_date": date(2026, 8, 7),
                "broker_recommendation_status": "recommended",
                "broker_recommendation_month": date(2026, 8, 1),
                "broker_recommendation_count": 8,
                "brokers": ["中国银河", "华泰证券"],
                "shareholder_count_status": "insufficient",
                "shareholder_count_latest": 300000,
                "shareholder_count_previous": None,
                "shareholder_count_change_ratio": None,
                "shareholder_count_announcement_date": date(2026, 8, 5),
                "shareholder_count_report_period": date(2026, 7, 31),
            },
        ]
    )

    ScreenerService._attach_market_evidence(connection, date(2026, 8, 7), date(2026, 8, 10), items)

    assert [item["ts_code"] for item in items] == ["000001.SZ", "300750.SZ"]
    assert [item["composite_score"] for item in items] == [1.5, 0.2]
    assert items[1]["dragon_tiger_days_20"] == 2
    assert items[1]["broker_recommendation_count"] == 8
    assert items[0]["shareholder_count_change_ratio"] == Decimal("-0.1")
    assert items[1]["shareholder_count_status"] == "insufficient"


def test_market_evidence_contract_is_point_in_time_and_non_ranking() -> None:
    source = (Path(__file__).parents[1] / "app" / "screener_service.py").read_text(encoding="utf-8")
    assert "limit 20" in source
    assert "count(distinct event.trade_date)" in source
    assert "recommendation.first_observed_on<=%s" in source
    assert "number.announcement_date<=%s" in source
    assert "row_number() over" in source
    assert '"affects_ranking": False' in source


def test_growth_breakout_template_exposes_truthful_research_block() -> None:
    template = next(
        item for item in ScreenerService._templates() if item["template_code"] == "growth_breakout"
    )
    assert template["availability"] == "blocked"
    assert template["factors"] == []
    assert "研究未放行" in template["boundary"]
    assert "标准化因子、IC与成本后回测" in template["boundary"]


def test_screener_exposes_eight_horizon_templates_without_inventing_evidence() -> None:
    templates = ScreenerService._templates()
    by_code = {item["template_code"]: item for item in templates}

    assert len(templates) == 8
    assert set(by_code) == {
        "reversal_low_vol",
        "small_low_vol",
        "low_vol_dividend_watch",
        "growth_breakout",
        "quality_value",
        "trend_momentum",
        "industry_leader",
        "earnings_improvement",
    }
    assert by_code["trend_momentum"]["availability"] == "research_only"
    assert by_code["trend_momentum"]["operational_stage"] == "live_observation"
    assert [item["factor_code"] for item in by_code["trend_momentum"]["factors"]] == [
        "momentum_20",
        "volatility_20",
    ]
    for code in ["quality_value", "industry_leader", "earnings_improvement"]:
        assert by_code[code]["availability"] == "blocked"
        assert by_code[code]["factors"] == []
        assert "研究未放行" in by_code[code]["boundary"]
    assert by_code["quality_value"]["holding_period"] == "60—250日"
    assert by_code["industry_leader"]["style"] == "core"


def test_blocked_templates_report_completed_research_contracts_truthfully() -> None:
    evidence = {
        code: {"readiness_status": "research_only"}
        for code in {
            "revenue_growth_acceleration",
            "profit_growth_acceleration",
            "earnings_improvement_composite",
            "cash_conversion_acceleration",
        }
    }
    templates = ScreenerService._templates(
        fundamental_evidence=evidence,
        industry_history_ready=True,
    )
    by_code = {item["template_code"]: item for item in templates}

    assert "行业龙头策略已放行" in by_code["industry_leader"]["gate_summary"]
    assert "盈利改善V1已保存公告日PIT" in by_code["earnings_improvement"][
        "boundary"
    ]
    assert by_code["industry_leader"]["availability"] == "available"
    assert by_code["industry_leader"]["operational_stage"] == "refresh_required"
    assert "当日证据待刷新" in by_code["industry_leader"]["boundary"]
    assert by_code["earnings_improvement"]["availability"] == "blocked"
    assert by_code["earnings_improvement"]["factors"] == []
    assert templates[0]["template_code"] == "reversal_low_vol"
    assert templates[0]["release_plan"] == "released"
    assert templates[1]["template_code"] == "industry_leader"
    assert templates[1]["release_sequence"] == 2
    assert templates[1]["release_plan"] == "released"
    assert templates[-1]["template_code"] == "quality_value"
    assert templates[-1]["release_plan"] == "final"


def test_earnings_template_reports_cost_evidence_without_changing_ranking() -> None:
    fundamental_evidence = {
        code: {"readiness_status": "candidate"}
        for code in {
            "revenue_growth_acceleration",
            "profit_growth_acceleration",
            "earnings_improvement_composite",
            "cash_conversion_acceleration",
        }
    }
    cost_evidence = {
        code: {"evidence_status": "evidence_ready"}
        for code in {
            "profit_growth_acceleration_pit",
            "earnings_improvement_composite_pit",
        }
    }

    template = next(
        item
        for item in ScreenerService._templates(
            fundamental_evidence=fundamental_evidence,
            fundamental_candidate_evidence=cost_evidence,
        )
        if item["template_code"] == "earnings_improvement"
    )

    assert template["availability"] == "blocked"
    assert template["factors"] == []
    assert "Top50成本回测" in template["description"]
    assert "历史回测盈利不作为放行条件" in template["boundary"]
    assert "禁止接入LightGBM" in template["boundary"]


def test_earnings_template_enters_read_only_observation_on_exact_current_snapshot() -> None:
    fundamental_evidence = {
        code: {"readiness_status": "candidate"}
        for code in {
            "revenue_growth_acceleration",
            "profit_growth_acceleration",
            "earnings_improvement_composite",
            "cash_conversion_acceleration",
        }
    }
    cost_evidence = {
        code: {"evidence_status": "evidence_ready"}
        for code in {
            "profit_growth_acceleration_pit",
            "earnings_improvement_composite_pit",
        }
    }
    current_evidence = {
        "profit_growth_acceleration_pit": {
            "readiness_status": "ready",
            "selected_count": 0,
        },
        "earnings_improvement_composite_pit": {
            "readiness_status": "ready",
            "selected_count": 50,
        },
    }

    template = next(
        item
        for item in ScreenerService._templates(
            fundamental_evidence=fundamental_evidence,
            fundamental_candidate_evidence=cost_evidence,
            fundamental_current_evidence=current_evidence,
        )
        if item["template_code"] == "earnings_improvement"
    )

    assert template["availability"] == "research_only"
    assert template["operational_stage"] == "live_observation"
    assert template["factors"] == []
    assert "LightGBM继续负责池内主排序" in template["description"]
    assert "不写入LightGBM特征" in template["boundary"]
    assert "不生成或提交订单" in template["boundary"]


def test_earnings_observation_is_non_ranking_top50_filter() -> None:
    source = (Path(__file__).parents[1] / "app" / "screener_service.py").read_text(
        encoding="utf-8"
    )
    assert "fundamental_factor_current_snapshot composite" in source
    assert "composite.observation_selected=true" in source
    assert "observation_signals = self._earnings_observation_signals" in source
    assert "ranking = self._apply_primary_ranking" in source


def test_growth_breakout_template_reports_mixed_research_result_without_unlocking() -> None:
    template = next(
        item
        for item in ScreenerService._templates(
            {
                "bollinger_compression": {"readiness_status": "candidate"},
                "volume_expansion": {"readiness_status": "research_only"},
            }
        )
        if item["template_code"] == "growth_breakout"
    )
    assert template["availability"] == "blocked"
    assert template["factors"] == []
    assert "布林带压缩已通过" in template["description"]
    assert "成交量放大" in template["boundary"]
    assert "未改变LightGBM生产排序" in template["boundary"]


def test_growth_breakout_template_reports_completed_pattern_study_truthfully() -> None:
    template = next(
        item
        for item in ScreenerService._templates(
            {
                "bollinger_compression": {"readiness_status": "candidate"},
                "volume_expansion": {"readiness_status": "research_only"},
            },
            {
                "volume_confirmed_breakout": {"readiness_status": "research_only"},
                "pullback_reacceleration": {"readiness_status": "research_only"},
            },
        )
        if item["template_code"] == "growth_breakout"
    )
    assert template["availability"] == "blocked"
    assert "未形成稳定超额" in template["description"]
    assert "月度稳定性或胜率" in template["boundary"]
    assert "未改变LightGBM生产排序" in template["boundary"]


def test_growth_research_queries_keep_candidate_and_pattern_versions_separate() -> None:
    source = (Path(__file__).parents[1] / "app" / "screener_service.py").read_text(encoding="utf-8")
    assert "research_version like 'jz-growth-breakout-candidates-%'" in source
    assert "research_version like 'jz-growth-breakout-patterns-%'" in source
    assert "research_version like 'jz-growth-breakout-conditioned-%'" in source
    assert "'jz-growth-breakout-industry-balanced-%'" in source
    assert "'jz-growth-breakout-market-regimes-%'" in source


def test_growth_template_reports_completed_condition_study_without_unlocking() -> None:
    condition_evidence = {
        f"{condition}:{pattern}": {"readiness_status": "research_only"}
        for condition in (
            "market_support",
            "industry_relative_strength",
            "financial_quality_guard",
            "full_confirmation",
        )
        for pattern in (
            "volume_confirmed_breakout",
            "pullback_reacceleration",
        )
    }
    template = next(
        item
        for item in ScreenerService._templates(
            {
                "bollinger_compression": {"readiness_status": "candidate"},
                "volume_expansion": {"readiness_status": "research_only"},
            },
            {
                "volume_confirmed_breakout": {"readiness_status": "research_only"},
                "pullback_reacceleration": {"readiness_status": "research_only"},
            },
            condition_evidence,
        )
        if item["template_code"] == "growth_breakout"
    )
    assert template["availability"] == "blocked"
    assert "市场、行业与财务条件" in template["description"]
    assert "具备门禁所需覆盖" in template["boundary"]
    assert "未改变LightGBM生产排序" in template["boundary"]


def test_growth_template_reports_industry_balance_without_unlocking() -> None:
    condition_evidence = {
        f"{condition}:{pattern}": {"readiness_status": "research_only"}
        for condition in (
            "market_support",
            "industry_relative_strength",
            "financial_quality_guard",
            "full_confirmation",
        )
        for pattern in (
            "volume_confirmed_breakout",
            "pullback_reacceleration",
        )
    }
    industry_evidence = {
        key: {"readiness_status": "research_only"}
        for key in condition_evidence
    }
    template = next(
        item
        for item in ScreenerService._templates(
            {
                "bollinger_compression": {"readiness_status": "candidate"},
                "volume_expansion": {"readiness_status": "research_only"},
            },
            {
                "volume_confirmed_breakout": {
                    "readiness_status": "research_only"
                },
                "pullback_reacceleration": {
                    "readiness_status": "research_only"
                },
            },
            condition_evidence,
            industry_evidence,
        )
        if item["template_code"] == "growth_breakout"
    )
    assert template["availability"] == "blocked"
    assert "行业等权复核均已完成" in template["description"]
    assert "训练期财务覆盖门禁已解除" in template["boundary"]
    assert "单行业权重约束在20%以内" in template["boundary"]
    assert "未改变LightGBM生产排序" in template["boundary"]


def test_growth_template_enters_manual_live_observation_after_research_is_complete() -> None:
    condition_evidence = {
        f"{condition}:{pattern}": {"readiness_status": "research_only"}
        for condition in (
            "market_support",
            "industry_relative_strength",
            "financial_quality_guard",
            "full_confirmation",
        )
        for pattern in (
            "volume_confirmed_breakout",
            "pullback_reacceleration",
        )
    }
    industry_evidence = {
        key: {"readiness_status": "research_only"}
        for key in condition_evidence
    }
    regime_evidence = {
        f"{regime}:{pattern}": {"readiness_status": "research_only"}
        for regime in (
            "broad_risk_on",
            "trend_pullback",
            "breadth_rebound",
            "risk_off",
        )
        for pattern in (
            "volume_confirmed_breakout",
            "pullback_reacceleration",
        )
    }
    template = next(
        item
        for item in ScreenerService._templates(
            {
                "bollinger_compression": {"readiness_status": "candidate"},
                "volume_expansion": {"readiness_status": "research_only"},
            },
            {
                "volume_confirmed_breakout": {
                    "readiness_status": "research_only"
                },
                "pullback_reacceleration": {
                    "readiness_status": "research_only"
                },
            },
            condition_evidence,
            industry_evidence,
            regime_evidence,
        )
        if item["template_code"] == "growth_breakout"
    )
    assert template["availability"] == "research_only"
    assert template["operational_stage"] == "live_observation"
    assert [item["factor_code"] for item in template["factors"]] == [
        "momentum_20",
        "volatility_20",
    ]
    assert "市场四象限只作实战观察标签" in template["description"]
    assert "盈利不是人工实操放行条件" in template["boundary"]
    assert "不等待20日" in template["boundary"]
    assert "不生成或提交订单" in template["boundary"]


def test_growth_live_observation_uses_frozen_point_in_time_patterns() -> None:
    source = (Path(__file__).parents[1] / "app" / "screener_service.py").read_text(
        encoding="utf-8"
    )
    assert "def _growth_observation_signals" in source
    assert "snapshot.signal_available_date is not null" in source
    assert "relative_volume>=1.5" in source
    assert "previous_relative_volume<=0.8" in source
    assert 'request.template_code == "growth_breakout"' in source
    assert '"profitability_required_for_manual_release": False' in source
    assert '"minimum_wait_trade_days": 0' in source


def test_financial_status_fails_closed_when_report_is_missing() -> None:
    assert ScreenerService._financial_status({}, date(2026, 7, 31)) == "unavailable"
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
