CREATE TABLE IF NOT EXISTS factor_dataset_summary (
    factor_version text PRIMARY KEY,
    snapshot_count bigint NOT NULL,
    valid_snapshot_count bigint NOT NULL,
    warmup_snapshot_count bigint NOT NULL,
    input_mismatch_count bigint NOT NULL,
    observed_tradeable_count bigint NOT NULL,
    earliest_trade_date date,
    latest_trade_date date,
    covered_trade_days integer NOT NULL,
    covered_securities integer NOT NULL,
    calculation_run_id uuid NOT NULL REFERENCES factor_calculation_run(id),
    calculated_at timestamptz NOT NULL
);

WITH snapshot_stats AS (
    SELECT
        count(*) AS snapshot_count,
        count(*) FILTER (WHERE quality_status = 'valid')
            AS valid_snapshot_count,
        count(*) FILTER (WHERE quality_status = 'warmup')
            AS warmup_snapshot_count,
        count(*) FILTER (WHERE quality_status = 'input_mismatch')
            AS input_mismatch_count,
        count(*) FILTER (WHERE observed_tradeable = true)
            AS observed_tradeable_count,
        min(trade_date) AS earliest_trade_date,
        max(trade_date) AS latest_trade_date,
        count(DISTINCT trade_date)::integer AS covered_trade_days,
        count(DISTINCT ts_code)::integer AS covered_securities
    FROM daily_factor_snapshot
),
latest_run AS (
    SELECT id, factor_version
    FROM factor_calculation_run
    WHERE status = 'succeeded'
    ORDER BY started_at DESC
    LIMIT 1
)
INSERT INTO factor_dataset_summary (
    factor_version, snapshot_count, valid_snapshot_count,
    warmup_snapshot_count, input_mismatch_count,
    observed_tradeable_count, earliest_trade_date, latest_trade_date,
    covered_trade_days, covered_securities, calculation_run_id,
    calculated_at
)
SELECT
    latest_run.factor_version,
    snapshot_stats.snapshot_count,
    snapshot_stats.valid_snapshot_count,
    snapshot_stats.warmup_snapshot_count,
    snapshot_stats.input_mismatch_count,
    snapshot_stats.observed_tradeable_count,
    snapshot_stats.earliest_trade_date,
    snapshot_stats.latest_trade_date,
    snapshot_stats.covered_trade_days,
    snapshot_stats.covered_securities,
    latest_run.id,
    clock_timestamp()
FROM snapshot_stats
CROSS JOIN latest_run
WHERE snapshot_stats.snapshot_count > 0
ON CONFLICT (factor_version) DO UPDATE SET
    snapshot_count = EXCLUDED.snapshot_count,
    valid_snapshot_count = EXCLUDED.valid_snapshot_count,
    warmup_snapshot_count = EXCLUDED.warmup_snapshot_count,
    input_mismatch_count = EXCLUDED.input_mismatch_count,
    observed_tradeable_count = EXCLUDED.observed_tradeable_count,
    earliest_trade_date = EXCLUDED.earliest_trade_date,
    latest_trade_date = EXCLUDED.latest_trade_date,
    covered_trade_days = EXCLUDED.covered_trade_days,
    covered_securities = EXCLUDED.covered_securities,
    calculation_run_id = EXCLUDED.calculation_run_id,
    calculated_at = EXCLUDED.calculated_at;
