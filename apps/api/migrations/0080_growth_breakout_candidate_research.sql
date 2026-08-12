CREATE TABLE IF NOT EXISTS growth_breakout_research_run (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    requested_start date NOT NULL,
    requested_end date NOT NULL,
    research_version text NOT NULL,
    sampling_policy text NOT NULL,
    cost_configuration jsonb NOT NULL,
    snapshot_row_count bigint NOT NULL DEFAULT 0,
    evaluation_row_count integer NOT NULL DEFAULT 0,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS growth_breakout_monthly_snapshot (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    forward_return_20 double precision NOT NULL,
    bollinger_compression double precision,
    volume_expansion double precision,
    size_log_mv_standardized double precision,
    volatility_20_standardized double precision,
    industry_l1_code text,
    industry_membership_status text NOT NULL CHECK (
        industry_membership_status IN ('available', 'unavailable', 'ambiguous')
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, ts_code, trade_date),
    CHECK (evaluation_available_date > trade_date)
);

CREATE INDEX IF NOT EXISTS growth_breakout_snapshot_run_date_idx
    ON growth_breakout_monthly_snapshot(run_id, trade_date, ts_code);

CREATE TABLE IF NOT EXISTS growth_breakout_monthly_evaluation (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    trade_date date NOT NULL,
    factor_code text NOT NULL CHECK (
        factor_code IN ('bollinger_compression', 'volume_expansion')
    ),
    sample_count integer NOT NULL CHECK (sample_count >= 0),
    coverage_ratio numeric(20, 12),
    rank_ic double precision,
    industry_sample_count integer NOT NULL DEFAULT 0,
    industry_coverage_ratio numeric(20, 12),
    industry_neutral_rank_ic double precision,
    size_rank_correlation double precision,
    volatility_rank_correlation double precision,
    positive_rank_ic boolean,
    q1_return double precision,
    q5_return double precision,
    q5_q1_spread double precision,
    top_quintile_turnover double precision,
    top_quintile_cost_adjusted_return double precision,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, trade_date, factor_code)
);

CREATE TABLE IF NOT EXISTS growth_breakout_research_summary (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    factor_code text NOT NULL CHECK (
        factor_code IN ('bollinger_compression', 'volume_expansion')
    ),
    factor_name text NOT NULL,
    train_evidence jsonb NOT NULL,
    validation_evidence jsonb NOT NULL,
    test_evidence jsonb NOT NULL,
    readiness_status text NOT NULL CHECK (
        readiness_status IN ('not_ready', 'research_only', 'candidate')
    ),
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    production_scoring_changed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, factor_code),
    CHECK (production_scoring_changed = false)
);

COMMENT ON TABLE growth_breakout_monthly_snapshot IS
    'Isolated month-end point-in-time evidence for growth-breakout candidate research; never a production factor input.';

COMMENT ON TABLE growth_breakout_research_summary IS
    'Governed candidate decisions for Bollinger compression and volume expansion; production scoring is immutable false.';
