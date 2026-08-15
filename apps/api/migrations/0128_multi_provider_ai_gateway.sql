ALTER TABLE strategy_ai_analysis
    DROP CONSTRAINT IF EXISTS strategy_ai_analysis_provider_check;
ALTER TABLE strategy_ai_analysis
    ADD CONSTRAINT strategy_ai_analysis_provider_check
    CHECK (provider ~ '^[a-z0-9_-]{2,48}$');

ALTER TABLE security_ai_analysis
    DROP CONSTRAINT IF EXISTS security_ai_analysis_provider_check;
ALTER TABLE security_ai_analysis
    ADD CONSTRAINT security_ai_analysis_provider_check
    CHECK (provider ~ '^[a-z0-9_-]{2,48}$');

ALTER TABLE screener_ai_review_run
    DROP CONSTRAINT IF EXISTS screener_ai_review_run_provider_check;
ALTER TABLE screener_ai_review_run
    ADD CONSTRAINT screener_ai_review_run_provider_check
    CHECK (provider ~ '^[a-z0-9_-]{2,48}$');

ALTER TABLE screener_ai_review_attempt_event
    ADD COLUMN IF NOT EXISTS provider text NOT NULL DEFAULT 'mimo';
ALTER TABLE screener_ai_review_attempt_event
    DROP CONSTRAINT IF EXISTS screener_ai_review_attempt_event_provider_check;
ALTER TABLE screener_ai_review_attempt_event
    ADD CONSTRAINT screener_ai_review_attempt_event_provider_check
    CHECK (provider ~ '^[a-z0-9_-]{2,48}$');

COMMENT ON COLUMN strategy_ai_analysis.provider IS
    'Configured OpenAI-compatible provider identity used for this immutable analysis run.';
COMMENT ON COLUMN security_ai_analysis.provider IS
    'Configured OpenAI-compatible provider identity used for this immutable security research run.';
COMMENT ON COLUMN screener_ai_review_run.provider IS
    'Configured OpenAI-compatible provider identity used for this immutable candidate review.';
COMMENT ON COLUMN screener_ai_review_attempt_event.provider IS
    'Provider identity frozen when the review attempt started; never contains credentials.';
