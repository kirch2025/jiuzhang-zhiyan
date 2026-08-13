CREATE TABLE IF NOT EXISTS manual_daily_candidate_freeze (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    trade_date date NOT NULL,
    screener_run_id uuid NOT NULL REFERENCES screener_evaluation_run(id),
    result_digest char(64) NOT NULL,
    candidate_count integer NOT NULL CHECK (candidate_count > 0),
    factor_trade_date date NOT NULL,
    signal_available_date date NOT NULL,
    ranking_model text NOT NULL,
    ranking_policy_version text NOT NULL,
    frozen_by text NOT NULL,
    frozen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(account_id, trade_date)
);

CREATE INDEX IF NOT EXISTS manual_daily_candidate_freeze_run_idx
    ON manual_daily_candidate_freeze(screener_run_id);

DROP TRIGGER IF EXISTS manual_daily_candidate_freeze_append_only
    ON manual_daily_candidate_freeze;
CREATE TRIGGER manual_daily_candidate_freeze_append_only
BEFORE UPDATE OR DELETE ON manual_daily_candidate_freeze
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

ALTER TABLE manual_pretrade_check
    ADD COLUMN IF NOT EXISTS daily_candidate_freeze_id uuid
        REFERENCES manual_daily_candidate_freeze(id),
    ADD COLUMN IF NOT EXISTS screener_signal_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE manual_trade_fill
    ADD COLUMN IF NOT EXISTS daily_candidate_freeze_id uuid
        REFERENCES manual_daily_candidate_freeze(id),
    ADD COLUMN IF NOT EXISTS screener_signal_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON TABLE manual_daily_candidate_freeze IS
    'One immutable screener run selected for a manual account trade date. Later research runs cannot silently replace the daily execution evidence.';

