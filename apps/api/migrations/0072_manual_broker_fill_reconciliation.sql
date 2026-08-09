CREATE TABLE IF NOT EXISTS manual_broker_statement_line (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    broker_reference text NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    side text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    trade_date date NOT NULL,
    executed_at timestamptz NOT NULL,
    share_quantity numeric(24, 0) NOT NULL CHECK (share_quantity > 0),
    execution_price numeric(20, 6) NOT NULL CHECK (execution_price > 0),
    gross_amount_cny numeric(24, 2) NOT NULL CHECK (gross_amount_cny > 0),
    commission_cny numeric(24, 2) NOT NULL DEFAULT 0 CHECK (commission_cny >= 0),
    stamp_duty_cny numeric(24, 2) NOT NULL DEFAULT 0 CHECK (stamp_duty_cny >= 0),
    other_fee_cny numeric(24, 2) NOT NULL DEFAULT 0 CHECK (other_fee_cny >= 0),
    input_source text NOT NULL DEFAULT 'manual_normalized_broker_statement'
        CHECK (input_source = 'manual_normalized_broker_statement'),
    source_fingerprint char(64) NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE(account_id, broker_reference)
);

CREATE TABLE IF NOT EXISTS manual_broker_fill_reconciliation (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    statement_line_id uuid NOT NULL UNIQUE
        REFERENCES manual_broker_statement_line(id),
    fill_id uuid REFERENCES manual_trade_fill(id),
    reconciliation_status text NOT NULL CHECK (
        reconciliation_status IN ('exact_match', 'mismatch', 'unmatched')
    ),
    differences jsonb NOT NULL DEFAULT '{}'::jsonb,
    reconciled_by text NOT NULL,
    reconciled_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    automatic_order boolean NOT NULL DEFAULT false CHECK (automatic_order = false)
);

CREATE INDEX IF NOT EXISTS manual_broker_reconciliation_status_idx
    ON manual_broker_fill_reconciliation(
        account_id, reconciliation_status, reconciled_at DESC
    );

DROP TRIGGER IF EXISTS manual_broker_statement_append_only
    ON manual_broker_statement_line;
CREATE TRIGGER manual_broker_statement_append_only
BEFORE UPDATE OR DELETE ON manual_broker_statement_line
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

DROP TRIGGER IF EXISTS manual_broker_reconciliation_append_only
    ON manual_broker_fill_reconciliation;
CREATE TRIGGER manual_broker_reconciliation_append_only
BEFORE UPDATE OR DELETE ON manual_broker_fill_reconciliation
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

COMMENT ON TABLE manual_broker_statement_line IS
    'Human-normalized append-only external broker statement evidence; no broker connection or order capability.';
COMMENT ON TABLE manual_broker_fill_reconciliation IS
    'Field-level comparison between an entered fill and one external broker statement line.';
