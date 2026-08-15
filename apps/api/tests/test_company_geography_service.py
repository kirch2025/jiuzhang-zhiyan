from datetime import date
from decimal import Decimal

from app.company_geography_service import build_company_geography


def test_company_geography_normalizes_regions_and_preserves_security_codes() -> None:
    observed_on = date(2026, 8, 12)
    rows = [
        {
            "province": "广东",
            "city": "深圳",
            "observed_on": observed_on,
            "source": "tushare",
            "company_count": 2,
            "security_codes": ["000001.SZ", "000002.SZ"],
        },
        {
            "province": "广东省",
            "city": "广州",
            "observed_on": observed_on,
            "source": "tushare",
            "company_count": 1,
            "security_codes": ["000003.SZ"],
        },
        {
            "province": "北京",
            "city": "北京",
            "observed_on": observed_on,
            "source": "tushare",
            "company_count": 1,
            "security_codes": ["600001.SH"],
        },
        {
            "province": "香港",
            "city": "香港",
            "observed_on": observed_on,
            "source": "tushare",
            "company_count": 1,
            "security_codes": ["600002.SH"],
        },
        {
            "province": "境外",
            "city": "境外",
            "observed_on": observed_on,
            "source": "tushare",
            "company_count": 1,
            "security_codes": ["600003.SH"],
        },
        {
            "province": None,
            "city": None,
            "observed_on": None,
            "source": None,
            "company_count": 1,
            "security_codes": ["600004.SH"],
        },
    ]

    result = build_company_geography(rows)

    assert result.universe_count == 7
    assert result.classified_count == 6
    assert result.mapped_count == 5
    assert result.unclassified_count == 1
    assert result.coverage_ratio == Decimal("0.8571")
    assert result.mapped_coverage_ratio == Decimal("0.7143")
    assert result.observed_on == observed_on
    assert result.oldest_observed_on == observed_on
    assert result.sources == ["tushare"]
    assert len(result.regions) == 34
    assert result.other_locations[0].name == "境外"
    assert result.other_locations[0].company_count == 1

    guangdong = next(item for item in result.regions if item.name == "广东")
    assert guangdong.company_count == 3
    assert guangdong.city_count == 2
    assert guangdong.cities[0].name == "深圳"
    assert guangdong.cities[0].security_codes == ["000001.SZ", "000002.SZ"]


def test_company_geography_emits_zero_value_regions_for_stable_map_contract() -> None:
    result = build_company_geography(
        [
            {
                "province": "浙江",
                "city": "杭州",
                "observed_on": date(2026, 8, 12),
                "source": "tushare",
                "company_count": 1,
                "security_codes": ["000001.SZ"],
            }
        ]
    )

    taiwan = next(item for item in result.regions if item.name == "台湾")
    assert taiwan.code == "710000"
    assert taiwan.company_count == 0
    assert taiwan.cities == []
