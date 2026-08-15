from __future__ import annotations

from datetime import date
from pathlib import Path

from app.research_asset_governance_service import (
    FROZEN_LIFECYCLE_STATUSES,
    build_research_triage,
    canonical_fingerprint,
)

ROOT = Path(__file__).parents[1]


def test_canonical_fingerprint_is_order_independent_and_date_aware() -> None:
    left = canonical_fingerprint(
        {"cutoff": date(2026, 8, 10), "parameters": {"depth": 5, "lr": 0.03}}
    )
    right = canonical_fingerprint(
        {"parameters": {"lr": 0.03, "depth": 5}, "cutoff": date(2026, 8, 10)}
    )
    assert left == right
    assert len(left) == 64


def test_invalid_lifecycle_states_are_frozen_without_freezing_data_sync() -> None:
    assert FROZEN_LIFECYCLE_STATUSES == {
        "mixed",
        "rejected",
        "superseded",
        "archived",
        "stale",
    }
    source = (ROOT / "app" / "model_research_service.py").read_text(encoding="utf-8")
    assert "program:model-research-challenge" in source
    assert "research_execution_claim" in source
    assert "sync_foundation" not in source


def test_personal_research_triage_groups_backlog_without_mutating_history() -> None:
    result = build_research_triage(
        {"draft": 1, "pending_review": 34, "observing": 9, "rejected": 17},
        [
            {
                "asset_type": "model_run",
                "asset_count": 20,
                "pending_review_count": 12,
                "observing_count": 3,
                "frozen_count": 5,
            },
            {
                "asset_type": "backtest",
                "asset_count": 24,
                "pending_review_count": 22,
                "observing_count": 0,
                "frozen_count": 2,
            },
        ],
    )

    assert result["current_research_count"] == 44
    assert result["manual_review_queue_count"] == 34
    assert result["review_queue_by_type"][0]["asset_type"] == "backtest"
    assert result["automatic_lifecycle_change_allowed"] is False


def test_registry_and_release_pointer_are_fail_closed() -> None:
    migration = (
        ROOT / "migrations" / "0102_research_asset_lifecycle_governance.sql"
    ).read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS research_asset" in migration
    assert "CREATE TABLE IF NOT EXISTS production_release_pointer" in migration
    assert "automatic_promotion = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "production_impact = false OR lifecycle_status = 'released'" in migration


def test_extended_registry_covers_fundamental_growth_and_industry_research() -> None:
    migration = (
        ROOT / "migrations" / "0104_extended_research_asset_coverage.sql"
    ).read_text(encoding="utf-8")
    for table in (
        "fundamental_factor_research_run",
        "fundamental_factor_candidate_definition",
        "fundamental_factor_cost_backtest_run",
        "fundamental_factor_current_run",
        "growth_breakout_research_run",
        "industry_leader_observation_run",
    ):
        assert f"'{table}'" in migration
    assert "reference_only" in migration
    assert "automatic_rerun\":false" in migration


def test_screener_primary_ranking_requires_production_release_pointer() -> None:
    source = (ROOT / "app" / "screener_service.py").read_text(encoding="utf-8")
    assert "from production_release_pointer release" in source
    assert "release.release_slot='primary_selection_model'" in source
    assert "asset.lifecycle_status='released'" in source
    assert "asset.production_impact=true" in source
    assert "release.automatic_promotion=false" in source
    assert "release.automatic_execution_allowed=false" in source
    assert "artifact.run_id=release.model_run_id" in source
    assert "artifact.artifact_checksum=release.artifact_checksum" in source
    assert "artifact.lifecycle_status='released'" in source
    assert "inference.model_run_id=release.model_run_id" in source


def test_model_release_pointer_pins_one_immutable_artifact() -> None:
    migration = (
        ROOT / "migrations" / "0111_artifact_pinned_model_release.sql"
    ).read_text(encoding="utf-8")
    assert "model_run_id uuid" in migration
    assert "artifact_checksum text" in migration
    assert "production_release_pointer_primary_model_pin_required" in migration
    assert (
        "REFERENCES model_research_artifact(run_id, algorithm_code, artifact_checksum)"
        in migration
    )
    assert "artifact_status IS DISTINCT FROM 'released'" in migration
    assert "撤销未绑定具体模型制品的通用轨道发布" in migration


def test_backtest_center_exposes_read_only_research_asset_ledger() -> None:
    api_source = (ROOT / "app" / "backtest_center_service.py").read_text(
        encoding="utf-8"
    )
    web_source = (
        ROOT.parent
        / "web"
        / "app"
        / "components"
        / "BacktestCenterWorkspace.tsx"
    ).read_text(encoding="utf-8")
    assert '"research_asset_governance"' in api_source
    assert 'type Tab = "overview" | "promotion" | "assets"' in web_source
    assert "研究资产台账" in web_source
    assert "待复核资产按类型分组" in web_source
    assert "automatic_lifecycle_change_allowed" in web_source
