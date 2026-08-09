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

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_fair_backtest_service import (
    COMPARISON_VERSION,
    SIGNAL_SOURCES,
    ModelFairBacktestService,
)

STABILITY_VERSION = "jz-model-nonoverlap-stability-v1.0"
LOCK_NAME = "jiuzhang_model_nonoverlap_stability_v1"
MIN_TRADE_DAYS = 60
MAX_TRADE_DAYS = 120
MAX_WINDOWS = 8
MAX_WINDOWS_PER_PERIOD = 4
BATCH_RUNTIME_SECONDS = 900.0
SCALE = Decimal("0.000000000001")


class ModelStabilityError(RuntimeError):
    """Raised when frozen challenger stability evidence cannot be completed."""


@dataclass(frozen=True)
class ModelStabilityWindow:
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


class ModelStabilityService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.comparison_service = ModelFairBacktestService(self.store)

    def plan(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            contract = self._contract(connection)
            windows = self._windows(connection, contract)
        return self._plan_payload(contract, windows)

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
                    raise ModelStabilityError("A model stability batch is already running")
                try:
                    contract = self._contract(connection)
                    windows = self._windows(connection, contract)
                    if not 2 <= len(windows) <= MAX_WINDOWS:
                        raise ModelStabilityError("Expected 2 to 8 non-overlapping windows")
                    connection.execute(
                        """
                        insert into backtest_model_stability_batch(
                            id, stability_version, strategy_version_id,
                            source_research_model_run_id, training_end,
                            evaluation_start, evaluation_end, status, window_count
                        ) values (%s, %s, %s, %s, %s, %s, %s, 'running', %s)
                        """,
                        (
                            batch_id,
                            STABILITY_VERSION,
                            contract["strategy_version_id"],
                            contract["source_research_model_run_id"],
                            contract["train_end"],
                            windows[0].start_date,
                            windows[-1].end_date,
                            len(windows),
                        ),
                    )
                    connection.commit()
                    evidence: list[dict[str, Any]] = []
                    for sequence, window in enumerate(windows, start=1):
                        if monotonic() - started >= BATCH_RUNTIME_SECONDS:
                            raise ModelStabilityError("Model stability batch exceeded 900 seconds")
                        comparison, reused = self._comparison(contract, window)
                        if not bool(comparison.get("same_dates")):
                            raise ModelStabilityError("Comparison date contract was not preserved")
                        if not bool(comparison.get("same_cost_configuration")):
                            raise ModelStabilityError("Comparison cost contract was not preserved")
                        if not bool(comparison.get("same_tradeability_run")):
                            raise ModelStabilityError(
                                "Comparison tradeability contract was not preserved"
                            )
                        window_evidence = {
                            "sequence_number": sequence,
                            "period": window.period,
                            "evaluation_start": window.start_date.isoformat(),
                            "evaluation_end": window.end_date.isoformat(),
                            "trade_days": window.trade_days,
                            "comparison_batch_id": comparison["batch_id"],
                            "reused_existing_comparison": reused,
                            "integrity_ready": bool(comparison.get("integrity_ready")),
                            "results": comparison["results"],
                        }
                        evidence.append(window_evidence)
                        connection.execute(
                            """
                            insert into backtest_model_stability_window(
                                batch_id, sequence_number, evaluation_period,
                                evaluation_start, evaluation_end, trade_day_count,
                                comparison_batch_id, reused_existing_comparison, metrics
                            ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                batch_id,
                                sequence,
                                window.period,
                                window.start_date,
                                window.end_date,
                                window.trade_days,
                                UUID(str(comparison["batch_id"])),
                                reused,
                                Jsonb(window_evidence),
                            ),
                        )
                        connection.execute(
                            """
                            update backtest_model_stability_batch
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
                        update backtest_model_stability_batch
                        set status='succeeded', assessment=%s, summary=%s,
                            evidence_fingerprint=%s,
                            heartbeat_at=clock_timestamp(),
                            completed_at=clock_timestamp(),
                            automatic_execution_allowed=false,
                            model_promotion_authorized=false
                        where id=%s
                        """,
                        (
                            summary["assessment"],
                            Jsonb(summary),
                            fingerprint,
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
                   run.id as source_research_model_run_id,
                   run.train_end, run.validation_start, run.validation_end,
                   run.test_start, run.test_end, run.data_cutoff
            from model_research_run run
            join model_research_artifact lightgbm
              on lightgbm.run_id=run.id
             and lightgbm.algorithm_code='lightgbm_lambdarank'
             and lightgbm.lifecycle_status='research_candidate'
            join model_research_artifact xgboost
              on xgboost.run_id=run.id
             and xgboost.algorithm_code='xgboost_ranker'
             and xgboost.lifecycle_status='research_candidate'
            join backtest_strategy_version profile
              on profile.strategy_code='jz-multifactor-medium'
             and profile.version='2.0.0-draft'
             and profile.horizon_profile='medium'
            where run.status='succeeded'
              and run.train_end is not null
              and run.validation_start is not null
              and run.validation_end is not null
              and run.test_start is not null
              and run.test_end is not null
            order by run.completed_at desc
            limit 1
            """
        ).fetchone()
        if row is None:
            raise ModelStabilityError("No complete frozen challenger contract is available")
        contract = dict(row)
        if contract["train_end"] >= contract["validation_start"]:
            raise ModelStabilityError("Training boundary overlaps the validation period")
        if contract["validation_end"] >= contract["test_start"]:
            raise ModelStabilityError("Validation and test periods are not separated")
        return contract

    @staticmethod
    def _windows(
        connection: Any, contract: dict[str, Any]
    ) -> list[ModelStabilityWindow]:
        windows: list[ModelStabilityWindow] = []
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
            for chunk in ModelStabilityService._partition(dates):
                windows.append(
                    ModelStabilityWindow(period, chunk[0], chunk[-1], len(chunk))
                )
        if any(
            left.end_date >= right.start_date
            for left, right in zip(windows, windows[1:], strict=False)
        ):
            raise ModelStabilityError("Generated stability windows overlap")
        return windows

    @staticmethod
    def _partition(dates: list[date]) -> list[list[date]]:
        if len(dates) < MIN_TRADE_DAYS:
            raise ModelStabilityError("Each evaluation period needs at least 60 days")
        chunk_count = min(MAX_WINDOWS_PER_PERIOD, max(1, len(dates) // MIN_TRADE_DAYS))
        chunk_count = max(chunk_count, ceil(len(dates) / MAX_TRADE_DAYS))
        if chunk_count > MAX_WINDOWS_PER_PERIOD:
            raise ModelStabilityError("Evaluation period exceeds bounded window capacity")
        base_size, remainder = divmod(len(dates), chunk_count)
        if not MIN_TRADE_DAYS <= base_size <= MAX_TRADE_DAYS:
            raise ModelStabilityError("Cannot construct bounded 60-120 day windows")
        chunks: list[list[date]] = []
        cursor = 0
        for index in range(chunk_count):
            size = base_size + (1 if index < remainder else 0)
            chunks.append(dates[cursor : cursor + size])
            cursor += size
        return chunks

    def _comparison(
        self, contract: dict[str, Any], window: ModelStabilityWindow
    ) -> tuple[dict[str, Any], bool]:
        with open_database(self.store) as connection:
            existing = connection.execute(
                """
                select id, summary
                from backtest_model_comparison_batch
                where status='succeeded' and comparison_version=%s
                  and source_research_model_run_id=%s
                  and evaluation_start=%s and evaluation_end=%s
                order by completed_at desc limit 1
                """,
                (
                    COMPARISON_VERSION,
                    contract["source_research_model_run_id"],
                    window.start_date,
                    window.end_date,
                ),
            ).fetchone()
        if existing is not None:
            return {
                "batch_id": str(existing["id"]),
                **dict(existing["summary"]),
            }, True
        result = self.comparison_service.run(
            window.start_date,
            window.end_date,
            source_research_model_run_id=contract["source_research_model_run_id"],
        )
        return result, False

    @staticmethod
    def _plan_payload(
        contract: dict[str, Any], windows: list[ModelStabilityWindow]
    ) -> dict[str, Any]:
        return {
            "stability_version": STABILITY_VERSION,
            "source_research_model_run_id": str(
                contract["source_research_model_run_id"]
            ),
            "train_end": contract["train_end"].isoformat(),
            "data_cutoff": contract["data_cutoff"].isoformat(),
            "window_count": len(windows),
            "parameters_frozen": True,
            "windows": [
                {
                    "sequence_number": index,
                    "period": window.period,
                    "evaluation_start": window.start_date.isoformat(),
                    "evaluation_end": window.end_date.isoformat(),
                    "trade_days": window.trade_days,
                }
                for index, window in enumerate(windows, start=1)
            ],
        }

    @staticmethod
    def _summarize(
        batch_id: UUID,
        contract: dict[str, Any],
        evidence: list[dict[str, Any]],
        started: float,
    ) -> dict[str, Any]:
        by_model: dict[str, list[dict[str, Any]]] = {
            source: [] for source in SIGNAL_SOURCES
        }
        integrity_ready = True
        for window in evidence:
            integrity_ready = integrity_ready and bool(window["integrity_ready"])
            for result in window["results"]:
                by_model[str(result["signal_source"])].append(result)

        linear = by_model["linear_factor"]
        model_summary: list[dict[str, Any]] = []
        challenger_assessments: list[str] = []
        for signal_source in SIGNAL_SOURCES:
            rows = by_model[signal_source]
            if len(rows) != len(evidence):
                raise ModelStabilityError(f"Missing window evidence for {signal_source}")
            active = [_decimal(item["active_return"]) for item in rows]
            total = [_decimal(item["total_return"]) for item in rows]
            drawdown = [_decimal(item["maximum_drawdown"]) for item in rows]
            turnover = [_decimal(item["turnover"]) for item in rows]
            costs = [_decimal(item["transaction_cost_cny"]) for item in rows]
            positive_count = sum(value > 0 for value in active)
            positive_ratio = Decimal(positive_count) / Decimal(len(rows))
            beat_count = len(rows)
            beat_ratio = Decimal("1")
            if signal_source != "linear_factor":
                beat_count = sum(
                    value > _decimal(linear[index]["active_return"])
                    for index, value in enumerate(active)
                )
                beat_ratio = Decimal(beat_count) / Decimal(len(rows))
            median_active = _decimal(median(active))
            assessment = (
                "stable_positive_candidate"
                if signal_source != "linear_factor"
                and integrity_ready
                and median_active > 0
                and positive_ratio >= Decimal("0.6")
                and beat_ratio >= Decimal("0.6")
                else "persistent_negative"
                if median_active <= 0 and positive_ratio < Decimal("0.5")
                else "mixed"
            )
            if signal_source != "linear_factor":
                challenger_assessments.append(assessment)
            model_summary.append(
                {
                    "signal_source": signal_source,
                    "assessment": assessment,
                    "window_count": len(rows),
                    "positive_active_windows": positive_count,
                    "positive_active_ratio": _metric(positive_ratio),
                    "median_total_return": _metric(_decimal(median(total))),
                    "median_active_return": _metric(median_active),
                    "worst_active_return": _metric(min(active)),
                    "best_active_return": _metric(max(active)),
                    "worst_maximum_drawdown": _metric(min(drawdown)),
                    "median_turnover": _metric(_decimal(median(turnover))),
                    "median_transaction_cost_cny": _metric(
                        _decimal(median(costs))
                    ),
                    "windows_beating_linear": beat_count,
                    "beat_linear_ratio": _metric(beat_ratio),
                }
            )
        assessment = (
            "challenger_candidate"
            if "stable_positive_candidate" in challenger_assessments
            else "persistent_negative"
            if all(item == "persistent_negative" for item in challenger_assessments)
            else "mixed"
        )
        return {
            "batch_id": str(batch_id),
            "stability_version": STABILITY_VERSION,
            "assessment": assessment,
            "source_research_model_run_id": str(
                contract["source_research_model_run_id"]
            ),
            "train_end": contract["train_end"].isoformat(),
            "parameters_frozen": True,
            "same_cost_and_tradeability_required": True,
            "window_count": len(evidence),
            "integrity_ready": integrity_ready,
            "model_promotion_authorized": False,
            "automatic_execution": False,
            "live_trade_authorized": False,
            "model_summary": model_summary,
            "windows": evidence,
            "runtime_ms": int((monotonic() - started) * 1000),
            "boundary": (
                "Cross-window evidence may nominate a challenger for further review; "
                "it never replaces Champion or authorizes an order."
            ),
        }

    def _mark_failed(self, batch_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update backtest_model_stability_batch
                    set status='failed', assessment='failed', error_message=%s,
                        heartbeat_at=clock_timestamp(),
                        completed_at=clock_timestamp()
                    where id=%s and status='running'
                    """,
                    (str(exc)[:2000], batch_id),
                )
                connection.commit()
        except Exception:
            return
