CREATE TABLE IF NOT EXISTS backtest_beta_soft_adjustment_audit (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    lookback_trade_days integer NOT NULL CHECK (lookback_trade_days = 60),
    minimum_observations integer NOT NULL CHECK (minimum_observations = 40),
    candidate_pool_size integer NOT NULL CHECK (candidate_pool_size = 60),
    target_size integer NOT NULL CHECK (target_size = 30),
    beta_blend_weight numeric(12, 8) NOT NULL CHECK (beta_blend_weight = 0.10),
    evidence_security_count integer NOT NULL CHECK (evidence_security_count >= 30),
    baseline_portfolio_beta numeric(30, 12),
    adjusted_portfolio_beta numeric(30, 12),
    overlap_count integer NOT NULL CHECK (overlap_count BETWEEN 0 AND 30),
    replacement_count integer NOT NULL CHECK (replacement_count = 30 - overlap_count),
    selected_codes jsonb NOT NULL,
    rank_evidence jsonb NOT NULL,
    raw_model_scores_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_scores_changed = false),
    raw_model_ranking_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_ranking_changed = false),
    known_at timestamptz NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, signal_trade_date),
    CHECK (execution_trade_date > signal_trade_date),
    CHECK (known_at::date >= signal_trade_date)
);

CREATE INDEX IF NOT EXISTS backtest_beta_soft_adjustment_audit_latest_idx
    ON backtest_beta_soft_adjustment_audit(run_id, signal_trade_date DESC);

CREATE TABLE IF NOT EXISTS backtest_port_beta_soft_comparison_batch (
    id uuid PRIMARY KEY,
    comparison_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_model_comparison_batch_id uuid NOT NULL
        REFERENCES backtest_model_comparison_batch(id),
    source_ablation_batch_id uuid NOT NULL REFERENCES model_lightgbm_ablation_batch(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    baseline_backtest_run_id uuid NOT NULL REFERENCES backtest_run(id),
    candidate_backtest_run_id uuid REFERENCES backtest_run(id),
    candidate_strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    registered_contract jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
    assessment text CHECK (assessment IN ('promising', 'mixed', 'rejected', 'invalid')),
    model_parameter_changed boolean NOT NULL DEFAULT false
        CHECK (model_parameter_changed = false),
    raw_model_score_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_score_changed = false),
    raw_model_ranking_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_ranking_changed = false),
    portfolio_membership_changed boolean NOT NULL DEFAULT true
        CHECK (portfolio_membership_changed = true),
    parameter_search_performed boolean NOT NULL DEFAULT false
        CHECK (parameter_search_performed = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (evaluation_start < evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_port_beta_soft_comparison_latest_idx
    ON backtest_port_beta_soft_comparison_batch(completed_at DESC);

COMMENT ON TABLE backtest_beta_soft_adjustment_audit IS
    'PIT Top60-to-Top30 audit for a fixed 90% LightGBM percentile plus 10% trailing-Beta percentile blend.';
COMMENT ON TABLE backtest_port_beta_soft_comparison_batch IS
    'Preregistered single-candidate portfolio-formation study. It does not retrain, tune, promote or authorize trading.';
