from datetime import date
from pathlib import Path

import numpy as np

from app.model_v14_attribution_service import (
    DIAGNOSTIC_VERSION,
    _analyze_day,
    _summarize_period,
)

ROOT = Path(__file__).resolve().parents[1]


def test_daily_deciles_and_top_twenty_are_inference_only_and_directional() -> None:
    values = np.arange(1000, dtype=np.float64) / 10000
    daily = _analyze_day(
        trade_date=date(2026, 1, 5),
        returns=values,
        scores=values,
        sizes=np.arange(1000, dtype=np.float64),
        liquidities=np.arange(1000, dtype=np.float64)[::-1],
        industries=["电子" if index % 2 else "机械设备" for index in range(1000)],
    )
    summary = _summarize_period("validation", [daily], "a" * 64)

    assert summary["deciles"][0]["mean_forward_return"] > summary["deciles"][-1][
        "mean_forward_return"
    ]
    assert summary["decile_monotonic_pair_ratio"] == 1.0
    assert summary["top20_minus_rank21_30"] > 0
    assert summary["pattern_code"] == "ranking_effective"


def test_non_monotonic_deciles_are_not_overstated_as_fully_effective() -> None:
    daily = {
        "trade_date": "2026-01-05",
        "decile_returns": [0.03, 0.01, 0.025, 0.005, 0.02, 0.0, 0.015, -0.005, 0.01, -0.01],
        "top20_return": 0.04,
        "top20_active_return": 0.03,
        "top30_active_return": 0.025,
        "rank21_30_active_return": 0.015,
        "top20_minus_rank21_30": 0.015,
        "top20_minus_d1_remainder": 0.01,
        "market_forward_return": 0.01,
        "regime": "balanced",
        "top20_mean_size_percentile": 0.2,
        "top20_mean_liquidity_percentile": 0.6,
        "style": {
            axis: {
                code: {"share": 1 / 3, "active_contribution": 0.01}
                for code in ("low", "middle", "high")
            }
            for axis in ("size", "liquidity")
        },
        "industry": {"电子": {"share": 1.0, "active_contribution": 0.03}},
    }

    summary = _summarize_period("validation", [daily], "b" * 64)

    assert summary["d1_minus_d10"] > 0
    assert summary["pattern_code"] == "directional_but_non_monotonic"


def test_v14_attribution_database_contract_is_append_only_and_non_mutating() -> None:
    migration = (
        ROOT / "migrations" / "0124_v14_economic_attribution.sql"
    ).read_text("utf-8")
    source = (
        ROOT / "app" / "model_v14_attribution_service.py"
    ).read_text("utf-8")

    assert DIAGNOSTIC_VERSION == "jz-v14-economic-attribution-v1.2"
    assert "model_v14_economic_attribution_snapshot" in migration
    assert "append-only" in migration
    assert "training_performed = false" in migration
    assert '"training_performed": False' in source
    assert '"portfolio_rule_changed": False' in source
    assert '"promotion_authorized": False' in source
