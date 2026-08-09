ALTER TABLE model_research_track
    ADD COLUMN IF NOT EXISTS decision_role text NOT NULL DEFAULT 'auxiliary'
        CHECK (decision_role IN ('primary', 'auxiliary')),
    ADD COLUMN IF NOT EXISTS selection_ranking_enabled boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS selection_priority smallint NOT NULL DEFAULT 99
        CHECK (selection_priority BETWEEN 1 AND 99);

UPDATE model_research_track
SET decision_role = CASE
        WHEN algorithm_code = 'lightgbm_lambdarank' THEN 'primary'
        ELSE 'auxiliary'
    END,
    selection_ranking_enabled = (algorithm_code = 'lightgbm_lambdarank'),
    selection_priority = CASE algorithm_code
        WHEN 'lightgbm_lambdarank' THEN 1
        WHEN 'xgboost_ranker' THEN 2
        WHEN 'linear_factor' THEN 3
        ELSE 99
    END,
    governance = governance || CASE algorithm_code
        WHEN 'lightgbm_lambdarank' THEN
            '{"decision_role":"primary","selection_ranking":true,"automatic_execution":false}'::jsonb
        WHEN 'xgboost_ranker' THEN
            '{"decision_role":"auxiliary","consensus_evidence":true,"automatic_execution":false}'::jsonb
        WHEN 'linear_factor' THEN
            '{"decision_role":"auxiliary","explainability":true,"explicit_fallback":true,"automatic_execution":false}'::jsonb
        ELSE '{}'::jsonb
    END,
    updated_at = clock_timestamp();

ALTER TABLE screener_evaluation_run
    ADD COLUMN IF NOT EXISTS ranking_model text NOT NULL DEFAULT 'linear_factor_fallback',
    ADD COLUMN IF NOT EXISTS ranking_policy_version text NOT NULL DEFAULT 'jz-selection-ranking-v2.0',
    ADD COLUMN IF NOT EXISTS ranking_inference_run_id uuid
        REFERENCES model_research_inference_run(id),
    ADD COLUMN IF NOT EXISTS primary_model_coverage numeric(8, 6) NOT NULL DEFAULT 0
        CHECK (primary_model_coverage BETWEEN 0 AND 1),
    ADD COLUMN IF NOT EXISTS ranking_fallback_reason text;

ALTER TABLE screener_evaluation_result
    ADD COLUMN IF NOT EXISTS primary_model_score numeric(12, 6),
    ADD COLUMN IF NOT EXISTS auxiliary_factor_score double precision;

UPDATE screener_evaluation_result
SET auxiliary_factor_score = composite_score
WHERE auxiliary_factor_score IS NULL;

COMMENT ON COLUMN model_research_track.decision_role IS
    'Selection decision role. LightGBM is primary; XGBoost and linear factors are auxiliary. This never authorizes trading.';
COMMENT ON COLUMN screener_evaluation_run.ranking_model IS
    'Actual ranking source used by this immutable screener run; fallback must be explicit.';
COMMENT ON COLUMN screener_evaluation_result.primary_model_score IS
    'LightGBM full-universe percentile when the governed primary ranking was available.';

