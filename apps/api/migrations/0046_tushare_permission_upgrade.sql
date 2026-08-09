ALTER TABLE financial_report_metric
    ADD COLUMN IF NOT EXISTS cash_and_equivalents numeric(30, 4),
    ADD COLUMN IF NOT EXISTS accounts_receivable numeric(30, 4),
    ADD COLUMN IF NOT EXISTS inventories numeric(30, 4),
    ADD COLUMN IF NOT EXISTS goodwill numeric(30, 4),
    ADD COLUMN IF NOT EXISTS current_assets numeric(30, 4),
    ADD COLUMN IF NOT EXISTS total_assets numeric(30, 4),
    ADD COLUMN IF NOT EXISTS short_term_borrowings numeric(30, 4),
    ADD COLUMN IF NOT EXISTS long_term_borrowings numeric(30, 4),
    ADD COLUMN IF NOT EXISTS bonds_payable numeric(30, 4),
    ADD COLUMN IF NOT EXISTS current_liabilities numeric(30, 4),
    ADD COLUMN IF NOT EXISTS total_liabilities numeric(30, 4);

CREATE TABLE IF NOT EXISTS market_industry_moneyflow_daily (
    trade_date date NOT NULL,
    industry_code text NOT NULL,
    industry_name text NOT NULL,
    lead_stock_name text,
    close numeric(24, 8),
    pct_change numeric(16, 8),
    company_count integer,
    lead_stock_pct_change numeric(16, 8),
    lead_stock_close numeric(24, 8),
    gross_inflow_yuan numeric(30, 4),
    gross_outflow_yuan numeric(30, 4),
    net_inflow_yuan numeric(30, 4),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'post_close',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trade_date, industry_code)
);

CREATE INDEX IF NOT EXISTS market_industry_moneyflow_rank_idx
    ON market_industry_moneyflow_daily(trade_date DESC, net_inflow_yuan DESC);

CREATE TABLE IF NOT EXISTS market_concept_moneyflow_daily (
    trade_date date NOT NULL,
    concept_code text NOT NULL,
    concept_name text NOT NULL,
    lead_stock_name text,
    close numeric(24, 8),
    pct_change numeric(16, 8),
    company_count integer,
    lead_stock_pct_change numeric(16, 8),
    lead_stock_close numeric(24, 8),
    gross_inflow_yuan numeric(30, 4),
    gross_outflow_yuan numeric(30, 4),
    net_inflow_yuan numeric(30, 4),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'post_close',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (trade_date, concept_code)
);

CREATE INDEX IF NOT EXISTS market_concept_moneyflow_rank_idx
    ON market_concept_moneyflow_daily(trade_date DESC, net_inflow_yuan DESC);

CREATE TABLE IF NOT EXISTS market_concept_master (
    concept_code text PRIMARY KEY,
    concept_name text NOT NULL,
    constituent_count integer,
    exchange_id text,
    list_date date,
    concept_type text,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS market_concept_membership (
    concept_code text NOT NULL REFERENCES market_concept_master(concept_code),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    member_name text,
    weight numeric(16, 8),
    in_date date,
    out_date date,
    is_current boolean,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (concept_code, ts_code, source)
);

CREATE INDEX IF NOT EXISTS market_concept_membership_security_idx
    ON market_concept_membership(ts_code, is_current, concept_code);

CREATE TABLE IF NOT EXISTS security_pledge_snapshot (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    end_date date NOT NULL,
    observed_on date NOT NULL,
    pledge_count integer,
    unrestricted_pledged_shares numeric(30, 4),
    restricted_pledged_shares numeric(30, 4),
    total_shares numeric(30, 4),
    pledge_ratio numeric(16, 8),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, end_date, observed_on)
);

CREATE TABLE IF NOT EXISTS security_repurchase_event (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    announcement_date date NOT NULL,
    end_date date,
    process text,
    expiry_date date,
    volume numeric(30, 4),
    amount_yuan numeric(30, 4),
    high_limit numeric(24, 8),
    low_limit numeric(24, 8),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_repurchase_event_pit_idx
    ON security_repurchase_event(ts_code, announcement_date DESC);

CREATE TABLE IF NOT EXISTS security_holder_trade_event (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    announcement_date date NOT NULL,
    holder_name text NOT NULL,
    holder_type text,
    direction text NOT NULL CHECK (direction IN ('increase', 'decrease')),
    change_volume numeric(30, 4),
    change_ratio numeric(16, 8),
    after_share numeric(30, 4),
    after_ratio numeric(16, 8),
    average_price numeric(24, 8),
    total_share numeric(30, 4),
    begin_date date,
    close_date date,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS security_holder_trade_event_pit_idx
    ON security_holder_trade_event(ts_code, announcement_date DESC, direction);

COMMENT ON TABLE security_pledge_snapshot IS
    'Supplier snapshot without an announcement timestamp. It is valid only from observed_on and must not be backfilled into earlier research dates.';

COMMENT ON TABLE market_industry_moneyflow_daily IS
    'THS industry capital-flow evidence available after market close; monetary values are normalized to CNY yuan.';

COMMENT ON TABLE market_concept_moneyflow_daily IS
    'THS concept capital-flow evidence available after market close; monetary values are normalized to CNY yuan.';
