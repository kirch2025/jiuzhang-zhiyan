from decimal import Decimal

from app.migrations import migration_directory
from app.portfolio_beta_exposure_diagnostic_service import (
    BETA_FLOOR,
    DIAGNOSTIC_VERSION,
    _bucket_metrics,
    _pool_feasibility,
    _rank_beta_correlation,
)


def _candidate(rank: int, beta: str | None) -> dict[str, object]:
    item: dict[str, object] = {
        "ts_code": f"{rank:06d}.SZ",
        "model_score": float(1000 - rank),
        "universe_rank": rank,
    }
    if beta is not None:
        item["beta_60"] = Decimal(beta)
    return item


def test_bucket_metrics_distinguish_coverage_and_beta_distribution() -> None:
    candidates = [
        _candidate(1, "0.40"),
        _candidate(2, "0.80"),
        _candidate(3, "1.20"),
        _candidate(4, None),
    ]

    metrics = _bucket_metrics(candidates)

    assert metrics["security_count"] == 4
    assert metrics["evidence_count"] == 3
    assert metrics["evidence_coverage"] == "0.750000000000"
    assert metrics["median_beta"] == "0.800000000000"
    assert metrics["share_beta_gte_080"] == "0.666666666667"


def test_pool_feasibility_reports_minimum_rank_preserving_replacements() -> None:
    candidates = [
        *[_candidate(rank, "0.50") for rank in range(1, 31)],
        *[_candidate(rank, "1.50") for rank in range(31, 61)],
    ]

    result = _pool_feasibility(candidates)

    assert BETA_FLOOR == Decimal("0.80")
    assert result["feasible"] is True
    assert result["maximum_attainable_beta"] == "1.500000000000"
    assert result["minimum_replacements"] == 9


def test_rank_beta_correlation_is_positive_when_high_beta_is_ranked_later() -> None:
    candidates = [
        _candidate(rank, str(Decimal(rank) / Decimal("10")))
        for rank in range(1, 11)
    ]

    assert _rank_beta_correlation(candidates) == "1.000000000000"


def test_port_beta_exposure_diagnostic_is_read_only_and_pit_bound() -> None:
    migration = (
        migration_directory() / "0098_port_beta_exposure_diagnostic.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent
        / "app"
        / "portfolio_beta_exposure_diagnostic_service.py"
    ).read_text("utf-8")

    assert DIAGNOSTIC_VERSION == "jz-port-beta-exposure-diagnostic-v1.0"
    assert "model_parameter_changed = false" in migration
    assert "ranking_changed = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "processed.signal_available_date<=%s" in service
    assert "cal_date<=%s" in (
        migration_directory().parent / "app" / "short_backtest_service.py"
    ).read_text("utf-8")
    assert '"portfolio_membership_changed": False' in service
    assert '"automatic_execution_allowed": False' in service
