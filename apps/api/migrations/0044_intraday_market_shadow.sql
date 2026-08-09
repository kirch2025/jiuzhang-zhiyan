-- Full-market intraday shadow snapshots for the cockpit.
-- Only the latest security-level snapshot is retained. Historical growth is
-- limited to compact market aggregates; this is not a tick or minute-bar store.

CREATE TABLE IF NOT EXISTS intraday_market_snapshot_run (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL DEFAULT 'tdx',
    status text NOT NULL CHECK (
        status IN ('running', 'succeeded', 'rejected', 'failed')
    ),
    trade_date date NOT NULL,
    authority_date date NOT NULL,
    expected_security_count integer NOT NULL DEFAULT 0 CHECK (
        expected_security_count BETWEEN 0 AND 6000
    ),
    received_security_count integer NOT NULL DEFAULT 0 CHECK (
        received_security_count BETWEEN 0 AND 6000
    ),
    valid_security_count integer NOT NULL DEFAULT 0 CHECK (
        valid_security_count BETWEEN 0 AND 6000
    ),
    coverage_ratio numeric(8, 6) NOT NULL DEFAULT 0 CHECK (
        coverage_ratio BETWEEN 0 AND 1
    ),
    minimum_industry_coverage numeric(8, 6) CHECK (
        minimum_industry_coverage IS NULL
        OR minimum_industry_coverage BETWEEN 0 AND 1
    ),
    capture_started_at timestamptz NOT NULL,
    capture_completed_at timestamptz,
    capture_skew_ms integer CHECK (capture_skew_ms IS NULL OR capture_skew_ms >= 0),
    duration_ms integer CHECK (duration_ms IS NULL OR duration_ms >= 0),
    batch_count integer NOT NULL DEFAULT 0 CHECK (batch_count BETWEEN 0 AND 60),
    gate_evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_summary text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS intraday_market_snapshot_run_time_idx
    ON intraday_market_snapshot_run(capture_started_at DESC);

CREATE INDEX IF NOT EXISTS intraday_market_snapshot_run_status_idx
    ON intraday_market_snapshot_run(status, capture_started_at DESC);

CREATE TABLE IF NOT EXISTS intraday_market_quote_current (
    ts_code text PRIMARY KEY,
    snapshot_run_id uuid NOT NULL REFERENCES intraday_market_snapshot_run(id),
    trade_date date NOT NULL,
    authority_date date NOT NULL,
    captured_at timestamptz NOT NULL,
    name text NOT NULL,
    industry text NOT NULL,
    price numeric(20, 6) NOT NULL CHECK (price > 0),
    previous_close numeric(20, 6) NOT NULL CHECK (previous_close > 0),
    pct_change numeric(14, 6) NOT NULL,
    volume numeric(28, 6) NOT NULL CHECK (volume >= 0),
    amount numeric(28, 6) NOT NULL CHECK (amount >= 0),
    prior_circulating_market_value numeric(28, 6) NOT NULL CHECK (
        prior_circulating_market_value > 0
    ),
    source text NOT NULL DEFAULT 'tdx',
    quality_status text NOT NULL DEFAULT 'valid' CHECK (
        quality_status IN ('valid', 'quarantined')
    ),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS intraday_market_quote_current_industry_idx
    ON intraday_market_quote_current(industry, amount DESC);

CREATE INDEX IF NOT EXISTS intraday_market_quote_current_run_idx
    ON intraday_market_quote_current(snapshot_run_id);

CREATE TABLE IF NOT EXISTS intraday_market_state_aggregate (
    snapshot_run_id uuid PRIMARY KEY REFERENCES intraday_market_snapshot_run(id),
    trade_date date NOT NULL,
    authority_date date NOT NULL,
    captured_at timestamptz NOT NULL,
    score_version text NOT NULL DEFAULT 'market-temperature-intraday-v1.0',
    calculation_status text NOT NULL CHECK (
        calculation_status IN ('partial', 'ready')
    ),
    temperature_score numeric(6, 2),
    temperature_label text NOT NULL,
    score_coverage numeric(8, 6) NOT NULL CHECK (
        score_coverage BETWEEN 0 AND 1
    ),
    stock_count integer NOT NULL CHECK (stock_count > 0),
    advancers integer NOT NULL CHECK (advancers >= 0),
    decliners integer NOT NULL CHECK (decliners >= 0),
    flat integer NOT NULL CHECK (flat >= 0),
    median_pct_change numeric(14, 6) NOT NULL,
    total_amount numeric(30, 6) NOT NULL CHECK (total_amount >= 0),
    top10_amount_share numeric(12, 6) NOT NULL CHECK (
        top10_amount_share BETWEEN 0 AND 100
    ),
    amount_hhi numeric(14, 6) NOT NULL CHECK (
        amount_hhi BETWEEN 0 AND 10000
    ),
    downside_ratio numeric(8, 6) NOT NULL CHECK (
        downside_ratio BETWEEN 0 AND 1
    ),
    components jsonb NOT NULL,
    source text NOT NULL DEFAULT 'tdx',
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (advancers + decliners + flat = stock_count)
);

CREATE INDEX IF NOT EXISTS intraday_market_state_aggregate_time_idx
    ON intraday_market_state_aggregate(captured_at DESC);

INSERT INTO intraday_retention_policy (
    dataset, retain_interval, downsample_target, enabled, policy_version
) VALUES (
    'intraday_market_aggregate', interval '3 years', 'daily_market_regime',
    false, 'intraday-retention-v1'
)
ON CONFLICT (dataset) DO NOTHING;

