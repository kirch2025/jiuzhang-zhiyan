CREATE TABLE IF NOT EXISTS screener_evaluation_run (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('succeeded', 'failed')),
    snapshot_id char(64) NOT NULL,
    as_of_date date NOT NULL,
    factor_trade_date date NOT NULL,
    signal_available_date date,
    preprocessing_version text NOT NULL,
    request jsonb NOT NULL,
    listed_universe_count integer NOT NULL,
    factor_complete_count integer NOT NULL,
    tradeability_pass_count integer NOT NULL,
    filter_pass_count integer NOT NULL,
    result_count integer NOT NULL,
    result_digest char(64) NOT NULL,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS screener_evaluation_run_created_idx
    ON screener_evaluation_run(created_at DESC);

CREATE TABLE IF NOT EXISTS screener_evaluation_result (
    run_id uuid NOT NULL REFERENCES screener_evaluation_run(id),
    rank integer NOT NULL CHECK (rank > 0),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    composite_score double precision NOT NULL,
    factor_values jsonb NOT NULL,
    factor_contributions jsonb NOT NULL,
    evidence jsonb NOT NULL,
    PRIMARY KEY (run_id, rank),
    UNIQUE (run_id, ts_code)
);

CREATE INDEX IF NOT EXISTS screener_evaluation_result_security_idx
    ON screener_evaluation_result(ts_code, run_id);
