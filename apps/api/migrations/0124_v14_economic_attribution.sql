CREATE TABLE IF NOT EXISTS model_v14_economic_attribution_snapshot (
    id uuid PRIMARY KEY,
    source_model_run_id uuid NOT NULL REFERENCES model_research_run(id),
    source_model_comparison_batch_id uuid NOT NULL
        REFERENCES backtest_model_comparison_batch(id),
    model_version text NOT NULL,
    artifact_checksum char(64) NOT NULL,
    diagnostic_version text NOT NULL,
    status text NOT NULL CHECK (status = 'evidence_ready'),
    diagnostic jsonb NOT NULL,
    evidence_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    training_performed boolean NOT NULL DEFAULT false
        CHECK (training_performed = false),
    model_changed boolean NOT NULL DEFAULT false
        CHECK (model_changed = false),
    portfolio_rule_changed boolean NOT NULL DEFAULT false
        CHECK (portfolio_rule_changed = false),
    promotion_authorized boolean NOT NULL DEFAULT false
        CHECK (promotion_authorized = false),
    automatic_execution_allowed boolean NOT NULL DEFAULT false
        CHECK (automatic_execution_allowed = false),
    UNIQUE (source_model_run_id, artifact_checksum, diagnostic_version)
);

CREATE INDEX IF NOT EXISTS model_v14_economic_attribution_latest_idx
    ON model_v14_economic_attribution_snapshot(created_at DESC);

CREATE OR REPLACE FUNCTION deny_model_v14_economic_attribution_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'V1.4 economic attribution snapshots are append-only';
END;
$$;

DROP TRIGGER IF EXISTS model_v14_economic_attribution_append_only
    ON model_v14_economic_attribution_snapshot;
CREATE TRIGGER model_v14_economic_attribution_append_only
BEFORE UPDATE OR DELETE ON model_v14_economic_attribution_snapshot
FOR EACH ROW EXECUTE FUNCTION deny_model_v14_economic_attribution_mutation();

COMMENT ON TABLE model_v14_economic_attribution_snapshot IS
    'Immutable inference-only V1.4 decile, Top20, style, market-regime and portfolio-transmission attribution; never trains, changes ranking, promotes a model or executes trades.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON model_v14_economic_attribution_snapshot TO jiuzhang_app;
    END IF;
END
$$;
