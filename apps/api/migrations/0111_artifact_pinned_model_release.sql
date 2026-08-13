ALTER TABLE model_research_artifact
    DROP CONSTRAINT IF EXISTS model_research_artifact_lifecycle_status_check;

ALTER TABLE model_research_artifact
    ADD CONSTRAINT model_research_artifact_lifecycle_status_check
    CHECK (lifecycle_status IN ('research_candidate', 'released', 'retired'));

ALTER TABLE model_research_artifact
    DROP CONSTRAINT IF EXISTS model_research_artifact_release_identity_key;

ALTER TABLE model_research_artifact
    ADD CONSTRAINT model_research_artifact_release_identity_key
    UNIQUE (run_id, algorithm_code, artifact_checksum);

ALTER TABLE production_release_pointer
    ADD COLUMN IF NOT EXISTS model_run_id uuid,
    ADD COLUMN IF NOT EXISTS algorithm_code text,
    ADD COLUMN IF NOT EXISTS artifact_checksum text;

WITH downgraded AS (
    UPDATE research_asset
    SET lifecycle_status='observing',
        production_impact=false,
        conclusion_summary='模型轨道仅表示研究政策；生产排序必须绑定具体已发布制品',
        updated_at=clock_timestamp()
    WHERE asset_key='model-track:lightgbm_lambdarank'
      AND lifecycle_status='released'
    RETURNING id
)
INSERT INTO research_asset_event(
    asset_id, event_type, previous_status, current_status, reason, actor
)
SELECT id, 'status_changed', 'released', 'observing',
       '撤销未绑定具体模型制品的通用轨道发布', 'migration-0111'
FROM downgraded;

DELETE FROM production_release_pointer
WHERE release_slot='primary_selection_model'
  AND (
      model_run_id IS NULL
      OR algorithm_code IS NULL
      OR artifact_checksum IS NULL
  );

ALTER TABLE production_release_pointer
    DROP CONSTRAINT IF EXISTS production_release_pointer_model_pin_all_or_none;

ALTER TABLE production_release_pointer
    ADD CONSTRAINT production_release_pointer_model_pin_all_or_none
    CHECK (
        (model_run_id IS NULL AND algorithm_code IS NULL AND artifact_checksum IS NULL)
        OR
        (model_run_id IS NOT NULL AND algorithm_code IS NOT NULL AND artifact_checksum IS NOT NULL)
    );

ALTER TABLE production_release_pointer
    DROP CONSTRAINT IF EXISTS production_release_pointer_primary_model_pin_required;

ALTER TABLE production_release_pointer
    ADD CONSTRAINT production_release_pointer_primary_model_pin_required
    CHECK (
        release_slot <> 'primary_selection_model'
        OR (
            model_run_id IS NOT NULL
            AND algorithm_code IS NOT NULL
            AND artifact_checksum IS NOT NULL
        )
    );

ALTER TABLE production_release_pointer
    DROP CONSTRAINT IF EXISTS production_release_pointer_model_artifact_fkey;

ALTER TABLE production_release_pointer
    ADD CONSTRAINT production_release_pointer_model_artifact_fkey
    FOREIGN KEY (model_run_id, algorithm_code, artifact_checksum)
    REFERENCES model_research_artifact(run_id, algorithm_code, artifact_checksum);

CREATE OR REPLACE FUNCTION validate_model_release_pointer()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    artifact_status text;
    target_status text;
    target_production_impact boolean;
BEGIN
    IF NEW.release_slot <> 'primary_selection_model' THEN
        RETURN NEW;
    END IF;
    SELECT lifecycle_status
    INTO artifact_status
    FROM model_research_artifact
    WHERE run_id=NEW.model_run_id
      AND algorithm_code=NEW.algorithm_code
      AND artifact_checksum=NEW.artifact_checksum;
    SELECT lifecycle_status, production_impact
    INTO target_status, target_production_impact
    FROM research_asset
    WHERE id=NEW.target_asset_id;
    IF artifact_status IS DISTINCT FROM 'released' THEN
        RAISE EXCEPTION 'Primary model release must pin a released model artifact';
    END IF;
    IF target_status IS DISTINCT FROM 'released' OR target_production_impact IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'Primary model release asset must be released for production impact';
    END IF;
    IF NEW.automatic_promotion OR NEW.automatic_execution_allowed THEN
        RAISE EXCEPTION 'Primary model release cannot authorize automatic promotion or execution';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS production_release_pointer_model_guard
    ON production_release_pointer;
CREATE TRIGGER production_release_pointer_model_guard
BEFORE INSERT OR UPDATE ON production_release_pointer
FOR EACH ROW EXECUTE FUNCTION validate_model_release_pointer();

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        REVOKE INSERT, UPDATE, DELETE, TRUNCATE
        ON production_release_pointer FROM jiuzhang_app;
    END IF;
END
$$;

COMMENT ON COLUMN production_release_pointer.model_run_id IS
    'Exact governed model run pinned by a model release; recency is never a release policy.';
COMMENT ON COLUMN production_release_pointer.artifact_checksum IS
    'Exact immutable model artifact checksum required for production model consumption.';
COMMENT ON TABLE model_research_artifact IS
    'Reloadable native model artifacts. Research candidates remain isolated; only an explicit released artifact may be pinned for ranking, never automatic execution.';
