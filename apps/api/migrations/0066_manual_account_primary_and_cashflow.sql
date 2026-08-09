ALTER TABLE manual_trading_account
    DROP CONSTRAINT IF EXISTS manual_trading_account_check1;

ALTER TABLE manual_trading_account
    ADD COLUMN IF NOT EXISTS risk_controls_mode text NOT NULL DEFAULT 'advisory'
        CHECK (risk_controls_mode = 'advisory'),
    ADD COLUMN IF NOT EXISTS performance_primary boolean NOT NULL DEFAULT true
        CHECK (performance_primary = true);

ALTER TABLE manual_pretrade_check
    ADD COLUMN IF NOT EXISTS warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS hard_block_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS acknowledgement_required boolean NOT NULL DEFAULT false;

ALTER TABLE manual_trade_fill
    ADD COLUMN IF NOT EXISTS gate_exception boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS gate_exception_reason text;

CREATE TABLE IF NOT EXISTS manual_account_cash_flow (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    flow_type text NOT NULL CHECK (flow_type IN ('DEPOSIT', 'WITHDRAWAL')),
    occurred_at timestamptz NOT NULL,
    amount_cny numeric(24, 2) NOT NULL CHECK (amount_cny > 0),
    cash_balance_before_cny numeric(24, 2) NOT NULL CHECK (cash_balance_before_cny >= 0),
    cash_balance_after_cny numeric(24, 2) NOT NULL CHECK (cash_balance_after_cny >= 0),
    external_reference text,
    note text,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(account_id, external_reference),
    CHECK (
        (flow_type='DEPOSIT' AND cash_balance_after_cny=cash_balance_before_cny+amount_cny)
        OR
        (flow_type='WITHDRAWAL' AND cash_balance_after_cny=cash_balance_before_cny-amount_cny)
    )
);

CREATE INDEX IF NOT EXISTS manual_account_cash_flow_lookup_idx
    ON manual_account_cash_flow(account_id, occurred_at DESC);

DROP TRIGGER IF EXISTS manual_cash_flow_append_only ON manual_account_cash_flow;
CREATE TRIGGER manual_cash_flow_append_only
BEFORE UPDATE OR DELETE ON manual_account_cash_flow
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

COMMENT ON TABLE manual_account_cash_flow IS
    'Append-only external deposits and withdrawals. Cash flows are excluded from investment PnL.';
COMMENT ON COLUMN manual_trading_account.risk_controls_mode IS
    'Position concentration and operating-window thresholds are advisory; exchange and accounting invariants remain hard.';
