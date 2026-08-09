import json
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from app.cross_asset_service import (
    EVIDENCE_BOUNDARY,
    classify_macro_release_attention,
    load_broker_recommendation_board,
)
from app.data_quality import (
    normalize_broker_recommendation,
    normalize_cn_gdp,
    normalize_fund_profile,
    normalize_macro_schedule,
    normalize_shibor,
)
from app.data_sources.tushare import TushareAdapter
from app.migrations import migration_directory
from app.schemas import MarketEvidenceSyncRequest, default_market_evidence_datasets


def test_cross_asset_migration_keeps_assets_and_visibility_boundaries_separate() -> None:
    migration = (migration_directory() / "0050_cross_asset_macro_phase1.sql").read_text(
        "utf-8"
    )
    for table in (
        "fund_profile",
        "macro_release_schedule",
        "macro_observation_vintage",
        "broker_monthly_recommendation",
    ):
        assert table in migration
    assert "first_observed_on" in migration
    assert "observation_snapshot" in migration
    assert "REFERENCES security_master" in migration
    fund_block = migration.split("CREATE TABLE IF NOT EXISTS macro_release_schedule")[0]
    assert "REFERENCES security_master" not in fund_block


def test_cross_asset_dataset_is_manual_and_bounded() -> None:
    assert "cross_asset_phase1" not in default_market_evidence_datasets()
    with pytest.raises(ValidationError):
        MarketEvidenceSyncRequest(
            start_date=date(2024, 1, 1),
            end_date=date(2026, 8, 4),
            datasets=["cross_asset_phase1"],
        )


def test_cross_asset_normalizers_preserve_first_known_semantics() -> None:
    observed_on = date(2026, 8, 4)
    fund = normalize_fund_profile(
        {
            "ts_code": "510300.SH",
            "name": "沪深300ETF",
            "market": "E",
            "status": "L",
            "m_fee": "0.15",
        },
        observed_on=observed_on,
    )
    gdp = normalize_cn_gdp(
        {"quarter": "2026Q2", "gdp": "100", "gdp_yoy": "5.2"},
        observed_on=observed_on,
    )
    schedule = normalize_macro_schedule(
        {
            "month": "202608",
            "publish_date": "20260809",
            "title": "居民消费价格指数",
            "issuing_org": "国家统计局",
        },
        observed_on=observed_on,
    )
    shibor = normalize_shibor({"date": "20260804", "on": "1.31", "1w": "1.42"})
    broker = normalize_broker_recommendation(
        {
            "month": "202608",
            "broker": "测试券商",
            "ts_code": "600000.SH",
            "name": "浦发银行",
        },
        observed_on=observed_on,
    )
    assert fund.row and fund.row["observed_on"] == observed_on
    assert gdp.row and gdp.row["available_on"] is None
    assert gdp.row["availability_scope"] == "observation_snapshot"
    assert schedule.row and schedule.row["observed_on"] == observed_on
    assert shibor.row and shibor.row["available_on"] == observed_on
    assert broker.row and broker.row["first_observed_on"] == observed_on
    assert "不构成评级、买卖信号" in EVIDENCE_BOUNDARY


def test_macro_release_attention_is_deterministic_and_not_directional() -> None:
    assert classify_macro_release_attention("居民消费价格指数月度报告") == "high"
    assert classify_macro_release_attention("固定资产投资月度报告") == "medium"
    assert classify_macro_release_attention("流通领域重要生产资料价格变动") == "routine"


def test_tushare_cross_asset_methods_use_bounded_official_endpoints() -> None:
    requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read())
        requests.append(payload)
        fields = str(payload["fields"]).split(",")
        api_name = payload["api_name"]
        if api_name == "fund_basic":
            item = {"ts_code": "510300.SH", "name": "沪深300ETF", "market": "E"}
        elif api_name == "cn_schedule":
            item = {
                "month": "202608",
                "publish_date": "20260809",
                "title": "CPI",
                "issuing_org": "国家统计局",
            }
        elif api_name == "cn_gdp":
            item = {"quarter": "2026Q2", "gdp": "100", "gdp_yoy": "5.2"}
        elif api_name == "shibor":
            item = {"date": "20260804", "on": "1.31"}
        else:
            item = {
                "month": "202608",
                "broker": "测试券商",
                "ts_code": "600000.SH",
                "name": "浦发银行",
            }
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": fields,
                    "items": [[item.get(field) for field in fields]],
                },
            },
        )

    adapter = TushareAdapter("test-token", transport=httpx.MockTransport(handler))
    adapter.fetch_exchange_funds()
    adapter.fetch_cn_schedule("202608")
    adapter.fetch_cn_gdp()
    adapter.fetch_shibor(date(2026, 8, 1), date(2026, 8, 4))
    adapter.fetch_broker_recommendations("202608")
    assert [item["api_name"] for item in requests] == [
        "fund_basic",
        "cn_schedule",
        "cn_gdp",
        "shibor",
        "broker_recommend",
    ]
    assert requests[0]["params"] == {"market": "E", "status": "L", "limit": 5000, "offset": 0}
    assert requests[-1]["params"] == {"month": "202608", "limit": 1000, "offset": 0}


def test_broker_board_contract_exposes_point_in_time_filters() -> None:
    assert callable(load_broker_recommendation_board)
    source = load_broker_recommendation_board.__doc__ or ""
    assert "point-in-time" in source
