from collections import defaultdict
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from threading import Lock
from time import monotonic
from typing import Any

from .schemas import (
    CompanyGeographyCityItem,
    CompanyGeographyOtherLocationItem,
    CompanyGeographyRegionItem,
    CompanyGeographyState,
)


class CompanyGeographyError(RuntimeError):
    pass


REGION_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    ("110000", "北京", "北京市"),
    ("120000", "天津", "天津市"),
    ("130000", "河北", "河北省"),
    ("140000", "山西", "山西省"),
    ("150000", "内蒙古", "内蒙古自治区"),
    ("210000", "辽宁", "辽宁省"),
    ("220000", "吉林", "吉林省"),
    ("230000", "黑龙江", "黑龙江省"),
    ("310000", "上海", "上海市"),
    ("320000", "江苏", "江苏省"),
    ("330000", "浙江", "浙江省"),
    ("340000", "安徽", "安徽省"),
    ("350000", "福建", "福建省"),
    ("360000", "江西", "江西省"),
    ("370000", "山东", "山东省"),
    ("410000", "河南", "河南省"),
    ("420000", "湖北", "湖北省"),
    ("430000", "湖南", "湖南省"),
    ("440000", "广东", "广东省"),
    ("450000", "广西", "广西壮族自治区"),
    ("460000", "海南", "海南省"),
    ("500000", "重庆", "重庆市"),
    ("510000", "四川", "四川省"),
    ("520000", "贵州", "贵州省"),
    ("530000", "云南", "云南省"),
    ("540000", "西藏", "西藏自治区"),
    ("610000", "陕西", "陕西省"),
    ("620000", "甘肃", "甘肃省"),
    ("630000", "青海", "青海省"),
    ("640000", "宁夏", "宁夏回族自治区"),
    ("650000", "新疆", "新疆维吾尔自治区"),
    ("710000", "台湾", "台湾省"),
    ("810000", "香港", "香港特别行政区"),
    ("820000", "澳门", "澳门特别行政区"),
)

REGION_BY_NAME = {name: (code, full_name) for code, name, full_name in REGION_DEFINITIONS}
REGION_ALIASES = {
    alias: name
    for _, name, full_name in REGION_DEFINITIONS
    for alias in (name, full_name)
}


class CompanyGeographyService:
    def __init__(self, *, cache_ttl_seconds: float = 300.0) -> None:
        self._cache_ttl_seconds = cache_ttl_seconds
        self._cache_deadline = 0.0
        self._cached: CompanyGeographyState | None = None
        self._lock = Lock()

    def snapshot(
        self,
        row_loader: Callable[[], list[dict[str, Any]]],
    ) -> CompanyGeographyState:
        with self._lock:
            if self._cached is not None and monotonic() < self._cache_deadline:
                return self._cached
            result = build_company_geography(row_loader())
            self._cached = result
            self._cache_deadline = monotonic() + self._cache_ttl_seconds
            return result


def _ratio(numerator: int, denominator: int) -> Decimal:
    if denominator <= 0:
        return Decimal("0")
    return (Decimal(numerator) / Decimal(denominator)).quantize(Decimal("0.0001"))


def _text(value: Any) -> str:
    return str(value or "").strip()


def build_company_geography(rows: list[dict[str, Any]]) -> CompanyGeographyState:
    if not rows:
        raise CompanyGeographyError("尚无可用于地域分布的上市公司资料")

    universe_count = 0
    classified_count = 0
    mapped_count = 0
    unclassified_count = 0
    sources: set[str] = set()
    observed_dates: list[date] = []
    other_locations: dict[str, int] = defaultdict(int)
    region_cities: dict[str, dict[str, dict[str, Any]]] = {
        name: defaultdict(lambda: {"company_count": 0, "security_codes": set()})
        for _, name, _ in REGION_DEFINITIONS
    }

    for row in rows:
        company_count = max(0, int(row.get("company_count") or 0))
        universe_count += company_count
        source = _text(row.get("source"))
        if source:
            sources.add(source)
        observed_on = row.get("observed_on")
        if isinstance(observed_on, date):
            observed_dates.append(observed_on)

        province = _text(row.get("province"))
        if not province:
            unclassified_count += company_count
            continue
        classified_count += company_count

        normalized_region = REGION_ALIASES.get(province)
        if normalized_region is None:
            other_locations[province] += company_count
            continue

        mapped_count += company_count
        city = _text(row.get("city")) or "城市未分类"
        city_bucket = region_cities[normalized_region][city]
        city_bucket["company_count"] += company_count
        city_bucket["security_codes"].update(
            str(code).strip()
            for code in (row.get("security_codes") or [])
            if str(code).strip()
        )

    if universe_count <= 0:
        raise CompanyGeographyError("当前上市公司地域分布为空")

    regions: list[CompanyGeographyRegionItem] = []
    mapped_city_count = 0
    for code, name, full_name in REGION_DEFINITIONS:
        cities = [
            CompanyGeographyCityItem(
                name=city_name,
                company_count=int(bucket["company_count"]),
                security_codes=sorted(bucket["security_codes"]),
            )
            for city_name, bucket in region_cities[name].items()
        ]
        cities.sort(key=lambda item: (-item.company_count, item.name))
        mapped_city_count += sum(item.name != "城市未分类" for item in cities)
        regions.append(
            CompanyGeographyRegionItem(
                code=code,
                name=name,
                full_name=full_name,
                company_count=sum(item.company_count for item in cities),
                city_count=sum(item.name != "城市未分类" for item in cities),
                cities=cities,
            )
        )

    regions.sort(key=lambda item: (-item.company_count, item.code))
    other_items = [
        CompanyGeographyOtherLocationItem(name=name, company_count=count)
        for name, count in other_locations.items()
    ]
    other_items.sort(key=lambda item: (-item.company_count, item.name))

    return CompanyGeographyState(
        observed_on=max(observed_dates) if observed_dates else None,
        oldest_observed_on=min(observed_dates) if observed_dates else None,
        universe_count=universe_count,
        classified_count=classified_count,
        mapped_count=mapped_count,
        unclassified_count=unclassified_count,
        coverage_ratio=_ratio(classified_count, universe_count),
        mapped_coverage_ratio=_ratio(mapped_count, universe_count),
        region_count=sum(item.company_count > 0 for item in regions),
        city_count=mapped_city_count,
        sources=sorted(sources),
        regions=regions,
        other_locations=other_items,
    )
