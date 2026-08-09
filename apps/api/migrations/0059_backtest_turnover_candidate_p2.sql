CREATE TABLE IF NOT EXISTS backtest_proposal_decision (
    id uuid PRIMARY KEY,
    proposal_id uuid NOT NULL UNIQUE REFERENCES backtest_research_proposal(id),
    decision_status text NOT NULL CHECK (
        decision_status IN ('approved_for_research', 'rejected')
    ),
    approved_rule_code text,
    candidate_strategy_version_id uuid REFERENCES backtest_strategy_version(id),
    decision_evidence jsonb NOT NULL,
    governance jsonb NOT NULL,
    decision_fingerprint char(64) NOT NULL,
    decided_by text NOT NULL,
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (governance @> '{"automatic_execution": false}'::jsonb),
    CHECK (governance @> '{"live_trade_authorized": false}'::jsonb),
    CHECK (
        decision_status <> 'approved_for_research'
        OR (
            approved_rule_code IS NOT NULL
            AND candidate_strategy_version_id IS NOT NULL
        )
    )
);

CREATE TABLE IF NOT EXISTS backtest_turnover_comparison_batch (
    id uuid PRIMARY KEY,
    comparison_version text NOT NULL,
    proposal_decision_id uuid NOT NULL REFERENCES backtest_proposal_decision(id),
    baseline_stability_batch_id uuid NOT NULL REFERENCES backtest_stability_batch(id),
    candidate_strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    assessment text CHECK (
        assessment IN ('historical_candidate', 'historical_rejected')
    ),
    window_count integer NOT NULL CHECK (window_count BETWEEN 1 AND 14),
    succeeded_window_count integer NOT NULL DEFAULT 0 CHECK (
        succeeded_window_count BETWEEN 0 AND 14
    ),
    historical_acceptance_passed boolean,
    shadow_acceptance_passed boolean NOT NULL DEFAULT false,
    overall_acceptance_passed boolean NOT NULL DEFAULT false,
    evidence_fingerprint char(64),
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_summary text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    heartbeat_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (overall_acceptance_passed = false)
);

CREATE TABLE IF NOT EXISTS backtest_turnover_comparison_window (
    batch_id uuid NOT NULL REFERENCES backtest_turnover_comparison_batch(id),
    sequence_number integer NOT NULL CHECK (sequence_number BETWEEN 1 AND 14),
    evaluation_period text NOT NULL CHECK (
        evaluation_period IN ('validation', 'test')
    ),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    baseline_run_id uuid NOT NULL REFERENCES backtest_run(id),
    candidate_run_id uuid NOT NULL REFERENCES backtest_run(id),
    metrics jsonb NOT NULL,
    PRIMARY KEY (batch_id, sequence_number),
    UNIQUE (batch_id, candidate_run_id),
    CHECK (evaluation_start < evaluation_end)
);

CREATE INDEX IF NOT EXISTS backtest_turnover_comparison_latest_idx
    ON backtest_turnover_comparison_batch(completed_at DESC)
    WHERE status='succeeded';

COMMENT ON TABLE backtest_proposal_decision IS
    'Append-only user-directed proposal decision; research approval never authorizes live trading.';
COMMENT ON TABLE backtest_turnover_comparison_batch IS
    'Bounded same-window TURN-R1 versus 2.0 comparison with future shadow gate kept closed.';
