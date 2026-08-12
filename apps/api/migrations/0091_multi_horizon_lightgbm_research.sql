ALTER TABLE daily_forward_return_label
    ADD COLUMN IF NOT EXISTS exit_60_date date,
    ADD COLUMN IF NOT EXISTS forward_return_60 double precision,
    ADD COLUMN IF NOT EXISTS label_60_available_date date;

CREATE INDEX IF NOT EXISTS daily_forward_return_label_60_available_idx
    ON daily_forward_return_label(label_60_available_date, factor_trade_date)
    WHERE forward_return_60 IS NOT NULL;

INSERT INTO model_research_track(
    algorithm_code, algorithm_name, role, research_status,
    training_allowed, backtest_allowed, may_replace_champion,
    automatic_execution_allowed, required_evidence, governance,
    decision_role, selection_ranking_enabled, selection_priority
)
VALUES
    (
        'lightgbm_lambdarank_5d', 'LightGBM LambdaRank 5日', 'challenger',
        'research_ready', true, true, false, false,
        '["point_in_time", "common_split", "validation_only_tuning", "cost_after", "risk", "explainability"]'::jsonb,
        '{"horizon_days":5,"research_only":true,"primary_family":"lightgbm","selection_ranking":false,"automatic_execution":false}'::jsonb,
        'auxiliary', false, 4
    ),
    (
        'lightgbm_lambdarank_60d', 'LightGBM LambdaRank 60日', 'challenger',
        'research_ready', true, true, false, false,
        '["point_in_time", "common_split", "validation_only_tuning", "cost_after", "risk", "explainability"]'::jsonb,
        '{"horizon_days":60,"research_only":true,"primary_family":"lightgbm","selection_ranking":false,"automatic_execution":false}'::jsonb,
        'auxiliary', false, 5
    )
ON CONFLICT (algorithm_code) DO UPDATE
SET algorithm_name=excluded.algorithm_name,
    research_status='research_ready',
    training_allowed=true,
    backtest_allowed=true,
    required_evidence=excluded.required_evidence,
    governance=model_research_track.governance || excluded.governance,
    decision_role='auxiliary',
    selection_ranking_enabled=false,
    selection_priority=excluded.selection_priority,
    may_replace_champion=false,
    automatic_execution_allowed=false,
    updated_at=clock_timestamp();

UPDATE model_research_track
SET algorithm_name='LightGBM LambdaRank 20日',
    governance=governance ||
        '{"horizon_days":20,"primary_family":"lightgbm","selection_ranking":true,"automatic_execution":false}'::jsonb,
    updated_at=clock_timestamp()
WHERE algorithm_code='lightgbm_lambdarank';

UPDATE model_research_control
SET algorithms='["lightgbm_lambdarank_5d", "lightgbm_lambdarank", "lightgbm_lambdarank_60d", "xgboost_ranker"]'::jsonb,
    updated_at=clock_timestamp(),
    automatic_execution_allowed=false
WHERE control_key='default';

CREATE TABLE IF NOT EXISTS model_research_parameter_trial (
    run_id uuid NOT NULL REFERENCES model_research_run(id),
    algorithm_code text NOT NULL REFERENCES model_research_track(algorithm_code),
    horizon_days integer NOT NULL CHECK (horizon_days IN (5, 20, 60)),
    trial_code text NOT NULL,
    trial_order smallint NOT NULL CHECK (trial_order BETWEEN 1 AND 12),
    parameters jsonb NOT NULL,
    optimization_metric text NOT NULL,
    validation_score double precision,
    best_tree_count integer,
    selected boolean NOT NULL DEFAULT false,
    test_used_for_selection boolean NOT NULL DEFAULT false
        CHECK (test_used_for_selection=false),
    status text NOT NULL CHECK (status IN ('succeeded', 'failed')),
    error_message text,
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, algorithm_code, trial_code)
);

COMMENT ON TABLE model_research_parameter_trial IS
    'Pre-registered bounded LightGBM parameter trials. Selection uses validation only; the sealed test set never selects parameters.';
