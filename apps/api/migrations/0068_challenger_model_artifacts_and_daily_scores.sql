ALTER TABLE model_research_control
    ADD COLUMN IF NOT EXISTS daily_inference_enabled boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS daily_inference_time time NOT NULL DEFAULT time '18:10';

CREATE TABLE IF NOT EXISTS model_research_artifact (
    run_id uuid NOT NULL REFERENCES model_research_run(id),
    algorithm_code text NOT NULL REFERENCES model_research_track(algorithm_code),
    model_version text NOT NULL,
    artifact_format text NOT NULL
        CHECK (artifact_format IN ('lightgbm_text', 'xgboost_ubj')),
    artifact_payload bytea NOT NULL,
    artifact_checksum text NOT NULL,
    feature_schema jsonb NOT NULL,
    hyperparameters jsonb NOT NULL,
    training_data_cutoff date NOT NULL,
    lifecycle_status text NOT NULL DEFAULT 'research_candidate'
        CHECK (lifecycle_status IN ('research_candidate', 'retired')),
    may_replace_champion boolean NOT NULL DEFAULT false
        CHECK (may_replace_champion = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, algorithm_code),
    UNIQUE (artifact_checksum)
);

CREATE TABLE IF NOT EXISTS model_research_inference_run (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES sync_job(id),
    model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    factor_trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    requested_by text NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    completed_at timestamptz,
    algorithm_count integer NOT NULL DEFAULT 0,
    security_count integer NOT NULL DEFAULT 0,
    score_row_count integer NOT NULL DEFAULT 0,
    coverage_ratio numeric(12,8) NOT NULL DEFAULT 0,
    input_fingerprint text,
    error_message text,
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    UNIQUE (model_run_id, factor_trade_date)
);

CREATE TABLE IF NOT EXISTS daily_challenger_model_score (
    inference_run_id uuid NOT NULL REFERENCES model_research_inference_run(id),
    model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    algorithm_code text NOT NULL REFERENCES model_research_track(algorithm_code),
    model_version text NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    factor_trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    raw_score double precision NOT NULL,
    universe_rank integer NOT NULL CHECK (universe_rank > 0),
    universe_percentile numeric(12,8) NOT NULL
        CHECK (universe_percentile BETWEEN 0 AND 100),
    universe_count integer NOT NULL CHECK (universe_count > 0),
    artifact_checksum text NOT NULL,
    input_fingerprint text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (model_run_id, algorithm_code, ts_code, factor_trade_date)
);

CREATE INDEX IF NOT EXISTS daily_challenger_model_score_lookup_idx
    ON daily_challenger_model_score(factor_trade_date DESC, ts_code, algorithm_code);

CREATE INDEX IF NOT EXISTS model_research_inference_run_latest_idx
    ON model_research_inference_run(factor_trade_date DESC, requested_at DESC);

COMMENT ON TABLE model_research_artifact IS
    'Reloadable native challenger model artifacts. Research only; never an order or automatic Champion replacement.';
COMMENT ON TABLE model_research_inference_run IS
    'Bounded point-in-time inference batches for the latest governed daily factor cross-section.';
COMMENT ON TABLE daily_challenger_model_score IS
    'T-1 challenger scores available on signal_available_date; not yet a production ranking or trade instruction.';
