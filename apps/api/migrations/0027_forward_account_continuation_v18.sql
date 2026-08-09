ALTER TABLE broker_execution_run
    ADD COLUMN IF NOT EXISTS parent_broker_run_id uuid
        REFERENCES broker_execution_run(id);

ALTER TABLE broker_execution_run
    ADD COLUMN IF NOT EXISTS forward_shadow_run_id uuid
        REFERENCES forward_shadow_run(id);

ALTER TABLE broker_execution_run
    ADD COLUMN IF NOT EXISTS opening_snapshot_date date;

CREATE UNIQUE INDEX IF NOT EXISTS broker_execution_forward_shadow_unique_idx
    ON broker_execution_run(forward_shadow_run_id)
    WHERE forward_shadow_run_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS broker_execution_parent_lookup_idx
    ON broker_execution_run(parent_broker_run_id, started_at DESC)
    WHERE parent_broker_run_id IS NOT NULL;
