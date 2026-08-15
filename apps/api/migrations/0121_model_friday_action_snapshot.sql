CREATE TABLE IF NOT EXISTS model_research_freeze_snapshot (
    id uuid PRIMARY KEY,
    model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    inference_run_id uuid NOT NULL REFERENCES model_research_inference_run(id),
    algorithm_code text NOT NULL REFERENCES model_research_track(algorithm_code),
    model_version text NOT NULL,
    artifact_checksum char(64) NOT NULL,
    data_cutoff date NOT NULL,
    factor_trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    parameters jsonb NOT NULL,
    split_contract jsonb NOT NULL,
    input_fingerprint char(64) NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    freeze_reason text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    UNIQUE (model_run_id, inference_run_id, algorithm_code, artifact_checksum)
);

CREATE INDEX IF NOT EXISTS model_research_freeze_snapshot_latest_idx
    ON model_research_freeze_snapshot(factor_trade_date DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS model_promotion_gate_snapshot (
    id uuid PRIMARY KEY,
    freeze_snapshot_id uuid NOT NULL UNIQUE
        REFERENCES model_research_freeze_snapshot(id),
    gate_status text NOT NULL CHECK (
        gate_status IN ('eligible', 'observing', 'not_eligible')
    ),
    passed_count integer NOT NULL CHECK (passed_count >= 0),
    failed_count integer NOT NULL CHECK (failed_count >= 0),
    insufficient_count integer NOT NULL CHECK (insufficient_count >= 0),
    criteria jsonb NOT NULL,
    next_action text NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    automatic_release_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_release_allowed = false)
);

CREATE TABLE IF NOT EXISTS model_consensus_observation_pool (
    id uuid PRIMARY KEY,
    freeze_snapshot_id uuid NOT NULL UNIQUE
        REFERENCES model_research_freeze_snapshot(id),
    gate_snapshot_id uuid NOT NULL UNIQUE
        REFERENCES model_promotion_gate_snapshot(id),
    screener_run_id uuid NOT NULL UNIQUE REFERENCES screener_evaluation_run(id),
    as_of_date date NOT NULL,
    factor_trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    policy_version text NOT NULL,
    strict_overlap_count integer NOT NULL CHECK (strict_overlap_count >= 0),
    strict_eligible_count integer NOT NULL CHECK (strict_eligible_count >= 0),
    candidate_count integer NOT NULL CHECK (candidate_count >= 0),
    target_count integer NOT NULL CHECK (target_count BETWEEN 1 AND 10),
    top30_evidence jsonb NOT NULL,
    selection_policy jsonb NOT NULL,
    data_quality jsonb NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false)
);

CREATE INDEX IF NOT EXISTS model_consensus_observation_pool_latest_idx
    ON model_consensus_observation_pool(factor_trade_date DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS model_consensus_observation_item (
    pool_id uuid NOT NULL REFERENCES model_consensus_observation_pool(id),
    consensus_rank integer NOT NULL CHECK (consensus_rank > 0),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    lightgbm_rank integer NOT NULL CHECK (lightgbm_rank > 0),
    lightgbm_percentile numeric(12, 8) NOT NULL,
    xgboost_rank integer NOT NULL CHECK (xgboost_rank > 0),
    xgboost_percentile numeric(12, 8) NOT NULL,
    linear_rank integer NOT NULL CHECK (linear_rank > 0),
    linear_percentile numeric(12, 8) NOT NULL,
    linear_score double precision NOT NULL,
    consensus_score numeric(12, 8) NOT NULL,
    strict_top30_overlap boolean NOT NULL,
    tradeability_eligible boolean NOT NULL,
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    evidence jsonb NOT NULL,
    PRIMARY KEY (pool_id, consensus_rank),
    UNIQUE (pool_id, ts_code)
);

CREATE INDEX IF NOT EXISTS model_consensus_observation_item_security_idx
    ON model_consensus_observation_item(ts_code, pool_id);

CREATE OR REPLACE FUNCTION deny_model_action_snapshot_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'model action snapshots are append-only';
END;
$$;

DROP TRIGGER IF EXISTS model_research_freeze_snapshot_append_only
    ON model_research_freeze_snapshot;
CREATE TRIGGER model_research_freeze_snapshot_append_only
BEFORE UPDATE OR DELETE ON model_research_freeze_snapshot
FOR EACH ROW EXECUTE FUNCTION deny_model_action_snapshot_mutation();

DROP TRIGGER IF EXISTS model_promotion_gate_snapshot_append_only
    ON model_promotion_gate_snapshot;
CREATE TRIGGER model_promotion_gate_snapshot_append_only
BEFORE UPDATE OR DELETE ON model_promotion_gate_snapshot
FOR EACH ROW EXECUTE FUNCTION deny_model_action_snapshot_mutation();

DROP TRIGGER IF EXISTS model_consensus_observation_pool_append_only
    ON model_consensus_observation_pool;
CREATE TRIGGER model_consensus_observation_pool_append_only
BEFORE UPDATE OR DELETE ON model_consensus_observation_pool
FOR EACH ROW EXECUTE FUNCTION deny_model_action_snapshot_mutation();

DROP TRIGGER IF EXISTS model_consensus_observation_item_append_only
    ON model_consensus_observation_item;
CREATE TRIGGER model_consensus_observation_item_append_only
BEFORE UPDATE OR DELETE ON model_consensus_observation_item
FOR EACH ROW EXECUTE FUNCTION deny_model_action_snapshot_mutation();

COMMENT ON TABLE model_research_freeze_snapshot IS
    'Immutable personal-research freeze of one exact model artifact, split, parameter and daily inference lineage.';
COMMENT ON TABLE model_promotion_gate_snapshot IS
    'Immutable nine-criterion promotion-gap snapshot. It never authorizes automatic release.';
COMMENT ON TABLE model_consensus_observation_pool IS
    'Immutable Friday-close three-model observation pool for the next signal-available date; not an order list.';
COMMENT ON TABLE model_consensus_observation_item IS
    'Per-security frozen model ranks and research evidence. It never contains account, position, order or fill data.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON model_research_freeze_snapshot TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_promotion_gate_snapshot TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_consensus_observation_pool TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_consensus_observation_item TO jiuzhang_app;
    END IF;
END
$$;
