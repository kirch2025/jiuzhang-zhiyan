CREATE INDEX IF NOT EXISTS daily_linear_factor_score_run_date_security_idx
    ON daily_linear_factor_score(
        calculation_run_id,
        trade_date,
        ts_code
    )
    INCLUDE (model_score);
