ALTER TABLE backtest_run
    ALTER COLUMN source_model_run_id DROP NOT NULL,
    ADD COLUMN IF NOT EXISTS signal_source text NOT NULL DEFAULT 'linear_factor'
        CHECK (signal_source IN (
            'linear_factor', 'lightgbm_lambdarank', 'xgboost_ranker'
        )),
    ADD COLUMN IF NOT EXISTS source_research_model_run_id uuid
        REFERENCES model_research_run(id),
    ADD COLUMN IF NOT EXISTS source_algorithm_code text
        REFERENCES model_research_track(algorithm_code);

ALTER TABLE backtest_run
    DROP CONSTRAINT IF EXISTS backtest_run_signal_source_check;

ALTER TABLE backtest_run
    ADD CONSTRAINT backtest_run_signal_source_check CHECK (
        (
            signal_source = 'linear_factor'
            AND source_model_run_id IS NOT NULL
            AND source_research_model_run_id IS NULL
            AND source_algorithm_code IS NULL
        ) OR (
            signal_source IN ('lightgbm_lambdarank', 'xgboost_ranker')
            AND source_model_run_id IS NULL
            AND source_research_model_run_id IS NOT NULL
            AND source_algorithm_code = signal_source
        )
    );

CREATE TABLE IF NOT EXISTS backtest_signal_candidate (
    run_id uuid NOT NULL REFERENCES backtest_run(id),
    signal_trade_date date NOT NULL,
    execution_trade_date date NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    universe_rank integer NOT NULL CHECK (universe_rank > 0),
    model_score double precision NOT NULL,
    selected_for_target boolean NOT NULL,
    signal_source text NOT NULL CHECK (signal_source IN (
        'linear_factor', 'lightgbm_lambdarank', 'xgboost_ranker'
    )),
    known_at timestamptz NOT NULL,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, signal_trade_date, ts_code),
    CHECK (execution_trade_date > signal_trade_date),
    CHECK (known_at::date >= signal_trade_date)
);

CREATE INDEX IF NOT EXISTS backtest_signal_candidate_rank_idx
    ON backtest_signal_candidate(run_id, signal_trade_date, universe_rank);

CREATE TABLE IF NOT EXISTS backtest_model_comparison_batch (
    id uuid PRIMARY KEY,
    strategy_version_id uuid NOT NULL REFERENCES backtest_strategy_version(id),
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    comparison_version text NOT NULL,
    cost_configuration jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (evaluation_start < evaluation_end)
);

CREATE TABLE IF NOT EXISTS backtest_model_comparison_item (
    batch_id uuid NOT NULL REFERENCES backtest_model_comparison_batch(id),
    signal_source text NOT NULL CHECK (signal_source IN (
        'linear_factor', 'lightgbm_lambdarank', 'xgboost_ranker'
    )),
    backtest_run_id uuid NOT NULL UNIQUE REFERENCES backtest_run(id),
    total_return numeric(30, 12),
    benchmark_return numeric(30, 12),
    active_return numeric(30, 12),
    maximum_drawdown numeric(30, 12),
    turnover numeric(30, 12),
    transaction_cost_cny numeric(30, 4),
    point_in_time_violation_count bigint NOT NULL,
    accounting_identity_break_count bigint NOT NULL,
    PRIMARY KEY (batch_id, signal_source)
);

COMMENT ON TABLE backtest_signal_candidate IS
    'Auditable per-date ranking evidence used by the common cost and execution engine.';
COMMENT ON TABLE backtest_model_comparison_batch IS
    'Same dates, universe, tradeability and transaction-cost comparison; never authorizes model promotion or trading.';
