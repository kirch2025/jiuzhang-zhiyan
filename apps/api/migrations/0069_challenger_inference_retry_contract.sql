ALTER TABLE model_research_artifact
    DROP CONSTRAINT IF EXISTS model_research_artifact_artifact_checksum_key;

ALTER TABLE model_research_inference_run
    DROP CONSTRAINT IF EXISTS model_research_inference_run_model_run_id_factor_trade_date_key;

CREATE INDEX IF NOT EXISTS model_research_artifact_checksum_idx
    ON model_research_artifact(artifact_checksum);

CREATE INDEX IF NOT EXISTS model_research_inference_retry_lookup_idx
    ON model_research_inference_run(model_run_id, factor_trade_date, status, requested_at DESC);

COMMENT ON INDEX model_research_inference_retry_lookup_idx IS
    'Allows a failed bounded inference to be retried while service logic deduplicates queued, running and succeeded attempts.';
