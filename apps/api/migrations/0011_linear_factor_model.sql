CREATE TABLE IF NOT EXISTS linear_factor_model_run (
    id uuid PRIMARY KEY,
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL
        CHECK (governance_status IN ('draft', 'candidate', 'rejected')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    preprocessing_version text NOT NULL,
    primary_horizon_days integer NOT NULL CHECK (primary_horizon_days = 20),
    train_start date NOT NULL,
    train_end date NOT NULL,
    train_half_a_end date NOT NULL,
    validation_start date NOT NULL,
    validation_end date NOT NULL,
    test_start date NOT NULL,
    test_end date NOT NULL,
    minimum_signal_amount_cny numeric(24, 4) NOT NULL,
    top_n integer NOT NULL CHECK (top_n >= 20),
    rebalance_interval_days integer NOT NULL
        CHECK (rebalance_interval_days >= 1),
    round_trip_cost_bps numeric(10, 4) NOT NULL
        CHECK (round_trip_cost_bps >= 0),
    scored_row_count bigint NOT NULL DEFAULT 0,
    evaluation_row_count bigint NOT NULL DEFAULT 0,
    rebalance_row_count bigint NOT NULL DEFAULT 0,
    validation_gate_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS linear_factor_model_run_started_idx
    ON linear_factor_model_run(started_at DESC);

CREATE TABLE IF NOT EXISTS linear_factor_model_weight (
    run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    factor_code text NOT NULL REFERENCES factor_definition(factor_code),
    train_half_a_days integer NOT NULL,
    train_half_a_mean_rank_ic double precision,
    train_half_b_days integer NOT NULL,
    train_half_b_mean_rank_ic double precision,
    included boolean NOT NULL,
    learned_sign smallint CHECK (learned_sign IN (-1, 1)),
    weight double precision NOT NULL DEFAULT 0,
    exclusion_reason text,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, factor_code)
);

CREATE TABLE IF NOT EXISTS daily_linear_factor_score (
    model_version text NOT NULL,
    ts_code text NOT NULL,
    trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    raw_score double precision NOT NULL,
    model_score double precision NOT NULL,
    calculation_run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    preprocessing_version text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (model_version, ts_code, trade_date),
    FOREIGN KEY (ts_code, trade_date)
        REFERENCES daily_factor_processed(ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_linear_factor_score_date_idx
    ON daily_linear_factor_score(model_version, trade_date, model_score DESC);

CREATE INDEX IF NOT EXISTS daily_linear_factor_score_security_idx
    ON daily_linear_factor_score(model_version, ts_code, trade_date DESC);

CREATE TABLE IF NOT EXISTS linear_factor_model_daily_evaluation (
    run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    period text NOT NULL CHECK (period IN ('train', 'validation', 'test')),
    trade_date date NOT NULL,
    horizon_days integer NOT NULL CHECK (horizon_days IN (5, 10, 20)),
    evaluation_available_date date NOT NULL,
    sample_count integer NOT NULL CHECK (sample_count >= 20),
    ic double precision,
    rank_ic double precision,
    q1_return double precision,
    q2_return double precision,
    q3_return double precision,
    q4_return double precision,
    q5_return double precision,
    long_short_return double precision,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, horizon_days)
);

CREATE INDEX IF NOT EXISTS linear_factor_model_daily_eval_lookup_idx
    ON linear_factor_model_daily_evaluation(
        run_id, period, horizon_days, evaluation_available_date, trade_date
    );

CREATE TABLE IF NOT EXISTS linear_factor_model_period_metric (
    run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    period text NOT NULL CHECK (period IN ('train', 'validation', 'test')),
    horizon_days integer NOT NULL CHECK (horizon_days IN (5, 10, 20)),
    evaluated_trade_days integer NOT NULL,
    average_sample_count double precision NOT NULL,
    mean_ic double precision,
    icir double precision,
    mean_rank_ic double precision,
    rank_icir double precision,
    positive_rank_ic_ratio double precision,
    mean_q1_return double precision,
    mean_q5_return double precision,
    mean_long_short_return double precision,
    earliest_trade_date date,
    latest_trade_date date,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, period, horizon_days)
);

CREATE TABLE IF NOT EXISTS linear_factor_model_rebalance_evaluation (
    run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    period text NOT NULL CHECK (period IN ('validation', 'test')),
    signal_trade_date date NOT NULL,
    entry_date date NOT NULL,
    exit_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    selected_count integer NOT NULL,
    overlap_count integer NOT NULL,
    one_way_turnover double precision NOT NULL,
    gross_return double precision,
    friction_cost double precision NOT NULL,
    net_return double precision,
    minimum_signal_amount_cny numeric(24, 4) NOT NULL,
    top_n integer NOT NULL,
    round_trip_cost_bps numeric(10, 4) NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal_trade_date)
);

CREATE INDEX IF NOT EXISTS linear_factor_model_rebalance_lookup_idx
    ON linear_factor_model_rebalance_evaluation(
        run_id, period, evaluation_available_date, signal_trade_date
    );

CREATE TABLE IF NOT EXISTS linear_factor_model_portfolio_metric (
    run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    period text NOT NULL CHECK (period IN ('validation', 'test')),
    rebalance_count integer NOT NULL,
    average_selected_count double precision NOT NULL,
    average_one_way_turnover double precision NOT NULL,
    mean_gross_return double precision,
    mean_net_return double precision,
    cumulative_gross_return double precision,
    cumulative_net_return double precision,
    positive_net_return_ratio double precision,
    worst_net_return double precision,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, period)
);
