import hashlib
import json
import math
import time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_service import FEATURE_COLUMNS, ModelResearchService
from .short_backtest_service import MINIMUM_SIGNAL_AMOUNT, ShortBacktestService

DIAGNOSTIC_VERSION = "jz-port-beta-exposure-diagnostic-v1.0"
TARGET_SIZE = 30
BETA_FLOOR = Decimal("0.80")
LOOKBACK_DAYS = 60
MINIMUM_OBSERVATIONS = 40
MAX_RUNTIME_SECONDS = 180
TWELVE = Decimal("0.000000000001")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _percentile(values: list[Decimal], fraction: Decimal) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    position = fraction * Decimal(len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - Decimal(lower)
    return ordered[lower] * (Decimal("1") - weight) + ordered[upper] * weight


def _bucket_metrics(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    betas = [
        _decimal(item["beta_60"])
        for item in candidates
        if item.get("beta_60") is not None
    ]
    total = len(candidates)
    evidence_count = len(betas)
    return {
        "security_count": total,
        "evidence_count": evidence_count,
        "evidence_coverage": _metric(
            Decimal(evidence_count) / Decimal(total) if total else Decimal("0")
        ),
        "mean_beta": _metric(
            sum(betas, Decimal("0")) / Decimal(evidence_count)
            if evidence_count
            else None
        ),
        "p25_beta": _metric(_percentile(betas, Decimal("0.25"))),
        "median_beta": _metric(_percentile(betas, Decimal("0.50"))),
        "p75_beta": _metric(_percentile(betas, Decimal("0.75"))),
        "p90_beta": _metric(_percentile(betas, Decimal("0.90"))),
        "share_beta_gte_080": _metric(
            Decimal(sum(1 for beta in betas if beta >= Decimal("0.80")))
            / Decimal(evidence_count)
            if evidence_count
            else Decimal("0")
        ),
        "share_beta_gte_100": _metric(
            Decimal(sum(1 for beta in betas if beta >= Decimal("1.00")))
            / Decimal(evidence_count)
            if evidence_count
            else Decimal("0")
        ),
    }


def _pool_feasibility(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    evidence = [item for item in candidates if item.get("beta_60") is not None]
    if len(evidence) < TARGET_SIZE:
        return {
            "feasible": False,
            "maximum_attainable_beta": None,
            "minimum_replacements": None,
            "reason": "fewer_than_30_beta_complete_securities",
        }
    best = sorted(
        evidence,
        key=lambda item: (-_decimal(item["beta_60"]), int(item["universe_rank"])),
    )[:TARGET_SIZE]
    maximum = sum((_decimal(item["beta_60"]) for item in best), Decimal("0")) / Decimal(
        TARGET_SIZE
    )

    baseline = list(candidates[:TARGET_SIZE])
    selected = [item for item in baseline if item.get("beta_60") is not None]
    selected_codes = {str(item["ts_code"]) for item in selected}
    reserves = [
        item
        for item in sorted(
            evidence,
            key=lambda item: (-_decimal(item["beta_60"]), int(item["universe_rank"])),
        )
        if str(item["ts_code"]) not in selected_codes
    ]
    replacements = TARGET_SIZE - len(selected)
    while len(selected) < TARGET_SIZE and reserves:
        incoming = reserves.pop(0)
        selected.append(incoming)
        selected_codes.add(str(incoming["ts_code"]))
    if len(selected) < TARGET_SIZE:
        return {
            "feasible": False,
            "maximum_attainable_beta": _metric(maximum),
            "minimum_replacements": None,
            "reason": "fewer_than_30_beta_complete_securities",
        }
    current = sum((_decimal(item["beta_60"]) for item in selected), Decimal("0")) / Decimal(
        TARGET_SIZE
    )
    if current < BETA_FLOOR:
        removable = sorted(
            selected,
            key=lambda item: (_decimal(item["beta_60"]), -int(item["universe_rank"])),
        )
        for outgoing, incoming in zip(removable, reserves, strict=False):
            if _decimal(incoming["beta_60"]) <= _decimal(outgoing["beta_60"]):
                break
            selected.remove(outgoing)
            selected.append(incoming)
            replacements += 1
            current = sum(
                (_decimal(item["beta_60"]) for item in selected), Decimal("0")
            ) / Decimal(TARGET_SIZE)
            if current >= BETA_FLOOR:
                break
    return {
        "feasible": current >= BETA_FLOOR,
        "maximum_attainable_beta": _metric(maximum),
        "minimum_replacements": replacements if current >= BETA_FLOOR else None,
        "reason": None if current >= BETA_FLOOR else "maximum_beta_below_floor",
    }


def _rank_beta_correlation(candidates: list[dict[str, Any]]) -> str | None:
    pairs = [
        (float(item["universe_rank"]), float(item["beta_60"]))
        for item in candidates
        if item.get("beta_60") is not None
    ]
    if len(pairs) < 3:
        return None
    ranks = np.asarray([item[0] for item in pairs], dtype=np.float64)
    betas = np.asarray([item[1] for item in pairs], dtype=np.float64)
    if math.isclose(float(np.std(ranks)), 0.0) or math.isclose(
        float(np.std(betas)), 0.0
    ):
        return None
    return _metric(Decimal(str(float(np.corrcoef(ranks, betas)[0, 1]))))


class PortfolioBetaExposureDiagnosticError(RuntimeError):
    """Raised when the frozen-model beta exposure diagnostic is not auditable."""


class PortfolioBetaExposureDiagnosticService:
    """Diagnose beta capacity and ranking exposure without constructing a portfolio."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self, source_port_beta_batch_id: UUID | None = None) -> dict[str, Any]:
        snapshot_id = uuid4()
        started = time.monotonic()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._load_source(connection, source_port_beta_batch_id)
            connection.execute(
                """
                insert into backtest_port_beta_exposure_diagnostic_snapshot(
                    id, diagnostic_version, status, source_port_beta_batch_id,
                    source_model_comparison_batch_id, source_research_model_run_id,
                    source_backtest_run_id, evaluation_start, evaluation_end,
                    model_parameter_changed, ranking_changed,
                    automatic_execution_allowed
                ) values (%s, %s, 'running', %s, %s, %s, %s, %s, %s,
                          false, false, false)
                """,
                (
                    snapshot_id,
                    DIAGNOSTIC_VERSION,
                    source["port_beta_batch_id"],
                    source["model_comparison_batch_id"],
                    source["research_model_run_id"],
                    source["backtest_run_id"],
                    source["evaluation_start"],
                    source["evaluation_end"],
                ),
            )
            connection.commit()

        try:
            with open_database(self.store) as connection:
                signal_dates = self._signal_dates(connection, source["backtest_run_id"])
                artifact = self._artifact(
                    connection, source["research_model_run_id"], "lightgbm_lambdarank"
                )
                dates: list[dict[str, Any]] = []
                for signal_date, execution_date in signal_dates:
                    if time.monotonic() - started > MAX_RUNTIME_SECONDS:
                        raise PortfolioBetaExposureDiagnosticError(
                            "Beta暴露诊断超过180秒硬时限，已安全停止"
                        )
                    candidates = self._ranked_universe(
                        connection,
                        source["tradeability_run_id"],
                        signal_date,
                        execution_date,
                        artifact,
                    )
                    beta_by_code, observations = (
                        ShortBacktestService._candidate_beta_evidence(
                            connection,
                            signal_date,
                            [str(item["ts_code"]) for item in candidates],
                            lookback=LOOKBACK_DAYS,
                            minimum_observations=MINIMUM_OBSERVATIONS,
                        )
                    )
                    enriched: list[dict[str, Any]] = []
                    for rank, item in enumerate(candidates, start=1):
                        row = {**item, "universe_rank": rank}
                        evidence = beta_by_code.get(str(item["ts_code"]))
                        if evidence is not None:
                            row["beta_60"] = evidence[0]
                            row["beta_observations"] = evidence[1]
                        else:
                            row["beta_observations"] = observations.get(
                                str(item["ts_code"]), 0
                            )
                        enriched.append(row)
                    buckets = {
                        "top30": enriched[:30],
                        "top60": enriched[:60],
                        "top120": enriched[:120],
                        "full": enriched,
                    }
                    dates.append(
                        {
                            "signal_date": signal_date.isoformat(),
                            "execution_date": execution_date.isoformat(),
                            "eligible_security_count": len(enriched),
                            "buckets": {
                                name: {
                                    **_bucket_metrics(items),
                                    "feasibility": _pool_feasibility(items),
                                }
                                for name, items in buckets.items()
                            },
                            "rank_beta_pearson": _rank_beta_correlation(enriched),
                        }
                    )
                diagnostic = self._aggregate(source, dates, artifact)
                fingerprint = hashlib.sha256(
                    _canonical(diagnostic).encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    update backtest_port_beta_exposure_diagnostic_snapshot
                    set status='succeeded', signal_date_count=%s, diagnostic=%s,
                        evidence_fingerprint=%s, model_parameter_changed=false,
                        ranking_changed=false, automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (len(dates), Jsonb(diagnostic), fingerprint, snapshot_id),
                )
                connection.commit()
            return {
                "snapshot_id": str(snapshot_id),
                "status": "succeeded",
                "evidence_fingerprint": fingerprint,
                **diagnostic,
            }
        except Exception as exc:
            self._mark_failed(snapshot_id, str(exc))
            raise

    @staticmethod
    def _load_source(connection: Any, batch_id: UUID | None) -> dict[str, Any]:
        row = connection.execute(
            """
            select beta.id as port_beta_batch_id,
                   beta.source_model_comparison_batch_id as model_comparison_batch_id,
                   beta.source_research_model_run_id as research_model_run_id,
                   beta.baseline_backtest_run_id as backtest_run_id,
                   beta.evaluation_start, beta.evaluation_end,
                   run.tradeability_run_id
            from backtest_port_beta_comparison_batch beta
            join backtest_run run on run.id=beta.baseline_backtest_run_id
            where beta.status='succeeded'
              and (%s::uuid is null or beta.id=%s)
            order by beta.completed_at desc
            limit 1
            """,
            (batch_id, batch_id),
        ).fetchone()
        if row is None:
            raise PortfolioBetaExposureDiagnosticError(
                "没有可诊断的成功PORT-BETA-R1批次"
            )
        return dict(row)

    @staticmethod
    def _signal_dates(connection: Any, run_id: UUID) -> list[tuple[Any, Any]]:
        rows = connection.execute(
            """
            select distinct signal_trade_date, execution_trade_date
            from backtest_signal_candidate
            where run_id=%s
            order by signal_trade_date
            """,
            (run_id,),
        ).fetchall()
        if not rows:
            raise PortfolioBetaExposureDiagnosticError("源回测没有调仓信号日期")
        return [
            (row["signal_trade_date"], row["execution_trade_date"]) for row in rows
        ]

    @staticmethod
    def _artifact(connection: Any, run_id: UUID, algorithm: str) -> dict[str, Any]:
        row = connection.execute(
            """
            select artifact_format, artifact_payload, hyperparameters,
                   artifact_checksum
            from model_research_artifact
            where run_id=%s and algorithm_code=%s
              and lifecycle_status='research_candidate'
            """,
            (run_id, algorithm),
        ).fetchone()
        if row is None:
            raise PortfolioBetaExposureDiagnosticError("冻结LightGBM制品不可用")
        return dict(row)

    @staticmethod
    def _ranked_universe(
        connection: Any,
        tradeability_run_id: UUID,
        signal_date: Any,
        execution_date: Any,
        artifact: dict[str, Any],
        feature_columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        columns = feature_columns or [column for _, column in FEATURE_COLUMNS]
        selected = ", ".join(f"processed.{column}" for column in columns)
        completeness = " and ".join(
            f"processed.{column} is not null" for column in columns
        )
        rows = connection.execute(
            f"""
            select processed.ts_code, {selected}
            from daily_factor_processed processed
            join daily_bar signal_bar
              on signal_bar.ts_code=processed.ts_code
             and signal_bar.trade_date=processed.trade_date
            join daily_tradeability_snapshot signal
              on signal.calculation_run_id=%s
             and signal.ts_code=processed.ts_code
             and signal.trade_date=processed.trade_date
            join daily_tradeability_snapshot execution
              on execution.calculation_run_id=%s
             and execution.ts_code=processed.ts_code
             and execution.trade_date=%s
            where processed.trade_date=%s
              and processed.signal_available_date<=%s
              and signal.eligible_for_research=true
              and signal.st_status_known=true
              and signal.price_limit_known=true
              and signal_bar.amount>=%s
              and {completeness}
            order by processed.ts_code
            """,
            (
                tradeability_run_id,
                tradeability_run_id,
                execution_date,
                signal_date,
                execution_date,
                MINIMUM_SIGNAL_AMOUNT,
            ),
        ).fetchall()
        if len(rows) < 120:
            raise PortfolioBetaExposureDiagnosticError(
                f"{signal_date}完整合格候选少于120只"
            )
        features = np.asarray(
            [[float(row[column]) for column in columns] for row in rows],
            dtype=np.float64,
        )
        scores = ModelResearchService._predict_artifact(artifact, features)
        return sorted(
            (
                {
                    "ts_code": str(row["ts_code"]),
                    "model_score": float(score),
                    **{column: float(row[column]) for column in columns},
                }
                for row, score in zip(rows, scores, strict=True)
            ),
            key=lambda item: (-float(item["model_score"]), str(item["ts_code"])),
        )

    @staticmethod
    def _aggregate(
        source: dict[str, Any],
        dates: list[dict[str, Any]],
        artifact: dict[str, Any],
    ) -> dict[str, Any]:
        feasibility_counts = {
            bucket: sum(
                1
                for item in dates
                if item["buckets"][bucket]["feasibility"]["feasible"]
            )
            for bucket in ("top60", "top120", "full")
        }
        correlations = [
            _decimal(item["rank_beta_pearson"])
            for item in dates
            if item["rank_beta_pearson"] is not None
        ]
        mean_correlation = (
            sum(correlations, Decimal("0")) / Decimal(len(correlations))
            if correlations
            else None
        )
        findings: list[str] = []
        count = len(dates)
        if feasibility_counts["full"] < max(1, math.ceil(count / 2)):
            findings.append("market_universe_capacity_gap")
        if feasibility_counts["top60"] < feasibility_counts["top120"]:
            findings.append("top60_truncation_gap")
        if feasibility_counts["top120"] < feasibility_counts["full"]:
            findings.append("top120_truncation_gap")
        if mean_correlation is not None and mean_correlation > Decimal("0.05"):
            findings.append("model_ranking_beta_tilt")
        if not findings:
            findings.append("no_single_dominant_beta_gap")
        return {
            "diagnostic_version": DIAGNOSTIC_VERSION,
            "source_port_beta_batch_id": str(source["port_beta_batch_id"]),
            "source_model_comparison_batch_id": str(
                source["model_comparison_batch_id"]
            ),
            "source_research_model_run_id": str(source["research_model_run_id"]),
            "source_backtest_run_id": str(source["backtest_run_id"]),
            "evaluation_start": source["evaluation_start"].isoformat(),
            "evaluation_end": source["evaluation_end"].isoformat(),
            "signal_date_count": count,
            "artifact_checksum": str(artifact["artifact_checksum"]),
            "beta_contract": {
                "benchmark": "authoritative_a_share_daily_bar_equal_weight",
                "lookback_trade_days": LOOKBACK_DAYS,
                "minimum_observations": MINIMUM_OBSERVATIONS,
                "target_size": TARGET_SIZE,
                "diagnostic_floor": str(BETA_FLOOR),
            },
            "aggregate": {
                "feasible_rebalances": feasibility_counts,
                "mean_rank_beta_pearson": _metric(mean_correlation),
                "findings": findings,
            },
            "dates": dates,
            "boundaries": {
                "read_only_diagnostic": True,
                "model_parameter_changed": False,
                "raw_score_changed": False,
                "ranking_changed": False,
                "portfolio_membership_changed": False,
                "automatic_execution_allowed": False,
            },
        }

    def _mark_failed(self, snapshot_id: UUID, message: str) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_port_beta_exposure_diagnostic_snapshot
                    set status='failed', error_message=%s,
                        model_parameter_changed=false, ranking_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (message[:1000], snapshot_id),
                )
                connection.commit()
        except Exception:
            return
