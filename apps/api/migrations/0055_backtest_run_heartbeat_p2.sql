ALTER TABLE backtest_run
    ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz;

CREATE INDEX IF NOT EXISTS backtest_run_recovery_idx
    ON backtest_run(status, heartbeat_at)
    WHERE status='running';

COMMENT ON COLUMN backtest_run.heartbeat_at IS
    'Last bounded-engine progress timestamp for stale-run detection and recovery.';
