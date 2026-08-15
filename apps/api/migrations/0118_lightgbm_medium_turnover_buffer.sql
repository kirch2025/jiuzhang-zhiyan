CREATE TABLE IF NOT EXISTS backtest_medium_turnover_comparison_batch (
    id uuid PRIMARY KEY,
    comparison_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_model_comparison_batch_id uuid NOT NULL
        REFERENCES backtest_model_comparison_batch(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    baseline_backtest_run_id uuid NOT NULL REFERENCES backtest_run(id),
    candidate_backtest_run_id uuid REFERENCES backtest_run(id),
    candidate_strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    registered_contract jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
    assessment text CHECK (
        assessment IN ('promising', 'mixed', 'rejected', 'invalid')
    ),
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

CREATE INDEX IF NOT EXISTS backtest_medium_turnover_comparison_latest_idx
    ON backtest_medium_turnover_comparison_batch(completed_at DESC);

CREATE TABLE IF NOT EXISTS backtest_medium_turnover_rebalance_audit (
    batch_id uuid NOT NULL REFERENCES backtest_medium_turnover_comparison_batch(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    entry_rank integer NOT NULL CHECK (entry_rank = 30),
    retention_rank integer NOT NULL CHECK (retention_rank = 60),
    baseline_selected_count integer NOT NULL CHECK (baseline_selected_count = 30),
    candidate_selected_count integer NOT NULL CHECK (candidate_selected_count = 30),
    overlap_count integer NOT NULL CHECK (overlap_count BETWEEN 0 AND 30),
    buffered_retention_count integer NOT NULL
        CHECK (buffered_retention_count BETWEEN 0 AND 30),
    forced_exit_count integer NOT NULL CHECK (forced_exit_count BETWEEN 0 AND 30),
    baseline_selected_codes jsonb NOT NULL,
    candidate_selected_codes jsonb NOT NULL,
    raw_model_ranking_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_ranking_changed = false),
    known_at timestamptz NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, signal_trade_date),
    CHECK (execution_trade_date > signal_trade_date),
    CHECK (known_at::date >= signal_trade_date)
);

CREATE OR REPLACE FUNCTION reject_medium_turnover_audit_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'medium turnover rebalance evidence is append-only';
END
$$;

DROP TRIGGER IF EXISTS backtest_medium_turnover_rebalance_append_only
    ON backtest_medium_turnover_rebalance_audit;
CREATE TRIGGER backtest_medium_turnover_rebalance_append_only
BEFORE UPDATE OR DELETE ON backtest_medium_turnover_rebalance_audit
FOR EACH ROW EXECUTE FUNCTION reject_medium_turnover_audit_mutation();

COMMENT ON TABLE backtest_medium_turnover_comparison_batch IS
    'Preregistered V1.4 LightGBM Top30-entry/Top60-retention historical replay. It never changes model scores, promotes a model or authorizes trading.';
COMMENT ON TABLE backtest_medium_turnover_rebalance_audit IS
    'Immutable per-rebalance membership evidence for the medium-horizon turnover buffer candidate.';
