from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from app.industry_leader_observation_service import (
    SELECTED_PER_INDUSTRY,
    IndustryLeaderObservationService,
)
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


def test_industry_leader_top10_is_second_manual_release() -> None:
    templates = ScreenerService._templates(
        industry_history_ready=True,
        industry_leader_evidence={
            "readiness_status": "research_only",
            "universe_count": 5000,
            "scored_count": 4500,
            "industry_count": 31,
            "summary": {"selected_per_industry": 10},
        },
    )
    by_code = {item["template_code"]: item for item in templates}
    template = by_code["industry_leader"]

    assert template["release_sequence"] == 2
    assert template["release_plan"] == "released"
    assert template["availability"] == "available"
    assert template["operational_stage"] == "manual_ready"
    assert SELECTED_PER_INDUSTRY == 10
    assert "每行业保留前10名" in template["gate_summary"]
    assert "不改变通用候选池或20日LightGBM排序" in template["boundary"]
    assert by_code["quality_value"]["availability"] == "blocked"
    assert by_code["quality_value"]["operational_stage"] == "evidence_accumulated"
    assert by_code["quality_value"]["release_plan"] == "final"


def test_released_industry_leader_can_refresh_after_snapshot_rollover() -> None:
    templates = ScreenerService._templates(industry_history_ready=True)
    template = next(
        item for item in templates if item["template_code"] == "industry_leader"
    )

    assert template["release_plan"] == "released"
    assert template["availability"] == "available"
    assert template["operational_stage"] == "refresh_required"
    assert "未经人工确认不得替换当前批次" in template["boundary"]


def test_industry_leader_latest_current_never_falls_back_to_stale_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested_states: list[str | None] = []
    service = IndustryLeaderObservationService()

    def fake_latest(
        *,
        as_of_date: date | None = None,
        lifecycle_status: str | None = None,
    ) -> None:
        assert as_of_date is None
        requested_states.append(lifecycle_status)

    monkeypatch.setattr(service, "latest", fake_latest)

    assert service.latest_current() is None
    assert requested_states == ["active"]


class _IndustryLeaderEvidenceResult:
    def fetchall(self) -> list[dict[str, object]]:
        return [
            {
                "ts_code": "600115.SH",
                "name": "中国东航",
                "industry_l1_code": "801170.SI",
                "industry_l1_name": "交通运输",
                "industry_member_count": 126,
                "industry_rank": 3,
                "scale_percentile": 92,
                "profitability_percentile": 92,
                "liquidity_percentile": 93,
                "composite_score": 93,
                "total_market_value": 1,
                "roe": 4,
                "average_amount_20": 1,
                "report_period": date(2026, 3, 31),
                "report_known_at": date(2026, 4, 30),
                "selected_for_observation": True,
            }
        ]


class _IndustryLeaderEvidenceConnection:
    def execute(
        self,
        query: object,
        *_args: object,
        **_kwargs: object,
    ) -> _IndustryLeaderEvidenceResult:
        assert "industry_leader_observation_result" in str(query)
        return _IndustryLeaderEvidenceResult()


def test_industry_leader_load_attaches_non_ranking_market_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attached: list[str] = []

    def fake_attach(
        _connection: object,
        factor_date: date,
        signal_available_date: date,
        items: list[dict[str, object]],
    ) -> None:
        assert factor_date == date(2026, 8, 11)
        assert signal_available_date == date(2026, 8, 12)
        items[0]["dragon_tiger_days_20"] = 2
        items[0]["broker_recommendation_count"] = 3
        attached.append(str(items[0]["ts_code"]))

    from app.screener_service import ScreenerService

    monkeypatch.setattr(ScreenerService, "_attach_market_evidence", fake_attach)
    monkeypatch.setattr(
        IndustryLeaderObservationService,
        "_manual_performance",
        lambda *_args: {},
    )
    monkeypatch.setattr(
        IndustryLeaderObservationService,
        "_weekly_comparison",
        lambda *_args: {},
    )
    state = IndustryLeaderObservationService._load(
        _IndustryLeaderEvidenceConnection(),
        {
            "id": "run-1",
            "as_of_date": date(2026, 8, 11),
            "signal_available_date": date(2026, 8, 12),
        },
    )

    assert attached == ["600115.SH"]
    assert state["leaders"][0]["industry_rank"] == 3
    assert state["leaders"][0]["composite_score"] == 93
    assert state["leaders"][0]["dragon_tiger_days_20"] == 2
    assert state["leaders"][0]["broker_recommendation_count"] == 3


def test_weekly_top10_governance_requires_explicit_activation() -> None:
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "0105_industry_leader_top10_weekly_governance.sql"
    ).read_text("utf-8")

    assert "lifecycle_status IN ('draft', 'active', 'superseded')" in migration
    assert "industry_leader_one_active_idx" in migration
    assert "activated_by" in migration
    assert IndustryLeaderObservationService._week_start(date(2026, 8, 16)) == date(
        2026, 8, 10
    )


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

    def execute(self, query: object, *_args: object, **_kwargs: object) -> _IndustryLeaderCursor:
        if "lifecycle_status='active'" in str(query):
            assert self.row is not None
            self.row["lifecycle_status"] = "active"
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

    with pytest.raises(ManualTradingError, match="Top6/Top10"):
        ManualTradingService._research_signal_snapshot(
            connection=_IndustryLeaderConnection(row),
            ts_code="000001.SZ",
            trade_date_value=date(2026, 8, 11),
            research_template_code="industry_leader",
            research_observation_run_id=run_id,
        )
