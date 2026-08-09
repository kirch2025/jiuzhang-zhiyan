CREATE TABLE IF NOT EXISTS backtest_stability_batch (
    id uuid PRIMARY KEY,
    stability_version text NOT NULL,
    strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    source_model_run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    tradeability_run_id uuid NOT NULL REFERENCES tradeability_calculation_run(id),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    assessment text CHECK (
        assessment IN ('persistent_negative', 'unstable', 'positive_candidate')
    ),
    target_trade_days integer NOT NULL CHECK (
        target_trade_days BETWEEN 60 AND 120
    ),
    window_count integer NOT NULL DEFAULT 0 CHECK (window_count BETWEEN 0 AND 14),
    succeeded_window_count integer NOT NULL DEFAULT 0 CHECK (
        succeeded_window_count BETWEEN 0 AND 14
    ),
    evidence_fingerprint char(64),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_summary text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    heartbeat_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS backtest_stability_window (
    batch_id uuid NOT NULL REFERENCES backtest_stability_batch(id),
    sequence_number integer NOT NULL CHECK (sequence_number BETWEEN 1 AND 14),
    evaluation_period text NOT NULL CHECK (
        evaluation_period IN ('validation', 'test')
    ),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    trade_day_count integer NOT NULL CHECK (trade_day_count BETWEEN 60 AND 120),
    backtest_run_id uuid NOT NULL REFERENCES backtest_run(id),
    reused_existing_run boolean NOT NULL,
    metrics jsonb NOT NULL,
    PRIMARY KEY (batch_id, sequence_number),
    UNIQUE (batch_id, backtest_run_id),
    CHECK (evaluation_start < evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_stability_batch_latest_idx
    ON backtest_stability_batch(completed_at DESC)
    WHERE status='succeeded';

COMMENT ON TABLE backtest_stability_batch IS
    'Fixed-parameter, non-overlapping post-train stability evidence; never tunes models.';
