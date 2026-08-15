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
    PER_TRADE_RISK_BUDGET_RATE,
    SHANGHAI_TZ,
    SINGLE_POSITION_LIMIT,
    STAMP_DUTY_SELL_RATE,
    TOTAL_POSITION_LIMIT,
    ManualTradingService,
    _advisory_budget,
    _board_lot_floor,
    _is_a_share_execution_time,
    _is_a_share_order_entry_time,
    _manual_fee_quote,
    _next_trade_calendar_floor,
    _suggested_position_range,
    invalidate_manual_overview_cache,
)
from app.schemas import (
    ManualAccountInitializeRequest,
    ManualBrokerStatementLineRequest,
    ManualCashFlowRequest,
    ManualDailyCashConfirmationRequest,
    ManualOperationalReadiness,
    ManualPositionEventItem,
    ManualPositionEventState,
    ManualResearchActionItem,
    ManualTradeFeeQuoteRequest,
    ManualTradeFillRequest,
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
    assert "/api/v1/trading/manual-account/daily-cash-confirmation" in paths
    assert "/api/v1/trading/manual-account/daily-candidate-freeze" in paths
    assert "/api/v1/trading/manual-account/position-risk-manager" in paths
    assert "/api/v1/trading/manual-account/precheck" in paths
    assert "/api/v1/trading/manual-account/fee-quote" in paths
    assert "/api/v1/trading/manual-account/fills" in paths
    assert "/api/v1/trading/manual-account/cash-flows" in paths
    assert "/api/v1/trading/manual-account/broker-reconciliation" in paths
    assert "/api/v1/trading/manual-account/reviews" in paths


def test_manual_overview_cache_is_bounded_copied_and_invalidatable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalidate_manual_overview_cache()
    service = ManualTradingService()
    calls = 0

    def load() -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"account": {"cash": "200000.00"}, "generation": calls}

    monkeypatch.setattr(service, "_load_overview", load)
    first = service.overview()
    first["generation"] = 999
    second = service.overview()

    assert calls == 1
    assert second["generation"] == 1

    invalidate_manual_overview_cache()
    assert service.overview()["generation"] == 2


def test_position_risk_manager_policy_is_bounded_and_manual_only() -> None:
    assert PER_TRADE_RISK_BUDGET_RATE == Decimal("0.005")
    assert _board_lot_floor(Decimal("399.99")) == 300
    assert _board_lot_floor(Decimal("99.99")) == 0
    assert _board_lot_floor(Decimal("-1")) == 0

    expected = {
        "broad_risk_on": (Decimal("0.12"), Decimal("0.20")),
        "trend_pullback": (Decimal("0.08"), Decimal("0.16")),
        "breadth_rebound": (Decimal("0.06"), Decimal("0.12")),
        "risk_off": (Decimal("0.00"), Decimal("0.08")),
    }
    for regime, position_range in expected.items():
        assert _suggested_position_range(regime) == position_range
        assert position_range[1] <= TOTAL_POSITION_LIMIT

    service = (ROOT / "app" / "manual_trading_service.py").read_text(encoding="utf-8")
    assert '"automatic_order_allowed": False' in service
    assert '"position_decision_sheet"' in service
    assert "soft_gate_override_penalty" in service
    manager_source = service.split("def position_risk_manager", 1)[1].split(
        "@staticmethod", 1
    )[0]
    assert "other_fee_cny+transfer_fee_cny" not in manager_source
    assert "reconciled_at::date" in manager_source


def test_position_budgets_follow_current_observable_nav() -> None:
    nav = Decimal("400000.00")
    assert _advisory_budget(nav, SINGLE_POSITION_LIMIT) == Decimal("20000.00")
    assert _advisory_budget(nav, TOTAL_POSITION_LIMIT) == Decimal("80000.00")

    service = (ROOT / "app" / "manual_trading_service.py").read_text(
        encoding="utf-8"
    )
    precheck_source = service.split("def precheck", 1)[1]
    assert "INITIAL_CAPITAL * SINGLE_POSITION_LIMIT" not in precheck_source
    assert "INITIAL_CAPITAL * TOTAL_POSITION_LIMIT" not in precheck_source


def test_next_trade_calendar_floor_advances_after_market_close() -> None:
    before_close = datetime(2026, 8, 12, 14, 59, tzinfo=SHANGHAI_TZ)
    after_close = datetime(2026, 8, 12, 15, 1, tzinfo=SHANGHAI_TZ)
    assert _next_trade_calendar_floor(before_close) == date(2026, 8, 12)
    assert _next_trade_calendar_floor(after_close) == date(2026, 8, 13)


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


@pytest.mark.parametrize(
    ("hour", "minute"),
    [(9, 15), (9, 25), (9, 30), (11, 30), (13, 0), (14, 57), (15, 0)],
)
def test_manual_trading_accepts_all_exchange_order_entry_windows(
    hour: int,
    minute: int,
) -> None:
    from datetime import time

    assert _is_a_share_order_entry_time(time(hour, minute)) is True


@pytest.mark.parametrize(
    ("hour", "minute"),
    [(9, 14), (9, 26), (11, 31), (12, 0), (15, 1)],
)
def test_manual_trading_rejects_non_trading_sessions(hour: int, minute: int) -> None:
    from datetime import time

    assert _is_a_share_order_entry_time(time(hour, minute)) is False


@pytest.mark.parametrize(
    ("hour", "minute"),
    [(9, 25), (9, 30), (11, 30), (13, 0), (14, 57), (15, 0)],
)
def test_manual_fill_accepts_real_auction_execution_times(hour: int, minute: int) -> None:
    from datetime import time

    assert _is_a_share_execution_time(time(hour, minute)) is True


@pytest.mark.parametrize(
    ("hour", "minute"),
    [(9, 15), (9, 20), (9, 26), (11, 31), (14, 58), (14, 59)],
)
def test_manual_fill_rejects_order_only_or_non_execution_times(
    hour: int,
    minute: int,
) -> None:
    from datetime import time

    assert _is_a_share_execution_time(time(hour, minute)) is False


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
    with pytest.raises(ValidationError):
        ManualCashFlowRequest(
            flow_type="DEPOSIT",
            occurred_at=datetime(2026, 8, 8, 10, tzinfo=UTC),
            amount_cny=Decimal("1"),
            external_reference="",
        )

    migration = (ROOT / "migrations" / "0066_manual_account_primary_and_cashflow.sql").read_text(
        encoding="utf-8"
    )
    assert "risk_controls_mode" in migration
    assert "performance_primary" in migration
    assert "manual_account_cash_flow" in migration
    assert "manual_cash_flow_append_only" in migration
    assert "external_cash_flow_excluded" not in migration


def test_live_manual_execution_hardening_contract() -> None:
    confirmation = ManualDailyCashConfirmationRequest(
        trade_date=date(2026, 8, 13),
        broker_cash_balance_cny=Decimal("200000.00"),
        broker_account_reference="broker-tail-0001",
    )
    assert confirmation.broker_cash_balance_cny == Decimal("200000.00")
    migration = (
        ROOT / "migrations" / "0107_manual_live_execution_hardening.sql"
    ).read_text(encoding="utf-8")
    assert "manual_account_daily_cash_confirmation" in migration
    assert "manual_trade_fill_precheck_unique_idx" in migration
    assert "manual_daily_cash_confirmation_append_only" in migration

    service = (ROOT / "app" / "manual_trading_service.py").read_text(
        encoding="utf-8"
    )
    precheck = service.split("def precheck", 1)[1].split("def fee_quote", 1)[0]
    fill = service.split("def record_fill", 1)[1].split(
        "def _allocate_sale_and_review", 1
    )[0]
    assert "当日券商可用资金尚未与系统账本完成一致性确认" in precheck
    assert "盘中行情日期与当前交易日不一致" in precheck
    assert "盘中涨跌停价格边界不完整" in precheck
    assert "预交易门禁已过期，请重新获取实时行情并执行门禁" in fill
    assert "券商成交编号不能为空" in fill
    with pytest.raises(ValidationError):
        ManualTradeFillRequest(
            pretrade_check_id="69d25cf8-6e8f-45a7-bb77-7eb06b2548c1",
            executed_at=datetime(2026, 8, 13, 10, tzinfo=SHANGHAI_TZ),
            execution_price=Decimal("10"),
            fee_quote_fingerprint="a" * 64,
            fee_quote_confirmed=True,
            broker_reference="",
        )

    freeze_migration = (
        ROOT / "migrations" / "0108_manual_daily_candidate_freeze.sql"
    ).read_text(encoding="utf-8")
    assert "manual_daily_candidate_freeze" in freeze_migration
    assert "screener_signal_snapshot" in freeze_migration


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
