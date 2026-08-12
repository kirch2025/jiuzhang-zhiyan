CREATE TABLE IF NOT EXISTS growth_breakout_pattern_event (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    pattern_code text NOT NULL CHECK (
        pattern_code IN ('volume_confirmed_breakout', 'pullback_reacceleration')
    ),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    forward_return_20 double precision NOT NULL,
    market_forward_return_20 double precision NOT NULL,
    excess_forward_return_20 double precision NOT NULL,
    signal_score double precision NOT NULL,
    relative_volume double precision NOT NULL,
    price_to_ma20 double precision,
    ma20_to_ma60 double precision,
    size_log_mv_standardized double precision,
    volatility_20_standardized double precision,
    industry_l1_code text,
    industry_membership_status text NOT NULL CHECK (
        industry_membership_status IN ('available', 'unavailable', 'ambiguous')
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, pattern_code, ts_code, trade_date),
    CHECK (evaluation_available_date > trade_date)
);

CREATE INDEX IF NOT EXISTS growth_breakout_pattern_event_run_idx
    ON growth_breakout_pattern_event(run_id, pattern_code, trade_date, ts_code);

CREATE TABLE IF NOT EXISTS growth_breakout_pattern_monthly_evaluation (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    month_date date NOT NULL,
    pattern_code text NOT NULL CHECK (
        pattern_code IN ('volume_confirmed_breakout', 'pullback_reacceleration')
    ),
    event_count integer NOT NULL CHECK (event_count > 0),
    mean_forward_return_20 double precision,
    median_forward_return_20 double precision,
    positive_return_ratio double precision,
    mean_market_forward_return_20 double precision,
    mean_excess_forward_return_20 double precision,
    positive_excess_month boolean,
    mean_cost_adjusted_return_20 double precision,
    distinct_industry_count integer NOT NULL DEFAULT 0,
    maximum_industry_share double precision,
    mean_size_exposure double precision,
    mean_volatility_exposure double precision,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, month_date, pattern_code)
);

CREATE TABLE IF NOT EXISTS growth_breakout_pattern_research_summary (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    pattern_code text NOT NULL CHECK (
        pattern_code IN ('volume_confirmed_breakout', 'pullback_reacceleration')
    ),
    pattern_name text NOT NULL,
    definition jsonb NOT NULL,
    train_evidence jsonb NOT NULL,
    validation_evidence jsonb NOT NULL,
    test_evidence jsonb NOT NULL,
    readiness_status text NOT NULL CHECK (
        readiness_status IN ('not_ready', 'research_only', 'candidate')
    ),
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    production_scoring_changed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, pattern_code),
    CHECK (production_scoring_changed = false)
);

COMMENT ON TABLE growth_breakout_pattern_event IS
    'Auditable point-in-time sparse pattern events; first signal per security and calendar month only.';

COMMENT ON TABLE growth_breakout_pattern_research_summary IS
    'Governed event-study decisions; never changes production ranking or trade execution.';
