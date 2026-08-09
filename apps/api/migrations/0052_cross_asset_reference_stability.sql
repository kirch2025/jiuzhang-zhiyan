CREATE TABLE IF NOT EXISTS cross_asset_reference_observation (
    observed_on date PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES sync_job(id),
    status text NOT NULL,
    futures_history_count integer NOT NULL,
    futures_active_count integer NOT NULL,
    hk_listed_count integer NOT NULL,
    fx_instrument_count integer NOT NULL,
    rejected_count integer NOT NULL DEFAULT 0,
    hard_violation_count integer NOT NULL DEFAULT 0,
    futures_change_ratio numeric(18, 8),
    hk_change_ratio numeric(18, 8),
    fx_change_ratio numeric(18, 8),
    futures_exchanges jsonb NOT NULL DEFAULT '{}'::jsonb,
    hk_markets jsonb NOT NULL DEFAULT '{}'::jsonb,
    fx_classes jsonb NOT NULL DEFAULT '{}'::jsonb,
    snapshot_hashes jsonb NOT NULL DEFAULT '{}'::jsonb,
    issue_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (status IN ('succeeded', 'partial', 'failed')),
    CHECK (futures_history_count >= 0),
    CHECK (futures_active_count >= 0),
    CHECK (hk_listed_count >= 0),
    CHECK (fx_instrument_count >= 0),
    CHECK (rejected_count >= 0),
    CHECK (hard_violation_count >= 0)
);

CREATE INDEX IF NOT EXISTS cross_asset_reference_observation_status_idx
    ON cross_asset_reference_observation(observed_on DESC, status);

COMMENT ON TABLE cross_asset_reference_observation IS
    'Weekly governed observations for phase-2 reference universes. Five clean observations spanning at least 28 days only make the next stage eligible for manual review; they never unlock prices or trading automatically.';
