CREATE TABLE IF NOT EXISTS model_lightgbm_ablation_batch (
    id uuid PRIMARY KEY,
    protocol_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    source_factor_attribution_id uuid NOT NULL
        REFERENCES backtest_port_beta_factor_attribution_snapshot(id),
    source_research_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    source_artifact_checksum char(64) NOT NULL,
    evaluation_start date NOT NULL,
    evaluation_end date NOT NULL,
    registered_contract jsonb NOT NULL,
    summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    evidence_fingerprint char(64),
    candidate_count integer NOT NULL DEFAULT 0 CHECK (candidate_count BETWEEN 0 AND 2),
    parameter_search_performed boolean NOT NULL DEFAULT false
        CHECK (parameter_search_performed = false),
    sealed_test_used_for_selection boolean NOT NULL DEFAULT false
        CHECK (sealed_test_used_for_selection = false),
    model_promotion_authorized boolean NOT NULL DEFAULT false
        CHECK (model_promotion_authorized = false),
    production_ranking_changed boolean NOT NULL DEFAULT false
        CHECK (production_ranking_changed = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    error_message text,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (evaluation_start < evaluation_end)
);

CREATE TABLE IF NOT EXISTS model_lightgbm_ablation_item (
    batch_id uuid NOT NULL REFERENCES model_lightgbm_ablation_batch(id),
    candidate_code text NOT NULL,
    removed_feature text NOT NULL,
    feature_schema jsonb NOT NULL,
    artifact_format text NOT NULL CHECK (artifact_format = 'lightgbm_text'),
    artifact_payload bytea NOT NULL,
    artifact_checksum char(64) NOT NULL,
    hyperparameters jsonb NOT NULL,
    validation_metrics jsonb NOT NULL,
    sealed_test_metrics jsonb NOT NULL,
    beta_diagnostic jsonb NOT NULL,
    validation_gate_passed boolean NOT NULL,
    assessment text NOT NULL CHECK (
        assessment IN ('future_observation_candidate', 'validation_rejected')
    ),
    selection_set text NOT NULL DEFAULT 'validation'
        CHECK (selection_set = 'validation'),
    sealed_test_used_for_selection boolean NOT NULL DEFAULT false
        CHECK (sealed_test_used_for_selection = false),
    may_replace_primary_model boolean NOT NULL DEFAULT false
        CHECK (may_replace_primary_model = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (batch_id, candidate_code)
);

CREATE INDEX IF NOT EXISTS model_lightgbm_ablation_batch_latest_idx
    ON model_lightgbm_ablation_batch(completed_at DESC);

COMMENT ON TABLE model_lightgbm_ablation_batch IS
    'Pre-registered two-candidate LightGBM single-feature ablation research; validation only governs follow-up eligibility and no production replacement or trading is allowed.';
COMMENT ON TABLE model_lightgbm_ablation_item IS
    'Frozen artifacts for remove-liquidity and remove-size diagnostics. Sealed test and post-hoc beta evidence are reported but never select a model.';
