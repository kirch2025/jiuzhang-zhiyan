CREATE TABLE IF NOT EXISTS model_horizon_stability_batch (
    id uuid PRIMARY KEY,
    source_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    stability_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    window_trade_days integer NOT NULL CHECK (window_trade_days BETWEEN 10 AND 60),
    window_count integer NOT NULL DEFAULT 0 CHECK (window_count >= 0),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint text,
    error_message text,
    requested_by text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    model_promotion_authorized boolean NOT NULL DEFAULT false
        CHECK (model_promotion_authorized = false)
);

CREATE TABLE IF NOT EXISTS model_horizon_stability_window (
    batch_id uuid NOT NULL REFERENCES model_horizon_stability_batch(id),
    algorithm_code text NOT NULL REFERENCES model_research_track(algorithm_code),
    horizon_days integer NOT NULL CHECK (horizon_days IN (5, 20, 60)),
    evaluation_period text NOT NULL CHECK (evaluation_period IN ('validation', 'test')),
    sequence_number integer NOT NULL CHECK (sequence_number > 0),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    trade_day_count integer NOT NULL CHECK (trade_day_count > 0),
    parameter_trial_code text NOT NULL,
    artifact_checksum text NOT NULL,
    metrics jsonb NOT NULL,
    test_used_for_tuning boolean NOT NULL DEFAULT false
        CHECK (test_used_for_tuning = false),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, algorithm_code, evaluation_period, sequence_number),
    CHECK (evaluation_end >= evaluation_start)
);

CREATE INDEX IF NOT EXISTS model_horizon_stability_latest_idx
    ON model_horizon_stability_batch(started_at DESC);

COMMENT ON TABLE model_horizon_stability_batch IS
    'Frozen 5/20/60-day LightGBM artifacts reviewed on non-overlapping validation and sealed-test windows. Research evidence only.';

CREATE TABLE IF NOT EXISTS industry_leader_observation_run (
    id uuid PRIMARY KEY,
    observation_version text NOT NULL,
    as_of_date date NOT NULL,
    signal_available_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    universe_count integer NOT NULL DEFAULT 0 CHECK (universe_count >= 0),
    scored_count integer NOT NULL DEFAULT 0 CHECK (scored_count >= 0),
    industry_count integer NOT NULL DEFAULT 0 CHECK (industry_count >= 0),
    coverage_ratio numeric(12, 8) NOT NULL DEFAULT 0
        CHECK (coverage_ratio BETWEEN 0 AND 1),
    readiness_status text NOT NULL DEFAULT 'not_ready'
        CHECK (readiness_status IN ('not_ready', 'research_only')),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint text,
    error_message text,
    requested_by text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    ranking_affected boolean NOT NULL DEFAULT false
        CHECK (ranking_affected = false)
);

CREATE TABLE IF NOT EXISTS industry_leader_observation_result (
    run_id uuid NOT NULL REFERENCES industry_leader_observation_run(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    industry_l1_code text NOT NULL,
    industry_l1_name text NOT NULL,
    industry_member_count integer NOT NULL CHECK (industry_member_count > 0),
    industry_rank integer NOT NULL CHECK (industry_rank > 0),
    scale_percentile numeric(12, 8) NOT NULL CHECK (scale_percentile BETWEEN 0 AND 100),
    profitability_percentile numeric(12, 8) NOT NULL CHECK (profitability_percentile BETWEEN 0 AND 100),
    liquidity_percentile numeric(12, 8) NOT NULL CHECK (liquidity_percentile BETWEEN 0 AND 100),
    composite_score numeric(12, 8) NOT NULL CHECK (composite_score BETWEEN 0 AND 100),
    total_market_value numeric(30, 4) NOT NULL,
    roe numeric(20, 8) NOT NULL,
    average_amount_20 numeric(30, 4) NOT NULL,
    report_period date NOT NULL,
    report_known_at date NOT NULL,
    report_source_batch_id uuid REFERENCES data_batch(id),
    selected_for_observation boolean NOT NULL DEFAULT false,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, ts_code)
);

CREATE INDEX IF NOT EXISTS industry_leader_observation_latest_idx
    ON industry_leader_observation_run(as_of_date DESC, completed_at DESC);

CREATE INDEX IF NOT EXISTS industry_leader_observation_rank_idx
    ON industry_leader_observation_result(run_id, industry_l1_code, industry_rank);

COMMENT ON TABLE industry_leader_observation_run IS
    'Point-in-time industry leader observation pool. It does not change the general screener universe or LightGBM ranking.';
