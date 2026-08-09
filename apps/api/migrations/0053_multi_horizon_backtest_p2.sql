CREATE TABLE IF NOT EXISTS backtest_strategy_version (
    id uuid PRIMARY KEY,
    strategy_code text NOT NULL,
    strategy_name text NOT NULL,
    version text NOT NULL,
    horizon_profile text NOT NULL CHECK (
        horizon_profile IN ('short', 'medium', 'long')
    ),
    lifecycle_status text NOT NULL CHECK (
        lifecycle_status IN ('draft', 'frozen', 'retired')
    ),
    configuration jsonb NOT NULL,
    configuration_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(strategy_code, version),
    CHECK (configuration ? 'holding_trade_days'),
    CHECK (configuration ? 'rebalance_trade_days'),
    CHECK (configuration ? 'target_size'),
    CHECK (configuration ? 'signal_available_rule'),
    CHECK (configuration ? 'execution_rule')
);

CREATE INDEX IF NOT EXISTS backtest_strategy_version_lookup_idx
    ON backtest_strategy_version(horizon_profile, lifecycle_status, created_at DESC);

CREATE TABLE IF NOT EXISTS backtest_run (
    id uuid PRIMARY KEY,
    strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    source_model_run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    tradeability_run_id uuid NOT NULL REFERENCES tradeability_calculation_run(id),
    engine_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('prepared', 'running', 'succeeded', 'failed')),
    governance_status text NOT NULL CHECK (
        governance_status IN ('draft', 'evidence_ready', 'rejected')
    ),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    benchmark_code text NOT NULL,
    benchmark_kind text NOT NULL CHECK (
        benchmark_kind IN ('official_index', 'internal_equal_weight_proxy')
    ),
    signal_row_count bigint NOT NULL DEFAULT 0,
    order_row_count bigint NOT NULL DEFAULT 0,
    position_row_count bigint NOT NULL DEFAULT 0,
    nav_row_count bigint NOT NULL DEFAULT 0,
    rejection_row_count bigint NOT NULL DEFAULT 0,
    point_in_time_violation_count bigint NOT NULL DEFAULT 0,
    accounting_identity_break_count bigint NOT NULL DEFAULT 0,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    configuration jsonb NOT NULL,
    error_summary text,
    started_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (evaluation_start <= evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_run_lookup_idx
    ON backtest_run(strategy_version_id, created_at DESC);

CREATE TABLE IF NOT EXISTS backtest_nav_daily (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    trade_date date NOT NULL,
    available_date date NOT NULL,
    unit_nav numeric(30, 12) NOT NULL CHECK (unit_nav > 0),
    benchmark_unit_nav numeric(30, 12),
    daily_return numeric(30, 12),
    benchmark_daily_return numeric(30, 12),
    active_return numeric(30, 12),
    drawdown numeric(30, 12) NOT NULL CHECK (drawdown <= 0),
    cash_weight numeric(30, 12) NOT NULL CHECK (
        cash_weight >= 0 AND cash_weight <= 1
    ),
    position_count integer NOT NULL CHECK (position_count >= 0),
    turnover numeric(30, 12) NOT NULL CHECK (turnover >= 0),
    transaction_cost_cny numeric(30, 4) NOT NULL CHECK (transaction_cost_cny >= 0),
    valuation_status text NOT NULL CHECK (
        valuation_status IN ('complete', 'stale_mark', 'incomplete')
    ),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, trade_date),
    CHECK (available_date >= trade_date)
);

CREATE TABLE IF NOT EXISTS backtest_order_audit (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    trade_date date NOT NULL,
    sequence_number integer NOT NULL CHECK (sequence_number >= 1),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    signal_trade_date date NOT NULL,
    acquired_trade_date date,
    requested_share_quantity numeric(24, 0),
    executed_share_quantity numeric(24, 0),
    execution_price numeric(20, 6),
    gross_amount_cny numeric(30, 4) NOT NULL DEFAULT 0,
    commission_cny numeric(30, 4) NOT NULL DEFAULT 0,
    stamp_duty_cny numeric(30, 4) NOT NULL DEFAULT 0,
    slippage_cny numeric(30, 4) NOT NULL DEFAULT 0,
    execution_status text NOT NULL CHECK (
        execution_status IN ('executed', 'blocked', 'rejected', 'data_incomplete')
    ),
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    known_at timestamptz NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, trade_date, sequence_number),
    CHECK (known_at::date >= signal_trade_date)
);

CREATE INDEX IF NOT EXISTS backtest_order_audit_security_idx
    ON backtest_order_audit(run_id, ts_code, trade_date DESC);

CREATE TABLE IF NOT EXISTS backtest_performance_metric (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    metric_scope text NOT NULL CHECK (
        metric_scope IN ('full', 'year', 'quarter', 'market_regime')
    ),
    scope_label text NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL,
    observation_days integer NOT NULL CHECK (observation_days >= 0),
    total_return numeric(30, 12),
    annualized_return numeric(30, 12),
    annualized_volatility numeric(30, 12),
    sharpe_ratio numeric(30, 12),
    maximum_drawdown numeric(30, 12),
    benchmark_return numeric(30, 12),
    active_return numeric(30, 12),
    tracking_error numeric(30, 12),
    information_ratio numeric(30, 12),
    positive_day_ratio numeric(30, 12),
    turnover numeric(30, 12),
    transaction_cost_cny numeric(30, 4),
    rejected_order_ratio numeric(30, 12),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, metric_scope, scope_label),
    CHECK (period_start <= period_end)
);

COMMENT ON TABLE backtest_strategy_version IS
    'Immutable governed strategy definitions. Editing creates a new version.';
COMMENT ON TABLE backtest_run IS
    'Generic P2 daily backtest run; it never authorizes broker execution.';
COMMENT ON TABLE backtest_nav_daily IS
    'Point-in-time daily valuation and benchmark evidence.';
COMMENT ON TABLE backtest_order_audit IS
    'Auditable simulated orders with T+1 and tradeability reasons.';
