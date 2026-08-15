CREATE TABLE IF NOT EXISTS terminal_security_successor_mapping (
    source_ts_code text PRIMARY KEY REFERENCES security_master(ts_code),
    successor_market text NOT NULL,
    successor_code text NOT NULL,
    successor_name text NOT NULL,
    successor_first_trade_date date,
    mapping_status text NOT NULL CHECK (
        mapping_status IN ('identified', 'verified', 'rejected')
    ),
    share_conversion_status text NOT NULL CHECK (
        share_conversion_status IN ('pending', 'verified', 'not_applicable')
    ),
    price_evidence_status text NOT NULL CHECK (
        price_evidence_status IN ('pending', 'available', 'unavailable')
    ),
    valuation_policy text NOT NULL CHECK (
        valuation_policy IN ('not_applied', 'observable_mark', 'resolved_exit')
    ),
    automatic_valuation_allowed boolean NOT NULL DEFAULT false,
    evidence_available_date date NOT NULL,
    official_evidence jsonb NOT NULL DEFAULT '[]'::jsonb,
    evidence_note text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        NOT automatic_valuation_allowed
        OR (
            mapping_status = 'verified'
            AND share_conversion_status IN ('verified', 'not_applicable')
            AND price_evidence_status = 'available'
            AND valuation_policy <> 'not_applied'
        )
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS terminal_successor_market_code_idx
    ON terminal_security_successor_mapping(successor_market, successor_code);

INSERT INTO terminal_security_successor_mapping(
    source_ts_code,
    successor_market,
    successor_code,
    successor_name,
    successor_first_trade_date,
    mapping_status,
    share_conversion_status,
    price_evidence_status,
    valuation_policy,
    automatic_valuation_allowed,
    evidence_available_date,
    official_evidence,
    evidence_note
)
SELECT
    '002505.SZ',
    'NEEQ_DELISTING',
    '400256',
    '鹏都5',
    DATE '2024-12-18',
    'identified',
    'pending',
    'pending',
    'not_applied',
    false,
    DATE '2025-08-28',
    jsonb_build_array(
        jsonb_build_object(
            'evidence_type', 'szse_delisting',
            'published_on', '2024-08-09',
            'url', 'https://www.szse.cn/disclosure/notice/company/t20240809_608621.html'
        ),
        jsonb_build_object(
            'evidence_type', 'neeq_successor_identity',
            'published_on', '2025-08-28',
            'url', 'https://www.neeq.com.cn/disclosure/2025/2025-08-28/3d7bf3892a234915be30e1291c8183a8.pdf'
        )
    ),
    '仅确认后续证券身份与挂牌日期；股份转换、可成交价格和处置回款尚未形成受控证据。'
WHERE EXISTS (
    SELECT 1
    FROM security_master
    WHERE ts_code = '002505.SZ'
)
ON CONFLICT (source_ts_code) DO NOTHING;
