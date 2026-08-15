CREATE TABLE IF NOT EXISTS model_v15_label_experiment (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES sync_job(id),
    base_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    base_model_version text NOT NULL,
    base_artifact_checksum char(64) NOT NULL,
    candidate_model_version text NOT NULL,
    experiment_code text NOT NULL,
    label_protocol_version text NOT NULL,
    label_definition jsonb NOT NULL,
    feature_schema jsonb NOT NULL,
    fixed_hyperparameters jsonb NOT NULL,
    split_contract jsonb NOT NULL,
    frozen_input_fingerprint char(64) NOT NULL,
    only_changed_variable text NOT NULL
        CHECK (only_changed_variable='20d_cross_section_relevance_label'),
    status text NOT NULL CHECK (
        status IN ('queued', 'running', 'succeeded', 'failed')
    ),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    metrics jsonb,
    performance_scorecard jsonb,
    feature_importance jsonb,
    artifact_format text,
    artifact_payload bytea,
    artifact_checksum char(64),
    result_summary jsonb,
    evidence_fingerprint char(64),
    error_message text,
    requested_by text NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    completed_at timestamptz,
    may_replace_champion boolean NOT NULL DEFAULT false
        CHECK (may_replace_champion=false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed=false),
    UNIQUE (base_model_run_id, label_protocol_version)
);

CREATE INDEX IF NOT EXISTS model_v15_label_experiment_latest_idx
    ON model_v15_label_experiment(requested_at DESC);

CREATE TABLE IF NOT EXISTS model_artifact_forward_review_plan (
    id uuid PRIMARY KEY,
    source_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    model_version text NOT NULL,
    artifact_checksum char(64) NOT NULL,
    plan_version text NOT NULL,
    signal_available_date date NOT NULL,
    window_trade_days integer NOT NULL CHECK (window_trade_days=20),
    required_window_count integer NOT NULL CHECK (required_window_count=3),
    windows jsonb NOT NULL,
    resolved_calendar_through date,
    status text NOT NULL CHECK (
        status IN ('awaiting_observations', 'eligible_to_run', 'completed')
    ),
    binding_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    automatic_promotion_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_promotion_allowed=false),
    UNIQUE (artifact_checksum, plan_version)
);

CREATE TABLE IF NOT EXISTS model_top30_disagreement_snapshot (
    id uuid PRIMARY KEY,
    source_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    inference_run_id uuid NOT NULL REFERENCES model_research_inference_run(id),
    factor_trade_date date NOT NULL,
    diagnostic_version text NOT NULL,
    item_count integer NOT NULL CHECK (item_count >= 0),
    summary jsonb NOT NULL,
    items jsonb NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ranking_changed boolean NOT NULL DEFAULT false
        CHECK (ranking_changed=false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed=false),
    UNIQUE (inference_run_id, diagnostic_version)
);

CREATE OR REPLACE FUNCTION deny_model_v15_snapshot_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'model V1.5 planning snapshots are append-only';
END;
$$;

DROP TRIGGER IF EXISTS model_artifact_forward_review_plan_append_only
    ON model_artifact_forward_review_plan;
CREATE TRIGGER model_artifact_forward_review_plan_append_only
BEFORE UPDATE OR DELETE ON model_artifact_forward_review_plan
FOR EACH ROW EXECUTE FUNCTION deny_model_v15_snapshot_mutation();

DROP TRIGGER IF EXISTS model_top30_disagreement_snapshot_append_only
    ON model_top30_disagreement_snapshot;
CREATE TRIGGER model_top30_disagreement_snapshot_append_only
BEFORE UPDATE OR DELETE ON model_top30_disagreement_snapshot
FOR EACH ROW EXECUTE FUNCTION deny_model_v15_snapshot_mutation();

COMMENT ON TABLE model_v15_label_experiment IS
    'One-variable LightGBM V1.5 candidate: only the 20-day cross-sectional relevance label may differ from frozen V1.4.';
COMMENT ON TABLE model_artifact_forward_review_plan IS
    'Three prospective non-overlapping 20-trading-day windows bound to one exact V1.4 artifact checksum.';
COMMENT ON TABLE model_top30_disagreement_snapshot IS
    'Immutable LightGBM versus XGBoost Top30 exposure disagreement diagnostic; it never changes ranking.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT, UPDATE ON model_v15_label_experiment TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_artifact_forward_review_plan TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_top30_disagreement_snapshot TO jiuzhang_app;
    END IF;
END
$$;
