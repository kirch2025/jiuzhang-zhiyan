CREATE TABLE IF NOT EXISTS portfolio_nav_run (
    id uuid PRIMARY KEY,
    base_executable_run_id uuid NOT NULL
        REFERENCES executable_portfolio_model_run(id),
    terminal_position_run_id uuid NOT NULL
        REFERENCES terminal_position_resolution_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL CHECK (
        governance_status IN ('draft', 'scenario_ready', 'incomplete')
    ),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    initial_unit_nav numeric(30, 12) NOT NULL
        CHECK (initial_unit_nav = 1),
    target_size integer NOT NULL CHECK (target_size >= 20),
    side_cost_bps numeric(10, 4) NOT NULL CHECK (side_cost_bps = 15),
    daily_row_count bigint NOT NULL DEFAULT 0,
    position_row_count bigint NOT NULL DEFAULT 0,
    trade_audit_row_count bigint NOT NULL DEFAULT 0,
    executed_trade_count bigint NOT NULL DEFAULT 0,
    blocked_order_count bigint NOT NULL DEFAULT 0,
    expected_duplicate_skip_count bigint NOT NULL DEFAULT 0,
    unexpected_skip_count bigint NOT NULL DEFAULT 0,
    corporate_action_audit_count bigint NOT NULL DEFAULT 0,
    stale_mark_day_count bigint NOT NULL DEFAULT 0,
    terminal_unresolved_day_count bigint NOT NULL DEFAULT 0,
    missing_execution_price_count bigint NOT NULL DEFAULT 0,
    negative_cash_day_count bigint NOT NULL DEFAULT 0,
    accounting_identity_break_count bigint NOT NULL DEFAULT 0,
    governed_nav_complete boolean,
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS portfolio_nav_run_started_idx
    ON portfolio_nav_run(started_at DESC);

CREATE TABLE IF NOT EXISTS portfolio_nav_daily (
    run_id uuid NOT NULL REFERENCES portfolio_nav_run(id),
    trade_date date NOT NULL,
    opening_cash numeric(38, 18) NOT NULL,
    buy_gross_notional numeric(38, 18) NOT NULL,
    sell_gross_notional numeric(38, 18) NOT NULL,
    transaction_cost numeric(38, 18) NOT NULL,
    closing_cash numeric(38, 18) NOT NULL,
    observable_position_value numeric(38, 18) NOT NULL,
    stress_position_value numeric(38, 18) NOT NULL,
    observable_nav numeric(38, 18) NOT NULL,
    zero_recovery_stress_nav numeric(38, 18) NOT NULL,
    governed_nav numeric(38, 18),
    observable_daily_return numeric(30, 12),
    stress_daily_return numeric(30, 12),
    governed_daily_return numeric(30, 12),
    position_count integer NOT NULL CHECK (position_count >= 0),
    observed_mark_count integer NOT NULL CHECK (observed_mark_count >= 0),
    stale_mark_count integer NOT NULL CHECK (stale_mark_count >= 0),
    terminal_unresolved_count integer NOT NULL
        CHECK (terminal_unresolved_count >= 0),
    executed_trade_count integer NOT NULL CHECK (executed_trade_count >= 0),
    blocked_order_count integer NOT NULL CHECK (blocked_order_count >= 0),
    skipped_trade_count integer NOT NULL CHECK (skipped_trade_count >= 0),
    corporate_action_event_count integer NOT NULL
        CHECK (corporate_action_event_count >= 0),
    valuation_status text NOT NULL CHECK (
        valuation_status IN ('complete', 'stale_mark', 'terminal_unresolved')
    ),
    observable_identity_residual numeric(38, 18) NOT NULL,
    stress_identity_residual numeric(38, 18) NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date)
);

CREATE INDEX IF NOT EXISTS portfolio_nav_daily_lookup_idx
    ON portfolio_nav_daily(run_id, trade_date DESC);

CREATE TABLE IF NOT EXISTS portfolio_nav_position_daily (
    run_id uuid NOT NULL REFERENCES portfolio_nav_run(id),
    trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    economic_units numeric(38, 18) NOT NULL CHECK (economic_units > 0),
    mark_status text NOT NULL CHECK (
        mark_status IN ('observed', 'stale_carried', 'terminal_unresolved')
    ),
    last_observed_trade_date date NOT NULL,
    hfq_close_used numeric(30, 10) NOT NULL CHECK (hfq_close_used > 0),
    observable_market_value numeric(38, 18) NOT NULL,
    stress_market_value numeric(38, 18) NOT NULL,
    observable_weight numeric(30, 12),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, ts_code),
    FOREIGN KEY (run_id, trade_date)
        REFERENCES portfolio_nav_daily(run_id, trade_date)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE INDEX IF NOT EXISTS portfolio_nav_position_lookup_idx
    ON portfolio_nav_position_daily(run_id, trade_date DESC, ts_code);

CREATE TABLE IF NOT EXISTS portfolio_nav_trade_audit (
    run_id uuid NOT NULL REFERENCES portfolio_nav_run(id),
    trade_date date NOT NULL,
    ledger_sequence integer NOT NULL CHECK (ledger_sequence >= 1),
    source_type text NOT NULL CHECK (
        source_type IN ('v13_order', 'v14_standing_exit')
    ),
    source_signal_trade_date date,
    source_sequence_number integer,
    source_acquired_trade_date date,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    source_executed boolean NOT NULL,
    ledger_status text NOT NULL CHECK (
        ledger_status IN (
            'executed',
            'executed_cash_limited',
            'blocked_source_order',
            'skipped_resolved_position',
            'skipped_no_position',
            'skipped_position_mismatch',
            'skipped_existing_position',
            'insufficient_cash',
            'data_incomplete'
        )
    ),
    economic_units numeric(38, 18),
    hfq_open numeric(30, 10),
    gross_notional numeric(38, 18) NOT NULL DEFAULT 0,
    transaction_cost numeric(38, 18) NOT NULL DEFAULT 0,
    cash_delta numeric(38, 18) NOT NULL DEFAULT 0,
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, ledger_sequence)
);

CREATE INDEX IF NOT EXISTS portfolio_nav_trade_lookup_idx
    ON portfolio_nav_trade_audit(
        run_id, trade_date DESC, source_type, ledger_sequence
    );

CREATE TABLE IF NOT EXISTS portfolio_nav_corporate_action_audit (
    run_id uuid NOT NULL REFERENCES portfolio_nav_run(id),
    event_key char(64) NOT NULL REFERENCES dividend_event(event_key),
    trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    end_date date NOT NULL,
    known_at date NOT NULL,
    ex_date date NOT NULL,
    cash_div numeric(30, 10),
    cash_div_tax numeric(30, 10),
    stock_distribution_rate numeric(30, 10),
    economic_units numeric(38, 18) NOT NULL,
    accounting_treatment text NOT NULL CHECK (
        accounting_treatment = 'embedded_in_hfq_no_cash_posting'
    ),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, event_key, ts_code, acquired_trade_date)
);

CREATE INDEX IF NOT EXISTS portfolio_nav_action_lookup_idx
    ON portfolio_nav_corporate_action_audit(
        run_id, trade_date DESC, ts_code
    );
