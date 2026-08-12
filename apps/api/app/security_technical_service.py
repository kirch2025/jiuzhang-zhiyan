from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any, Literal

from .schemas import (
    SecurityBollingerHistoryPoint,
    SecurityTechnicalIndicatorPoint,
    SecurityTechnicalPositionState,
    SecurityTechnicalResonanceItem,
    SecurityTechnicalResonanceState,
)

WINDOW = 20
MULTIPLIER = Decimal("2")
PERCENTILE_WINDOW = 252
MINIMUM_BANDWIDTH_HISTORY = 120
SPARKLINE_LENGTH = 120
FOUR_DECIMALS = Decimal("0.0001")
TEN_DECIMALS = Decimal("0.0000000001")
ZERO = Decimal("0")
ONE = Decimal("1")
FIFTY = Decimal("50")
HUNDRED = Decimal("100")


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


def _rolling_mean(values: list[Decimal], window: int) -> list[Decimal | None]:
    result: list[Decimal | None] = []
    running = ZERO
    for index, value in enumerate(values):
        running += value
        if index >= window:
            running -= values[index - window]
        result.append(running / Decimal(window) if index >= window - 1 else None)
    return result


def _ema(values: list[Decimal], period: int) -> list[Decimal]:
    alpha = Decimal("2") / Decimal(period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (ONE - alpha) * result[-1])
    return result


def _macd(values: list[Decimal]) -> tuple[list[Decimal], list[Decimal], list[Decimal]]:
    ema12 = _ema(values, 12)
    ema26 = _ema(values, 26)
    dif = [short - long for short, long in zip(ema12, ema26, strict=True)]
    dea = _ema(dif, 9)
    histogram = [(left - signal) * Decimal("2") for left, signal in zip(dif, dea, strict=True)]
    return dif, dea, histogram


def _kdj(
    highs: list[Decimal],
    lows: list[Decimal],
    closes: list[Decimal],
) -> tuple[list[Decimal | None], list[Decimal | None], list[Decimal | None]]:
    k_values: list[Decimal | None] = []
    d_values: list[Decimal | None] = []
    j_values: list[Decimal | None] = []
    previous_k = FIFTY
    previous_d = FIFTY
    for index, close in enumerate(closes):
        if index < 8:
            k_values.append(None)
            d_values.append(None)
            j_values.append(None)
            continue
        highest = max(highs[index - 8 : index + 1])
        lowest = min(lows[index - 8 : index + 1])
        rsv = FIFTY if highest == lowest else (close - lowest) / (highest - lowest) * HUNDRED
        current_k = previous_k * Decimal("2") / Decimal("3") + rsv / Decimal("3")
        current_d = previous_d * Decimal("2") / Decimal("3") + current_k / Decimal("3")
        current_j = current_k * Decimal("3") - current_d * Decimal("2")
        k_values.append(current_k)
        d_values.append(current_d)
        j_values.append(current_j)
        previous_k = current_k
        previous_d = current_d
    return k_values, d_values, j_values


def _rsi_wilder(values: list[Decimal], period: int = 14) -> list[Decimal | None]:
    result: list[Decimal | None] = [None] * len(values)
    if len(values) <= period:
        return result
    changes = [values[index] - values[index - 1] for index in range(1, len(values))]
    average_gain = sum((max(change, ZERO) for change in changes[:period]), ZERO) / Decimal(period)
    average_loss = sum((max(-change, ZERO) for change in changes[:period]), ZERO) / Decimal(period)

    def rsi(gain: Decimal, loss: Decimal) -> Decimal:
        if loss == ZERO:
            return HUNDRED if gain > ZERO else FIFTY
        relative_strength = gain / loss
        return HUNDRED - HUNDRED / (ONE + relative_strength)

    result[period] = rsi(average_gain, average_loss)
    for value_index in range(period + 1, len(values)):
        change = changes[value_index - 1]
        average_gain = (average_gain * Decimal(period - 1) + max(change, ZERO)) / Decimal(period)
        average_loss = (average_loss * Decimal(period - 1) + max(-change, ZERO)) / Decimal(period)
        result[value_index] = rsi(average_gain, average_loss)
    return result


def _display(value: Decimal | None, digits: str = "0.01") -> str:
    return "—" if value is None else str(value.quantize(Decimal(digits), rounding=ROUND_HALF_UP))


def _build_resonance(
    points: list[SecurityTechnicalIndicatorPoint],
    bandwidth_change_rate: Decimal | None,
) -> SecurityTechnicalResonanceState:
    if len(points) < 60:
        return SecurityTechnicalResonanceState(
            status="insufficient",
            direction="unknown",
            label="证据不足",
            methodology="按趋势、动量、短期位置、波动状态和量价五组独立证据归纳。",
            evidence_boundary="共振状态不等于买卖评级；缺失数据不补值，也不采用简单指标投票。",
        )
    latest = points[-1]
    previous_5 = points[-6]
    items: list[SecurityTechnicalResonanceItem] = []

    trend_direction: Literal["bullish", "bearish", "neutral", "unknown"] = "neutral"
    if (
        latest.ma20 is not None
        and latest.ma60 is not None
        and previous_5.ma20 is not None
        and latest.close > latest.ma20 > latest.ma60
        and latest.ma20 > previous_5.ma20
    ):
        trend_direction = "bullish"
    elif (
        latest.ma20 is not None
        and latest.ma60 is not None
        and previous_5.ma20 is not None
        and latest.close < latest.ma20 < latest.ma60
        and latest.ma20 < previous_5.ma20
    ):
        trend_direction = "bearish"
    items.append(
        SecurityTechnicalResonanceItem(
            code="trend",
            label="趋势结构",
            direction=trend_direction,
            state={"bullish": "多头排列", "bearish": "空头排列"}.get(trend_direction, "结构未统一"),
            evidence=(
                f"收盘{_display(latest.close)}，MA20 {_display(latest.ma20)}，"
                f"MA60 {_display(latest.ma60)}。"
            ),
        )
    )

    momentum_direction: Literal["bullish", "bearish", "neutral", "unknown"] = "neutral"
    if latest.macd_dif is not None and latest.macd_dea is not None:
        if latest.macd_dif > latest.macd_dea and (latest.macd_histogram or ZERO) > ZERO:
            momentum_direction = "bullish"
        elif latest.macd_dif < latest.macd_dea and (latest.macd_histogram or ZERO) < ZERO:
            momentum_direction = "bearish"
    items.append(
        SecurityTechnicalResonanceItem(
            code="momentum",
            label="动量变化",
            direction=momentum_direction,
            state={"bullish": "动量偏强", "bearish": "动量偏弱"}.get(
                momentum_direction, "动量接近中性"
            ),
            evidence=(
                f"MACD DIF {_display(latest.macd_dif, '0.0001')}，"
                f"DEA {_display(latest.macd_dea, '0.0001')}，"
                f"柱值 {_display(latest.macd_histogram, '0.0001')}。"
            ),
        )
    )

    short_direction: Literal["bullish", "bearish", "neutral", "unknown"] = "neutral"
    if latest.rsi14 is not None and latest.kdj_k is not None and latest.kdj_d is not None:
        if latest.rsi14 > FIFTY and latest.kdj_k > latest.kdj_d:
            short_direction = "bullish"
        elif latest.rsi14 < FIFTY and latest.kdj_k < latest.kdj_d:
            short_direction = "bearish"
    items.append(
        SecurityTechnicalResonanceItem(
            code="short_position",
            label="短期位置",
            direction=short_direction,
            state={"bullish": "短期位置偏强", "bearish": "短期位置偏弱"}.get(
                short_direction, "短期指标分歧"
            ),
            evidence=(
                f"RSI14 {_display(latest.rsi14)}，K {_display(latest.kdj_k)}，"
                f"D {_display(latest.kdj_d)}；高低位只描述位置，不代表反转。"
            ),
        )
    )

    volatility_direction: Literal["bullish", "bearish", "neutral", "unknown"] = "neutral"
    bandwidth_change_percent = (
        bandwidth_change_rate * HUNDRED if bandwidth_change_rate is not None else None
    )
    if (
        latest.boll_middle is not None
        and bandwidth_change_rate is not None
        and bandwidth_change_rate > ZERO
    ):
        volatility_direction = "bullish" if latest.close > latest.boll_middle else "bearish"
    items.append(
        SecurityTechnicalResonanceItem(
            code="volatility",
            label="波动状态",
            direction=volatility_direction,
            state={"bullish": "中轨上方扩张", "bearish": "中轨下方扩张"}.get(
                volatility_direction, "通道未形成方向共振"
            ),
            evidence=(
                f"BOLL中轨 {_display(latest.boll_middle)}，带宽5日变化 "
                f"{_display(bandwidth_change_percent)}%。"
            ),
        )
    )

    recent_return = latest.close / previous_5.close - ONE if previous_5.close > ZERO else ZERO
    recent_amounts = [point.amount for point in points[-20:] if point.amount > ZERO]
    amount_average = _mean(recent_amounts) if recent_amounts else None
    amount_ratio = (
        latest.amount / amount_average if amount_average and amount_average > ZERO else None
    )
    volume_direction: Literal["bullish", "bearish", "neutral", "unknown"] = "neutral"
    if amount_ratio is not None and amount_ratio >= ONE:
        if recent_return > ZERO:
            volume_direction = "bullish"
        elif recent_return < ZERO:
            volume_direction = "bearish"
    items.append(
        SecurityTechnicalResonanceItem(
            code="volume_price",
            label="量价关系",
            direction=volume_direction,
            state={"bullish": "放量上涨", "bearish": "放量下跌"}.get(
                volume_direction, "量价未形成确认"
            ),
            evidence=(
                f"5日价格变化 {_display(recent_return * HUNDRED)}%，"
                f"当日成交额/20日均值 {_display(amount_ratio)}倍；"
                "筹码另按供应商模型展示。"
            ),
        )
    )

    bullish_count = sum(item.direction == "bullish" for item in items)
    bearish_count = sum(item.direction == "bearish" for item in items)
    neutral_count = len(items) - bullish_count - bearish_count
    status: Literal["aligned", "conflicted", "neutral", "insufficient"]
    direction: Literal["bullish", "bearish", "mixed", "neutral", "unknown"]
    if bullish_count >= 4:
        status, direction, label = "aligned", "bullish", "多维偏强共振"
    elif bearish_count >= 4:
        status, direction, label = "aligned", "bearish", "多维偏弱共振"
    elif bullish_count >= 2 and bearish_count >= 2:
        status, direction, label = "conflicted", "mixed", "证据明显冲突"
    else:
        status, direction, label = "neutral", "neutral", "方向尚未统一"
    return SecurityTechnicalResonanceState(
        status=status,
        direction=direction,
        label=label,
        bullish_count=bullish_count,
        bearish_count=bearish_count,
        neutral_count=neutral_count,
        items=items,
        methodology="趋势、动量、短期位置、波动和量价按组归纳，相关指标不重复计票。",
        evidence_boundary="共振只描述截止日技术证据的一致性，不构成收益预测、量化评级或自动交易指令。",
    )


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
    anchor_factor = _decimal(ordered[-1].get("adj_factor") or ONE)
    if anchor_factor <= ZERO:
        return _unavailable(
            ts_code,
            requested_cutoff,
            ordered,
            "查询锚定日复权因子无效",
        )
    qfq_closes = [_decimal(row["hfq_close"]) / anchor_factor for row in ordered]
    qfq_opens = [
        _decimal(row.get("hfq_open") or row["hfq_close"]) / anchor_factor for row in ordered
    ]
    qfq_highs = [
        _decimal(row.get("hfq_high") or row["hfq_close"]) / anchor_factor for row in ordered
    ]
    qfq_lows = [_decimal(row.get("hfq_low") or row["hfq_close"]) / anchor_factor for row in ordered]
    amounts = [_decimal(row.get("amount") or ZERO) for row in ordered]
    moving_averages = {window: _rolling_mean(qfq_closes, window) for window in (5, 10, 20, 60)}
    macd_dif, macd_dea, macd_histogram = _macd(qfq_closes)
    kdj_k, kdj_d, kdj_j = _kdj(qfq_highs, qfq_lows, qfq_closes)
    rsi14 = _rsi_wilder(qfq_closes)
    indicator_points: list[SecurityTechnicalIndicatorPoint] = []
    for index, row in enumerate(ordered):
        boll_upper: Decimal | None = None
        boll_middle: Decimal | None = None
        boll_lower: Decimal | None = None
        if index >= WINDOW - 1:
            window_values = qfq_closes[index - WINDOW + 1 : index + 1]
            boll_middle = _mean(window_values)
            deviation = _sample_stddev(window_values)
            boll_upper = boll_middle + MULTIPLIER * deviation
            boll_lower = boll_middle - MULTIPLIER * deviation

        def quantized(value: Decimal | None) -> Decimal | None:
            return (
                value.quantize(TEN_DECIMALS, rounding=ROUND_HALF_UP) if value is not None else None
            )

        indicator_points.append(
            SecurityTechnicalIndicatorPoint(
                trade_date=row["trade_date"],
                open=quantized(qfq_opens[index]) or ZERO,
                high=quantized(qfq_highs[index]) or ZERO,
                low=quantized(qfq_lows[index]) or ZERO,
                close=quantized(qfq_closes[index]) or ZERO,
                amount=amounts[index].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                ma5=quantized(moving_averages[5][index]),
                ma10=quantized(moving_averages[10][index]),
                ma20=quantized(moving_averages[20][index]),
                ma60=quantized(moving_averages[60][index]),
                boll_upper=quantized(boll_upper),
                boll_middle=quantized(boll_middle),
                boll_lower=quantized(boll_lower),
                macd_dif=quantized(macd_dif[index]),
                macd_dea=quantized(macd_dea[index]),
                macd_histogram=quantized(macd_histogram[index]),
                kdj_k=quantized(kdj_k[index]),
                kdj_d=quantized(kdj_d[index]),
                kdj_j=quantized(kdj_j[index]),
                rsi14=quantized(rsi14[index]),
            )
        )
    resonance = _build_resonance(indicator_points, bandwidth_change_rate)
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
        indicator_series=indicator_points,
        resonance=resonance,
        evidence_boundary=(
            "指标统一基于截止日锚定的前复权开高低收、权威成交额及此前历史数据；"
            "MA、BOLL、MACD、KDJ和RSI只描述趋势、动量、位置与波动状态，"
            "不代表估值、未来收益或交易信号。"
        ),
    )
