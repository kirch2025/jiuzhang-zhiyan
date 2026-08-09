CREATE TABLE IF NOT EXISTS linear_factor_model_rebalance_constituent (
    run_id uuid NOT NULL REFERENCES linear_factor_model_run(id),
    period text NOT NULL CHECK (period IN ('validation', 'test')),
    signal_trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    selection_rank integer NOT NULL CHECK (selection_rank >= 1),
    model_score double precision NOT NULL,
    signal_amount_cny numeric(24, 4) NOT NULL,
    entry_date date NOT NULL,
    exit_date date NOT NULL,
    evaluation_available_date date NOT NULL,
    forward_return_5 double precision NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, signal_trade_date, ts_code)
);

CREATE INDEX IF NOT EXISTS linear_model_constituent_lookup_idx
    ON linear_factor_model_rebalance_constituent(
        run_id, period, signal_trade_date DESC, selection_rank
    );
