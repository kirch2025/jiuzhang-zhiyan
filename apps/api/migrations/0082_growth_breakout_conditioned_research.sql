CREATE TABLE IF NOT EXISTS growth_breakout_condition_evidence (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    source_run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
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
    market_breadth_ratio double precision,
    market_median_return_1d double precision,
    market_median_momentum_20 double precision,
    market_support_pass boolean,
    industry_l1_code text,
    industry_constituent_count integer,
    industry_mean_momentum_20 double precision,
    market_mean_momentum_20 double precision,
    industry_relative_strength_pass boolean,
    financial_report_period date,
    financial_known_at date,
    financial_source text,
    financial_source_version text,
    net_profit_parent numeric(30, 4),
    revenue_yoy numeric(20, 8),
    roe numeric(20, 8),
    financial_quality_pass boolean,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, pattern_code, ts_code, trade_date),
    CHECK (signal_available_date > trade_date),
    CHECK (evaluation_available_date > trade_date),
    CHECK (financial_known_at IS NULL OR financial_known_at <= trade_date),
    CHECK (financial_report_period IS NULL OR financial_report_period <= trade_date)
);

CREATE INDEX IF NOT EXISTS growth_breakout_condition_evidence_source_idx
    ON growth_breakout_condition_evidence(
        source_run_id, pattern_code, trade_date, ts_code
    );

CREATE TABLE IF NOT EXISTS growth_breakout_condition_event (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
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
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, condition_code, pattern_code, ts_code, trade_date),
    FOREIGN KEY (run_id, pattern_code, ts_code, trade_date)
        REFERENCES growth_breakout_condition_evidence(
            run_id, pattern_code, ts_code, trade_date
        )
);

CREATE INDEX IF NOT EXISTS growth_breakout_condition_event_run_idx
    ON growth_breakout_condition_event(
        run_id, condition_code, pattern_code, trade_date, ts_code
    );

CREATE TABLE IF NOT EXISTS growth_breakout_condition_monthly_evaluation (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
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
    source_event_count integer NOT NULL CHECK (source_event_count > 0),
    selected_event_count integer NOT NULL CHECK (selected_event_count > 0),
    selection_ratio double precision NOT NULL,
    evidence_coverage_ratio double precision NOT NULL,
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
    PRIMARY KEY (run_id, month_date, condition_code, pattern_code),
    CHECK (selected_event_count <= source_event_count),
    CHECK (selection_ratio >= 0 AND selection_ratio <= 1),
    CHECK (evidence_coverage_ratio >= 0 AND evidence_coverage_ratio <= 1)
);

CREATE TABLE IF NOT EXISTS growth_breakout_condition_research_summary (
    run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    source_run_id uuid NOT NULL REFERENCES growth_breakout_research_run(id),
    condition_code text NOT NULL CHECK (
        condition_code IN (
            'market_support',
            'industry_relative_strength',
            'financial_quality_guard',
            'full_confirmation'
        )
    ),
    condition_name text NOT NULL,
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

COMMENT ON TABLE growth_breakout_condition_evidence IS
    'Point-in-time market, industry and financial evidence attached to an existing governed pattern event.';

COMMENT ON TABLE growth_breakout_condition_event IS
    'Pre-registered conditioned subsets. Conditions are fixed before sample-out results are evaluated.';

COMMENT ON TABLE growth_breakout_condition_research_summary IS
    'Isolated conditioned-event decisions; never changes production ranking, orders or execution.';
