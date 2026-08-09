from datetime import date
from decimal import Decimal

from app.tradeability_defense_service import TradeabilityDefenseService


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "ts_code": "000001.SZ",
        "current_name": "测试证券",
        "industry": "银行",
        "exchange": "SZSE",
        "trade_date": date(2026, 7, 31),
        "listing_stage": "seasoned",
        "can_buy_at_open": True,
        "can_sell_at_open": True,
        "eligible_for_research": True,
        "restriction_reasons": [],
        "liquidity_observations": 20,
        "average_amount_cny": Decimal("50000000"),
        "average_turnover_rate": Decimal("1.25"),
        "one_word_up_limit": False,
        "one_word_down_limit": False,
    }
    row.update(overrides)
    return row


def test_active_defense_blocks_incomplete_liquidity_evidence() -> None:
    item = TradeabilityDefenseService._item(
        _row(liquidity_observations=8),
        required_observations=16,
        minimum_average_amount_cny=Decimal("10000000"),
        minimum_average_turnover_rate=None,
    )

    assert item["defense_buy_allowed"] is False
    assert item["liquidity_passed"] is False
    assert item["reason_chain"][0]["code"] == "liquidity_history_incomplete"


def test_active_defense_blocks_any_confirmed_one_word_limit() -> None:
    for field in ("one_word_up_limit", "one_word_down_limit"):
        item = TradeabilityDefenseService._item(
            _row(**{field: True}),
            required_observations=16,
            minimum_average_amount_cny=Decimal("10000000"),
            minimum_average_turnover_rate=Decimal("0.5"),
        )

        assert item["defense_buy_allowed"] is False
        assert item["severity"] == "critical"
        assert any(reason["code"].startswith("one_word_") for reason in item["reason_chain"])


def test_coverage_trend_flags_only_material_single_day_drop() -> None:
    trend = TradeabilityDefenseService._trend(
        [
            {
                "trade_date": date(2026, 7, 29),
                "total_count": 100,
                "research_eligible_count": 90,
                "buy_open_allowed_count": 88,
                "sell_open_allowed_count": 89,
            },
            {
                "trade_date": date(2026, 7, 30),
                "total_count": 100,
                "research_eligible_count": 70,
                "buy_open_allowed_count": 68,
                "sell_open_allowed_count": 69,
            },
            {
                "trade_date": date(2026, 7, 31),
                "total_count": 100,
                "research_eligible_count": 40,
                "buy_open_allowed_count": 38,
                "sell_open_allowed_count": 39,
            },
        ]
    )

    assert [item["abrupt_drop"] for item in trend] == [False, False, True]
    assert trend[-1]["coverage_ratio"] == 0.4


def test_capability_matrix_locks_unverified_intraday_evidence() -> None:
    capabilities = {
        capability["capability_code"]: capability
        for capability in TradeabilityDefenseService._capabilities()
    }

    assert capabilities["rolling_liquidity"]["status"] == "available"
    assert capabilities["one_word_limit"]["status"] == "available"
    assert capabilities["limit_timestamp"]["status"] == "locked"
    assert capabilities["order_book_depth"]["status"] == "locked"
    assert capabilities["restricted_share_release"]["status"] == "locked"
