from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

from .base import DataSourceError, RawRow


@dataclass(frozen=True)
class SourceAttempt:
    provider: str
    status: str
    latency_ms: int
    message: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "status": self.status,
            "latency_ms": self.latency_ms,
            "message": self.message,
        }


@dataclass(frozen=True)
class RoutedRows:
    source: str
    rows: list[RawRow]
    attempts: tuple[SourceAttempt, ...]
    priority: tuple[str, ...]

    @property
    def switched(self) -> bool:
        return any(attempt.status == "failed" for attempt in self.attempts)


class DataSourceFailoverError(DataSourceError):
    def __init__(self, dataset: str, attempts: tuple[SourceAttempt, ...]) -> None:
        self.dataset = dataset
        self.attempts = attempts
        providers = ", ".join(
            attempt.provider
            for attempt in attempts
            if attempt.status in {"failed", "circuit_open"}
        )
        attempt_texts = [
            f"{attempt.provider}:{attempt.status}({attempt.latency_ms}ms)"
            + (f":{attempt.message}" if attempt.message else "")
            for attempt in attempts
        ]
        details = "; ".join(attempt_texts) if attempt_texts else "no attempts"
        super().__init__(
            f"{dataset} 全部数据源失败，尝试路径={providers or '无可用数据源'}；{details}"
        )

    def detail_summary(self) -> str:
        return " | ".join(
            f"{attempt.provider} {attempt.status} {attempt.latency_ms}ms"
            + (f" - {attempt.message}" if attempt.message else "")
            for attempt in self.attempts
        ) or "no attempts"


class DataSourceRouter:
    """Capability-aware, fail-closed routing with per-job circuit breakers."""

    def __init__(
        self,
        priority: list[str],
        *,
        enabled: dict[str, bool] | None = None,
        failure_threshold: int = 1,
    ) -> None:
        self.priority = tuple(priority)
        self.enabled = enabled or {provider: True for provider in priority}
        self.failure_threshold = max(1, failure_threshold)
        self._consecutive_failures: dict[tuple[str, str], int] = {}

    def fetch(
        self,
        dataset: str,
        candidates: dict[str, Callable[[], list[RawRow]]],
        *,
        allow_empty: bool = False,
        validator: Callable[[list[RawRow]], None] | None = None,
    ) -> RoutedRows:
        attempts: list[SourceAttempt] = []
        for provider in self.priority:
            if not self.enabled.get(provider, True):
                attempts.append(SourceAttempt(provider, "disabled", 0))
                continue
            fetcher = candidates.get(provider)
            if fetcher is None:
                attempts.append(SourceAttempt(provider, "unsupported", 0))
                continue
            failure_key = (provider, dataset)
            if self._consecutive_failures.get(failure_key, 0) >= self.failure_threshold:
                attempts.append(SourceAttempt(provider, "circuit_open", 0))
                continue

            started = monotonic()
            try:
                rows = fetcher()
                if not rows and not allow_empty:
                    raise DataSourceError(f"{provider}返回空数据")
                if validator is not None:
                    validator(rows)
                latency_ms = round((monotonic() - started) * 1000)
                self._consecutive_failures[failure_key] = 0
                attempts.append(SourceAttempt(provider, "selected", latency_ms))
                return RoutedRows(provider, rows, tuple(attempts), self.priority)
            except Exception as exc:
                latency_ms = round((monotonic() - started) * 1000)
                self._consecutive_failures[failure_key] = (
                    self._consecutive_failures.get(failure_key, 0) + 1
                )
                attempts.append(
                    SourceAttempt(
                        provider,
                        "failed",
                        latency_ms,
                        self._safe_message(exc),
                    )
                )

        raise DataSourceFailoverError(dataset, tuple(attempts))

    @staticmethod
    def _safe_message(exc: Exception) -> str:
        message = " ".join(str(exc).split())[:180]
        return f"{type(exc).__name__}: {message}" if message else type(exc).__name__
