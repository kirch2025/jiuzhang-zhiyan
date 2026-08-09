CREATE TABLE IF NOT EXISTS backtest_diagnostic_snapshot (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    diagnostic_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('evidence_ready', 'rejected')),
    performance_assessment text NOT NULL CHECK (
        performance_assessment IN ('positive_evidence', 'negative_evidence', 'mixed')
    ),
    evidence_fingerprint char(64) NOT NULL,
    diagnostic jsonb NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, diagnostic_version)
);

CREATE INDEX IF NOT EXISTS backtest_diagnostic_snapshot_latest_idx
    ON backtest_diagnostic_snapshot(calculated_at DESC);

COMMENT ON TABLE backtest_diagnostic_snapshot IS
    'Immutable evidence-grounded diagnostics; not model tuning or trade authorization.';
