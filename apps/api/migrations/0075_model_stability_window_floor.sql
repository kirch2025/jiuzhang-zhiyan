ALTER TABLE backtest_model_stability_window
    DROP CONSTRAINT IF EXISTS backtest_model_stability_window_trade_day_count_check;

ALTER TABLE backtest_model_stability_window
    ADD CONSTRAINT backtest_model_stability_window_trade_day_count_check
    CHECK (trade_day_count BETWEEN 35 AND 120);

COMMENT ON COLUMN backtest_model_stability_window.trade_day_count IS
    'Bounded 35-120 day window; current medium strategy provides at least three 10-day rebalance intervals.';
