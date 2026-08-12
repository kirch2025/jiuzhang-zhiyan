from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from app.industry_leader_observation_service import SELECTED_PER_INDUSTRY
from app.manual_trading_service import ManualTradingError, ManualTradingService
from app.model_horizon_stability_service import ModelHorizonStabilityService
from app.screener_service import ScreenerService


def test_horizon_windows_are_non_overlapping_and_complete() -> None:
    dates = [date(2026, 1, 1) + timedelta(days=index) for index in range(45)]

    chunks = ModelHorizonStabilityService._chunks(dates)

    assert len(chunks) == 2
    assert all(len(chunk) == 20 for chunk in chunks)
    assert chunks[0].isdisjoint(chunks[1])
    assert dates[-1] not in chunks[-1]


def test_horizon_stability_is_not_profit_only() -> None:
    windows = [
        {
            "mean_rank_ic": value,
            "mean_ndcg_at_20": 0.55,
            "mean_top20_return_after_cost_proxy": -0.01,
        }
        for value in (0.04, 0.03, 0.02, 0.01, -0.01, -0.02)
    ]

    summary = ModelHorizonStabilityService._summarize_horizon(
        "lightgbm_lambdarank",
        windows,
    )

    assert summary["assessment"] == "stable_positive"
    assert summary["positive_rank_ic_windows"] == 4
    assert summary["positive_cost_proxy_windows"] == 0


def test_multi_horizon_resonance_does_not_affect_ranking() -> None:
    evidence = ScreenerService._multi_horizon_evidence(
        {
            "lightgbm_lambdarank_5d": {"universe_percentile": 91},
            "lightgbm_lambdarank": {"universe_percentile": 88},
            "lightgbm_lambdarank_60d": {"universe_percentile": 84},
        }
    )

    assert evidence["code"] == "multi_horizon_consistent"
    assert evidence["affects_ranking"] is False
    assert evidence["percentiles"] == {"5d": 91.0, "20d": 88.0, "60d": 84.0}


def test_industry_leader_top6_is_second_manual_release() -> None:
    templates = ScreenerService._templates(
        industry_history_ready=True,
        industry_leader_evidence={
            "readiness_status": "research_only",
            "universe_count": 5000,
            "scored_count": 4500,
            "industry_count": 31,
            "summary": {"selected_per_industry": 6},
        },
    )
    by_code = {item["template_code"]: item for item in templates}
    template = by_code["industry_leader"]

    assert template["release_sequence"] == 2
    assert template["release_plan"] == "released"
    assert template["availability"] == "available"
    assert template["operational_stage"] == "manual_ready"
    assert SELECTED_PER_INDUSTRY == 6
    assert "每行业保留前6名" in template["gate_summary"]
    assert "不改变通用候选池或20日LightGBM排序" in template["boundary"]
    assert by_code["quality_value"]["availability"] == "blocked"
    assert by_code["quality_value"]["operational_stage"] == "evidence_accumulated"
    assert by_code["quality_value"]["release_plan"] == "final"


def test_new_tables_enforce_no_auto_execution_or_ranking_change() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0093_horizon_stability_and_industry_leader_observation.sql"
    ).read_text("utf-8")

    assert "model_horizon_stability_window" in migration
    assert "test_used_for_tuning = false" in migration
    assert "model_promotion_authorized = false" in migration
    assert "industry_leader_observation_result" in migration
    assert "ranking_affected = false" in migration


def test_manual_industry_leader_lineage_is_constrained() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0094_industry_leader_top6_manual_lineage.sql"
    ).read_text("utf-8")

    assert "research_observation_run_id" in migration
    assert "manual_pretrade_industry_leader_lineage_check" in migration
    assert "manual_fill_industry_leader_lineage_check" in migration
    assert "research_signal_snapshot" in migration


class _IndustryLeaderCursor:
    def __init__(self, row: dict[str, object] | None) -> None:
        self.row = row

    def fetchone(self) -> dict[str, object] | None:
        return self.row


class _IndustryLeaderConnection:
    def __init__(self, row: dict[str, object] | None) -> None:
        self.row = row

    def execute(self, *_args: object, **_kwargs: object) -> _IndustryLeaderCursor:
        return _IndustryLeaderCursor(self.row)


def test_manual_lineage_accepts_only_selected_top6_snapshot() -> None:
    run_id = UUID("73a6005e-5505-4cce-bd22-ebb5ea377de1")
    row: dict[str, object] = {
        "id": run_id,
        "observation_version": "jz-industry-leader-pit-v1.1-top6",
        "as_of_date": date(2026, 8, 10),
        "signal_available_date": date(2026, 8, 11),
        "summary": {"selected_per_industry": 6},
        "industry_l1_code": "801010",
        "industry_l1_name": "农林牧渔",
        "industry_rank": 6,
        "composite_score": 81,
        "scale_percentile": 80,
        "profitability_percentile": 82,
        "liquidity_percentile": 81,
    }

    snapshot = ManualTradingService._research_signal_snapshot(
        connection=_IndustryLeaderConnection(row),
        ts_code="000001.SZ",
        trade_date_value=date(2026, 8, 11),
        research_template_code="industry_leader",
        research_observation_run_id=run_id,
    )

    assert snapshot["industry_rank"] == 6
    assert snapshot["automatic_order"] is False


def test_manual_lineage_rejects_legacy_top3_batch() -> None:
    run_id = UUID("73a6005e-5505-4cce-bd22-ebb5ea377de1")
    row: dict[str, object] = {
        "id": run_id,
        "observation_version": "jz-industry-leader-pit-v1.0",
        "as_of_date": date(2026, 8, 10),
        "signal_available_date": date(2026, 8, 11),
        "summary": {"selected_per_industry": 3},
        "industry_l1_code": "801010",
        "industry_l1_name": "农林牧渔",
        "industry_rank": 3,
        "composite_score": 81,
        "scale_percentile": 80,
        "profitability_percentile": 82,
        "liquidity_percentile": 81,
    }

    with pytest.raises(ManualTradingError, match="Top6"):
        ManualTradingService._research_signal_snapshot(
            connection=_IndustryLeaderConnection(row),
            ts_code="000001.SZ",
            trade_date_value=date(2026, 8, 11),
            research_template_code="industry_leader",
            research_observation_run_id=run_id,
        )
