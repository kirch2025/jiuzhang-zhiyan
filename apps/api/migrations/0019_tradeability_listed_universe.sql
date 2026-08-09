ALTER TABLE daily_tradeability_snapshot
    ADD COLUMN IF NOT EXISTS daily_bar_known boolean NOT NULL DEFAULT true;

ALTER TABLE daily_tradeability_snapshot
    ALTER COLUMN daily_batch_id DROP NOT NULL;

CREATE INDEX IF NOT EXISTS daily_tradeability_snapshot_missing_bar_idx
    ON daily_tradeability_snapshot(
        calculation_run_id, trade_date, ts_code
    )
    WHERE NOT daily_bar_known;
