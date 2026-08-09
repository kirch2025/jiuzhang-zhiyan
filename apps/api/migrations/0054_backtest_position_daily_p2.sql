CREATE TABLE IF NOT EXISTS backtest_position_daily (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    economic_units numeric(38, 18) NOT NULL CHECK (economic_units > 0),
    hfq_close_used numeric(30, 10) NOT NULL CHECK (hfq_close_used > 0),
    market_value_cny numeric(30, 4) NOT NULL CHECK (market_value_cny >= 0),
    portfolio_weight numeric(30, 12) NOT NULL CHECK (
        portfolio_weight >= 0 AND portfolio_weight <= 1
    ),
    mark_status text NOT NULL CHECK (
        mark_status IN ('observed', 'stale_carried')
    ),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, trade_date, ts_code),
    FOREIGN KEY (run_id, trade_date)
        REFERENCES backtest_nav_daily(run_id, trade_date)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE INDEX IF NOT EXISTS backtest_position_daily_lookup_idx
    ON backtest_position_daily(run_id, trade_date DESC, ts_code);

COMMENT ON TABLE backtest_position_daily IS
    'Research economic-unit positions marked with raw close times adjustment factor; not broker shares.';
