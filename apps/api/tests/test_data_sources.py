from datetime import date

import httpx
import pytest

from app.data_sources.base import DataSourceError
from app.data_sources.tdx import TdxAdapter
from app.data_sources.tushare import (
    TushareAdapter,
    _hostname_uses_fake_ip,
    _normalise_proxy_url,
    _valid_public_ips,
)


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("127.0.0.1:10090", "http://127.0.0.1:10090"),
        ("http=127.0.0.1:10090;https=127.0.0.1:10091", "http://127.0.0.1:10090"),
        ("https://proxy.example:443", "https://proxy.example:443"),
        ("", None),
        ("not-a-proxy", None),
        ("http://127.0.0.1:bad", None),
    ],
)
def test_tushare_proxy_value_is_normalised_without_credentials(
    raw_value: str,
    expected: str | None,
) -> None:
    assert _normalise_proxy_url(raw_value) == expected


def test_tushare_fallback_ips_reject_private_and_invalid_values() -> None:
    assert _valid_public_ips(
        "60.205.198.20,127.0.0.1,not-an-ip,8.140.225.26,60.205.198.20"
    ) == ("60.205.198.20", "8.140.225.26")


def test_tushare_fake_ip_detection_requires_all_answers_in_reserved_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.data_sources.tushare.socket.getaddrinfo",
        lambda *args, **kwargs: [
            (2, 1, 6, "", ("198.18.0.128", 80)),
            (2, 1, 6, "", ("198.18.0.129", 80)),
        ],
    )
    assert _hostname_uses_fake_ip("api.tushare.pro", 80) is True


def test_tushare_fake_ip_routes_use_proxy_then_public_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.data_sources.tushare._hostname_uses_fake_ip",
        lambda hostname, port: True,
    )
    monkeypatch.setattr(
        "app.data_sources.tushare._windows_configured_proxy",
        lambda: "http://127.0.0.1:10090",
    )
    routes = TushareAdapter("test-token")._request_routes()

    assert [route[3] for route in routes] == [
        "windows_or_explicit_proxy",
        "public_ip_direct:60.205.198.20",
        "public_ip_direct:8.140.225.26",
    ]
    assert routes[1][2] == {"Host": "api.tushare.pro"}


def test_tushare_adapter_maps_fields_without_exposing_token() -> None:
    token = "test-token-must-never-appear"

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        assert token in payload
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": ["ts_code", "trade_date", "close"],
                    "items": [["000001.SZ", "20260729", 12.3]],
                },
            },
        )

    adapter = TushareAdapter(token, transport=httpx.MockTransport(handler))
    rows = adapter.fetch_daily(date(2026, 7, 29))

    assert rows == [{"ts_code": "000001.SZ", "trade_date": "20260729", "close": 12.3}]


def test_tushare_adapter_sanitizes_business_errors() -> None:
    token = "test-token-must-never-appear"
    adapter = TushareAdapter(
        token,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"code": -1, "msg": token})
        ),
    )

    with pytest.raises(DataSourceError) as captured:
        adapter.fetch_security_master()

    assert token not in str(captured.value)


def test_tdx_adapter_maps_latest_market_data() -> None:
    adapter = TdxAdapter(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "result": {
                        "ErrorId": 0,
                        "Value": {"000001.SZ": {"close": 12.3}},
                    }
                },
            )
        )
    )

    assert adapter.fetch_latest_daily(["000001.SZ"]) == {"000001.SZ": {"close": 12.3}}


def test_tushare_security_master_includes_all_listing_statuses_and_deduplicates() -> None:
    requested_statuses: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        for status in ("L", "D", "P", "G"):
            if f'"list_status":"{status}"' in payload:
                requested_statuses.append(status)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": [
                        "ts_code",
                        "symbol",
                        "name",
                        "exchange",
                        "list_status",
                    ],
                    "items": [["000001.SZ", "000001", "平安银行", "SZSE", "L"]],
                },
            },
        )

    rows = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_security_master()

    assert requested_statuses == ["L", "D", "P", "G"]
    assert len(rows) == 1
    assert rows[0]["ts_code"] == "000001.SZ"


def test_tushare_company_profiles_split_exchanges_and_preserve_source_fields() -> None:
    requested_exchanges: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        for exchange in ("SSE", "SZSE", "BSE"):
            if f'"exchange":"{exchange}"' in payload:
                requested_exchanges.append(exchange)
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": [
                        "ts_code",
                        "com_name",
                        "chairman",
                        "manager",
                        "reg_capital",
                        "setup_date",
                        "province",
                        "city",
                        "website",
                        "employees",
                        "main_business",
                    ],
                    "items": [[
                        "002760.SZ",
                        "凤形股份有限公司",
                        "周政华",
                        "周政华",
                        10798.8706,
                        "19971229",
                        "江西",
                        "南昌市",
                        "www.fengxing.com",
                        807,
                        "耐磨材料的研发、生产、销售和技术服务。",
                    ]],
                },
            },
        )

    rows = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_company_profiles()

    assert requested_exchanges == ["SSE", "SZSE", "BSE"]
    assert len(rows) == 1
    assert rows[0]["setup_date"] == "19971229"
    assert rows[0]["employees"] == 807


def test_tushare_corporate_action_adapters_map_and_filter_dates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        if '"api_name":"adj_factor"' in payload:
            fields = ["ts_code", "trade_date", "adj_factor"]
            items = [["000001.SZ", "20260729", 148.2]]
        elif '"api_name":"suspend_d"' in payload:
            fields = ["ts_code", "trade_date", "suspend_timing", "suspend_type"]
            items = [["000001.SZ", "20260729", "09:30-10:30", "S"]]
        else:
            fields = [
                "ts_code",
                "end_date",
                "ann_date",
                "div_proc",
                "stk_div",
                "stk_bo_rate",
                "stk_co_rate",
                "cash_div",
                "cash_div_tax",
                "record_date",
                "ex_date",
                "pay_date",
                "div_listdate",
                "imp_ann_date",
                "base_date",
                "base_share",
            ]
            items = [
                [
                    "000001.SZ",
                    "20251231",
                    "20260320",
                    "实施",
                    None,
                    None,
                    None,
                    None,
                    0.2,
                    "20260610",
                    "20260611",
                    "20260611",
                    None,
                    "20260601",
                    None,
                    None,
                ],
                [
                    "000001.SZ",
                    "20121231",
                    "20130320",
                    "实施",
                    None,
                    None,
                    None,
                    None,
                    0.1,
                    "20130610",
                    "20130611",
                    "20130611",
                    None,
                    "20130601",
                    None,
                    None,
                ],
            ]
        return httpx.Response(
            200,
            json={"code": 0, "data": {"fields": fields, "items": items}},
        )

    adapter = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    )

    assert len(adapter.fetch_adjustment_factors(date(2026, 7, 29))) == 1
    assert len(adapter.fetch_trading_halts(date(2026, 7, 29))) == 1
    assert len(
        adapter.fetch_dividends(
            "000001.SZ",
            date(2014, 1, 1),
            date(2026, 7, 29),
        )
    ) == 1


def test_tushare_daily_basic_requests_factor_input_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        assert '"api_name":"daily_basic"' in payload
        assert "turnover_rate" in payload
        assert "total_mv" in payload
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": [
                        "ts_code",
                        "trade_date",
                        "turnover_rate",
                        "total_mv",
                    ],
                    "items": [["000001.SZ", "20260729", 1.25, 1234.5]],
                },
            },
        )

    rows = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_daily_basic_metrics(date(2026, 7, 29))

    assert rows[0]["total_mv"] == 1234.5


def test_tushare_financial_vip_adapters_request_full_market_periods() -> None:
    requested_apis: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        for api_name in (
            "income_vip",
            "balancesheet_vip",
            "cashflow_vip",
            "fina_indicator_vip",
        ):
            if f'"api_name":"{api_name}"' in payload:
                requested_apis.append(api_name)
                break
        assert '"period":"20260331"' in payload
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": ["ts_code", "ann_date", "end_date"],
                    "items": [["000001.SZ", "20260425", "20260331"]],
                },
            },
        )

    adapter = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    )
    period = date(2026, 3, 31)

    assert len(adapter.fetch_income_period(period)) == 1
    assert len(adapter.fetch_balance_sheet_period(period)) == 1
    assert len(adapter.fetch_cashflow_period(period)) == 1
    assert len(adapter.fetch_financial_indicator_period(period)) == 1
    assert requested_apis == [
        "income_vip",
        "balancesheet_vip",
        "cashflow_vip",
        "fina_indicator_vip",
    ]


def test_tushare_financial_completion_and_bse_mapping_are_bounded() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        requests.append(payload)
        if '"api_name":"bse_mapping"' in payload:
            fields = ["o_code", "n_code", "list_date"]
            items = [["839729.BJ", "920729.BJ", "20200727"]]
        else:
            fields = ["ts_code", "ann_date", "end_date", "n_cashflow_act"]
            items = [["000001.SZ", "20260425", "20260331", 80]]
        return httpx.Response(
            200,
            json={"code": 0, "data": {"fields": fields, "items": items}},
        )

    adapter = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    )

    assert adapter.fetch_bse_code_mapping()[0]["n_code"] == "920729.BJ"
    rows = adapter.fetch_cashflow_period_by_announcement(
        date(2026, 3, 31),
        date(2026, 4, 25),
    )

    assert rows[0]["n_cashflow_act"] == 80
    assert '"period":"20260331"' in requests[1]
    assert '"ann_date":"20260425"' in requests[1]
    assert "ts_code" not in requests[1].split('"params":', 1)[1].split("}", 1)[0]


def test_tushare_sw_industry_history_requests_are_partitioned_by_l1() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        requests.append(payload)
        if '"api_name":"index_classify"' in payload:
            fields = ["index_code", "industry_name", "level", "src"]
            items = [["801010.SI", "农林牧渔", "L1", "SW2021"]]
        else:
            fields = ["l1_code", "l1_name", "ts_code", "in_date", "out_date", "is_new"]
            items = [["801010.SI", "农林牧渔", "000001.SZ", "20211213", None, "Y"]]
        return httpx.Response(
            200,
            json={"code": 0, "data": {"fields": fields, "items": items}},
        )

    adapter = TushareAdapter("test-token", transport=httpx.MockTransport(handler))
    assert len(adapter.fetch_sw_industry_classification()) == 1
    assert len(adapter.fetch_sw_industry_members("801010.SI", is_new="Y")) == 1

    assert '"level":"L1"' in requests[0]
    assert '"src":"SW2021"' in requests[0]
    assert '"l1_code":"801010.SI"' in requests[1]
    assert '"is_new":"Y"' in requests[1]


def test_tushare_tradeability_adapters_use_point_in_time_dates() -> None:
    requested_apis: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode("utf-8")
        if '"api_name":"stk_limit"' in payload:
            requested_apis.append("stk_limit")
            fields = ["ts_code", "trade_date", "pre_close", "up_limit", "down_limit"]
            items = [["000001.SZ", "20240530", 10.0, 11.0, 9.0]]
        else:
            requested_apis.append("stock_st")
            fields = ["ts_code", "name", "trade_date", "type", "type_name"]
            items = [["000001.SZ", "ST示例", "20240530", "ST", "风险警示板"]]
        return httpx.Response(
            200,
            json={"code": 0, "data": {"fields": fields, "items": items}},
        )

    adapter = TushareAdapter(
        "test-token",
        transport=httpx.MockTransport(handler),
    )

    assert len(adapter.fetch_price_limits(date(2024, 5, 30))) == 1
    assert len(adapter.fetch_st_statuses(date(2024, 5, 30))) == 1
    assert requested_apis == ["stk_limit", "stock_st"]
    with pytest.raises(DataSourceError):
        adapter.fetch_st_statuses(date(2015, 12, 31))


def test_tushare_st_status_falls_back_to_point_in_time_name_history() -> None:
    adapter = TushareAdapter("test-token")
    adapter._stock_st_available = False
    adapter._name_history = [
        {
            "ts_code": "000001.SZ",
            "name": "*ST示例",
            "start_date": "20240501",
            "end_date": "20240630",
            "ann_date": "20240430",
            "change_reason": "ST",
        },
        {
            "ts_code": "000002.SZ",
            "name": "ST未来",
            "start_date": "20240501",
            "end_date": None,
            "ann_date": "20240601",
            "change_reason": "ST",
        },
        {
            "ts_code": "000003.SZ",
            "name": "正常名称",
            "start_date": "20240501",
            "end_date": None,
            "ann_date": "20240430",
            "change_reason": "改名",
        },
    ]

    rows = adapter.fetch_st_statuses(date(2024, 5, 30))

    assert [row["ts_code"] for row in rows] == ["000001.SZ"]
    assert rows[0]["trade_date"] == "20240530"
    assert rows[0]["type_name"] == "namechange_derived_risk_warning"
