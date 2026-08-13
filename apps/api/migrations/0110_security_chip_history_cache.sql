CREATE TABLE IF NOT EXISTS security_chip_snapshot (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('ready', 'unavailable')),
    requested_cutoff date NOT NULL,
    source text NOT NULL DEFAULT 'tushare',
    availability_scope text NOT NULL DEFAULT 'post_close',
    model_estimate boolean NOT NULL DEFAULT true,
    algorithm_version text NOT NULL DEFAULT 'tushare-triangular-distribution',
    historical_low numeric(20, 6),
    historical_high numeric(20, 6),
    cost_5pct numeric(20, 6),
    cost_15pct numeric(20, 6),
    cost_50pct numeric(20, 6),
    cost_85pct numeric(20, 6),
    cost_95pct numeric(20, 6),
    weighted_average numeric(20, 6),
    winner_rate numeric(14, 6),
    unavailable_reason text,
    evidence_boundary text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    checked_at timestamptz NOT NULL DEFAULT now(),
    retry_after timestamptz,
    PRIMARY KEY (ts_code, trade_date),
    CHECK (winner_rate IS NULL OR winner_rate BETWEEN 0 AND 100),
    CHECK (weighted_average IS NULL OR weighted_average > 0)
);

CREATE INDEX IF NOT EXISTS security_chip_snapshot_latest_idx
    ON security_chip_snapshot(ts_code, trade_date DESC);

CREATE TABLE IF NOT EXISTS security_chip_distribution_point (
    ts_code text NOT NULL,
    trade_date date NOT NULL,
    price numeric(20, 6) NOT NULL,
    percent numeric(14, 6) NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    PRIMARY KEY (ts_code, trade_date, price),
    FOREIGN KEY (ts_code, trade_date)
        REFERENCES security_chip_snapshot(ts_code, trade_date)
        ON DELETE CASCADE,
    CHECK (price > 0),
    CHECK (percent >= 0)
);

CREATE INDEX IF NOT EXISTS security_chip_distribution_date_idx
    ON security_chip_distribution_point(ts_code, trade_date DESC, price);

COMMENT ON TABLE security_chip_snapshot IS
    'PIT cache of supplier chip-cost summaries. Each row is immutable evidence for one security and trading date, except governed retry replacement for an unavailable row.';

COMMENT ON TABLE security_chip_distribution_point IS
    'Price-level Tushare triangular-model chip distribution linked to its source batch; not account-level beneficial ownership.';
