ALTER TABLE screener_ai_review_run
    ADD COLUMN IF NOT EXISTS candidate_fingerprint char(64),
    ADD COLUMN IF NOT EXISTS reused_from_review_id uuid
        REFERENCES screener_ai_review_run(id);

ALTER TABLE screener_ai_review_run
    DROP CONSTRAINT IF EXISTS screener_ai_review_candidate_fingerprint_check;
ALTER TABLE screener_ai_review_run
    ADD CONSTRAINT screener_ai_review_candidate_fingerprint_check CHECK (
        candidate_fingerprint IS NULL
        OR length(trim(candidate_fingerprint)) = 64
    );

CREATE INDEX IF NOT EXISTS screener_ai_review_semantic_reuse_idx
    ON screener_ai_review_run(
        candidate_fingerprint,
        target_count,
        model_id,
        prompt_version,
        completed_at DESC
    )
    WHERE status = 'succeeded' AND candidate_fingerprint IS NOT NULL;

CREATE TABLE IF NOT EXISTS screener_ai_review_attempt_event (
    id uuid PRIMARY KEY,
    attempt_id uuid NOT NULL,
    screener_run_id uuid NOT NULL REFERENCES screener_evaluation_run(id),
    review_run_id uuid REFERENCES screener_ai_review_run(id),
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    target_count integer NOT NULL CHECK (target_count BETWEEN 5 AND 10),
    candidate_fingerprint char(64) NOT NULL CHECK (
        length(trim(candidate_fingerprint)) = 64
    ),
    model_id text NOT NULL,
    prompt_version text NOT NULL,
    error_message text,
    reused_from_review_id uuid REFERENCES screener_ai_review_run(id),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (attempt_id, status),
    CHECK (
        (status = 'failed' AND error_message IS NOT NULL)
        OR (status <> 'failed' AND error_message IS NULL)
    ),
    CHECK (
        (status = 'running' AND review_run_id IS NULL)
        OR (status <> 'running' AND review_run_id IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS screener_ai_review_attempt_latest_idx
    ON screener_ai_review_attempt_event(screener_run_id, occurred_at DESC);

DROP TRIGGER IF EXISTS screener_ai_review_attempt_event_append_only
    ON screener_ai_review_attempt_event;
CREATE TRIGGER screener_ai_review_attempt_event_append_only
BEFORE UPDATE OR DELETE ON screener_ai_review_attempt_event
FOR EACH ROW EXECUTE FUNCTION deny_screener_ai_review_mutation();

COMMENT ON TABLE screener_ai_review_attempt_event IS
    'Append-only runtime events for one on-demand AI review attempt. Running, success and failure are never overwritten.';
COMMENT ON COLUMN screener_ai_review_run.candidate_fingerprint IS
    'Semantic evidence fingerprint excluding the ephemeral screener run id; permits audited reuse only for equivalent evidence.';
COMMENT ON COLUMN screener_ai_review_run.reused_from_review_id IS
    'Prior successful review copied into this immutable screener-run lineage without another model call.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON screener_ai_review_attempt_event TO jiuzhang_app;
    END IF;
END
$$;
