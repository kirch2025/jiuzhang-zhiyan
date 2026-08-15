CREATE TABLE IF NOT EXISTS screener_ai_review_run (
    id uuid PRIMARY KEY,
    screener_run_id uuid NOT NULL REFERENCES screener_evaluation_run(id),
    status text NOT NULL CHECK (status IN ('succeeded', 'failed')),
    source_candidate_count integer NOT NULL CHECK (
        source_candidate_count BETWEEN 1 AND 20
    ),
    target_count integer NOT NULL CHECK (target_count BETWEEN 5 AND 10),
    retained_count integer NOT NULL DEFAULT 0 CHECK (
        retained_count BETWEEN 0 AND target_count
    ),
    as_of_date date NOT NULL,
    factor_trade_date date NOT NULL,
    ranking_model text NOT NULL,
    ranking_policy_version text NOT NULL,
    provider text NOT NULL CHECK (provider = 'mimo'),
    model_id text NOT NULL,
    prompt_version text NOT NULL,
    evidence_hash char(64) NOT NULL,
    evidence_snapshot jsonb NOT NULL,
    output_hash char(64),
    summary text,
    policy_evidence_status text NOT NULL DEFAULT 'unavailable' CHECK (
        policy_evidence_status IN ('unavailable', 'partial', 'available')
    ),
    error_message text,
    manual_only boolean NOT NULL DEFAULT true CHECK (manual_only = true),
    automatic_execution_allowed boolean NOT NULL DEFAULT false CHECK (
        automatic_execution_allowed = false
    ),
    requested_at timestamptz NOT NULL,
    completed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        (status = 'succeeded' AND output_hash IS NOT NULL AND error_message IS NULL)
        OR
        (status = 'failed' AND output_hash IS NULL AND error_message IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS screener_ai_review_run_lookup_idx
    ON screener_ai_review_run(screener_run_id, completed_at DESC);

CREATE INDEX IF NOT EXISTS screener_ai_review_run_success_dedupe_idx
    ON screener_ai_review_run(
        screener_run_id, target_count, evidence_hash, model_id, prompt_version
    )
    WHERE status = 'succeeded';

CREATE TABLE IF NOT EXISTS screener_ai_review_item (
    review_run_id uuid NOT NULL REFERENCES screener_ai_review_run(id),
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    original_rank integer NOT NULL CHECK (original_rank BETWEEN 1 AND 20),
    review_rank integer CHECK (review_rank BETWEEN 1 AND 10),
    decision text NOT NULL CHECK (
        decision IN ('retain', 'watch', 'drop', 'insufficient')
    ),
    confidence text NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    positive_evidence jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
        jsonb_typeof(positive_evidence) = 'array'
    ),
    negative_evidence jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
        jsonb_typeof(negative_evidence) = 'array'
    ),
    conflicts jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
        jsonb_typeof(conflicts) = 'array'
    ),
    missing_evidence jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (
        jsonb_typeof(missing_evidence) = 'array'
    ),
    rationale text NOT NULL,
    evidence_references jsonb NOT NULL CHECK (
        jsonb_typeof(evidence_references) = 'array'
    ),
    policy_evidence_status text NOT NULL DEFAULT 'unavailable' CHECK (
        policy_evidence_status IN ('unavailable', 'partial', 'available')
    ),
    PRIMARY KEY (review_run_id, ts_code),
    UNIQUE (review_run_id, original_rank),
    CHECK (
        (decision = 'retain' AND review_rank IS NOT NULL)
        OR
        (decision <> 'retain' AND review_rank IS NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS screener_ai_review_item_rank_idx
    ON screener_ai_review_item(review_run_id, review_rank)
    WHERE review_rank IS NOT NULL;

CREATE OR REPLACE FUNCTION deny_screener_ai_review_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'screener AI review evidence is append-only';
END;
$$;

DROP TRIGGER IF EXISTS screener_ai_review_run_append_only
    ON screener_ai_review_run;
CREATE TRIGGER screener_ai_review_run_append_only
BEFORE UPDATE OR DELETE ON screener_ai_review_run
FOR EACH ROW EXECUTE FUNCTION deny_screener_ai_review_mutation();

DROP TRIGGER IF EXISTS screener_ai_review_item_append_only
    ON screener_ai_review_item;
CREATE TRIGGER screener_ai_review_item_append_only
BEFORE UPDATE OR DELETE ON screener_ai_review_item
FOR EACH ROW EXECUTE FUNCTION deny_screener_ai_review_mutation();

COMMENT ON TABLE screener_ai_review_run IS
    'Append-only, on-demand AI evidence adjudication over an immutable screener run. It never authorizes execution.';
COMMENT ON COLUMN screener_ai_review_run.evidence_snapshot IS
    'Frozen public research evidence only. Credentials, accounts, positions, orders and personal data are forbidden.';
COMMENT ON COLUMN screener_ai_review_run.policy_evidence_status IS
    'Policy evidence must remain unavailable until traceable policy documents are ingested with point-in-time semantics.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON screener_ai_review_run TO jiuzhang_app;
        GRANT SELECT, INSERT ON screener_ai_review_item TO jiuzhang_app;
    END IF;
END
$$;
