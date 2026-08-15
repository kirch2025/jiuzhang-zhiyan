from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

from app.backtest_center_service import ENGINE_VERSION, PROFILE_CONFIGS, PROPOSAL_CONFIGS
from app.backtest_diagnostic_service import DIAGNOSTIC_VERSION, _compound
from app.backtest_stability_service import (
    BATCH_RUNTIME_SECONDS,
    MAX_WINDOWS,
    STABILITY_VERSION,
    TARGET_TRADE_DAYS,
    WINDOW_RUNTIME_SECONDS,
    BacktestStabilityService,
)
from app.backtest_turnover_candidate_service import (
    APPROVED_RULE,
    CANDIDATE_VERSION,
    COMPARISON_VERSION,
)
from app.backtest_turnover_candidate_service import (
    BATCH_RUNTIME_SECONDS as TURNOVER_BATCH_RUNTIME_SECONDS,
)
from app.backtest_turnover_candidate_service import (
    WINDOW_RUNTIME_SECONDS as TURNOVER_WINDOW_RUNTIME_SECONDS,
)
from app.backtest_turnover_diagnostic_service import (
    DIAGNOSTIC_VERSION as TURNOVER_DIAGNOSTIC_VERSION,
)
from app.backtest_turnover_diagnostic_service import (
    MAX_RUNTIME_SECONDS as TURNOVER_DIAGNOSTIC_RUNTIME_SECONDS,
)
from app.backtest_turnover_diagnostic_service import (
    TARGET_SEQUENCES,
)
from app.backtest_turnover_exit_candidate_service import (
    APPROVED_RULE as EXIT_APPROVED_RULE,
)
from app.backtest_turnover_exit_candidate_service import (
    CANDIDATE_VERSION as EXIT_CANDIDATE_VERSION,
)
from app.backtest_turnover_exit_candidate_service import (
    COMPARISON_VERSION as EXIT_COMPARISON_VERSION,
)
from app.migrations import migration_directory
from app.model_fair_backtest_service import (
    COMPARISON_VERSION as MODEL_COMPARISON_VERSION,
)
from app.model_fair_backtest_service import ModelFairBacktestService
from app.model_research_runtime import ALGORITHM_MODULES, runtime_available
from app.model_stability_service import (
    MAX_WINDOWS as MODEL_MAX_WINDOWS,
)
from app.model_stability_service import (
    MIN_TRADE_DAYS as MODEL_MIN_TRADE_DAYS,
)
from app.model_stability_service import (
    STABILITY_VERSION as MODEL_STABILITY_VERSION,
)
from app.model_stability_service import (
    ModelStabilityService,
)
from app.short_backtest_service import (
    MAX_CALENDAR_DAYS,
    MAX_RUNTIME_SECONDS,
    REBALANCE_DAYS,
    SUPPORTED_PROFILE_RULES,
    TARGET_SIZE,
    Position,
    ShortBacktestService,
)


def test_p2_backtest_contract_is_auditable_and_non_trading() -> None:
    migration = (
        migration_directory() / "0053_multi_horizon_backtest_p2.sql"
    ).read_text("utf-8")

    assert "CREATE TABLE IF NOT EXISTS backtest_strategy_version" in migration
    assert "configuration_fingerprint char(64)" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_run" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_nav_daily" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_order_audit" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_performance_metric" in migration
    assert "point_in_time_violation_count" in migration
    assert "accounting_identity_break_count" in migration
    assert "known_at::date >= signal_trade_date" in migration
    assert "execute_live" not in migration


def test_backtest_cleanup_never_deletes_append_only_audit_evidence() -> None:
    class EmptyResult:
        @staticmethod
        def fetchone() -> dict[str, bool]:
            return {"exists": False}

    class RecordingConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def execute(self, statement: str, _: object) -> EmptyResult:
            self.statements.append(statement)
            return EmptyResult()

    connection = RecordingConnection()

    ShortBacktestService._clear_evidence(connection, uuid4())

    deletes = [statement for statement in connection.statements if statement.startswith("delete")]
    assert all("backtest_beta_constraint_audit" not in statement for statement in deletes)
    assert all("backtest_order_audit" not in statement for statement in deletes)
    assert any("delete from backtest_signal_candidate" in statement for statement in deletes)
    assert any("select exists" in statement for statement in connection.statements)


def test_three_horizon_profiles_do_not_share_one_holding_rule() -> None:
    assert ENGINE_VERSION == "jz-daily-backtest-p2.0"
    by_horizon = {str(item["horizon_profile"]): item for item in PROFILE_CONFIGS}

    assert set(by_horizon) == {"short", "medium", "long"}
    assert by_horizon["short"]["holding_trade_days"] == 5
    assert by_horizon["medium"]["holding_trade_days"] == 20
    assert by_horizon["long"]["holding_trade_days"] == 60
    assert by_horizon["short"]["target_size"] == 20
    assert by_horizon["medium"]["target_size"] == 30
    assert by_horizon["long"]["signal_rule"].endswith("_pending")


def test_backtest_endpoint_keeps_live_trading_disabled() -> None:
    root = migration_directory().parent / "app"
    main = (root / "main.py").read_text("utf-8")
    read_model_router = (root / "operational_read_model_router.py").read_text("utf-8")
    service = (root / "backtest_center_service.py").read_text("utf-8")

    assert "app.include_router(operational_read_model_router)" in main
    assert '"/api/v1/backtests/readiness"' in read_model_router
    assert '"generic_execution_enabled": generic_execution_ready' in service
    assert '"live_trading_enabled": False' in service
    assert "generic_backtest_run_count" in service
    assert "latest_baseline" in service
    assert "不构成买卖建议" in service


def test_research_release_is_decoupled_from_production_promotion() -> None:
    migration = (
        migration_directory()
        / "0062_decouple_research_and_production_release.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "backtest_center_service.py"
    ).read_text("utf-8")

    assert "DROP CONSTRAINT" in migration
    assert "Legacy aggregate field" in migration
    assert "diagnostic_shadow_allowed" in migration
    assert "model_research_track" in migration
    assert "CHECK (live_trade_authorized = false)" in migration
    assert "CHECK (automatic_execution_allowed = false)" in migration
    assert '"release_planes": release_planes' in service
    assert '"live_trading_enabled": False' in service
    assert "不把60日生产观察" in service


def test_challenger_runtime_is_explicit_and_does_not_authorize_trading() -> None:
    assert ALGORITHM_MODULES == {
        "linear_factor": None,
        "lightgbm_lambdarank_5d": "lightgbm",
        "lightgbm_lambdarank": "lightgbm",
        "lightgbm_lambdarank_60d": "lightgbm",
        "xgboost_ranker": "xgboost",
    }
    assert all(runtime_available(code) for code in ALGORITHM_MODULES)


def test_lightgbm_primary_policy_keeps_execution_manual() -> None:
    migration = (
        migration_directory() / "0077_lightgbm_primary_model_policy.sql"
    ).read_text("utf-8")

    assert "THEN 'primary'" in migration
    assert "algorithm_code = 'lightgbm_lambdarank'" in migration
    assert "selection_ranking_enabled" in migration
    assert "primary_model_coverage" in migration
    assert "automatic_execution" in migration


def test_short_backtest_position_ledger_is_explicitly_research_only() -> None:
    migration = (
        migration_directory() / "0054_backtest_position_daily_p2.sql"
    ).read_text("utf-8")

    assert "CREATE TABLE IF NOT EXISTS backtest_position_daily" in migration
    assert "economic_units numeric(38, 18)" in migration
    assert "stale_carried" in migration
    assert "not broker shares" in migration

    heartbeat_migration = (
        migration_directory() / "0055_backtest_run_heartbeat_p2.sql"
    ).read_text("utf-8")
    assert "ADD COLUMN IF NOT EXISTS heartbeat_at" in heartbeat_migration
    assert "backtest_run_recovery_idx" in heartbeat_migration


def test_short_baseline_is_bounded_and_not_live_trading() -> None:
    source = (
        migration_directory().parent / "app" / "short_backtest_service.py"
    ).read_text("utf-8")

    assert TARGET_SIZE == 20
    assert REBALANCE_DAYS == 5
    assert MAX_CALENDAR_DAYS == 183
    assert MAX_RUNTIME_SECONDS == 60.0
    assert '"automatic_execution": False' in source
    assert '"live_trading_enabled": False' in source
    assert "while True" not in source
    assert "sleep(" not in source


def test_medium_baseline_reuses_governed_engine_with_distinct_contract() -> None:
    assert SUPPORTED_PROFILE_RULES == {
        "short": {
            "strategy_code": "jz-multifactor-short",
            "target_size": 20,
            "rebalance_days": 5,
        },
        "medium": {
            "strategy_code": "jz-multifactor-medium",
            "target_size": 30,
            "rebalance_days": 10,
        },
    }
    root = migration_directory().parent
    medium_cli = (root / "app" / "medium_backtest_cli.py").read_text("utf-8")
    harness = (root.parent.parent / "tools" / "harness.ps1").read_text("utf-8")
    center = (root / "app" / "backtest_center_service.py").read_text("utf-8")

    assert 'horizon_profile="medium"' in medium_cli
    assert '"backtest-medium-baseline"' in harness
    assert "latest_medium" in center
    assert "medium_execution_ready" in center
    assert center.count("and run.signal_source='linear_factor'") >= 2
    assert '"automatic_execution": False' in (
        root / "app" / "short_backtest_service.py"
    ).read_text("utf-8")


def test_model_comparison_uses_same_engine_costs_and_never_promotes() -> None:
    migration = (
        migration_directory() / "0071_model_fair_cost_backtest.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "model_fair_backtest_service.py"
    ).read_text("utf-8")

    assert MODEL_COMPARISON_VERSION == "jz-model-fair-cost-medium-v1.1"
    assert "CREATE TABLE IF NOT EXISTS backtest_signal_candidate" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_model_comparison_batch" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "SIGNAL_SOURCES" in service
    assert "model = None" in (
        migration_directory().parent / "app" / "short_backtest_service.py"
    ).read_text("utf-8")
    assert '"promotion_authorized": False' in service
    assert '"automatic_execution": False' in service
    summary = ModelFairBacktestService._summary(
        [
            {
                "signal_source": source,
                "tradeability_run_id": "same-run",
                "point_in_time_violation_count": 0,
                "accounting_identity_break_count": 0,
            }
            for source in (
                "linear_factor",
                "lightgbm_lambdarank",
                "xgboost_ranker",
            )
        ],
        uuid4(),
    )
    assert summary["same_tradeability_run"] is True
    assert summary["integrity_ready"] is True
    assert summary["promotion_authorized"] is False


def test_challenger_stability_uses_frozen_non_overlapping_windows() -> None:
    dates = [date(2024, 1, 1) + timedelta(days=index) for index in range(180)]
    chunks = ModelStabilityService._partition(dates)
    migration = (
        migration_directory() / "0073_model_nonoverlap_stability.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent / "app" / "model_stability_service.py"
    ).read_text("utf-8")

    assert MODEL_STABILITY_VERSION == "jz-model-nonoverlap-stability-v1.0"
    assert MODEL_MIN_TRADE_DAYS == 60
    assert MODEL_MAX_WINDOWS == 8
    assert [len(chunk) for chunk in chunks] == [60, 60, 60]
    assert all(
        left[-1] < right[0]
        for left, right in zip(chunks, chunks[1:], strict=False)
    )
    assert "CREATE TABLE IF NOT EXISTS backtest_model_stability_batch" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_model_stability_window" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "model_promotion_authorized = false" in migration
    assert '"parameters_frozen": True' in source
    assert '"model_promotion_authorized": False' in source
    assert '"automatic_execution": False' in source
    assert "while True" not in source
    assert "sleep(" not in source

def test_short_baseline_costs_and_metrics_are_decimal_governed() -> None:
    assert ShortBacktestService._commission(Decimal("1000")) == Decimal("5.00")
    assert ShortBacktestService._commission(Decimal("100000")) == Decimal("25.00")

    metrics = ShortBacktestService._performance(
        [0.01, -0.005, 0.02],
        [0.005, -0.002, 0.01],
        [0.0, -0.005, 0.0],
        [0.1, 0.2, 0.1],
        Decimal("1.025"),
        Decimal("1.013"),
        Decimal("123.45"),
        1,
        10,
    )

    assert metrics["total_return"] == Decimal("0.025000000000")
    assert metrics["maximum_drawdown"] == Decimal("-0.005000000000")
    assert metrics["transaction_cost_cny"] == Decimal("123.45")
    assert metrics["rejected_order_ratio"] == Decimal("0.100000000000")


def test_backtest_diagnostic_is_immutable_and_keeps_attribution_boundaries() -> None:
    migration = (
        migration_directory() / "0056_backtest_diagnostic_snapshot_p2.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent / "app" / "backtest_diagnostic_service.py"
    ).read_text("utf-8")

    assert DIAGNOSTIC_VERSION == "jz-short-baseline-diagnostic-p2.1"
    assert "CREATE TABLE IF NOT EXISTS backtest_diagnostic_snapshot" in migration
    assert "evidence_fingerprint char(64)" in migration
    assert "ON CONFLICT(run_id, diagnostic_version) DO NOTHING".lower() in source.lower()
    assert '"factor_return_attribution_available": False' in source
    assert '"security_lot_pnl_attribution_available": False' in source
    assert '"parameter_tuning_performed": False' in source
    assert '"model_upgrade_performed": False' in source
    assert "member.valid_from<=position.trade_date" in source
    assert _compound([Decimal("0.10"), Decimal("-0.10")]) == Decimal("-0.0100")


def test_fixed_parameter_stability_windows_are_bounded_and_non_overlapping() -> None:
    dates = [date(2020, 1, 1) + timedelta(days=index) for index in range(685)]
    chunks = BacktestStabilityService._partition(dates)

    assert STABILITY_VERSION == "jz-fixed-window-stability-p2.2"
    assert TARGET_TRADE_DAYS == 120
    assert WINDOW_RUNTIME_SECONDS == 10.0
    assert BATCH_RUNTIME_SECONDS == 150.0
    assert len(chunks) <= MAX_WINDOWS
    assert all(60 <= len(chunk) <= 120 for chunk in chunks)
    assert [item for chunk in chunks for item in chunk] == dates
    assert all(
        left[-1] < right[0]
        for left, right in zip(chunks, chunks[1:], strict=False)
    )


def test_stability_batch_is_auditable_and_never_tunes_the_model() -> None:
    migration = (
        migration_directory() / "0057_backtest_stability_batch_p2.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent / "app" / "backtest_stability_service.py"
    ).read_text("utf-8")

    assert "CREATE TABLE IF NOT EXISTS backtest_stability_batch" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_stability_window" in migration
    assert "window_count BETWEEN 0 AND 14" in migration
    assert '"parameters_frozen": True' in source
    assert '"model_upgrade_performed": False' in source
    assert '"live_trade_authorized": False' in source
    assert "while True" not in source
    assert "sleep(" not in source


def test_research_proposals_are_design_only_and_immutable() -> None:
    migration = (
        migration_directory() / "0058_backtest_research_proposal_p2.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent / "app" / "backtest_center_service.py"
    ).read_text("utf-8")

    assert "CREATE TABLE IF NOT EXISTS backtest_research_proposal" in migration
    assert "configuration_fingerprint char(64)" in migration
    assert "'draft_review', 'approved', 'rejected', 'retired'" in migration
    assert "automatic_execution\": false" in migration
    assert "approval_required\": true" in migration
    assert "on conflict(proposal_code, proposal_version) do nothing" in source.lower()

    by_code = {str(item["proposal_code"]): item for item in PROPOSAL_CONFIGS}
    assert set(by_code) == {
        "short-regime-gate",
        "short-turnover-control",
        "short-turnover-exit-repair",
    }
    assert len(by_code["short-regime-gate"]["candidate_rules"]) == 2
    assert len(by_code["short-turnover-control"]["candidate_rules"]) == 2
    assert len(by_code["short-turnover-exit-repair"]["candidate_rules"]) == 1
    assert all(
        any(
            criterion["metric"] == "future_shadow_trade_days"
            and criterion["value"] == 60
            for criterion in proposal["acceptance_criteria"]
        )
        for proposal in PROPOSAL_CONFIGS
    )
    assert all(
        any(
            criterion["metric"] == "point_in_time_violations"
            and criterion["value"] == 0
            for criterion in proposal["acceptance_criteria"]
        )
        for proposal in PROPOSAL_CONFIGS
    )


def test_turn_r1_candidate_keeps_baseline_pinned_and_replacements_bounded() -> None:
    baseline_candidates = [{"ts_code": f"{index:06d}.SZ"} for index in range(1, 61)]
    holdings = {
        f"{index:06d}.SZ": Position(
            acquired_trade_date=date(2026, 1, 2),
            units=Decimal("100"),
            last_hfq_close=Decimal("10"),
        )
        for index in range(21, 41)
    }
    candidate_codes = ShortBacktestService._desired_codes(
        baseline_candidates,
        holdings,
        {
            "target_size": 20,
            "portfolio_selection_rule": "turn_r1_top20_entry_top40_retain_max4",
            "entry_rank_lte": 20,
            "retain_rank_lte": 40,
            "maximum_replacements_per_rebalance": 4,
        },
    )

    assert len(candidate_codes) == 20
    assert len(set(holdings) - candidate_codes) == 0

    shifted_candidates = [
        {"ts_code": f"{index:06d}.SZ"} for index in range(1, 21)
    ] + [{"ts_code": f"{index:06d}.SZ"} for index in range(41, 81)]
    shifted_codes = ShortBacktestService._desired_codes(
        shifted_candidates,
        holdings,
        {
            "target_size": 20,
            "portfolio_selection_rule": "turn_r1_top20_entry_top40_retain_max4",
            "entry_rank_lte": 20,
            "retain_rank_lte": 40,
            "maximum_replacements_per_rebalance": 4,
        },
    )
    assert len(set(holdings) - shifted_codes) == 4
    assert len(shifted_codes - set(holdings)) == 4


def test_turn_r1_approval_and_comparison_are_research_only_and_bounded() -> None:
    migration = (
        migration_directory() / "0059_backtest_turnover_candidate_p2.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent
        / "app"
        / "backtest_turnover_candidate_service.py"
    ).read_text("utf-8")
    short_service = (
        migration_directory().parent / "app" / "short_backtest_service.py"
    ).read_text("utf-8")

    assert APPROVED_RULE == "TURN-R1"
    assert CANDIDATE_VERSION == "2.1.0-candidate"
    assert COMPARISON_VERSION == "jz-turn-r1-comparison-p2.1"
    assert TURNOVER_WINDOW_RUNTIME_SECONDS == 10.0
    assert TURNOVER_BATCH_RUNTIME_SECONDS == 150.0
    assert "CREATE TABLE IF NOT EXISTS backtest_proposal_decision" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_turnover_comparison_batch" in migration
    assert "CREATE TABLE IF NOT EXISTS backtest_turnover_comparison_window" in migration
    assert "overall_acceptance_passed = false" in migration
    assert '"automatic_execution": False' in service
    assert '"live_trade_authorized": False' in service
    assert '"market_regime_gate_implemented": False' in service
    assert "future_shadow_trade_days_required" in service
    assert "while True" not in service
    assert "sleep(" not in service
    assert "version='2.0.0-draft'" in short_service


def test_turn_r1b_forces_all_outside_buffer_holdings_into_exit_queue() -> None:
    holdings = {
        f"{index:06d}.SZ": Position(
            acquired_trade_date=date(2026, 1, 2),
            units=Decimal("100"),
            last_hfq_close=Decimal("10"),
        )
        for index in range(21, 41)
    }
    shifted_candidates = [
        {"ts_code": f"{index:06d}.SZ"} for index in range(1, 21)
    ] + [{"ts_code": f"{index:06d}.SZ"} for index in range(41, 81)]
    desired = ShortBacktestService._desired_codes(
        shifted_candidates,
        holdings,
        {
            "target_size": 20,
            "portfolio_selection_rule": (
                "turn_r1b_top20_entry_top40_retain_forced_exit"
            ),
            "entry_rank_lte": 20,
            "retain_rank_lte": 40,
            "force_exit_rank_gt": 40,
        },
    )

    assert len(desired) == 20
    assert len(set(holdings) - desired) == 20
    assert desired == {f"{index:06d}.SZ" for index in range(1, 21)}


def test_turn_r1b_is_independent_audited_candidate_without_parameter_tuning() -> None:
    source = (
        migration_directory().parent
        / "app"
        / "backtest_turnover_exit_candidate_service.py"
    ).read_text("utf-8")
    short_source = (
        migration_directory().parent / "app" / "short_backtest_service.py"
    ).read_text("utf-8")
    comparison_source = (
        migration_directory().parent
        / "app"
        / "backtest_turnover_candidate_service.py"
    ).read_text("utf-8")

    assert EXIT_APPROVED_RULE == "TURN-R1B"
    assert EXIT_CANDIDATE_VERSION == "2.2.0-candidate"
    assert EXIT_COMPARISON_VERSION == "jz-turn-r1b-comparison-p2.2"
    assert 'maximum_replacements_per_rebalance = None' in source
    assert 'force_exit_rank_gt = 40' in source
    assert '"parameter_tuning_performed": False' in source
    assert '"turn_r2_implemented": False' in source
    assert '"external_parameters_copied": False' in source
    assert "eligible_outside_top40_carryovers" in comparison_source
    assert "blocked_exit_reason_missing" in comparison_source
    assert "turn_r1b_top20_entry_top40_retain_forced_exit" in short_source
    assert "while True" not in source
    assert "sleep(" not in source


def test_turn_r1_failure_diagnostic_is_ex_post_and_never_tunes() -> None:
    migration = (
        migration_directory()
        / "0060_backtest_turnover_failure_diagnostic_p2.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent
        / "app"
        / "backtest_turnover_diagnostic_service.py"
    ).read_text("utf-8")

    assert TURNOVER_DIAGNOSTIC_VERSION == "jz-turn-r1-failure-diagnostic-p2.2"
    assert TARGET_SEQUENCES == (9, 10)
    assert TURNOVER_DIAGNOSTIC_RUNTIME_SECONDS == 30.0
    assert "CREATE TABLE IF NOT EXISTS backtest_turnover_diagnostic_snapshot" in migration
    assessment_migration = (
        migration_directory()
        / "0061_backtest_turnover_diagnostic_assessment_p2.sql"
    ).read_text("utf-8")
    assert "replacement_limit_lag_dominant" in assessment_migration
    assert "on conflict(comparison_batch_id, diagnostic_version) do nothing" in source.lower()
    assert '"forward_return_is_ex_post_diagnostic_only": True' in source
    assert '"forward_return_used_by_signal": False' in source
    assert '"parameter_tuning_performed": False' in source
    assert '"model_upgrade_performed": False' in source
    assert '"turn_r2_implemented": False' in source
    assert "while True" not in source
    assert "sleep(" not in source
