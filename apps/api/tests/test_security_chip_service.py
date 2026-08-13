from datetime import UTC, date, datetime, timedelta

from app.security_chip_service import (
    build_security_chip_history_state,
    build_security_chip_state,
    unavailable_retry_after,
)


def test_builds_verified_supplier_chip_distribution() -> None:
    cutoff = date(2026, 8, 7)
    state = build_security_chip_state(
        "002760.SZ",
        cutoff,
        [
            {
                "ts_code": "002760.SZ",
                "trade_date": "20260807",
                "his_low": 4.1,
                "his_high": 28.2,
                "cost_5pct": 15.2,
                "cost_15pct": 15.8,
                "cost_50pct": 17.1,
                "cost_85pct": 18.4,
                "cost_95pct": 19.2,
                "weight_avg": 17.05,
                "winner_rate": 62.4,
            }
        ],
        [
            {"ts_code": "002760.SZ", "trade_date": "20260807", "price": 17.0, "percent": 4.5},
            {"ts_code": "002760.SZ", "trade_date": "20260807", "price": 17.2, "percent": 3.8},
        ],
    )

    assert state.status == "ready"
    assert state.trade_date == cutoff
    assert state.model_estimate is True
    assert len(state.distribution) == 2
    assert state.distribution[0].price > state.distribution[1].price
    assert "不是账户级真实持仓" in state.evidence_boundary


def test_fails_closed_when_supplier_cutoff_is_missing() -> None:
    state = build_security_chip_state(
        "002760.SZ",
        date(2026, 8, 7),
        [{"trade_date": "20260806", "weight_avg": 17, "winner_rate": 50}],
        [{"trade_date": "20260806", "price": 17, "percent": 100}],
    )

    assert state.status == "unavailable"
    assert state.distribution == []
    assert "该截止日" in (state.unavailable_reason or "")


def test_builds_partial_history_without_interpolating_missing_dates() -> None:
    first = build_security_chip_state(
        "002760.SZ",
        date(2026, 8, 6),
        [{"trade_date": "20260806", "weight_avg": 16.8, "winner_rate": 55}],
        [{"trade_date": "20260806", "price": 16.8, "percent": 100}],
    )
    last = build_security_chip_state(
        "002760.SZ",
        date(2026, 8, 8),
        [{"trade_date": "20260808", "weight_avg": 17.2, "winner_rate": 61}],
        [{"trade_date": "20260808", "price": 17.2, "percent": 100}],
    )
    state = build_security_chip_history_state(
        "002760.SZ",
        date(2026, 8, 8),
        [date(2026, 8, 8), date(2026, 8, 7), date(2026, 8, 6)],
        [last, first],
    )

    assert state.status == "partial"
    assert state.available_count == 2
    assert state.missing_dates == [date(2026, 8, 7)]
    assert [item.trade_date for item in state.snapshots] == [
        date(2026, 8, 6),
        date(2026, 8, 8),
    ]
    assert "不插值" in state.evidence_boundary


def test_chip_history_migration_declares_pit_cache_and_lineage() -> None:
    migration = (
        __import__("pathlib").Path(__file__).resolve().parents[1]
        / "migrations"
        / "0110_security_chip_history_cache.sql"
    ).read_text("utf-8")

    assert "security_chip_snapshot" in migration
    assert "security_chip_distribution_point" in migration
    assert "source_batch_id uuid NOT NULL REFERENCES data_batch" in migration
    assert "PRIMARY KEY (ts_code, trade_date)" in migration


def test_transient_chip_supplier_failure_retries_after_five_minutes() -> None:
    checked_at = datetime(2026, 8, 13, 4, 0, tzinfo=UTC)

    retry_after = unavailable_retry_after(
        "Tushare接口cyq_perf网络调用失败（ConnectError）",
        checked_at=checked_at,
    )

    assert retry_after == checked_at + timedelta(minutes=5)


def test_chip_configuration_failure_uses_longer_cooldown() -> None:
    checked_at = datetime(2026, 8, 13, 4, 0, tzinfo=UTC)

    retry_after = unavailable_retry_after(
        "Tushare Token尚未配置",
        checked_at=checked_at,
    )

    assert retry_after == checked_at + timedelta(hours=2)


def test_unavailable_chip_rows_without_retry_deadline_are_not_cached_forever() -> None:
    repository = (
        __import__("pathlib").Path(__file__).resolve().parents[1]
        / "app"
        / "data_repository.py"
    ).read_text("utf-8")

    assert "status = 'unavailable' and retry_after > now()" in repository
    assert "or retry_after is null" not in repository
