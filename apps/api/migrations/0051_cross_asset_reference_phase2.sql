CREATE TABLE IF NOT EXISTS futures_contract_profile (
    ts_code text PRIMARY KEY,
    symbol text NOT NULL,
    exchange text NOT NULL,
    name text NOT NULL,
    futures_code text,
    multiplier numeric(30, 8),
    trade_unit text,
    per_unit numeric(30, 8),
    quote_unit text,
    quote_unit_description text,
    delivery_mode_description text,
    list_date date,
    delist_date date,
    delivery_month text,
    last_delivery_date date,
    trade_time_description text,
    observed_on date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (exchange IN ('CFFEX', 'DCE', 'CZCE', 'SHFE', 'INE', 'GFEX'))
);

CREATE INDEX IF NOT EXISTS futures_contract_profile_visible_idx
    ON futures_contract_profile(observed_on DESC, exchange, delist_date);

CREATE TABLE IF NOT EXISTS hk_security_profile (
    ts_code text PRIMARY KEY,
    name text NOT NULL,
    full_name text,
    english_name text,
    chinese_spell text,
    market text,
    list_status text NOT NULL,
    list_date date,
    delist_date date,
    trade_unit numeric(30, 8),
    isin text,
    currency text,
    observed_on date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (list_status IN ('L', 'D', 'P'))
);

CREATE INDEX IF NOT EXISTS hk_security_profile_visible_idx
    ON hk_security_profile(observed_on DESC, list_status, market);

CREATE TABLE IF NOT EXISTS fx_instrument_profile (
    ts_code text PRIMARY KEY,
    name text NOT NULL,
    classification text NOT NULL,
    exchange text NOT NULL,
    min_unit numeric(30, 8),
    max_unit numeric(30, 8),
    pip numeric(30, 8),
    pip_cost numeric(30, 8),
    target_spread numeric(30, 8),
    min_stop_distance numeric(30, 8),
    trading_hours text,
    break_time text,
    observed_on date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS fx_instrument_profile_visible_idx
    ON fx_instrument_profile(observed_on DESC, classification, exchange);

COMMENT ON TABLE futures_contract_profile IS
    'Ordinary futures contract reference snapshots. Continuous mappings, prices and trading capabilities are outside phase 2.';
COMMENT ON TABLE hk_security_profile IS
    'Listed Hong Kong security reference snapshots isolated from the A-share security universe.';
COMMENT ON TABLE fx_instrument_profile IS
    'FXCM overseas instrument directory snapshots. It is not an FX price, conversion-rate or tradability source.';
