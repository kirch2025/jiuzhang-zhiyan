CREATE TABLE IF NOT EXISTS backtest_model_portfolio_attribution_snapshot (
    batch_id uuid NOT NULL REFERENCES backtest_model_comparison_batch(id),
    diagnostic_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('evidence_ready', 'rejected')),
    evidence_fingerprint char(64) NOT NULL,
    diagnostic jsonb NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, diagnostic_version)
);

CREATE INDEX IF NOT EXISTS backtest_model_portfolio_attribution_latest_idx
    ON backtest_model_portfolio_attribution_snapshot(calculated_at DESC);

COMMENT ON TABLE backtest_model_portfolio_attribution_snapshot IS
    'Immutable attribution of model ranking transmission through industry, beta, cash and costs; never changes ranking, promotion or execution.';
