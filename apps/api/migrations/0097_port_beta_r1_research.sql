CREATE TABLE IF NOT EXISTS backtest_beta_constraint_audit (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    lookback_trade_days integer NOT NULL CHECK (lookback_trade_days BETWEEN 20 AND 252),
    minimum_observations integer NOT NULL CHECK (minimum_observations BETWEEN 20 AND 252),
    candidate_pool_size integer NOT NULL CHECK (candidate_pool_size BETWEEN 30 AND 100),
    evidence_security_count integer NOT NULL CHECK (evidence_security_count >= 0),
    baseline_portfolio_beta numeric(30, 12),
    candidate_portfolio_beta numeric(30, 12),
    beta_floor numeric(30, 12) NOT NULL,
    replacement_count integer NOT NULL CHECK (replacement_count >= 0),
    constraint_satisfied boolean NOT NULL,
    selected_codes jsonb NOT NULL,
    replacement_pairs jsonb NOT NULL,
    known_at timestamptz NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, signal_trade_date),
    CHECK (execution_trade_date > signal_trade_date),
    CHECK (known_at::date >= signal_trade_date)
);

CREATE INDEX IF NOT EXISTS backtest_beta_constraint_audit_latest_idx
    ON backtest_beta_constraint_audit(run_id, signal_trade_date DESC);

CREATE TABLE IF NOT EXISTS backtest_port_beta_comparison_batch (
    id uuid PRIMARY KEY,
    comparison_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_model_comparison_batch_id uuid NOT NULL
        REFERENCES backtest_model_comparison_batch(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    baseline_backtest_run_id uuid NOT NULL REFERENCES backtest_run(id),
    candidate_backtest_run_id uuid REFERENCES backtest_run(id),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    candidate_strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    registered_contract jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
    assessment text CHECK (assessment IN ('promising', 'mixed', 'invalid')),
    model_parameter_changed boolean NOT NULL DEFAULT false
        CHECK (model_parameter_changed = false),
    ranking_changed boolean NOT NULL DEFAULT false
        CHECK (ranking_changed = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (evaluation_start < evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_port_beta_comparison_latest_idx
    ON backtest_port_beta_comparison_batch(completed_at DESC);

COMMENT ON TABLE backtest_beta_constraint_audit IS
    'T-1 trailing-beta evidence and minimal rank-preserving substitutions for PORT-BETA-R1.';
COMMENT ON TABLE backtest_port_beta_comparison_batch IS
    'Single-variable research comparison. It does not tune models, change scores, promote a model or authorize trading.';
