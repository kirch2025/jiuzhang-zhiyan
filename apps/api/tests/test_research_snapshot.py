from datetime import UTC, date, datetime
from uuid import UUID

from app.research_snapshot_service import build_research_snapshot


def test_snapshot_id_is_stable_for_the_same_point_in_time_inputs() -> None:
    freshness = {
        "latest_input_date": date(2026, 7, 31),
        "price_date": date(2026, 7, 31),
        "metric_date": date(2026, 7, 31),
        "adjustment_date": date(2026, 7, 31),
        "halt_batch_date": date(2026, 7, 31),
        "price_limit_batch_date": date(2026, 7, 31),
        "st_batch_date": date(2026, 7, 31),
        "factor_date": date(2026, 7, 31),
        "processed_date": date(2026, 7, 31),
        "score_date": date(2026, 7, 31),
        "tradeability_date": date(2026, 7, 31),
        "advancement_date": date(2026, 7, 31),
        "risk_date": date(2026, 7, 31),
        "strategy_date": date(2026, 7, 31),
        "base_linear_model_run_id": UUID("00000000-0000-4000-8000-000000000001"),
        "frozen_weight_fingerprint": "weights-v1",
        "inputs_ready": True,
        "strategy_current": True,
        "freshness_status": "current",
        "lag_trade_days": 0,
    }
    first = build_research_snapshot(
        freshness,
        generated_at=datetime(2026, 8, 1, 1, tzinfo=UTC),
    )
    second = build_research_snapshot(
        {**freshness, "advancement_progress_percent": 80},
        generated_at=datetime(2026, 8, 1, 2, tzinfo=UTC),
    )

    assert first["snapshot_id"] == second["snapshot_id"]
    assert first["generated_at"] != second["generated_at"]
    assert len(first["snapshot_id"]) == 64


def test_snapshot_id_changes_when_an_input_watermark_changes() -> None:
    base = {
        "latest_input_date": date(2026, 7, 30),
        "price_date": date(2026, 7, 30),
        "inputs_ready": False,
        "strategy_current": False,
        "freshness_status": "blocked",
    }
    advanced = {
        **base,
        "latest_input_date": date(2026, 7, 31),
        "price_date": date(2026, 7, 31),
    }

    assert (
        build_research_snapshot(base)["snapshot_id"]
        != build_research_snapshot(advanced)["snapshot_id"]
    )


def test_snapshot_id_ignores_source_watermark_beyond_research_cutoff() -> None:
    base = {
        "latest_input_date": date(2026, 8, 10),
        "price_date": date(2026, 8, 10),
        "metric_date": date(2026, 8, 10),
        "adjustment_date": date(2026, 8, 10),
        "halt_batch_date": date(2026, 8, 10),
        "price_limit_batch_date": date(2026, 8, 10),
        "st_batch_date": date(2026, 8, 10),
        "factor_date": date(2026, 8, 10),
        "processed_date": date(2026, 8, 10),
        "score_date": date(2026, 8, 10),
        "tradeability_date": date(2026, 8, 10),
        "advancement_date": date(2026, 8, 10),
        "risk_date": date(2026, 8, 10),
        "strategy_date": date(2026, 8, 10),
        "base_linear_model_run_id": UUID("00000000-0000-4000-8000-000000000001"),
        "frozen_weight_fingerprint": "weights-v1",
    }
    ahead = {**base, "price_date": date(2026, 8, 11)}

    base_snapshot = build_research_snapshot(base)
    ahead_snapshot = build_research_snapshot(ahead)

    assert ahead_snapshot["dates"]["price_date"] == date(2026, 8, 11)
    assert ahead_snapshot["as_of_date"] == date(2026, 8, 10)
    assert ahead_snapshot["snapshot_id"] == base_snapshot["snapshot_id"]


def test_snapshot_id_changes_for_watermark_within_research_cutoff() -> None:
    base = {
        "latest_input_date": date(2026, 8, 10),
        "price_date": date(2026, 8, 11),
        "risk_date": date(2026, 8, 8),
    }
    advanced = {**base, "risk_date": date(2026, 8, 10)}

    assert (
        build_research_snapshot(base)["snapshot_id"]
        != build_research_snapshot(advanced)["snapshot_id"]
    )
