from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from time import monotonic
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .data_repository import DataRepository
from .data_sources.base import DataSourceError, RawRow
from .data_sources.tdx import TdxAdapter
from .database import open_database
from .migrations import apply_migrations

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
SNAPSHOT_LOCK_ID = 932_028_044
CHUNK_SIZE = 100
MAX_BATCHES = 60
MAX_SECURITIES = CHUNK_SIZE * MAX_BATCHES
SCAN_DEADLINE_SECONDS = 30.0
MIN_TOTAL_COVERAGE = Decimal("0.98")
MIN_INDUSTRY_COVERAGE = Decimal("0.90")
MIN_INDUSTRY_GATE_SIZE = 10
INTRADAY_HISTORY_LIMIT = 300
OPERATIONAL_STABILITY_SAMPLE_SIZE = 20
MIN_OPERATIONAL_SUCCESS_RATIO = Decimal("0.95")
MAX_BATCH_ATTEMPTS = 2
ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")


class IntradayMarketError(RuntimeError):
    pass


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _series(row: RawRow, name: str) -> list[Any]:
    value = row.get(name)
    return value if isinstance(value, list) else []


def _tdx_source_event_time(
    date_value: Any,
    time_value: Any,
    received_at: datetime,
) -> datetime | None:
    date_digits = "".join(character for character in str(date_value or "") if character.isdigit())
    time_digits = "".join(character for character in str(time_value or "") if character.isdigit())
    if len(date_digits) < 8 or not time_digits or int(time_digits) == 0:
        return None
    hhmmss = (
        time_digits[-4:].zfill(4) + "00"
        if len(time_digits) <= 4
        else time_digits[-6:].zfill(6)
    )
    try:
        parsed = datetime.strptime(date_digits[:8] + hhmmss, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    source_time = parsed.replace(tzinfo=SHANGHAI_TZ)
    # A provider timestamp may lead the collector clock by a few seconds, but
    # a materially future value is not usable freshness evidence.
    if (source_time - received_at).total_seconds() > 5:
        return None
    return source_time


def _score(value: Decimal) -> Decimal:
    return min(HUNDRED, max(ZERO, value)).quantize(
        Decimal("0.1"),
        rounding=ROUND_HALF_UP,
    )


def _temperature_label(score: Decimal | None) -> str:
    if score is None:
        return "暂不可计算"
    if score < Decimal("20"):
        return "显著偏冷"
    if score < Decimal("40"):
        return "偏冷"
    if score <= Decimal("60"):
        return "均衡"
    if score <= Decimal("80"):
        return "偏热"
    return "显著偏热"


def parse_tdx_shadow_quote(
    *,
    ts_code: str,
    row: RawRow,
    trade_date: datetime,
    captured_at: datetime,
    universe: dict[str, Any],
) -> dict[str, Any] | None:
    if str(row.get("ErrorId", "0")) != "0":
        return None
    dates = [str(value).replace("-", "") for value in _series(row, "Date")]
    times = _series(row, "Time")
    opens = [_decimal(value) for value in _series(row, "Open")]
    highs = [_decimal(value) for value in _series(row, "High")]
    lows = [_decimal(value) for value in _series(row, "Low")]
    closes = [_decimal(value) for value in _series(row, "Close")]
    volumes = [_decimal(value) for value in _series(row, "Volume")]
    amounts = [_decimal(value) for value in _series(row, "Amount")]
    if (
        len(dates) < 2
        or len(closes) < 2
        or dates[-1] != trade_date.strftime("%Y%m%d")
    ):
        return None
    source_event_time = _tdx_source_event_time(
        dates[-1],
        times[-1] if times else None,
        captured_at,
    )
    event_age_seconds = (
        max(0, int((captured_at - source_event_time).total_seconds()))
        if source_event_time is not None
        else None
    )
    transport_latency_ms = (
        event_age_seconds * 1000 if event_age_seconds is not None else None
    )
    price = closes[-1]
    previous_close = closes[-2]
    open_price = opens[-1] if len(opens) == len(dates) else None
    high_price = highs[-1] if len(highs) == len(dates) else None
    low_price = lows[-1] if len(lows) == len(dates) else None
    ohlc_complete = all(
        value is not None and value > ZERO
        for value in (open_price, high_price, low_price)
    )
    if not ohlc_complete:
        open_price = high_price = low_price = None
    elif (
        price is not None
        and high_price is not None
        and low_price is not None
        and open_price is not None
        and (
            low_price > min(open_price, price)
            or high_price < max(open_price, price)
            or low_price > high_price
        )
    ):
        open_price = high_price = low_price = None
    volume = volumes[-1] if volumes else None
    amount = amounts[-1] if amounts else None
    prior_market_value = _decimal(universe.get("circulating_market_value"))
    if (
        price is None
        or previous_close is None
        or previous_close <= ZERO
        or price <= ZERO
        or volume is None
        or volume < ZERO
        or amount is None
        or amount < ZERO
        or prior_market_value is None
        or prior_market_value <= ZERO
    ):
        return None
    return {
        "ts_code": ts_code,
        "trade_date": trade_date.date(),
        "authority_date": universe["trade_date"],
        "captured_at": captured_at,
        "source_event_time": source_event_time,
        "received_at": captured_at,
        "transport_latency_ms": transport_latency_ms,
        "freshness_status": (
            "unverified"
            if event_age_seconds is None
            else (
                "realtime"
                if event_age_seconds <= 5
                else ("delayed" if event_age_seconds <= 180 else "stale")
            )
        ),
        "name": str(universe["name"]),
        "industry": str(universe.get("industry") or "未分类"),
        "price": price,
        "previous_close": previous_close,
        "open": open_price,
        "high": high_price,
        "low": low_price,
        "pct_change": ((price / previous_close - ONE) * HUNDRED).quantize(
            Decimal("0.000001"),
            rounding=ROUND_HALF_UP,
        ),
        # TDX returns shares and ten-thousand CNY for this endpoint.
        "volume": volume,
        "amount": amount * Decimal("10000"),
        "prior_circulating_market_value": prior_market_value,
        "source": "tdx",
    }


def build_intraday_market_aggregate(quotes: list[dict[str, Any]]) -> dict[str, Any]:
    if not quotes:
        raise IntradayMarketError("盘中市场快照没有可计算证券")
    returns = sorted(Decimal(item["pct_change"]) for item in quotes)
    count = len(returns)
    midpoint = count // 2
    median_return = (
        returns[midpoint]
        if count % 2
        else (returns[midpoint - 1] + returns[midpoint]) / Decimal("2")
    )
    advancers = sum(1 for value in returns if value > Decimal("0.1"))
    decliners = sum(1 for value in returns if value < Decimal("-0.1"))
    flat = count - advancers - decliners
    downside_count = sum(1 for value in returns if value <= Decimal("-5"))
    downside_ratio = (Decimal(downside_count) / Decimal(count)).quantize(
        Decimal("0.000001"),
        rounding=ROUND_HALF_UP,
    )

    breadth_score = _score(
        Decimal("50")
        + Decimal("50") * Decimal(advancers - decliners) / Decimal(count)
    )
    median_score = _score(Decimal("50") + Decimal("15") * median_return)
    downside_score = _score(Decimal("50") - Decimal("500") * downside_ratio)
    available_weight = Decimal("70")
    temperature = _score(
        (
            breadth_score * Decimal("30")
            + median_score * Decimal("25")
            + downside_score * Decimal("15")
        )
        / available_weight
    )

    amounts = sorted((Decimal(item["amount"]) for item in quotes), reverse=True)
    total_amount = sum(amounts, ZERO)
    top10_share = (
        (sum(amounts[:10], ZERO) / total_amount * HUNDRED)
        if total_amount > ZERO
        else ZERO
    ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    hhi = (
        sum(((amount / total_amount) ** 2 for amount in amounts), ZERO)
        * Decimal("10000")
        if total_amount > ZERO
        else ZERO
    ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    components = [
        {
            "key": "breadth",
            "label": "市场广度",
            "score": str(breadth_score),
            "weight": "30",
            "available": True,
            "evidence": f"上涨{advancers} / 下跌{decliners} / 平盘{flat}",
        },
        {
            "key": "median_return",
            "label": "收益中位数",
            "score": str(median_score),
            "weight": "25",
            "available": True,
            "evidence": f"盘中横截面涨跌幅中位数 {median_return:+.2f}%",
        },
        {
            "key": "limit_balance",
            "label": "涨跌停平衡",
            "score": None,
            "weight": "15",
            "available": False,
            "evidence": "当日权威涨跌停价尚未接入分钟级盘中参考层",
        },
        {
            "key": "activity",
            "label": "成交活跃度",
            "score": None,
            "weight": "15",
            "available": False,
            "evidence": "同一时刻历史基线不足20个交易日",
        },
        {
            "key": "downside",
            "label": "下跌压力反向分",
            "score": str(downside_score),
            "weight": "15",
            "available": True,
            "evidence": f"盘中跌幅不高于-5%的证券占比 {downside_ratio * HUNDRED:.2f}%",
        },
    ]
    return {
        "calculation_status": "partial",
        "temperature_score": temperature,
        "temperature_label": _temperature_label(temperature),
        "score_coverage": Decimal("0.70"),
        "stock_count": count,
        "advancers": advancers,
        "decliners": decliners,
        "flat": flat,
        "median_pct_change": median_return.quantize(Decimal("0.000001")),
        "total_amount": total_amount,
        "top10_amount_share": top10_share,
        "amount_hhi": hhi,
        "downside_ratio": downside_ratio,
        "components": components,
    }


class IntradayMarketShadowService:
    def __init__(
        self,
        store: EncryptedBootstrapStore | None = None,
        adapter: TdxAdapter | None = None,
    ) -> None:
        self._store = store or EncryptedBootstrapStore()
        self._adapter = adapter or TdxAdapter(timeout_seconds=3.0)

    def refresh(self, now: datetime | None = None) -> UUID:
        captured_start = now or datetime.now(SHANGHAI_TZ)
        if captured_start.tzinfo is None:
            captured_start = captured_start.replace(tzinfo=SHANGHAI_TZ)
        run_id = uuid4()
        with open_database(self._store) as connection:
            apply_migrations(connection)
            lock_row = connection.execute(
                "select pg_try_advisory_lock(%s) as acquired",
                (SNAPSHOT_LOCK_ID,),
            ).fetchone()
            if not lock_row or not lock_row["acquired"]:
                raise IntradayMarketError("已有盘中市场快照采集正在运行")
            try:
                return self._refresh_locked(connection, run_id, captured_start)
            finally:
                connection.execute(
                    "select pg_advisory_unlock(%s)",
                    (SNAPSHOT_LOCK_ID,),
                )
                connection.commit()

    def _refresh_locked(
        self,
        connection: psycopg.Connection[dict[str, Any]],
        run_id: UUID,
        captured_start: datetime,
    ) -> UUID:
        connection.execute(
            """
            update intraday_market_snapshot_run
            set status='failed',
                capture_completed_at=%s,
                duration_ms=greatest(
                    0,
                    extract(epoch from (%s - capture_started_at))::integer * 1000
                ),
                error_summary=coalesce(
                    error_summary,
                    '采集进程中断，已由后续分钟批次自动关闭'
                )
            where status='running'
              and capture_started_at < %s - make_interval(secs => %s)
            """,
            (
                captured_start,
                captured_start,
                captured_start,
                SCAN_DEADLINE_SECONDS + 15,
            ),
        )
        universe_rows = DataRepository(connection).market_heatmap_rows()
        if not universe_rows:
            raise IntradayMarketError("收盘权威热力图证券范围为空")
        if len(universe_rows) > MAX_SECURITIES:
            raise IntradayMarketError("盘中证券范围超过6000只硬上限")
        authority_dates = {row["trade_date"] for row in universe_rows}
        if len(authority_dates) != 1:
            raise IntradayMarketError("盘中证券范围的权威日期不唯一")
        authority_date = next(iter(authority_dates))
        universe = {str(row["ts_code"]): row for row in universe_rows}
        expected_by_industry = Counter(
            str(row.get("industry") or "未分类") for row in universe_rows
        )
        connection.execute(
            """
            insert into intraday_market_snapshot_run(
                id, source, status, trade_date, authority_date,
                expected_security_count, capture_started_at
            ) values (%s, 'tdx', 'running', %s, %s, %s, %s)
            """,
            (
                run_id,
                captured_start.date(),
                authority_date,
                len(universe),
                captured_start,
            ),
        )
        connection.commit()

        quotes: list[dict[str, Any]] = []
        batch_times: list[datetime] = []
        received_count = 0
        started = monotonic()
        codes = sorted(universe)
        batch_count = (len(codes) + CHUNK_SIZE - 1) // CHUNK_SIZE
        batch_retry_count = 0
        if batch_count > MAX_BATCHES:
            self._fail_run(connection, run_id, "盘中采集批次数超过60批硬上限")
            raise IntradayMarketError("盘中采集批次数超过60批硬上限")
        try:
            for offset in range(0, len(codes), CHUNK_SIZE):
                if monotonic() - started >= SCAN_DEADLINE_SECONDS:
                    raise IntradayMarketError("盘中全市场采集超过30秒硬时限")
                batch = codes[offset : offset + CHUNK_SIZE]
                payload: dict[str, RawRow] | None = None
                for attempt in range(MAX_BATCH_ATTEMPTS):
                    if monotonic() - started >= SCAN_DEADLINE_SECONDS:
                        raise IntradayMarketError("盘中全市场采集超过30秒硬时限")
                    try:
                        payload = self._adapter.fetch_daily(
                            batch,
                            count=2,
                            field_list=[
                                "Date",
                                "Time",
                                "Close",
                                "Volume",
                                "Amount",
                            ],
                            fill_data=False,
                        )
                        break
                    except DataSourceError:
                        if attempt + 1 >= MAX_BATCH_ATTEMPTS:
                            raise
                        batch_retry_count += 1
                if payload is None:
                    raise IntradayMarketError("盘中行情批次未返回数据")
                batch_time = datetime.now(SHANGHAI_TZ)
                batch_times.append(batch_time)
                received_count += len(payload)
                for ts_code, row in payload.items():
                    metadata = universe.get(ts_code)
                    if metadata is None:
                        continue
                    quote = parse_tdx_shadow_quote(
                        ts_code=ts_code,
                        row=row,
                        trade_date=captured_start,
                        captured_at=batch_time,
                        universe=metadata,
                    )
                    if quote is not None:
                        quotes.append(quote)
        except (DataSourceError, IntradayMarketError) as exc:
            self._fail_run(connection, run_id, str(exc))
            raise IntradayMarketError(str(exc)) from exc
        except Exception as exc:
            self._fail_run(connection, run_id, "盘中快照采集或解析出现未预期异常")
            raise IntradayMarketError("盘中快照采集或解析失败") from exc

        completed = datetime.now(SHANGHAI_TZ)
        duration_ms = max(0, int((monotonic() - started) * 1000))
        capture_skew_ms = (
            max(0, int((max(batch_times) - min(batch_times)).total_seconds() * 1000))
            if batch_times
            else 0
        )
        valid_by_industry = Counter(str(item["industry"]) for item in quotes)
        industry_coverage = {
            industry: Decimal(valid_by_industry[industry]) / Decimal(expected)
            for industry, expected in expected_by_industry.items()
            if expected >= MIN_INDUSTRY_GATE_SIZE
        }
        minimum_industry_coverage = min(industry_coverage.values(), default=ONE)
        coverage = (Decimal(len(quotes)) / Decimal(len(universe))).quantize(
            Decimal("0.000001"),
            rounding=ROUND_HALF_UP,
        )
        gate_evidence = {
            "minimum_total_coverage": str(MIN_TOTAL_COVERAGE),
            "minimum_industry_coverage": str(MIN_INDUSTRY_COVERAGE),
            "minimum_industry_gate_size": MIN_INDUSTRY_GATE_SIZE,
            "maximum_capture_skew_ms": 30000,
            "scan_deadline_seconds": int(SCAN_DEADLINE_SECONDS),
            "maximum_batch_attempts": MAX_BATCH_ATTEMPTS,
            "batch_retry_count": batch_retry_count,
            "field_time_semantics": "provider_event_time_or_unverified_collector_time",
            "source_event_time_count": sum(
                1 for item in quotes if item["source_event_time"] is not None
            ),
            "realtime_evidence_count": sum(
                1 for item in quotes if item["freshness_status"] == "realtime"
            ),
        }
        gate_failures: list[str] = []
        if coverage < MIN_TOTAL_COVERAGE:
            gate_failures.append(f"全市场覆盖率{coverage:.2%}低于98%")
        if minimum_industry_coverage < MIN_INDUSTRY_COVERAGE:
            gate_failures.append(
                f"主要行业最低覆盖率{minimum_industry_coverage:.2%}低于90%"
            )
        if capture_skew_ms > 30000:
            gate_failures.append("全市场批次时间偏差超过30秒")
        if gate_failures:
            connection.execute(
                """
                update intraday_market_snapshot_run
                set status='rejected', received_security_count=%s,
                    valid_security_count=%s, coverage_ratio=%s,
                    minimum_industry_coverage=%s,
                    capture_completed_at=%s, capture_skew_ms=%s,
                    duration_ms=%s, batch_count=%s, gate_evidence=%s,
                    error_summary=%s
                where id=%s
                """,
                (
                    received_count,
                    len(quotes),
                    coverage,
                    minimum_industry_coverage,
                    completed,
                    capture_skew_ms,
                    duration_ms,
                    batch_count,
                    Jsonb(gate_evidence),
                    "；".join(gate_failures),
                    run_id,
                ),
            )
            connection.commit()
            raise IntradayMarketError("；".join(gate_failures))

        aggregate = build_intraday_market_aggregate(quotes)
        with connection.transaction():
            connection.execute("delete from intraday_market_quote_current")
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    insert into intraday_market_quote_current(
                        ts_code, snapshot_run_id, trade_date, authority_date,
                        captured_at, source_event_time, received_at,
                        transport_latency_ms, freshness_status,
                        name, industry, open, high, low, price,
                        previous_close, pct_change, volume, amount,
                        prior_circulating_market_value, source, quality_status
                    ) values (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, 'valid'
                    )
                    """,
                    [
                        (
                            item["ts_code"],
                            run_id,
                            item["trade_date"],
                            item["authority_date"],
                            item["captured_at"],
                            item["source_event_time"],
                            item["received_at"],
                            item["transport_latency_ms"],
                            item["freshness_status"],
                            item["name"],
                            item["industry"],
                            item["open"],
                            item["high"],
                            item["low"],
                            item["price"],
                            item["previous_close"],
                            item["pct_change"],
                            item["volume"],
                            item["amount"],
                            item["prior_circulating_market_value"],
                            item["source"],
                        )
                        for item in quotes
                    ],
                )
            connection.execute(
                """
                insert into intraday_market_state_aggregate(
                    snapshot_run_id, trade_date, authority_date, captured_at,
                    calculation_status, temperature_score, temperature_label,
                    score_coverage, stock_count, advancers, decliners, flat,
                    median_pct_change, total_amount, top10_amount_share,
                    amount_hhi, downside_ratio, components, source
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, 'tdx'
                )
                """,
                (
                    run_id,
                    captured_start.date(),
                    authority_date,
                    completed,
                    aggregate["calculation_status"],
                    aggregate["temperature_score"],
                    aggregate["temperature_label"],
                    aggregate["score_coverage"],
                    aggregate["stock_count"],
                    aggregate["advancers"],
                    aggregate["decliners"],
                    aggregate["flat"],
                    aggregate["median_pct_change"],
                    aggregate["total_amount"],
                    aggregate["top10_amount_share"],
                    aggregate["amount_hhi"],
                    aggregate["downside_ratio"],
                    Jsonb(aggregate["components"]),
                ),
            )
            connection.execute(
                """
                update intraday_market_snapshot_run
                set status='succeeded', received_security_count=%s,
                    valid_security_count=%s, coverage_ratio=%s,
                    minimum_industry_coverage=%s,
                    capture_completed_at=%s, capture_skew_ms=%s,
                    duration_ms=%s, batch_count=%s, gate_evidence=%s,
                    error_summary=null
                where id=%s
                """,
                (
                    received_count,
                    len(quotes),
                    coverage,
                    minimum_industry_coverage,
                    completed,
                    capture_skew_ms,
                    duration_ms,
                    batch_count,
                    Jsonb(gate_evidence),
                    run_id,
                ),
            )
        return run_id

    @staticmethod
    def _fail_run(
        connection: psycopg.Connection[dict[str, Any]],
        run_id: UUID,
        message: str,
    ) -> None:
        connection.execute(
            """
            update intraday_market_snapshot_run
            set status='failed', capture_completed_at=clock_timestamp(),
                error_summary=%s
            where id=%s and status='running'
            """,
            (message[:1000], run_id),
        )
        connection.commit()


def load_intraday_market_state(
    store: EncryptedBootstrapStore,
) -> dict[str, Any]:
    with open_database(store) as connection:
        apply_migrations(connection)
        latest = connection.execute(
            """
            select aggregate.*, run.expected_security_count,
                   run.received_security_count, run.valid_security_count,
                   run.coverage_ratio, run.minimum_industry_coverage,
                   run.capture_started_at, run.capture_completed_at,
                   run.capture_skew_ms, run.duration_ms, run.batch_count,
                   run.gate_evidence
            from intraday_market_state_aggregate aggregate
            join intraday_market_snapshot_run run
              on run.id=aggregate.snapshot_run_id
            where run.status='succeeded'
            order by aggregate.captured_at desc
            limit 1
            """
        ).fetchone()
        latest_attempt = connection.execute(
            """
            select id, status, trade_date, capture_started_at,
                   capture_completed_at, coverage_ratio, error_summary
            from intraday_market_snapshot_run
            order by capture_started_at desc
            limit 1
            """
        ).fetchone()
        attempt_rows = connection.execute(
            """
            select status, capture_completed_at
            from intraday_market_snapshot_run
            order by capture_started_at desc
            limit %s
            """,
            (OPERATIONAL_STABILITY_SAMPLE_SIZE,),
        ).fetchall()
        succeeded_count = sum(1 for row in attempt_rows if row["status"] == "succeeded")
        consecutive_failure_count = 0
        for row in attempt_rows:
            if row["status"] == "succeeded":
                break
            consecutive_failure_count += 1
        success_ratio = (
            Decimal(succeeded_count) / Decimal(len(attempt_rows))
            if attempt_rows
            else ZERO
        ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        stability = {
            "sample_size": len(attempt_rows),
            "succeeded_count": succeeded_count,
            "failed_count": len(attempt_rows) - succeeded_count,
            "consecutive_failure_count": consecutive_failure_count,
            "success_ratio": success_ratio,
            "minimum_sample_size": OPERATIONAL_STABILITY_SAMPLE_SIZE,
            "minimum_success_ratio": MIN_OPERATIONAL_SUCCESS_RATIO,
            "operational_ready": bool(
                len(attempt_rows) >= OPERATIONAL_STABILITY_SAMPLE_SIZE
                and success_ratio >= MIN_OPERATIONAL_SUCCESS_RATIO
                and consecutive_failure_count == 0
            ),
        }
        if latest is None:
            return {
                "latest": None,
                "latest_attempt": latest_attempt,
                "stability": stability,
            }
        quotes = connection.execute(
            """
            select ts_code, name, industry, price, pct_change, amount,
                   prior_circulating_market_value, source, captured_at
            from intraday_market_quote_current
            where snapshot_run_id=%s and quality_status='valid'
            order by amount desc, ts_code
            """,
            (latest["snapshot_run_id"],),
        ).fetchall()
        history = connection.execute(
            """
            select captured_at, temperature_score, advancers, decliners, flat,
                   median_pct_change, total_amount, score_coverage
            from intraday_market_state_aggregate
            where trade_date=%s
            order by captured_at desc
            limit %s
            """,
            (latest["trade_date"], INTRADAY_HISTORY_LIMIT),
        ).fetchall()
        return {
            "latest": latest,
            "latest_attempt": latest_attempt,
            "stability": stability,
            "quotes": list(quotes),
            "history": list(reversed(history)),
        }


def load_intraday_security_quote(
    store: EncryptedBootstrapStore,
    ts_code: str,
) -> dict[str, Any] | None:
    with open_database(store) as connection:
        apply_migrations(connection)
        row = connection.execute(
            """
            select quote.ts_code, quote.trade_date, quote.authority_date,
                   quote.captured_at, quote.source_event_time, quote.received_at,
                   quote.transport_latency_ms, quote.freshness_status,
                   quote.open, quote.high, quote.low,
                   quote.price, quote.previous_close, quote.pct_change,
                   quote.volume, quote.amount, quote.source,
                   quote.quality_status, run.coverage_ratio,
                   run.capture_skew_ms, run.duration_ms,
                   limits.up_limit, limits.down_limit,
                   limits.source as limit_source,
                   verification.verification_status as manual_verification_status,
                   verification.verified_at as manual_verified_at,
                   verification.verifier_username as manual_verified_by
            from intraday_market_quote_current quote
            join intraday_market_snapshot_run run
              on run.id=quote.snapshot_run_id
             and run.status='succeeded'
            left join daily_price_limit limits
              on limits.ts_code=quote.ts_code
             and limits.trade_date=quote.trade_date
             and limits.quality_status='valid'
            left join intraday_security_snapshot_verification verification
              on verification.ts_code=quote.ts_code
             and verification.trade_date=quote.trade_date
             and verification.captured_at=quote.captured_at
            where quote.ts_code=%s
              and quote.quality_status='valid'
            limit 1
            """,
            (ts_code,),
        ).fetchone()
        return dict(row) if row is not None else None


def load_intraday_batch_verification(
    store: EncryptedBootstrapStore,
    scheduler: dict[str, Any],
) -> dict[str, Any]:
    session = str(scheduler.get("market_session") or "closed")
    boundary = (
        "全量核验只检查同一成功TDX收盘批次的交易日、覆盖率、来源、OHLC关系、"
        "价格范围及成交量额；异常证券不确认。核验结果仅作人工执行参考，不升级权威日线。"
    )
    with open_database(store) as connection:
        apply_migrations(connection)
        latest = connection.execute(
            """
            select id, trade_date, authority_date, capture_completed_at,
                   coverage_ratio
            from intraday_market_snapshot_run
            where status='succeeded'
            order by capture_started_at desc
            limit 1
            """
        ).fetchone()
        if latest is None:
            return {
                "status": "unavailable",
                "session": session,
                "evidence_boundary": boundary,
            }
        counts = connection.execute(
            """
            select count(*) filter (
                       where quote.quality_status='valid'
                         and quote.authority_date < quote.trade_date
                   )::integer as eligible_count,
                   count(verification.id)::integer as confirmed_count
            from intraday_market_quote_current quote
            left join intraday_security_snapshot_verification verification
              on verification.ts_code=quote.ts_code
             and verification.trade_date=quote.trade_date
             and verification.captured_at=quote.captured_at
            where quote.snapshot_run_id=%s
            """,
            (latest["id"],),
        ).fetchone()
        assert counts is not None
        batch = connection.execute(
            """
            select status, eligible_count, passed_count, failed_count,
                   newly_confirmed_count, verifier_username, verified_at,
                   validation_version
            from intraday_snapshot_verification_batch
            where snapshot_run_id=%s
            """,
            (latest["id"],),
        ).fetchone()
        status = (
            str(batch["status"])
            if batch is not None
            else ("pending" if session == "closed" else "unavailable")
        )
        return {
            "status": status,
            "session": session,
            "trade_date": latest["trade_date"],
            "snapshot_run_id": latest["id"],
            "captured_at": latest["capture_completed_at"],
            "eligible_count": int(counts["eligible_count"]),
            "passed_count": int(batch["passed_count"]) if batch else 0,
            "failed_count": int(batch["failed_count"]) if batch else 0,
            "confirmed_count": int(counts["confirmed_count"]),
            "newly_confirmed_count": (
                int(batch["newly_confirmed_count"]) if batch else 0
            ),
            "verified_at": batch["verified_at"] if batch else None,
            "verified_by": batch["verifier_username"] if batch else None,
            "validation_version": (
                str(batch["validation_version"])
                if batch
                else "intraday-close-batch-v1.0"
            ),
            "evidence_boundary": boundary,
        }


def verify_all_intraday_security_snapshots(
    store: EncryptedBootstrapStore,
    scheduler: dict[str, Any],
    *,
    verifier_user_id: UUID,
    verifier_username: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    checked_at = now or datetime.now(SHANGHAI_TZ)
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=SHANGHAI_TZ)
    with open_database(store) as connection:
        apply_migrations(connection)
        with connection.transaction():
            connection.execute("select pg_advisory_xact_lock(%s)", (SNAPSHOT_LOCK_ID + 1,))
            latest = connection.execute(
                """
                select id, trade_date, authority_date, capture_completed_at,
                       coverage_ratio
                from intraday_market_snapshot_run
                where status='succeeded'
                order by capture_started_at desc
                limit 1
                """
            ).fetchone()
            if latest is None:
                raise IntradayMarketError("当前没有可执行全量核验的收盘快照批次")
            if latest["trade_date"] != checked_at.date():
                raise IntradayMarketError("最新快照不是当前交易日，禁止批量确认历史快照")
            if Decimal(latest["coverage_ratio"]) < MIN_TOTAL_COVERAGE:
                raise IntradayMarketError("全市场快照覆盖率不足98%，全量核验已阻断")
            existing = connection.execute(
                """
                select 1 from intraday_snapshot_verification_batch
                where snapshot_run_id=%s
                """,
                (latest["id"],),
            ).fetchone()
            if existing is not None:
                return load_intraday_batch_verification(store, scheduler)
            counts = connection.execute(
                """
                select count(*)::integer as eligible_count,
                       count(*) filter (
                           where quote.source='tdx'
                             and quote.open is not null
                             and quote.high is not null
                             and quote.low is not null
                             and quote.open > 0
                             and quote.high >= quote.open
                             and quote.high >= quote.price
                             and quote.low <= quote.open
                             and quote.low <= quote.price
                             and quote.previous_close > 0
                             and quote.volume >= 0
                             and quote.amount >= 0
                             and quote.trade_date=%s
                       )::integer as passed_count,
                       count(verification.id)::integer as already_confirmed_count
                from intraday_market_quote_current quote
                left join intraday_security_snapshot_verification verification
                  on verification.ts_code=quote.ts_code
                 and verification.trade_date=quote.trade_date
                 and verification.captured_at=quote.captured_at
                where quote.snapshot_run_id=%s
                  and quote.quality_status='valid'
                  and quote.authority_date < quote.trade_date
                """,
                (latest["trade_date"], latest["id"]),
            ).fetchone()
            assert counts is not None
            eligible_count = int(counts["eligible_count"])
            passed_count = int(counts["passed_count"])
            failed_count = eligible_count - passed_count
            newly_confirmed_count = max(
                0,
                passed_count - int(counts["already_confirmed_count"]),
            )
            if eligible_count == 0:
                raise IntradayMarketError("当前批次没有待权威日线对账的合格证券快照")
            batch_id = uuid4()
            batch_status = "confirmed" if failed_count == 0 else "partial"
            connection.execute(
                """
                insert into intraday_snapshot_verification_batch(
                    id, snapshot_run_id, trade_date, captured_at, status,
                    eligible_count, passed_count, failed_count,
                    newly_confirmed_count, verifier_user_id, verifier_username
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    batch_id,
                    latest["id"],
                    latest["trade_date"],
                    latest["capture_completed_at"],
                    batch_status,
                    eligible_count,
                    passed_count,
                    failed_count,
                    newly_confirmed_count,
                    verifier_user_id,
                    verifier_username,
                ),
            )
            connection.execute(
                """
                insert into intraday_security_snapshot_verification(
                    ts_code, trade_date, captured_at, source, snapshot_price,
                    verifier_user_id, verifier_username, verification_batch_id
                )
                select quote.ts_code, quote.trade_date, quote.captured_at,
                       quote.source, quote.price, %s, %s, %s
                from intraday_market_quote_current quote
                where quote.snapshot_run_id=%s
                  and quote.quality_status='valid'
                  and quote.authority_date < quote.trade_date
                  and quote.source='tdx'
                  and quote.open is not null
                  and quote.high is not null
                  and quote.low is not null
                  and quote.open > 0
                  and quote.high >= quote.open
                  and quote.high >= quote.price
                  and quote.low <= quote.open
                  and quote.low <= quote.price
                  and quote.previous_close > 0
                  and quote.volume >= 0
                  and quote.amount >= 0
                  and quote.trade_date=%s
                on conflict (ts_code, trade_date, captured_at) do nothing
                """,
                (
                    verifier_user_id,
                    verifier_username,
                    batch_id,
                    latest["id"],
                    latest["trade_date"],
                ),
            )
    return load_intraday_batch_verification(store, scheduler)


def build_intraday_security_payload(
    raw: dict[str, Any] | None,
    scheduler: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    session = str(scheduler.get("market_session") or "closed")
    phase_boundary = {
        "open": "盘中证券快照",
        "lunch": "午休冻结快照",
        "preopen": "盘前参考快照",
        "closed": "收盘快照待权威日线核验",
    }.get(session, "非权威行情快照")
    boundary = (
        f"{phase_boundary}来自通达信当前日线原始字段；采集批次时间不冒充交易所时间戳。"
        "该快照未经收盘权威日线核验，不参与因子、回测或估值，只用于人工执行核验。"
    )
    if raw is None:
        return {
            "status": "unavailable",
            "session": session,
            "refresh_seconds": int(scheduler.get("refresh_seconds") or 60),
            "evidence_boundary": boundary,
            "manual_verification_status": "not_applicable",
        }

    checked_at = now or datetime.now(SHANGHAI_TZ)
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=SHANGHAI_TZ)
    source_event_time = raw.get("source_event_time")
    if isinstance(source_event_time, datetime) and source_event_time.tzinfo is None:
        source_event_time = source_event_time.replace(tzinfo=SHANGHAI_TZ)
    age_seconds = (
        max(0.0, (checked_at - source_event_time).total_seconds())
        if isinstance(source_event_time, datetime)
        else None
    )
    same_trade_date = raw["trade_date"] == checked_at.date()
    stale = (
        not same_trade_date
        or source_event_time is None
        or (session == "open" and age_seconds is not None and age_seconds > 5)
    )
    ohlc_complete = all(
        raw.get(field) is not None for field in ("open", "high", "low", "price")
    )
    volume = Decimal(raw["volume"])
    amount = Decimal(raw["amount"])
    vwap = (
        (amount / volume).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        if volume > ZERO
        else None
    )
    return {
        "status": "stale" if stale else "ready",
        "session": session,
        "trade_date": raw["trade_date"],
        "authority_date": raw["authority_date"],
        "captured_at": raw["captured_at"],
        "source_event_time": raw.get("source_event_time"),
        "received_at": raw.get("received_at"),
        "freshness_status": (
            "stale" if stale and source_event_time is not None else raw["freshness_status"]
        ),
        "transport_latency_ms": raw.get("transport_latency_ms"),
        "open": raw.get("open"),
        "high": raw.get("high"),
        "low": raw.get("low"),
        "price": raw["price"],
        "previous_close": raw["previous_close"],
        "pct_change": raw["pct_change"],
        "volume": raw["volume"],
        "amount": raw["amount"],
        "vwap": vwap,
        "up_limit": raw.get("up_limit"),
        "down_limit": raw.get("down_limit"),
        "limit_source": raw.get("limit_source"),
        "ohlc_complete": ohlc_complete,
        "source": raw["source"],
        "quality_status": raw["quality_status"],
        "coverage_ratio": raw["coverage_ratio"],
        "capture_skew_ms": raw["capture_skew_ms"],
        "duration_ms": raw["duration_ms"],
        "age_seconds": int(age_seconds) if age_seconds is not None else None,
        "refresh_seconds": int(scheduler.get("refresh_seconds") or 60),
        "evidence_boundary": boundary,
        "manual_verification_status": (
            "confirmed"
            if raw.get("manual_verification_status") == "confirmed"
            else ("pending" if session == "closed" else "not_applicable")
        ),
        "manual_verified_at": raw.get("manual_verified_at"),
        "manual_verified_by": raw.get("manual_verified_by"),
    }


def build_intraday_market_payload(
    raw: dict[str, Any],
    scheduler: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    latest = raw.get("latest")
    latest_attempt = raw.get("latest_attempt")
    stability = raw.get("stability")
    boundary = (
        "分钟级盘中参考层使用通达信分批快照；逐证券同时披露来源事件时间与接收时间，"
        "来源时间缺失即标记未验证，不冒充交易所时间戳。温度仅覆盖广度、收益中位数和下跌压力70%权重，"
        "不生成交易指令，也不覆盖收盘权威层。"
    )
    if latest is None:
        return {
            "status": "unavailable",
            "latest_attempt": latest_attempt,
            "stability": stability,
            "scheduler": scheduler,
            "evidence_boundary": boundary,
        }

    checked_at = now or datetime.now(SHANGHAI_TZ)
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=SHANGHAI_TZ)
    captured_at = latest["captured_at"]
    if captured_at.tzinfo is None:
        captured_at = captured_at.replace(tzinfo=SHANGHAI_TZ)
    age_seconds = max(0.0, (checked_at - captured_at).total_seconds())
    # A historical snapshot is stale in every market session.  The previous
    # implementation only applied the trade-date check while the wall clock
    # looked open, so a Friday snapshot could be reported as ready on a
    # weekend or holiday whose clock happened to be inside trading hours.
    market_session = str(scheduler.get("market_session") or "closed")
    stale = (
        latest["trade_date"] != checked_at.date()
        or market_session not in {"open", "lunch"}
        or (market_session == "open" and age_seconds > 180)
    )

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for quote in raw.get("quotes") or []:
        grouped[str(quote.get("industry") or "未分类")].append(dict(quote))
    industries: list[dict[str, Any]] = []
    for industry, stocks in grouped.items():
        stocks.sort(key=lambda item: Decimal(item["amount"]), reverse=True)
        industries.append(
            {
                "name": industry,
                "stock_count": len(stocks),
                "amount": sum((Decimal(item["amount"]) for item in stocks), ZERO),
                "circulating_market_value": sum(
                    (
                        Decimal(item["prior_circulating_market_value"])
                        for item in stocks
                    ),
                    ZERO,
                ),
                "stocks": [
                    {
                        "ts_code": item["ts_code"],
                        "name": item["name"],
                        "close": item["price"],
                        "pct_change": item["pct_change"],
                        "amount": item["amount"],
                        "circulating_market_value": item[
                            "prior_circulating_market_value"
                        ],
                    }
                    for item in stocks
                ],
            }
        )
    industries.sort(key=lambda item: Decimal(item["amount"]), reverse=True)
    unclassified = next(
        (item["stock_count"] for item in industries if item["name"] == "未分类"),
        0,
    )
    gate_evidence = dict(latest.get("gate_evidence") or {})
    source_event_time_count = int(gate_evidence.get("source_event_time_count") or 0)
    realtime_evidence_count = int(gate_evidence.get("realtime_evidence_count") or 0)
    timestamp_verification_ratio = (
        Decimal(source_event_time_count) / Decimal(latest["valid_security_count"])
        if int(latest["valid_security_count"]) > 0
        else ZERO
    ).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    snapshot = {
        "run_id": latest["snapshot_run_id"],
        "trade_date": latest["trade_date"],
        "authority_date": latest["authority_date"],
        "captured_at": latest["captured_at"],
        "capture_started_at": latest["capture_started_at"],
        "capture_completed_at": latest["capture_completed_at"],
        "expected_security_count": latest["expected_security_count"],
        "received_security_count": latest["received_security_count"],
        "valid_security_count": latest["valid_security_count"],
        "coverage_ratio": latest["coverage_ratio"],
        "minimum_industry_coverage": latest["minimum_industry_coverage"],
        "capture_skew_ms": latest["capture_skew_ms"],
        "duration_ms": latest["duration_ms"],
        "batch_count": latest["batch_count"],
        "source_event_time_count": source_event_time_count,
        "realtime_evidence_count": realtime_evidence_count,
        "timestamp_verification_ratio": timestamp_verification_ratio,
        "timestamp_evidence_status": (
            "verified"
            if source_event_time_count == int(latest["valid_security_count"])
            and source_event_time_count > 0
            else ("partial" if source_event_time_count > 0 else "unverified")
        ),
    }
    heatmap = {
        "trade_date": latest["trade_date"],
        "latest_price_date": latest["trade_date"],
        "latest_size_date": latest["authority_date"],
        "latest_inputs_aligned": latest["trade_date"] == latest["authority_date"],
        "stock_count": sum(item["stock_count"] for item in industries),
        "industry_count": len(industries),
        "unclassified_stock_count": unclassified,
        "price_sources": ["tdx-intraday-shadow"],
        "size_sources": ["postgresql-prior-authority"],
        "industries": industries,
    }
    regime = {
        "calculation_status": latest["calculation_status"],
        "temperature_score": latest["temperature_score"],
        "temperature_label": latest["temperature_label"],
        "score_coverage": latest["score_coverage"],
        "stock_count": latest["stock_count"],
        "advancers": latest["advancers"],
        "decliners": latest["decliners"],
        "flat": latest["flat"],
        "median_pct_change": latest["median_pct_change"],
        "total_amount": latest["total_amount"],
        "top10_amount_share": latest["top10_amount_share"],
        "amount_hhi": latest["amount_hhi"],
        "downside_ratio": latest["downside_ratio"],
        "components": latest["components"],
        "history": raw.get("history") or [],
    }
    return {
        "status": "stale" if stale else "ready",
        "snapshot": snapshot,
        "heatmap": heatmap,
        "regime": regime,
        "latest_attempt": latest_attempt,
        "stability": stability,
        "scheduler": scheduler,
        "evidence_boundary": boundary,
    }
