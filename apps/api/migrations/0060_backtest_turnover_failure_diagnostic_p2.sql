CREATE TABLE IF NOT EXISTS backtest_turnover_diagnostic_snapshot (
    comparison_batch_id uuid NOT NULL REFERENCES backtest_turnover_comparison_batch(id),
    diagnostic_version text NOT NULL,
    target_sequences jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('evidence_ready', 'failed')),
    assessment text NOT NULL CHECK (
        assessment IN (
            'retention_drag_dominant',
            'state_dependent_retention_drag',
            'execution_or_cost_dominant',
            'insufficient_evidence'
        )
    ),
    diagnostic jsonb NOT NULL,
    evidence_boundaries jsonb NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (comparison_batch_id, diagnostic_version),
    CHECK (jsonb_typeof(target_sequences)='array'),
    CHECK (evidence_boundaries @> '{"parameter_tuning_performed": false}'::jsonb),
    CHECK (evidence_boundaries @> '{"model_upgrade_performed": false}'::jsonb)
);

COMMENT ON TABLE backtest_turnover_diagnostic_snapshot IS
    'Immutable ex-post diagnosis of TURN-R1 failed windows; proxies never feed signals.';
