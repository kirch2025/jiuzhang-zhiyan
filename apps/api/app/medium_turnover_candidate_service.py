from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_portfolio_attribution_service import ModelPortfolioAttributionService
from .short_backtest_service import ShortBacktestService

COMPARISON_VERSION = "jz-port-turn-m1-comparison-v1.0"
CANDIDATE_VERSION = "2.1.0-port-turn-m1"
RULE_CODE = "PORT-TURN-M1"
ENTRY_RANK = 30
RETENTION_RANK = 60
TWELVE = Decimal("0.000000000001")


class MediumTurnoverCandidateError(RuntimeError):
    """Raised when the medium-horizon turnover candidate is not auditable."""


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class MediumTurnoverCandidateService:
    """Replay one fixed Top30-entry/Top60-retention rule on frozen LightGBM scores."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(
        self, source_model_comparison_batch_id: UUID | None = None
    ) -> dict[str, Any]:
        batch_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._load_source(connection, source_model_comparison_batch_id)
            contract = self._registered_contract(source)
            strategy_id = self._ensure_candidate_strategy(connection, source, contract)
            connection.execute(
                """
                insert into backtest_medium_turnover_comparison_batch(
                    id, comparison_version, status,
                    source_model_comparison_batch_id,
                    source_research_model_run_id, baseline_backtest_run_id,
                    candidate_strategy_version_id, evaluation_start, evaluation_end,
                    registered_contract
                ) values (%s, %s, 'running', %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    batch_id,
                    COMPARISON_VERSION,
                    source["source_batch_id"],
                    source["source_research_model_run_id"],
                    source["baseline_backtest_run_id"],
                    strategy_id,
                    source["evaluation_start"],
                    source["evaluation_end"],
                    Jsonb(contract),
                ),
            )
            connection.commit()

        candidate_run_id: UUID | None = None
        try:
            runner = ShortBacktestService(self.store)
            candidate_run_id = runner.prepare(
                source["evaluation_start"],
                source["evaluation_end"],
                horizon_profile="medium",
                strategy_version_id=strategy_id,
                signal_source="lightgbm_lambdarank",
                source_research_model_run_id=source["source_research_model_run_id"],
                tradeability_run_id=source["tradeability_run_id"],
            )
            runner.run(candidate_run_id)
            with open_database(self.store) as connection:
                windows, ranking_identical = self._rebalance_evidence(
                    connection,
                    source["baseline_backtest_run_id"],
                    candidate_run_id,
                )
                evidence = self._comparison_evidence(
                    connection,
                    source["baseline_backtest_run_id"],
                    candidate_run_id,
                    source["tradeability_run_id"],
                    windows,
                    ranking_identical,
                )
                assessment = self._assessment(evidence)
                summary = {
                    "rule_code": RULE_CODE,
                    "single_variable": "top30_entry_top60_retention_forced_exit",
                    "source_model_comparison_batch_id": str(source["source_batch_id"]),
                    "baseline_backtest_run_id": str(source["baseline_backtest_run_id"]),
                    "candidate_backtest_run_id": str(candidate_run_id),
                    "evaluation_start": source["evaluation_start"].isoformat(),
                    "evaluation_end": source["evaluation_end"].isoformat(),
                    "evaluation_role": "historical_replay_not_sealed",
                    "evidence": evidence,
                    "assessment": assessment,
                    "active_return_positive": (
                        _decimal(evidence["candidate"]["active_return"]) > 0
                    ),
                    "parameter_search_performed": False,
                    "model_promotion_authorized": False,
                    "automatic_execution": False,
                }
                fingerprint = hashlib.sha256(
                    _canonical(summary).encode("utf-8")
                ).hexdigest()
                for window in windows:
                    connection.execute(
                        """
                        insert into backtest_medium_turnover_rebalance_audit(
                            batch_id, signal_trade_date, execution_trade_date,
                            entry_rank, retention_rank,
                            baseline_selected_count, candidate_selected_count,
                            overlap_count, buffered_retention_count, forced_exit_count,
                            baseline_selected_codes, candidate_selected_codes,
                            raw_model_ranking_changed, known_at
                        ) values (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, false, %s
                        )
                        """,
                        (
                            batch_id,
                            window["signal_trade_date"],
                            window["execution_trade_date"],
                            ENTRY_RANK,
                            RETENTION_RANK,
                            window["baseline_selected_count"],
                            window["candidate_selected_count"],
                            window["overlap_count"],
                            window["buffered_retention_count"],
                            window["forced_exit_count"],
                            Jsonb(window["baseline_selected_codes"]),
                            Jsonb(window["candidate_selected_codes"]),
                            window["known_at"],
                        ),
                    )
                connection.execute(
                    """
                    update backtest_medium_turnover_comparison_batch
                    set status='succeeded', candidate_backtest_run_id=%s,
                        summary=%s, evidence_fingerprint=%s, assessment=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (candidate_run_id, Jsonb(summary), fingerprint, assessment, batch_id),
                )
                connection.commit()
            return {
                "batch_id": str(batch_id),
                "status": "succeeded",
                "evidence_fingerprint": fingerprint,
                **summary,
            }
        except Exception as exc:
            self._mark_failed(batch_id, candidate_run_id, str(exc))
            raise

    @staticmethod
    def _load_source(
        connection: Any, source_model_comparison_batch_id: UUID | None
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            select batch.id as source_batch_id,
                   batch.evaluation_start, batch.evaluation_end,
                   batch.source_research_model_run_id,
                   item.backtest_run_id as baseline_backtest_run_id,
                   run.tradeability_run_id, run.configuration
            from backtest_model_comparison_batch batch
            join backtest_model_comparison_item item
              on item.batch_id=batch.id
             and item.signal_source='lightgbm_lambdarank'
            join backtest_run run on run.id=item.backtest_run_id
            where batch.status='succeeded'
              and run.status='succeeded'
              and run.governance_status='evidence_ready'
              and (%s::uuid is null or batch.id=%s)
            order by batch.completed_at desc
            limit 1
            """,
            (source_model_comparison_batch_id, source_model_comparison_batch_id),
        ).fetchone()
        if row is None:
            raise MediumTurnoverCandidateError(
                "没有可用于PORT-TURN-M1的LightGBM公平回测基线"
            )
        source = dict(row)
        configuration = dict(source["configuration"] or {})
        if source["source_research_model_run_id"] is None:
            raise MediumTurnoverCandidateError("公平回测缺少冻结LightGBM模型血缘")
        if (
            configuration.get("horizon_profile") != "medium"
            or int(configuration.get("target_size") or 0) != ENTRY_RANK
        ):
            raise MediumTurnoverCandidateError("来源不是冻结的中期Top30组合")
        return source

    @staticmethod
    def _registered_contract(source: dict[str, Any]) -> dict[str, Any]:
        baseline = dict(source["configuration"] or {})
        return {
            "rule_code": RULE_CODE,
            "decision_time": "T-1_close_confirmed",
            "entry_rank_lte": ENTRY_RANK,
            "retain_rank_lte": RETENTION_RANK,
            "force_exit_rank_gt": RETENTION_RANK,
            "maximum_replacements_per_rebalance": None,
            "portfolio_target_size": ENTRY_RANK,
            "raw_model_scores_changed": False,
            "raw_model_ranking_changed": False,
            "model_parameters_changed": False,
            "same_dates": True,
            "same_tradeability_run_id": str(source["tradeability_run_id"]),
            "same_cost_configuration": {
                key: baseline.get(key)
                for key in (
                    "commission_rate",
                    "minimum_commission_cny",
                    "stamp_duty_rate",
                    "slippage_bps",
                    "max_participation_rate",
                )
            },
            "acceptance_criteria": {
                "active_return_delta_minimum_exclusive": "0",
                "turnover_reduction_ratio_minimum": "0.25",
                "transaction_cost_reduction_ratio_minimum": "0.25",
                "maximum_drawdown_delta_minimum": "-0.02",
                "point_in_time_violation_count": 0,
                "accounting_identity_break_count": 0,
            },
            "evaluation_role": "historical_replay_not_sealed",
            "parameter_search_performed": False,
            "automatic_execution": False,
        }

    @staticmethod
    def _ensure_candidate_strategy(
        connection: Any, source: dict[str, Any], contract: dict[str, Any]
    ) -> UUID:
        strategy_id = uuid5(NAMESPACE_URL, "jiuzhang:strategy:port-turn-m1")
        configuration = {
            **dict(source["configuration"] or {}),
            "version": CANDIDATE_VERSION,
            "portfolio_selection_rule": "turn_m1_top30_entry_top60_retain_forced_exit",
            "entry_rank_lte": ENTRY_RANK,
            "retain_rank_lte": RETENTION_RANK,
            "force_exit_rank_gt": RETENTION_RANK,
            "maximum_replacements_per_rebalance": None,
            "automatic_execution": False,
            "live_trading_enabled": False,
            "research_contract": contract,
        }
        fingerprint = hashlib.sha256(
            _canonical(configuration).encode("utf-8")
        ).hexdigest()
        connection.execute(
            """
            insert into backtest_strategy_version(
                id, strategy_code, strategy_name, version, horizon_profile,
                lifecycle_status, configuration, configuration_fingerprint, created_by
            ) values (
                %s, 'jz-multifactor-medium-port-turn-m1',
                '中期LightGBM Top30进入Top60保留研究', %s, 'medium', 'draft',
                %s, %s, 'system_research'
            )
            on conflict(strategy_code, version) do update
            set configuration=excluded.configuration,
                configuration_fingerprint=excluded.configuration_fingerprint,
                lifecycle_status='draft'
            """,
            (strategy_id, CANDIDATE_VERSION, Jsonb(configuration), fingerprint),
        )
        return strategy_id

    @staticmethod
    def _run_snapshot(connection: Any, run_id: UUID) -> dict[str, Any]:
        run = connection.execute(
            """
            select metrics, point_in_time_violation_count,
                   accounting_identity_break_count, tradeability_run_id,
                   configuration
            from backtest_run
            where id=%s and status='succeeded'
            """,
            (run_id,),
        ).fetchone()
        if run is None:
            raise MediumTurnoverCandidateError("换手缓冲对照缺少成功回测运行")
        nav_rows = connection.execute(
            """
            select daily_return, benchmark_daily_return
            from backtest_nav_daily
            where run_id=%s
              and daily_return is not null
              and benchmark_daily_return is not null
            order by trade_date
            """,
            (run_id,),
        ).fetchall()
        beta = ModelPortfolioAttributionService._beta(
            [
                (_decimal(row["daily_return"]), _decimal(row["benchmark_daily_return"]))
                for row in nav_rows
            ]
        )
        metrics = dict(run["metrics"] or {})
        return {
            "run_id": str(run_id),
            "tradeability_run_id": str(run["tradeability_run_id"]),
            "active_return": _metric(_decimal(metrics["active_return"])),
            "total_return": _metric(_decimal(metrics["total_return"])),
            "maximum_drawdown": _metric(_decimal(metrics["maximum_drawdown"])),
            "turnover": _metric(_decimal(metrics["turnover"])),
            "transaction_cost_cny": str(metrics["transaction_cost_cny"]),
            "realized_internal_beta": _metric(beta),
            "beta_aligned_days": len(nav_rows),
            "point_in_time_violation_count": int(
                run["point_in_time_violation_count"] or 0
            ),
            "accounting_identity_break_count": int(
                run["accounting_identity_break_count"] or 0
            ),
            "source_artifact_checksum": dict(run["configuration"] or {}).get(
                "source_artifact_checksum"
            ),
        }

    @classmethod
    def _rebalance_evidence(
        cls, connection: Any, baseline_run_id: UUID, candidate_run_id: UUID
    ) -> tuple[list[dict[str, Any]], bool]:
        def candidate_rows(run_id: UUID) -> list[dict[str, Any]]:
            return [
                dict(row)
                for row in connection.execute(
                    """
                    select signal_trade_date, execution_trade_date, ts_code,
                           universe_rank, model_score, selected_for_target, known_at
                    from backtest_signal_candidate
                    where run_id=%s
                    order by signal_trade_date, universe_rank, ts_code
                    """,
                    (run_id,),
                ).fetchall()
            ]

        baseline_rows = candidate_rows(baseline_run_id)
        candidate_rows_value = candidate_rows(candidate_run_id)
        if not baseline_rows or not candidate_rows_value:
            raise MediumTurnoverCandidateError("换手缓冲缺少逐调仓候选证据")
        baseline_by_date: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        candidate_by_date: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for row in baseline_rows:
            baseline_by_date[row["signal_trade_date"]].append(row)
        for row in candidate_rows_value:
            candidate_by_date[row["signal_trade_date"]].append(row)
        if set(baseline_by_date) != set(candidate_by_date):
            raise MediumTurnoverCandidateError("基线与候选调仓日期不一致")

        ranking_identical = True
        windows: list[dict[str, Any]] = []
        for signal_date in sorted(baseline_by_date):
            baseline_daily = baseline_by_date[signal_date]
            candidate_daily = candidate_by_date[signal_date]
            baseline_ranking = [
                (row["ts_code"], int(row["universe_rank"]), float(row["model_score"]))
                for row in baseline_daily
            ]
            candidate_ranking = [
                (row["ts_code"], int(row["universe_rank"]), float(row["model_score"]))
                for row in candidate_daily
            ]
            ranking_identical = ranking_identical and baseline_ranking == candidate_ranking
            baseline_selected = [
                str(row["ts_code"]) for row in baseline_daily if row["selected_for_target"]
            ]
            candidate_selected = [
                str(row["ts_code"])
                for row in candidate_daily
                if row["selected_for_target"]
            ]
            if len(baseline_selected) != ENTRY_RANK or len(candidate_selected) != ENTRY_RANK:
                raise MediumTurnoverCandidateError("Top30目标成员证据不完整")
            rank_by_code = {
                str(row["ts_code"]): int(row["universe_rank"])
                for row in candidate_daily
            }
            held_codes = {
                str(row["ts_code"])
                for row in connection.execute(
                    """
                    select ts_code from backtest_position_daily
                    where run_id=%s and trade_date=%s
                    """,
                    (candidate_run_id, signal_date),
                ).fetchall()
            }
            selected_set = set(candidate_selected)
            buffered = sum(
                1
                for code in selected_set
                if ENTRY_RANK < rank_by_code.get(code, RETENTION_RANK + 1) <= RETENTION_RANK
            )
            forced_exits = sum(
                1
                for code in held_codes
                if code not in selected_set
                and rank_by_code.get(code, RETENTION_RANK + 1) > RETENTION_RANK
            )
            windows.append(
                {
                    "signal_trade_date": signal_date,
                    "execution_trade_date": candidate_daily[0]["execution_trade_date"],
                    "baseline_selected_count": len(baseline_selected),
                    "candidate_selected_count": len(candidate_selected),
                    "overlap_count": len(set(baseline_selected) & selected_set),
                    "buffered_retention_count": buffered,
                    "forced_exit_count": forced_exits,
                    "baseline_selected_codes": baseline_selected,
                    "candidate_selected_codes": candidate_selected,
                    "known_at": candidate_daily[0]["known_at"],
                }
            )
        return windows, ranking_identical

    @classmethod
    def _comparison_evidence(
        cls,
        connection: Any,
        baseline_run_id: UUID,
        candidate_run_id: UUID,
        expected_tradeability_run_id: UUID,
        windows: list[dict[str, Any]],
        ranking_identical: bool,
    ) -> dict[str, Any]:
        baseline = cls._run_snapshot(connection, baseline_run_id)
        candidate = cls._run_snapshot(connection, candidate_run_id)
        active_delta = _decimal(candidate["active_return"]) - _decimal(
            baseline["active_return"]
        )
        drawdown_delta = _decimal(candidate["maximum_drawdown"]) - _decimal(
            baseline["maximum_drawdown"]
        )
        turnover_delta = _decimal(candidate["turnover"]) - _decimal(
            baseline["turnover"]
        )
        baseline_turnover = _decimal(baseline["turnover"])
        turnover_reduction = (
            -turnover_delta / baseline_turnover if baseline_turnover > 0 else Decimal("0")
        )
        baseline_cost = _decimal(baseline["transaction_cost_cny"])
        candidate_cost = _decimal(candidate["transaction_cost_cny"])
        cost_delta = candidate_cost - baseline_cost
        cost_reduction = -cost_delta / baseline_cost if baseline_cost > 0 else Decimal("0")
        integrity_ready = (
            ranking_identical
            and baseline["tradeability_run_id"] == str(expected_tradeability_run_id)
            and candidate["tradeability_run_id"] == str(expected_tradeability_run_id)
            and baseline["source_artifact_checksum"]
            == candidate["source_artifact_checksum"]
            and baseline["point_in_time_violation_count"] == 0
            and candidate["point_in_time_violation_count"] == 0
            and baseline["accounting_identity_break_count"] == 0
            and candidate["accounting_identity_break_count"] == 0
            and bool(windows)
        )
        return {
            "baseline": baseline,
            "candidate": candidate,
            "delta": {
                "active_return": _metric(active_delta),
                "maximum_drawdown": _metric(drawdown_delta),
                "turnover": _metric(turnover_delta),
                "turnover_reduction_ratio": _metric(turnover_reduction),
                "transaction_cost_cny": _metric(cost_delta),
                "transaction_cost_reduction_ratio": _metric(cost_reduction),
                "realized_internal_beta": _metric(
                    _decimal(candidate["realized_internal_beta"])
                    - _decimal(baseline["realized_internal_beta"])
                ),
            },
            "rebalance_audit": {
                "rebalance_count": len(windows),
                "average_overlap_vs_baseline": _metric(
                    Decimal(sum(int(row["overlap_count"]) for row in windows))
                    / Decimal(len(windows))
                ),
                "average_buffered_retentions": _metric(
                    Decimal(
                        sum(int(row["buffered_retention_count"]) for row in windows)
                    )
                    / Decimal(len(windows))
                ),
                "maximum_buffered_retentions": max(
                    int(row["buffered_retention_count"]) for row in windows
                ),
                "forced_exit_count": sum(
                    int(row["forced_exit_count"]) for row in windows
                ),
                "all_target_counts_complete": all(
                    int(row["baseline_selected_count"]) == ENTRY_RANK
                    and int(row["candidate_selected_count"]) == ENTRY_RANK
                    for row in windows
                ),
            },
            "integrity_ready": integrity_ready,
            "raw_model_ranking_identical": ranking_identical,
            "model_parameters_changed": False,
            "raw_model_scores_changed": False,
            "parameter_search_performed": False,
            "same_tradeability_run": True,
        }

    @staticmethod
    def _assessment(evidence: dict[str, Any]) -> str:
        if not evidence["integrity_ready"]:
            return "invalid"
        if not evidence["rebalance_audit"]["all_target_counts_complete"]:
            return "invalid"
        delta = evidence["delta"]
        active_delta = _decimal(delta["active_return"])
        drawdown_delta = _decimal(delta["maximum_drawdown"])
        turnover_reduction = _decimal(delta["turnover_reduction_ratio"])
        cost_reduction = _decimal(delta["transaction_cost_reduction_ratio"])
        if (
            active_delta > 0
            and turnover_reduction >= Decimal("0.25")
            and cost_reduction >= Decimal("0.25")
            and drawdown_delta >= Decimal("-0.02")
        ):
            return "promising"
        if active_delta <= 0 or drawdown_delta < Decimal("-0.02"):
            return "rejected"
        return "mixed"

    def _mark_failed(
        self, batch_id: UUID, candidate_run_id: UUID | None, message: str
    ) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_medium_turnover_comparison_batch
                    set status='failed', candidate_backtest_run_id=%s,
                        error_message=%s, completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (candidate_run_id, message[:1000], batch_id),
                )
                connection.commit()
        except Exception:
            return
