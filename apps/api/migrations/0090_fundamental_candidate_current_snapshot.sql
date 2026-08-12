CREATE TABLE IF NOT EXISTS fundamental_factor_current_run (
    id uuid PRIMARY KEY,
    snapshot_id text NOT NULL,
    as_of_date date NOT NULL,
    signal_available_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    candidate_version text NOT NULL,
    preprocessing_version text NOT NULL,
    target_size integer NOT NULL CHECK (target_size > 0),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    production_scoring_changed boolean NOT NULL DEFAULT false,
    automatic_execution_allowed boolean NOT NULL DEFAULT false,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (signal_available_date > as_of_date),
    CHECK (
        production_scoring_changed = false
        AND automatic_execution_allowed = false
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS fundamental_current_run_snapshot_success_idx
    ON fundamental_factor_current_run(snapshot_id, candidate_version)
    WHERE status='succeeded';

CREATE TABLE IF NOT EXISTS fundamental_factor_current_snapshot (
    run_id uuid NOT NULL REFERENCES fundamental_factor_current_run(id),
    factor_code text NOT NULL
        REFERENCES fundamental_factor_candidate_definition(factor_code),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    snapshot_date date NOT NULL,
    signal_available_date date NOT NULL,
    report_period date NOT NULL,
    report_known_at date NOT NULL,
    report_source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    prior_report_period date NOT NULL,
    prior_report_known_at date NOT NULL,
    prior_report_source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    industry_l1_code text,
    raw_value numeric(30, 12) NOT NULL,
    winsorized_value double precision NOT NULL,
    standardized_value double precision NOT NULL,
    industry_neutral_value double precision,
    universe_rank integer NOT NULL CHECK (universe_rank > 0),
    observation_selected boolean NOT NULL DEFAULT false,
    preprocessing_version text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, factor_code, ts_code),
    CHECK (report_period <= snapshot_date),
    CHECK (report_known_at <= snapshot_date),
    CHECK (prior_report_period < report_period),
    CHECK (prior_report_known_at <= snapshot_date),
    CHECK (signal_available_date > snapshot_date)
);

CREATE INDEX IF NOT EXISTS fundamental_current_snapshot_lookup_idx
    ON fundamental_factor_current_snapshot(
        run_id, factor_code, observation_selected, universe_rank, ts_code
    );

CREATE TABLE IF NOT EXISTS fundamental_factor_current_summary (
    run_id uuid NOT NULL REFERENCES fundamental_factor_current_run(id),
    factor_code text NOT NULL
        REFERENCES fundamental_factor_candidate_definition(factor_code),
    universe_count integer NOT NULL CHECK (universe_count >= 0),
    sample_count integer NOT NULL CHECK (sample_count >= 0),
    coverage_ratio numeric(20, 12) NOT NULL CHECK (
        coverage_ratio >= 0 AND coverage_ratio <= 1
    ),
    selected_count integer NOT NULL CHECK (selected_count >= 0),
    point_in_time_violation_count bigint NOT NULL DEFAULT 0,
    lineage_gap_count bigint NOT NULL DEFAULT 0,
    readiness_status text NOT NULL CHECK (
        readiness_status IN ('not_ready', 'ready')
    ),
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, factor_code),
    CHECK (sample_count <= universe_count),
    CHECK (selected_count <= sample_count)
);

COMMENT ON TABLE fundamental_factor_current_run IS
    'Unified-cutoff PIT candidate snapshot for read-only observation. It cannot change LightGBM ranking or execute trades.';

COMMENT ON TABLE fundamental_factor_current_snapshot IS
    'Current standardized earnings-improvement evidence with report and batch lineage. Only the composite Top50 narrows the observation pool.';

COMMENT ON COLUMN fundamental_factor_current_snapshot.observation_selected IS
    'Read-only observation membership; never a production-model feature or an order instruction.';
