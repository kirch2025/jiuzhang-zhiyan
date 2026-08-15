from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_portfolio_attribution_service import ModelPortfolioAttributionService
from .persistence import governed_json_value
from .short_backtest_service import ShortBacktestService

COMPARISON_VERSION = "jz-v14-port-horizon-r1-v1.0"
RULE_CODE = "PORT-HORIZON-R1"
CANDIDATE_VERSION = "2.1.0-port-horizon-r1"
ONLY_CHANGED_VARIABLE = "rebalance_trade_days_10_to_20"
PRIMARY_MODEL_VERSION = "jz-lightgbm_lambdarank-research-v1.4"
TWELVE = Decimal("0.000000000001")
MINIMUM_WINDOW_DAYS = 50


class ModelV14HorizonError(RuntimeError):
    """Raised when the single-variable V1.4 horizon comparison is invalid."""


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(
        governed_json_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


class ModelV14HorizonService:
    """Run the preregistered 10-day versus 20-day V1.4 Top30 comparison."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def latest(self) -> dict[str, Any] | None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select id, comparison_version, rule_code, status,
                       source_attribution_snapshot_id,
                       source_model_comparison_batch_id,
                       source_research_model_run_id,
                       baseline_backtest_run_id, candidate_backtest_run_id,
                       evaluation_start, evaluation_end,
                       only_changed_variable, registered_contract, summary,
                       evidence_fingerprint, assessment, error_message,
                       started_at, completed_at
                from backtest_v14_horizon_comparison
                order by started_at desc limit 1
                """
            ).fetchone()
            return dict(row) if row else None

    def run(self) -> dict[str, Any]:
        comparison_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._load_source(connection)
            existing = connection.execute(
                """
                select id, status, summary, evidence_fingerprint, assessment,
                       completed_at
                from backtest_v14_horizon_comparison
                where source_attribution_snapshot_id=%s
                  and comparison_version=%s and status='succeeded'
                order by completed_at desc limit 1
                """,
                (source["attribution_snapshot_id"], COMPARISON_VERSION),
            ).fetchone()
            if existing is not None:
                return {
                    "id": str(existing["id"]),
                    "status": existing["status"],
                    "evidence_fingerprint": existing["evidence_fingerprint"],
                    "assessment": existing["assessment"],
                    "completed_at": existing["completed_at"],
                    "reused": True,
                    **dict(existing["summary"] or {}),
                }
            contract = self._registered_contract(source)
            strategy_id = self._ensure_candidate_strategy(connection, source, contract)
            connection.execute(
                """
                insert into backtest_v14_horizon_comparison(
                    id, comparison_version, rule_code, status,
                    source_attribution_snapshot_id,
                    source_model_comparison_batch_id,
                    source_research_model_run_id,
                    baseline_backtest_run_id, candidate_strategy_version_id,
                    evaluation_start, evaluation_end, only_changed_variable,
                    registered_contract
                ) values (
                    %s, %s, %s, 'running', %s, %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
                """,
                (
                    comparison_id,
                    COMPARISON_VERSION,
                    RULE_CODE,
                    source["attribution_snapshot_id"],
                    source["source_batch_id"],
                    source["source_research_model_run_id"],
                    source["baseline_backtest_run_id"],
                    strategy_id,
                    source["evaluation_start"],
                    source["evaluation_end"],
                    ONLY_CHANGED_VARIABLE,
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
                schedule = self._schedule_audit(
                    connection,
                    source["baseline_backtest_run_id"],
                    candidate_run_id,
                )
                windows = self._window_evidence(
                    connection,
                    source["baseline_backtest_run_id"],
                    candidate_run_id,
                )
                evidence = self._comparison_evidence(
                    connection,
                    source,
                    candidate_run_id,
                    schedule,
                    windows,
                )
                assessment = self._assessment(evidence)
                summary = {
                    "rule_code": RULE_CODE,
                    "single_variable": ONLY_CHANGED_VARIABLE,
                    "source_attribution_snapshot_id": str(
                        source["attribution_snapshot_id"]
                    ),
                    "source_model_comparison_batch_id": str(source["source_batch_id"]),
                    "baseline_backtest_run_id": str(source["baseline_backtest_run_id"]),
                    "candidate_backtest_run_id": str(candidate_run_id),
                    "model_version": source["model_version"],
                    "artifact_checksum": source["artifact_checksum"],
                    "evaluation_start": source["evaluation_start"].isoformat(),
                    "evaluation_end": source["evaluation_end"].isoformat(),
                    "evaluation_role": "historical_replay_not_sealed",
                    "evidence": evidence,
                    "assessment": assessment,
                    "decision": self._decision(assessment),
                    "training_performed": False,
                    "model_parameter_changed": False,
                    "raw_model_score_changed": False,
                    "raw_model_ranking_changed": False,
                    "parameter_search_performed": False,
                    "model_promotion_authorized": False,
                    "automatic_execution": False,
                }
                governed_summary = governed_json_value(summary)
                fingerprint = hashlib.sha256(
                    _canonical(governed_summary).encode("utf-8")
                ).hexdigest()
                for window in windows:
                    connection.execute(
                        """
                        insert into backtest_v14_horizon_window_evidence(
                            comparison_id, sequence_number,
                            evaluation_start, evaluation_end, observation_days,
                            baseline_active_return, candidate_active_return,
                            active_return_delta, baseline_maximum_drawdown,
                            candidate_maximum_drawdown, maximum_drawdown_delta,
                            benchmark_path_identical
                        ) values (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true
                        )
                        """,
                        (
                            comparison_id,
                            window["sequence_number"],
                            window["evaluation_start"],
                            window["evaluation_end"],
                            window["observation_days"],
                            window["baseline_active_return"],
                            window["candidate_active_return"],
                            window["active_return_delta"],
                            window["baseline_maximum_drawdown"],
                            window["candidate_maximum_drawdown"],
                            window["maximum_drawdown_delta"],
                        ),
                    )
                connection.execute(
                    """
                    update backtest_v14_horizon_comparison
                    set status='succeeded', candidate_backtest_run_id=%s,
                        summary=%s, evidence_fingerprint=%s, assessment=%s,
                        completed_at=clock_timestamp()
                    where id=%s and status='running'
                    """,
                    (
                        candidate_run_id,
                        Jsonb(governed_summary),
                        fingerprint,
                        assessment,
                        comparison_id,
                    ),
                )
                connection.commit()
            return {
                "id": str(comparison_id),
                "status": "succeeded",
                "evidence_fingerprint": fingerprint,
                **governed_summary,
            }
        except Exception as exc:
            self._mark_failed(comparison_id, candidate_run_id, str(exc))
            raise

    @staticmethod
    def _load_source(connection: Any) -> dict[str, Any]:
        row = connection.execute(
            """
            select snapshot.id as attribution_snapshot_id,
                   snapshot.source_model_comparison_batch_id as source_batch_id,
                   snapshot.source_model_run_id as source_research_model_run_id,
                   snapshot.model_version, snapshot.artifact_checksum,
                   snapshot.diagnostic,
                   batch.evaluation_start, batch.evaluation_end,
                   item.backtest_run_id as baseline_backtest_run_id,
                   run.strategy_version_id, run.tradeability_run_id,
                   run.configuration
            from model_v14_economic_attribution_snapshot snapshot
            join backtest_model_comparison_batch batch
              on batch.id=snapshot.source_model_comparison_batch_id
             and batch.status='succeeded'
            join backtest_model_comparison_item item
              on item.batch_id=batch.id
             and item.signal_source='lightgbm_lambdarank'
            join backtest_run run on run.id=item.backtest_run_id
            where snapshot.status='evidence_ready'
              and snapshot.model_version=%s
              and run.status='succeeded'
              and run.governance_status='evidence_ready'
            order by snapshot.created_at desc limit 1
            """,
            (PRIMARY_MODEL_VERSION,),
        ).fetchone()
        if row is None:
            raise ModelV14HorizonError("没有可用于PORT-HORIZON-R1的V1.4归因基线")
        source = dict(row)
        configuration = dict(source["configuration"] or {})
        diagnosis = dict(source["diagnostic"] or {})
        rules = dict(diagnosis.get("rule_evaluations") or {})
        if not rules.get("model_signal_valid_portfolio_negative"):
            raise ModelV14HorizonError("V1.4归因尚未确认模型信号到组合层的传导断点")
        required = {
            "horizon_profile": "medium",
            "target_size": 30,
            "holding_trade_days": 20,
            "rebalance_trade_days": 10,
        }
        if any(configuration.get(key) != value for key, value in required.items()):
            raise ModelV14HorizonError("来源不是冻结的V1.4 Top30、20日持有、10日调仓基线")
        if configuration.get("portfolio_selection_rule", "top_n_full_refresh") != (
            "top_n_full_refresh"
        ):
            raise ModelV14HorizonError("来源组合形成规则已变化，禁止混入周期实验")
        if configuration.get("source_model_version") != PRIMARY_MODEL_VERSION:
            raise ModelV14HorizonError("来源LightGBM制品版本与V1.4归因不一致")
        if configuration.get("source_artifact_checksum") != source["artifact_checksum"]:
            raise ModelV14HorizonError("来源LightGBM制品校验和与V1.4归因不一致")
        return source

    @staticmethod
    def _registered_contract(source: dict[str, Any]) -> dict[str, Any]:
        baseline = dict(source["configuration"] or {})
        return {
            "rule_code": RULE_CODE,
            "only_changed_variable": ONLY_CHANGED_VARIABLE,
            "baseline_rebalance_trade_days": 10,
            "candidate_rebalance_trade_days": 20,
            "holding_trade_days": 20,
            "target_size": 30,
            "portfolio_selection_rule": "top_n_full_refresh",
            "same_model_run_id": str(source["source_research_model_run_id"]),
            "same_model_version": source["model_version"],
            "same_artifact_checksum": source["artifact_checksum"],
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
                    "minimum_signal_amount_cny",
                )
            },
            "acceptance_criteria": {
                "full_period_active_return_delta_minimum_exclusive": "0",
                "positive_non_overlapping_windows_required": 2,
                "non_overlapping_window_count": 2,
                "minimum_observation_days_per_window": MINIMUM_WINDOW_DAYS,
                "median_window_active_delta_minimum_exclusive": "0",
                "turnover_reduction_ratio_minimum": "0.25",
                "transaction_cost_reduction_ratio_minimum": "0.25",
                "maximum_drawdown_delta_minimum": "-0.02",
                "point_in_time_violation_count": 0,
                "accounting_identity_break_count": 0,
            },
            "evaluation_role": "historical_replay_not_sealed",
            "training_performed": False,
            "parameter_search_performed": False,
            "model_promotion_authorized": False,
            "automatic_execution": False,
        }

    @staticmethod
    def _ensure_candidate_strategy(
        connection: Any, source: dict[str, Any], contract: dict[str, Any]
    ) -> UUID:
        strategy_id = uuid5(NAMESPACE_URL, "jiuzhang:strategy:port-horizon-r1")
        configuration = {
            **dict(source["configuration"] or {}),
            "version": CANDIDATE_VERSION,
            "rebalance_trade_days": 20,
            "portfolio_selection_rule": "top_n_full_refresh",
            "portfolio_experiment_code": RULE_CODE,
            "only_changed_variable": ONLY_CHANGED_VARIABLE,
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
                lifecycle_status, configuration, configuration_fingerprint,
                created_by
            ) values (
                %s, 'jz-multifactor-medium-port-horizon-r1',
                'V1.4 Top30二十日周期对齐研究', %s, 'medium', 'draft',
                %s, %s, 'system_research'
            ) on conflict(strategy_code, version) do nothing
            """,
            (strategy_id, CANDIDATE_VERSION, Jsonb(configuration), fingerprint),
        )
        stored = connection.execute(
            """
            select id, configuration_fingerprint
            from backtest_strategy_version
            where strategy_code='jz-multifactor-medium-port-horizon-r1'
              and version=%s
            """,
            (CANDIDATE_VERSION,),
        ).fetchone()
        if stored is None or stored["configuration_fingerprint"] != fingerprint:
            raise ModelV14HorizonError("PORT-HORIZON-R1策略契约已存在但指纹不一致")
        return UUID(str(stored["id"]))

    @staticmethod
    def _run_snapshot(connection: Any, run_id: UUID) -> dict[str, Any]:
        row = connection.execute(
            """
            select metrics, point_in_time_violation_count,
                   accounting_identity_break_count, tradeability_run_id,
                   configuration
            from backtest_run
            where id=%s and status='succeeded'
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            raise ModelV14HorizonError("周期对照缺少成功回测运行")
        nav_rows = connection.execute(
            """
            select daily_return, benchmark_daily_return
            from backtest_nav_daily
            where run_id=%s and daily_return is not null
              and benchmark_daily_return is not null
            order by trade_date
            """,
            (run_id,),
        ).fetchall()
        beta = ModelPortfolioAttributionService._beta(
            [
                (_decimal(item["daily_return"]), _decimal(item["benchmark_daily_return"]))
                for item in nav_rows
            ]
        )
        metrics = dict(row["metrics"] or {})
        configuration = dict(row["configuration"] or {})
        return {
            "run_id": str(run_id),
            "tradeability_run_id": str(row["tradeability_run_id"]),
            "active_return": _metric(_decimal(metrics["active_return"])),
            "total_return": _metric(_decimal(metrics["total_return"])),
            "benchmark_return": _metric(_decimal(metrics["benchmark_return"])),
            "maximum_drawdown": _metric(_decimal(metrics["maximum_drawdown"])),
            "turnover": _metric(_decimal(metrics["turnover"])),
            "transaction_cost_cny": str(metrics["transaction_cost_cny"]),
            "realized_internal_beta": _metric(beta),
            "beta_aligned_days": len(nav_rows),
            "point_in_time_violation_count": int(
                row["point_in_time_violation_count"] or 0
            ),
            "accounting_identity_break_count": int(
                row["accounting_identity_break_count"] or 0
            ),
            "source_model_version": configuration.get("source_model_version"),
            "source_artifact_checksum": configuration.get("source_artifact_checksum"),
            "target_size": int(configuration.get("target_size") or 0),
            "holding_trade_days": int(configuration.get("holding_trade_days") or 0),
            "rebalance_trade_days": int(
                configuration.get("rebalance_trade_days") or 0
            ),
            "portfolio_selection_rule": configuration.get(
                "portfolio_selection_rule", "top_n_full_refresh"
            ),
        }

    @staticmethod
    def _signal_rows(connection: Any, run_id: UUID) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in connection.execute(
                """
                select signal_trade_date, execution_trade_date, ts_code,
                       universe_rank, model_score, selected_for_target
                from backtest_signal_candidate
                where run_id=%s
                order by signal_trade_date, universe_rank, ts_code
                """,
                (run_id,),
            ).fetchall()
        ]

    @classmethod
    def _schedule_audit(
        cls, connection: Any, baseline_run_id: UUID, candidate_run_id: UUID
    ) -> dict[str, Any]:
        baseline_rows = cls._signal_rows(connection, baseline_run_id)
        candidate_rows = cls._signal_rows(connection, candidate_run_id)
        if not baseline_rows or not candidate_rows:
            raise ModelV14HorizonError("周期对照缺少逐调仓排名证据")
        baseline_by_date: dict[Any, list[dict[str, Any]]] = {}
        candidate_by_date: dict[Any, list[dict[str, Any]]] = {}
        for row in baseline_rows:
            baseline_by_date.setdefault(row["signal_trade_date"], []).append(row)
        for row in candidate_rows:
            candidate_by_date.setdefault(row["signal_trade_date"], []).append(row)
        baseline_dates = sorted(baseline_by_date)
        candidate_dates = sorted(candidate_by_date)
        expected_candidate_dates = baseline_dates[::2]
        schedule_aligned = candidate_dates == expected_candidate_dates
        rankings_identical = schedule_aligned
        selected_identical = schedule_aligned
        for signal_date in candidate_dates:
            baseline_daily = baseline_by_date.get(signal_date, [])
            candidate_daily = candidate_by_date.get(signal_date, [])
            baseline_ranking = [
                (item["ts_code"], int(item["universe_rank"]), float(item["model_score"]))
                for item in baseline_daily
            ]
            candidate_ranking = [
                (item["ts_code"], int(item["universe_rank"]), float(item["model_score"]))
                for item in candidate_daily
            ]
            rankings_identical = rankings_identical and (
                baseline_ranking == candidate_ranking
            )
            baseline_selected = {
                item["ts_code"] for item in baseline_daily if item["selected_for_target"]
            }
            candidate_selected = {
                item["ts_code"] for item in candidate_daily if item["selected_for_target"]
            }
            selected_identical = selected_identical and (
                len(baseline_selected) == 30
                and len(candidate_selected) == 30
                and baseline_selected == candidate_selected
            )
        return {
            "baseline_rebalance_count": len(baseline_dates),
            "candidate_rebalance_count": len(candidate_dates),
            "candidate_dates_are_every_other_baseline_date": schedule_aligned,
            "shared_date_raw_rankings_identical": rankings_identical,
            "shared_date_top30_identical": selected_identical,
        }

    @staticmethod
    def _compound(values: list[Decimal]) -> Decimal:
        result = Decimal("1")
        for value in values:
            result *= Decimal("1") + value
        return result - Decimal("1")

    @staticmethod
    def _maximum_drawdown(values: list[Decimal]) -> Decimal:
        nav = Decimal("1")
        peak = Decimal("1")
        maximum_drawdown = Decimal("0")
        for value in values:
            nav *= Decimal("1") + value
            peak = max(peak, nav)
            maximum_drawdown = min(maximum_drawdown, nav / peak - Decimal("1"))
        return maximum_drawdown

    @classmethod
    def _window_evidence(
        cls, connection: Any, baseline_run_id: UUID, candidate_run_id: UUID
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select baseline.trade_date,
                   baseline.daily_return as baseline_daily_return,
                   candidate.daily_return as candidate_daily_return,
                   baseline.benchmark_daily_return as baseline_benchmark_return,
                   candidate.benchmark_daily_return as candidate_benchmark_return
            from backtest_nav_daily baseline
            join backtest_nav_daily candidate
              on candidate.trade_date=baseline.trade_date
             and candidate.run_id=%s
            where baseline.run_id=%s
              and baseline.daily_return is not null
              and candidate.daily_return is not null
              and baseline.benchmark_daily_return is not null
              and candidate.benchmark_daily_return is not null
            order by baseline.trade_date
            """,
            (candidate_run_id, baseline_run_id),
        ).fetchall()
        if len(rows) < MINIMUM_WINDOW_DAYS * 2:
            raise ModelV14HorizonError("周期对照不足两个至少50日的非重叠窗口")
        split = len(rows) // 2
        windows = (rows[:split], rows[split:])
        results: list[dict[str, Any]] = []
        for sequence_number, window in enumerate(windows, start=1):
            baseline_returns = [
                _decimal(item["baseline_daily_return"]) for item in window
            ]
            candidate_returns = [
                _decimal(item["candidate_daily_return"]) for item in window
            ]
            baseline_benchmark = [
                _decimal(item["baseline_benchmark_return"]) for item in window
            ]
            candidate_benchmark = [
                _decimal(item["candidate_benchmark_return"]) for item in window
            ]
            benchmark_identical = baseline_benchmark == candidate_benchmark
            if not benchmark_identical:
                raise ModelV14HorizonError("基线与候选窗口的内部基准路径不一致")
            benchmark_return = cls._compound(baseline_benchmark)
            baseline_active = cls._compound(baseline_returns) - benchmark_return
            candidate_active = cls._compound(candidate_returns) - benchmark_return
            baseline_drawdown = cls._maximum_drawdown(baseline_returns)
            candidate_drawdown = cls._maximum_drawdown(candidate_returns)
            results.append(
                {
                    "sequence_number": sequence_number,
                    "evaluation_start": window[0]["trade_date"],
                    "evaluation_end": window[-1]["trade_date"],
                    "observation_days": len(window),
                    "baseline_active_return": _metric(baseline_active),
                    "candidate_active_return": _metric(candidate_active),
                    "active_return_delta": _metric(candidate_active - baseline_active),
                    "baseline_maximum_drawdown": _metric(baseline_drawdown),
                    "candidate_maximum_drawdown": _metric(candidate_drawdown),
                    "maximum_drawdown_delta": _metric(
                        candidate_drawdown - baseline_drawdown
                    ),
                    "benchmark_path_identical": benchmark_identical,
                }
            )
        return results

    @classmethod
    def _comparison_evidence(
        cls,
        connection: Any,
        source: dict[str, Any],
        candidate_run_id: UUID,
        schedule: dict[str, Any],
        windows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        baseline = cls._run_snapshot(connection, source["baseline_backtest_run_id"])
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
            -turnover_delta / baseline_turnover
            if baseline_turnover > 0
            else Decimal("0")
        )
        baseline_cost = _decimal(baseline["transaction_cost_cny"])
        candidate_cost = _decimal(candidate["transaction_cost_cny"])
        cost_delta = candidate_cost - baseline_cost
        cost_reduction = (
            -cost_delta / baseline_cost if baseline_cost > 0 else Decimal("0")
        )
        window_deltas = [_decimal(item["active_return_delta"]) for item in windows]
        positive_windows = sum(value > 0 for value in window_deltas)
        median_window_delta = median(window_deltas)
        same_fixed_contract = (
            baseline["tradeability_run_id"] == str(source["tradeability_run_id"])
            and candidate["tradeability_run_id"] == str(source["tradeability_run_id"])
            and baseline["source_model_version"] == candidate["source_model_version"]
            == source["model_version"]
            and baseline["source_artifact_checksum"]
            == candidate["source_artifact_checksum"]
            == source["artifact_checksum"]
            and baseline["target_size"] == candidate["target_size"] == 30
            and baseline["holding_trade_days"]
            == candidate["holding_trade_days"]
            == 20
            and baseline["rebalance_trade_days"] == 10
            and candidate["rebalance_trade_days"] == 20
            and baseline["portfolio_selection_rule"]
            == candidate["portfolio_selection_rule"]
            == "top_n_full_refresh"
        )
        integrity_ready = (
            same_fixed_contract
            and schedule["candidate_dates_are_every_other_baseline_date"]
            and schedule["shared_date_raw_rankings_identical"]
            and schedule["shared_date_top30_identical"]
            and all(item["benchmark_path_identical"] for item in windows)
            and baseline["point_in_time_violation_count"] == 0
            and candidate["point_in_time_violation_count"] == 0
            and baseline["accounting_identity_break_count"] == 0
            and candidate["accounting_identity_break_count"] == 0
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
            "schedule_audit": schedule,
            "windows": windows,
            "positive_active_delta_windows": positive_windows,
            "required_positive_windows": 2,
            "median_window_active_delta": _metric(median_window_delta),
            "integrity_ready": integrity_ready,
            "only_changed_variable_verified": same_fixed_contract,
            "training_performed": False,
            "raw_model_scores_changed": False,
            "raw_model_ranking_changed": False,
            "parameter_search_performed": False,
        }

    @staticmethod
    def _assessment(evidence: dict[str, Any]) -> str:
        if not evidence["integrity_ready"] or not evidence[
            "only_changed_variable_verified"
        ]:
            return "invalid"
        delta = evidence["delta"]
        active_delta = _decimal(delta["active_return"])
        drawdown_delta = _decimal(delta["maximum_drawdown"])
        turnover_reduction = _decimal(delta["turnover_reduction_ratio"])
        cost_reduction = _decimal(delta["transaction_cost_reduction_ratio"])
        median_window_delta = _decimal(evidence["median_window_active_delta"])
        multi_window = evidence["positive_active_delta_windows"] >= 2
        if (
            active_delta > 0
            and multi_window
            and median_window_delta > 0
            and turnover_reduction >= Decimal("0.25")
            and cost_reduction >= Decimal("0.25")
            and drawdown_delta >= Decimal("-0.02")
        ):
            return "promising"
        if active_delta <= 0 or not multi_window or drawdown_delta < Decimal("-0.02"):
            return "rejected"
        return "mixed"

    @staticmethod
    def _decision(assessment: str) -> str:
        if assessment == "promising":
            return (
                "周期对齐在本次历史重放中通过预注册门槛；冻结候选，仅进入未来人工观察，"
                "不晋级模型、不改变周一盘中规则。"
            )
        if assessment == "mixed":
            return (
                "周期对齐仅有局部改善，未通过全部门槛；保持原组合和V1.4冻结，"
                "不得事后搜索其他调仓周期。"
            )
        if assessment == "rejected":
            return (
                "周期对齐未改善成本后主动收益或跨窗口稳定性；拒绝候选，保持原组合和"
                "V1.4冻结，不再搜索其他调仓周期。"
            )
        return "实验完整性未通过；任何结果均不得用于研究决策。"

    def _mark_failed(
        self, comparison_id: UUID, candidate_run_id: UUID | None, message: str
    ) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_v14_horizon_comparison
                    set status='failed', candidate_backtest_run_id=%s,
                        error_message=%s, completed_at=clock_timestamp()
                    where id=%s and status='running'
                    """,
                    (candidate_run_id, message[:2000], comparison_id),
                )
                connection.commit()
        except Exception:
            return
