from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from .schemas import SecurityBollingerHistoryPoint, SecurityTechnicalPositionState

WINDOW = 20
MULTIPLIER = Decimal("2")
PERCENTILE_WINDOW = 252
MINIMUM_BANDWIDTH_HISTORY = 120
SPARKLINE_LENGTH = 120
FOUR_DECIMALS = Decimal("0.0001")
TEN_DECIMALS = Decimal("0.0000000001")
ZERO = Decimal("0")
ONE = Decimal("1")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, ZERO) / Decimal(len(values))


def _sample_stddev(values: list[Decimal]) -> Decimal:
    average = _mean(values)
    variance = sum(((value - average) ** 2 for value in values), ZERO) / Decimal(len(values) - 1)
    with localcontext() as context:
        context.prec = 34
        return variance.sqrt()


def _percentile_rank(current: Decimal, values: list[Decimal]) -> Decimal:
    if not values:
        return ZERO
    rank = sum(1 for value in values if value <= current)
    return (Decimal(rank) / Decimal(len(values))).quantize(
        FOUR_DECIMALS,
        rounding=ROUND_HALF_UP,
    )


def _position_state(percent_b: Decimal) -> str:
    if percent_b < ZERO:
        return "跌破下轨·极端弱势"
    if percent_b < Decimal("0.20"):
        return "贴近下轨·弱势区"
    if percent_b < Decimal("0.40"):
        return "中轨下方·偏弱"
    if percent_b <= Decimal("0.60"):
        return "中轨附近·平衡区"
    if percent_b <= Decimal("0.80"):
        return "中轨上方·偏强"
    if percent_b <= ONE:
        return "贴近上轨·强势区"
    return "突破上轨·极端强势"


def _bandwidth_state(
    percentile: Decimal,
    change: Decimal | None,
    change_percentile: Decimal | None,
) -> str:
    if percentile <= Decimal("0.10"):
        return "极低波动·压缩观察"
    if (
        change is not None
        and change > ZERO
        and change_percentile is not None
        and change_percentile >= Decimal("0.80")
    ):
        return "开口加速"
    if percentile <= Decimal("0.25"):
        return "低波动压缩"
    if percentile >= Decimal("0.75"):
        return "波动扩张"
    return "常态波动"


def _unavailable(
    ts_code: str,
    requested_cutoff: date,
    rows: list[dict[str, Any]],
    reason: str,
) -> SecurityTechnicalPositionState:
    latest = rows[-1] if rows else None
    return SecurityTechnicalPositionState(
        status="unavailable",
        ts_code=ts_code,
        trade_date=latest["trade_date"] if latest else None,
        requested_cutoff=requested_cutoff,
        inputs_aligned=bool(latest and latest["trade_date"] == requested_cutoff),
        history_count=0,
        price_source=str(latest["price_source"]) if latest else None,
        factor_version=str(latest["factor_version"]) if latest else None,
        position_state="不可用",
        bandwidth_state="不可用",
        observed_tradeable=(bool(latest["observed_tradeable"]) if latest else None),
        liquidity_20=(
            _decimal(latest["liquidity_20"])
            if latest and latest.get("liquidity_20") is not None
            else None
        ),
        liquidity_evidence_ready=False,
        squeeze_highlight_eligible=False,
        history=[],
        unavailable_reason=reason,
        evidence_boundary=("布林带只描述复权价格位置与历史波动状态；缺失或错位输入不进行推算。"),
    )


def build_security_technical_position(
    ts_code: str,
    requested_cutoff: date,
    rows: list[dict[str, Any]],
) -> SecurityTechnicalPositionState:
    ordered = sorted(rows, key=lambda row: row["trade_date"])
    if not ordered:
        return _unavailable(ts_code, requested_cutoff, ordered, "缺少有效复权因子快照")
    if ordered[-1]["trade_date"] != requested_cutoff:
        return _unavailable(
            ts_code,
            requested_cutoff,
            ordered,
            "复权因子截止日与研究档案截止日未对齐",
        )
    if len(ordered) < WINDOW:
        return _unavailable(ts_code, requested_cutoff, ordered, "有效历史不足20个观测")

    band_rows: list[dict[str, Any]] = []
    for index in range(WINDOW - 1, len(ordered)):
        window = [_decimal(item["hfq_close"]) for item in ordered[index - WINDOW + 1 : index + 1]]
        middle = _mean(window)
        if middle <= ZERO:
            continue
        deviation = _sample_stddev(window)
        upper = middle + MULTIPLIER * deviation
        lower = middle - MULTIPLIER * deviation
        spread = upper - lower
        bandwidth = spread / middle
        band_rows.append(
            {
                "trade_date": ordered[index]["trade_date"],
                "adjusted_close": window[-1],
                "upper": upper,
                "middle": middle,
                "lower": lower,
                "spread": spread,
                "bandwidth": bandwidth,
                "source_row": ordered[index],
            }
        )

    percentile_rows = band_rows[-PERCENTILE_WINDOW:]
    if len(percentile_rows) < MINIMUM_BANDWIDTH_HISTORY:
        return _unavailable(
            ts_code,
            requested_cutoff,
            ordered,
            "有效带宽历史不足120个观测",
        )
    current = percentile_rows[-1]
    if current["spread"] == ZERO:
        return _unavailable(
            ts_code,
            requested_cutoff,
            ordered,
            "上下轨重合，%B不可计算",
        )

    bandwidth_values = [row["bandwidth"] for row in percentile_rows]
    bandwidth_percentile = _percentile_rank(current["bandwidth"], bandwidth_values)
    change_rows: list[Decimal] = []
    for index in range(5, len(percentile_rows)):
        change_rows.append(
            percentile_rows[index]["bandwidth"] - percentile_rows[index - 5]["bandwidth"]
        )
    bandwidth_change = (
        current["bandwidth"] - percentile_rows[-6]["bandwidth"]
        if len(percentile_rows) >= 6
        else None
    )
    bandwidth_change_rate = (
        current["bandwidth"] / percentile_rows[-6]["bandwidth"] - ONE
        if len(percentile_rows) >= 6 and percentile_rows[-6]["bandwidth"] > ZERO
        else None
    )
    change_percentile = (
        _percentile_rank(bandwidth_change, change_rows)
        if bandwidth_change is not None and change_rows
        else None
    )
    percent_b = (current["adjusted_close"] - current["lower"]) / current["spread"]
    latest = current["source_row"]
    liquidity = _decimal(latest["liquidity_20"]) if latest.get("liquidity_20") is not None else None
    liquidity_ready = bool(
        latest["observed_tradeable"]
        and latest["has_positive_volume"]
        and not latest["is_suspended"]
        and liquidity is not None
        and liquidity > ZERO
    )
    bandwidth_state = _bandwidth_state(
        bandwidth_percentile,
        bandwidth_change,
        change_percentile,
    )
    return SecurityTechnicalPositionState(
        status="ready",
        ts_code=ts_code,
        trade_date=current["trade_date"],
        requested_cutoff=requested_cutoff,
        inputs_aligned=True,
        history_count=len(percentile_rows),
        price_source=str(latest["price_source"]),
        factor_version=str(latest["factor_version"]),
        adjusted_close=current["adjusted_close"].quantize(
            TEN_DECIMALS,
            rounding=ROUND_HALF_UP,
        ),
        upper_band=current["upper"].quantize(TEN_DECIMALS, rounding=ROUND_HALF_UP),
        middle_band=current["middle"].quantize(
            TEN_DECIMALS,
            rounding=ROUND_HALF_UP,
        ),
        lower_band=current["lower"].quantize(TEN_DECIMALS, rounding=ROUND_HALF_UP),
        percent_b=percent_b.quantize(FOUR_DECIMALS, rounding=ROUND_HALF_UP),
        position_state=_position_state(percent_b),
        bandwidth=current["bandwidth"].quantize(
            FOUR_DECIMALS,
            rounding=ROUND_HALF_UP,
        ),
        bandwidth_percentile_252=bandwidth_percentile,
        bandwidth_change_5d=(
            bandwidth_change.quantize(FOUR_DECIMALS, rounding=ROUND_HALF_UP)
            if bandwidth_change is not None
            else None
        ),
        bandwidth_change_rate_5d=(
            bandwidth_change_rate.quantize(FOUR_DECIMALS, rounding=ROUND_HALF_UP)
            if bandwidth_change_rate is not None
            else None
        ),
        bandwidth_change_percentile_252=change_percentile,
        bandwidth_state=bandwidth_state,
        observed_tradeable=bool(latest["observed_tradeable"]),
        liquidity_20=liquidity,
        liquidity_evidence_ready=liquidity_ready,
        squeeze_highlight_eligible=(liquidity_ready and bandwidth_percentile <= Decimal("0.10")),
        history=[
            SecurityBollingerHistoryPoint(
                trade_date=row["trade_date"],
                bandwidth=row["bandwidth"].quantize(
                    FOUR_DECIMALS,
                    rounding=ROUND_HALF_UP,
                ),
            )
            for row in percentile_rows[-SPARKLINE_LENGTH:]
        ],
        evidence_boundary=(
            "指标基于截止日及此前复权收盘价，只描述价格在布林通道中的相对位置和"
            "历史波动压缩/扩张状态，不代表估值、反转、突破方向或交易信号。"
        ),
    )
