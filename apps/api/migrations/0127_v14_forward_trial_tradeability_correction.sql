ALTER TABLE model_v14_forward_trial_plan
    DROP CONSTRAINT IF EXISTS model_v14_forward_trial_plan_source_horizon_comparison_id_key;

ALTER TABLE model_v14_forward_trial_plan
    DROP CONSTRAINT IF EXISTS model_v14_forward_trial_plan_source_review_plan_id_key;

ALTER TABLE model_v14_forward_trial_plan
    DROP CONSTRAINT IF EXISTS model_v14_forward_trial_plan_source_monday_freeze_id_key;

CREATE UNIQUE INDEX IF NOT EXISTS model_v14_forward_trial_horizon_version_idx
    ON model_v14_forward_trial_plan(source_horizon_comparison_id, plan_version);

CREATE UNIQUE INDEX IF NOT EXISTS model_v14_forward_trial_review_version_idx
    ON model_v14_forward_trial_plan(source_review_plan_id, plan_version);

CREATE UNIQUE INDEX IF NOT EXISTS model_v14_forward_trial_monday_version_idx
    ON model_v14_forward_trial_plan(source_monday_freeze_id, plan_version);

ALTER TABLE model_v14_forward_trial_shadow_member
    RENAME COLUMN universe_rank TO selection_rank;

ALTER TABLE model_v14_forward_trial_shadow_member
    ADD COLUMN IF NOT EXISTS model_universe_rank integer
        CHECK (model_universe_rank > 0),
    ADD COLUMN IF NOT EXISTS tradeability_snapshot jsonb
        NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS model_v14_forward_trial_disposition (
    plan_id uuid PRIMARY KEY REFERENCES model_v14_forward_trial_plan(id),
    disposition text NOT NULL CHECK (disposition IN ('invalid', 'superseded')),
    reason text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO model_v14_forward_trial_disposition(
    plan_id, disposition, reason, created_by
)
SELECT plan.id, 'invalid',
       'Initial Top30 was taken from the unrestricted inference universe before the authoritative point-in-time tradeability gate; it must not count as forward evidence.',
       'migration-0127'
FROM model_v14_forward_trial_plan plan
WHERE plan.plan_version='jz-v14-forward-trial-v1.0'
ON CONFLICT (plan_id) DO NOTHING;

CREATE OR REPLACE FUNCTION deny_v14_forward_trial_disposition_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'V1.4 forward trial disposition is append-only';
END;
$$;

DROP TRIGGER IF EXISTS model_v14_forward_trial_disposition_append_only
    ON model_v14_forward_trial_disposition;
CREATE TRIGGER model_v14_forward_trial_disposition_append_only
BEFORE UPDATE OR DELETE ON model_v14_forward_trial_disposition
FOR EACH ROW EXECUTE FUNCTION deny_v14_forward_trial_disposition_mutation();

COMMENT ON COLUMN model_v14_forward_trial_shadow_member.selection_rank IS
    'Rank after applying the frozen point-in-time authoritative tradeability gate.';
COMMENT ON COLUMN model_v14_forward_trial_shadow_member.model_universe_rank IS
    'Original immutable V1.4 full-inference-universe rank retained for audit.';
COMMENT ON TABLE model_v14_forward_trial_disposition IS
    'Append-only invalidation or supersession record; disposed plans are excluded from current trial state.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON model_v14_forward_trial_disposition TO jiuzhang_app;
    END IF;
END
$$;
