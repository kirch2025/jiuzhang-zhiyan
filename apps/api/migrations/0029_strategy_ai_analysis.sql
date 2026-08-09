CREATE TABLE IF NOT EXISTS strategy_ai_analysis (
    id uuid PRIMARY KEY,
    scope text NOT NULL CHECK (
        scope IN (
            'overview', 'execution', 'forward',
            'risk', 'stability', 'audit'
        )
    ),
    status text NOT NULL CHECK (
        status IN ('running', 'succeeded', 'failed')
    ),
    evidence_hash char(64) NOT NULL,
    evidence_snapshot jsonb NOT NULL,
    analysis_result jsonb,
    provider text NOT NULL CHECK (provider = 'mimo'),
    model_id text NOT NULL,
    prompt_version text NOT NULL,
    error_message text,
    requested_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);

CREATE INDEX IF NOT EXISTS strategy_ai_analysis_scope_idx
    ON strategy_ai_analysis(scope, requested_at DESC);

CREATE INDEX IF NOT EXISTS strategy_ai_analysis_evidence_idx
    ON strategy_ai_analysis(scope, evidence_hash, requested_at DESC)
    WHERE status = 'succeeded';
