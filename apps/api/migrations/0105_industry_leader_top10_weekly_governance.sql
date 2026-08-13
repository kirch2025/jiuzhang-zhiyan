ALTER TABLE industry_leader_observation_run
    ADD COLUMN IF NOT EXISTS lifecycle_status text NOT NULL DEFAULT 'draft'
        CHECK (lifecycle_status IN ('draft', 'active', 'superseded')),
    ADD COLUMN IF NOT EXISTS effective_week_start date,
    ADD COLUMN IF NOT EXISTS activated_by text,
    ADD COLUMN IF NOT EXISTS activated_at timestamptz,
    ADD COLUMN IF NOT EXISTS activation_reason text,
    ADD COLUMN IF NOT EXISTS superseded_by uuid
        REFERENCES industry_leader_observation_run(id);

UPDATE industry_leader_observation_run
SET effective_week_start = signal_available_date
    - ((extract(isodow FROM signal_available_date)::integer - 1) * interval '1 day')
WHERE effective_week_start IS NULL;

UPDATE industry_leader_observation_run
SET lifecycle_status = 'superseded'
WHERE status = 'succeeded';

WITH latest_legacy AS (
    SELECT id
    FROM industry_leader_observation_run
    WHERE status = 'succeeded' AND readiness_status = 'research_only'
    ORDER BY as_of_date DESC, completed_at DESC NULLS LAST, started_at DESC
    LIMIT 1
)
UPDATE industry_leader_observation_run run
SET lifecycle_status = 'active',
    activated_by = COALESCE(run.activated_by, 'migration-0105'),
    activated_at = COALESCE(run.activated_at, run.completed_at, run.started_at),
    activation_reason = COALESCE(
        run.activation_reason,
        '保留最近一次历史Top6批次，直至人工启用周度Top10草稿'
    )
FROM latest_legacy
WHERE run.id = latest_legacy.id;

CREATE UNIQUE INDEX IF NOT EXISTS industry_leader_one_active_idx
    ON industry_leader_observation_run ((lifecycle_status))
    WHERE lifecycle_status = 'active';

CREATE INDEX IF NOT EXISTS industry_leader_weekly_lifecycle_idx
    ON industry_leader_observation_run(
        effective_week_start DESC, lifecycle_status, completed_at DESC
    );

COMMENT ON COLUMN industry_leader_observation_run.lifecycle_status IS
    'Weekly governance state. Draft evidence requires explicit human activation; only one batch can be active.';

COMMENT ON COLUMN industry_leader_observation_run.effective_week_start IS
    'Monday of the signal-available ISO week. Membership is frozen for this weekly observation cycle.';
