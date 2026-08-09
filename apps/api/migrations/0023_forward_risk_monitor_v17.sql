CREATE TABLE IF NOT EXISTS risk_monitor_run (
    id uuid PRIMARY KEY,
    base_broker_run_id uuid NOT NULL REFERENCES broker_execution_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL CHECK (
        governance_status IN (
            'draft', 'baseline_ready', 'forward_monitoring', 'incomplete'
        )
    ),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    forward_boundary_date date NOT NULL,
    market_data_latest_date date,
    historical_baseline_day_count bigint NOT NULL DEFAULT 0,
    forward_observation_day_count bigint NOT NULL DEFAULT 0,
    forward_lineage_gap_day_count bigint NOT NULL DEFAULT 0,
    daily_row_count bigint NOT NULL DEFAULT 0,
    alert_row_count bigint NOT NULL DEFAULT 0,
    critical_alert_row_count bigint NOT NULL DEFAULT 0,
    warning_alert_row_count bigint NOT NULL DEFAULT 0,
    factor_coverage_pass_day_count bigint NOT NULL DEFAULT 0,
    attribution_identity_break_count bigint NOT NULL DEFAULT 0,
    point_in_time_violation_count bigint NOT NULL DEFAULT 0,
    industry_attribution_enabled boolean NOT NULL DEFAULT false
        CHECK (industry_attribution_enabled=false),
    official_benchmark_enabled boolean NOT NULL DEFAULT false
        CHECK (official_benchmark_enabled=false),
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS risk_monitor_run_started_idx
    ON risk_monitor_run(started_at DESC);

CREATE TABLE IF NOT EXISTS risk_monitor_daily (
    run_id uuid NOT NULL REFERENCES risk_monitor_run(id),
    trade_date date NOT NULL,
    available_date date NOT NULL,
    observation_regime text NOT NULL CHECK (
        observation_regime IN ('historical_baseline', 'forward_observation')
    ),
    observable_nav numeric(24, 2) NOT NULL,
    observable_return numeric(30, 12),
    universe_equal_weight_return numeric(30, 12),
    universe_sample_count integer NOT NULL CHECK (universe_sample_count >= 0),
    active_return numeric(30, 12),
    net_pnl numeric(24, 2),
    reference_market_pnl numeric(24, 2),
    active_timing_residual_pnl numeric(24, 2),
    dividend_pnl numeric(24, 2) NOT NULL,
    commission_drag numeric(24, 2) NOT NULL,
    stamp_duty_drag numeric(24, 2) NOT NULL,
    slippage_drag numeric(24, 2) NOT NULL,
    attribution_identity_residual numeric(24, 2) NOT NULL,
    volatility_20_annualized numeric(30, 12),
    volatility_60_annualized numeric(30, 12),
    tracking_error_60_annualized numeric(30, 12),
    beta_60 numeric(30, 12),
    drawdown numeric(30, 12) NOT NULL,
    one_way_turnover numeric(30, 12) NOT NULL,
    cash_weight numeric(30, 12) NOT NULL,
    maximum_security_weight numeric(30, 12) NOT NULL,
    top10_weight numeric(30, 12) NOT NULL,
    concentration_hhi numeric(30, 12) NOT NULL,
    factor_coverage_weight numeric(30, 12) NOT NULL,
    momentum_20_exposure numeric(30, 12),
    reversal_5_exposure numeric(30, 12),
    volatility_20_exposure numeric(30, 12),
    liquidity_20_exposure numeric(30, 12),
    size_log_mv_exposure numeric(30, 12),
    terminal_unresolved_count integer NOT NULL,
    alert_count integer NOT NULL DEFAULT 0,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date)
);

CREATE INDEX IF NOT EXISTS risk_monitor_daily_lookup_idx
    ON risk_monitor_daily(run_id, trade_date DESC);

CREATE TABLE IF NOT EXISTS risk_monitor_alert (
    run_id uuid NOT NULL REFERENCES risk_monitor_run(id),
    trade_date date NOT NULL,
    alert_code text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('warning', 'critical')),
    metric_name text NOT NULL,
    actual_value numeric(30, 12) NOT NULL,
    threshold_description text NOT NULL,
    observation_regime text NOT NULL CHECK (
        observation_regime IN ('historical_baseline', 'forward_observation')
    ),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, alert_code),
    FOREIGN KEY (run_id, trade_date)
        REFERENCES risk_monitor_daily(run_id, trade_date)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE INDEX IF NOT EXISTS risk_monitor_alert_lookup_idx
    ON risk_monitor_alert(run_id, trade_date DESC, severity, alert_code);
