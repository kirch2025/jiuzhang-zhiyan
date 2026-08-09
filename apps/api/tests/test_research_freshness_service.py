from pathlib import Path

from app.research_freshness_service import classify_freshness


def test_freshness_classification_uses_trading_day_lag() -> None:
    assert classify_freshness(0, inputs_ready=True, running=False) == "current"
    assert classify_freshness(1, inputs_ready=True, running=False) == "lagging"
    assert classify_freshness(2, inputs_ready=True, running=False) == "stale"
    assert classify_freshness(None, inputs_ready=False, running=False) == "blocked"
    assert classify_freshness(2, inputs_ready=True, running=True) == "advancing"


def test_frozen_score_extension_is_append_only_and_parameter_frozen() -> None:
    service = (
        Path(__file__).parents[1] / "app" / "research_freshness_service.py"
    ).read_text("utf-8")
    migration = (
        Path(__file__).parents[1]
        / "migrations"
        / "0031_research_freshness_and_frozen_scores.sql"
    ).read_text("utf-8")

    assert "linear_factor_model_weight" in service
    assert "on conflict (model_version, ts_code, trade_date) do nothing" in service
    assert "delete from daily_linear_factor_score" not in service
    assert "model_retraining', false" in service
    assert "parameter_change', false" in service
    assert "lightgbm_upgrade', false" in service
    assert "MAX_AUTOMATIC_TRADE_DAYS = 5" in service
    assert "research_advancement_run" in migration


def test_research_advancement_is_contiguous_and_fail_closed() -> None:
    root = Path(__file__).parents[1]
    freshness = (root / "app" / "research_freshness_service.py").read_text(
        "utf-8"
    )
    shadow = (root / "app" / "forward_shadow_service.py").read_text("utf-8")
    account = (root / "app" / "forward_account_service.py").read_text("utf-8")
    sync = (root / "app" / "data_sync.py").read_text("utf-8")

    assert 'current = snapshot["strategy_date"] or min(' in freshness
    for table in (
        "tradeability_calculation_run",
        "forward_advancement_run",
        "forward_shadow_run",
        "broker_execution_run",
        "risk_monitor_run",
    ):
        assert f'self._assert_ready_run("{table}"' in freshness
    assert "stage='no_rebalance_signal'" in shadow
    assert "connection.rollback()" in shadow
    assert "broker.forward_shadow_run_id is null" not in account
    assert "research_inputs_ready" in sync
    assert '"daily_bar"' in sync
    assert '"price_limit"' in sync
