CREATE TABLE IF NOT EXISTS intraday_snapshot_verification_batch (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_run_id uuid NOT NULL REFERENCES intraday_market_snapshot_run(id),
    trade_date date NOT NULL,
    captured_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('confirmed', 'partial')),
    eligible_count integer NOT NULL CHECK (eligible_count >= 0),
    passed_count integer NOT NULL CHECK (passed_count >= 0),
    failed_count integer NOT NULL CHECK (failed_count >= 0),
    newly_confirmed_count integer NOT NULL CHECK (newly_confirmed_count >= 0),
    verifier_user_id uuid NOT NULL REFERENCES app_user(id),
    verifier_username text NOT NULL,
    verified_at timestamptz NOT NULL DEFAULT now(),
    validation_version text NOT NULL DEFAULT 'intraday-close-batch-v1.0',
    evidence_note text NOT NULL DEFAULT '全市场收盘快照规则核验，仅作人工执行参考，不升级为权威日线',
    UNIQUE (snapshot_run_id),
    CHECK (passed_count + failed_count = eligible_count),
    CHECK (newly_confirmed_count <= passed_count)
);

ALTER TABLE intraday_security_snapshot_verification
    ADD COLUMN IF NOT EXISTS verification_batch_id uuid
        REFERENCES intraday_snapshot_verification_batch(id);

CREATE INDEX IF NOT EXISTS intraday_snapshot_verification_batch_time_idx
    ON intraday_snapshot_verification_batch(trade_date DESC, verified_at DESC);

COMMENT ON TABLE intraday_snapshot_verification_batch IS
    'One bounded full-market validation receipt for a closed TDX snapshot run. Failed rows are counted but never marked confirmed.';
