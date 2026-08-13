from __future__ import annotations

from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

ZERO = Decimal("0")
HUNDRED = Decimal("100")
TRADING_MINUTES = Decimal("240")
ActivitySession = Literal["preopen", "open", "lunch", "closed"]


def _quantize(value: Decimal | None, pattern: str) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Decimal(pattern), rounding=ROUND_HALF_UP)


def _session_progress(session: ActivitySession, checked_at: datetime) -> Decimal | None:
    if session == "preopen":
        return None
    current = checked_at.timetz().replace(tzinfo=None)
    if current < time(9, 30):
        return None
    if current < time(11, 30):
        elapsed = Decimal((current.hour * 60 + current.minute) - (9 * 60 + 30))
    elif current < time(13, 0):
        elapsed = Decimal("120")
    elif current < time(15, 0):
        elapsed = Decimal("120") + Decimal(
            (current.hour * 60 + current.minute) - (13 * 60)
        )
    else:
        elapsed = TRADING_MINUTES
    return min(Decimal("1"), max(Decimal("1") / TRADING_MINUTES, elapsed / TRADING_MINUTES))


def _percentile(value: Decimal | None, samples: list[Decimal]) -> Decimal | None:
    if value is None or not samples:
        return None
    lower = sum(1 for sample in samples if sample < value)
    equal = sum(1 for sample in samples if sample == value)
    rank = (Decimal(lower) + Decimal(equal) / Decimal("2")) / Decimal(len(samples))
    return _quantize(rank * HUNDRED, "0.1")


def _volume_label(volume_ratio: Decimal | None) -> str:
    if volume_ratio is None:
        return "量能待补"
    if volume_ratio < Decimal("0.8"):
        return "缩量"
    if volume_ratio < Decimal("1.2"):
        return "常态量能"
    if volume_ratio < Decimal("2"):
        return "温和放量"
    if volume_ratio < Decimal("3"):
        return "显著放量"
    return "极端放量"


def _turnover_label(percentile: Decimal | None) -> str:
    if percentile is None:
        return "交投分位待补"
    if percentile < Decimal("20"):
        return "交投偏冷"
    if percentile < Decimal("80"):
        return "交投常态"
    if percentile < Decimal("95"):
        return "交投活跃"
    return "异常活跃"


def _diagnosis(volume_ratio: Decimal | None, pct_change: Decimal | None) -> str:
    if volume_ratio is None or pct_change is None:
        return "关键量价字段尚未齐备，暂不形成方向判断。"
    if volume_ratio >= Decimal("1.5") and pct_change > ZERO:
        return "价格上涨且成交显著放大，量价方向一致；盘中结论仍需收盘确认。"
    if volume_ratio >= Decimal("1.5") and pct_change < ZERO:
        return "价格下跌且成交显著放大，抛压增强；需继续核验收盘位置与筹码变化。"
    if volume_ratio < Decimal("0.8") and pct_change > ZERO:
        return "价格上涨但成交缩减，上行动能尚未获得量能确认。"
    if volume_ratio < Decimal("0.8") and pct_change < ZERO:
        return "价格缩量回落，主动抛压有限，但承接意愿也不强。"
    return "成交处于常态区间，价格变化暂未形成鲜明的量价共振。"


def _price_volume_direction(
    volume_ratio: Decimal | None,
    pct_change: Decimal | None,
) -> Literal["bullish", "bearish", "neutral", "unknown"]:
    if volume_ratio is None or pct_change is None:
        return "unknown"
    if volume_ratio >= Decimal("1.2") and pct_change > ZERO:
        return "bullish"
    if volume_ratio >= Decimal("1.2") and pct_change < ZERO:
        return "bearish"
    return "neutral"


def build_trading_activity(
    quote: dict[str, Any],
    *,
    authority: dict[str, Any] | None,
    history: list[Decimal],
    peers: list[Decimal],
    recent_volumes: list[Decimal],
    session: ActivitySession,
    checked_at: datetime,
) -> dict[str, Any]:
    authority = authority or {}
    quote_date = quote.get("trade_date")
    authority_date = authority.get("trade_date")
    quote_volume = Decimal(str(quote.get("volume") or ZERO))
    float_share = authority.get("float_share")
    free_share = authority.get("free_share")
    float_share = Decimal(str(float_share)) if float_share else None
    free_share = Decimal(str(free_share)) if free_share else None
    progress = _session_progress(session, checked_at)
    is_newer_quote = bool(
        isinstance(quote_date, date)
        and isinstance(authority_date, date)
        and quote_date > authority_date
    )
    use_estimate = is_newer_quote or (
        quote_date == authority_date and session in {"open", "lunch"}
    )

    estimated_turnover = (
        quote_volume / float_share * HUNDRED
        if use_estimate and float_share and float_share > ZERO
        else None
    )
    estimated_free_turnover = (
        quote_volume / free_share * HUNDRED
        if use_estimate and free_share and free_share > ZERO
        else None
    )
    average_volume = (
        sum(recent_volumes, ZERO) / Decimal(len(recent_volumes))
        if recent_volumes
        else None
    )
    estimated_volume_ratio = (
        quote_volume / (average_volume * progress)
        if use_estimate
        and progress is not None
        and average_volume is not None
        and average_volume > ZERO
        else None
    )

    turnover_rate = (
        estimated_turnover if use_estimate else authority.get("turnover_rate")
    )
    turnover_rate_free = (
        estimated_free_turnover
        if use_estimate
        else authority.get("turnover_rate_free")
    )
    volume_ratio = (
        estimated_volume_ratio if use_estimate else authority.get("volume_ratio")
    )
    turnover_rate = Decimal(str(turnover_rate)) if turnover_rate is not None else None
    turnover_rate_free = (
        Decimal(str(turnover_rate_free)) if turnover_rate_free is not None else None
    )
    volume_ratio = Decimal(str(volume_ratio)) if volume_ratio is not None else None
    authority_turnover = authority.get("turnover_rate")
    authority_turnover = (
        Decimal(str(authority_turnover)) if authority_turnover is not None else None
    )
    history_percentile = _percentile(authority_turnover, history)
    industry_percentile = _percentile(authority_turnover, peers)
    ready_fields = sum(
        value is not None
        for value in (
            turnover_rate,
            turnover_rate_free,
            volume_ratio,
            history_percentile,
            industry_percentile,
        )
    )
    status = "ready" if ready_fields == 5 else "partial" if ready_fields else "unavailable"

    pct_change = Decimal(str(quote.get("pct_change") or ZERO))
    phase = (
        "post_close_estimate"
        if use_estimate and session == "closed"
        else "intraday_estimate"
        if use_estimate
        else "authority"
    )
    return {
        "status": status,
        "phase": phase,
        "as_of": quote_date,
        "authority_trade_date": authority_date,
        "share_basis_date": authority.get("share_basis_date") if float_share else None,
        "turnover_rate": _quantize(turnover_rate, "0.0001"),
        "turnover_rate_free": _quantize(turnover_rate_free, "0.0001"),
        "volume_ratio": _quantize(volume_ratio, "0.01"),
        "authority_turnover_rate": _quantize(authority_turnover, "0.0001"),
        "authority_turnover_rate_free": _quantize(
            Decimal(str(authority["turnover_rate_free"]))
            if authority.get("turnover_rate_free") is not None
            else None,
            "0.0001",
        ),
        "authority_volume_ratio": _quantize(
            Decimal(str(authority["volume_ratio"]))
            if authority.get("volume_ratio") is not None
            else None,
            "0.01",
        ),
        "turnover_percentile_252": history_percentile,
        "industry_turnover_percentile": industry_percentile,
        "history_sample_count": len(history),
        "industry_sample_count": len(peers),
        "average_volume_5d": _quantize(average_volume, "0.0001"),
        "session_progress": _quantize(progress * HUNDRED if progress else None, "0.1"),
        "volume_label": _volume_label(volume_ratio),
        "turnover_label": _turnover_label(history_percentile),
        "price_volume_direction": _price_volume_direction(volume_ratio, pct_change),
        "diagnosis": _diagnosis(volume_ratio, pct_change),
        "methodology_version": "security-trading-activity-v1.0",
        "evidence_boundary": (
            "盘中量比按累计成交量除以近5个完整交易日均量并按已交易分钟折算；"
            "盘中换手率按累计成交量除以最近权威流通股本估算。"
            "历史与行业分位只使用同口径权威日数据，不参与排名、评级或自动交易。"
        ),
    }


def load_trading_activity_contexts(
    store: EncryptedBootstrapStore,
    quotes: list[dict[str, Any]],
    *,
    session: ActivitySession,
    checked_at: datetime,
) -> dict[str, dict[str, Any]]:
    if not quotes:
        return {}
    cutoffs = {str(item["ts_code"]): item["trade_date"] for item in quotes}
    codes = list(cutoffs)
    cutoff_values = [cutoffs[code] for code in codes]
    with open_database(store) as connection:
        apply_migrations(connection)
        authority_rows = connection.execute(
            """
            with requested(ts_code, cutoff) as (
                select * from unnest(%s::text[], %s::date[])
            )
            select requested.ts_code, metric.trade_date, metric.turnover_rate,
                   metric.turnover_rate_free, metric.volume_ratio,
                   coalesce(metric.float_share, shares.float_share) as float_share,
                   coalesce(metric.free_share, shares.free_share) as free_share,
                   case when metric.free_share is not null then metric.trade_date
                        else shares.trade_date end as share_basis_date,
                   security.industry
            from requested
            join security_master security on security.ts_code=requested.ts_code
            left join lateral (
                select trade_date, turnover_rate, turnover_rate_free, volume_ratio,
                       float_share, free_share
                from daily_basic_metric
                where ts_code=requested.ts_code and trade_date<=requested.cutoff
                  and quality_status='valid'
                order by trade_date desc
                limit 1
            ) metric on true
            left join lateral (
                select trade_date, float_share, free_share
                from daily_basic_metric
                where ts_code=requested.ts_code and trade_date<=requested.cutoff
                  and float_share is not null and free_share is not null
                  and quality_status='valid'
                order by trade_date desc
                limit 1
            ) shares on true
            """,
            (codes, cutoff_values),
        ).fetchall()
        history_rows = connection.execute(
            """
            with requested(ts_code, cutoff) as (
                select * from unnest(%s::text[], %s::date[])
            )
            select requested.ts_code, history.turnover_rate
            from requested
            join lateral (
                select turnover_rate
                from daily_basic_metric
                where ts_code=requested.ts_code and trade_date<=requested.cutoff
                  and turnover_rate is not null and quality_status='valid'
                order by trade_date desc
                limit 252
            ) history on true
            """,
            (codes, cutoff_values),
        ).fetchall()
        volume_rows = connection.execute(
            """
            with requested(ts_code, cutoff) as (
                select * from unnest(%s::text[], %s::date[])
            )
            select requested.ts_code, history.volume
            from requested
            join lateral (
                select volume
                from daily_bar
                where ts_code=requested.ts_code and trade_date<requested.cutoff
                  and quality_status='valid'
                order by trade_date desc
                limit 5
            ) history on true
            """,
            (codes, cutoff_values),
        ).fetchall()

        authority = {str(row["ts_code"]): dict(row) for row in authority_rows}
        peer_requests = [
            row for row in authority.values() if row.get("industry") and row.get("trade_date")
        ]
        peer_rows = []
        if peer_requests:
            peer_rows = connection.execute(
                """
                with requested(ts_code, industry, trade_date) as (
                    select * from unnest(%s::text[], %s::text[], %s::date[])
                )
                select requested.ts_code, peer.turnover_rate
                from requested
                join security_master security on security.industry=requested.industry
                  and security.asset_class='stock' and security.list_status='L'
                join daily_basic_metric peer on peer.ts_code=security.ts_code
                  and peer.trade_date=requested.trade_date
                  and peer.turnover_rate is not null and peer.quality_status='valid'
                """,
                (
                    [str(row["ts_code"]) for row in peer_requests],
                    [str(row["industry"]) for row in peer_requests],
                    [row["trade_date"] for row in peer_requests],
                ),
            ).fetchall()

    histories: dict[str, list[Decimal]] = {code: [] for code in codes}
    volumes: dict[str, list[Decimal]] = {code: [] for code in codes}
    peers: dict[str, list[Decimal]] = {code: [] for code in codes}
    for row in history_rows:
        histories[str(row["ts_code"])].append(Decimal(str(row["turnover_rate"])))
    for row in volume_rows:
        volumes[str(row["ts_code"])].append(Decimal(str(row["volume"])))
    for row in peer_rows:
        peers[str(row["ts_code"])].append(Decimal(str(row["turnover_rate"])))
    return {
        str(quote["ts_code"]): build_trading_activity(
            quote,
            authority=authority.get(str(quote["ts_code"])),
            history=histories[str(quote["ts_code"])],
            peers=peers[str(quote["ts_code"])],
            recent_volumes=volumes[str(quote["ts_code"])],
            session=session,
            checked_at=checked_at,
        )
        for quote in quotes
    }
