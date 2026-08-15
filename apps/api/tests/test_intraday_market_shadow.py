from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import app.intraday_market_scheduler as scheduler_module
from app.intraday_market_scheduler import IntradayMarketScheduler, market_session
from app.intraday_market_service import (
    INTRADAY_HISTORY_LIMIT,
    MAX_BATCH_ATTEMPTS,
    MIN_OPERATIONAL_SUCCESS_RATIO,
    build_intraday_market_aggregate,
    build_intraday_market_payload,
    build_intraday_security_payload,
    parse_tdx_shadow_quote,
)
from app.migrations import migration_directory

SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_intraday_history_limit_covers_a_complete_trading_day() -> None:
    assert INTRADAY_HISTORY_LIMIT == 300


def test_intraday_market_shadow_contract_is_bounded() -> None:
    migration = (
        migration_directory() / "0044_intraday_market_shadow.sql"
    ).read_text("utf-8")

    assert "intraday_market_snapshot_run" in migration
    assert "intraday_market_quote_current" in migration
    assert "intraday_market_state_aggregate" in migration

    assert MAX_BATCH_ATTEMPTS == 2
    assert MIN_OPERATIONAL_SUCCESS_RATIO == Decimal("0.95")
    assert "expected_security_count BETWEEN 0 AND 6000" in migration
    assert "batch_count BETWEEN 0 AND 60" in migration
    assert "numeric(20, 6)" in migration
    assert "delete" not in migration.lower().split("--", 1)[0]
    assert "CREATE EXTENSION timescaledb" not in migration
    assert "tick" in migration.lower()
    security_migration = (
        migration_directory() / "0045_intraday_security_shadow.sql"
    ).read_text("utf-8")
    assert "ADD COLUMN IF NOT EXISTS open" in security_migration
    assert "must never be backfilled from the current price" in security_migration
    verification_migration = (
        migration_directory() / "0085_intraday_snapshot_manual_verification.sql"
    ).read_text("utf-8")
    assert "intraday_security_snapshot_verification" in verification_migration
    assert "verifier_user_id" in verification_migration
    assert "promotes the snapshot to authoritative daily data" in verification_migration
    assert "DELETE" not in verification_migration.upper()
    batch_verification_migration = (
        migration_directory() / "0086_intraday_snapshot_batch_verification.sql"
    ).read_text("utf-8")
    assert "intraday_snapshot_verification_batch" in batch_verification_migration
    assert (
        "failed rows are counted but never marked confirmed"
        in batch_verification_migration.lower()
    )
    assert "passed_count + failed_count = eligible_count" in batch_verification_migration
    time_evidence_migration = (
        migration_directory() / "0115_intraday_quote_time_evidence.sql"
    ).read_text("utf-8")
    assert "source_event_time" in time_evidence_migration
    assert "received_at" in time_evidence_migration
    assert "collector time alone can never produce realtime" in time_evidence_migration


def test_tdx_shadow_quote_uses_current_candle_and_batch_time() -> None:
    captured = datetime(2026, 8, 3, 10, 1, tzinfo=SHANGHAI)
    quote = parse_tdx_shadow_quote(
        ts_code="000001.SZ",
        row={
            "ErrorId": 0,
            "Date": ["20260731", "20260803"],
            "Time": ["0", "100059"],
            "Open": ["9.95", "10.10"],
            "High": ["10.05", "10.60"],
            "Low": ["9.90", "10.00"],
            "Close": ["10.00", "10.50"],
            "Volume": ["100", "200"],
            "Amount": ["1.2", "2.5"],
        },
        trade_date=captured,
        captured_at=captured,
        universe={
            "trade_date": date(2026, 7, 31),
            "name": "平安银行",
            "industry": "银行",
            "circulating_market_value": Decimal("100000000"),
        },
    )

    assert quote is not None
    assert quote["pct_change"] == Decimal("5.000000")
    assert quote["open"] == Decimal("10.10")
    assert quote["high"] == Decimal("10.60")
    assert quote["low"] == Decimal("10.00")
    assert quote["amount"] == Decimal("25000.0")
    assert quote["captured_at"] == captured
    assert quote["source_event_time"] == datetime(
        2026, 8, 3, 10, 0, 59, tzinfo=SHANGHAI
    )
    assert quote["freshness_status"] == "realtime"
    assert quote["authority_date"] == date(2026, 7, 31)


def test_tdx_shadow_quote_never_infers_freshness_from_collector_time() -> None:
    captured = datetime(2026, 8, 3, 10, 1, tzinfo=SHANGHAI)
    base_row = {
        "ErrorId": 0,
        "Date": ["20260731", "20260803"],
        "Open": ["9.95", "10.10"],
        "High": ["10.05", "10.60"],
        "Low": ["9.90", "10.00"],
        "Close": ["10.00", "10.50"],
        "Volume": ["100", "200"],
        "Amount": ["1.2", "2.5"],
    }
    universe = {
        "trade_date": date(2026, 7, 31),
        "name": "平安银行",
        "industry": "银行",
        "circulating_market_value": Decimal("100000000"),
    }

    missing = parse_tdx_shadow_quote(
        ts_code="000001.SZ",
        row={**base_row, "Time": ["0", "0"]},
        trade_date=captured,
        captured_at=captured,
        universe=universe,
    )
    future = parse_tdx_shadow_quote(
        ts_code="000001.SZ",
        row={**base_row, "Time": ["0", "100106"]},
        trade_date=captured,
        captured_at=captured,
        universe=universe,
    )
    delayed = parse_tdx_shadow_quote(
        ts_code="000001.SZ",
        row={**base_row, "Time": ["0", "100030"]},
        trade_date=captured,
        captured_at=captured,
        universe=universe,
    )

    assert missing is not None and missing["freshness_status"] == "unverified"
    assert missing["source_event_time"] is None
    assert missing["transport_latency_ms"] is None
    assert future is not None and future["freshness_status"] == "unverified"
    assert future["source_event_time"] is None
    assert delayed is not None and delayed["freshness_status"] == "delayed"
    assert delayed["transport_latency_ms"] == 30_000


def test_intraday_security_shadow_discloses_provisional_vwap_and_staleness() -> None:
    captured = datetime(2026, 8, 3, 10, 2, tzinfo=SHANGHAI)
    raw = {
        "ts_code": "000001.SZ",
        "trade_date": date(2026, 8, 3),
        "authority_date": date(2026, 7, 31),
        "captured_at": captured,
        "source_event_time": datetime(2026, 8, 3, 10, 1, 59, tzinfo=SHANGHAI),
        "received_at": captured,
        "freshness_status": "realtime",
        "transport_latency_ms": 1000,
        "open": Decimal("10.10"),
        "high": Decimal("10.60"),
        "low": Decimal("10.00"),
        "price": Decimal("10.50"),
        "previous_close": Decimal("10.00"),
        "pct_change": Decimal("5.0"),
        "volume": Decimal("200"),
        "amount": Decimal("2100"),
        "up_limit": Decimal("11.00"),
        "down_limit": Decimal("9.00"),
        "limit_source": "tushare",
        "source": "tdx",
        "quality_status": "valid",
        "coverage_ratio": Decimal("0.99"),
        "capture_skew_ms": 1200,
        "duration_ms": 4200,
    }
    scheduler = {"market_session": "open", "refresh_seconds": 60}

    ready = build_intraday_security_payload(
        raw,
        scheduler,
        datetime(2026, 8, 3, 10, 2, tzinfo=SHANGHAI),
    )
    stale = build_intraday_security_payload(
        raw,
        scheduler,
        datetime(2026, 8, 3, 10, 5, tzinfo=SHANGHAI),
    )
    closed = build_intraday_security_payload(
        raw,
        {"market_session": "closed", "refresh_seconds": 60},
        datetime(2026, 8, 3, 19, 49, tzinfo=SHANGHAI),
    )

    assert ready["status"] == "ready"
    assert ready["vwap"] == Decimal("10.500000")
    assert ready["ohlc_complete"] is True
    assert stale["status"] == "stale"
    assert closed["status"] == "ready"
    assert closed["session"] == "closed"
    assert ready["manual_verification_status"] == "not_applicable"
    assert closed["manual_verification_status"] == "pending"
    assert "收盘快照待权威日线核验" in closed["evidence_boundary"]
    assert "不参与因子、回测或估值" in ready["evidence_boundary"]
    assert "只用于人工执行核验" in ready["evidence_boundary"]

    confirmed = build_intraday_security_payload(
        {
            **raw,
            "manual_verification_status": "confirmed",
            "manual_verified_at": datetime(2026, 8, 3, 19, 50, tzinfo=SHANGHAI),
            "manual_verified_by": "admin",
        },
        {"market_session": "closed", "refresh_seconds": 60},
        datetime(2026, 8, 3, 19, 51, tzinfo=SHANGHAI),
    )
    assert confirmed["manual_verification_status"] == "confirmed"
    assert confirmed["manual_verified_by"] == "admin"


def test_intraday_temperature_discloses_partial_coverage() -> None:
    quotes = [
        {"pct_change": Decimal("2"), "amount": Decimal("100")},
        {"pct_change": Decimal("1"), "amount": Decimal("80")},
        {"pct_change": Decimal("-1"), "amount": Decimal("50")},
        {"pct_change": Decimal("-6"), "amount": Decimal("20")},
    ]

    result = build_intraday_market_aggregate(quotes)

    assert result["calculation_status"] == "partial"
    assert result["score_coverage"] == Decimal("0.70")
    assert result["advancers"] == 2
    assert result["decliners"] == 2
    assert result["downside_ratio"] == Decimal("0.250000")
    unavailable = [
        item["key"] for item in result["components"] if not item["available"]
    ]
    assert unavailable == ["limit_balance", "activity"]


def test_intraday_market_session_has_opening_warmup_and_lunch_freeze() -> None:
    def local(hour: int, minute: int) -> datetime:
        return datetime(2026, 8, 3, hour, minute, tzinfo=SHANGHAI)

    assert market_session(local(8, 59)) == "closed"
    assert market_session(local(9, 14)) == "closed"
    assert market_session(local(9, 15)) == "preopen"
    assert market_session(local(9, 29)) == "preopen"
    assert market_session(local(9, 30)) == "open"
    assert market_session(local(11, 30)) == "lunch"
    assert market_session(local(13, 0)) == "open"
    assert market_session(local(15, 0)) == "closed"


def test_intraday_scheduler_closes_wall_clock_session_on_non_trade_day(
    monkeypatch,
) -> None:
    class DatabaseContext:
        def __enter__(self):
            return object()

        def __exit__(self, *_args):
            return None

    class ClosedCalendarRepository:
        def __init__(self, _connection):
            pass

        def open_trade_dates(self, _start, _end):
            return []

    monkeypatch.setattr(scheduler_module, "open_database", lambda _store: DatabaseContext())
    monkeypatch.setattr(scheduler_module, "apply_migrations", lambda _connection: None)
    monkeypatch.setattr(scheduler_module, "DataRepository", ClosedCalendarRepository)

    scheduler = IntradayMarketScheduler(lambda: object())
    scheduler.run_once(datetime(2026, 8, 9, 10, 0, tzinfo=SHANGHAI))
    state = scheduler.snapshot()

    assert state["market_session"] == "closed"
    assert state["last_decision"] == "今日不是开放交易日，按闭市口径展示"


def test_historical_intraday_market_snapshot_is_stale_in_every_session() -> None:
    captured = datetime(2026, 8, 7, 14, 22, tzinfo=SHANGHAI)
    raw = {
        "latest": {
            "snapshot_run_id": "run-20260807",
            "trade_date": date(2026, 8, 7),
            "authority_date": date(2026, 8, 6),
            "captured_at": captured,
            "capture_started_at": captured,
            "capture_completed_at": captured,
            "expected_security_count": 5200,
            "received_security_count": 5200,
            "valid_security_count": 5200,
            "coverage_ratio": Decimal("1"),
            "minimum_industry_coverage": Decimal("1"),
            "capture_skew_ms": 1000,
            "duration_ms": 4000,
            "batch_count": 52,
            "calculation_status": "partial",
            "temperature_score": Decimal("46.9"),
            "temperature_label": "均衡",
            "score_coverage": Decimal("0.70"),
            "stock_count": 5200,
            "advancers": 2559,
            "decliners": 2479,
            "flat": 162,
            "median_pct_change": Decimal("-0.13"),
            "total_amount": Decimal("2250000000000"),
            "top10_amount_share": Decimal("0.08"),
            "amount_hhi": Decimal("19.84"),
            "downside_ratio": Decimal("0.04"),
            "components": [],
        },
        "quotes": [],
        "history": [],
    }

    result = build_intraday_market_payload(
        raw,
        {"market_session": "closed"},
        datetime(2026, 8, 9, 14, 0, tzinfo=SHANGHAI),
    )
    same_day_closed = build_intraday_market_payload(
        {
            **raw,
            "latest": {
                **raw["latest"],
                "trade_date": date(2026, 8, 9),
                "captured_at": datetime(
                    2026, 8, 9, 14, 43, 27, tzinfo=SHANGHAI
                ),
            },
        },
        {"market_session": "closed"},
        datetime(2026, 8, 9, 16, 34, tzinfo=SHANGHAI),
    )

    assert result["status"] == "stale"
    assert same_day_closed["status"] == "stale"
