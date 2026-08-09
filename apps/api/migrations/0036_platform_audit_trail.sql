CREATE TABLE IF NOT EXISTS platform_audit_event (
    id bigserial PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE,
    occurred_at timestamptz NOT NULL,
    actor_user_id uuid REFERENCES app_user(id) ON DELETE SET NULL,
    username text,
    role_code text,
    category text NOT NULL CHECK (
        category IN ('configuration', 'data', 'research', 'gate', 'ai', 'security')
    ),
    action text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('succeeded', 'failed', 'denied')),
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    method text NOT NULL,
    path text NOT NULL,
    status_code integer NOT NULL,
    duration_ms numeric(14, 2) NOT NULL CHECK (duration_ms >= 0),
    client_host text,
    target_type text,
    target_id text,
    data_cutoff date,
    run_id uuid,
    model_version text,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    payload_json text NOT NULL,
    previous_hash char(64),
    event_hash char(64) NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS platform_audit_event_occurred_idx
    ON platform_audit_event(occurred_at DESC);

CREATE INDEX IF NOT EXISTS platform_audit_event_category_outcome_idx
    ON platform_audit_event(category, outcome, occurred_at DESC);

CREATE INDEX IF NOT EXISTS platform_audit_event_actor_idx
    ON platform_audit_event(username, occurred_at DESC);

CREATE INDEX IF NOT EXISTS platform_audit_event_run_idx
    ON platform_audit_event(run_id, occurred_at DESC)
    WHERE run_id IS NOT NULL;

CREATE OR REPLACE FUNCTION deny_platform_audit_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'platform_audit_event is append-only';
END;
$$;

DROP TRIGGER IF EXISTS platform_audit_event_append_only ON platform_audit_event;
CREATE TRIGGER platform_audit_event_append_only
BEFORE UPDATE OR DELETE ON platform_audit_event
FOR EACH ROW EXECUTE FUNCTION deny_platform_audit_mutation();

