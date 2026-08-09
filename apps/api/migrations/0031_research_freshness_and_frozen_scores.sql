CREATE TABLE IF NOT EXISTS research_advancement_run (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'noop')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0 CHECK (progress_percent BETWEEN 0 AND 100),
    target_trade_date date NOT NULL,
    prior_strategy_date date,
    factor_start date,
    base_linear_model_run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    frozen_weight_fingerprint text NOT NULL,
    factor_row_count bigint NOT NULL DEFAULT 0,
    processed_row_count bigint NOT NULL DEFAULT 0,
    score_row_count bigint NOT NULL DEFAULT 0,
    tradeability_run_id uuid REFERENCES tradeability_calculation_run(id),
    forward_advancement_run_id uuid REFERENCES forward_advancement_run(id),
    forward_shadow_run_id uuid REFERENCES forward_shadow_run(id),
    forward_account_run_id uuid REFERENCES broker_execution_run(id),
    risk_monitor_run_id uuid REFERENCES risk_monitor_run(id),
    stability_run_id uuid REFERENCES forward_stability_run(id),
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS research_advancement_run_completed_idx
    ON research_advancement_run(completed_at DESC, started_at DESC);

CREATE INDEX IF NOT EXISTS daily_linear_factor_score_run_date_idx
    ON daily_linear_factor_score(calculation_run_id, trade_date DESC);
