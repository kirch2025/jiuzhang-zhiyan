import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from math import ceil
from statistics import median
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .backtest_center_service import ENGINE_VERSION
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .short_backtest_service import ShortBacktestService

STABILITY_VERSION = "jz-fixed-window-stability-p2.2"
LOCK_NAME = "jiuzhang_backtest_stability_p2"
TARGET_TRADE_DAYS = 120
MIN_TRADE_DAYS = 60
MAX_WINDOWS = 14
WINDOW_RUNTIME_SECONDS = 10.0
BATCH_RUNTIME_SECONDS = 150.0
SCALE = Decimal("0.000000000001")


class BacktestStabilityError(RuntimeError):
    """Raised when fixed-parameter window evidence cannot be completed safely."""


@dataclass(frozen=True)
class StabilityWindow:
    period: str
    start_date: date
    end_date: date
    trade_days: int


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal | float) -> str:
    return str(_decimal(value).quantize(SCALE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class BacktestStabilityService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.short_service = ShortBacktestService(self.store)

    def plan(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            contract = self._contract(connection)
            windows = self._windows(connection, contract)
        return {
            "stability_version": STABILITY_VERSION,
            "train_end": contract["train_end"].isoformat(),
            "window_count": len(windows),
            "parameters_frozen": True,
            "windows": [
                {
                    "period": window.period,
                    "evaluation_start": window.start_date.isoformat(),
                    "evaluation_end": window.end_date.isoformat(),
                    "trade_days": window.trade_days,
                    "calendar_days": (window.end_date - window.start_date).days + 1,
                }
                for window in windows
            ],
        }

    def run(self) -> dict[str, Any]:
        batch_id = uuid4()
        started = monotonic()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                lock = connection.execute(
                    "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                    (LOCK_NAME,),
                ).fetchone()
                if not lock or not bool(lock["acquired"]):
                    raise BacktestStabilityError("已有固定参数稳定性批次正在运行")
                try:
                    contract = self._contract(connection)
                    windows = self._windows(connection, contract)
                    if not 2 <= len(windows) <= MAX_WINDOWS:
                        raise BacktestStabilityError("合法非重叠窗口数量不在2至14之间")
                    connection.execute(
                        """
                        insert into backtest_stability_batch(
                            id, stability_version, strategy_version_id,
                            source_model_run_id, tradeability_run_id, status,
                            target_trade_days, window_count
                        ) values (%s, %s, %s, %s, %s, 'running', %s, %s)
                        """,
                        (
                            batch_id,
                            STABILITY_VERSION,
                            contract["strategy_version_id"],
                            contract["source_model_run_id"],
                            contract["tradeability_run_id"],
                            TARGET_TRADE_DAYS,
                            len(windows),
                        ),
                    )
                    connection.commit()
                    evidence: list[dict[str, Any]] = []
                    for sequence, window in enumerate(windows, start=1):
                        if monotonic() - started >= BATCH_RUNTIME_SECONDS:
                            raise BacktestStabilityError("稳定性批次超过150秒硬时限")
                        run_id, reused = self._run_window(connection, contract, window)
                        run = connection.execute(
                            """
                            select metrics, nav_row_count, order_row_count,
                                   accounting_identity_break_count,
                                   point_in_time_violation_count
                            from backtest_run where id=%s
                            """,
                            (run_id,),
                        ).fetchone()
                        if run is None:
                            raise BacktestStabilityError("窗口回测证据未落库")
                        metrics = dict(run["metrics"])
                        window_evidence = {
                            "sequence_number": sequence,
                            "period": window.period,
                            "evaluation_start": window.start_date.isoformat(),
                            "evaluation_end": window.end_date.isoformat(),
                            "trade_days": window.trade_days,
                            "run_id": str(run_id),
                            "reused_existing_run": reused,
                            "total_return": str(metrics["total_return"]),
                            "benchmark_return": str(metrics["benchmark_return"]),
                            "active_return": str(metrics["active_return"]),
                            "maximum_drawdown": str(metrics["maximum_drawdown"]),
                            "turnover": str(metrics["turnover"]),
                            "transaction_cost_cny": str(metrics["transaction_cost_cny"]),
                            "nav_rows": int(run["nav_row_count"]),
                            "order_rows": int(run["order_row_count"]),
                            "accounting_identity_breaks": int(
                                run["accounting_identity_break_count"]
                            ),
                            "point_in_time_violations": int(
                                run["point_in_time_violation_count"]
                            ),
                        }
                        evidence.append(window_evidence)
                        connection.execute(
                            """
                            insert into backtest_stability_window(
                                batch_id, sequence_number, evaluation_period,
                                evaluation_start, evaluation_end, trade_day_count,
                                backtest_run_id, reused_existing_run, metrics
                            ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                batch_id,
                                sequence,
                                window.period,
                                window.start_date,
                                window.end_date,
                                window.trade_days,
                                run_id,
                                reused,
                                Jsonb(window_evidence),
                            ),
                        )
                        connection.execute(
                            """
                            update backtest_stability_batch
                            set succeeded_window_count=%s,
                                heartbeat_at=clock_timestamp()
                            where id=%s
                            """,
                            (sequence, batch_id),
                        )
                        connection.commit()

                    summary = self._summarize(batch_id, contract, evidence, started)
                    fingerprint = hashlib.sha256(
                        _canonical(summary).encode("utf-8")
                    ).hexdigest()
                    connection.execute(
                        """
                        update backtest_stability_batch
                        set status='succeeded', assessment=%s,
                            evidence_fingerprint=%s, summary=%s,
                            heartbeat_at=clock_timestamp(),
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            summary["assessment"],
                            fingerprint,
                            Jsonb(summary),
                            batch_id,
                        ),
                    )
                    connection.commit()
                    return {**summary, "evidence_fingerprint": fingerprint}
                finally:
                    connection.rollback()
                    connection.execute(
                        "select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,)
                    )
                    connection.commit()
        except Exception as exc:
            self._mark_failed(batch_id, exc)
            raise

    @staticmethod
    def _contract(connection: Any) -> dict[str, Any]:
        row = connection.execute(
            """
            select profile.id as strategy_version_id,
                   model.id as source_model_run_id,
                   model.train_end, model.validation_start,
                   model.validation_end, model.test_start, model.test_end,
                   tradeability.id as tradeability_run_id,
                   tradeability.requested_start,
                   tradeability.requested_end
            from backtest_strategy_version profile
            cross join lateral (
                select * from linear_factor_model_run
                where status='succeeded'
                order by completed_at desc limit 1
            ) model
            cross join lateral (
                select * from tradeability_calculation_run
                where status='succeeded' and readiness_passed=true
                order by snapshot_row_count desc, completed_at desc limit 1
            ) tradeability
            where profile.horizon_profile='short'
              and profile.strategy_code='jz-multifactor-short'
              and profile.version='2.0.0-draft'
              and profile.lifecycle_status='draft'
            limit 1
            """
        ).fetchone()
        if row is None:
            raise BacktestStabilityError("短期策略、冻结模型或可交易性证据不完整")
        contract = dict(row)
        if contract["train_end"] >= contract["validation_start"]:
            raise BacktestStabilityError("模型训练截止日未早于验证窗口")
        if contract["requested_start"] > contract["validation_start"]:
            raise BacktestStabilityError("可交易性证据未覆盖验证起点")
        if contract["requested_end"] < contract["test_end"]:
            raise BacktestStabilityError("可交易性证据未覆盖测试终点")
        return contract

    @staticmethod
    def _windows(connection: Any, contract: dict[str, Any]) -> list[StabilityWindow]:
        windows: list[StabilityWindow] = []
        for period, start_key, end_key in (
            ("validation", "validation_start", "validation_end"),
            ("test", "test_start", "test_end"),
        ):
            rows = connection.execute(
                """
                select cal_date from trade_calendar
                where exchange='SSE' and is_open=true
                  and cal_date between %s and %s
                order by cal_date
                """,
                (contract[start_key], contract[end_key]),
            ).fetchall()
            dates = [row["cal_date"] for row in rows]
            for chunk in BacktestStabilityService._partition(dates):
                windows.append(
                    StabilityWindow(period, chunk[0], chunk[-1], len(chunk))
                )
        return windows

    @staticmethod
    def _partition(dates: list[date]) -> list[list[date]]:
        if len(dates) < MIN_TRADE_DAYS:
            raise BacktestStabilityError("单个评估阶段少于60个交易日")
        chunk_count = ceil(len(dates) / TARGET_TRADE_DAYS)
        base_size, remainder = divmod(len(dates), chunk_count)
        if base_size < MIN_TRADE_DAYS:
            raise BacktestStabilityError("无法构造不少于60日的稳定性窗口")
        chunks: list[list[date]] = []
        cursor = 0
        for index in range(chunk_count):
            size = base_size + (1 if index < remainder else 0)
            chunks.append(dates[cursor : cursor + size])
            cursor += size
        return chunks

    def _run_window(
        self,
        connection: Any,
        contract: dict[str, Any],
        window: StabilityWindow,
    ) -> tuple[UUID, bool]:
        existing = connection.execute(
            """
            select id from backtest_run
            where strategy_version_id=%s and source_model_run_id=%s
              and tradeability_run_id=%s and engine_version=%s
              and evaluation_start=%s and evaluation_end=%s
              and status='succeeded' and governance_status='evidence_ready'
            order by completed_at desc limit 1
            """,
            (
                contract["strategy_version_id"],
                contract["source_model_run_id"],
                contract["tradeability_run_id"],
                ENGINE_VERSION,
                window.start_date,
                window.end_date,
            ),
        ).fetchone()
        if existing is not None:
            return existing["id"], True
        run_id = self.short_service.prepare(window.start_date, window.end_date)
        self.short_service.run(run_id, max_runtime_seconds=WINDOW_RUNTIME_SECONDS)
        return run_id, False

    @staticmethod
    def _summarize(
        batch_id: UUID,
        contract: dict[str, Any],
        evidence: list[dict[str, Any]],
        started: float,
    ) -> dict[str, Any]:
        active = [_decimal(item["active_return"]) for item in evidence]
        total = [_decimal(item["total_return"]) for item in evidence]
        turnover = [_decimal(item["turnover"]) for item in evidence]
        positive_total = sum(value > 0 for value in total)
        positive_active = sum(value > 0 for value in active)
        positive_active_ratio = Decimal(positive_active) / Decimal(len(active))
        median_active = _decimal(median(active))
        period_summary = []
        period_medians: list[Decimal] = []
        for period in ("validation", "test"):
            rows = [item for item in evidence if item["period"] == period]
            values = [_decimal(item["active_return"]) for item in rows]
            period_median = _decimal(median(values))
            period_medians.append(period_median)
            period_summary.append(
                {
                    "period": period,
                    "windows": len(rows),
                    "positive_active_windows": sum(value > 0 for value in values),
                    "median_active_return": _metric(period_median),
                    "worst_active_return": _metric(min(values)),
                    "best_active_return": _metric(max(values)),
                }
            )
        assessment = (
            "unstable"
            if min(period_medians) <= 0 < max(period_medians)
            else "persistent_negative"
            if max(period_medians) <= 0 and positive_active_ratio < Decimal("0.5")
            else "positive_candidate"
            if min(period_medians) > 0 and positive_active_ratio >= Decimal("0.6")
            else "unstable"
        )
        return {
            "batch_id": str(batch_id),
            "stability_version": STABILITY_VERSION,
            "assessment": assessment,
            "parameters_frozen": True,
            "model_upgrade_performed": False,
            "live_trade_authorized": False,
            "train_end": contract["train_end"].isoformat(),
            "window_count": len(evidence),
            "positive_total_windows": positive_total,
            "positive_active_windows": positive_active,
            "positive_active_ratio": _metric(positive_active_ratio),
            "median_total_return": _metric(_decimal(median(total))),
            "median_active_return": _metric(median_active),
            "worst_active_return": _metric(min(active)),
            "best_active_return": _metric(max(active)),
            "average_turnover": _metric(
                sum(turnover, Decimal("0")) / Decimal(len(turnover))
            ),
            "accounting_identity_breaks": sum(
                int(item["accounting_identity_breaks"]) for item in evidence
            ),
            "point_in_time_violations": sum(
                int(item["point_in_time_violations"]) for item in evidence
            ),
            "period_summary": period_summary,
            "windows": evidence,
            "runtime_ms": int((monotonic() - started) * 1000),
        }

    def _mark_failed(self, batch_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update backtest_stability_batch
                    set status='failed', error_summary=%s,
                        heartbeat_at=clock_timestamp(),
                        completed_at=clock_timestamp()
                    where id=%s and status='running'
                    """,
                    (str(exc)[:1000], batch_id),
                )
                connection.commit()
        except Exception:
            return
