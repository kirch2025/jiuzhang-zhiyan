DO $$
DECLARE
    gate_constraint text;
BEGIN
    FOR gate_constraint IN
        SELECT constraint_name.conname
        FROM pg_constraint constraint_name
        WHERE constraint_name.conrelid =
              'backtest_turnover_comparison_batch'::regclass
          AND constraint_name.contype = 'c'
          AND position(
              'overall_acceptance_passed = false'
              IN lower(pg_get_constraintdef(constraint_name.oid))
          ) > 0
    LOOP
        EXECUTE format(
            'ALTER TABLE backtest_turnover_comparison_batch DROP CONSTRAINT %I',
            gate_constraint
        );
    END LOOP;
END $$;

ALTER TABLE backtest_turnover_comparison_batch
    ADD COLUMN IF NOT EXISTS research_evaluation_status text
        NOT NULL DEFAULT 'evidence_recorded'
        CHECK (
            research_evaluation_status IN (
                'evidence_recorded',
                'historical_candidate',
                'not_promoted'
            )
        ),
    ADD COLUMN IF NOT EXISTS permitted_usage_scope text
        NOT NULL DEFAULT 'research_backtest'
        CHECK (
            permitted_usage_scope IN (
                'research_backtest',
                'diagnostic_shadow',
                'promotion_shadow',
                'decision_support',
                'automatic_execution'
            )
        ),
    ADD COLUMN IF NOT EXISTS diagnostic_shadow_allowed boolean
        NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS production_shadow_required_days integer
        NOT NULL DEFAULT 60
        CHECK (production_shadow_required_days BETWEEN 20 AND 250),
    ADD COLUMN IF NOT EXISTS live_trade_authorized boolean
        NOT NULL DEFAULT false;

UPDATE backtest_turnover_comparison_batch
SET research_evaluation_status = CASE
        WHEN historical_acceptance_passed IS TRUE THEN 'historical_candidate'
        ELSE 'not_promoted'
    END,
    permitted_usage_scope = 'diagnostic_shadow',
    diagnostic_shadow_allowed = true,
    live_trade_authorized = false;

ALTER TABLE backtest_turnover_comparison_batch
    DROP CONSTRAINT IF EXISTS
        backtest_turnover_comparison_batch_live_trade_authorized_check;

ALTER TABLE backtest_turnover_comparison_batch
    ADD CONSTRAINT
        backtest_turnover_comparison_batch_live_trade_authorized_check
        CHECK (live_trade_authorized = false),
    ADD CONSTRAINT
        backtest_turnover_comparison_batch_automatic_execution_scope_check
        CHECK (permitted_usage_scope <> 'automatic_execution');

CREATE TABLE IF NOT EXISTS model_research_track (
    algorithm_code text PRIMARY KEY,
    algorithm_name text NOT NULL,
    role text NOT NULL CHECK (role IN ('champion', 'challenger')),
    research_status text NOT NULL CHECK (
        research_status IN ('active_baseline', 'research_ready', 'paused')
    ),
    training_allowed boolean NOT NULL DEFAULT true,
    backtest_allowed boolean NOT NULL DEFAULT true,
    may_replace_champion boolean NOT NULL DEFAULT false,
    automatic_execution_allowed boolean NOT NULL DEFAULT false,
    required_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
    governance jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (automatic_execution_allowed = false)
);

INSERT INTO model_research_track(
    algorithm_code, algorithm_name, role, research_status,
    training_allowed, backtest_allowed, may_replace_champion,
    automatic_execution_allowed, required_evidence, governance
)
VALUES
    (
        'linear_factor', '线性多因子基线', 'champion', 'active_baseline',
        true, true, false, false,
        '["point_in_time", "walk_forward", "cost_after", "risk"]'::jsonb,
        '{"research_only": true, "live_trade_authorized": false}'::jsonb
    ),
    (
        'lightgbm_lambdarank', 'LightGBM LambdaRank', 'challenger',
        'research_ready', true, true, false, false,
        '["point_in_time", "walk_forward", "calibration", "cost_after", "risk", "explainability"]'::jsonb,
        '{"champion_challenger": true, "research_only": true, "live_trade_authorized": false}'::jsonb
    ),
    (
        'xgboost_ranker', 'XGBoost Ranker', 'challenger',
        'research_ready', true, true, false, false,
        '["point_in_time", "walk_forward", "calibration", "cost_after", "risk", "explainability"]'::jsonb,
        '{"champion_challenger": true, "research_only": true, "live_trade_authorized": false}'::jsonb
    )
ON CONFLICT (algorithm_code) DO NOTHING;

COMMENT ON COLUMN backtest_turnover_comparison_batch.overall_acceptance_passed IS
    'Legacy aggregate field. It is not authoritative for research, backtest, diagnostic shadow, or model training.';
COMMENT ON COLUMN backtest_turnover_comparison_batch.research_evaluation_status IS
    'Research conclusion is independent from production promotion authorization.';
COMMENT ON COLUMN backtest_turnover_comparison_batch.diagnostic_shadow_allowed IS
    'Diagnostic shadow may collect execution evidence without granting production promotion.';
COMMENT ON TABLE model_research_track IS
    'Champion-challenger research registry. Research and backtest availability never authorize automatic trading.';
