CREATE TABLE IF NOT EXISTS turnover_control_model_run (
    id uuid PRIMARY KEY,
    base_model_run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL
        CHECK (governance_status IN ('draft', 'shadow', 'rejected')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    target_size integer NOT NULL CHECK (target_size >= 20),
    retention_rank integer NOT NULL CHECK (retention_rank >= target_size),
    rebalance_interval_days integer NOT NULL
        CHECK (rebalance_interval_days >= 1),
    holding_horizon_days integer NOT NULL CHECK (holding_horizon_days = 10),
    minimum_signal_amount_cny numeric(24, 4) NOT NULL,
    round_trip_cost_bps numeric(10, 4) NOT NULL
        CHECK (round_trip_cost_bps >= 0),
    rebalance_row_count bigint NOT NULL DEFAULT 0,
    constituent_row_count bigint NOT NULL DEFAULT 0,
    shadow_gate_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS turnover_control_run_started_idx
    ON turnover_control_model_run(started_at DESC);

CREATE TABLE IF NOT EXISTS turnover_control_rebalance_constituent (
    run_id uuid NOT NULL REFERENCES turnover_control_model_run(id),
    variant text NOT NULL
        CHECK (variant IN ('control_top100', 'buffered_top100_r150')),
    fold_year integer NOT NULL,
    signal_trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    candidate_rank integer NOT NULL CHECK (candidate_rank >= 1),
    selection_reason text NOT NULL
        CHECK (selection_reason IN ('top_rank', 'retained', 'buffer_fill')),
    model_score double precision NOT NULL,
    signal_amount_cny numeric(24, 4) NOT NULL,
    entry_date date NOT NULL,
    exit_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    forward_return_10 double precision NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, variant, signal_trade_date, ts_code)
);

CREATE INDEX IF NOT EXISTS turnover_control_constituent_lookup_idx
    ON turnover_control_rebalance_constituent(
        run_id, variant, signal_trade_date DESC, candidate_rank
    );

CREATE TABLE IF NOT EXISTS turnover_control_rebalance_evaluation (
    run_id uuid NOT NULL REFERENCES turnover_control_model_run(id),
    variant text NOT NULL
        CHECK (variant IN ('control_top100', 'buffered_top100_r150')),
    fold_year integer NOT NULL,
    signal_trade_date date NOT NULL,
    entry_date date NOT NULL,
    exit_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    selected_count integer NOT NULL CHECK (selected_count >= 1),
    overlap_count integer NOT NULL CHECK (overlap_count >= 0),
    one_way_turnover double precision NOT NULL,
    gross_return double precision NOT NULL,
    friction_cost double precision NOT NULL,
    net_return double precision NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, variant, signal_trade_date)
);

CREATE INDEX IF NOT EXISTS turnover_control_rebalance_lookup_idx
    ON turnover_control_rebalance_evaluation(
        run_id, variant, evaluation_available_date, signal_trade_date
    );

CREATE TABLE IF NOT EXISTS turnover_control_period_metric (
    run_id uuid NOT NULL REFERENCES turnover_control_model_run(id),
    variant text NOT NULL
        CHECK (variant IN ('control_top100', 'buffered_top100_r150')),
    fold_label text NOT NULL,
    fold_start date NOT NULL,
    fold_end date NOT NULL,
    rebalance_count integer NOT NULL,
    average_selected_count double precision NOT NULL,
    average_one_way_turnover double precision NOT NULL,
    mean_gross_return double precision NOT NULL,
    mean_net_return double precision NOT NULL,
    cumulative_gross_return double precision NOT NULL,
    cumulative_net_return double precision NOT NULL,
    positive_net_return_ratio double precision NOT NULL,
    worst_net_return double precision NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, variant, fold_label)
);
