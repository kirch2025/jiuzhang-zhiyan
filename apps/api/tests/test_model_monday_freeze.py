from pathlib import Path

from app.model_monday_freeze_service import ModelMondayFreezeService

ROOT = Path(__file__).resolve().parents[1]


def test_fixed_v15_acceptance_rejects_replay_only_improvement() -> None:
    summary = {
        "validation": {
            "mean_rank_ic": {"v14": 0.056, "v15": -0.068, "delta": -0.124},
            "mean_top_bottom_spread": {
                "v14": 0.041,
                "v15": 0.019,
                "delta": -0.022,
            },
            "mean_top20_return_after_cost_proxy": {
                "v14": 0.0298,
                "v15": 0.0296,
                "delta": -0.0002,
            },
            "five_day_top20_turnover_proxy": {
                "v14": 0.658,
                "v15": 0.592,
                "delta": -0.066,
            },
        },
        "historical_replay_diagnostic": {
            "mean_rank_ic": {"v14": 0.083, "v15": -0.011, "delta": -0.094},
            "mean_top_bottom_spread": {
                "v14": -0.004,
                "v15": 0.032,
                "delta": 0.036,
            },
            "mean_top20_return_after_cost_proxy": {
                "v14": 0.033,
                "v15": 0.038,
                "delta": 0.005,
            },
            "five_day_top20_turnover_proxy": {
                "v14": 0.649,
                "v15": 0.577,
                "delta": -0.072,
            },
        },
    }
    gate = {
        "criteria": [
            {"key": "maximum_drawdown", "observed": "-0.074780630000"}
        ]
    }

    result = ModelMondayFreezeService.assess(summary, gate)

    assert result["decision"] == "rejected_consensus_only"
    assert result["passed_count"] == 2
    assert result["failed_count"] == 2
    assert result["insufficient_count"] == 2
    assert result["criteria"][0]["status"] == "passed"
    assert result["criteria"][2]["status"] == "failed"
    assert result["criteria"][4]["status"] == "passed"
    assert result["criteria"][5]["observed"].endswith("0/2 窗")


def test_monday_freeze_contract_is_append_only_and_manual_only() -> None:
    migration = (
        ROOT / "migrations" / "0123_monday_acceptance_and_research_freeze.sql"
    ).read_text("utf-8")
    router = (ROOT / "app" / "model_evidence_router.py").read_text("utf-8")

    for table in (
        "model_v15_acceptance_snapshot",
        "monday_research_freeze",
        "monday_research_freeze_item",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in migration
    assert migration.count("deny_monday_research_freeze_mutation") >= 4
    assert "candidate_count BETWEEN 5 AND 8" in migration
    assert "intraday_model_changes_allowed = false" in migration
    assert "formal_promotion_allowed = false" in migration
    assert "/api/v1/research/model-monday-freeze/finalize" in router
