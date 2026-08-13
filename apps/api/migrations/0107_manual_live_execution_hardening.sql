CREATE TABLE IF NOT EXISTS manual_account_daily_cash_confirmation (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES manual_trading_account(id),
    trade_date date NOT NULL,
    broker_cash_balance_cny numeric(24, 2) NOT NULL CHECK (broker_cash_balance_cny >= 0),
    ledger_cash_balance_cny numeric(24, 2) NOT NULL CHECK (ledger_cash_balance_cny >= 0),
    difference_cny numeric(24, 2) NOT NULL,
    confirmation_status text NOT NULL CHECK (
        confirmation_status IN ('matched', 'mismatch')
    ),
    broker_account_reference text NOT NULL CHECK (length(btrim(broker_account_reference)) > 0),
    note text,
    confirmed_by text NOT NULL,
    confirmed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (difference_cny = broker_cash_balance_cny - ledger_cash_balance_cny),
    CHECK (
        (confirmation_status = 'matched' AND difference_cny = 0)
        OR (confirmation_status = 'mismatch' AND difference_cny <> 0)
    )
);

CREATE INDEX IF NOT EXISTS manual_daily_cash_confirmation_lookup_idx
    ON manual_account_daily_cash_confirmation(account_id, trade_date, confirmed_at DESC);

DROP TRIGGER IF EXISTS manual_daily_cash_confirmation_append_only
    ON manual_account_daily_cash_confirmation;
CREATE TRIGGER manual_daily_cash_confirmation_append_only
BEFORE UPDATE OR DELETE ON manual_account_daily_cash_confirmation
FOR EACH ROW EXECUTE FUNCTION prevent_manual_evidence_mutation();

CREATE UNIQUE INDEX IF NOT EXISTS manual_trade_fill_precheck_unique_idx
    ON manual_trade_fill(pretrade_check_id);

CREATE UNIQUE INDEX IF NOT EXISTS manual_trade_fill_broker_reference_unique_idx
    ON manual_trade_fill(account_id, broker_reference)
    WHERE broker_reference IS NOT NULL AND length(btrim(broker_reference)) > 0;

CREATE UNIQUE INDEX IF NOT EXISTS manual_cash_flow_external_reference_unique_idx
    ON manual_account_cash_flow(account_id, external_reference)
    WHERE external_reference IS NOT NULL AND length(btrim(external_reference)) > 0;

COMMENT ON TABLE manual_account_daily_cash_confirmation IS
    'Append-only daily comparison of the manual ledger cash and the external broker available cash. A matched row is required before live manual precheck.';

