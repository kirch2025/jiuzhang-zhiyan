from datetime import UTC, datetime
from threading import Lock
from time import monotonic, perf_counter

from .config_store import EncryptedBootstrapStore
from .data_sources.base import DataSourceError
from .data_sources.tdx import TdxAdapter
from .schemas import TdxConnectivityState


class TdxConnectivityService:
    """Run a cached, read-only probe against the local TDX market-data collector."""

    def __init__(
        self,
        adapter: TdxAdapter | None = None,
        *,
        cache_ttl_seconds: float = 60.0,
        diagnostic_symbol: str = "000001.SZ",
    ) -> None:
        self._adapter = adapter or TdxAdapter()
        self._cache_ttl_seconds = cache_ttl_seconds
        self._diagnostic_symbol = diagnostic_symbol
        self._cache_key: str | None = None
        self._cache_deadline = 0.0
        self._cached: TdxConnectivityState | None = None
        self._lock = Lock()

    def check(self, store: EncryptedBootstrapStore) -> TdxConnectivityState:
        state = store.data_sources_state()
        checked_at = datetime.now(UTC)
        if not state.configured or not state.tdx_access_key_configured:
            return TdxConnectivityState(
                configured=False,
                status="unconfigured",
                message="通达信数据源尚未配置",
                checked_at=checked_at,
            )

        cache_key = state.updated_at or "configured"
        with self._lock:
            if (
                self._cached is not None
                and self._cache_key == cache_key
                and monotonic() < self._cache_deadline
            ):
                return self._cached

            started_at = perf_counter()
            try:
                rows = self._adapter.fetch_latest_daily([self._diagnostic_symbol])
                if self._diagnostic_symbol not in rows:
                    raise DataSourceError("通达信本地行情响应未包含探测证券")
                result = TdxConnectivityState(
                    configured=True,
                    status="ok",
                    message="通达信本地行情采集器通信正常",
                    checked_at=checked_at,
                    latency_ms=round((perf_counter() - started_at) * 1000),
                )
            except DataSourceError:
                result = TdxConnectivityState(
                    configured=True,
                    status="error",
                    message="通达信本地行情采集器通信异常",
                    checked_at=checked_at,
                    latency_ms=round((perf_counter() - started_at) * 1000),
                )

            self._cache_key = cache_key
            self._cache_deadline = monotonic() + self._cache_ttl_seconds
            self._cached = result
            return result
