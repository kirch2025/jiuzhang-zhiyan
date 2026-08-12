CREATE TABLE IF NOT EXISTS backtest_port_beta_exposure_diagnostic_snapshot (
    id uuid PRIMARY KEY,
    diagnostic_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_port_beta_batch_id uuid NOT NULL
        REFERENCES backtest_port_beta_comparison_batch(id),
    source_model_comparison_batch_id uuid NOT NULL
        REFERENCES backtest_model_comparison_batch(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    source_backtest_run_id uuid NOT NULL REFERENCES backtest_run(id),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    signal_date_count integer NOT NULL DEFAULT 0 CHECK (signal_date_count >= 0),
    diagnostic jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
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

CREATE INDEX IF NOT EXISTS backtest_port_beta_exposure_diagnostic_latest_idx
    ON backtest_port_beta_exposure_diagnostic_snapshot(completed_at DESC);

COMMENT ON TABLE backtest_port_beta_exposure_diagnostic_snapshot IS
    'Read-only Top30/Top60/Top120/full LightGBM beta exposure diagnostic; never changes model scores, ranking, portfolio membership or trading state.';
