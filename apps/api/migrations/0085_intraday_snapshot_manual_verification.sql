CREATE TABLE IF NOT EXISTS intraday_security_snapshot_verification (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    trade_date date NOT NULL,
    captured_at timestamptz NOT NULL,
    source text NOT NULL,
    snapshot_price numeric(24, 6) NOT NULL,
    verification_status text NOT NULL DEFAULT 'confirmed',
    verifier_user_id uuid NOT NULL REFERENCES app_user(id),
    verifier_username text NOT NULL,
    verified_at timestamptz NOT NULL DEFAULT now(),
    evidence_note text NOT NULL DEFAULT '人工已复核收盘快照，仅作为执行参考，不升级为权威日线',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (ts_code, trade_date, captured_at),
    CHECK (verification_status = 'confirmed'),
    CHECK (snapshot_price >= 0)
);

CREATE INDEX IF NOT EXISTS intraday_snapshot_verification_lookup_idx
    ON intraday_security_snapshot_verification(ts_code, trade_date DESC, captured_at DESC);

COMMENT ON TABLE intraday_security_snapshot_verification IS
    'Append-only manual acknowledgement of a closed-session TDX snapshot. Confirmation never promotes the snapshot to authoritative daily data.';

COMMENT ON COLUMN intraday_security_snapshot_verification.evidence_note IS
    'Human review boundary. The acknowledgement is execution-reference evidence only and must not enter factors, valuation or backtests.';
