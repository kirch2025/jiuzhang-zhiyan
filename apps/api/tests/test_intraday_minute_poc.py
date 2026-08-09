from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.intraday_minute_service import (
    POC_MAX_BATCH_ATTEMPTS,
    POC_SCAN_DEADLINE_SECONDS,
    POC_SCOPE_LIMIT,
    infer_tdx_units,
    parse_tdx_minute_rows,
)
from app.migrations import migration_directory

SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_minute_poc_contract_remains_bounded_and_manual() -> None:
    assert POC_SCOPE_LIMIT == 500
    assert POC_MAX_BATCH_ATTEMPTS == 2
    assert POC_SCAN_DEADLINE_SECONDS == 30.0

    root = migration_directory().parent / "app"
    service = (root / "intraday_minute_service.py").read_text("utf-8")
    cli = (root / "sync_cli.py").read_text("utf-8")
    assert '"automatic_ingestion_enabled": False' in service
    assert "from trade_calendar" in service
    assert "exchange='SSE' and cal_date=%s and is_open=true" in service
    assert "from trading_calendar" not in service
    assert "connection.rollback()" in service
    assert "--intraday-rebuild-subscriptions" in cli
    assert "--intraday-minute-poc" in cli
    assert "sleep(" not in service


def test_parse_tdx_minute_rows_preserves_event_and_known_time() -> None:
    received = datetime(2026, 8, 10, 9, 32, 20, tzinfo=SHANGHAI)
    rows, rejected = parse_tdx_minute_rows(
        "000001.SZ",
        {
            "ErrorId": "0",
            "Date": ["20260810", "20260810"],
            "Time": ["093100", "093200"],
            "Open": ["10.00", "10.10"],
            "High": ["10.20", "10.20"],
            "Low": ["9.98", "10.05"],
            "Close": ["10.10", "10.15"],
            "Volume": ["10000", "20000"],
            "Amount": ["10.05", "20.30"],
        },
        received,
    )

    assert rejected == 0
    assert len(rows) == 2
    assert rows[0]["bucket_start"].isoformat() == "2026-08-10T09:31:00+08:00"
    assert rows[0]["known_at"] == received
    assert rows[0]["is_final"] is True
    assert rows[1]["is_final"] is False


def test_minute_unit_inference_requires_price_volume_consistency() -> None:
    contract = infer_tdx_units(
        [
            {
                "ts_code": "000001.SZ",
                "close": Decimal("10.10"),
                "raw_volume": Decimal("10000"),
                "raw_amount": Decimal("10.10"),
            },
            {
                "ts_code": "600000.SH",
                "close": Decimal("8.00"),
                "raw_volume": Decimal("20000"),
                "raw_amount": Decimal("16.00"),
            },
        ]
    )

    assert contract["unit_contract"] == "share_10k_cny"
    assert contract["volume_scale"] == Decimal("1")
    assert contract["amount_scale"] == Decimal("10000")
