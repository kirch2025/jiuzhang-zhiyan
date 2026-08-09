from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from statistics import median
from time import monotonic
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .data_sources.base import DataSourceError, RawRow
from .data_sources.tdx import TdxAdapter
from .database import open_database
from .market_index_service import INDEX_UNIVERSE
from .migrations import apply_migrations

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
POC_CREATED_BY = "intraday-minute-poc-v1"
POC_LOCK_ID = 932_028_045
POC_SCOPE_LIMIT = 500
POC_CHUNK_SIZE = 100
POC_HISTORY_COUNT = 5
POC_SCAN_DEADLINE_SECONDS = 30.0
POC_MAX_BATCH_ATTEMPTS = 2
MIN_SECURITY_COVERAGE = Decimal("0.90")
MAX_READY_LATENCY_MS = 180_000
ZERO = Decimal("0")


class IntradayMinutePocError(RuntimeError):
    """Raised when the bounded minute PoC cannot produce governed evidence."""


def _decimal(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _series(row: RawRow, *names: str) -> list[Any]:
    for name in names:
        value = row.get(name)
        if isinstance(value, list):
            return value
    return []


def _event_time(date_value: Any, time_value: Any) -> datetime | None:
    digits = "".join(character for character in str(time_value or "") if character.isdigit())
    if len(digits) >= 13:
        return datetime.fromtimestamp(int(digits[:13]) / 1000, SHANGHAI_TZ)
    if len(digits) == 10 and digits.startswith(("1", "2")):
        return datetime.fromtimestamp(int(digits), SHANGHAI_TZ)
    date_digits = "".join(
        character for character in str(date_value or "") if character.isdigit()
    )
    if len(date_digits) < 8 or not digits:
        return None
    hhmmss = (
        digits[-4:].zfill(4) + "00"
        if len(digits) <= 4
        else digits[-6:].zfill(6)
    )
    try:
        parsed = datetime.strptime(date_digits[:8] + hhmmss, "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return parsed.replace(tzinfo=SHANGHAI_TZ)


def _inside_a_share_session(value: datetime) -> bool:
    local = value.timetz().replace(tzinfo=None)
    return time(9, 30) <= local <= time(11, 30) or time(13, 0) <= local <= time(15, 0)


def parse_tdx_minute_rows(
    ts_code: str,
    row: RawRow,
    received_at: datetime,
) -> tuple[list[dict[str, Any]], int]:
    if str(row.get("ErrorId", "0")) != "0":
        return [], 1
    dates = _series(row, "Date", "date")
    times = _series(row, "Time", "time")
    opens = _series(row, "Open", "open")
    highs = _series(row, "High", "high")
    lows = _series(row, "Low", "low")
    closes = _series(row, "Close", "close")
    volumes = _series(row, "Volume", "volume")
    amounts = _series(row, "Amount", "amount")
    record_count = max(
        (len(values) for values in (dates, times, opens, highs, lows, closes, volumes, amounts)),
        default=0,
    )
    parsed: dict[datetime, dict[str, Any]] = {}
    rejected = 0
    for index in range(record_count):
        try:
            event_at = _event_time(dates[index], times[index])
            open_price = _decimal(opens[index])
            high_price = _decimal(highs[index])
            low_price = _decimal(lows[index])
            close_price = _decimal(closes[index])
            raw_volume = _decimal(volumes[index])
            raw_amount = _decimal(amounts[index])
        except IndexError:
            rejected += 1
            continue
        if (
            event_at is None
            or event_at.date() != received_at.date()
            or not _inside_a_share_session(event_at)
            or event_at > received_at + timedelta(minutes=1)
            or any(value is None for value in (open_price, high_price, low_price, close_price))
            or raw_volume is None
            or raw_amount is None
            or raw_volume < ZERO
            or raw_amount < ZERO
        ):
            rejected += 1
            continue
        assert open_price is not None
        assert high_price is not None
        assert low_price is not None
        assert close_price is not None
        if (
            low_price <= ZERO
            or high_price < low_price
            or not low_price <= open_price <= high_price
            or not low_price <= close_price <= high_price
        ):
            rejected += 1
            continue
        bucket_start = event_at.replace(second=0, microsecond=0)
        parsed[bucket_start] = {
            "ts_code": ts_code,
            "bucket_start": bucket_start,
            "trade_date": bucket_start.date(),
            "open": open_price,
            "high": high_price,
            "low": low_price,
            "close": close_price,
            "raw_volume": raw_volume,
            "raw_amount": raw_amount,
            "source_event_time": event_at,
            "received_at": received_at,
            "known_at": max(event_at, received_at),
            "is_final": bucket_start + timedelta(minutes=1) <= received_at,
        }
    return list(parsed.values()), rejected


def infer_tdx_units(rows: list[dict[str, Any]]) -> dict[str, Any]:
    index_codes = {code for code, _ in INDEX_UNIVERSE}
    candidates = [
        row
        for row in rows
        if row["ts_code"] not in index_codes
        and row["raw_volume"] > ZERO
        and row["raw_amount"] > ZERO
        and row["close"] > ZERO
    ]
    if not candidates:
        raise IntradayMinutePocError("分钟行情缺少可用于核验量额单位的正成交股票样本")
    options = (
        (Decimal("1"), Decimal("1"), "share_cny"),
        (Decimal("1"), Decimal("10000"), "share_10k_cny"),
        (Decimal("100"), Decimal("1"), "lot_cny"),
        (Decimal("100"), Decimal("10000"), "lot_10k_cny"),
    )
    ranked: list[tuple[float, Decimal, Decimal, str, Decimal]] = []
    for volume_scale, amount_scale, label in options:
        ratios = [
            row["raw_amount"] * amount_scale
            / (row["close"] * row["raw_volume"] * volume_scale)
            for row in candidates
        ]
        median_ratio = Decimal(str(median(float(value) for value in ratios)))
        ranked.append(
            (
                abs(float(median_ratio - Decimal("1"))),
                volume_scale,
                amount_scale,
                label,
                median_ratio,
            )
        )
    _, volume_scale, amount_scale, label, median_ratio = min(ranked)
    if not Decimal("0.70") <= median_ratio <= Decimal("1.30"):
        raise IntradayMinutePocError(
            f"分钟量额单位无法通过价量一致性核验，中位比率={median_ratio:.4f}"
        )
    return {
        "volume_scale": volume_scale,
        "amount_scale": amount_scale,
        "unit_contract": label,
        "median_price_volume_ratio": median_ratio.quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        ),
        "evidence_row_count": len(candidates),
    }


class IntradayMinutePocService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        adapter: TdxAdapter | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.adapter = adapter or TdxAdapter(timeout_seconds=5.0)

    def rebuild_subscriptions(self, now: datetime | None = None) -> dict[str, Any]:
        effective_at = now or datetime.now(SHANGHAI_TZ)
        if effective_at.tzinfo is None:
            effective_at = effective_at.replace(tzinfo=SHANGHAI_TZ)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(%s) as acquired", (POC_LOCK_ID,)
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise IntradayMinutePocError("一分钟PoC订阅或采集正在运行")
            try:
                rows: list[tuple[str, str, int, str | None]] = [
                    (code, "index", 10, None) for code, _ in INDEX_UNIVERSE
                ]
                broker = connection.execute(
                    """
                    select id, evaluation_end
                    from broker_execution_run
                    where status='succeeded' and readiness_passed=true
                    order by completed_at desc
                    limit 1
                    """
                ).fetchone()
                if broker is not None:
                    position_rows = connection.execute(
                        """
                        select ts_code
                        from broker_execution_position_daily
                        where run_id=%s and trade_date=%s
                          and share_quantity > 0
                        order by observable_weight desc nulls last, ts_code
                        limit 200
                        """,
                        (broker["id"], broker["evaluation_end"]),
                    ).fetchall()
                    rows.extend(
                        (str(row["ts_code"]), "position", 20, str(broker["id"]))
                        for row in position_rows
                    )
                screener = connection.execute(
                    """
                    select id, snapshot_id
                    from screener_evaluation_run
                    where status='succeeded'
                    order by created_at desc
                    limit 1
                    """
                ).fetchone()
                if screener is not None:
                    screener_rows = connection.execute(
                        """
                        select ts_code
                        from screener_evaluation_result
                        where run_id=%s
                        order by rank
                        limit 200
                        """,
                        (screener["id"],),
                    ).fetchall()
                    rows.extend(
                        (
                            str(row["ts_code"]),
                            "screener_top",
                            100,
                            str(screener["snapshot_id"]),
                        )
                        for row in screener_rows
                    )
                unique_codes = {row[0] for row in rows}
                if len(unique_codes) > POC_SCOPE_LIMIT:
                    raise IntradayMinutePocError("一分钟PoC唯一证券数超过500只硬上限")
                connection.execute(
                    """
                    update intraday_subscription
                    set active_until=%s, updated_at=clock_timestamp()
                    where created_by=%s and active_until is null
                    """,
                    (effective_at, POC_CREATED_BY),
                )
                for code, scope, priority, snapshot_id in rows:
                    connection.execute(
                        """
                        insert into intraday_subscription(
                            ts_code, scope, priority, source, active_from,
                            active_until, research_snapshot_id, created_by
                        ) values (%s, %s, %s, 'tdx', %s, null, %s, %s)
                        on conflict(ts_code, scope) do update set
                            priority=excluded.priority,
                            source=excluded.source,
                            active_from=excluded.active_from,
                            active_until=null,
                            research_snapshot_id=excluded.research_snapshot_id,
                            created_by=excluded.created_by,
                            updated_at=clock_timestamp()
                        """,
                        (code, scope, priority, effective_at, snapshot_id, POC_CREATED_BY),
                    )
                connection.commit()
                counts: dict[str, int] = defaultdict(int)
                for _, scope, _, _ in rows:
                    counts[scope] += 1
                return {
                    "active_unique_security_count": len(unique_codes),
                    "subscription_row_count": len(rows),
                    "scope_counts": dict(counts),
                    "automatic_ingestion_enabled": False,
                }
            finally:
                connection.execute("select pg_advisory_unlock(%s)", (POC_LOCK_ID,))
                connection.commit()

    def collect_once(self, now: datetime | None = None) -> UUID:
        started_at = now or datetime.now(SHANGHAI_TZ)
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=SHANGHAI_TZ)
        if not _inside_a_share_session(started_at):
            raise IntradayMinutePocError("一分钟PoC只允许在A股连续竞价时段手动执行")
        run_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(%s) as acquired", (POC_LOCK_ID,)
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise IntradayMinutePocError("一分钟PoC订阅或采集正在运行")
            try:
                is_open = connection.execute(
                    """
                    select exists(
                        select 1 from trade_calendar
                        where exchange='SSE' and cal_date=%s and is_open=true
                    ) as is_open
                    """,
                    (started_at.date(),),
                ).fetchone()
                if not is_open or not bool(is_open["is_open"]):
                    raise IntradayMinutePocError("当前日期不是开放交易日")
                subscription_rows = connection.execute(
                    """
                    select ts_code, min(priority)::integer as priority
                    from intraday_subscription
                    where active_from<=%s
                      and (active_until is null or active_until>%s)
                    group by ts_code
                    order by priority, ts_code
                    limit 501
                    """,
                    (started_at, started_at),
                ).fetchall()
                codes = [str(row["ts_code"]) for row in subscription_rows]
                if not codes:
                    raise IntradayMinutePocError("一分钟PoC没有激活的订阅证券")
                if len(codes) > POC_SCOPE_LIMIT:
                    raise IntradayMinutePocError("一分钟PoC订阅超过500只硬上限")
                connection.execute(
                    """
                    insert into intraday_ingest_run(
                        id, source, dataset, trade_date, status,
                        requested_security_count, started_at, heartbeat_at,
                        metrics
                    ) values (
                        %s, 'tdx', 'minute_bar', %s, 'running', %s,
                        %s, %s, %s
                    )
                    """,
                    (
                        run_id,
                        started_at.date(),
                        len(codes),
                        started_at,
                        started_at,
                        Jsonb(
                            {
                                "period": "1m",
                                "history_count": POC_HISTORY_COUNT,
                                "automatic_ingestion_enabled": False,
                                "scope_limit": POC_SCOPE_LIMIT,
                            }
                        ),
                    ),
                )
                connection.commit()
                try:
                    result = self._fetch_and_write(connection, run_id, codes, started_at)
                except Exception as exc:
                    connection.rollback()
                    connection.execute(
                        """
                        update intraday_ingest_run
                        set status='failed', completed_at=clock_timestamp(),
                            heartbeat_at=clock_timestamp(), error_summary=%s
                        where id=%s
                        """,
                        (str(exc)[:1000], run_id),
                    )
                    connection.commit()
                    raise
                return result
            finally:
                # A failed statement leaves psycopg's transaction aborted.  Roll it
                # back before releasing the session advisory lock so that the
                # original domain error is not hidden by InFailedSqlTransaction.
                connection.rollback()
                connection.execute("select pg_advisory_unlock(%s)", (POC_LOCK_ID,))
                connection.commit()

    def _fetch_and_write(
        self,
        connection: Any,
        run_id: UUID,
        codes: list[str],
        started_at: datetime,
    ) -> UUID:
        scan_started = monotonic()
        all_rows: list[dict[str, Any]] = []
        rejected = 0
        batch_retry_count = 0
        returned_codes: set[str] = set()
        for offset in range(0, len(codes), POC_CHUNK_SIZE):
            if monotonic() - scan_started >= POC_SCAN_DEADLINE_SECONDS:
                raise IntradayMinutePocError("一分钟PoC采集超过30秒硬时限")
            batch = codes[offset : offset + POC_CHUNK_SIZE]
            payload: dict[str, RawRow] | None = None
            for attempt in range(POC_MAX_BATCH_ATTEMPTS):
                try:
                    payload = self.adapter.fetch_market_data(
                        batch,
                        period="1m",
                        count=POC_HISTORY_COUNT,
                        field_list=[
                            "Date", "Time", "Open", "High", "Low",
                            "Close", "Volume", "Amount",
                        ],
                    )
                    break
                except DataSourceError:
                    if attempt + 1 >= POC_MAX_BATCH_ATTEMPTS:
                        raise
                    batch_retry_count += 1
            received_at = datetime.now(SHANGHAI_TZ)
            for code, row in (payload or {}).items():
                parsed, rejected_count = parse_tdx_minute_rows(code, row, received_at)
                rejected += rejected_count
                if parsed:
                    returned_codes.add(code)
                    all_rows.extend(parsed)
        if not all_rows:
            raise IntradayMinutePocError(
                "通达信1m接口未返回当日分钟K线；需在开放时段确认订阅或本地缓存能力"
            )
        units = infer_tdx_units(all_rows)
        volume_scale = units["volume_scale"]
        amount_scale = units["amount_scale"]
        keys = {(row["ts_code"], row["bucket_start"]) for row in all_rows}
        existing: set[tuple[str, datetime]] = set()
        if keys:
            existing_rows = connection.execute(
                """
                select ts_code, bucket_start
                from intraday_minute_bar
                where source='tdx' and trade_date=%s
                  and ts_code=any(%s)
                  and bucket_start between %s and %s
                """,
                (
                    started_at.date(),
                    sorted({code for code, _ in keys}),
                    min(bucket for _, bucket in keys),
                    max(bucket for _, bucket in keys),
                ),
            ).fetchall()
            existing = {
                (str(row["ts_code"]), row["bucket_start"])
                for row in existing_rows
                if (str(row["ts_code"]), row["bucket_start"]) in keys
            }
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into intraday_minute_bar(
                    ts_code, bucket_start, trade_date, source,
                    open, high, low, close, volume, amount, quote_count,
                    source_event_time, received_at, known_at, is_final,
                    revision, quality_status, ingest_run_id
                ) values (
                    %s, %s, %s, 'tdx', %s, %s, %s, %s, %s, %s, 0,
                    %s, %s, %s, %s, 1, 'valid', %s
                )
                on conflict(ts_code, bucket_start, source) do update set
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close, volume=excluded.volume,
                    amount=excluded.amount,
                    source_event_time=excluded.source_event_time,
                    received_at=excluded.received_at,
                    known_at=excluded.known_at,
                    is_final=excluded.is_final,
                    revision=intraday_minute_bar.revision + 1,
                    quality_status=excluded.quality_status,
                    ingest_run_id=excluded.ingest_run_id,
                    updated_at=clock_timestamp()
                where excluded.known_at >= intraday_minute_bar.known_at
                """,
                [
                    (
                        row["ts_code"], row["bucket_start"], row["trade_date"],
                        row["open"], row["high"], row["low"], row["close"],
                        row["raw_volume"] * volume_scale,
                        row["raw_amount"] * amount_scale,
                        row["source_event_time"], row["received_at"], row["known_at"],
                        row["is_final"], run_id,
                    )
                    for row in all_rows
                ],
            )
        coverage = (Decimal(len(returned_codes)) / Decimal(len(codes))).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )
        max_latency_ms = max(
            int((row["known_at"] - row["source_event_time"]).total_seconds() * 1000)
            for row in all_rows
        )
        status = (
            "succeeded"
            if coverage >= MIN_SECURITY_COVERAGE and max_latency_ms <= MAX_READY_LATENCY_MS
            else "partial"
        )
        completed_at = datetime.now(SHANGHAI_TZ)
        metrics = {
            "security_coverage": str(coverage),
            "returned_security_count": len(returned_codes),
            "batch_retry_count": batch_retry_count,
            "scan_duration_ms": int((monotonic() - scan_started) * 1000),
            "unit_contract": units["unit_contract"],
            "volume_scale": str(volume_scale),
            "amount_scale": str(amount_scale),
            "median_price_volume_ratio": str(units["median_price_volume_ratio"]),
            "unit_evidence_row_count": units["evidence_row_count"],
            "minimum_security_coverage": str(MIN_SECURITY_COVERAGE),
            "maximum_ready_latency_ms": MAX_READY_LATENCY_MS,
            "automatic_ingestion_enabled": False,
        }
        connection.execute(
            """
            update intraday_ingest_run
            set status=%s, received_record_count=%s,
                written_record_count=%s, rejected_record_count=%s,
                duplicate_record_count=%s, max_latency_ms=%s,
                completed_at=%s, heartbeat_at=%s, metrics=%s,
                error_summary=%s
            where id=%s
            """,
            (
                status,
                len(all_rows) + rejected,
                len(all_rows),
                rejected,
                len(existing),
                max_latency_ms,
                completed_at,
                completed_at,
                Jsonb(metrics),
                None if status == "succeeded" else "一分钟PoC质量门禁未完全通过",
                run_id,
            ),
        )
        connection.commit()
        return run_id

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                "select * from intraday_ingest_run where id=%s", (run_id,)
            ).fetchone()
            return dict(row) if row is not None else None
