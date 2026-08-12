from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .data_sources.base import DataSourceError
from .data_sources.tushare import TushareAdapter
from .schemas import SecurityChipDistributionPoint, SecurityChipDistributionState

FOUR_DECIMALS = Decimal("0.0001")
ZERO = Decimal("0")


class SecurityChipError(RuntimeError):
    """Raised when governed supplier chip evidence cannot be produced."""


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (ValueError, TypeError):
        return None


def _date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value), "%Y%m%d").date()
    except (TypeError, ValueError):
        return None


def unavailable_chip_state(
    ts_code: str,
    requested_cutoff: date,
    reason: str,
) -> SecurityChipDistributionState:
    return SecurityChipDistributionState(
        status="unavailable",
        ts_code=ts_code,
        requested_cutoff=requested_cutoff,
        unavailable_reason=reason,
        evidence_boundary=(
            "筹码分布仅接受Tushare在研究截止日发布的三角分布模型结果；"
            "它不是交易所账户级真实持仓，缺失时不使用成交量自行反推。"
        ),
    )


def build_security_chip_state(
    ts_code: str,
    requested_cutoff: date,
    performance_rows: list[dict[str, Any]],
    distribution_rows: list[dict[str, Any]],
) -> SecurityChipDistributionState:
    performance = next(
        (row for row in performance_rows if _date(row.get("trade_date")) == requested_cutoff),
        None,
    )
    filtered_distribution = [
        row for row in distribution_rows if _date(row.get("trade_date")) == requested_cutoff
    ]
    if performance is None or not filtered_distribution:
        return unavailable_chip_state(ts_code, requested_cutoff, "供应商尚无该截止日筹码模型数据")

    points: list[SecurityChipDistributionPoint] = []
    for row in filtered_distribution:
        price = _decimal(row.get("price"))
        percent = _decimal(row.get("percent"))
        if price is None or percent is None or price <= ZERO or percent < ZERO:
            continue
        points.append(
            SecurityChipDistributionPoint(
                price=price.quantize(FOUR_DECIMALS, rounding=ROUND_HALF_UP),
                percent=percent.quantize(FOUR_DECIMALS, rounding=ROUND_HALF_UP),
            )
        )
    points.sort(key=lambda point: point.price, reverse=True)
    if not points:
        return unavailable_chip_state(ts_code, requested_cutoff, "供应商筹码价格分布未通过字段门禁")

    fields = {
        "historical_low": _decimal(performance.get("his_low")),
        "historical_high": _decimal(performance.get("his_high")),
        "cost_5pct": _decimal(performance.get("cost_5pct")),
        "cost_15pct": _decimal(performance.get("cost_15pct")),
        "cost_50pct": _decimal(performance.get("cost_50pct")),
        "cost_85pct": _decimal(performance.get("cost_85pct")),
        "cost_95pct": _decimal(performance.get("cost_95pct")),
        "weighted_average": _decimal(performance.get("weight_avg")),
        "winner_rate": _decimal(performance.get("winner_rate")),
    }
    if fields["weighted_average"] is None or fields["winner_rate"] is None:
        return unavailable_chip_state(ts_code, requested_cutoff, "供应商筹码摘要关键字段不完整")
    return SecurityChipDistributionState(
        status="ready",
        ts_code=ts_code,
        requested_cutoff=requested_cutoff,
        trade_date=requested_cutoff,
        distribution=points,
        evidence_boundary=(
            "Tushare使用价格、成交与历史换手衰减的三角分布模型估算筹码；"
            "该结果不是账户级真实持仓，不单独形成评级或买卖信号。"
        ),
        historical_low=fields["historical_low"],
        historical_high=fields["historical_high"],
        cost_5pct=fields["cost_5pct"],
        cost_15pct=fields["cost_15pct"],
        cost_50pct=fields["cost_50pct"],
        cost_85pct=fields["cost_85pct"],
        cost_95pct=fields["cost_95pct"],
        weighted_average=fields["weighted_average"],
        winner_rate=fields["winner_rate"],
    )


def fetch_security_chip_state(
    store: EncryptedBootstrapStore,
    ts_code: str,
    requested_cutoff: date,
) -> SecurityChipDistributionState:
    try:
        config = store.raw_data_sources()
    except ConfigStoreError as exc:
        raise SecurityChipError(str(exc)) from exc
    if config is None or not config.get("tushare_token"):
        return unavailable_chip_state(ts_code, requested_cutoff, "Tushare Token尚未配置")
    adapter = TushareAdapter(str(config["tushare_token"]))
    try:
        performance = adapter.fetch_chip_performance(ts_code, requested_cutoff)
        distribution = adapter.fetch_chip_distribution(ts_code, requested_cutoff)
    except DataSourceError as exc:
        return unavailable_chip_state(ts_code, requested_cutoff, str(exc))
    return build_security_chip_state(
        ts_code,
        requested_cutoff,
        performance,
        distribution,
    )
