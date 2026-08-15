-- Preserve upstream event time separately from collector and persistence time.
-- Existing collector-only rows are deliberately marked unverified.

ALTER TABLE intraday_market_quote_current
    ADD COLUMN IF NOT EXISTS source_event_time timestamptz,
    ADD COLUMN IF NOT EXISTS received_at timestamptz,
    ADD COLUMN IF NOT EXISTS transport_latency_ms integer,
    ADD COLUMN IF NOT EXISTS freshness_status text NOT NULL DEFAULT 'unverified';

UPDATE intraday_market_quote_current
SET received_at = captured_at
WHERE received_at IS NULL;

ALTER TABLE intraday_market_quote_current
    ALTER COLUMN received_at SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'intraday_market_quote_current_time_order_ck'
    ) THEN
        ALTER TABLE intraday_market_quote_current
            ADD CONSTRAINT intraday_market_quote_current_time_order_ck
            CHECK (
                source_event_time IS NULL
                OR source_event_time <= received_at + interval '5 seconds'
            );
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'intraday_market_quote_current_latency_ck'
    ) THEN
        ALTER TABLE intraday_market_quote_current
            ADD CONSTRAINT intraday_market_quote_current_latency_ck
            CHECK (transport_latency_ms IS NULL OR transport_latency_ms >= 0);
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'intraday_market_quote_current_freshness_ck'
    ) THEN
        ALTER TABLE intraday_market_quote_current
            ADD CONSTRAINT intraday_market_quote_current_freshness_ck
            CHECK (
                freshness_status IN (
                    'realtime', 'delayed', 'preopen', 'frozen',
                    'closed', 'stale', 'unverified'
                )
            );
    END IF;
END $$;

COMMENT ON COLUMN intraday_market_quote_current.source_event_time IS
    'Provider event timestamp. NULL means the provider did not expose verifiable event time.';
COMMENT ON COLUMN intraday_market_quote_current.received_at IS
    'Timestamp when the Jiuzhang collector received the provider payload.';
COMMENT ON COLUMN intraday_market_quote_current.freshness_status IS
    'Freshness classification; collector time alone can never produce realtime.';

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT SELECT ON intraday_market_quote_current TO jiuzhang_app;
    END IF;
END
$$;
