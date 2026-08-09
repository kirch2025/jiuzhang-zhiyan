import json

import httpx

from app.data_sources.tdx import TdxAdapter
from app.market_index_service import INDEX_UNIVERSE, MarketIndexService


def test_market_index_snapshot_uses_real_tdx_daily_history() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read())
        assert payload["method"] == "get_market_data"
        assert payload["params"]["count"] == 40
        assert payload["params"]["field_list"] == ["Date", "Time", "Close"]
        values = {
            code: {
                "ErrorId": "0",
                "Date": ["20260730", "20260731"],
                "Close": ["100.00", "101.25"],
                "Time": ["0", "0"],
            }
            for code, _ in INDEX_UNIVERSE
        }
        return httpx.Response(
            200,
            json={"result": {"ErrorId": "0", "Value": values}},
        )

    service = MarketIndexService(
        TdxAdapter(transport=httpx.MockTransport(handler)),
        cache_ttl_seconds=0,
    )

    result = service.snapshot()

    assert result.status == "ok"
    assert result.source == "tdx"
    assert result.received_count == len(INDEX_UNIVERSE)
    assert result.items[0].name == "上证指数"
    assert str(result.items[0].price) == "101.25"
    assert str(result.items[0].change) == "1.25"
    assert str(result.items[0].change_pct) == "1.25"
    assert [str(point.close) for point in result.items[0].history] == [
        "100.00",
        "101.25",
    ]


def test_market_index_snapshot_reports_partial_without_fabricating_rows() -> None:
    code, _ = INDEX_UNIVERSE[0]
    adapter = TdxAdapter(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "result": {
                        "ErrorId": "0",
                        "Value": {
                            code: {
                                "ErrorId": "0",
                                "Date": ["20260730", "20260731"],
                                "Close": ["100.00", "99.50"],
                            }
                        },
                    }
                },
            )
        )
    )

    result = MarketIndexService(adapter, cache_ttl_seconds=0).snapshot()

    assert result.status == "partial"
    assert result.received_count == 1
    assert [item.code for item in result.items] == [code]
    assert str(result.items[0].change_pct) == "-0.50"
