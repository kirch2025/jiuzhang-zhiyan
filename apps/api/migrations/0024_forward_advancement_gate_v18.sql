CREATE TABLE IF NOT EXISTS forward_advancement_run (
    id uuid PRIMARY KEY,
    base_broker_run_id uuid NOT NULL REFERENCES broker_execution_run(id),
    base_executable_run_id uuid NOT NULL
        REFERENCES executable_portfolio_model_run(id),
    base_linear_model_run_id uuid NOT NULL
        REFERENCES linear_factor_model_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL CHECK (
        governance_status IN ('draft', 'input_ready', 'incomplete')
    ),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    forward_boundary_date date NOT NULL,
    requested_start date NOT NULL,
    requested_end date NOT NULL,
    actual_ready_end date,
    open_trade_day_count integer NOT NULL DEFAULT 0,
    ready_trade_day_count integer NOT NULL DEFAULT 0,
    blocked_trade_day_count integer NOT NULL DEFAULT 0,
    rebalance_signal_count integer NOT NULL DEFAULT 0,
    ready_rebalance_signal_count integer NOT NULL DEFAULT 0,
    order_generation_enabled boolean NOT NULL DEFAULT false
        CHECK (order_generation_enabled=false),
    account_advancement_enabled boolean NOT NULL DEFAULT false
        CHECK (account_advancement_enabled=false),
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS forward_advancement_run_started_idx
    ON forward_advancement_run(started_at DESC);

CREATE TABLE IF NOT EXISTS forward_advancement_daily_gate (
    run_id uuid NOT NULL REFERENCES forward_advancement_run(id),
    trade_date date NOT NULL,
    daily_bar_ready boolean NOT NULL,
    factor_ready boolean NOT NULL,
    frozen_score_ready boolean NOT NULL,
    price_limit_ready boolean NOT NULL,
    st_status_ready boolean NOT NULL,
    tradeability_ready boolean NOT NULL,
    full_input_ready boolean NOT NULL,
    is_rebalance_signal boolean NOT NULL,
    execution_trade_date date,
    signal_security_count integer NOT NULL DEFAULT 0
        CHECK (signal_security_count >= 0),
    blocking_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date)
);

CREATE INDEX IF NOT EXISTS forward_advancement_daily_lookup_idx
    ON forward_advancement_daily_gate(run_id, trade_date);
