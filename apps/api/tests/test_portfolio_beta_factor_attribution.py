from decimal import Decimal

import numpy as np

from app.migrations import migration_directory
from app.portfolio_beta_factor_attribution_service import (
    ATTRIBUTION_VERSION,
    _date_attribution,
    _rankdata,
)


def test_rankdata_uses_average_rank_for_ties() -> None:
    ranks = _rankdata(np.asarray([3.0, 1.0, 1.0, 2.0], dtype=np.float64))

    assert ranks.tolist() == [4.0, 1.5, 1.5, 3.0]


def test_date_attribution_identifies_low_beta_model_contribution() -> None:
    candidates = []
    contributions = []
    for index in range(1, 121):
        beta = Decimal(index) / Decimal("100")
        candidates.append(
            {
                "ts_code": f"{index:06d}.SZ",
                "model_score": float(-beta),
                "beta_60": beta,
                "momentum_20_neutralized": float(beta),
                "reversal_5_neutralized": float(index % 7),
                "volatility_20_neutralized": float(index % 11),
                "liquidity_20_neutralized": float(index % 13),
                "size_log_mv_neutralized": float(index % 17),
            }
        )
        contributions.append([-float(beta), 0.0, 0.0, 0.0, 0.0, 0.0])

    result = _date_attribution(candidates, np.asarray(contributions, dtype=np.float64))

    assert result["model_score_beta_pearson"] == "-1.000000000000"
    momentum = result["factors"][0]
    assert momentum["feature"] == "momentum_20_neutralized"
    assert momentum["shap_beta_pearson"] == "-1.000000000000"
    assert momentum["tilt_direction"] == "low_beta"
    assert momentum["importance_share"] == "1.000000000000"


def test_factor_attribution_contract_is_read_only_and_pit_bound() -> None:
    migration = (migration_directory() / "0099_port_beta_factor_attribution.sql").read_text("utf-8")
    service = (
        migration_directory().parent / "app" / "portfolio_beta_factor_attribution_service.py"
    ).read_text("utf-8")

    assert ATTRIBUTION_VERSION == "jz-port-beta-factor-attribution-v1.0"
    assert "model_parameter_changed = false" in migration
    assert "raw_score_changed = false" in migration
    assert "ranking_changed = false" in migration
    assert "portfolio_membership_changed = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "processed.signal_available_date<=%s" in (
        migration_directory().parent / "app" / "portfolio_beta_exposure_diagnostic_service.py"
    ).read_text("utf-8")
    assert '"association_not_causation": True' in service
    assert '"automatic_execution_allowed": False' in service
