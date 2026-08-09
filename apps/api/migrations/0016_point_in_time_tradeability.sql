CREATE TABLE IF NOT EXISTS daily_price_limit (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    pre_close numeric(20, 6) NOT NULL CHECK (pre_close > 0),
    up_limit numeric(20, 6) NOT NULL CHECK (up_limit > 0),
    down_limit numeric(20, 6) NOT NULL CHECK (down_limit > 0),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date),
    CHECK (down_limit < up_limit)
);

CREATE INDEX IF NOT EXISTS daily_price_limit_trade_date_idx
    ON daily_price_limit(trade_date, ts_code);

CREATE TABLE IF NOT EXISTS daily_st_status (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    security_name text NOT NULL,
    st_type text NOT NULL,
    st_type_name text,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_st_status_trade_date_idx
    ON daily_st_status(trade_date, ts_code);

CREATE TABLE IF NOT EXISTS tradeability_calculation_run (
    id uuid PRIMARY KEY,
    engine_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL
        CHECK (governance_status IN ('draft', 'incomplete', 'ready')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    requested_start date NOT NULL,
    requested_end date NOT NULL,
    minimum_listing_trade_days integer NOT NULL
        CHECK (minimum_listing_trade_days >= 1),
    snapshot_row_count bigint NOT NULL DEFAULT 0,
    st_known_row_count bigint NOT NULL DEFAULT 0,
    price_limit_known_row_count bigint NOT NULL DEFAULT 0,
    eligible_research_row_count bigint NOT NULL DEFAULT 0,
    buy_open_blocked_row_count bigint NOT NULL DEFAULT 0,
    sell_open_blocked_row_count bigint NOT NULL DEFAULT 0,
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS tradeability_run_started_idx
    ON tradeability_calculation_run(started_at DESC);

CREATE TABLE IF NOT EXISTS daily_tradeability_snapshot (
    calculation_run_id uuid NOT NULL
        REFERENCES tradeability_calculation_run(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    exchange text NOT NULL,
    market text,
    list_date date NOT NULL,
    delist_date date,
    listing_trade_day_number integer
        CHECK (listing_trade_day_number >= 1),
    listing_age_known boolean NOT NULL,
    listing_stage text NOT NULL CHECK (
        listing_stage IN ('first_5', 'first_20', 'seasoned')
    ),
    is_listed boolean NOT NULL,
    st_status_known boolean NOT NULL,
    is_st boolean,
    st_type text,
    is_suspended boolean NOT NULL,
    has_positive_volume boolean NOT NULL,
    price_limit_known boolean NOT NULL,
    up_limit numeric(20, 6),
    down_limit numeric(20, 6),
    open_at_up_limit boolean,
    open_at_down_limit boolean,
    close_at_up_limit boolean,
    close_at_down_limit boolean,
    can_buy_at_open boolean NOT NULL,
    can_sell_at_open boolean NOT NULL,
    t_plus_one_required boolean NOT NULL DEFAULT true,
    eligible_for_research boolean NOT NULL,
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    daily_batch_id uuid NOT NULL REFERENCES data_batch(id),
    price_limit_batch_id uuid REFERENCES data_batch(id),
    st_status_batch_id uuid REFERENCES data_batch(id),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (calculation_run_id, ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS daily_tradeability_snapshot_lookup_idx
    ON daily_tradeability_snapshot(
        calculation_run_id,
        trade_date,
        eligible_for_research,
        ts_code
    );

CREATE INDEX IF NOT EXISTS daily_tradeability_snapshot_security_idx
    ON daily_tradeability_snapshot(
        calculation_run_id,
        ts_code,
        trade_date DESC
    );
