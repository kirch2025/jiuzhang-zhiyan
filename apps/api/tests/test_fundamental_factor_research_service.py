from decimal import Decimal

from app.fundamental_factor_research_service import (
    FACTOR_COLUMNS,
    FundamentalFactorResearchService,
)
from app.migrations import migration_directory


def test_fundamental_candidate_research_is_isolated_from_production_factors() -> None:
    migration = (
        migration_directory() / "0041_fundamental_factor_candidate_research.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent
        / "app"
        / "fundamental_factor_research_service.py"
    ).read_text("utf-8")
    main = (migration_directory().parent / "app" / "main.py").read_text("utf-8")

    assert "fundamental_factor_monthly_snapshot" in migration
    assert "fundamental_factor_monthly_evaluation" in migration
    assert "fundamental_factor_research_summary" in migration
    assert "insert into factor_definition" not in migration.lower()
    assert '"production_scoring_enabled": False' in service
    assert "percent_rank() over" in service
    assert "industry_neutral_rank_ic" in service
    assert '"/api/v1/factors/research/fundamentals"' in main
    assert set(FACTOR_COLUMNS) == {
        "roe_quality",
        "revenue_growth_yoy",
        "profit_growth_yoy",
        "cash_conversion_quality",
        "revenue_growth_acceleration",
        "profit_growth_acceleration",
        "earnings_improvement_composite",
        "cash_conversion_acceleration",
    }


def test_earnings_improvement_research_preserves_point_in_time_lineage() -> None:
    migration = (
        migration_directory() / "0087_earnings_improvement_factor_research.sql"
    ).read_text("utf-8")
    service = (
        migration_directory().parent
        / "app"
        / "fundamental_factor_research_service.py"
    ).read_text("utf-8")

    assert "prior_report_known_at <= snapshot_date" in migration
    assert "prior_report_period < report_period" in migration
    assert "earnings_improvement_composite" in migration
    assert "financial.report_period<report.report_period" in service
    assert "financial.known_at<=universe.snapshot_date" in service
    assert "production_scoring_changed" in service


def test_fundamental_readiness_rejects_insufficient_data_coverage() -> None:
    reasons = FundamentalFactorResearchService._readiness_reasons(
        {
            "observation_months": 12,
            "eligible_months": 10,
            "average_coverage": Decimal("0.60"),
            "mean_rank_ic": Decimal("0.02"),
            "half_a": Decimal("0.02"),
            "half_b": Decimal("0.01"),
            "average_industry_coverage": Decimal("0.90"),
            "mean_industry_neutral_rank_ic": Decimal("0.02"),
            "industry_half_a": Decimal("0.02"),
            "industry_half_b": Decimal("0.01"),
        }
    )

    assert "data:observation_months_below_24" in reasons
    assert "data:eligible_months_below_18" in reasons
    assert "data:average_coverage_below_70pct" in reasons


def test_fundamental_readiness_requires_stable_rank_ic_direction() -> None:
    reasons = FundamentalFactorResearchService._readiness_reasons(
        {
            "observation_months": 40,
            "eligible_months": 40,
            "average_coverage": Decimal("0.90"),
            "mean_rank_ic": Decimal("0.02"),
            "half_a": Decimal("0.02"),
            "half_b": Decimal("-0.01"),
            "average_industry_coverage": Decimal("0.90"),
            "mean_industry_neutral_rank_ic": Decimal("0.02"),
            "industry_half_a": Decimal("0.02"),
            "industry_half_b": Decimal("0.01"),
        }
    )

    assert reasons == ["stability:train_halves_not_same_sign"]


def test_fundamental_readiness_requires_historical_industry_coverage() -> None:
    reasons = FundamentalFactorResearchService._readiness_reasons(
        {
            "observation_months": 40,
            "eligible_months": 40,
            "average_coverage": Decimal("0.90"),
            "mean_rank_ic": Decimal("0.02"),
            "half_a": Decimal("0.02"),
            "half_b": Decimal("0.01"),
            "average_industry_coverage": Decimal("0.80"),
            "mean_industry_neutral_rank_ic": Decimal("0.02"),
            "industry_half_a": Decimal("0.02"),
            "industry_half_b": Decimal("0.01"),
        }
    )

    assert reasons == ["data:industry_coverage_below_85pct"]
