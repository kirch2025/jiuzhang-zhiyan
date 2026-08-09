CREATE TABLE IF NOT EXISTS model_research_control (
    control_key text PRIMARY KEY CHECK (control_key = 'default'),
    trigger_mode text NOT NULL DEFAULT 'manual'
        CHECK (trigger_mode IN ('manual', 'automatic')),
    weekly_day smallint NOT NULL DEFAULT 5 CHECK (weekly_day BETWEEN 0 AND 6),
    scheduled_time time NOT NULL DEFAULT time '09:30',
    algorithms jsonb NOT NULL DEFAULT
        '["lightgbm_lambdarank", "xgboost_ranker"]'::jsonb,
    max_rows integer NOT NULL DEFAULT 240000
        CHECK (max_rows BETWEEN 20000 AND 300000),
    max_trade_days integer NOT NULL DEFAULT 420
        CHECK (max_trade_days BETWEEN 220 AND 500),
    per_day_cap integer NOT NULL DEFAULT 570
        CHECK (per_day_cap BETWEEN 100 AND 1000),
    hard_timeout_seconds integer NOT NULL DEFAULT 900
        CHECK (hard_timeout_seconds BETWEEN 120 AND 1800),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO model_research_control(control_key)
VALUES ('default')
ON CONFLICT (control_key) DO NOTHING;

CREATE TABLE IF NOT EXISTS model_research_run (
    id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE REFERENCES sync_job(id),
    trigger_mode text NOT NULL CHECK (trigger_mode IN ('manual', 'automatic')),
    status text NOT NULL
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    stage text NOT NULL,
    progress_percent integer NOT NULL DEFAULT 0
        CHECK (progress_percent BETWEEN 0 AND 100),
    data_cutoff date NOT NULL,
    train_start date,
    train_end date,
    validation_start date,
    validation_end date,
    test_start date,
    test_end date,
    purge_trade_days integer NOT NULL DEFAULT 20
        CHECK (purge_trade_days BETWEEN 5 AND 40),
    sample_row_count integer NOT NULL DEFAULT 0,
    train_row_count integer NOT NULL DEFAULT 0,
    validation_row_count integer NOT NULL DEFAULT 0,
    test_row_count integer NOT NULL DEFAULT 0,
    model_result_count integer NOT NULL DEFAULT 0,
    assessment text CHECK (assessment IN ('promising', 'mixed', 'weak')),
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    requested_by text NOT NULL DEFAULT 'system',
    error_message text,
    live_trade_authorized boolean NOT NULL DEFAULT false
        CHECK (live_trade_authorized = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    heartbeat_at timestamptz,
    completed_at timestamptz
);

CREATE UNIQUE INDEX IF NOT EXISTS model_research_run_auto_cutoff_uidx
    ON model_research_run(data_cutoff)
    WHERE trigger_mode = 'automatic';

CREATE INDEX IF NOT EXISTS model_research_run_latest_idx
    ON model_research_run(requested_at DESC);

CREATE TABLE IF NOT EXISTS model_research_model_result (
    run_id uuid NOT NULL REFERENCES model_research_run(id),
    algorithm_code text NOT NULL REFERENCES model_research_track(algorithm_code),
    model_version text NOT NULL,
    status text NOT NULL CHECK (status IN ('succeeded', 'failed')),
    verdict text CHECK (verdict IN ('promising', 'mixed', 'weak')),
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    performance_scorecard jsonb NOT NULL DEFAULT '{}'::jsonb,
    feature_importance jsonb NOT NULL DEFAULT '[]'::jsonb,
    artifact_checksum text,
    error_message text,
    may_replace_champion boolean NOT NULL DEFAULT false
        CHECK (may_replace_champion = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    calculated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, algorithm_code)
);

COMMENT ON TABLE model_research_control IS
    'Manual or bounded automatic research control. Automatic means data/model research only, never trading.';
COMMENT ON TABLE model_research_run IS
    'Auditable real-data Champion-Challenger research batch with hard limits and point-in-time splits.';
COMMENT ON TABLE model_research_model_result IS
    'Prediction, stability, cost proxy and tradability scorecards; never an automatic promotion or order instruction.';
