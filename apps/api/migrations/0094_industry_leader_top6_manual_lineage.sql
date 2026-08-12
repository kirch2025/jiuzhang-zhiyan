ALTER TABLE manual_pretrade_check
    ADD COLUMN IF NOT EXISTS research_template_code text,
    ADD COLUMN IF NOT EXISTS research_observation_run_id uuid
        REFERENCES industry_leader_observation_run(id),
    ADD COLUMN IF NOT EXISTS research_signal_snapshot jsonb
        NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE manual_pretrade_check
    DROP CONSTRAINT IF EXISTS manual_pretrade_industry_leader_lineage_check;

ALTER TABLE manual_pretrade_check
    ADD CONSTRAINT manual_pretrade_industry_leader_lineage_check CHECK (
        research_template_code IS DISTINCT FROM 'industry_leader'
        OR research_observation_run_id IS NOT NULL
    );

ALTER TABLE manual_trade_fill
    ADD COLUMN IF NOT EXISTS research_template_code text,
    ADD COLUMN IF NOT EXISTS research_observation_run_id uuid
        REFERENCES industry_leader_observation_run(id),
    ADD COLUMN IF NOT EXISTS research_signal_snapshot jsonb
        NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE manual_trade_fill
    DROP CONSTRAINT IF EXISTS manual_fill_industry_leader_lineage_check;

ALTER TABLE manual_trade_fill
    ADD CONSTRAINT manual_fill_industry_leader_lineage_check CHECK (
        research_template_code IS DISTINCT FROM 'industry_leader'
        OR research_observation_run_id IS NOT NULL
    );

CREATE INDEX IF NOT EXISTS manual_pretrade_research_lineage_idx
    ON manual_pretrade_check(research_template_code, research_observation_run_id,
                             created_at DESC);

CREATE INDEX IF NOT EXISTS manual_fill_research_lineage_idx
    ON manual_trade_fill(research_template_code, research_observation_run_id,
                         trade_date DESC);

COMMENT ON COLUMN manual_pretrade_check.research_signal_snapshot IS
    'Frozen point-in-time research evidence supplied by an explicit human workflow. It does not authorize an order.';

COMMENT ON COLUMN manual_trade_fill.research_signal_snapshot IS
    'Append-only research lineage copied from the pre-trade check for manual performance attribution.';
