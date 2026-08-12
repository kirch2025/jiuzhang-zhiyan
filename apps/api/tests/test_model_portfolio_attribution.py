from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.migrations import migration_directory
from app.model_portfolio_attribution_service import (
    ATTRIBUTION_VERSION,
    ModelPortfolioAttributionService,
)


def test_attribution_contract_is_immutable_and_non_trading() -> None:
    migration = (
        migration_directory() / "0096_model_portfolio_attribution.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent
        / "app"
        / "model_portfolio_attribution_service.py"
    ).read_text("utf-8")

    assert ATTRIBUTION_VERSION == "jz-model-portfolio-attribution-v1.0"
    assert "backtest_model_portfolio_attribution_snapshot" in migration
    assert "evidence_fingerprint char(64)" in migration
    assert "never changes ranking, promotion or execution" in migration
    assert '"portfolio_rule_changed": False' in source
    assert '"model_promotion_authorized": False' in source
    assert '"automatic_execution_allowed": False' in source


def test_beta_and_point_in_time_industry_concentration_are_deterministic() -> None:
    beta = ModelPortfolioAttributionService._beta(
        [
            (Decimal("0.01"), Decimal("0.01")),
            (Decimal("-0.02"), Decimal("-0.02")),
            (Decimal("0.03"), Decimal("0.03")),
        ]
    )
    industry = ModelPortfolioAttributionService._industry(
        [
            {
                "trade_date": date(2026, 1, 5),
                "portfolio_weight": Decimal("0.6"),
                "industry_name": "银行",
                "match_count": 1,
            },
            {
                "trade_date": date(2026, 1, 5),
                "portfolio_weight": Decimal("0.4"),
                "industry_name": "电子",
                "match_count": 1,
            },
            {
                "trade_date": date(2026, 1, 6),
                "portfolio_weight": Decimal("0.5"),
                "industry_name": "银行",
                "match_count": 1,
            },
            {
                "trade_date": date(2026, 1, 6),
                "portfolio_weight": Decimal("0.5"),
                "industry_name": "电子",
                "match_count": 1,
            },
        ]
    )

    assert beta == Decimal("1")
    assert industry["coverage_ratio"] == "1.000000000000"
    assert industry["average_top_industry_weight"] == "0.550000000000"
    assert industry["average_hhi"] == "0.510000000000"


def test_build_item_separates_cost_cash_beta_and_industry_evidence() -> None:
    item = {
        "signal_source": "lightgbm_lambdarank",
        "backtest_run_id": uuid4(),
        "configuration": {
            "initial_capital_cny": "1000000",
            "target_size": 30,
        },
        "metrics": {
            "total_return": "-0.02",
            "benchmark_return": "0.10",
            "active_return": "-0.12",
        },
        "point_in_time_violation_count": 0,
        "accounting_identity_break_count": 0,
    }
    nav_rows = [
        {
            "trade_date": date(2026, 1, 5),
            "daily_return": Decimal("0.005"),
            "benchmark_daily_return": Decimal("0.01"),
            "active_return": Decimal("-0.005"),
            "cash_weight": Decimal("0.10"),
            "position_count": 27,
            "turnover": Decimal("0.5"),
            "transaction_cost_cny": Decimal("3000"),
        },
        {
            "trade_date": date(2026, 1, 6),
            "daily_return": Decimal("-0.002"),
            "benchmark_daily_return": Decimal("-0.004"),
            "active_return": Decimal("0.002"),
            "cash_weight": Decimal("0.08"),
            "position_count": 28,
            "turnover": Decimal("0"),
            "transaction_cost_cny": Decimal("0"),
        },
    ]
    industry_rows = [
        {
            "trade_date": row["trade_date"],
            "portfolio_weight": Decimal("0.9") if index == 0 else Decimal("0.92"),
            "industry_name": "银行",
            "match_count": 1,
        }
        for index, row in enumerate(nav_rows)
    ]

    result = ModelPortfolioAttributionService._build_item(
        item,
        nav_rows,
        industry_rows,
        {"order_rows": 10, "executed_rows": 9, "unexecuted_rows": 1},
    )

    assert result["portfolio_construction"]["average_cash_weight"] == "0.090000000000"
    assert result["turnover_and_cost"]["cost_share_of_initial_capital"] == (
        "0.003000000000"
    )
    assert "market_participation_gap" in result["evidence_findings"]
    assert "industry_concentration" in result["evidence_findings"]
    assert result["integrity"]["point_in_time_violation_count"] == 0
