CREATE TABLE IF NOT EXISTS backtest_research_proposal (
    id uuid PRIMARY KEY,
    proposal_code text NOT NULL,
    proposal_title text NOT NULL,
    proposal_version text NOT NULL,
    proposal_category text NOT NULL CHECK (
        proposal_category IN ('market_regime_gate', 'turnover_control')
    ),
    strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    stability_batch_id uuid NOT NULL REFERENCES backtest_stability_batch(id),
    lifecycle_status text NOT NULL CHECK (
        lifecycle_status IN ('draft_review', 'approved', 'rejected', 'retired')
    ),
    hypothesis text NOT NULL,
    observed_evidence jsonb NOT NULL,
    candidate_rules jsonb NOT NULL,
    acceptance_criteria jsonb NOT NULL,
    governance jsonb NOT NULL,
    configuration_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (proposal_code, proposal_version),
    CHECK (jsonb_typeof(candidate_rules)='array'),
    CHECK (jsonb_typeof(acceptance_criteria)='array'),
    CHECK (governance @> '{"automatic_execution": false}'::jsonb),
    CHECK (governance @> '{"approval_required": true}'::jsonb)
);

CREATE INDEX IF NOT EXISTS backtest_research_proposal_lookup_idx
    ON backtest_research_proposal(
        strategy_version_id, lifecycle_status, created_at DESC
    );

COMMENT ON TABLE backtest_research_proposal IS
    'Design-only research proposals. Approval must create a new strategy version.';
