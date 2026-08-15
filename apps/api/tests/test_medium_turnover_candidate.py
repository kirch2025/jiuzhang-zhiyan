from typing import Any

from app.medium_turnover_candidate_service import (
    COMPARISON_VERSION,
    MediumTurnoverCandidateService,
)
from app.migrations import migration_directory
from app.short_backtest_service import ShortBacktestService


def _candidates(count: int = 100) -> list[dict[str, Any]]:
    return [
        {
            "ts_code": f"{rank:06d}.SZ",
            "model_score": float(1000 - rank),
        }
        for rank in range(1, count + 1)
    ]


def test_medium_turnover_buffer_retains_top60_and_forces_exit_beyond() -> None:
    holdings = {
        **{f"{rank:06d}.SZ": object() for rank in range(1, 21)},
        **{f"{rank:06d}.SZ": object() for rank in range(41, 49)},
        "000061.SZ": object(),
        "000070.SZ": object(),
    }

    desired = ShortBacktestService._desired_codes(
        _candidates(),
        holdings,  # type: ignore[arg-type]
        {
            "target_size": 30,
            "portfolio_selection_rule": "turn_m1_top30_entry_top60_retain_forced_exit",
            "entry_rank_lte": 30,
            "retain_rank_lte": 60,
            "force_exit_rank_gt": 60,
            "maximum_replacements_per_rebalance": None,
        },
    )

    assert len(desired) == 30
    assert "000041.SZ" in desired
    assert "000048.SZ" in desired
    assert "000061.SZ" not in desired
    assert "000070.SZ" not in desired
    assert all(int(code[:6]) <= 60 for code in desired)


def test_medium_turnover_assessment_requires_relative_improvement_and_cost_gate() -> None:
    evidence = {
        "integrity_ready": True,
        "rebalance_audit": {"all_target_counts_complete": True},
        "delta": {
            "active_return": "0.010000000000",
            "maximum_drawdown": "-0.010000000000",
            "turnover_reduction_ratio": "0.300000000000",
            "transaction_cost_reduction_ratio": "0.300000000000",
        },
    }
    assert MediumTurnoverCandidateService._assessment(evidence) == "promising"

    evidence["delta"]["active_return"] = "-0.001000000000"
    assert MediumTurnoverCandidateService._assessment(evidence) == "rejected"


def test_medium_turnover_contract_is_fixed_append_only_and_non_trading() -> None:
    migration = (
        migration_directory() / "0118_lightgbm_medium_turnover_buffer.sql"
    ).read_text("utf-8")
    service_source = (
        migration_directory().parent / "app" / "medium_turnover_candidate_service.py"
    ).read_text("utf-8")

    assert COMPARISON_VERSION == "jz-port-turn-m1-comparison-v1.0"
    assert "entry_rank = 30" in migration
    assert "retention_rank = 60" in migration
    assert "append-only" in migration
    assert '"evaluation_role": "historical_replay_not_sealed"' in service_source
    assert '"parameter_search_performed": False' in service_source
    assert '"automatic_execution": False' in service_source
