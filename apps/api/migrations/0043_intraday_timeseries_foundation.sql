-- Intraday time-series foundation for the bounded PostgreSQL phase.
-- This migration does not install TimescaleDB and does not enable tick ingestion.

CREATE TABLE IF NOT EXISTS intraday_ingest_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL,
    dataset text NOT NULL DEFAULT 'minute_bar',
    trade_date date NOT NULL,
    status text NOT NULL CHECK (
        status IN ('queued', 'running', 'succeeded', 'partial', 'failed')
    ),
    requested_security_count integer NOT NULL DEFAULT 0 CHECK (
        requested_security_count BETWEEN 0 AND 500
    ),
    received_record_count bigint NOT NULL DEFAULT 0 CHECK (
        received_record_count >= 0
    ),
    written_record_count bigint NOT NULL DEFAULT 0 CHECK (
        written_record_count >= 0
    ),
    rejected_record_count bigint NOT NULL DEFAULT 0 CHECK (
        rejected_record_count >= 0
    ),
    duplicate_record_count bigint NOT NULL DEFAULT 0 CHECK (
        duplicate_record_count >= 0
    ),
    max_latency_ms integer CHECK (max_latency_ms IS NULL OR max_latency_ms >= 0),
    started_at timestamptz,
    completed_at timestamptz,
    heartbeat_at timestamptz,
    error_summary text,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (written_record_count + rejected_record_count <= received_record_count)
);

CREATE INDEX IF NOT EXISTS intraday_ingest_run_trade_date_idx
    ON intraday_ingest_run(trade_date DESC, created_at DESC);

CREATE INDEX IF NOT EXISTS intraday_ingest_run_status_idx
    ON intraday_ingest_run(status, heartbeat_at DESC);

CREATE TABLE IF NOT EXISTS intraday_subscription (
    ts_code text NOT NULL,
    scope text NOT NULL CHECK (
        scope IN ('index', 'position', 'watchlist', 'screener_top', 'strategy_pool')
    ),
    priority smallint NOT NULL DEFAULT 100 CHECK (priority BETWEEN 1 AND 999),
    source text NOT NULL DEFAULT 'tdx',
    active_from timestamptz NOT NULL,
    active_until timestamptz,
    research_snapshot_id text,
    created_by text NOT NULL DEFAULT 'system',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, scope),
    CHECK (active_until IS NULL OR active_until > active_from)
);

CREATE INDEX IF NOT EXISTS intraday_subscription_active_idx
    ON intraday_subscription(active_until, priority, ts_code);

CREATE TABLE IF NOT EXISTS intraday_minute_bar (
    ts_code text NOT NULL,
    bucket_start timestamptz NOT NULL,
    trade_date date NOT NULL,
    source text NOT NULL,
    open numeric(20, 6) NOT NULL,
    high numeric(20, 6) NOT NULL,
    low numeric(20, 6) NOT NULL,
    close numeric(20, 6) NOT NULL,
    volume numeric(28, 6) NOT NULL CHECK (volume >= 0),
    amount numeric(28, 6) NOT NULL CHECK (amount >= 0),
    quote_count integer NOT NULL DEFAULT 0 CHECK (quote_count >= 0),
    source_event_time timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    known_at timestamptz NOT NULL,
    is_final boolean NOT NULL DEFAULT false,
    revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
    quality_status text NOT NULL CHECK (
        quality_status IN ('valid', 'partial', 'quarantined')
    ),
    ingest_run_id uuid NOT NULL REFERENCES intraday_ingest_run(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, bucket_start, source),
    CHECK (high >= low),
    CHECK (open BETWEEN low AND high),
    CHECK (close BETWEEN low AND high),
    CHECK (source_event_time <= known_at),
    CHECK (received_at <= known_at)
) PARTITION BY RANGE (bucket_start);

CREATE TABLE IF NOT EXISTS intraday_minute_bar_2026q3
    PARTITION OF intraday_minute_bar
    FOR VALUES FROM ('2026-07-01 00:00:00+08') TO ('2026-10-01 00:00:00+08');

CREATE TABLE IF NOT EXISTS intraday_minute_bar_2026q4
    PARTITION OF intraday_minute_bar
    FOR VALUES FROM ('2026-10-01 00:00:00+08') TO ('2027-01-01 00:00:00+08');

CREATE TABLE IF NOT EXISTS intraday_minute_bar_default
    PARTITION OF intraday_minute_bar DEFAULT;

CREATE INDEX IF NOT EXISTS intraday_minute_bar_security_time_idx
    ON intraday_minute_bar(ts_code, bucket_start DESC);

CREATE INDEX IF NOT EXISTS intraday_minute_bar_time_brin_idx
    ON intraday_minute_bar USING brin(bucket_start);

CREATE INDEX IF NOT EXISTS intraday_minute_bar_trade_date_idx
    ON intraday_minute_bar(trade_date, ts_code);

CREATE TABLE IF NOT EXISTS intraday_market_event (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ts_code text NOT NULL,
    event_time timestamptz NOT NULL,
    known_at timestamptz NOT NULL,
    event_type text NOT NULL CHECK (
        event_type IN (
            'quote_stale', 'limit_touch', 'limit_lock', 'volume_expansion',
            'price_breakout', 'tradeability_block', 'signal_trigger',
            'portfolio_risk_alert'
        )
    ),
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    source text NOT NULL,
    evidence jsonb NOT NULL,
    research_snapshot_id text,
    ingest_run_id uuid REFERENCES intraday_ingest_run(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (event_time <= known_at)
);

CREATE INDEX IF NOT EXISTS intraday_market_event_security_time_idx
    ON intraday_market_event(ts_code, event_time DESC);

CREATE INDEX IF NOT EXISTS intraday_market_event_type_time_idx
    ON intraday_market_event(event_type, event_time DESC);

CREATE TABLE IF NOT EXISTS intraday_retention_policy (
    dataset text PRIMARY KEY,
    retain_interval interval NOT NULL,
    downsample_target text,
    enabled boolean NOT NULL DEFAULT false,
    policy_version text NOT NULL,
    approved_by text,
    approved_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (retain_interval > interval '0 seconds')
);

INSERT INTO intraday_retention_policy (
    dataset, retain_interval, downsample_target, enabled, policy_version
) VALUES
    ('raw_quote', interval '7 days', 'intraday_minute_bar', false, 'intraday-retention-v1'),
    ('minute_bar', interval '3 years', 'daily_bar', false, 'intraday-retention-v1'),
    ('market_event', interval '10 years', NULL, false, 'intraday-retention-v1')
ON CONFLICT (dataset) DO NOTHING;
