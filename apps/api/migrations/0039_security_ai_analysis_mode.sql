ALTER TABLE security_ai_analysis
    ADD COLUMN IF NOT EXISTS analysis_mode text NOT NULL DEFAULT 'standard';

ALTER TABLE security_ai_analysis
    DROP CONSTRAINT IF EXISTS security_ai_analysis_mode_check;

ALTER TABLE security_ai_analysis
    ADD CONSTRAINT security_ai_analysis_mode_check
    CHECK (analysis_mode IN ('standard', 'deep'));

DROP INDEX IF EXISTS security_ai_analysis_evidence_idx;

CREATE INDEX IF NOT EXISTS security_ai_analysis_evidence_idx
    ON security_ai_analysis(ts_code, analysis_mode, evidence_hash, requested_at DESC)
    WHERE status = 'succeeded';

CREATE INDEX IF NOT EXISTS security_ai_analysis_mode_idx
    ON security_ai_analysis(ts_code, analysis_mode, requested_at DESC);
