from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .data_repository import DataRepository
from .data_sources.base import DataSourceError
from .data_sources.tushare import TushareAdapter
from .database import DatabaseUnavailableError, open_database
from .migrations import MigrationError, apply_migrations
from .schemas import (
    SecurityChipDistributionPoint,
    SecurityChipDistributionState,
    SecurityChipHistoryState,
)

FOUR_DECIMALS = Decimal("0.0001")
ZERO = Decimal("0")
TRANSIENT_SUPPLIER_RETRY_DELAY = timedelta(minutes=5)
CONFIGURATION_RETRY_DELAY = timedelta(hours=2)


class SecurityChipError(RuntimeError):
    """Raised when governed supplier chip evidence cannot be produced."""


def unavailable_retry_after(
    reason: str | None,
    *,
    checked_at: datetime | None = None,
) -> datetime:
    """Keep transient supplier failures recoverable without hammering the API."""
    normalized = (reason or "").lower()
    transient_markers = (
        "connecterror",
        "connectionerror",
        "network",
        "remoteprotocolerror",
        "timeout",
    )
    delay = (
        TRANSIENT_SUPPLIER_RETRY_DELAY
        if any(marker in normalized for marker in transient_markers)
        else CONFIGURATION_RETRY_DELAY
    )
    return (checked_at or datetime.now(UTC)) + delay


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


def _cached_state(row: dict[str, Any]) -> SecurityChipDistributionState:
    return SecurityChipDistributionState(
        status=row["status"],
        ts_code=row["ts_code"],
        requested_cutoff=row["requested_cutoff"],
        trade_date=row["trade_date"] if row["status"] == "ready" else None,
        source=row["source"],
        availability_scope=row["availability_scope"],
        model_estimate=row["model_estimate"],
        algorithm_version=row["algorithm_version"],
        historical_low=row["historical_low"],
        historical_high=row["historical_high"],
        cost_5pct=row["cost_5pct"],
        cost_15pct=row["cost_15pct"],
        cost_50pct=row["cost_50pct"],
        cost_85pct=row["cost_85pct"],
        cost_95pct=row["cost_95pct"],
        weighted_average=row["weighted_average"],
        winner_rate=row["winner_rate"],
        distribution=[
            SecurityChipDistributionPoint(price=item["price"], percent=item["percent"])
            for item in row.get("distribution", [])
        ],
        unavailable_reason=row["unavailable_reason"],
        evidence_boundary=row["evidence_boundary"],
    )


def build_security_chip_history_state(
    ts_code: str,
    requested_cutoff: date,
    requested_dates: list[date],
    states: list[SecurityChipDistributionState],
) -> SecurityChipHistoryState:
    ready = sorted(
        (state for state in states if state.status == "ready" and state.trade_date),
        key=lambda state: state.trade_date or date.min,
    )
    ready_dates = {state.trade_date for state in ready}
    missing_dates = [item for item in requested_dates if item not in ready_dates]
    status: Literal["ready", "partial", "unavailable"] = (
        "ready" if ready and not missing_dates else "partial" if ready else "unavailable"
    )
    return SecurityChipHistoryState(
        status=status,
        ts_code=ts_code,
        requested_cutoff=requested_cutoff,
        requested_window=len(requested_dates),
        available_count=len(ready),
        missing_dates=missing_dates,
        snapshots=ready,
        evidence_boundary=(
            "历史轨迹仅连接Tushare逐交易日三角分布模型缓存；缺失交易日保持缺口，"
            "不插值、不使用未来数据补齐，也不改变LightGBM、评级或交易门禁。"
        ),
    )


def fetch_security_chip_history(
    store: EncryptedBootstrapStore,
    ts_code: str,
    requested_cutoff: date,
    window: int = 20,
) -> SecurityChipHistoryState:
    bounded_window = max(1, min(window, 20))
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            requested_dates = repository.security_recent_trade_dates(
                ts_code, requested_cutoff, bounded_window
            )
            cached_dates = repository.security_chip_cached_dates(ts_code, requested_dates)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise SecurityChipError(str(exc)) from exc
    if not requested_dates:
        return build_security_chip_history_state(ts_code, requested_cutoff, [], [])

    missing = [item for item in requested_dates if item not in cached_dates]
    if missing:
        try:
            config = store.raw_data_sources()
        except ConfigStoreError as exc:
            raise SecurityChipError(str(exc)) from exc
        if config is not None and config.get("tushare_token"):
            adapter = TushareAdapter(str(config["tushare_token"]))
            performance_rows: list[dict[str, Any]] = []
            distribution_rows: list[dict[str, Any]] = []
            supplier_error: str | None = None
            try:
                performance_rows = adapter.fetch_chip_performance_range(
                    ts_code, min(missing), max(missing)
                )
                distribution_rows = adapter.fetch_chip_distribution_range(
                    ts_code, min(missing), max(missing)
                )
            except DataSourceError as exc:
                supplier_error = str(exc)
            try:
                with open_database(store) as connection:
                    apply_migrations(connection)
                    repository = DataRepository(connection)
                    job_id = repository.create_job(
                        "security_chip_history_sync",
                        {
                            "ts_code": ts_code,
                            "requested_cutoff": requested_cutoff,
                            "requested_window": bounded_window,
                        },
                    )
                    repository.mark_job_running(job_id)
                    batch_id = repository.create_batch(
                        job_id=job_id,
                        source="tushare",
                        dataset="security_chip_history",
                        mode="pit_cache",
                        requested_start=min(missing),
                        requested_end=max(missing),
                    )
                    repository.store_raw_rows(
                        batch_id, "tushare", "security_chip_performance",
                        performance_rows, ("ts_code", "trade_date"),
                    )
                    repository.store_raw_rows(
                        batch_id, "tushare", "security_chip_distribution",
                        distribution_rows, ("ts_code", "trade_date", "price"),
                    )
                    accepted = 0
                    for trade_date in missing:
                        state = unavailable_chip_state(
                            ts_code,
                            trade_date,
                            supplier_error or "Tushare Token尚未配置",
                        ) if supplier_error or config is None else build_security_chip_state(
                            ts_code, trade_date, performance_rows, distribution_rows
                        )
                        if state.status == "ready":
                            accepted += 1
                        repository.upsert_security_chip_state(
                            state,
                            batch_id,
                            retry_after=(
                                unavailable_retry_after(state.unavailable_reason)
                                if state.status == "unavailable" else None
                            ),
                        )
                    batch_status = "succeeded" if accepted == len(missing) else "partial"
                    repository.complete_batch(
                        batch_id,
                        status=batch_status,
                        row_count=len(performance_rows) + len(distribution_rows),
                        accepted_count=accepted,
                        rejected_count=len(missing) - accepted,
                        metadata={"requested_dates": missing, "supplier_error": supplier_error},
                        error_message=supplier_error,
                    )
                    repository.complete_job(
                        job_id,
                        batch_status,
                        {"accepted_dates": accepted, "requested_dates": len(missing)},
                        supplier_error,
                    )
            except (DatabaseUnavailableError, MigrationError) as exc:
                raise SecurityChipError(str(exc)) from exc
        else:
            try:
                with open_database(store) as connection:
                    apply_migrations(connection)
                    repository = DataRepository(connection)
                    job_id = repository.create_job(
                        "security_chip_history_sync",
                        {
                            "ts_code": ts_code,
                            "requested_cutoff": requested_cutoff,
                            "requested_window": bounded_window,
                        },
                    )
                    repository.mark_job_running(job_id)
                    batch_id = repository.create_batch(
                        job_id=job_id,
                        source="tushare",
                        dataset="security_chip_history",
                        mode="pit_cache",
                        requested_start=min(missing),
                        requested_end=max(missing),
                    )
                    for trade_date in missing:
                        repository.upsert_security_chip_state(
                            unavailable_chip_state(ts_code, trade_date, "Tushare Token尚未配置"),
                            batch_id,
                            retry_after=unavailable_retry_after("Tushare Token尚未配置"),
                        )
                    repository.complete_batch(
                        batch_id,
                        status="partial",
                        row_count=0,
                        accepted_count=0,
                        rejected_count=len(missing),
                        metadata={"requested_dates": missing},
                        error_message="Tushare Token尚未配置",
                    )
                    repository.complete_job(
                        job_id,
                        "partial",
                        {"accepted_dates": 0, "requested_dates": len(missing)},
                        "Tushare Token尚未配置",
                    )
            except (DatabaseUnavailableError, MigrationError) as exc:
                raise SecurityChipError(str(exc)) from exc

    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            rows = DataRepository(connection).security_chip_history_rows(ts_code, requested_dates)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise SecurityChipError(str(exc)) from exc
    return build_security_chip_history_state(
        ts_code,
        requested_cutoff,
        requested_dates,
        [_cached_state(row) for row in rows],
    )
