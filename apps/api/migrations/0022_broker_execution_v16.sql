CREATE TABLE IF NOT EXISTS broker_execution_run (
    id uuid PRIMARY KEY,
    base_nav_run_id uuid NOT NULL REFERENCES portfolio_nav_run(id),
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
    initial_capital_cny numeric(24, 2) NOT NULL
        CHECK (initial_capital_cny = 10000000),
    target_size integer NOT NULL CHECK (target_size = 100),
    board_lot_size integer NOT NULL CHECK (board_lot_size = 100),
    commission_rate numeric(12, 8) NOT NULL
        CHECK (commission_rate = 0.00025),
    minimum_commission_cny numeric(12, 2) NOT NULL
        CHECK (minimum_commission_cny = 5),
    slippage_bps numeric(10, 4) NOT NULL CHECK (slippage_bps = 5),
    max_participation_rate numeric(12, 8) NOT NULL
        CHECK (max_participation_rate = 0.05),
    daily_row_count bigint NOT NULL DEFAULT 0,
    position_row_count bigint NOT NULL DEFAULT 0,
    source_audit_row_count bigint NOT NULL DEFAULT 0,
    executed_order_count bigint NOT NULL DEFAULT 0,
    blocked_source_count bigint NOT NULL DEFAULT 0,
    source_skip_count bigint NOT NULL DEFAULT 0,
    board_lot_rejection_count bigint NOT NULL DEFAULT 0,
    capacity_limited_buy_count bigint NOT NULL DEFAULT 0,
    cash_limited_buy_count bigint NOT NULL DEFAULT 0,
    capacity_rejection_count bigint NOT NULL DEFAULT 0,
    cash_rejection_count bigint NOT NULL DEFAULT 0,
    path_skip_count bigint NOT NULL DEFAULT 0,
    corporate_action_count bigint NOT NULL DEFAULT 0,
    missing_market_data_count bigint NOT NULL DEFAULT 0,
    negative_cash_day_count bigint NOT NULL DEFAULT 0,
    lot_violation_count bigint NOT NULL DEFAULT 0,
    participation_violation_count bigint NOT NULL DEFAULT 0,
    stamp_duty_violation_count bigint NOT NULL DEFAULT 0,
    accounting_identity_break_count bigint NOT NULL DEFAULT 0,
    terminal_unresolved_day_count bigint NOT NULL DEFAULT 0,
    governed_nav_complete boolean,
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS broker_execution_run_started_idx
    ON broker_execution_run(started_at DESC);

CREATE TABLE IF NOT EXISTS broker_execution_daily (
    run_id uuid NOT NULL REFERENCES broker_execution_run(id),
    trade_date date NOT NULL,
    opening_cash numeric(24, 2) NOT NULL,
    dividend_cash_received numeric(24, 2) NOT NULL,
    buy_gross_amount numeric(24, 2) NOT NULL,
    sell_gross_amount numeric(24, 2) NOT NULL,
    commission_amount numeric(24, 2) NOT NULL,
    stamp_duty_amount numeric(24, 2) NOT NULL,
    slippage_cost numeric(24, 2) NOT NULL,
    closing_cash numeric(24, 2) NOT NULL,
    cash_dividend_receivable numeric(24, 2) NOT NULL,
    share_receivable_value numeric(24, 2) NOT NULL,
    observable_position_value numeric(24, 2) NOT NULL,
    stress_position_value numeric(24, 2) NOT NULL,
    observable_nav numeric(24, 2) NOT NULL,
    zero_recovery_stress_nav numeric(24, 2) NOT NULL,
    governed_nav numeric(24, 2),
    observable_daily_return numeric(30, 12),
    stress_daily_return numeric(30, 12),
    governed_daily_return numeric(30, 12),
    position_count integer NOT NULL CHECK (position_count >= 0),
    stale_mark_count integer NOT NULL CHECK (stale_mark_count >= 0),
    terminal_unresolved_count integer NOT NULL
        CHECK (terminal_unresolved_count >= 0),
    pending_cash_event_count integer NOT NULL
        CHECK (pending_cash_event_count >= 0),
    pending_share_event_count integer NOT NULL
        CHECK (pending_share_event_count >= 0),
    executed_order_count integer NOT NULL CHECK (executed_order_count >= 0),
    rejected_order_count integer NOT NULL CHECK (rejected_order_count >= 0),
    valuation_status text NOT NULL CHECK (
        valuation_status IN ('complete', 'stale_mark', 'terminal_unresolved')
    ),
    observable_identity_residual numeric(24, 2) NOT NULL,
    stress_identity_residual numeric(24, 2) NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date)
);

CREATE TABLE IF NOT EXISTS broker_execution_position_daily (
    run_id uuid NOT NULL REFERENCES broker_execution_run(id),
    trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    share_quantity numeric(24, 0) NOT NULL CHECK (share_quantity >= 0),
    pending_share_quantity numeric(24, 0) NOT NULL
        CHECK (pending_share_quantity >= 0),
    mark_status text NOT NULL CHECK (
        mark_status IN ('observed', 'stale_carried', 'terminal_unresolved')
    ),
    last_observed_trade_date date NOT NULL,
    raw_close_used numeric(20, 6) NOT NULL CHECK (raw_close_used > 0),
    observable_market_value numeric(24, 2) NOT NULL,
    stress_market_value numeric(24, 2) NOT NULL,
    observable_weight numeric(30, 12),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, ts_code),
    FOREIGN KEY (run_id, trade_date)
        REFERENCES broker_execution_daily(run_id, trade_date)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE IF NOT EXISTS broker_execution_order_audit (
    run_id uuid NOT NULL REFERENCES broker_execution_run(id),
    trade_date date NOT NULL,
    ledger_sequence integer NOT NULL CHECK (ledger_sequence >= 1),
    source_type text NOT NULL,
    source_ledger_status text NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    requested_share_quantity numeric(24, 0),
    executed_share_quantity numeric(24, 0),
    raw_open numeric(20, 6),
    execution_price numeric(20, 6),
    daily_amount_cny numeric(24, 4),
    gross_amount numeric(24, 2) NOT NULL DEFAULT 0,
    participation_rate numeric(30, 12),
    commission_amount numeric(24, 2) NOT NULL DEFAULT 0,
    stamp_duty_rate numeric(12, 8) NOT NULL DEFAULT 0,
    stamp_duty_amount numeric(24, 2) NOT NULL DEFAULT 0,
    slippage_cost numeric(24, 2) NOT NULL DEFAULT 0,
    cash_delta numeric(24, 2) NOT NULL DEFAULT 0,
    execution_status text NOT NULL CHECK (
        execution_status IN (
            'executed',
            'executed_capacity_limited',
            'executed_cash_limited',
            'blocked_source_order',
            'source_skip',
            'rejected_board_lot',
            'rejected_capacity_all_or_none',
            'rejected_cash',
            'skipped_no_position',
            'skipped_existing_position',
            'data_incomplete'
        )
    ),
    audit_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, ledger_sequence)
);

CREATE INDEX IF NOT EXISTS broker_execution_order_lookup_idx
    ON broker_execution_order_audit(
        run_id, trade_date DESC, execution_status, ledger_sequence
    );

CREATE TABLE IF NOT EXISTS broker_execution_corporate_action (
    run_id uuid NOT NULL REFERENCES broker_execution_run(id),
    event_key char(64) NOT NULL REFERENCES dividend_event(event_key),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    ex_date date NOT NULL,
    cash_settlement_date date,
    share_settlement_date date,
    entitled_share_quantity numeric(24, 0) NOT NULL,
    cash_dividend_per_share numeric(20, 10) NOT NULL DEFAULT 0,
    cash_receivable_amount numeric(24, 2) NOT NULL DEFAULT 0,
    stock_distribution_rate numeric(20, 10) NOT NULL DEFAULT 0,
    pending_share_quantity numeric(24, 0) NOT NULL DEFAULT 0,
    discarded_fractional_share numeric(24, 10) NOT NULL DEFAULT 0,
    accounting_status text NOT NULL CHECK (
        accounting_status IN (
            'receivable_recorded',
            'settled_same_day',
            'no_economic_distribution',
            'data_incomplete'
        )
    ),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, event_key, ts_code, acquired_trade_date)
);

CREATE INDEX IF NOT EXISTS broker_execution_action_lookup_idx
    ON broker_execution_corporate_action(
        run_id, ex_date DESC, ts_code
    );
