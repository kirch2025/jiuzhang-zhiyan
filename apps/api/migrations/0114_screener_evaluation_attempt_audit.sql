CREATE TABLE IF NOT EXISTS screener_evaluation_attempt (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('rejected', 'failed')),
    requested_as_of_date date,
    template_code text,
    request jsonb NOT NULL,
    error_code text NOT NULL,
    error_message text NOT NULL,
    request_id text,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (request_id IS NULL OR length(request_id) BETWEEN 8 AND 128)
);

CREATE INDEX IF NOT EXISTS screener_evaluation_attempt_occurred_idx
    ON screener_evaluation_attempt(occurred_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT, INSERT ON screener_evaluation_attempt TO jiuzhang_app;
    END IF;
END
$$;

COMMENT ON TABLE screener_evaluation_attempt IS
    'Sanitized audit receipts for governed rejections and unexpected screener failures; successful evaluations remain authoritative in screener_evaluation_run.';
COMMENT ON COLUMN screener_evaluation_attempt.error_message IS
    'Governed rejection text or unexpected exception class only; stack traces and secrets are never persisted here.';
