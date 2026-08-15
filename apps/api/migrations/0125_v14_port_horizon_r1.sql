CREATE TABLE IF NOT EXISTS backtest_v14_horizon_comparison (
    id uuid PRIMARY KEY,
    comparison_version text NOT NULL,
    rule_code text NOT NULL CHECK (rule_code = 'PORT-HORIZON-R1'),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_attribution_snapshot_id uuid NOT NULL
        REFERENCES model_v14_economic_attribution_snapshot(id),
    source_model_comparison_batch_id uuid NOT NULL
        REFERENCES backtest_model_comparison_batch(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    baseline_backtest_run_id uuid NOT NULL REFERENCES backtest_run(id),
    candidate_backtest_run_id uuid REFERENCES backtest_run(id),
    candidate_strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    only_changed_variable text NOT NULL
        CHECK (only_changed_variable = 'rebalance_trade_days_10_to_20'),
    registered_contract jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
    assessment text CHECK (
        assessment IN ('promising', 'mixed', 'rejected', 'invalid')
    ),
    training_performed boolean NOT NULL DEFAULT false
        CHECK (training_performed = false),
    model_parameter_changed boolean NOT NULL DEFAULT false
        CHECK (model_parameter_changed = false),
    raw_model_score_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_score_changed = false),
    raw_model_ranking_changed boolean NOT NULL DEFAULT false
        CHECK (raw_model_ranking_changed = false),
    portfolio_rule_changed boolean NOT NULL DEFAULT true
        CHECK (portfolio_rule_changed = true),
    parameter_search_performed boolean NOT NULL DEFAULT false
        CHECK (parameter_search_performed = false),
    model_promotion_authorized boolean NOT NULL DEFAULT false
        CHECK (model_promotion_authorized = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (evaluation_start < evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_v14_horizon_comparison_latest_idx
    ON backtest_v14_horizon_comparison(completed_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS backtest_v14_horizon_comparison_success_idx
    ON backtest_v14_horizon_comparison(
        source_attribution_snapshot_id, comparison_version
    ) WHERE status = 'succeeded';

CREATE TABLE IF NOT EXISTS backtest_v14_horizon_window_evidence (
    comparison_id uuid NOT NULL REFERENCES backtest_v14_horizon_comparison(id),
    sequence_number integer NOT NULL CHECK (sequence_number IN (1, 2)),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    observation_days integer NOT NULL CHECK (observation_days >= 50),
    baseline_active_return numeric(30, 12) NOT NULL,
    candidate_active_return numeric(30, 12) NOT NULL,
    active_return_delta numeric(30, 12) NOT NULL,
    baseline_maximum_drawdown numeric(30, 12) NOT NULL,
    candidate_maximum_drawdown numeric(30, 12) NOT NULL,
    maximum_drawdown_delta numeric(30, 12) NOT NULL,
    benchmark_path_identical boolean NOT NULL CHECK (benchmark_path_identical = true),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (comparison_id, sequence_number),
    CHECK (evaluation_start <= evaluation_end)
);

CREATE OR REPLACE FUNCTION reject_v14_horizon_terminal_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'DELETE' OR OLD.status IN ('succeeded', 'failed') THEN
        RAISE EXCEPTION 'PORT-HORIZON-R1 terminal evidence is immutable';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS backtest_v14_horizon_terminal_immutable
    ON backtest_v14_horizon_comparison;
CREATE TRIGGER backtest_v14_horizon_terminal_immutable
BEFORE UPDATE OR DELETE ON backtest_v14_horizon_comparison
FOR EACH ROW EXECUTE FUNCTION reject_v14_horizon_terminal_mutation();

CREATE OR REPLACE FUNCTION reject_v14_horizon_window_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'PORT-HORIZON-R1 window evidence is append-only';
END
$$;

DROP TRIGGER IF EXISTS backtest_v14_horizon_window_append_only
    ON backtest_v14_horizon_window_evidence;
CREATE TRIGGER backtest_v14_horizon_window_append_only
BEFORE UPDATE OR DELETE ON backtest_v14_horizon_window_evidence
FOR EACH ROW EXECUTE FUNCTION reject_v14_horizon_window_mutation();

COMMENT ON TABLE backtest_v14_horizon_comparison IS
    'Preregistered V1.4 Top30 historical comparison changing only rebalance cadence from 10 to 20 trade days; never trains, promotes or trades.';
COMMENT ON TABLE backtest_v14_horizon_window_evidence IS
    'Immutable two-window historical replay evidence for PORT-HORIZON-R1; it is diagnostic and not sealed forward evidence.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jiuzhang_app') THEN
        GRANT SELECT, INSERT, UPDATE ON backtest_v14_horizon_comparison TO jiuzhang_app;
        GRANT SELECT, INSERT ON backtest_v14_horizon_window_evidence TO jiuzhang_app;
    END IF;
END
$$;
