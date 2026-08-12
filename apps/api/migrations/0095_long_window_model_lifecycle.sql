ALTER TABLE model_research_control
    DROP CONSTRAINT IF EXISTS model_research_control_max_rows_check,
    DROP CONSTRAINT IF EXISTS model_research_control_max_trade_days_check,
    DROP CONSTRAINT IF EXISTS model_research_control_hard_timeout_seconds_check;

ALTER TABLE model_research_control
    ADD CONSTRAINT model_research_control_max_rows_check
        CHECK (max_rows BETWEEN 20000 AND 500000),
    ADD CONSTRAINT model_research_control_max_trade_days_check
        CHECK (max_trade_days BETWEEN 220 AND 1500),
    ADD CONSTRAINT model_research_control_hard_timeout_seconds_check
        CHECK (hard_timeout_seconds BETWEEN 120 AND 3600),
    ADD COLUMN IF NOT EXISTS schedule_frequency text NOT NULL DEFAULT 'monthly'
        CHECK (schedule_frequency IN ('weekly', 'monthly')),
    ADD COLUMN IF NOT EXISTS quarterly_manual_review_required boolean NOT NULL DEFAULT true
        CHECK (quarterly_manual_review_required=true);

UPDATE model_research_control
SET schedule_frequency='monthly',
    weekly_day=5,
    max_rows=420000,
    max_trade_days=1400,
    per_day_cap=300,
    hard_timeout_seconds=3600,
    quarterly_manual_review_required=true,
    updated_at=clock_timestamp(),
    automatic_execution_allowed=false
WHERE control_key='default';

COMMENT ON COLUMN model_research_control.schedule_frequency IS
    'Bounded candidate training cadence. Monthly means the first configured weekday of each month.';
COMMENT ON COLUMN model_research_control.quarterly_manual_review_required IS
    'Model promotion remains a quarterly manual review; training success never promotes a model automatically.';
