CREATE TABLE IF NOT EXISTS growth_breakout_market_regime_monthly (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    source_condition_run_id uuid NOT NULL
        REFERENCES growth_breakout_research_run(id),
    month_date date NOT NULL,
    regime_code text NOT NULL CHECK (
        regime_code IN (
            'broad_risk_on',
            'trend_pullback',
            'breadth_rebound',
            'risk_off'
        )
    ),
    pattern_code text NOT NULL CHECK (
        pattern_code IN ('volume_confirmed_breakout', 'pullback_reacceleration')
    ),
    source_event_count integer NOT NULL CHECK (source_event_count > 0),
    selected_event_count integer NOT NULL CHECK (selected_event_count > 0),
    selection_ratio double precision NOT NULL CHECK (
        selection_ratio > 0 AND selection_ratio <= 1
    ),
    market_evidence_coverage_ratio double precision NOT NULL CHECK (
        market_evidence_coverage_ratio >= 0
        AND market_evidence_coverage_ratio <= 1
    ),
    mean_forward_return_20 double precision,
    positive_return_ratio double precision,
    mean_excess_forward_return_20 double precision,
    positive_excess_month boolean,
    mean_cost_adjusted_return_20 double precision,
    parent_mean_excess_forward_return_20 double precision,
    incremental_excess_vs_parent double precision,
    distinct_industry_count integer NOT NULL DEFAULT 0,
    maximum_industry_share double precision,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, month_date, regime_code, pattern_code),
    CHECK (selected_event_count <= source_event_count)
);

CREATE TABLE IF NOT EXISTS growth_breakout_market_regime_summary (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    source_condition_run_id uuid NOT NULL
        REFERENCES growth_breakout_research_run(id),
    regime_code text NOT NULL CHECK (
        regime_code IN (
            'broad_risk_on',
            'trend_pullback',
            'breadth_rebound',
            'risk_off'
        )
    ),
    regime_name text NOT NULL,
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
    PRIMARY KEY (run_id, regime_code, pattern_code),
    CHECK (production_scoring_changed = false)
);

COMMENT ON TABLE growth_breakout_market_regime_monthly IS
    'Pre-registered mutually-exclusive breadth and trend regime evaluation.';

COMMENT ON TABLE growth_breakout_market_regime_summary IS
    'Isolated market-regime evidence; never changes ranking, portfolio or execution.';
