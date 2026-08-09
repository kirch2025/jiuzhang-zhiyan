import json
from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from app.cross_asset_service import EVIDENCE_BOUNDARY
from app.data_quality import (
    normalize_futures_contract_profile,
    normalize_fx_instrument_profile,
    normalize_hk_security_profile,
)
from app.data_sources.tushare import TushareAdapter
from app.migrations import migration_directory
from app.schemas import MarketEvidenceSyncRequest, default_market_evidence_datasets


def test_phase2_migration_keeps_three_reference_universes_isolated() -> None:
    migration = (migration_directory() / "0051_cross_asset_reference_phase2.sql").read_text(
        "utf-8"
    )
    for table in (
        "futures_contract_profile",
        "hk_security_profile",
        "fx_instrument_profile",
    ):
        assert table in migration
    assert "REFERENCES security_master" not in migration
    assert "continuous mappings, prices and trading capabilities are outside" in migration.lower()


def test_phase2_stability_gate_requires_weekly_clean_observations() -> None:
    migration = (
        migration_directory() / "0052_cross_asset_reference_stability.sql"
    ).read_text("utf-8")
    assert "cross_asset_reference_observation" in migration
    assert "Five clean observations spanning at least 28 days" in migration
    assert "never unlock prices or trading automatically" in migration


def test_phase2_dataset_is_manual_and_snapshot_bounded() -> None:
    assert "cross_asset_phase2" not in default_market_evidence_datasets()
    with pytest.raises(ValidationError):
        MarketEvidenceSyncRequest(
            start_date=date(2026, 6, 1),
            end_date=date(2026, 8, 4),
            datasets=["cross_asset_phase2"],
        )


def test_phase2_normalizers_preserve_asset_specific_semantics() -> None:
    observed_on = date(2026, 8, 4)
    future = normalize_futures_contract_profile(
        {
            "ts_code": "IF2608.CFX",
            "symbol": "IF2608",
            "exchange": "CFFEX",
            "name": "沪深300期货2608",
            "fut_code": "IF",
            "per_unit": "300",
            "delist_date": "20260821",
        },
        observed_on=observed_on,
    )
    hk = normalize_hk_security_profile(
        {
            "ts_code": "00005.HK",
            "name": "汇丰控股",
            "list_status": "L",
            "trade_unit": "400",
            "curr_type": "HKD",
        },
        observed_on=observed_on,
    )
    fx = normalize_fx_instrument_profile(
        {
            "ts_code": "USDCNH.FXCM",
            "name": "美元人民币",
            "classify": "FX",
            "exchange": "FXCM",
            "min_unit": "1",
            "max_unit": "1000",
            "traget_spread": "5",
        },
        observed_on=observed_on,
    )
    assert future.row and future.row["exchange"] == "CFFEX"
    assert hk.row and hk.row["currency"] == "HKD"
    assert fx.row and fx.row["target_spread"] is not None
    assert "连续合约、行情、复权、汇率换算" in EVIDENCE_BOUNDARY


def test_phase2_tushare_methods_use_bounded_official_endpoints() -> None:
    requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read())
        requests.append(payload)
        fields = str(payload["fields"]).split(",")
        api_name = payload["api_name"]
        params = payload["params"]
        if api_name == "fut_basic":
            exchange = str(params["exchange"])
            item = {
                "ts_code": f"T2608.{exchange}",
                "symbol": "T2608",
                "exchange": exchange,
                "name": "测试合约",
            }
        elif api_name == "hk_basic":
            item = {
                "ts_code": "00005.HK",
                "name": "汇丰控股",
                "list_status": "L",
            }
        else:
            item = {
                "ts_code": "USDCNH.FXCM",
                "name": "美元人民币",
                "classify": "FX",
                "exchange": "FXCM",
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
    assert len(adapter.fetch_futures_contracts()) == 6
    assert len(adapter.fetch_hk_securities()) == 1
    assert len(adapter.fetch_fx_instruments()) == 1
    assert [item["api_name"] for item in requests].count("fut_basic") == 6
    assert [item["api_name"] for item in requests][-2:] == ["hk_basic", "fx_obasic"]
    assert all(
        item["params"]["fut_type"] == "1"
        for item in requests
        if item["api_name"] == "fut_basic"
    )
    assert requests[-2]["params"] == {"list_status": "L", "limit": 5000, "offset": 0}
