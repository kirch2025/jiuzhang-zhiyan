from datetime import date, timedelta
from decimal import Decimal

from app.market_research_context import (
    build_quant_research_rating,
    enrich_factor_percentiles,
    enrich_market_style,
    index_correlations,
    verified_dividend_events,
)
from app.schemas import (
    MarketIndexHistoryPoint,
    MarketIndexTickerItem,
    MarketIndexTickerState,
)


def test_index_correlation_uses_overlapping_daily_returns() -> None:
    start = date(2026, 6, 1)
    stock_rows = [
        {"trade_date": start + timedelta(days=index), "close": Decimal(100 + index)}
        for index in range(30)
    ]
    index_history = [
        MarketIndexHistoryPoint(
            trade_date=start + timedelta(days=index),
            close=Decimal(200 + index * 2),
        )
        for index in range(30)
    ]
    snapshot = MarketIndexTickerState(
        status="ok",
        snapshot_type="close",
        as_of="2026-07-01T16:00:00+08:00",
        data_date=index_history[-1].trade_date,
        requested_count=1,
        received_count=1,
        items=[
            MarketIndexTickerItem(
                code="000300.SH",
                name="沪深300",
                price=index_history[-1].close,
                change=Decimal("2"),
                change_pct=Decimal("0.5"),
                trade_date=index_history[-1].trade_date,
                history=index_history,
            )
        ],
    )

    result = index_correlations(stock_rows, snapshot)

    assert result[0]["status"] == "available"
    assert result[0]["sample_count"] == 29
    assert result[0]["correlation"] is not None
    assert result[0]["source"] == "PostgreSQL daily_bar + TDX index daily"


def test_factor_and_style_metadata_state_boundaries() -> None:
    factor = enrich_factor_percentiles(
        [
            {
                "trade_date": date(2026, 7, 31),
                "factor_code": "volatility_20",
                "exposure": 1.2,
                "cross_section_sample_count": 5000,
                "cross_section_percentile": 91.0,
                "history_sample_count": 252,
                "history_percentile_252": 88.0,
            }
        ]
    )[0]
    style = enrich_market_style(
        [
            {
                "trade_date": date(2026, 7, 31),
                "factor_code": "size_log_mv",
                "low_return": Decimal("-0.2"),
                "high_return": Decimal("0.3"),
                "spread": Decimal("0.5"),
                "low_sample_count": 1000,
                "high_sample_count": 1000,
            }
        ]
    )[0]

    assert factor["label"] == "20日波动"
    assert "更高风险" in factor["interpretation"]
    assert style["low_label"] == "小市值"
    assert style["high_label"] == "大市值"


def test_verified_events_keep_known_at_and_real_source() -> None:
    event = verified_dividend_events(
        [
            {
                "event_key": "event-1",
                "known_at": date(2026, 4, 1),
                "ex_date": date(2026, 6, 1),
                "record_date": date(2026, 5, 31),
                "cash_div_tax": Decimal("0.25"),
                "cash_div": Decimal("0.25"),
                "stk_div": Decimal("0"),
                "div_proc": "实施",
                "source": "tushare",
                "quality_status": "valid",
            }
        ]
    )[0]

    assert event["known_at"] == date(2026, 4, 1)
    assert event["event_date"] == date(2026, 6, 1)
    assert event["source"] == "tushare"
    assert "0.25" in event["detail"]


def test_quant_rating_contract_uses_historically_validated_frozen_score() -> None:
    factor_date = date(2026, 8, 7)
    rows = [
        {
            "factor_code": factor_code,
            "cross_section_percentile": 70.0,
            "history_percentile_252": 65.0,
        }
        for factor_code in (
            "momentum_20",
            "reversal_5",
            "volatility_20",
            "liquidity_20",
            "size_log_mv",
        )
    ]

    result = build_quant_research_rating(
        {
            "factor_trade_date": factor_date,
            "signal_available_date": date(2026, 8, 10),
            "eligible_for_research": True,
        },
        rows,
        {
            "universe_percentile": Decimal("96.2"),
            "universe_count": 5196,
            "model_version": "jz-factor-score-v1.0.0",
            "calculation_run_id": "80e2c0b1-9dbc-4645-8bfa-08c5bc502714",
            "validation_gate_passed": False,
            "metrics": {
                "validation": {
                    "mean_rank_ic": 0.1157,
                    "positive_rank_ic_ratio": 0.7670,
                },
                "test": {
                    "mean_rank_ic": 0.0956,
                    "positive_rank_ic_ratio": 0.7319,
                },
            },
            "contributions": [
                {"factor_code": "reversal_5", "weight": 0.5, "exposure": 1.2},
                {"factor_code": "volatility_20", "weight": -0.5, "exposure": 0.8},
            ],
            "challenger_scores": {
                "factor_trade_date": factor_date,
                "signal_available_date": date(2026, 8, 10),
                "affects_rating": False,
                "algorithms": {
                    "lightgbm_lambdarank": {"universe_percentile": Decimal("88.2")},
                    "xgboost_ranker": {"universe_percentile": Decimal("84.1")},
                },
            },
        },
    )

    assert result["status"] == "research_live"
    assert result["rating"] == "strong_buy"
    assert result["display_label"] == "强烈买入"
    assert result["input_coverage"] == Decimal("1.0000")
    assert result["confidence"] == "medium"
    assert result["automatic_ordering_enabled"] is False
    assert result["blocking_reasons"] == []
    assert result["positive_contributors"][0]["factor_code"] == "reversal_5"
    assert result["negative_contributors"][0]["factor_code"] == "volatility_20"
    assert result["challenger_scores"]["affects_rating"] is False


def test_quant_rating_contract_keeps_missing_evidence_separate_from_neutral() -> None:
    result = build_quant_research_rating(
        {
            "factor_trade_date": None,
            "signal_available_date": None,
            "eligible_for_research": False,
        },
        [],
    )

    assert result["display_label"] == "暂不评级"
    assert result["input_coverage"] == Decimal("0.0000")
    assert "可交易性研究门禁未通过" in result["blocking_reasons"]
    assert "五项因子的横截面与252日历史分位尚未完整" in result["blocking_reasons"]
    assert "缺少同日冻结线性模型评分" in result["blocking_reasons"]
