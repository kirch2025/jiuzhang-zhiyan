CREATE TABLE IF NOT EXISTS growth_breakout_industry_balance_monthly (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    source_condition_run_id uuid NOT NULL
        REFERENCES growth_breakout_research_run(id),
    month_date date NOT NULL,
    condition_code text NOT NULL CHECK (
        condition_code IN (
            'market_support',
            'industry_relative_strength',
            'financial_quality_guard',
            'full_confirmation'
        )
    ),
    pattern_code text NOT NULL CHECK (
        pattern_code IN ('volume_confirmed_breakout', 'pullback_reacceleration')
    ),
    event_count integer NOT NULL CHECK (event_count > 0),
    industry_count integer NOT NULL CHECK (industry_count >= 5),
    maximum_industry_weight double precision NOT NULL CHECK (
        maximum_industry_weight > 0 AND maximum_industry_weight <= 0.20
    ),
    balanced_forward_return_20 double precision,
    balanced_positive_return_ratio double precision,
    balanced_excess_forward_return_20 double precision,
    balanced_cost_adjusted_return_20 double precision,
    unconstrained_forward_return_20 double precision,
    unconstrained_excess_forward_return_20 double precision,
    incremental_excess_vs_unconstrained double precision,
    positive_excess_month boolean,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, month_date, condition_code, pattern_code)
);

CREATE TABLE IF NOT EXISTS growth_breakout_industry_balance_summary (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    source_condition_run_id uuid NOT NULL
        REFERENCES growth_breakout_research_run(id),
    condition_code text NOT NULL CHECK (
        condition_code IN (
            'market_support',
            'industry_relative_strength',
            'financial_quality_guard',
            'full_confirmation'
        )
    ),
    pattern_code text NOT NULL CHECK (
        pattern_code IN ('volume_confirmed_breakout', 'pullback_reacceleration')
    ),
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
    PRIMARY KEY (run_id, condition_code, pattern_code),
    CHECK (production_scoring_changed = false)
);

COMMENT ON TABLE growth_breakout_industry_balance_monthly IS
    'Pre-registered equal-industry-weight monthly evaluation; at least five point-in-time industries are required.';

COMMENT ON TABLE growth_breakout_industry_balance_summary IS
    'Isolated industry-concentration decision; never changes production ranking, portfolio or execution.';
