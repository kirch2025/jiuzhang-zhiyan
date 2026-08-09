from app.migrations import migration_directory


def test_intraday_foundation_is_bounded_and_timescale_ready() -> None:
    migration = (
        migration_directory() / "0043_intraday_timeseries_foundation.sql"
    ).read_text("utf-8")

    assert "CREATE TABLE IF NOT EXISTS intraday_ingest_run" in migration
    assert "requested_security_count BETWEEN 0 AND 500" in migration
    assert "CREATE TABLE IF NOT EXISTS intraday_subscription" in migration
    assert "CREATE TABLE IF NOT EXISTS intraday_minute_bar" in migration
    assert "PARTITION BY RANGE (bucket_start)" in migration
    assert "intraday_minute_bar_default" in migration
    assert "USING brin(bucket_start)" in migration
    assert "numeric(20, 6)" in migration
    assert "source_event_time <= known_at" in migration
    assert "received_at <= known_at" in migration
    assert "CREATE TABLE IF NOT EXISTS intraday_market_event" in migration
    assert "interval '3 years'" in migration
    assert "enabled, policy_version" in migration
    assert "CREATE EXTENSION timescaledb" not in migration
    assert "tick_bar" not in migration


def test_intraday_readiness_cannot_enable_collection_or_migration() -> None:
    root = migration_directory().parent / "app"
    main = (root / "main.py").read_text("utf-8")
    repository = (root / "data_repository.py").read_text("utf-8")
    schemas = (root / "schemas.py").read_text("utf-8")

    assert '"/api/v1/market/intraday/readiness"' in main
    assert "estimated_rows >= 100_000_000" in main
    assert "storage_bytes >= 107_374_182_400" in main
    assert "不自动安装、迁移或删除数据" in main
    assert "def intraday_timeseries_readiness(" in repository
    assert "pg_partition_tree('intraday_minute_bar'::regclass)" in repository
    assert "class IntradayTimeSeriesReadinessState" in schemas
    assert "ingestion_enabled: bool = False" in schemas
    assert "tick_enabled: bool = False" in schemas
    assert "scope_limit: int = 500" in schemas
