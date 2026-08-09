CREATE TABLE IF NOT EXISTS terminal_position_resolution_run (
    id uuid PRIMARY KEY,
    base_executable_run_id uuid NOT NULL
        REFERENCES executable_portfolio_model_run(id),
    tradeability_run_id uuid NOT NULL
        REFERENCES tradeability_calculation_run(id),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    governance_status text NOT NULL
        CHECK (governance_status IN ('draft', 'ready', 'incomplete')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    episode_count bigint NOT NULL DEFAULT 0,
    retry_row_count bigint NOT NULL DEFAULT 0,
    resolved_market_exit_count bigint NOT NULL DEFAULT 0,
    delisted_unresolved_count bigint NOT NULL DEFAULT 0,
    right_censored_count bigint NOT NULL DEFAULT 0,
    data_incomplete_count bigint NOT NULL DEFAULT 0,
    missing_snapshot_count bigint NOT NULL DEFAULT 0,
    illegal_execution_count bigint NOT NULL DEFAULT 0,
    readiness_passed boolean,
    configuration jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS terminal_position_run_started_idx
    ON terminal_position_resolution_run(started_at DESC);

CREATE TABLE IF NOT EXISTS terminal_position_episode (
    run_id uuid NOT NULL REFERENCES terminal_position_resolution_run(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    acquired_trade_date date NOT NULL,
    first_blocked_trade_date date NOT NULL,
    first_blocked_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    source_order_count integer NOT NULL CHECK (source_order_count >= 1),
    delist_date date,
    retry_end_date date NOT NULL,
    resolution_status text NOT NULL CHECK (
        resolution_status IN (
            'resolved_market_exit',
            'delisted_unresolved',
            'right_censored',
            'data_incomplete'
        )
    ),
    resolution_trade_date date,
    resolution_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    acquisition_hfq_open numeric(30, 10),
    resolution_hfq_open numeric(30, 10),
    last_observable_trade_date date,
    last_observable_hfq_close numeric(30, 10),
    realized_return numeric(30, 12),
    zero_recovery_return numeric(30, 12),
    last_observable_mark_return numeric(30, 12),
    evaluation_available_date date NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, ts_code, acquired_trade_date)
);

CREATE INDEX IF NOT EXISTS terminal_position_episode_status_idx
    ON terminal_position_episode(
        run_id, resolution_status, first_blocked_trade_date, ts_code
    );

CREATE TABLE IF NOT EXISTS terminal_position_daily_retry (
    run_id uuid NOT NULL REFERENCES terminal_position_resolution_run(id),
    ts_code text NOT NULL,
    acquired_trade_date date NOT NULL,
    retry_trade_date date NOT NULL,
    sequence_number integer NOT NULL CHECK (sequence_number >= 1),
    snapshot_found boolean NOT NULL,
    can_sell_at_open boolean NOT NULL,
    t_plus_one_satisfied boolean NOT NULL,
    direction_allowed boolean NOT NULL,
    executed boolean NOT NULL,
    restriction_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    raw_open numeric(20, 6),
    adjustment_factor numeric(30, 10),
    hfq_open numeric(30, 10),
    calculated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (
        run_id, ts_code, acquired_trade_date, retry_trade_date
    ),
    FOREIGN KEY (run_id, ts_code, acquired_trade_date)
        REFERENCES terminal_position_episode(
            run_id, ts_code, acquired_trade_date
        )
);

CREATE INDEX IF NOT EXISTS terminal_position_retry_lookup_idx
    ON terminal_position_daily_retry(
        run_id, ts_code, acquired_trade_date, retry_trade_date
    );
