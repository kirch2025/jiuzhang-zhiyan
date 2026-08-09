CREATE TABLE IF NOT EXISTS security_master_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts_code text NOT NULL,
    symbol text NOT NULL,
    name text NOT NULL,
    area text,
    industry text,
    market text,
    exchange text NOT NULL,
    list_status text NOT NULL,
    list_date date,
    delist_date date,
    asset_class text NOT NULL,
    row_hash char(64) NOT NULL,
    valid_from timestamptz NOT NULL DEFAULT now(),
    valid_to timestamptz,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

CREATE UNIQUE INDEX IF NOT EXISTS security_master_history_active_idx
    ON security_master_history(ts_code)
    WHERE valid_to IS NULL;

CREATE INDEX IF NOT EXISTS security_master_history_pit_idx
    ON security_master_history(ts_code, valid_from DESC, valid_to);

CREATE TABLE IF NOT EXISTS security_code_alias (
    alias_code text NOT NULL,
    canonical_ts_code text NOT NULL REFERENCES security_master(ts_code),
    valid_from date,
    valid_to date,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (alias_code, canonical_ts_code),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
);

CREATE INDEX IF NOT EXISTS security_code_alias_lookup_idx
    ON security_code_alias(alias_code, valid_from, valid_to);

CREATE TABLE IF NOT EXISTS sync_checkpoint (
    dataset text NOT NULL,
    scope text NOT NULL,
    last_attempt_date date,
    last_success_date date,
    last_status text NOT NULL CHECK (
        last_status IN ('queued', 'running', 'succeeded', 'partial', 'failed')
    ),
    job_id uuid REFERENCES sync_job(id),
    batch_id uuid REFERENCES data_batch(id),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset, scope)
);

CREATE INDEX IF NOT EXISTS data_batch_dataset_range_idx
    ON data_batch(dataset, requested_start, requested_end, status);

CREATE INDEX IF NOT EXISTS sync_job_requested_idx
    ON sync_job(requested_at DESC);
