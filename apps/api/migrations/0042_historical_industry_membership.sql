CREATE TABLE IF NOT EXISTS industry_classification (
    classification_source text NOT NULL,
    index_code text NOT NULL,
    industry_name text NOT NULL,
    parent_code text,
    level text NOT NULL CHECK (level IN ('L1', 'L2', 'L3')),
    industry_code text,
    is_published boolean NOT NULL DEFAULT true,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (classification_source, index_code)
);

CREATE TABLE IF NOT EXISTS security_industry_membership (
    classification_source text NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    l1_code text NOT NULL,
    l1_name text NOT NULL,
    l2_code text,
    l2_name text,
    l3_code text,
    l3_name text,
    valid_from date NOT NULL,
    valid_to_exclusive date,
    provider_is_new boolean NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (classification_source, ts_code, l1_code, valid_from),
    CHECK (valid_to_exclusive IS NULL OR valid_to_exclusive > valid_from)
);

CREATE INDEX IF NOT EXISTS security_industry_membership_pit_idx
    ON security_industry_membership(
        classification_source, ts_code, valid_from, valid_to_exclusive
    );

CREATE INDEX IF NOT EXISTS security_industry_membership_l1_idx
    ON security_industry_membership(
        classification_source, l1_code, valid_from, valid_to_exclusive
    );

ALTER TABLE fundamental_factor_monthly_snapshot
    ADD COLUMN IF NOT EXISTS industry_l1_code text,
    ADD COLUMN IF NOT EXISTS industry_l1_name text,
    ADD COLUMN IF NOT EXISTS industry_membership_source_batch_id uuid
        REFERENCES data_batch(id),
    ADD COLUMN IF NOT EXISTS industry_membership_status text NOT NULL
        DEFAULT 'unavailable'
        CHECK (industry_membership_status IN ('available', 'unavailable', 'ambiguous'));

ALTER TABLE fundamental_factor_monthly_evaluation
    ADD COLUMN IF NOT EXISTS industry_sample_count integer NOT NULL DEFAULT 0
        CHECK (industry_sample_count >= 0),
    ADD COLUMN IF NOT EXISTS industry_coverage_ratio numeric(20, 12),
    ADD COLUMN IF NOT EXISTS industry_neutral_rank_ic double precision;

ALTER TABLE fundamental_factor_monthly_evaluation
    DROP CONSTRAINT IF EXISTS fundamental_factor_industry_sample_count_check;

ALTER TABLE fundamental_factor_monthly_evaluation
    ADD CONSTRAINT fundamental_factor_industry_sample_count_check
    CHECK (industry_sample_count <= sample_count);

ALTER TABLE fundamental_factor_research_summary
    ADD COLUMN IF NOT EXISTS average_industry_coverage numeric(20, 12),
    ADD COLUMN IF NOT EXISTS mean_industry_neutral_rank_ic double precision,
    ADD COLUMN IF NOT EXISTS industry_neutral_rank_ic_stddev double precision,
    ADD COLUMN IF NOT EXISTS industry_positive_rank_ic_ratio double precision,
    ADD COLUMN IF NOT EXISTS industry_half_a_mean_rank_ic double precision,
    ADD COLUMN IF NOT EXISTS industry_half_b_mean_rank_ic double precision;
