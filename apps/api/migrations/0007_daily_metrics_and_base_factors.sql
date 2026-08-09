CREATE TABLE IF NOT EXISTS daily_basic_metric (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    close numeric(20, 6),
    turnover_rate numeric(20, 8),
    turnover_rate_free numeric(20, 8),
    volume_ratio numeric(20, 8),
    pe_ttm numeric(20, 8),
    pb numeric(20, 8),
    ps_ttm numeric(20, 8),
    dividend_yield_ttm numeric(20, 8),
    total_share numeric(30, 4),
    float_share numeric(30, 4),
    free_share numeric(30, 4),
    total_market_value numeric(30, 4),
    circulating_market_value numeric(30, 4),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_basic_metric_trade_date_idx
    ON daily_basic_metric(trade_date, ts_code);

CREATE TABLE IF NOT EXISTS factor_definition (
    factor_code text PRIMARY KEY,
    factor_name text NOT NULL,
    category text NOT NULL,
    formula text NOT NULL,
    lookback_trade_days integer NOT NULL CHECK (lookback_trade_days >= 0),
    direction text NOT NULL CHECK (direction IN ('positive', 'negative', 'research')),
    version text NOT NULL,
    status text NOT NULL CHECK (status IN ('draft', 'active', 'retired')),
    updated_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO factor_definition(
    factor_code, factor_name, category, formula,
    lookback_trade_days, direction, version, status
)
VALUES
    (
        'momentum_20', '20日动量', 'momentum',
        'hfq_close / lag(hfq_close, 20) - 1',
        20, 'positive', 'jz-factor-base-v1.0.0', 'active'
    ),
    (
        'reversal_5', '5日反转', 'reversal',
        '-(hfq_close / lag(hfq_close, 5) - 1)',
        5, 'positive', 'jz-factor-base-v1.0.0', 'active'
    ),
    (
        'volatility_20', '20日波动率', 'volatility',
        'stddev_samp(return_1d) over 20 observations',
        20, 'negative', 'jz-factor-base-v1.0.0', 'active'
    ),
    (
        'liquidity_20', '20日平均换手率', 'liquidity',
        'avg(turnover_rate) over 20 observations',
        20, 'positive', 'jz-factor-base-v1.0.0', 'active'
    ),
    (
        'size_log_mv', '对数总市值', 'size',
        'ln(total_market_value_cny)',
        0, 'research', 'jz-factor-base-v1.0.0', 'active'
    )
ON CONFLICT (factor_code) DO UPDATE SET
    factor_name = EXCLUDED.factor_name,
    category = EXCLUDED.category,
    formula = EXCLUDED.formula,
    lookback_trade_days = EXCLUDED.lookback_trade_days,
    direction = EXCLUDED.direction,
    version = EXCLUDED.version,
    status = EXCLUDED.status,
    updated_at = now();

CREATE TABLE IF NOT EXISTS factor_calculation_run (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    requested_start date NOT NULL,
    requested_end date NOT NULL,
    factor_version text NOT NULL,
    row_count bigint NOT NULL DEFAULT 0,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE TABLE IF NOT EXISTS daily_factor_snapshot (
    ts_code text NOT NULL,
    trade_date date NOT NULL,
    signal_available_date date,
    raw_close numeric(20, 6) NOT NULL,
    hfq_close numeric(30, 10) NOT NULL,
    return_1d numeric(30, 12),
    momentum_20 numeric(30, 12),
    reversal_5 numeric(30, 12),
    volatility_20 numeric(30, 12),
    liquidity_20 numeric(30, 12),
    size_log_mv numeric(30, 12),
    is_suspended boolean NOT NULL,
    has_positive_volume boolean NOT NULL,
    observed_tradeable boolean NOT NULL,
    factor_version text NOT NULL,
    calculation_run_id uuid NOT NULL REFERENCES factor_calculation_run(id),
    daily_batch_id uuid NOT NULL REFERENCES data_batch(id),
    adjustment_batch_id uuid NOT NULL REFERENCES data_batch(id),
    basic_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date),
    FOREIGN KEY (ts_code, trade_date)
        REFERENCES daily_bar(ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_factor_snapshot_trade_date_idx
    ON daily_factor_snapshot(trade_date, ts_code);

CREATE INDEX IF NOT EXISTS daily_factor_snapshot_available_idx
    ON daily_factor_snapshot(signal_available_date, observed_tradeable);
