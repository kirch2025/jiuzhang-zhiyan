CREATE TABLE IF NOT EXISTS operational_read_model_snapshot (
    model_code text PRIMARY KEY,
    data_as_of date,
    payload jsonb NOT NULL,
    source_fingerprint text,
    refreshed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    refresh_duration_ms numeric(14, 2) NOT NULL DEFAULT 0,
    CONSTRAINT operational_read_model_snapshot_code_check
        CHECK (model_code ~ '^[a-z][a-z0-9_-]{2,80}$'),
    CONSTRAINT operational_read_model_snapshot_duration_check
        CHECK (refresh_duration_ms >= 0)
);

CREATE INDEX IF NOT EXISTS operational_read_model_snapshot_refreshed_idx
    ON operational_read_model_snapshot (refreshed_at DESC);

COMMENT ON TABLE operational_read_model_snapshot IS
    'Bounded, rebuildable JSON read models for interactive cockpit endpoints. Source tables remain authoritative.';
COMMENT ON COLUMN operational_read_model_snapshot.payload IS
    'Derived response payload only; never a substitute for historical point-in-time source tables.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT MAINTAIN ON TABLE
            security_master,
            security_master_history,
            trade_calendar,
            raw_data_record,
            daily_bar,
            daily_basic_metric,
            adjustment_factor,
            dividend_event,
            trading_halt_event,
            daily_factor_snapshot,
            daily_factor_processed,
            daily_linear_factor_score,
            daily_tradeability_snapshot
        TO jiuzhang_app;
    END IF;
END
$$;
