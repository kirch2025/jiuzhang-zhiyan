CREATE TABLE IF NOT EXISTS forward_shadow_run (
    id uuid PRIMARY KEY,
    advancement_run_id uuid NOT NULL REFERENCES forward_advancement_run(id),
    base_executable_run_id uuid NOT NULL
        REFERENCES executable_portfolio_model_run(id),
    tradeability_run_id uuid NOT NULL
        REFERENCES tradeability_calculation_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL CHECK (
        governance_status IN ('draft', 'shadow_ready', 'incomplete')
    ),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    boundary_date date NOT NULL,
    shadow_end date NOT NULL,
    signal_count integer NOT NULL DEFAULT 0,
    constituent_row_count bigint NOT NULL DEFAULT 0,
    order_row_count bigint NOT NULL DEFAULT 0,
    executed_buy_count bigint NOT NULL DEFAULT 0,
    executed_sell_count bigint NOT NULL DEFAULT 0,
    blocked_buy_count bigint NOT NULL DEFAULT 0,
    blocked_sell_count bigint NOT NULL DEFAULT 0,
    missing_snapshot_count bigint NOT NULL DEFAULT 0,
    illegal_execution_count bigint NOT NULL DEFAULT 0,
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS forward_shadow_run_started_idx
    ON forward_shadow_run(started_at DESC);

CREATE TABLE IF NOT EXISTS forward_shadow_rebalance (
    run_id uuid NOT NULL REFERENCES forward_shadow_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    selected_count integer NOT NULL CHECK (selected_count >= 0),
    retained_count integer NOT NULL CHECK (retained_count >= 0),
    requested_sell_count integer NOT NULL CHECK (requested_sell_count >= 0),
    executed_sell_count integer NOT NULL CHECK (executed_sell_count >= 0),
    blocked_sell_count integer NOT NULL CHECK (blocked_sell_count >= 0),
    executed_buy_count integer NOT NULL CHECK (executed_buy_count >= 0),
    blocked_buy_count integer NOT NULL CHECK (blocked_buy_count >= 0),
    missing_snapshot_count integer NOT NULL CHECK (missing_snapshot_count >= 0),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal_trade_date)
);

CREATE TABLE IF NOT EXISTS forward_shadow_constituent (
    run_id uuid NOT NULL REFERENCES forward_shadow_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    smoothed_rank integer,
    smoothed_score double precision,
    selection_reason text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal_trade_date, ts_code)
);

CREATE TABLE IF NOT EXISTS forward_shadow_order_audit (
    run_id uuid NOT NULL REFERENCES forward_shadow_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    sequence_number integer NOT NULL CHECK (sequence_number >= 1),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    intent_reason text NOT NULL,
    acquired_trade_date date,
    snapshot_found boolean NOT NULL,
    direction_allowed boolean NOT NULL,
    executed boolean NOT NULL,
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (
        run_id, signal_trade_date, sequence_number, ts_code, side
    )
);

CREATE INDEX IF NOT EXISTS forward_shadow_order_lookup_idx
    ON forward_shadow_order_audit(
        run_id, signal_trade_date, side, sequence_number
    );
