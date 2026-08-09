CREATE TABLE IF NOT EXISTS adjustment_factor (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    adj_factor numeric(30, 10) NOT NULL CHECK (adj_factor > 0),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, trade_date)
);

CREATE INDEX IF NOT EXISTS adjustment_factor_trade_date_idx
    ON adjustment_factor(trade_date, ts_code);

CREATE TABLE IF NOT EXISTS dividend_event (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    end_date date NOT NULL,
    ann_date date NOT NULL,
    known_at date NOT NULL,
    div_proc text,
    stk_div numeric(30, 10),
    stk_bo_rate numeric(30, 10),
    stk_co_rate numeric(30, 10),
    cash_div numeric(30, 10),
    cash_div_tax numeric(30, 10),
    record_date date,
    ex_date date,
    pay_date date,
    div_listdate date,
    imp_ann_date date,
    base_date date,
    base_share numeric(30, 4),
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS dividend_event_pit_idx
    ON dividend_event(ts_code, known_at, ex_date);

CREATE INDEX IF NOT EXISTS dividend_event_ex_date_idx
    ON dividend_event(ex_date, ts_code);

CREATE TABLE IF NOT EXISTS trading_halt_event (
    event_key char(64) PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    suspend_type text NOT NULL CHECK (suspend_type IN ('S', 'R')),
    suspend_timing text,
    known_at date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS trading_halt_event_date_idx
    ON trading_halt_event(trade_date, ts_code, suspend_type);
