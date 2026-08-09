-- Preserve the source-supplied intraday OHLC fields needed by the security
-- research drawer. These nullable columns keep older snapshots readable and
-- must never be backfilled from the current price.

ALTER TABLE intraday_market_quote_current
    ADD COLUMN IF NOT EXISTS open numeric(20, 6),
    ADD COLUMN IF NOT EXISTS high numeric(20, 6),
    ADD COLUMN IF NOT EXISTS low numeric(20, 6);

COMMENT ON COLUMN intraday_market_quote_current.open IS
    'TDX current daily candle open; null when the supplier did not return it';
COMMENT ON COLUMN intraday_market_quote_current.high IS
    'TDX current daily candle high; null when the supplier did not return it';
COMMENT ON COLUMN intraday_market_quote_current.low IS
    'TDX current daily candle low; null when the supplier did not return it';
