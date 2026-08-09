CREATE TABLE IF NOT EXISTS financial_report_metric (
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    report_period date NOT NULL,
    announcement_date date NOT NULL,
    known_at date NOT NULL,
    report_type text NOT NULL CHECK (
        report_type IN ('annual', 'semiannual', 'quarterly', 'other')
    ),
    statement_scope text NOT NULL DEFAULT 'consolidated' CHECK (
        statement_scope IN ('consolidated', 'parent')
    ),
    revenue numeric(30, 4),
    revenue_yoy numeric(20, 8),
    net_profit_parent numeric(30, 4),
    net_profit_parent_yoy numeric(20, 8),
    deducted_net_profit numeric(30, 4),
    deducted_net_profit_yoy numeric(20, 8),
    roe numeric(20, 8),
    gross_margin numeric(20, 8),
    net_margin numeric(20, 8),
    operating_cash_flow numeric(30, 4),
    operating_cash_flow_to_net_profit numeric(20, 8),
    debt_to_assets numeric(20, 8),
    current_ratio numeric(20, 8),
    eps numeric(20, 8),
    source text NOT NULL,
    source_batch_id uuid REFERENCES data_batch(id),
    source_version text NOT NULL,
    is_restated boolean NOT NULL DEFAULT false,
    quality_status text NOT NULL DEFAULT 'valid' CHECK (
        quality_status IN ('valid', 'partial', 'invalid')
    ),
    raw_evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ts_code, report_period, known_at, source, source_version),
    CHECK (known_at >= announcement_date)
);

CREATE INDEX IF NOT EXISTS financial_report_metric_pit_idx
    ON financial_report_metric(ts_code, known_at DESC, report_period DESC)
    WHERE quality_status IN ('valid', 'partial');

CREATE INDEX IF NOT EXISTS financial_report_metric_period_idx
    ON financial_report_metric(report_period DESC, ts_code);

COMMENT ON TABLE financial_report_metric IS
    'Point-in-time financial-report metrics. A row is visible to research only when known_at is not later than the research as-of date.';

COMMENT ON COLUMN financial_report_metric.known_at IS
    'First date on which this exact report version was usable by the research system.';
