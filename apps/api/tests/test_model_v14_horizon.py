from pathlib import Path

import pytest

from app.model_v14_horizon_service import (
    COMPARISON_VERSION,
    ModelV14HorizonService,
)
from app.short_backtest_service import ShortBacktestError, ShortBacktestService

ROOT = Path(__file__).resolve().parents[1]


def _evidence(
    *,
    active_delta: str = "0.010000000000",
    drawdown_delta: str = "-0.010000000000",
    turnover_reduction: str = "0.300000000000",
    cost_reduction: str = "0.300000000000",
    positive_windows: int = 2,
    median_window_delta: str = "0.005000000000",
) -> dict[str, object]:
    return {
        "integrity_ready": True,
        "only_changed_variable_verified": True,
        "positive_active_delta_windows": positive_windows,
        "median_window_active_delta": median_window_delta,
        "delta": {
            "active_return": active_delta,
            "maximum_drawdown": drawdown_delta,
            "turnover_reduction_ratio": turnover_reduction,
            "transaction_cost_reduction_ratio": cost_reduction,
        },
    }


def test_horizon_assessment_requires_full_period_and_both_window_improvement() -> None:
    assert ModelV14HorizonService._assessment(_evidence()) == "promising"
    assert (
        ModelV14HorizonService._assessment(_evidence(positive_windows=1))
        == "rejected"
    )
    assert (
        ModelV14HorizonService._assessment(_evidence(active_delta="-0.001"))
        == "rejected"
    )
    assert (
        ModelV14HorizonService._assessment(_evidence(cost_reduction="0.10"))
        == "mixed"
    )


def test_backtest_engine_allows_only_the_preregistered_horizon_change() -> None:
    run = {
        "signal_source": "lightgbm_lambdarank",
        "source_algorithm_code": "lightgbm_lambdarank",
    }
    configuration = {
        "portfolio_experiment_code": "PORT-HORIZON-R1",
        "only_changed_variable": "rebalance_trade_days_10_to_20",
        "holding_trade_days": 20,
        "portfolio_selection_rule": "top_n_full_refresh",
        "automatic_execution": False,
        "live_trading_enabled": False,
    }
    ShortBacktestService._validate_rebalance_contract(
        run,
        configuration,
        horizon_profile="medium",
        target_size=30,
        rebalance_days=20,
        baseline_rebalance_days=10,
    )

    with pytest.raises(ShortBacktestError, match="只允许冻结V1.4 Top30"):
        ShortBacktestService._validate_rebalance_contract(
            run,
            configuration,
            horizon_profile="medium",
            target_size=20,
            rebalance_days=20,
            baseline_rebalance_days=10,
        )


def test_horizon_database_contract_is_single_variable_and_non_trading() -> None:
    migration = (ROOT / "migrations" / "0125_v14_port_horizon_r1.sql").read_text(
        "utf-8"
    )
    source = (ROOT / "app" / "model_v14_horizon_service.py").read_text("utf-8")

    assert COMPARISON_VERSION == "jz-v14-port-horizon-r1-v1.0"
    assert "rebalance_trade_days_10_to_20" in migration
    assert "terminal evidence is immutable" in migration
    assert "window evidence is append-only" in migration
    assert "training_performed = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert '"parameter_search_performed": False' in source
    assert '"evaluation_role": "historical_replay_not_sealed"' in source
