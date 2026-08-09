CREATE TABLE IF NOT EXISTS fundamental_factor_research_run (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    requested_start date NOT NULL,
    requested_end date NOT NULL,
    research_version text NOT NULL,
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    result jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS fundamental_factor_monthly_snapshot (
    run_id uuid NOT NULL REFERENCES fundamental_factor_research_run(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    snapshot_date date NOT NULL,
    signal_available_date date NOT NULL,
    industry text,
    report_period date,
    report_known_at date,
    report_source text,
    report_source_version text,
    report_source_batch_id uuid REFERENCES data_batch(id),
    roe_quality numeric(30, 12),
    revenue_growth_yoy numeric(30, 12),
    profit_growth_yoy numeric(30, 12),
    cash_conversion_quality numeric(30, 12),
    financial_data_status text NOT NULL CHECK (
        financial_data_status IN ('available', 'unavailable')
    ),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, ts_code, snapshot_date),
    CHECK (report_period IS NULL OR report_period <= snapshot_date),
    CHECK (report_known_at IS NULL OR report_known_at <= snapshot_date),
    CHECK (signal_available_date > snapshot_date)
);

CREATE INDEX IF NOT EXISTS fundamental_factor_monthly_snapshot_date_idx
    ON fundamental_factor_monthly_snapshot(run_id, snapshot_date, ts_code);

CREATE TABLE IF NOT EXISTS fundamental_factor_monthly_evaluation (
    run_id uuid NOT NULL REFERENCES fundamental_factor_research_run(id),
    factor_code text NOT NULL,
    snapshot_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    universe_count integer NOT NULL CHECK (universe_count >= 0),
    sample_count integer NOT NULL CHECK (sample_count >= 0),
    coverage_ratio numeric(20, 12) NOT NULL,
    rank_ic double precision,
    q1_return double precision,
    q5_return double precision,
    q5_minus_q1 double precision,
    PRIMARY KEY (run_id, factor_code, snapshot_date),
    CHECK (sample_count <= universe_count),
    CHECK (coverage_ratio >= 0 AND coverage_ratio <= 1),
    CHECK (evaluation_available_date > snapshot_date)
);

CREATE INDEX IF NOT EXISTS fundamental_factor_monthly_evaluation_factor_idx
    ON fundamental_factor_monthly_evaluation(run_id, factor_code, snapshot_date);

CREATE TABLE IF NOT EXISTS fundamental_factor_research_summary (
    run_id uuid NOT NULL REFERENCES fundamental_factor_research_run(id),
    factor_code text NOT NULL,
    factor_name text NOT NULL,
    observation_months integer NOT NULL,
    eligible_months integer NOT NULL,
    average_coverage numeric(20, 12),
    mean_rank_ic double precision,
    rank_ic_stddev double precision,
    positive_rank_ic_ratio double precision,
    train_half_a_mean_rank_ic double precision,
    train_half_b_mean_rank_ic double precision,
    readiness_status text NOT NULL CHECK (
        readiness_status IN ('not_ready', 'research_only', 'candidate')
    ),
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, factor_code)
);
