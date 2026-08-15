CREATE TABLE IF NOT EXISTS model_v15_acceptance_snapshot (
    id uuid PRIMARY KEY,
    experiment_id uuid NOT NULL UNIQUE REFERENCES model_v15_label_experiment(id),
    policy_version text NOT NULL,
    comparison_windows jsonb NOT NULL,
    criteria jsonb NOT NULL,
    passed_count integer NOT NULL CHECK (passed_count >= 0),
    failed_count integer NOT NULL CHECK (failed_count >= 0),
    insufficient_count integer NOT NULL CHECK (insufficient_count >= 0),
    decision text NOT NULL CHECK (
        decision IN ('accepted_for_manual_observation', 'rejected_consensus_only')
    ),
    disposition text NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    parameter_tuning_frozen boolean NOT NULL DEFAULT true
        CHECK (parameter_tuning_frozen = true),
    formal_promotion_allowed boolean NOT NULL DEFAULT false
        CHECK (formal_promotion_allowed = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false)
);

CREATE TABLE IF NOT EXISTS monday_research_freeze (
    id uuid PRIMARY KEY,
    acceptance_snapshot_id uuid NOT NULL UNIQUE
        REFERENCES model_v15_acceptance_snapshot(id),
    source_pool_id uuid NOT NULL UNIQUE REFERENCES model_consensus_observation_pool(id),
    ai_review_run_id uuid NOT NULL UNIQUE REFERENCES screener_ai_review_run(id),
    observation_date date NOT NULL,
    observation_mode text NOT NULL CHECK (
        observation_mode IN ('v15_manual_observation', 'three_model_consensus_only')
    ),
    model_versions jsonb NOT NULL,
    data_cutoffs jsonb NOT NULL,
    risk_budget jsonb NOT NULL,
    readiness jsonb NOT NULL,
    candidate_count integer NOT NULL CHECK (candidate_count BETWEEN 5 AND 8),
    evidence_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    intraday_model_changes_allowed boolean NOT NULL DEFAULT false
        CHECK (intraday_model_changes_allowed = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false)
);

CREATE TABLE IF NOT EXISTS monday_research_freeze_item (
    freeze_id uuid NOT NULL REFERENCES monday_research_freeze(id),
    observation_rank integer NOT NULL CHECK (observation_rank BETWEEN 1 AND 8),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    name text NOT NULL,
    industry text,
    selection_reason text NOT NULL,
    opposing_evidence jsonb NOT NULL,
    risk_items jsonb NOT NULL,
    data_cutoff jsonb NOT NULL,
    model_evidence jsonb NOT NULL,
    PRIMARY KEY (freeze_id, observation_rank),
    UNIQUE (freeze_id, ts_code)
);

CREATE INDEX IF NOT EXISTS monday_research_freeze_observation_idx
    ON monday_research_freeze(observation_date DESC, created_at DESC);

CREATE OR REPLACE FUNCTION deny_monday_research_freeze_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Monday acceptance and research freeze snapshots are append-only';
END;
$$;

DROP TRIGGER IF EXISTS model_v15_acceptance_snapshot_append_only
    ON model_v15_acceptance_snapshot;
CREATE TRIGGER model_v15_acceptance_snapshot_append_only
BEFORE UPDATE OR DELETE ON model_v15_acceptance_snapshot
FOR EACH ROW EXECUTE FUNCTION deny_monday_research_freeze_mutation();

DROP TRIGGER IF EXISTS monday_research_freeze_append_only
    ON monday_research_freeze;
CREATE TRIGGER monday_research_freeze_append_only
BEFORE UPDATE OR DELETE ON monday_research_freeze
FOR EACH ROW EXECUTE FUNCTION deny_monday_research_freeze_mutation();

DROP TRIGGER IF EXISTS monday_research_freeze_item_append_only
    ON monday_research_freeze_item;
CREATE TRIGGER monday_research_freeze_item_append_only
BEFORE UPDATE OR DELETE ON monday_research_freeze_item
FOR EACH ROW EXECUTE FUNCTION deny_monday_research_freeze_mutation();

COMMENT ON TABLE model_v15_acceptance_snapshot IS
    'Immutable six-criterion V1.5 versus V1.4 acceptance decision. Missing portfolio evidence fails closed.';
COMMENT ON TABLE monday_research_freeze IS
    'Immutable Monday manual-research package: model versions, data cutoffs, risk budget and readiness blockers.';
COMMENT ON TABLE monday_research_freeze_item IS
    'Five-to-eight frozen observation names with reasons, opposing evidence, risks and evidence clocks; never orders.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON model_v15_acceptance_snapshot TO jiuzhang_app;
        GRANT SELECT, INSERT ON monday_research_freeze TO jiuzhang_app;
        GRANT SELECT, INSERT ON monday_research_freeze_item TO jiuzhang_app;
    END IF;
END
$$;
