from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.manual_trading_service import ManualTradingService
from app.model_v14_forward_trial_service import (
    ModelV14ForwardTrialError,
    ModelV14ForwardTrialService,
)


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class _BudgetConnection:
    def __init__(self, open_rows=None):
        self.open_rows = open_rows or []

    def execute(self, query, params):
        if "micro_pilot_policy" in query:
            return _Rows(
                [
                    {
                        "micro_pilot_policy": {
                            "total_capital_limit_rate": "0.05",
                            "single_security_limit_rate": "0.01",
                            "leverage_allowed": False,
                            "automatic_order_allowed": False,
                        }
                    }
                ]
            )
        if "from manual_position_lot lot" in query:
            return _Rows(self.open_rows)
        raise AssertionError(query)


def test_v14_forward_trial_migration_freezes_two_strategy_identities():
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "0126_v14_forward_trial.sql"
    ).read_text(encoding="utf-8")
    assert "V14-TOP30-FWD-R1" in migration
    assert "V14-MICRO-PILOT-R1" in migration
    assert "shadow_target_count = 30" in migration
    assert "formal_promotion_allowed = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "model_trial_plan_id" in migration
    assert migration.count("deny_v14_forward_trial_mutation") >= 4
    correction = (
        Path(__file__).parents[1]
        / "migrations"
        / "0127_v14_forward_trial_tradeability_correction.sql"
    ).read_text(encoding="utf-8")
    assert "model_universe_rank" in correction
    assert "model_v14_forward_trial_disposition" in correction
    assert "unrestricted inference universe" in correction


def test_trial_windows_must_be_three_non_overlapping_twenty_day_blocks():
    windows = [
        {"sequence_number": 1, "observation_positions": [1, 20], "resolved_start": "2026-08-17"},
        {"sequence_number": 2, "observation_positions": [21, 40]},
        {"sequence_number": 3, "observation_positions": [41, 60]},
    ]
    ModelV14ForwardTrialService._assert_windows(windows, date(2026, 8, 17))
    windows[1]["observation_positions"] = [20, 39]
    with pytest.raises(ModelV14ForwardTrialError, match="重叠"):
        ModelV14ForwardTrialService._assert_windows(windows, date(2026, 8, 17))


def test_micro_pilot_one_percent_limit_is_a_hard_block():
    state = ManualTradingService._model_trial_budget_state(
        connection=_BudgetConnection(),
        plan_id=uuid4(),
        trade_date_value=date(2026, 8, 17),
        observable_nav=Decimal("200000"),
        ts_code="000001.SZ",
        requested_gross=Decimal("2000.01"),
    )
    assert state["risk_controls_mode"] == "hard"
    assert state["total_limit_cny"] == "10000.00"
    assert state["single_limit_cny"] == "2000.00"
    assert any("单券硬上限" in item for item in state["hard_blocks"])
    assert state["automatic_order_allowed"] is False


def test_micro_pilot_exact_one_percent_is_allowed_by_overlay():
    state = ManualTradingService._model_trial_budget_state(
        connection=_BudgetConnection(),
        plan_id=uuid4(),
        trade_date_value=date(2026, 8, 17),
        observable_nav=Decimal("200000"),
        ts_code="000001.SZ",
        requested_gross=Decimal("2000.00"),
    )
    assert state["hard_blocks"] == []
