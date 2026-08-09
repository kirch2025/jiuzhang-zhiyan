from datetime import date
from decimal import Decimal

from app.factor_diagnostics_service import build_factor_diagnostics


def _row(
    trade_date: date,
    rank_ic: str | None,
    quintiles: tuple[str, str, str, str, str],
) -> dict[str, object]:
    return {
        "trade_date": trade_date,
        "evaluation_available_date": trade_date,
        "ic": rank_ic,
        "rank_ic": rank_ic,
        "q1_return": quintiles[0],
        "q2_return": quintiles[1],
        "q3_return": quintiles[2],
        "q4_return": quintiles[3],
        "q5_return": quintiles[4],
        "long_short_return": str(
            Decimal(quintiles[4]) - Decimal(quintiles[0])
        ),
    }


def test_builds_monotonic_quintiles_and_period_diagnostics() -> None:
    rows = [
        _row(
            date(2025, 12, 31),
            "-0.10",
            ("-0.04", "-0.02", "0", "0.02", "0.04"),
        ),
        _row(
            date(2026, 1, 2),
            "0.20",
            ("-0.02", "-0.01", "0", "0.01", "0.02"),
        ),
        _row(
            date(2026, 4, 1),
            "0.10",
            ("-0.03", "-0.01", "0", "0.01", "0.03"),
        ),
    ]

    result = build_factor_diagnostics(
        factor_code="momentum_20",
        factor_name="20日动量",
        prior_direction="positive",
        horizon_days=20,
        as_of=date(2026, 5, 1),
        rows=list(reversed(rows)),
    )

    assert result["factor_trade_date_start"] == date(2025, 12, 31)
    assert result["factor_trade_date_end"] == date(2026, 4, 1)
    assert result["monotonicity_state"] == "increasing"
    assert result["monotonicity_correlation"] == Decimal("1")
    assert [item["mean_forward_return"] for item in result["quintiles"]] == [
        Decimal("-0.03"),
        Decimal("-0.01333333333333333333333333333"),
        Decimal("0"),
        Decimal("0.01333333333333333333333333333"),
        Decimal("0.03"),
    ]
    assert [item["period"] for item in result["yearly"]] == ["2025", "2026"]
    assert [item["period"] for item in result["quarterly"]] == [
        "2025-Q4",
        "2026-Q1",
        "2026-Q2",
    ]
    assert result["yearly"][1]["positive_rank_ic_ratio"] == Decimal("1")


def test_histogram_includes_edges_and_missing_values() -> None:
    rank_values = [None, "-0.20", "-0.15", "-0.01", "0", "0.20", "0.30"]
    rows = [
        _row(
            date(2026, 1, index + 1),
            value,
            ("0", "0", "0", "0", "0"),
        )
        for index, value in enumerate(rank_values)
    ]

    result = build_factor_diagnostics(
        factor_code="size_log_mv",
        factor_name="对数市值",
        prior_direction="research",
        horizon_days=5,
        as_of=date(2026, 2, 1),
        rows=rows,
    )

    assert result["monotonicity_state"] == "unavailable"
    assert sum(item["observation_count"] for item in result["ic_distribution"]) == 6
    assert sum(item["share"] for item in result["ic_distribution"]) == Decimal("1")
    assert result["ic_distribution"][1]["observation_count"] == 1
    assert result["ic_distribution"][-1]["observation_count"] == 2
