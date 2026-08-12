CREATE TABLE IF NOT EXISTS security_company_profile_snapshot (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    observed_on date NOT NULL,
    company_name text NOT NULL,
    legal_representative text,
    general_manager text,
    registered_capital_wan numeric(24, 4),
    setup_date date,
    province text,
    city text,
    website text,
    employees integer,
    main_business text,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, observed_on),
    CHECK (registered_capital_wan IS NULL OR registered_capital_wan >= 0),
    CHECK (employees IS NULL OR employees >= 0)
);

CREATE INDEX IF NOT EXISTS security_company_profile_latest_idx
    ON security_company_profile_snapshot(ts_code, observed_on DESC);

COMMENT ON TABLE security_company_profile_snapshot IS
    'Observed company-profile facts. Mutable fields such as management and employees are current-reference snapshots and must not be backfilled into historical research.';

COMMENT ON COLUMN security_company_profile_snapshot.registered_capital_wan IS
    'Registered capital in CNY 10,000 units, matching the governed Tushare stock_company contract.';
