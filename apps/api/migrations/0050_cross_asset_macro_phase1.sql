CREATE TABLE IF NOT EXISTS fund_profile (
    ts_code text PRIMARY KEY,
    name text NOT NULL,
    market text,
    management text,
    custodian text,
    fund_type text,
    invest_type text,
    list_date date,
    delist_date date,
    status text,
    benchmark text,
    issue_amount numeric(30, 4),
    management_fee numeric(16, 8),
    custodian_fee numeric(16, 8),
    observed_on date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS fund_profile_observed_idx
    ON fund_profile(observed_on DESC, market, fund_type);

CREATE TABLE IF NOT EXISTS macro_release_schedule (
    publish_date date NOT NULL,
    title text NOT NULL,
    issuing_org text NOT NULL,
    release_month text,
    data_api text,
    observed_on date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'observation_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (publish_date, title, issuing_org, observed_on)
);

CREATE INDEX IF NOT EXISTS macro_release_schedule_visible_idx
    ON macro_release_schedule(observed_on DESC, publish_date);

CREATE TABLE IF NOT EXISTS macro_observation_vintage (
    series_code text NOT NULL,
    series_name text NOT NULL,
    observation_period text NOT NULL,
    available_on date,
    observed_on date NOT NULL,
    metric_values jsonb NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL,
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (series_code, observation_period, observed_on)
);

CREATE INDEX IF NOT EXISTS macro_observation_visible_idx
    ON macro_observation_vintage(series_code, observed_on DESC, observation_period DESC);

CREATE TABLE IF NOT EXISTS broker_monthly_recommendation (
    recommendation_month date NOT NULL,
    broker text NOT NULL,
    ts_code text NOT NULL REFERENCES security_master(ts_code),
    security_name text NOT NULL,
    first_observed_on date NOT NULL,
    source text NOT NULL,
    source_batch_id uuid NOT NULL REFERENCES data_batch(id),
    quality_status text NOT NULL DEFAULT 'valid',
    availability_scope text NOT NULL DEFAULT 'first_observed_snapshot',
    observed_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (recommendation_month, broker, ts_code)
);

CREATE INDEX IF NOT EXISTS broker_recommendation_visible_idx
    ON broker_monthly_recommendation(
        first_observed_on DESC, recommendation_month DESC, ts_code
    );

COMMENT ON TABLE fund_profile IS
    'Exchange-traded fund reference snapshots. Funds remain isolated from the A-share security universe.';
COMMENT ON TABLE macro_release_schedule IS
    'Macro release calendar as first observed; a scheduled date is not a released value.';
COMMENT ON TABLE macro_observation_vintage IS
    'Macro observations with explicit visibility boundary. Observation snapshots without official release timestamps are prohibited from historical backtests.';
COMMENT ON TABLE broker_monthly_recommendation IS
    'Broker monthly gold-list membership as first observed. It is research evidence, not a rating or trading instruction.';
