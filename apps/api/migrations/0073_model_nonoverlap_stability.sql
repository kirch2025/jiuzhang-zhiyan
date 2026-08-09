ALTER TABLE backtest_model_comparison_batch
    ADD COLUMN IF NOT EXISTS source_research_model_run_id uuid
        REFERENCES model_research_run(id),
    ADD COLUMN IF NOT EXISTS tradeability_run_id uuid
        REFERENCES tradeability_calculation_run(id);

CREATE INDEX IF NOT EXISTS backtest_model_comparison_contract_idx
    ON backtest_model_comparison_batch(
        source_research_model_run_id, evaluation_start, evaluation_end,
        completed_at DESC
    );

CREATE TABLE IF NOT EXISTS backtest_model_stability_batch (
    id uuid PRIMARY KEY,
    stability_version text NOT NULL,
    strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    training_data_cutoff date NOT NULL,
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    window_count integer NOT NULL CHECK (window_count BETWEEN 2 AND 8),
    succeeded_window_count integer NOT NULL DEFAULT 0
        CHECK (succeeded_window_count BETWEEN 0 AND window_count),
    assessment text CHECK (assessment IN (
        'challenger_candidate', 'mixed', 'persistent_negative', 'failed'
    )),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    model_promotion_authorized boolean NOT NULL DEFAULT false
        CHECK (model_promotion_authorized = false),
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    heartbeat_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (evaluation_start < evaluation_end),
    CHECK (training_data_cutoff < evaluation_start)
);

CREATE TABLE IF NOT EXISTS backtest_model_stability_window (
    batch_id uuid NOT NULL REFERENCES backtest_model_stability_batch(id),
    sequence_number integer NOT NULL CHECK (sequence_number > 0),
    evaluation_period text NOT NULL CHECK (evaluation_period IN ('validation', 'test')),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    trade_day_count integer NOT NULL CHECK (trade_day_count BETWEEN 60 AND 120),
    comparison_batch_id uuid NOT NULL UNIQUE
        REFERENCES backtest_model_comparison_batch(id),
    reused_existing_comparison boolean NOT NULL DEFAULT false,
    metrics jsonb NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, sequence_number),
    CHECK (evaluation_start < evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_model_stability_latest_idx
    ON backtest_model_stability_batch(completed_at DESC)
    WHERE status = 'succeeded';

COMMENT ON TABLE backtest_model_stability_batch IS
    'Bounded non-overlapping frozen-artifact challenger stability evidence; never authorizes promotion or trading.';
COMMENT ON TABLE backtest_model_stability_window IS
    'One fixed validation/test window linked to a same-cost three-model comparison batch.';
