CREATE TABLE IF NOT EXISTS model_v14_forward_trial_plan (
    id uuid PRIMARY KEY,
    source_horizon_comparison_id uuid NOT NULL UNIQUE
        REFERENCES backtest_v14_horizon_comparison(id),
    source_review_plan_id uuid NOT NULL UNIQUE
        REFERENCES model_artifact_forward_review_plan(id),
    source_freeze_snapshot_id uuid NOT NULL
        REFERENCES model_research_freeze_snapshot(id),
    source_monday_freeze_id uuid NOT NULL UNIQUE
        REFERENCES monday_research_freeze(id),
    model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    inference_run_id uuid NOT NULL REFERENCES model_research_inference_run(id),
    plan_version text NOT NULL,
    shadow_strategy_code text NOT NULL
        CHECK (shadow_strategy_code = 'V14-TOP30-FWD-R1'),
    micro_strategy_code text NOT NULL
        CHECK (micro_strategy_code = 'V14-MICRO-PILOT-R1'),
    model_version text NOT NULL,
    artifact_checksum char(64) NOT NULL,
    factor_trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    planned_start_date date NOT NULL,
    shadow_target_count integer NOT NULL CHECK (shadow_target_count = 30),
    holding_trade_days integer NOT NULL CHECK (holding_trade_days = 20),
    rebalance_trade_days integer NOT NULL CHECK (rebalance_trade_days = 20),
    required_window_count integer NOT NULL CHECK (required_window_count = 3),
    window_schedule jsonb NOT NULL,
    shadow_policy jsonb NOT NULL,
    micro_pilot_policy jsonb NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    formal_promotion_allowed boolean NOT NULL DEFAULT false
        CHECK (formal_promotion_allowed = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    intraday_model_changes_allowed boolean NOT NULL DEFAULT false
        CHECK (intraday_model_changes_allowed = false),
    CHECK (planned_start_date = signal_available_date)
);

CREATE TABLE IF NOT EXISTS model_v14_forward_trial_shadow_member (
    plan_id uuid NOT NULL REFERENCES model_v14_forward_trial_plan(id),
    universe_rank integer NOT NULL CHECK (universe_rank BETWEEN 1 AND 30),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    raw_score double precision NOT NULL,
    universe_percentile numeric(12, 8) NOT NULL,
    input_fingerprint char(64) NOT NULL,
    PRIMARY KEY (plan_id, universe_rank),
    UNIQUE (plan_id, ts_code)
);

CREATE TABLE IF NOT EXISTS model_v14_forward_trial_micro_member (
    plan_id uuid NOT NULL REFERENCES model_v14_forward_trial_plan(id),
    observation_rank integer NOT NULL CHECK (observation_rank BETWEEN 1 AND 8),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    name text NOT NULL,
    industry text,
    selection_reason text NOT NULL,
    opposing_evidence jsonb NOT NULL,
    risk_items jsonb NOT NULL,
    data_cutoff jsonb NOT NULL,
    model_evidence jsonb NOT NULL,
    PRIMARY KEY (plan_id, observation_rank),
    UNIQUE (plan_id, ts_code)
);

ALTER TABLE manual_pretrade_check
    ADD COLUMN IF NOT EXISTS model_trial_plan_id uuid
        REFERENCES model_v14_forward_trial_plan(id);

ALTER TABLE manual_pretrade_check
    DROP CONSTRAINT IF EXISTS manual_pretrade_v14_trial_lineage_check;

ALTER TABLE manual_pretrade_check
    ADD CONSTRAINT manual_pretrade_v14_trial_lineage_check CHECK (
        research_template_code IS DISTINCT FROM 'v14_micro_pilot'
        OR model_trial_plan_id IS NOT NULL
    );

ALTER TABLE manual_trade_fill
    ADD COLUMN IF NOT EXISTS model_trial_plan_id uuid
        REFERENCES model_v14_forward_trial_plan(id);

ALTER TABLE manual_trade_fill
    DROP CONSTRAINT IF EXISTS manual_fill_v14_trial_lineage_check;

ALTER TABLE manual_trade_fill
    ADD CONSTRAINT manual_fill_v14_trial_lineage_check CHECK (
        research_template_code IS DISTINCT FROM 'v14_micro_pilot'
        OR model_trial_plan_id IS NOT NULL
    );

CREATE INDEX IF NOT EXISTS model_v14_forward_trial_latest_idx
    ON model_v14_forward_trial_plan(planned_start_date DESC, created_at DESC);

CREATE INDEX IF NOT EXISTS manual_pretrade_v14_trial_idx
    ON manual_pretrade_check(model_trial_plan_id, created_at DESC)
    WHERE model_trial_plan_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS manual_fill_v14_trial_idx
    ON manual_trade_fill(model_trial_plan_id, trade_date DESC)
    WHERE model_trial_plan_id IS NOT NULL;

CREATE OR REPLACE FUNCTION deny_v14_forward_trial_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'V1.4 forward trial evidence is append-only';
END;
$$;

DROP TRIGGER IF EXISTS model_v14_forward_trial_plan_append_only
    ON model_v14_forward_trial_plan;
CREATE TRIGGER model_v14_forward_trial_plan_append_only
BEFORE UPDATE OR DELETE ON model_v14_forward_trial_plan
FOR EACH ROW EXECUTE FUNCTION deny_v14_forward_trial_mutation();

DROP TRIGGER IF EXISTS model_v14_forward_trial_shadow_member_append_only
    ON model_v14_forward_trial_shadow_member;
CREATE TRIGGER model_v14_forward_trial_shadow_member_append_only
BEFORE UPDATE OR DELETE ON model_v14_forward_trial_shadow_member
FOR EACH ROW EXECUTE FUNCTION deny_v14_forward_trial_mutation();

DROP TRIGGER IF EXISTS model_v14_forward_trial_micro_member_append_only
    ON model_v14_forward_trial_micro_member;
CREATE TRIGGER model_v14_forward_trial_micro_member_append_only
BEFORE UPDATE OR DELETE ON model_v14_forward_trial_micro_member
FOR EACH ROW EXECUTE FUNCTION deny_v14_forward_trial_mutation();

COMMENT ON TABLE model_v14_forward_trial_plan IS
    'Immutable dual-track V1.4 trial: scientific Top30 shadow evidence plus a separately identified personal manual micro pilot.';
COMMENT ON TABLE model_v14_forward_trial_shadow_member IS
    'Frozen V1.4 Top30 ranking at trial start; only this track may contribute to V1.4 forward model evidence.';
COMMENT ON TABLE model_v14_forward_trial_micro_member IS
    'Five-to-eight manually reviewed names for operational learning; its performance cannot prove Top30 model performance.';
COMMENT ON COLUMN manual_pretrade_check.model_trial_plan_id IS
    'Explicit V1.4 micro-pilot lineage. It never authorizes or routes an order.';
COMMENT ON COLUMN manual_trade_fill.model_trial_plan_id IS
    'V1.4 micro-pilot lineage copied from the pre-trade check for separate attribution.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON model_v14_forward_trial_plan TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_v14_forward_trial_shadow_member TO jiuzhang_app;
        GRANT SELECT, INSERT ON model_v14_forward_trial_micro_member TO jiuzhang_app;
    END IF;
END
$$;
