CREATE TABLE IF NOT EXISTS schema_migration (
    version text PRIMARY KEY,
    checksum text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sync_job (
    id uuid PRIMARY KEY,
    job_type text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed')),
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    result jsonb,
    error_message text,
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS data_batch (
    id uuid PRIMARY KEY,
    job_id uuid REFERENCES sync_job(id),
    source text NOT NULL,
    dataset text NOT NULL,
    mode text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'partial', 'failed')),
    requested_start date,
    requested_end date,
    row_count integer NOT NULL DEFAULT 0,
    accepted_count integer NOT NULL DEFAULT 0,
    rejected_count integer NOT NULL DEFAULT 0,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS raw_data_record (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id uuid NOT NULL REFERENCES data_batch(id),
    source text NOT NULL,
    dataset text NOT NULL,
    natural_key text NOT NULL,
    payload jsonb NOT NULL,
    checksum text NOT NULL,
    ingested_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS raw_data_record_batch_idx
    ON raw_data_record(batch_id, dataset);

CREATE INDEX IF NOT EXISTS raw_data_record_key_idx
    ON raw_data_record(dataset, natural_key);

CREATE TABLE IF NOT EXISTS security_master (
    ts_code text PRIMARY KEY,
    symbol text NOT NULL,
    name text NOT NULL,
    area text,
    industry text,
    market text,
    exchange text NOT NULL,
    list_status text NOT NULL,
    list_date date,
    delist_date date,
    asset_class text NOT NULL DEFAULT 'stock',
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_master_symbol_idx
    ON security_master(symbol);

CREATE INDEX IF NOT EXISTS security_master_exchange_status_idx
    ON security_master(exchange, list_status);

CREATE TABLE IF NOT EXISTS trade_calendar (
    exchange text NOT NULL,
    cal_date date NOT NULL,
    is_open boolean NOT NULL,
    pretrade_date date,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (exchange, cal_date)
);

CREATE INDEX IF NOT EXISTS trade_calendar_open_idx
    ON trade_calendar(exchange, is_open, cal_date DESC);

CREATE TABLE IF NOT EXISTS daily_bar (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    open numeric(20, 6) NOT NULL,
    high numeric(20, 6) NOT NULL,
    low numeric(20, 6) NOT NULL,
    close numeric(20, 6) NOT NULL,
    pre_close numeric(20, 6),
    price_change numeric(20, 6),
    pct_change numeric(20, 6),
    volume numeric(24, 4) NOT NULL,
    amount numeric(24, 4) NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date),
    CHECK (open >= 0 AND high >= 0 AND low >= 0 AND close >= 0),
    CHECK (volume >= 0 AND amount >= 0),
    CHECK (high >= low),
    CHECK (open BETWEEN low AND high),
    CHECK (close BETWEEN low AND high)
);

CREATE INDEX IF NOT EXISTS daily_bar_trade_date_idx
    ON daily_bar(trade_date DESC);

CREATE INDEX IF NOT EXISTS daily_bar_batch_idx
    ON daily_bar(source_batch_id);

CREATE TABLE IF NOT EXISTS data_quality_issue (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id uuid NOT NULL REFERENCES data_batch(id),
    dataset text NOT NULL,
    natural_key text NOT NULL,
    rule_code text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('warning', 'error')),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS data_quality_issue_open_idx
    ON data_quality_issue(status, severity, created_at DESC);

CREATE INDEX IF NOT EXISTS data_quality_issue_batch_idx
    ON data_quality_issue(batch_id);
