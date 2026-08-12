ALTER TABLE fundamental_factor_monthly_snapshot
    ADD COLUMN IF NOT EXISTS prior_report_period date,
    ADD COLUMN IF NOT EXISTS prior_report_known_at date,
    ADD COLUMN IF NOT EXISTS prior_report_source text,
    ADD COLUMN IF NOT EXISTS prior_report_source_version text,
    ADD COLUMN IF NOT EXISTS prior_report_source_batch_id uuid
        REFERENCES data_batch(id),
    ADD COLUMN IF NOT EXISTS revenue_growth_acceleration numeric(30, 12),
    ADD COLUMN IF NOT EXISTS profit_growth_acceleration numeric(30, 12),
    ADD COLUMN IF NOT EXISTS earnings_improvement_composite numeric(30, 12),
    ADD COLUMN IF NOT EXISTS cash_conversion_acceleration numeric(30, 12);

ALTER TABLE fundamental_factor_monthly_snapshot
    DROP CONSTRAINT IF EXISTS fundamental_factor_prior_period_pit_check;

ALTER TABLE fundamental_factor_monthly_snapshot
    ADD CONSTRAINT fundamental_factor_prior_period_pit_check CHECK (
        (prior_report_period IS NULL AND prior_report_known_at IS NULL)
        OR (
            prior_report_period IS NOT NULL
            AND prior_report_known_at IS NOT NULL
            AND prior_report_period < report_period
            AND prior_report_known_at <= snapshot_date
        )
    );

COMMENT ON COLUMN fundamental_factor_monthly_snapshot.revenue_growth_acceleration IS
    'Latest PIT revenue_yoy minus the immediately preceding PIT report revenue_yoy.';

COMMENT ON COLUMN fundamental_factor_monthly_snapshot.profit_growth_acceleration IS
    'Latest PIT parent-profit yoy minus the immediately preceding PIT report value.';

COMMENT ON COLUMN fundamental_factor_monthly_snapshot.earnings_improvement_composite IS
    'Equal-weight mean of revenue and parent-profit growth accelerations when both exist.';

COMMENT ON COLUMN fundamental_factor_monthly_snapshot.cash_conversion_acceleration IS
    'PIT change in operating-cash-flow to parent-profit ratio; financial industries excluded.';
