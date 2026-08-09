ALTER TABLE daily_price_limit
    ALTER COLUMN pre_close DROP NOT NULL,
    ALTER COLUMN up_limit DROP NOT NULL,
    ALTER COLUMN down_limit DROP NOT NULL;

ALTER TABLE daily_price_limit
    DROP CONSTRAINT IF EXISTS daily_price_limit_pre_close_check,
    DROP CONSTRAINT IF EXISTS daily_price_limit_up_limit_check,
    DROP CONSTRAINT IF EXISTS daily_price_limit_down_limit_check,
    DROP CONSTRAINT IF EXISTS daily_price_limit_check;

ALTER TABLE daily_price_limit
    ADD CONSTRAINT daily_price_limit_pre_close_check
        CHECK (pre_close IS NULL OR pre_close > 0),
    ADD CONSTRAINT daily_price_limit_bounds_check
        CHECK (
            (up_limit IS NULL AND down_limit IS NULL)
            OR (
                up_limit IS NOT NULL
                AND down_limit IS NOT NULL
                AND up_limit > 0
                AND down_limit > 0
                AND down_limit < up_limit
            )
        );
