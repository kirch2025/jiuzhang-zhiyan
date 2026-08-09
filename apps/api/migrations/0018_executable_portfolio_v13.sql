CREATE TABLE IF NOT EXISTS executable_portfolio_model_run (
    id uuid PRIMARY KEY,
    base_model_run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    base_score_stability_run_id uuid NOT NULL
        REFERENCES score_stability_model_run(id),
    tradeability_run_id uuid NOT NULL
        REFERENCES tradeability_calculation_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL
        CHECK (governance_status IN ('draft', 'shadow', 'rejected')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    smoothing_window_days integer NOT NULL CHECK (smoothing_window_days = 5),
    target_size integer NOT NULL CHECK (target_size >= 20),
    max_active_replacements integer NOT NULL CHECK (
        max_active_replacements >= 1
        AND max_active_replacements <= target_size
    ),
    rebalance_interval_days integer NOT NULL
        CHECK (rebalance_interval_days >= 1),
    holding_horizon_days integer NOT NULL CHECK (holding_horizon_days = 10),
    minimum_signal_amount_cny numeric(24, 4) NOT NULL,
    round_trip_cost_bps numeric(10, 4) NOT NULL
        CHECK (round_trip_cost_bps >= 0),
    rebalance_row_count bigint NOT NULL DEFAULT 0,
    constituent_row_count bigint NOT NULL DEFAULT 0,
    order_audit_row_count bigint NOT NULL DEFAULT 0,
    blocked_buy_row_count bigint NOT NULL DEFAULT 0,
    blocked_sell_row_count bigint NOT NULL DEFAULT 0,
    missing_snapshot_row_count bigint NOT NULL DEFAULT 0,
    illegal_execution_row_count bigint NOT NULL DEFAULT 0,
    unevaluable_rebalance_count bigint NOT NULL DEFAULT 0,
    shadow_gate_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS executable_portfolio_run_started_idx
    ON executable_portfolio_model_run(started_at DESC);

CREATE TABLE IF NOT EXISTS executable_portfolio_rebalance_evaluation (
    run_id uuid NOT NULL REFERENCES executable_portfolio_model_run(id),
    fold_year integer NOT NULL,
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    exit_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    selected_count integer NOT NULL CHECK (selected_count >= 0),
    retained_count integer NOT NULL CHECK (retained_count >= 0),
    requested_active_exit_count integer NOT NULL
        CHECK (requested_active_exit_count >= 0),
    forced_exit_count integer NOT NULL CHECK (forced_exit_count >= 0),
    executed_sell_count integer NOT NULL CHECK (executed_sell_count >= 0),
    blocked_sell_count integer NOT NULL CHECK (blocked_sell_count >= 0),
    executed_buy_count integer NOT NULL CHECK (executed_buy_count >= 0),
    blocked_buy_count integer NOT NULL CHECK (blocked_buy_count >= 0),
    missing_snapshot_count integer NOT NULL CHECK (missing_snapshot_count >= 0),
    missing_return_count integer NOT NULL CHECK (missing_return_count >= 0),
    one_way_turnover double precision NOT NULL CHECK (one_way_turnover >= 0),
    gross_return double precision,
    friction_cost double precision NOT NULL CHECK (friction_cost >= 0),
    net_return double precision,
    evaluable boolean NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal_trade_date)
);

CREATE INDEX IF NOT EXISTS executable_portfolio_rebalance_lookup_idx
    ON executable_portfolio_rebalance_evaluation(
        run_id, evaluation_available_date, signal_trade_date
    );

CREATE TABLE IF NOT EXISTS executable_portfolio_constituent (
    run_id uuid NOT NULL REFERENCES executable_portfolio_model_run(id),
    fold_year integer NOT NULL,
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    smoothed_rank integer,
    selection_reason text NOT NULL CHECK (
        selection_reason IN (
            'initial_buy',
            'retained',
            'active_replacement',
            'forced_replacement',
            'active_exit_blocked',
            'forced_exit_blocked'
        )
    ),
    acquired_trade_date date NOT NULL,
    signal_eligible boolean NOT NULL,
    can_buy_at_open boolean NOT NULL,
    can_sell_at_open boolean NOT NULL,
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    smoothed_score double precision,
    signal_amount_cny numeric(24, 4),
    exit_date date,
    evaluation_available_date date,
    forward_return_10 double precision,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal_trade_date, ts_code)
);

CREATE INDEX IF NOT EXISTS executable_portfolio_constituent_lookup_idx
    ON executable_portfolio_constituent(
        run_id, signal_trade_date DESC, smoothed_rank, ts_code
    );

CREATE TABLE IF NOT EXISTS executable_portfolio_order_audit (
    run_id uuid NOT NULL REFERENCES executable_portfolio_model_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    sequence_number integer NOT NULL CHECK (sequence_number >= 1),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    intent_reason text NOT NULL CHECK (
        intent_reason IN (
            'initial_entry',
            'active_replacement',
            'forced_exit',
            'active_exit',
            'forced_replacement'
        )
    ),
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

CREATE INDEX IF NOT EXISTS executable_portfolio_order_lookup_idx
    ON executable_portfolio_order_audit(
        run_id, signal_trade_date DESC, side, sequence_number
    );

CREATE TABLE IF NOT EXISTS executable_portfolio_period_metric (
    run_id uuid NOT NULL REFERENCES executable_portfolio_model_run(id),
    fold_label text NOT NULL,
    fold_start date NOT NULL,
    fold_end date NOT NULL,
    rebalance_count integer NOT NULL,
    evaluable_rebalance_count integer NOT NULL,
    average_selected_count double precision NOT NULL,
    average_one_way_turnover double precision NOT NULL,
    mean_gross_return double precision,
    mean_net_return double precision,
    cumulative_gross_return double precision,
    cumulative_net_return double precision,
    positive_net_return_ratio double precision,
    worst_net_return double precision,
    blocked_buy_count bigint NOT NULL,
    blocked_sell_count bigint NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, fold_label)
);
