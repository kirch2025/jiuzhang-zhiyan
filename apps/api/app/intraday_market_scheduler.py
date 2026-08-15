from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, time
from threading import Event, Lock, Thread
from time import monotonic
from typing import Any, Literal
from zoneinfo import ZoneInfo

from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .data_repository import DataRepository
from .database import DatabaseUnavailableError, open_database
from .intraday_market_service import (
    IntradayMarketError,
    IntradayMarketShadowService,
)
from .migrations import MigrationError, apply_migrations
from .runtime_policy import (
    INTRADAY_FAILURE_COOLDOWN_SECONDS,
    INTRADAY_FULL_MARKET_REFRESH_SECONDS,
)

logger = logging.getLogger(__name__)
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
REFRESH_SECONDS = INTRADAY_FULL_MARKET_REFRESH_SECONDS
FAILURE_COOLDOWN_SECONDS = INTRADAY_FAILURE_COOLDOWN_SECONDS
MarketSession = Literal["preopen", "open", "lunch", "closed"]


def market_session(now: datetime) -> MarketSession:
    local_time = now.timetz().replace(tzinfo=None)
    if local_time < time(9, 15):
        return "closed"
    if local_time < time(9, 30):
        return "preopen"
    if time(9, 30) <= local_time < time(11, 30):
        return "open"
    if time(11, 30) <= local_time < time(13, 0):
        return "lunch"
    if time(13, 0) <= local_time < time(15, 0):
        return "open"
    return "closed"


class IntradayMarketScheduler:
    def __init__(
        self,
        store_factory: Callable[[], EncryptedBootstrapStore],
        *,
        refresh_seconds: float = REFRESH_SECONDS,
        failure_cooldown_seconds: float = FAILURE_COOLDOWN_SECONDS,
    ) -> None:
        self._store_factory = store_factory
        self._refresh_seconds = refresh_seconds
        self._failure_cooldown_seconds = failure_cooldown_seconds
        self._stop = Event()
        self._wake = Event()
        self._state_lock = Lock()
        self._run_lock = Lock()
        self._thread: Thread | None = None
        self._runtime: dict[str, Any] = {
            "last_check_at": None,
            "last_success_at": None,
            "last_run_id": None,
            "last_decision": "分钟级盘中参考调度尚未启动",
            "last_error": None,
            "market_session": "closed",
        }

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._wake.clear()
        self._thread = Thread(
            target=self._loop,
            name="jiuzhang-intraday-market-shadow",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def wake(self) -> None:
        self._wake.set()

    def snapshot(self) -> dict[str, Any]:
        with self._state_lock:
            state = dict(self._runtime)
        state["scheduler_running"] = self.running
        state["refresh_seconds"] = int(self._refresh_seconds)
        state["failure_cooldown_seconds"] = int(self._failure_cooldown_seconds)
        return state

    def _update(self, **values: Any) -> None:
        with self._state_lock:
            self._runtime.update(values)

    def _loop(self) -> None:
        while not self._stop.is_set():
            cycle_started = monotonic()
            delay = self.run_once()
            remaining = max(0.0, delay - (monotonic() - cycle_started))
            self._wake.wait(remaining)
            self._wake.clear()

    def run_once(self, now: datetime | None = None) -> float:
        if not self._run_lock.acquire(blocking=False):
            return self._refresh_seconds
        try:
            return self._run_once(now)
        finally:
            self._run_lock.release()

    def _run_once(self, now: datetime | None = None) -> float:
        checked_at = now or datetime.now(SHANGHAI_TZ)
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=SHANGHAI_TZ)
        session = market_session(checked_at)
        self._update(
            last_check_at=checked_at,
            market_session=session,
            last_error=None,
        )
        if session == "closed":
            self._update(last_decision="非盘中采集时段，保留收盘权威层")
            return self._refresh_seconds
        try:
            store = self._store_factory()
            with open_database(store) as connection:
                apply_migrations(connection)
                is_open = bool(
                    DataRepository(connection).open_trade_dates(
                        checked_at.date(),
                        checked_at.date(),
                    )
                )
            if not is_open:
                self._update(
                    market_session="closed",
                    last_decision="今日不是开放交易日，按闭市口径展示",
                )
                return self._refresh_seconds
            if session != "open":
                decisions = {
                    "preopen": "09:15—09:25集合竞价观察，09:25—09:30冻结等待开盘",
                    "lunch": "午间休市，冻结当日最后合格快照",
                }
                self._update(last_decision=decisions[session])
                return self._refresh_seconds
            run_id = IntradayMarketShadowService(store=store).refresh(checked_at)
            completed = datetime.now(SHANGHAI_TZ)
            self._update(
                last_success_at=completed,
                last_run_id=run_id,
                last_decision="分钟级全市场盘中快照已通过门禁",
                last_error=None,
            )
            return self._refresh_seconds
        except (
            ConfigStoreError,
            DatabaseUnavailableError,
            MigrationError,
            IntradayMarketError,
            ValueError,
        ) as exc:
            logger.warning("Intraday market shadow refresh failed: %s", exc)
            self._update(
                last_decision="盘中快照失败关闭，进入5分钟冷却",
                last_error=str(exc),
            )
            return self._failure_cooldown_seconds
        except Exception as exc:
            logger.exception("Unexpected intraday market shadow failure")
            self._update(
                last_decision="盘中快照发生未预期错误，进入5分钟冷却",
                last_error=str(exc),
            )
            return self._failure_cooldown_seconds


intraday_market_scheduler = IntradayMarketScheduler(EncryptedBootstrapStore)
