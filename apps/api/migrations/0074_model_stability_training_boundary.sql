ALTER TABLE backtest_model_stability_batch
    RENAME COLUMN training_data_cutoff TO training_end;

COMMENT ON COLUMN backtest_model_stability_batch.training_end IS
    'Last date used for model fitting; must be earlier than every evaluation window.';
