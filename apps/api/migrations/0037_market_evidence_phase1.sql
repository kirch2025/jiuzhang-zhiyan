CREATE TABLE IF NOT EXISTS security_moneyflow_daily (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    buy_sm_amount numeric(30, 4),
    sell_sm_amount numeric(30, 4),
    buy_md_amount numeric(30, 4),
    sell_md_amount numeric(30, 4),
    buy_lg_amount numeric(30, 4),
    sell_lg_amount numeric(30, 4),
    buy_elg_amount numeric(30, 4),
    sell_elg_amount numeric(30, 4),
    net_mf_amount numeric(30, 4),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'post_close',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS security_moneyflow_daily_date_idx
    ON security_moneyflow_daily(trade_date DESC, ts_code);

CREATE TABLE IF NOT EXISTS security_margin_daily (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    exchange_id text,
    financing_balance numeric(30, 4),
    financing_buy numeric(30, 4),
    financing_repay numeric(30, 4),
    securities_lending_balance numeric(30, 4),
    securities_lending_sell_volume numeric(30, 4),
    securities_lending_repay_volume numeric(30, 4),
    margin_balance numeric(30, 4),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'next_morning',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS security_margin_daily_date_idx
    ON security_margin_daily(trade_date DESC, ts_code);

CREATE TABLE IF NOT EXISTS index_constituent_weight (
    index_code text NOT NULL,
    con_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    weight numeric(16, 8) NOT NULL CHECK (weight >= 0 AND weight <= 100),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (index_code, con_code, trade_date)
);

CREATE INDEX IF NOT EXISTS index_constituent_weight_member_idx
    ON index_constituent_weight(con_code, trade_date DESC, index_code);

CREATE TABLE IF NOT EXISTS security_disclosure_schedule (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    announcement_date date NOT NULL,
    report_period date NOT NULL,
    planned_date date,
    actual_date date,
    previous_date date,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_disclosure_schedule_pit_idx
    ON security_disclosure_schedule(ts_code, announcement_date DESC, planned_date);

CREATE TABLE IF NOT EXISTS security_share_float_event (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    announcement_date date NOT NULL,
    float_date date NOT NULL,
    float_share numeric(30, 4),
    float_ratio numeric(16, 8),
    holder_name text,
    share_type text,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_share_float_event_pit_idx
    ON security_share_float_event(ts_code, announcement_date DESC, float_date);

CREATE TABLE IF NOT EXISTS security_dragon_tiger_daily (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    name text,
    close numeric(24, 8),
    pct_change numeric(16, 8),
    turnover_rate numeric(16, 8),
    amount numeric(30, 4),
    l_sell numeric(30, 4),
    l_buy numeric(30, 4),
    l_amount numeric(30, 4),
    net_amount numeric(30, 4),
    net_rate numeric(16, 8),
    amount_rate numeric(16, 8),
    reason text NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'post_close',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_dragon_tiger_daily_idx
    ON security_dragon_tiger_daily(ts_code, trade_date DESC);

CREATE TABLE IF NOT EXISTS security_dragon_tiger_seat (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    exalter text NOT NULL,
    side text NOT NULL CHECK (side IN ('buy', 'sell')),
    buy_amount numeric(30, 4),
    buy_rate numeric(16, 8),
    sell_amount numeric(30, 4),
    sell_rate numeric(16, 8),
    net_buy numeric(30, 4),
    reason text,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'post_close',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_dragon_tiger_seat_idx
    ON security_dragon_tiger_seat(ts_code, trade_date DESC, side);
