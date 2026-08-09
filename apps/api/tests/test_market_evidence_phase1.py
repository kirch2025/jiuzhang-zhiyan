import json
from datetime import date
from decimal import Decimal

import httpx

from app.data_quality import (
    normalize_concept_membership,
    normalize_concept_moneyflow,
    normalize_disclosure_schedule,
    normalize_holder_trade_event,
    normalize_index_weight,
    normalize_industry_moneyflow,
    normalize_pledge_snapshot,
    normalize_repurchase_event,
    normalize_security_margin,
    normalize_security_moneyflow,
    normalize_shareholder_number,
    normalize_top_holder,
)
from app.data_sources.tushare import TushareAdapter
from app.migrations import migration_directory
from app.schemas import MarketEvidenceSyncRequest


def test_market_evidence_migration_declares_point_in_time_contracts() -> None:
    migration = (migration_directory() / "0037_market_evidence_phase1.sql").read_text("utf-8")
    for table in (
        "security_moneyflow_daily",
        "security_margin_daily",
        "index_constituent_weight",
        "security_disclosure_schedule",
        "security_share_float_event",
        "security_dragon_tiger_daily",
        "security_dragon_tiger_seat",
    ):
        assert table in migration
    assert "availability_scope" in migration
    assert "announcement_date" in migration


def test_tushare_permission_upgrade_migration_keeps_availability_boundaries() -> None:
    migration = (migration_directory() / "0046_tushare_permission_upgrade.sql").read_text(
        "utf-8"
    )
    for table in (
        "market_industry_moneyflow_daily",
        "market_concept_moneyflow_daily",
        "market_concept_membership",
        "security_pledge_snapshot",
        "security_repurchase_event",
        "security_holder_trade_event",
    ):
        assert table in migration
    assert "observation_snapshot" in migration
    assert "post_close" in migration


def test_shareholder_structure_migration_is_point_in_time_and_auditable() -> None:
    migration = (migration_directory() / "0049_shareholder_structure_factors.sql").read_text(
        "utf-8"
    )
    assert "security_shareholder_number" in migration
    assert "security_top_holder" in migration
    assert "announcement_date" in migration
    assert "availability_scope" in migration
    assert "holder_scope" in migration


def test_moneyflow_converts_tushare_wan_yuan_to_yuan() -> None:
    result = normalize_security_moneyflow(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260731",
            "buy_sm_amount": "1.25",
            "sell_sm_amount": "0.50",
            "net_mf_amount": "0.75",
        }
    )
    assert result.row is not None
    assert result.row["buy_sm_amount"] == Decimal("12500.00")
    assert result.row["net_mf_amount"] == Decimal("7500.00")


def test_margin_and_disclosure_preserve_supplier_availability_fields() -> None:
    margin = normalize_security_margin(
        {
            "ts_code": "000001.SZ",
            "trade_date": "20260731",
            "rzye": "100",
            "rqye": "20",
            "rqyl": "8",
            "rqmcl": "3",
            "rzrqye": "120",
        }
    )
    assert margin.row is not None
    assert margin.row["securities_lending_balance_volume"] == Decimal("8")
    assert margin.row["securities_lending_sell_volume"] == Decimal("3")

    disclosure = normalize_disclosure_schedule(
        {
            "ts_code": "000001.SZ",
            "ann_date": "20260701",
            "end_date": "20260630",
            "pre_date": "20260820",
            "modify_date": "20260822",
        }
    )
    assert disclosure.row is not None
    assert disclosure.row["announcement_date"] == date(2026, 7, 1)
    assert disclosure.row["planned_date"] == date(2026, 8, 22)


def test_index_weight_exposes_constituent_as_security_reference() -> None:
    result = normalize_index_weight(
        {
            "index_code": "000300.SH",
            "con_code": "000001.SZ",
            "trade_date": "20260731",
            "weight": "0.1234",
        }
    )
    assert result.row is not None
    assert result.row["ts_code"] == "000001.SZ"
    assert result.row["weight"] == Decimal("0.1234")


def test_tushare_market_evidence_adapters_request_named_apis() -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read())
        requested.append(payload["api_name"])
        return httpx.Response(
            200,
            json={"code": 0, "data": {"fields": [], "items": []}},
        )

    adapter = TushareAdapter("test-token", transport=httpx.MockTransport(handler))
    target = date(2026, 7, 31)
    adapter.fetch_moneyflow(target)
    adapter.fetch_margin_detail(target)
    adapter.fetch_index_weights("000300.SH", target, target)
    adapter.fetch_disclosure_schedule(target)
    adapter.fetch_share_float(target)
    adapter.fetch_dragon_tiger_daily(target)
    adapter.fetch_dragon_tiger_seats(target)
    adapter.fetch_shareholder_numbers(target)
    adapter.fetch_top_holders(target, floating=False)
    adapter.fetch_top_holders(target, floating=True)

    assert requested == [
        "moneyflow",
        "margin_detail",
        "index_weight",
        "disclosure_date",
        "share_float",
        "top_list",
        "top_inst",
        "stk_holdernumber",
        "top10_holders",
        "top10_floatholders",
    ]


def test_shareholder_adapters_page_busy_announcement_dates_without_truncation() -> None:
    requests: list[tuple[str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read())
        api_name = str(payload["api_name"])
        offset = int(payload["params"].get("offset", 0))
        requests.append((api_name, offset))
        if api_name == "top10_floatholders" and offset == 0:
            fields = [
                "ts_code",
                "ann_date",
                "end_date",
                "holder_name",
                "hold_amount",
                "hold_ratio",
            ]
            item = ["000001.SZ", "20260430", "20251231", "机构", 1, 1]
            return httpx.Response(
                200,
                json={"code": 0, "data": {"fields": fields, "items": [item] * 2000}},
            )
        return httpx.Response(200, json={"code": 0, "data": {"fields": [], "items": []}})

    rows = TushareAdapter("test-token", transport=httpx.MockTransport(handler)).fetch_top_holders(
        date(2026, 4, 30),
        floating=True,
    )

    assert len(rows) == 2000
    assert requests == [("top10_floatholders", 0), ("top10_floatholders", 2000)]


def test_market_evidence_job_is_strictly_bounded() -> None:
    request = MarketEvidenceSyncRequest(max_trade_days=60)
    assert request.max_trade_days == 60
    assert len(request.datasets) == 12
    assert request.max_securities == 100
    assert request.index_codes == ["000300.SH", "000905.SH", "000852.SH", "000688.SH"]


def test_permission_upgrade_moneyflow_and_events_preserve_units_and_dates() -> None:
    industry = normalize_industry_moneyflow(
        {
            "trade_date": "20260731",
            "ts_code": "881273.TI",
            "industry": "白酒",
            "net_amount": "1.25",
            "company_num": 20,
        }
    )
    concept = normalize_concept_moneyflow(
        {
            "trade_date": "20260731",
            "ts_code": "885748.TI",
            "name": "可燃冰",
            "net_amount": "-2",
        }
    )
    pledge = normalize_pledge_snapshot(
        {
            "ts_code": "000001.SZ",
            "end_date": "20260731",
            "pledge_count": 3,
            "unrest_pledge": "1.5",
            "pledge_ratio": "2.1",
        },
        date(2026, 8, 3),
    )
    repurchase = normalize_repurchase_event(
        {
            "ts_code": "000001.SZ",
            "ann_date": "20260731",
            "proc": "实施",
            "amount": "1000000",
        }
    )
    holder = normalize_holder_trade_event(
        {
            "ts_code": "000001.SZ",
            "ann_date": "20260731",
            "holder_name": "示例股东",
            "in_de": "DE",
            "change_vol": "100",
        }
    )

    assert industry.row is not None
    assert industry.row["net_inflow_yuan"] == Decimal("125000000.00")
    assert concept.row is not None
    assert concept.row["net_inflow_yuan"] == Decimal("-200000000")
    assert pledge.row is not None
    assert pledge.row["unrestricted_pledged_shares"] == Decimal("15000.0")
    assert pledge.row["observed_on"] == date(2026, 8, 3)
    assert repurchase.row is not None
    assert repurchase.row["announcement_date"] == date(2026, 7, 31)
    assert holder.row is not None
    assert holder.row["direction"] == "decrease"


def test_shareholder_structure_normalizers_preserve_announcement_boundary() -> None:
    holder_number = normalize_shareholder_number(
        {
            "ts_code": "000001.SZ",
            "ann_date": "20260425",
            "end_date": "20260331",
            "holder_num": "512345",
        }
    )
    top_holder = normalize_top_holder(
        {
            "ts_code": "000001.SZ",
            "ann_date": "20260425",
            "end_date": "20260331",
            "holder_name": "全国社保基金一一七组合",
            "hold_amount": "1000000",
            "hold_ratio": "1.25",
        },
        holder_scope="float",
    )

    assert holder_number.row is not None
    assert holder_number.row["announcement_date"] == date(2026, 4, 25)
    assert holder_number.row["report_period"] == date(2026, 3, 31)
    assert holder_number.row["holder_count"] == 512345
    assert top_holder.row is not None
    assert top_holder.row["holder_scope"] == "float"
    assert top_holder.row["hold_ratio"] == Decimal("1.25")


def test_ths_concept_membership_uses_supplier_constituent_fields() -> None:
    result = normalize_concept_membership(
        {
            "concept_code": "883300.TI",
            "ts_code": "883300.TI",
            "con_code": "000001.SZ",
            "con_name": "平安银行",
            "weight": "1.25",
            "in_date": "20260731",
            "is_new": "Y",
        }
    )

    assert result.row is not None
    assert result.row["concept_code"] == "883300.TI"
    assert result.row["ts_code"] == "000001.SZ"
    assert result.row["member_name"] == "平安银行"


def test_quality_issue_timestamp_null_parameter_has_an_explicit_type() -> None:
    repository = (
        migration_directory().parent / "app" / "data_repository.py"
    ).read_text("utf-8")
    assert "case when %s::text is null" in repository
