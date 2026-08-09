ALTER TABLE forward_advancement_run
    ADD COLUMN IF NOT EXISTS tradeability_run_id uuid
        REFERENCES tradeability_calculation_run(id);

ALTER TABLE forward_advancement_daily_gate
    ADD COLUMN IF NOT EXISTS tradeability_snapshot_ready boolean
        NOT NULL DEFAULT false;

CREATE INDEX IF NOT EXISTS forward_advancement_tradeability_idx
    ON forward_advancement_run(tradeability_run_id);
