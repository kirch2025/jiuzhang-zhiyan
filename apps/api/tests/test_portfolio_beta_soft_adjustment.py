from decimal import Decimal

from app.migrations import migration_directory
from app.portfolio_beta_soft_adjustment_service import (
    COMPARISON_VERSION,
    PortfolioBetaSoftAdjustmentService,
)
from app.short_backtest_service import ShortBacktestError, ShortBacktestService


def _candidate(rank: int, beta: str | None) -> dict[str, object]:
    item: dict[str, object] = {
        "ts_code": f"{rank:06d}.SZ",
        "model_score": 100.0 - rank,
        "universe_rank": rank,
        "beta_observations": 60 if beta is not None else 20,
        "can_buy_at_open": True,
        "restriction_reasons": [],
    }
    if beta is not None:
        item["beta_60"] = Decimal(beta)
    return item


def test_fixed_soft_beta_blend_preserves_raw_rank_and_reorders_only_top60() -> None:
    candidates = [
        *[_candidate(rank, "0.40") for rank in range(1, 31)],
        *[_candidate(rank, "1.80") for rank in range(31, 61)],
    ]

    selected, audit = ShortBacktestService._beta_soft_adjusted_codes(
        candidates,
        {
            "target_size": 30,
            "beta_candidate_pool_size": 60,
            "beta_blend_weight": "0.10",
            "beta_lookback_trade_days": 60,
            "beta_minimum_observations": 40,
        },
    )

    assert len(selected) == 30
    assert audit["replacement_count"] > 0
    assert audit["adjusted_portfolio_beta"] > audit["baseline_portfolio_beta"]
    assert audit["evidence_security_count"] == 60
    assert [item["universe_rank"] for item in candidates] == list(range(1, 61))
    assert [item["model_score"] for item in candidates] == [
        100.0 - rank for rank in range(1, 61)
    ]


def test_missing_beta_receives_no_adjustment_instead_of_imputation() -> None:
    candidates = [_candidate(1, None)] + [
        _candidate(rank, str(Decimal("0.5") + Decimal(rank) / Decimal("100")))
        for rank in range(2, 61)
    ]

    _, audit = ShortBacktestService._beta_soft_adjusted_codes(
        candidates,
        {
            "target_size": 30,
            "beta_candidate_pool_size": 60,
            "beta_blend_weight": "0.10",
        },
    )

    first = audit["rank_evidence"][0]
    assert first["beta_60"] is None
    assert first["beta_percentile"] is None
    assert first["adjusted_score"] == first["model_percentile"]


def test_soft_beta_weight_is_fixed_and_not_tuned() -> None:
    candidates = [_candidate(rank, "1.00") for rank in range(1, 61)]

    try:
        ShortBacktestService._beta_soft_adjusted_codes(
            candidates,
            {
                "target_size": 30,
                "beta_candidate_pool_size": 60,
                "beta_blend_weight": "0.20",
            },
        )
    except ShortBacktestError as exc:
        assert "10%" in str(exc)
    else:
        raise AssertionError("non-preregistered weight must be rejected")


def test_soft_beta_assessment_does_not_require_positive_absolute_return() -> None:
    evidence = {
        "integrity_ready": True,
        "delta": {
            "realized_internal_beta": "0.060000000000",
            "average_target_beta": "0.040000000000",
            "active_return": "-0.005000000000",
            "maximum_drawdown": "-0.010000000000",
            "transaction_cost_ratio": "1.100000000000",
        },
        "candidate": {"total_return": "-0.200000000000"},
    }

    assert PortfolioBetaSoftAdjustmentService._assessment(evidence) == "promising"


def test_soft_beta_contract_is_pit_fixed_non_trading_and_auditable() -> None:
    migration = (
        migration_directory() / "0101_port_beta_soft_adjustment.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent
        / "app"
        / "portfolio_beta_soft_adjustment_service.py"
    ).read_text("utf-8")

    assert COMPARISON_VERSION == "jz-port-beta-soft-r1-comparison-v1.0"
    assert "beta_blend_weight = 0.10" in migration
    assert "raw_model_scores_changed = false" in migration
    assert "parameter_search_performed = false" in migration
    assert '"candidate_pool_expanded": False' in service
    assert '"positive_return_required": False' in service
    assert '"automatic_execution": False' in service
