from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.migrations import migration_directory
from app.schemas import (
    BrokerExecutionRequest,
    DailyBackfillRequest,
    DividendBackfillRequest,
    ExecutablePortfolioRequest,
    LinearModelRequest,
    PortfolioNavRequest,
    ReferenceBackfillRequest,
    RiskMonitorRequest,
    ScoreStabilityRequest,
    TerminalPositionRequest,
    TradeabilityCalculationRequest,
    TurnoverControlRequest,
)
from app.tradeability_rules import evaluate_order


def test_daily_backfill_request_rejects_future_end_date() -> None:
    with pytest.raises(ValidationError):
        DailyBackfillRequest(
            start_date=date.today(),
            end_date=date.today() + timedelta(days=1),
        )


def test_daily_backfill_request_limits_trade_day_segment() -> None:
    request = DailyBackfillRequest(max_trade_days=250)
    assert request.max_trade_days == 250

    with pytest.raises(ValidationError):
        DailyBackfillRequest(max_trade_days=251)


def test_sprint_1b_migration_contains_history_alias_and_checkpoint_tables() -> None:
    migration = (migration_directory() / "0002_sprint1b_history_and_resume.sql").read_text("utf-8")

    assert "security_master_history" in migration
    assert "security_code_alias" in migration
    assert "sync_checkpoint" in migration


def test_cmport_alias_boundary_is_backed_by_issuer_disclosure() -> None:
    migration = (
        migration_directory() / "0048_cmport_alias_authoritative_boundary.sql"
    ).read_text("utf-8")

    assert "000022.SZ" in migration
    assert "001872.SZ" in migration
    assert "2018-12-25" in migration
    assert "2018-12-26/1205690369.PDF" in migration
    assert "Expected exactly one" in migration


def test_daily_ingest_resolves_source_backed_security_aliases() -> None:
    repository = (
        migration_directory().parent / "app" / "data_repository.py"
    ).read_text("utf-8")
    sync = (migration_directory().parent / "app" / "data_sync.py").read_text("utf-8")

    assert "def security_code_aliases" in repository
    assert "valid_from is null or valid_from <= %s" in repository
    assert "valid_to is null or valid_to >= %s" in repository
    assert "repository.security_code_aliases" in sync
    assert "recovered_issue_keys" in sync
    assert "repository.resolve_quality_issues" in sync


def test_security_master_search_prioritizes_exact_code_and_name() -> None:
    repository = (
        migration_directory().parent / "app" / "data_repository.py"
    ).read_text("utf-8")
    search = repository[
        repository.index("def list_securities(") : repository.index("def daily_series(")
    ]

    assert "or symbol ilike %s" in search
    assert "lower(s.ts_code) = lower(%s)" in search
    assert "lower(s.symbol) = lower(%s)" in search
    assert "lower(s.name) = lower(%s)" in search
    assert "s.ts_code ilike %s or s.symbol ilike %s" in search


def test_foundation_sync_keeps_daily_bar_and_daily_basic_on_same_date() -> None:
    sync = (migration_directory().parent / "app" / "data_sync.py").read_text(
        "utf-8"
    )

    foundation_start = sync.index("def run_job(")
    backfill_start = sync.index("def run_daily_backfill(")
    foundation = sync[foundation_start:backfill_start]
    assert 'dataset="daily_bar"' in foundation
    assert 'dataset="daily_basic"' in foundation
    assert "tushare.fetch_daily_basic_metrics" in foundation
    assert "router.fetch" in foundation
    assert "self._route_daily_bar" in foundation
    assert '"synchronized_with_daily_bar": True' in foundation
    for dataset in (
        "adjustment_factor",
        "trading_halt",
        "price_limit",
        "st_status",
    ):
        assert f'dataset="{dataset}"' in foundation
    assert "ResearchFreshnessService" in foundation
    assert "prepare_advancement" in foundation
    assert '"automatic_research_input": True' in foundation


def test_corporate_action_requests_are_segment_bounded() -> None:
    reference = ReferenceBackfillRequest(max_trade_days=250)
    dividend = DividendBackfillRequest(max_securities=500)

    assert reference.datasets == [
        "adjustment_factor",
        "trading_halt",
        "daily_basic",
        "price_limit",
        "st_status",
    ]
    assert dividend.max_securities == 500
    with pytest.raises(ValidationError):
        ReferenceBackfillRequest(max_trade_days=251)
    with pytest.raises(ValidationError):
        DividendBackfillRequest(max_securities=501)


def test_corporate_action_migration_contains_point_in_time_tables() -> None:
    migration = (
        migration_directory() / "0004_corporate_actions_and_adjustments.sql"
    ).read_text("utf-8")

    assert "adjustment_factor" in migration
    assert "dividend_event" in migration
    assert "known_at date NOT NULL" in migration
    assert "trading_halt_event" in migration
    fallback_migration = (
        migration_directory() / "0005_dividend_announcement_fallback.sql"
    ).read_text("utf-8")
    assert "ALTER COLUMN ann_date DROP NOT NULL" in fallback_migration


def test_factor_migration_declares_lineage_and_signal_availability() -> None:
    migration = (
        migration_directory() / "0007_daily_metrics_and_base_factors.sql"
    ).read_text("utf-8")

    assert "daily_basic_metric" in migration
    assert "daily_factor_snapshot" in migration
    assert "signal_available_date" in migration
    assert "daily_batch_id" in migration
    assert "adjustment_batch_id" in migration
    assert "basic_batch_id" in migration
    service = (
        migration_directory().parent / "app" / "factor_service.py"
    ).read_text("utf-8")
    assert "lead(cal_date)" in service
    assert "lag(hfq_close, 20)" in service
    assert "stddev_samp(return_1d)" in service
    assert "has_positive_volume and not is_suspended" in service
    assert "factor_dataset_summary" in service
    assert "clock_timestamp()" in service

    summary_migration = (
        migration_directory() / "0008_factor_dataset_summary.sql"
    ).read_text("utf-8")
    assert "factor_dataset_summary" in summary_migration
    assert "input_mismatch_count" in summary_migration
    assert "calculation_run_id" in summary_migration


def test_factor_research_migration_and_service_enforce_time_boundaries() -> None:
    migration = (
        migration_directory() / "0009_factor_research_evaluation.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "factor_research_service.py"
    ).read_text("utf-8")

    assert "daily_factor_processed" in migration
    assert "daily_forward_return_label" in migration
    assert "factor_daily_evaluation" in migration
    assert "evaluation_available_date" in migration
    assert "label_20_available_date" in migration
    assert "percentile_cont(0.5)" in service
    assert "regr_slope" in service
    assert "entry_hfq_open" in service
    assert "ntile(5)" in service
    assert "corr(factor_rank, return_rank)" in service


def test_linear_model_uses_train_only_direction_and_governed_splits() -> None:
    migration = (
        migration_directory() / "0011_linear_factor_model.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "linear_model_service.py"
    ).read_text("utf-8")

    assert "linear_factor_model_run" in migration
    assert "linear_factor_model_weight" in migration
    assert "daily_linear_factor_score" in migration
    assert "linear_factor_model_rebalance_evaluation" in migration
    constituent_migration = (
        migration_directory()
        / "0012_linear_model_rebalance_constituent.sql"
    ).read_text("utf-8")
    assert "linear_factor_model_rebalance_constituent" in constituent_migration
    assert "train_half_direction_inconsistent" in service
    assert "equal_signed_train_rank_ic" in service
    assert "validation_used_for_weight_fit', false" in service
    assert "test_used_for_weight_fit', false" in service
    assert "signal_bar.amount >= %s" in service
    assert "one_way_turnover" in service
    assert "round_trip_cost_bps" in service


def test_linear_model_request_rejects_overlapping_time_splits() -> None:
    with pytest.raises(ValidationError):
        LinearModelRequest(
            validation_start=date(2019, 1, 1),
        )


def test_turnover_control_is_frozen_and_shadow_only() -> None:
    migration = (
        migration_directory() / "0013_turnover_control_model.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "turnover_control_service.py"
    ).read_text("utf-8")

    assert "turnover_control_model_run" in migration
    assert "turnover_control_rebalance_constituent" in migration
    assert "turnover_control_period_metric" in migration
    assert "retain_to_rank_then_fill" in service
    assert "'parameter_search', false" in service
    assert "'historical_interval_previously_observed', true" in service
    assert "'production_release_allowed', false" in service
    assert "forward_return_10" in service
    assert "buffered_turnover" in service


def test_turnover_control_request_rejects_invalid_retention_rank() -> None:
    with pytest.raises(ValidationError):
        TurnoverControlRequest(target_size=100, retention_rank=99)


def test_score_stability_is_frozen_auditable_and_shadow_only() -> None:
    migration = (
        migration_directory() / "0014_score_stability_model.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "score_stability_service.py"
    ).read_text("utf-8")

    assert "score_stability_model_run" in migration
    assert "score_stability_rebalance_constituent" in migration
    assert "score_stability_rebalance_evaluation" in migration
    assert "score_stability_period_metric" in migration
    assert "trailing_five_trade_day_mean" in service
    assert "maximum_twenty_replacements" in service
    assert "'parameter_search', false" in service
    assert "'historical_interval_previously_observed', true" in service
    assert "'production_release_allowed', false" in service
    assert "forward_return_10" in service
    assert "cap_breaches" in service
    assert "pg_try_advisory_lock" in service
    assert "stage='interrupted'" in service
    assert "set statement_timeout = '60s'" in service
    query_index = (
        migration_directory() / "0015_score_stability_query_index.sql"
    ).read_text("utf-8")
    assert "daily_linear_factor_score_run_date_security_idx" in query_index
    assert "calculation_run_id" in query_index
    assert "INCLUDE (model_score)" in query_index


def test_score_stability_request_rejects_excess_replacements() -> None:
    with pytest.raises(ValidationError):
        ScoreStabilityRequest(target_size=100, max_replacements=101)


def test_tradeability_engine_is_point_in_time_and_conservative() -> None:
    migration = (
        migration_directory() / "0016_point_in_time_tradeability.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "tradeability_service.py"
    ).read_text("utf-8")
    sync = (migration_directory().parent / "app" / "data_sync.py").read_text("utf-8")

    for table in (
        "daily_price_limit",
        "daily_st_status",
        "tradeability_calculation_run",
        "daily_tradeability_snapshot",
    ):
        assert table in migration
    assert "'unknown_is_not_false', true" in service
    assert "'current_name_backfill_forbidden', true" in service
    assert "'t_plus_one_requires_position_lot_state', true" in service
    assert "st_status_known" in service
    assert "price_limit_known" in service
    assert "buy_blocked_open_up_limit" in service
    assert "sell_blocked_open_down_limit" in service
    assert "trade_date >= date(2016, 1, 1)" in sync
    assert "consecutive_failed_dates >= 3" in sync
    assert '"circuit_breaker_triggered"' in sync


def test_tradeability_request_rejects_pre_2016_st_claim() -> None:
    with pytest.raises(ValidationError):
        TradeabilityCalculationRequest(
            requested_start=date(2015, 12, 31),
            requested_end=date(2016, 2, 1),
        )


def test_t_plus_one_is_evaluated_from_position_acquired_date() -> None:
    snapshot = {
        "can_buy_at_open": True,
        "can_sell_at_open": True,
        "restriction_reasons": [],
    }
    same_day_allowed, same_day_reasons = evaluate_order(
        snapshot,
        side="SELL",
        trade_date=date(2024, 5, 30),
        acquired_trade_date=date(2024, 5, 30),
    )
    next_day_allowed, next_day_reasons = evaluate_order(
        snapshot,
        side="SELL",
        trade_date=date(2024, 5, 31),
        acquired_trade_date=date(2024, 5, 30),
    )

    assert same_day_allowed is False
    assert same_day_reasons == ["t_plus_one_sell_blocked"]
    assert next_day_allowed is True
    assert next_day_reasons == []


def test_dev_service_manager_detaches_and_reclaims_processes() -> None:
    repo_root = migration_directory().parents[2]
    manager = (repo_root / "tools" / "service_manager.py").read_text("utf-8")
    wrapper = (repo_root / "tools" / "managed_process_wrapper.py").read_text(
        "utf-8"
    )
    watchdog = (repo_root / "tools" / "web_watchdog.py").read_text("utf-8")
    harness = (repo_root / "tools" / "harness.ps1").read_text("utf-8")

    assert "DETACHED_PROCESS" in manager
    assert "CREATE_NEW_PROCESS_GROUP" in manager
    assert "CREATE_NO_WINDOW" in manager
    assert "stdin=stdin" in manager
    assert "stdout=stdout" in manager
    assert "stderr=stderr" in manager
    assert "creation_filetime" in manager
    assert "health check timed out" in manager
    assert "terminate_managed(service, metadata)" in manager
    assert "JIUZHANG_TUSHARE_ENDPOINT" in manager
    assert "JIUZHANG_OUTBOUND_PROXY" in manager
    assert "available_loopback_proxy" in manager
    assert "data_service_environment(args.tushare_endpoint)" in manager
    assert "report_worker_external_http_readiness" not in manager
    assert '"--sources-only"' not in manager
    assert "no managed service was started" not in manager
    assert "env=os.environ | (environment or {})" in manager
    assert "managed_process_wrapper.py" in manager
    assert "web_watchdog.py" in manager
    assert "web.last-exit.json" in manager
    assert '"last_health_at_utc"' in manager
    assert 'reason = read_stop_reason(args.stop_request) or "process_exited"' in wrapper
    assert '"exit_code": exit_code' in wrapper
    assert "for check_count in range(1, args.max_checks + 1)" in watchdog
    assert '"bounded_restart_limit_reached"' in watchdog
    assert '"--restart-window-seconds"' in watchdog
    assert "time.monotonic() - item <= args.restart_window_seconds" in watchdog
    assert '"--max-restarts"' in manager
    assert '"2"' in manager
    assert "Test-ManagedWebRunning" in harness
    assert 'Invoke-WebServiceControl -Action "Stop"' in harness
    assert 'Invoke-WebServiceControl -Action "Start"' in harness
    assert '"dev-start"' in harness
    assert '"dev-stop"' in harness
    assert '"dev-status"' in harness


def test_start2026_launcher_is_utf8_and_covers_all_managed_services() -> None:
    repo_root = migration_directory().parents[2]
    launcher = (repo_root / "start2026.cmd").read_text("utf-8")
    console = (repo_root / "tools" / "start2026.ps1").read_text("utf-8")

    assert "chcp 65001" in launcher
    assert "DisableDelayedExpansion" in launcher
    assert "%~dp0tools\\start2026.ps1" in launcher
    assert "START2026_EXIT_CODE" in launcher
    assert '$ServiceNames = @("api", "worker", "web")' in console
    assert '$AuxiliaryServiceNames = @("web-watchdog")' in console
    assert "Get-WorkerHealth" in console
    assert "Get-WebWatchdogHealth" in console
    assert '"doctor"' in console
    assert '"check"' in console
    assert '"open"' in console
    assert "return @($results | Where-Object { -not $_.Healthy }).Count -eq 0" in console
    assert 'throw "至少一个受管服务不健康"' in console
    assert "Invoke-HarnessTask -Task \"check\"" in console


def test_frontend_partial_evidence_payloads_degrade_to_empty_states() -> None:
    repo_root = migration_directory().parents[2]
    drawer = (
        repo_root / "apps" / "web" / "app" / "components" / "SecurityResearchDrawer.tsx"
    ).read_text("utf-8")
    automation = (
        repo_root / "apps" / "web" / "app" / "components" / "AutomationSettings.tsx"
    ).read_text("utf-8")

    assert "context?.margin?.length" in drawer
    assert "context?.verified_events?.length" in drawer
    assert "context?.repurchase?.slice" in drawer
    assert "control?.phase2_readiness?.items?.map" in automation
    assert "control?.summary?.running_jobs" in automation
    assert "control?.recent_runs?.map" in automation


def test_tushare_forwarder_is_loopback_only_and_fixed_target() -> None:
    repo_root = migration_directory().parents[2]
    forwarder = (repo_root / "tools" / "fixed_tcp_forwarder.py").read_text("utf-8")

    assert '("127.0.0.1", args.listen_port)' in forwarder
    assert 'args.target_host != "api.tushare.pro"' in forwarder
    assert "args.target_port != 80" in forwarder
    assert "print(" not in forwarder
    assert "logging" not in forwarder


def test_reference_backfill_runner_is_bounded_and_fail_closed() -> None:
    repo_root = migration_directory().parents[2]
    runner = (repo_root / "tools" / "reference-backfill-runner.ps1").read_text(
        "utf-8"
    )

    assert "MaxSegments" in runner
    assert "JobTimeoutSeconds" in runner
    assert "circuit_breaker_triggered" in runner
    assert 'job.status -ne "succeeded"' in runner


def test_tradeability_snapshot_build_is_chunked_and_observable() -> None:
    repo_root = migration_directory().parents[2]
    service = (
        repo_root / "apps" / "api" / "app" / "tradeability_service.py"
    ).read_text("utf-8")

    assert "chunk_size = 50" in service
    assert "building_daily_snapshots:" in service
    assert "completed_days" in service
    assert "jz-tradeability-v1.2.1" in service
    assert "listed_universe" in service
    assert "daily_bar_missing" in service
    assert "pending_dates" in service


def test_executable_portfolio_is_point_in_time_and_fail_closed() -> None:
    repo_root = migration_directory().parents[2]
    migration = (
        repo_root
        / "apps"
        / "api"
        / "migrations"
        / "0018_executable_portfolio_v13.sql"
    ).read_text("utf-8")
    service = (
        repo_root
        / "apps"
        / "api"
        / "app"
        / "executable_portfolio_service.py"
    ).read_text("utf-8")

    for table in (
        "executable_portfolio_model_run",
        "executable_portfolio_rebalance_evaluation",
        "executable_portfolio_constituent",
        "executable_portfolio_order_audit",
        "executable_portfolio_period_metric",
    ):
        assert table in migration
    assert "next_open_directional_check" in service
    assert "carry_position_until_sellable" in service
    assert "skip_and_advance_candidate" in service
    assert "t_plus_one_from_acquired_trade_date" in service
    assert "unknown_snapshot_rule" in service
    assert "'parameter_search', false" in service
    assert "'production_release_allowed', false" in service
    assert "evaluate_order(" in service
    assert "set statement_timeout = '60s'" in service


def test_executable_portfolio_request_rejects_excess_active_replacements() -> None:
    with pytest.raises(ValidationError):
        ExecutablePortfolioRequest(
            target_size=100,
            max_active_replacements=101,
        )


def test_terminal_position_resolution_is_frozen_and_auditable() -> None:
    repo_root = migration_directory().parents[2]
    migration = (
        repo_root
        / "apps"
        / "api"
        / "migrations"
        / "0020_terminal_position_resolution_v14.sql"
    ).read_text("utf-8")
    service = (
        repo_root
        / "apps"
        / "api"
        / "app"
        / "terminal_position_service.py"
    ).read_text("utf-8")

    for table in (
        "terminal_position_resolution_run",
        "terminal_position_episode",
        "terminal_position_daily_retry",
    ):
        assert table in migration
    assert "jz-terminal-position-v1.4.0" in service
    assert "'standing_sell_retry', 'every_open_trade_day'" in service
    assert "'model_parameter_change', false" in service
    assert "'lightgbm_upgrade', false" in service
    assert "evaluate_order(" in service
    assert "mark_end = resolution_date or retry_end" in service
    assert "set statement_timeout = '60s'" in service


def test_terminal_position_request_rejects_non_frozen_recovery_assumption() -> None:
    with pytest.raises(ValidationError):
        TerminalPositionRequest(zero_recovery_return="-0.5")


def test_daily_portfolio_nav_is_unitized_frozen_and_auditable() -> None:
    repo_root = migration_directory().parents[2]
    migration = (
        repo_root
        / "apps"
        / "api"
        / "migrations"
        / "0021_daily_portfolio_nav_v15.sql"
    ).read_text("utf-8")
    service = (
        repo_root
        / "apps"
        / "api"
        / "app"
        / "portfolio_nav_service.py"
    ).read_text("utf-8")

    for table in (
        "portfolio_nav_run",
        "portfolio_nav_daily",
        "portfolio_nav_position_daily",
        "portfolio_nav_trade_audit",
        "portfolio_nav_corporate_action_audit",
    ):
        assert table in migration
    assert "jz-daily-portfolio-nav-v1.5.0" in service
    assert "'model_parameter_change', false" in service
    assert "'lightgbm_upgrade', false" in service
    assert "'fractional_economic_units', true" in service
    assert "'broker_lot_claim_forbidden', true" in service
    assert "embedded_in_hfq_no_cash_posting" in service
    assert "governed_nav = None if terminal_marks else observable_nav" in service
    assert "set statement_timeout = '60s'" in service
    assert "Decimal" in service


def test_daily_portfolio_nav_request_rejects_unregistered_assumptions() -> None:
    with pytest.raises(ValidationError):
        PortfolioNavRequest(initial_unit_nav="10000000")
    with pytest.raises(ValidationError):
        PortfolioNavRequest(side_cost_bps="20")


def test_broker_execution_is_frozen_account_level_and_auditable() -> None:
    repo_root = migration_directory().parents[2]
    migration = (
        repo_root
        / "apps"
        / "api"
        / "migrations"
        / "0022_broker_execution_v16.sql"
    ).read_text("utf-8")
    service = (
        repo_root
        / "apps"
        / "api"
        / "app"
        / "broker_execution_service.py"
    ).read_text("utf-8")

    for table in (
        "broker_execution_run",
        "broker_execution_daily",
        "broker_execution_position_daily",
        "broker_execution_order_audit",
        "broker_execution_corporate_action",
    ):
        assert table in migration
    assert "jz-broker-execution-v1.6.0" in service
    assert "'model_parameter_change', false" in service
    assert "'lightgbm_upgrade', false" in service
    assert "'broker_statement_claim_forbidden', true" in service
    assert "'simulation_only', true" in service
    assert "'automatic_signal_generation', true" in service
    assert "'automatic_simulated_execution', true" in service
    assert "'automatic_performance_attribution', true" in service
    assert "'broker_adapter_enabled', false" in service
    assert "'broker_order_submission_enabled', false" in service
    assert "STAMP_CHANGE_DATE = date(2023, 8, 28)" in service
    assert "set statement_timeout = '60s'" in service
    assert "Decimal" in service


def test_broker_execution_request_rejects_unregistered_assumptions() -> None:
    with pytest.raises(ValidationError):
        BrokerExecutionRequest(initial_capital_cny="20000000")
    with pytest.raises(ValidationError):
        BrokerExecutionRequest(slippage_bps="10")
    with pytest.raises(ValidationError):
        BrokerExecutionRequest(max_participation_rate="0.10")


def test_risk_monitor_is_frozen_point_in_time_and_auditable() -> None:
    repo_root = migration_directory().parents[2]
    migration = (
        repo_root
        / "apps"
        / "api"
        / "migrations"
        / "0023_forward_risk_monitor_v17.sql"
    ).read_text("utf-8")
    service = (
        repo_root
        / "apps"
        / "api"
        / "app"
        / "risk_monitor_service.py"
    ).read_text("utf-8")
    successor_migration = (
        repo_root
        / "apps"
        / "api"
        / "migrations"
        / "0117_terminal_security_successor_evidence.sql"
    ).read_text("utf-8")
    repository = (
        repo_root / "apps" / "api" / "app" / "data_repository.py"
    ).read_text("utf-8")

    for table in (
        "risk_monitor_run",
        "risk_monitor_daily",
        "risk_monitor_alert",
    ):
        assert table in migration
    assert "jz-forward-risk-monitor-v1.7.0" in service
    assert "'model_parameter_change', false" in service
    assert "'lightgbm_upgrade', false" in service
    assert "'historical_relabel_as_forward_forbidden', true" in service
    assert "'industry_attribution_enabled', false" in service
    assert "'official_benchmark_enabled', false" in service
    assert "set statement_timeout = '60s'" in service
    assert "Decimal" in service
    assert "terminal_security_successor_mapping" in successor_migration
    assert "'002505.SZ'" in successor_migration
    assert "'400256'" in successor_migration
    assert "automatic_valuation_allowed" in successor_migration
    assert "mapping_status = 'verified'" in successor_migration
    assert "price_evidence_status = 'available'" in successor_migration
    assert "risk_monitor_terminal_position_evidence" in repository
    assert "latest_zero_recovery_stress_nav" in repository
    assert "latest_governed_nav" in repository


def test_risk_monitor_request_rejects_unregistered_thresholds() -> None:
    with pytest.raises(ValidationError):
        RiskMonitorRequest(drawdown_threshold="-0.30")
    with pytest.raises(ValidationError):
        RiskMonitorRequest(factor_coverage_threshold="0.90")
    with pytest.raises(ValidationError):
        RiskMonitorRequest(beta_upper_threshold="1.50")
