ALTER TABLE model_research_run
    DROP CONSTRAINT IF EXISTS model_research_run_purge_trade_days_check;

ALTER TABLE model_research_run
    ADD CONSTRAINT model_research_run_purge_trade_days_check
        CHECK (purge_trade_days BETWEEN 5 AND 80);

COMMENT ON COLUMN model_research_run.purge_trade_days IS
    'Common split embargo. Multi-horizon 5/20/60 day research uses 60 open trade days.';
