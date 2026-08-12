from __future__ import annotations

import hashlib
import json
from datetime import date
from statistics import median
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_service import (
    ALGORITHM_HORIZONS,
    LIGHTGBM_ALGORITHMS,
    ModelResearchService,
)

STABILITY_VERSION = "jz-multi-horizon-frozen-window-v1.0"
WINDOW_TRADE_DAYS = 20
MINIMUM_WINDOWS_PER_HORIZON = 4


class ModelHorizonStabilityError(RuntimeError):
    """Raised when frozen multi-horizon evidence cannot be reviewed."""


class ModelHorizonStabilityService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.research = ModelResearchService(self.store)

    def latest(self) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            batch = connection.execute(
                """
                select * from model_horizon_stability_batch
                order by started_at desc limit 1
                """
            ).fetchone()
            if not batch:
                return None
            windows = connection.execute(
                """
                select algorithm_code, horizon_days, evaluation_period,
                       sequence_number, evaluation_start, evaluation_end,
                       trade_day_count, parameter_trial_code,
                       artifact_checksum, metrics, test_used_for_tuning
                from model_horizon_stability_window
                where batch_id=%s
                order by horizon_days, evaluation_period, sequence_number
                """,
                (batch["id"],),
            ).fetchall()
            return {**dict(batch), "windows": [dict(row) for row in windows]}

    def run(self, *, requested_by: str = "manual_harness") -> dict[str, Any]:
        batch_id = uuid4()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                run = self._source_run(connection)
                connection.execute(
                    """
                    insert into model_horizon_stability_batch(
                        id, source_model_run_id, stability_version, status,
                        window_trade_days, requested_by
                    ) values (%s, %s, %s, 'running', %s, %s)
                    """,
                    (
                        batch_id,
                        run["id"],
                        STABILITY_VERSION,
                        WINDOW_TRADE_DAYS,
                        requested_by,
                    ),
                )
                connection.commit()

                parameters = dict(run["parameters"] or {})
                date_sets = self._evaluation_dates(connection, run)
                summaries: list[dict[str, Any]] = []
                total_windows = 0
                for algorithm_code in LIGHTGBM_ALGORITHMS:
                    horizon_days = ALGORITHM_HORIZONS[algorithm_code]
                    artifact = self._artifact(connection, UUID(str(run["id"])), algorithm_code)
                    all_dates = sorted(date_sets["validation"] + date_sets["test"])
                    dataset = self.research._load_dataset(
                        connection,
                        all_dates,
                        parameters,
                        horizon_days=horizon_days,
                    )
                    scores = self.research._predict_artifact(
                        dict(artifact),
                        dataset.features,
                    )
                    selected_trial = self._selected_trial(connection, run["id"], algorithm_code)
                    horizon_windows: list[dict[str, Any]] = []
                    for period in ("validation", "test"):
                        chunks = self._chunks(date_sets[period])
                        for sequence, chunk in enumerate(chunks, start=1):
                            indexes = np.asarray(
                                [
                                    index
                                    for index, value in enumerate(dataset.dates)
                                    if value in chunk
                                ],
                                dtype=np.int64,
                            )
                            if len(indexes) < 1_000:
                                raise ModelHorizonStabilityError(
                                    f"{algorithm_code} {period}窗口{sequence}真实样本不足1,000行"
                                )
                            subset = self.research._subset(dataset, indexes)
                            metrics = self.research._evaluate_period(
                                subset,
                                scores[indexes],
                                int(parameters["per_day_cap"]),
                            )
                            evidence = {
                                "algorithm_code": algorithm_code,
                                "horizon_days": horizon_days,
                                "evaluation_period": period,
                                "sequence_number": sequence,
                                "evaluation_start": min(chunk).isoformat(),
                                "evaluation_end": max(chunk).isoformat(),
                                "parameter_trial_code": selected_trial,
                                "artifact_checksum": artifact["artifact_checksum"],
                                "test_used_for_tuning": False,
                                **metrics,
                            }
                            horizon_windows.append(evidence)
                            connection.execute(
                                """
                                insert into model_horizon_stability_window(
                                    batch_id, algorithm_code, horizon_days,
                                    evaluation_period, sequence_number,
                                    evaluation_start, evaluation_end, trade_day_count,
                                    parameter_trial_code, artifact_checksum, metrics,
                                    test_used_for_tuning
                                ) values (%s, %s, %s, %s, %s, %s, %s, %s,
                                          %s, %s, %s, false)
                                """,
                                (
                                    batch_id,
                                    algorithm_code,
                                    horizon_days,
                                    period,
                                    sequence,
                                    min(chunk),
                                    max(chunk),
                                    len(chunk),
                                    selected_trial,
                                    artifact["artifact_checksum"],
                                    Jsonb(evidence),
                                ),
                            )
                            total_windows += 1
                    summaries.append(self._summarize_horizon(algorithm_code, horizon_windows))
                    connection.commit()

                summary = {
                    "stability_version": STABILITY_VERSION,
                    "source_model_run_id": str(run["id"]),
                    "data_cutoff": run["data_cutoff"].isoformat(),
                    "window_trade_days": WINDOW_TRADE_DAYS,
                    "window_count": total_windows,
                    "horizons": summaries,
                    "parameter_frozen": True,
                    "test_used_for_tuning": False,
                    "ranking_policy_changed": False,
                    "automatic_execution_allowed": False,
                    "assessment": self._overall_assessment(summaries),
                    "boundary": (
                        "复核只重放已冻结的5日、20日、60日LightGBM制品；"
                        "窗口互不重叠，测试集不参与选参，不改变20日主排序、不晋级模型、"
                        "不生成交易指令。窗口收益为研究代理，不要求全部为正才允许人工观察。"
                    ),
                }
                fingerprint = hashlib.sha256(
                    json.dumps(summary, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    update model_horizon_stability_batch
                    set status='succeeded', window_count=%s, summary=%s,
                        evidence_fingerprint=%s, completed_at=clock_timestamp(),
                        automatic_execution_allowed=false,
                        model_promotion_authorized=false
                    where id=%s
                    """,
                    (total_windows, Jsonb(summary), fingerprint, batch_id),
                )
                connection.commit()
                return {**summary, "id": str(batch_id), "evidence_fingerprint": fingerprint}
        except Exception as exc:
            self._mark_failed(batch_id, exc)
            raise

    @staticmethod
    def _source_run(connection: Any) -> Any:
        row = connection.execute(
            """
            select run.*
            from model_research_run run
            where run.status='succeeded'
              and run.validation_start is not null
              and run.validation_end is not null
              and run.test_start is not null
              and run.test_end is not null
              and not exists (
                  select 1 from unnest(array[
                      'lightgbm_lambdarank_5d',
                      'lightgbm_lambdarank',
                      'lightgbm_lambdarank_60d'
                  ]) algorithm_code
                  where not exists (
                      select 1 from model_research_artifact artifact
                      where artifact.run_id=run.id
                        and artifact.algorithm_code=algorithm_code
                        and artifact.lifecycle_status='research_candidate'
                  )
              )
            order by run.completed_at desc nulls last, run.requested_at desc
            limit 1
            """
        ).fetchone()
        if not row:
            raise ModelHorizonStabilityError("尚无同时包含5日、20日、60日冻结制品的成功研究批次")
        return row

    @staticmethod
    def _evaluation_dates(connection: Any, run: Any) -> dict[str, list[date]]:
        result: dict[str, list[date]] = {}
        for period in ("validation", "test"):
            rows = connection.execute(
                """
                select cal_date from trade_calendar
                where exchange='SSE' and is_open=true
                  and cal_date between %s and %s
                order by cal_date
                """,
                (run[f"{period}_start"], run[f"{period}_end"]),
            ).fetchall()
            dates = [row["cal_date"] for row in rows]
            if len(dates) < WINDOW_TRADE_DAYS * 2:
                raise ModelHorizonStabilityError(f"{period}不足两个完整非重叠窗口")
            result[period] = dates
        return result

    @staticmethod
    def _chunks(dates: list[date]) -> list[set[date]]:
        chunks = [
            set(dates[index : index + WINDOW_TRADE_DAYS])
            for index in range(0, len(dates), WINDOW_TRADE_DAYS)
            if len(dates[index : index + WINDOW_TRADE_DAYS]) == WINDOW_TRADE_DAYS
        ]
        if len(chunks) < 2:
            raise ModelHorizonStabilityError("非重叠窗口数量不足")
        return chunks

    @staticmethod
    def _artifact(connection: Any, run_id: UUID, algorithm_code: str) -> Any:
        row = connection.execute(
            """
            select * from model_research_artifact
            where run_id=%s and algorithm_code=%s
              and lifecycle_status='research_candidate'
            """,
            (run_id, algorithm_code),
        ).fetchone()
        if not row:
            raise ModelHorizonStabilityError(f"冻结制品缺失：{algorithm_code}")
        return row

    @staticmethod
    def _selected_trial(connection: Any, run_id: UUID, algorithm_code: str) -> str:
        row = connection.execute(
            """
            select trial_code from model_research_parameter_trial
            where run_id=%s and algorithm_code=%s and selected=true
            """,
            (run_id, algorithm_code),
        ).fetchone()
        if not row:
            raise ModelHorizonStabilityError(f"冻结参数试验血缘缺失：{algorithm_code}")
        return str(row["trial_code"])

    @staticmethod
    def _summarize_horizon(
        algorithm_code: str,
        windows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        rank_ics = [float(item["mean_rank_ic"]) for item in windows]
        ndcgs = [float(item["mean_ndcg_at_20"]) for item in windows]
        cost_returns = [float(item["mean_top20_return_after_cost_proxy"]) for item in windows]
        positive = sum(value > 0 for value in rank_ics)
        assessment = (
            "stable_positive"
            if positive >= max(MINIMUM_WINDOWS_PER_HORIZON, len(windows) - 2)
            and median(rank_ics) > 0
            else "mixed"
            if positive >= 2
            else "weak"
        )
        return {
            "algorithm_code": algorithm_code,
            "horizon_days": ALGORITHM_HORIZONS[algorithm_code],
            "window_count": len(windows),
            "positive_rank_ic_windows": positive,
            "positive_cost_proxy_windows": sum(value > 0 for value in cost_returns),
            "median_rank_ic": round(median(rank_ics), 8),
            "worst_rank_ic": round(min(rank_ics), 8),
            "best_rank_ic": round(max(rank_ics), 8),
            "median_ndcg_at_20": round(median(ndcgs), 8),
            "assessment": assessment,
        }

    @staticmethod
    def _overall_assessment(summaries: list[dict[str, Any]]) -> str:
        states = [item["assessment"] for item in summaries]
        if states and all(value == "stable_positive" for value in states):
            return "cross_horizon_stable"
        if any(value == "weak" for value in states):
            return "horizon_divergence"
        return "mixed_but_observable"

    def _mark_failed(self, batch_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update model_horizon_stability_batch
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], batch_id),
                )
                connection.commit()
        except Exception:
            return
