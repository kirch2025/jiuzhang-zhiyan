ALTER TABLE manual_pretrade_check
    ADD COLUMN IF NOT EXISTS quant_rating_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb;

COMMENT ON COLUMN manual_pretrade_check.quant_rating_snapshot IS
    'T-1 frozen research rating captured before a human external-broker trade; never an order.';
