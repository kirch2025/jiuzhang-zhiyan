INSERT INTO factor_definition(
    factor_code, factor_name, category, formula,
    lookback_trade_days, direction, version, status
)
VALUES
    (
        'profit_growth_acceleration_pit',
        '归母净利润同比加速度（PIT候选）',
        'fundamental_earnings',
        'latest PIT parent-profit yoy minus immediately preceding PIT report yoy',
        0, 'positive', 'jz-factor-fundamental-v1.0.0-candidate', 'draft'
    ),
    (
        'earnings_improvement_composite_pit',
        '盈利改善复合加速度（PIT候选）',
        'fundamental_earnings',
        'equal-weight PIT revenue-yoy and parent-profit-yoy accelerations',
        0, 'positive', 'jz-factor-fundamental-v1.0.0-candidate', 'draft'
    )
ON CONFLICT (factor_code) DO UPDATE SET
    factor_name=excluded.factor_name,
    category=excluded.category,
    formula=excluded.formula,
    lookback_trade_days=excluded.lookback_trade_days,
    direction=excluded.direction,
    version=excluded.version,
    status='draft',
    updated_at=now();

CREATE TABLE IF NOT EXISTS fundamental_factor_candidate_definition (
    factor_code text PRIMARY KEY REFERENCES factor_definition(factor_code),
    source_factor_code text NOT NULL,
    source_research_run_id uuid NOT NULL
        REFERENCES fundamental_factor_research_run(id),
    candidate_version text NOT NULL,
    preprocessing_contract text NOT NULL,
    lifecycle_status text NOT NULL CHECK (
        lifecycle_status IN (
            'standardized_candidate', 'cost_evaluated', 'retired'
        )
    ),
    production_weight numeric(12, 8) NOT NULL DEFAULT 0 CHECK (
        production_weight >= 0 AND production_weight <= 1
    ),
    production_ranking_enabled boolean NOT NULL DEFAULT false,
    automatic_execution_allowed boolean NOT NULL DEFAULT false,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        production_ranking_enabled = false
        AND automatic_execution_allowed = false
        AND production_weight = 0
    )
);

CREATE TABLE IF NOT EXISTS fundamental_factor_candidate_snapshot (
    research_run_id uuid NOT NULL REFERENCES fundamental_factor_research_run(id),
    factor_code text NOT NULL
        REFERENCES fundamental_factor_candidate_definition(factor_code),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    snapshot_date date NOT NULL,
    signal_available_date date NOT NULL,
    report_period date NOT NULL,
    report_known_at date NOT NULL,
    prior_report_period date NOT NULL,
    prior_report_known_at date NOT NULL,
    industry_l1_code text,
    raw_value numeric(30, 12) NOT NULL,
    winsorized_value double precision NOT NULL,
    standardized_value double precision NOT NULL,
    industry_neutral_value double precision,
    preprocessing_version text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (research_run_id, factor_code, ts_code, snapshot_date),
    CHECK (report_period <= snapshot_date),
    CHECK (report_known_at <= snapshot_date),
    CHECK (prior_report_period < report_period),
    CHECK (prior_report_known_at <= snapshot_date),
    CHECK (signal_available_date > snapshot_date)
);

CREATE INDEX IF NOT EXISTS fundamental_candidate_snapshot_lookup_idx
    ON fundamental_factor_candidate_snapshot(
        research_run_id, factor_code, snapshot_date, ts_code
    );

CREATE TABLE IF NOT EXISTS fundamental_factor_cost_backtest_run (
    id uuid PRIMARY KEY,
    source_research_run_id uuid NOT NULL
        REFERENCES fundamental_factor_research_run(id),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    backtest_version text NOT NULL,
    cost_configuration jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    production_scoring_changed boolean NOT NULL DEFAULT false,
    automatic_execution_allowed boolean NOT NULL DEFAULT false,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (
        evaluation_start < evaluation_end
        AND production_scoring_changed = false
        AND automatic_execution_allowed = false
    )
);

CREATE TABLE IF NOT EXISTS fundamental_factor_cost_backtest_period (
    backtest_run_id uuid NOT NULL REFERENCES fundamental_factor_cost_backtest_run(id),
    factor_code text NOT NULL
        REFERENCES fundamental_factor_candidate_definition(factor_code),
    snapshot_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    position_count integer NOT NULL CHECK (position_count > 0),
    gross_return numeric(30, 12) NOT NULL,
    turnover numeric(20, 12) NOT NULL CHECK (turnover >= 0 AND turnover <= 1),
    transaction_cost_rate numeric(20, 12) NOT NULL CHECK (
        transaction_cost_rate >= 0
    ),
    transaction_cost_cny numeric(30, 4) NOT NULL CHECK (
        transaction_cost_cny >= 0
    ),
    net_return numeric(30, 12) NOT NULL,
    cumulative_net_value numeric(30, 12) NOT NULL CHECK (
        cumulative_net_value >= 0
    ),
    drawdown numeric(30, 12) NOT NULL CHECK (drawdown <= 0),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (backtest_run_id, factor_code, snapshot_date),
    CHECK (evaluation_available_date > snapshot_date)
);

CREATE TABLE IF NOT EXISTS fundamental_factor_cost_backtest_summary (
    backtest_run_id uuid NOT NULL REFERENCES fundamental_factor_cost_backtest_run(id),
    factor_code text NOT NULL
        REFERENCES fundamental_factor_candidate_definition(factor_code),
    observation_periods integer NOT NULL CHECK (observation_periods >= 0),
    gross_compound_return numeric(30, 12),
    net_compound_return numeric(30, 12),
    maximum_drawdown numeric(30, 12),
    average_turnover numeric(20, 12),
    total_transaction_cost_cny numeric(30, 4),
    positive_net_period_ratio numeric(20, 12),
    point_in_time_violation_count bigint NOT NULL DEFAULT 0,
    lineage_gap_count bigint NOT NULL DEFAULT 0,
    evidence_status text NOT NULL CHECK (
        evidence_status IN ('not_ready', 'evidence_ready')
    ),
    reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    production_scoring_changed boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (backtest_run_id, factor_code),
    CHECK (production_scoring_changed = false)
);

COMMENT ON TABLE fundamental_factor_candidate_definition IS
    'Standardized research candidates only. Production weight, ranking and automatic execution remain disabled.';

COMMENT ON TABLE fundamental_factor_candidate_snapshot IS
    'Auditable MAD winsorized, Z-Score standardized and SW2021 industry-neutral PIT evidence.';

COMMENT ON TABLE fundamental_factor_cost_backtest_run IS
    'Independent equal-weight Top50 research proxy with explicit costs; never changes production ranking or trading.';
