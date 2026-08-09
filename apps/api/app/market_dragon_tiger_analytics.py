from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

import psycopg

ZERO = Decimal("0")
HORIZONS = (1, 3, 5)


def _decimal(value: Any) -> Decimal:
    return ZERO if value is None else Decimal(value)


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal(2)


def _forward_returns(
    connection: psycopg.Connection[dict[str, Any]],
    rows: list[dict[str, Any]],
    trade_dates: list[date],
    market_latest_date: date | None,
) -> tuple[dict[tuple[str, date], dict[int, Decimal]], Decimal]:
    if not rows or not market_latest_date:
        return {}, ZERO
    ts_codes = sorted({str(row["ts_code"]) for row in rows})
    bar_rows = connection.execute(
        """
        select bar.ts_code, bar.trade_date,
               (bar.close * factor.adj_factor)::numeric(30, 10) as adjusted_close
        from daily_bar bar
        join adjustment_factor factor
          on factor.ts_code=bar.ts_code and factor.trade_date=bar.trade_date
        where bar.quality_status='valid'
          and factor.quality_status='valid'
          and bar.ts_code=any(%s)
          and bar.trade_date between %s and %s
        order by bar.ts_code, bar.trade_date
        """,
        (ts_codes, min(trade_dates), market_latest_date),
    ).fetchall()
    series: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    for row in bar_rows:
        series[str(row["ts_code"])].append(
            (row["trade_date"], Decimal(row["adjusted_close"]))
        )
    positions = {
        ts_code: {trade_date: index for index, (trade_date, _) in enumerate(items)}
        for ts_code, items in series.items()
    }
    event_returns: dict[tuple[str, date], dict[int, Decimal]] = {}
    base_price_count = 0
    for row in rows:
        ts_code = str(row["ts_code"])
        trade_date = row["trade_date"]
        index = positions.get(ts_code, {}).get(trade_date)
        items = series.get(ts_code, [])
        if index is None or items[index][1] <= ZERO:
            continue
        base_price_count += 1
        base_price = items[index][1]
        values: dict[int, Decimal] = {}
        for horizon in HORIZONS:
            target_index = index + horizon
            if target_index < len(items):
                values[horizon] = items[target_index][1] / base_price - Decimal(1)
        event_returns[(ts_code, trade_date)] = values
    coverage = Decimal(base_price_count) / Decimal(len(rows)) if rows else ZERO
    return event_returns, coverage


def _outcomes(
    rows: list[dict[str, Any]],
    event_returns: dict[tuple[str, date], dict[int, Decimal]],
) -> list[dict[str, Any]]:
    outcomes: list[dict[str, Any]] = []
    for horizon in HORIZONS:
        values = [
            event_returns.get((str(row["ts_code"]), row["trade_date"]), {}).get(
                horizon
            )
            for row in rows
        ]
        mature = [value for value in values if value is not None]
        positive_count = sum(1 for value in mature if value > ZERO)
        outcomes.append(
            {
                "horizon": horizon,
                "eligible_event_count": len(rows),
                "mature_sample_count": len(mature),
                "unavailable_count": len(rows) - len(mature),
                "positive_count": positive_count,
                "average_return": (
                    sum(mature, ZERO) / Decimal(len(mature)) if mature else None
                ),
                "median_return": _median(mature),
                "positive_ratio": (
                    Decimal(positive_count) / Decimal(len(mature))
                    if mature
                    else None
                ),
            }
        )
    return outcomes


def _repeated_securities(
    rows: list[dict[str, Any]],
    event_returns: dict[tuple[str, date], dict[int, Decimal]],
    trade_dates: list[date],
) -> list[dict[str, Any]]:
    trade_date_positions = {
        trade_date: index for index, trade_date in enumerate(trade_dates)
    }
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[str(row["ts_code"])].append(row)
    items: list[dict[str, Any]] = []
    for ts_code, security_rows in groups.items():
        if len(security_rows) < 2:
            continue
        security_rows.sort(key=lambda row: row["trade_date"], reverse=True)
        positions = sorted(
            trade_date_positions[row["trade_date"]]
            for row in security_rows
            if row["trade_date"] in trade_date_positions
        )
        longest_streak = 1
        current_streak = 1
        for previous, current in zip(positions, positions[1:], strict=False):
            current_streak = current_streak + 1 if current == previous + 1 else 1
            longest_streak = max(longest_streak, current_streak)
        t5_values = [
            event_returns.get((ts_code, row["trade_date"]), {}).get(5)
            for row in security_rows
        ]
        mature_t5 = [value for value in t5_values if value is not None]
        items.append(
            {
                "ts_code": ts_code,
                "name": security_rows[0]["name"],
                "industry_name": security_rows[0]["industry_name"],
                "event_day_count": len(security_rows),
                "longest_streak": longest_streak,
                "latest_trade_date": security_rows[0]["trade_date"],
                "cumulative_net_amount": sum(
                    (_decimal(row.get("net_amount")) for row in security_rows), ZERO
                ),
                "institutional_net_amount": sum(
                    (
                        _decimal(row.get("institutional_net_amount"))
                        for row in security_rows
                    ),
                    ZERO,
                ),
                "mature_t5_count": len(mature_t5),
                "average_t5_return": (
                    sum(mature_t5, ZERO) / Decimal(len(mature_t5))
                    if mature_t5
                    else None
                ),
            }
        )
    items.sort(
        key=lambda item: (
            item["longest_streak"],
            item["event_day_count"],
            abs(item["cumulative_net_amount"]),
        ),
        reverse=True,
    )
    return items[:16]


def _industry_trends(
    rows: list[dict[str, Any]], trade_dates: list[date]
) -> list[dict[str, Any]]:
    recent_dates = set(trade_dates[:5])
    previous_dates = set(trade_dates[5:10])
    industry_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        industry_rows[str(row["industry_name"])].append(row)
    items: list[dict[str, Any]] = []
    for industry_name, values in industry_rows.items():
        recent = [row for row in values if row["trade_date"] in recent_dates]
        previous = [row for row in values if row["trade_date"] in previous_dates]
        recent_net = sum((_decimal(row.get("net_amount")) for row in recent), ZERO)
        previous_net = sum(
            (_decimal(row.get("net_amount")) for row in previous), ZERO
        )
        change = recent_net - previous_net
        items.append(
            {
                "industry_name": industry_name,
                "recent_event_count": len(recent),
                "previous_event_count": len(previous),
                "recent_net_amount": recent_net,
                "previous_net_amount": previous_net,
                "net_amount_change": change,
                "direction": (
                    "increase" if change > ZERO else "decrease" if change < ZERO else "unchanged"
                ),
            }
        )
    items.sort(key=lambda item: abs(item["net_amount_change"]), reverse=True)
    return items[:14]


def _active_seats(
    connection: psycopg.Connection[dict[str, Any]], trade_dates: list[date]
) -> list[dict[str, Any]]:
    return connection.execute(
        """
        with deduplicated as (
            select ts_code, trade_date, side,
                   regexp_replace(btrim(exalter), '\\s+', '', 'g') as seat_key,
                   max(exalter) as exalter
            from security_dragon_tiger_seat
            where quality_status='valid' and trade_date=any(%s)
            group by ts_code, trade_date, side,
                     regexp_replace(btrim(exalter), '\\s+', '', 'g')
        )
        select max(exalter) as exalter,
               count(*)::integer as appearance_count,
               count(distinct (ts_code, trade_date))::integer as security_day_count,
               count(distinct ts_code)::integer as security_count,
               count(*) filter (where side='buy')::integer as buy_appearance_count,
               count(*) filter (where side='sell')::integer as sell_appearance_count
        from deduplicated
        where seat_key<>'机构专用'
        group by seat_key
        order by security_day_count desc, appearance_count desc, seat_key
        limit 12
        """,
        (trade_dates,),
    ).fetchall()


def build_market_dragon_tiger_analytics(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    rows: list[dict[str, Any]],
    trade_dates: list[date],
    market_latest_date: date | None,
) -> dict[str, Any]:
    event_returns, price_coverage = _forward_returns(
        connection, rows, trade_dates, market_latest_date
    )
    alignment_rows = [
        row
        for row in rows
        if not row["daily_value_conflict"]
        and _decimal(row.get("net_amount")) != ZERO
        and _decimal(row.get("institutional_net_amount")) != ZERO
    ]
    aligned_count = sum(
        1
        for row in alignment_rows
        if (_decimal(row.get("net_amount")) > ZERO)
        == (_decimal(row.get("institutional_net_amount")) > ZERO)
    )
    return {
        "analysis_window": 20,
        "trade_dates": trade_dates,
        "market_data_as_of": market_latest_date,
        "adjusted_price_coverage_ratio": price_coverage,
        "institutional_alignment": {
            "eligible_event_count": len(alignment_rows),
            "aligned_event_count": aligned_count,
            "alignment_ratio": (
                Decimal(aligned_count) / Decimal(len(alignment_rows))
                if alignment_rows
                else None
            ),
        },
        "outcomes": _outcomes(rows, event_returns),
        "repeated_securities": _repeated_securities(
            rows, event_returns, trade_dates
        ),
        "industry_trends": _industry_trends(rows, trade_dates),
        "active_seats": _active_seats(connection, trade_dates),
        "evidence_boundary": (
            "固定使用最近20个已发布榜单日。T+1/T+3/T+5为复权收盘价后验统计，"
            "只纳入已具备完整未来交易日的成熟样本，不是预测胜率或交易信号；"
            "公开席位仅按原文统计出现次数，不推断游资、关联关系或实际控制人。"
        ),
    }
