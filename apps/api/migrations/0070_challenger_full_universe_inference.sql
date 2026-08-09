ALTER TABLE daily_challenger_model_score
    DROP CONSTRAINT IF EXISTS daily_challenger_model_score_pkey;

ALTER TABLE daily_challenger_model_score
    ADD CONSTRAINT daily_challenger_model_score_pkey
    PRIMARY KEY (inference_run_id, algorithm_code, ts_code);

CREATE INDEX IF NOT EXISTS daily_challenger_model_score_model_date_idx
    ON daily_challenger_model_score(model_run_id, factor_trade_date DESC, algorithm_code);

COMMENT ON CONSTRAINT daily_challenger_model_score_pkey ON daily_challenger_model_score IS
    'Keeps every bounded inference attempt auditable; a refreshed inference does not rewrite a prior batch.';
