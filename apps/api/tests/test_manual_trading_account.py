from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.main import app
from app.manual_trading_service import (
    A_SHARE_TRANSFER_FEE_RATE,
    COMMISSION_RATE,
    INITIAL_CAPITAL,
    MAXIMUM_HOLDING_COUNT,
    MINIMUM_COMMISSION_CNY,
    SINGLE_POSITION_LIMIT,
    STAMP_DUTY_SELL_RATE,
    TOTAL_POSITION_LIMIT,
    _manual_fee_quote,
)
from app.schemas import (
    ManualAccountInitializeRequest,
    ManualBrokerStatementLineRequest,
    ManualCashFlowRequest,
    ManualOperationalReadiness,
    ManualPositionEventItem,
    ManualPositionEventState,
    ManualResearchActionItem,
    ManualTradeFeeQuoteRequest,
)

ROOT = Path(__file__).resolve().parents[1]


def test_manual_account_frozen_initialization_contract() -> None:
    request = ManualAccountInitializeRequest()
    assert request.initial_capital_cny == Decimal("200000.00")
    assert request.start_trade_date == date(2026, 8, 10)
    assert request.automatic_order_allowed is False
    assert INITIAL_CAPITAL == Decimal("200000.00")
    assert TOTAL_POSITION_LIMIT == Decimal("0.20")
    assert SINGLE_POSITION_LIMIT == Decimal("0.05")
    assert MAXIMUM_HOLDING_COUNT == 3

    with pytest.raises(ValidationError):
        ManualAccountInitializeRequest(initial_capital_cny=Decimal("200001"))


def test_manual_account_routes_are_exposed() -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/trading/manual-account/initialize" in paths
    assert "/api/v1/trading/manual-account/overview" in paths
    assert "/api/v1/trading/manual-account/precheck" in paths
    assert "/api/v1/trading/manual-account/fee-quote" in paths
    assert "/api/v1/trading/manual-account/fills" in paths
    assert "/api/v1/trading/manual-account/cash-flows" in paths
    assert "/api/v1/trading/manual-account/broker-reconciliation" in paths
    assert "/api/v1/trading/manual-account/reviews" in paths


def test_manual_fill_fees_are_decimal_versioned_and_side_aware() -> None:
    assert COMMISSION_RATE == Decimal("0.00025")
    assert MINIMUM_COMMISSION_CNY == Decimal("5.00")
    assert STAMP_DUTY_SELL_RATE == Decimal("0.0005")
    assert A_SHARE_TRANSFER_FEE_RATE == Decimal("0.00001")

    request = ManualTradeFeeQuoteRequest(
        pretrade_check_id="69d25cf8-6e8f-45a7-bb77-7eb06b2548c1",
        execution_price=Decimal("16.05"),
    )
    assert request.execution_price == Decimal("16.05")

    buy = _manual_fee_quote(side="BUY", shares=1000, execution_price=request.execution_price)
    assert buy["gross_amount_cny"] == "16050.00"
    assert buy["commission_cny"] == "5.00"
    assert buy["stamp_duty_cny"] == "0.00"
    assert buy["transfer_fee_cny"] == "0.16"
    assert buy["total_fee_cny"] == "5.16"
    assert buy["cash_delta_cny"] == "-16055.16"
    assert len(buy["quote_fingerprint"]) == 64

    sell = _manual_fee_quote(side="SELL", shares=1000, execution_price=request.execution_price)
    assert sell["commission_cny"] == "5.00"
    assert sell["stamp_duty_cny"] == "8.03"
    assert sell["transfer_fee_cny"] == "0.16"
    assert sell["total_fee_cny"] == "13.19"
    assert sell["cash_delta_cny"] == "16036.81"

    migration = (
        ROOT / "migrations" / "0078_manual_fill_automatic_fee_quote.sql"
    ).read_text(encoding="utf-8")
    assert "fee_policy_snapshot jsonb" in migration
    assert "fee_quote_fingerprint char(64)" in migration
    assert "system_standard_estimate_confirmed" in migration


def test_database_contract_hard_disables_automatic_ordering() -> None:
    migration = (ROOT / "migrations" / "0064_manual_trading_account.sql").read_text(
        encoding="utf-8"
    )
    assert "automatic_order_allowed = false" in migration
    assert "automatic_order = false" in migration
    assert "manual_fill_append_only" in migration
    assert "automatic_on_full_exit" in migration
    assert "manual_limit_only" in migration


def test_cash_flow_and_advisory_risk_contract() -> None:
    deposit = ManualCashFlowRequest(
        flow_type="DEPOSIT",
        occurred_at=datetime(2026, 8, 8, 10, tzinfo=UTC),
        amount_cny=Decimal("5000.00"),
        external_reference="bank-001",
    )
    assert deposit.amount_cny == Decimal("5000.00")
    with pytest.raises(ValidationError):
        ManualCashFlowRequest(
            flow_type="WITHDRAWAL",
            occurred_at=datetime(2026, 8, 8, 10, tzinfo=UTC),
            amount_cny=Decimal("0"),
        )

    migration = (ROOT / "migrations" / "0066_manual_account_primary_and_cashflow.sql").read_text(
        encoding="utf-8"
    )
    assert "risk_controls_mode" in migration
    assert "performance_primary" in migration
    assert "manual_account_cash_flow" in migration
    assert "manual_cash_flow_append_only" in migration
    assert "external_cash_flow_excluded" not in migration


def test_manual_research_action_and_rating_snapshot_contract() -> None:
    action = ManualResearchActionItem(
        action_code="BUY_REVIEW",
        priority=3,
        ts_code="600000.SH",
        name="契约测试证券",
        rating="strong_buy",
        rating_label="强烈买入",
        rating_score=Decimal("97.5"),
        screener_rank=1,
        factor_date=date(2026, 8, 7),
        signal_available_date=date(2026, 8, 10),
        current_position=False,
        reason="契约测试，仅人工复核",
    )
    assert action.automatic_order is False

    migration = (
        ROOT / "migrations" / "0067_manual_rating_and_action_workflow.sql"
    ).read_text(encoding="utf-8")
    assert "quant_rating_snapshot jsonb" in migration
    assert "manual_pretrade_check" in migration


def test_manual_pilot_readiness_keeps_intraday_and_reconciliation_non_blocking() -> None:
    readiness = ManualOperationalReadiness(
        ready_for_manual_pilot=True,
        authority_trade_date=date(2026, 8, 7),
        factor_trade_date=date(2026, 8, 7),
        score_trade_date=date(2026, 8, 7),
        score_signal_available_date=date(2026, 8, 10),
        tradeability_trade_date=date(2026, 8, 7),
        next_open_trade_date=date(2026, 8, 10),
        passed_count=5,
        total_count=7,
        items=[
            {
                "code": "intraday-quote",
                "name": "盘中行情核验",
                "status": "waiting",
                "evidence": "每笔人工预检时核验",
                "blocking": False,
            }
        ],
        conclusion="静态证据就绪，盘中仍需逐笔预检。",
    )
    assert readiness.ready_for_manual_pilot is True
    assert readiness.items[0].blocking is False


def test_manual_position_events_are_point_in_time_and_holding_scoped() -> None:
    event = ManualPositionEventItem(
        event_key="event-001",
        ts_code="600000.SH",
        name="契约测试证券",
        event_type="share_float",
        event_date=date(2026, 8, 20),
        observed_on=date(2026, 8, 7),
        title="限售解禁",
        detail="首发限售股份 · 占比 1.20%",
        severity="attention",
        source="tushare",
    )
    state = ManualPositionEventState(
        status="ready",
        as_of=date(2026, 8, 7),
        window_end=date(2026, 9, 21),
        held_security_count=1,
        covered_security_count=1,
        event_count=1,
        evidence_boundary="只扫描当前持仓且公告日在权威截止日前。",
    )
    assert event.observed_on <= state.as_of
    assert state.event_count == 1

    service = (ROOT / "app" / "manual_trading_service.py").read_text(encoding="utf-8")
    assert "security_disclosure_schedule" in service
    assert "security_share_float_event" in service
    assert "security_holder_trade_event" in service
    assert "d.announcement_date<=p.as_of" in service
    assert "v.known_at<=p.as_of" in service


def test_manual_performance_is_continuous_and_not_profit_gated() -> None:
    service = (ROOT / "app" / "manual_trading_service.py").read_text(encoding="utf-8")
    assert '"profitability_required_for_manual_release": False' in service
    assert '"review_checkpoints_trade_days": [1, 3, 5, 10]' in service
    assert '"day_20_role": "research_comparison_only"' in service
    assert '"monitoring_mode": "continuous_mark_to_market"' in service
    assert "maximum_favorable_excursion" in service
    assert "maximum_adverse_excursion" in service
    assert "observed_trade_days" in service
    assert 'account_rules["market_regime_snapshot"] = market_regime' in service
    assert '"automatic_order_allowed": False' in service


def test_broker_reconciliation_is_normalized_append_only_evidence() -> None:
    request = ManualBrokerStatementLineRequest(
        broker_reference="broker-fill-001",
        ts_code="600000.SH",
        side="BUY",
        executed_at=datetime(2026, 8, 10, 10, tzinfo=UTC),
        share_quantity=100,
        execution_price=Decimal("12.34"),
        commission_cny=Decimal("5.00"),
    )
    assert request.share_quantity == 100

    migration = (
        ROOT / "migrations" / "0072_manual_broker_fill_reconciliation.sql"
    ).read_text(encoding="utf-8")
    assert "manual_broker_statement_line" in migration
    assert "manual_broker_fill_reconciliation" in migration
    assert "manual_broker_statement_append_only" in migration
    assert "manual_broker_reconciliation_append_only" in migration
    assert "automatic_order = false" in migration
