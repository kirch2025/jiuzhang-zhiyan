CREATE TABLE IF NOT EXISTS factor_research_run (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    requested_start date NOT NULL,
    requested_end date NOT NULL,
    preprocessing_version text NOT NULL,
    processed_row_count bigint NOT NULL DEFAULT 0,
    evaluation_row_count bigint NOT NULL DEFAULT 0,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS daily_factor_processed (
    ts_code text NOT NULL,
    trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    momentum_20_winsorized double precision,
    momentum_20_standardized double precision,
    momentum_20_neutralized double precision,
    reversal_5_winsorized double precision,
    reversal_5_standardized double precision,
    reversal_5_neutralized double precision,
    volatility_20_winsorized double precision,
    volatility_20_standardized double precision,
    volatility_20_neutralized double precision,
    liquidity_20_winsorized double precision,
    liquidity_20_standardized double precision,
    liquidity_20_neutralized double precision,
    size_log_mv_winsorized double precision,
    size_log_mv_standardized double precision,
    size_log_mv_neutralized double precision,
    preprocessing_version text NOT NULL,
    calculation_run_id uuid NOT NULL REFERENCES factor_research_run(id),
    source_factor_version text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date),
    FOREIGN KEY (ts_code, trade_date)
        REFERENCES daily_factor_snapshot(ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_factor_processed_trade_date_idx
    ON daily_factor_processed(trade_date, ts_code);

CREATE INDEX IF NOT EXISTS daily_factor_processed_signal_idx
    ON daily_factor_processed(signal_available_date, trade_date);

CREATE TABLE IF NOT EXISTS daily_forward_return_label (
    ts_code text NOT NULL,
    factor_trade_date date NOT NULL,
    entry_date date NOT NULL,
    entry_hfq_open double precision,
    exit_5_date date,
    forward_return_5 double precision,
    label_5_available_date date,
    exit_10_date date,
    forward_return_10 double precision,
    label_10_available_date date,
    exit_20_date date,
    forward_return_20 double precision,
    label_20_available_date date,
    preprocessing_version text NOT NULL,
    calculation_run_id uuid NOT NULL REFERENCES factor_research_run(id),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, factor_trade_date),
    FOREIGN KEY (ts_code, factor_trade_date)
        REFERENCES daily_factor_processed(ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_forward_return_label_trade_date_idx
    ON daily_forward_return_label(factor_trade_date, ts_code);

CREATE TABLE IF NOT EXISTS factor_daily_evaluation (
    trade_date date NOT NULL,
    factor_code text NOT NULL REFERENCES factor_definition(factor_code),
    horizon_days integer NOT NULL CHECK (horizon_days IN (5, 10, 20)),
    evaluation_available_date date NOT NULL,
    sample_count integer NOT NULL,
    ic double precision,
    rank_ic double precision,
    q1_return double precision,
    q2_return double precision,
    q3_return double precision,
    q4_return double precision,
    q5_return double precision,
    long_short_return double precision,
    preprocessing_version text NOT NULL,
    calculation_run_id uuid NOT NULL REFERENCES factor_research_run(id),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trade_date, factor_code, horizon_days)
);

CREATE INDEX IF NOT EXISTS factor_daily_evaluation_lookup_idx
    ON factor_daily_evaluation(
        factor_code, horizon_days, evaluation_available_date, trade_date
    );

CREATE TABLE IF NOT EXISTS factor_research_dataset_summary (
    preprocessing_version text PRIMARY KEY,
    processed_row_count bigint NOT NULL,
    processed_trade_days integer NOT NULL,
    processed_securities integer NOT NULL,
    evaluation_row_count bigint NOT NULL,
    earliest_trade_date date,
    latest_trade_date date,
    calculation_run_id uuid NOT NULL REFERENCES factor_research_run(id),
    calculated_at timestamptz NOT NULL
);
