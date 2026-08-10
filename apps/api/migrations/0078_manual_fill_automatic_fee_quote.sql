ALTER TABLE manual_trade_fill
    ADD COLUMN IF NOT EXISTS fee_calculation_source text NOT NULL
        DEFAULT 'manual_actual_entry',
    ADD COLUMN IF NOT EXISTS fee_policy_snapshot jsonb NOT NULL
        DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS fee_quote_fingerprint char(64),
    ADD COLUMN IF NOT EXISTS fee_confirmed_by text,
    ADD COLUMN IF NOT EXISTS fee_confirmed_at timestamptz;

ALTER TABLE manual_trade_fill
    DROP CONSTRAINT IF EXISTS manual_trade_fill_fee_calculation_source_check;

ALTER TABLE manual_trade_fill
    ADD CONSTRAINT manual_trade_fill_fee_calculation_source_check CHECK (
        fee_calculation_source IN (
            'manual_actual_entry',
            'system_standard_estimate_confirmed'
        )
    );

ALTER TABLE manual_trade_fill
    ADD CONSTRAINT manual_trade_fill_fee_confirmation_check CHECK (
        fee_calculation_source <> 'system_standard_estimate_confirmed'
        OR (
            fee_quote_fingerprint IS NOT NULL
            AND fee_confirmed_by IS NOT NULL
            AND fee_confirmed_at IS NOT NULL
            AND fee_policy_snapshot <> '{}'::jsonb
        )
    );

COMMENT ON COLUMN manual_trade_fill.fee_calculation_source IS
    'Whether fees came from legacy manual actual entry or a user-confirmed system estimate.';
COMMENT ON COLUMN manual_trade_fill.fee_policy_snapshot IS
    'Immutable Decimal fee policy snapshot used for this fill; broker statement remains final authority.';
COMMENT ON COLUMN manual_trade_fill.fee_quote_fingerprint IS
    'SHA-256 fingerprint binding the displayed fee quote to side, shares, price and policy.';
