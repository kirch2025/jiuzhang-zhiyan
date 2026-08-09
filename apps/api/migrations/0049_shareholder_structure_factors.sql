CREATE TABLE IF NOT EXISTS security_shareholder_number (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    announcement_date date NOT NULL,
    report_period date NOT NULL,
    holder_count bigint NOT NULL CHECK (holder_count > 0),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'announcement_date',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, announcement_date, report_period)
);

CREATE INDEX IF NOT EXISTS security_shareholder_number_pit_idx
    ON security_shareholder_number(ts_code, announcement_date DESC, report_period DESC);

CREATE TABLE IF NOT EXISTS security_top_holder (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    holder_scope text NOT NULL CHECK (holder_scope IN ('total', 'float')),
    announcement_date date NOT NULL,
    report_period date NOT NULL,
    holder_name text NOT NULL,
    hold_amount numeric(30, 4),
    hold_ratio numeric(16, 8),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'announcement_date',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (
        ts_code, holder_scope, announcement_date, report_period, holder_name
    )
);

CREATE INDEX IF NOT EXISTS security_top_holder_pit_idx
    ON security_top_holder(
        ts_code, holder_scope, announcement_date DESC, report_period DESC
    );

COMMENT ON TABLE security_shareholder_number IS
    'Point-in-time shareholder-count facts. Rows become research-visible only on announcement_date.';

COMMENT ON TABLE security_top_holder IS
    'Top-ten shareholder facts. Institution labels are not supplied by this table and may only be derived by an explicit versioned name rule.';
