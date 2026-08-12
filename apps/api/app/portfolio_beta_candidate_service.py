import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_portfolio_attribution_service import ModelPortfolioAttributionService
from .short_backtest_service import ShortBacktestService

COMPARISON_VERSION = "jz-port-beta-r1-comparison-v1.0"
CANDIDATE_VERSION = "2.1.0-port-beta-r1"
RULE_CODE = "PORT-BETA-R1"
TWELVE = Decimal("0.000000000001")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class PortfolioBetaCandidateError(RuntimeError):
    """Raised when the preregistered PORT-BETA-R1 comparison is not auditable."""


class PortfolioBetaCandidateService:
    """Run one rank-preserving portfolio Beta constraint against the frozen baseline."""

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
            candidate_strategy_id = self._ensure_candidate_strategy(
                connection, source, contract
            )
            connection.execute(
                """
                insert into backtest_port_beta_comparison_batch(
                    id, comparison_version, status,
                    source_model_comparison_batch_id,
                    source_research_model_run_id, baseline_backtest_run_id,
                    evaluation_start, evaluation_end,
                    candidate_strategy_version_id, registered_contract,
                    model_parameter_changed, ranking_changed,
                    automatic_execution_allowed
                ) values (
                    %s, %s, 'running', %s, %s, %s, %s, %s, %s, %s,
                    false, false, false
                )
                """,
                (
                    batch_id,
                    COMPARISON_VERSION,
                    source["source_batch_id"],
                    source["source_research_model_run_id"],
                    source["baseline_backtest_run_id"],
                    source["evaluation_start"],
                    source["evaluation_end"],
                    candidate_strategy_id,
                    Jsonb(contract),
                ),
            )
            connection.commit()

        service = ShortBacktestService(self.store)
        candidate_run_id: UUID | None = None
        try:
            candidate_run_id = service.prepare(
                source["evaluation_start"],
                source["evaluation_end"],
                horizon_profile="medium",
                strategy_version_id=candidate_strategy_id,
                signal_source="lightgbm_lambdarank",
                source_research_model_run_id=source["source_research_model_run_id"],
                tradeability_run_id=source["tradeability_run_id"],
            )
            service.run(candidate_run_id)
            with open_database(self.store) as connection:
                evidence = self._comparison_evidence(
                    connection,
                    source["baseline_backtest_run_id"],
                    candidate_run_id,
                    source["tradeability_run_id"],
                )
                assessment = self._assessment(evidence)
                summary = {
                    "rule_code": RULE_CODE,
                    "single_variable": "minimum_portfolio_beta_floor",
                    "source_model_comparison_batch_id": str(source["source_batch_id"]),
                    "baseline_backtest_run_id": str(source["baseline_backtest_run_id"]),
                    "candidate_backtest_run_id": str(candidate_run_id),
                    "evaluation_start": source["evaluation_start"].isoformat(),
                    "evaluation_end": source["evaluation_end"].isoformat(),
                    "evidence": evidence,
                    "assessment": assessment,
                    "positive_return_required": False,
                    "model_promotion_authorized": False,
                    "automatic_execution": False,
                }
                fingerprint = hashlib.sha256(
                    _canonical(summary).encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    update backtest_port_beta_comparison_batch
                    set status='succeeded', candidate_backtest_run_id=%s,
                        summary=%s, evidence_fingerprint=%s, assessment=%s,
                        model_parameter_changed=false, ranking_changed=false,
                        automatic_execution_allowed=false,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (
                        candidate_run_id,
                        Jsonb(summary),
                        fingerprint,
                        assessment,
                        batch_id,
                    ),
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
                   run.tradeability_run_id, run.configuration,
                   strategy.strategy_name
            from backtest_model_comparison_batch batch
            join backtest_model_comparison_item item
              on item.batch_id=batch.id
             and item.signal_source='lightgbm_lambdarank'
            join backtest_run run on run.id=item.backtest_run_id
            join backtest_strategy_version strategy on strategy.id=run.strategy_version_id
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
            raise PortfolioBetaCandidateError("没有可用于PORT-BETA-R1的LightGBM公平回测基线")
        source = dict(row)
        if source["source_research_model_run_id"] is None:
            raise PortfolioBetaCandidateError("公平回测缺少冻结LightGBM模型血缘")
        return source

    @staticmethod
    def _registered_contract(source: dict[str, Any]) -> dict[str, Any]:
        baseline_configuration = dict(source["configuration"] or {})
        return {
            "rule_code": RULE_CODE,
            "decision_time": "T-1_close_confirmed",
            "beta_benchmark": "authoritative_a_share_daily_bar_equal_weight",
            "beta_lookback_trade_days": 60,
            "beta_minimum_observations": 40,
            "beta_candidate_pool_size": 60,
            "portfolio_target_size": 30,
            "portfolio_beta_floor": "0.80",
            "replacement_rule": "minimum_count_lowest_beta_out_highest_beta_in",
            "raw_model_scores_changed": False,
            "raw_model_ranking_changed": False,
            "model_parameters_changed": False,
            "same_dates": True,
            "same_tradeability_run_id": str(source["tradeability_run_id"]),
            "same_cost_configuration": {
                key: baseline_configuration.get(key)
                for key in (
                    "commission_rate",
                    "minimum_commission_cny",
                    "stamp_duty_rate",
                    "slippage_bps",
                    "max_participation_rate",
                )
            },
            "positive_return_required": False,
            "automatic_execution": False,
        }

    @staticmethod
    def _ensure_candidate_strategy(
        connection: Any, source: dict[str, Any], contract: dict[str, Any]
    ) -> UUID:
        strategy_id = uuid5(NAMESPACE_URL, "jiuzhang:strategy:port-beta-r1")
        configuration = {
            **dict(source["configuration"] or {}),
            "portfolio_selection_rule": "port_beta_r1_minimum_floor",
            "beta_lookback_trade_days": 60,
            "beta_minimum_observations": 40,
            "beta_candidate_pool_size": 60,
            "portfolio_beta_floor": "0.80",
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
                %s, 'jz-multifactor-medium-port-beta-r1',
                '中期LightGBM上涨参与约束研究', %s, 'medium', 'draft',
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
            raise PortfolioBetaCandidateError("组合Beta对照缺少成功回测运行")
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
    def _comparison_evidence(
        cls,
        connection: Any,
        baseline_run_id: UUID,
        candidate_run_id: UUID,
        expected_tradeability_run_id: UUID,
    ) -> dict[str, Any]:
        baseline = cls._run_snapshot(connection, baseline_run_id)
        candidate = cls._run_snapshot(connection, candidate_run_id)
        audits = connection.execute(
            """
            select signal_trade_date, baseline_portfolio_beta,
                   candidate_portfolio_beta, beta_floor, replacement_count,
                   constraint_satisfied, evidence_security_count
            from backtest_beta_constraint_audit
            where run_id=%s
            order by signal_trade_date
            """,
            (candidate_run_id,),
        ).fetchall()
        if not audits:
            raise PortfolioBetaCandidateError("PORT-BETA-R1没有生成逐调仓Beta审计")
        active_delta = _decimal(candidate["active_return"]) - _decimal(
            baseline["active_return"]
        )
        drawdown_delta = _decimal(candidate["maximum_drawdown"]) - _decimal(
            baseline["maximum_drawdown"]
        )
        turnover_delta = _decimal(candidate["turnover"]) - _decimal(
            baseline["turnover"]
        )
        cost_delta = _decimal(candidate["transaction_cost_cny"]) - _decimal(
            baseline["transaction_cost_cny"]
        )
        replacement_counts = [int(row["replacement_count"]) for row in audits]
        integrity_ready = (
            baseline["tradeability_run_id"] == str(expected_tradeability_run_id)
            and candidate["tradeability_run_id"] == str(expected_tradeability_run_id)
            and baseline["source_artifact_checksum"]
            == candidate["source_artifact_checksum"]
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
                "transaction_cost_cny": _metric(cost_delta),
            },
            "constraint_audit": {
                "rebalance_count": len(audits),
                "satisfied_count": sum(
                    1 for row in audits if bool(row["constraint_satisfied"])
                ),
                "all_rebalances_satisfied": all(
                    bool(row["constraint_satisfied"]) for row in audits
                ),
                "average_replacements": _metric(
                    Decimal(sum(replacement_counts)) / Decimal(len(replacement_counts))
                ),
                "maximum_replacements": max(replacement_counts),
                "average_baseline_target_beta": _metric(
                    sum(
                        (
                            _decimal(row["baseline_portfolio_beta"])
                            for row in audits
                            if row["baseline_portfolio_beta"] is not None
                        ),
                        Decimal("0"),
                    )
                    / Decimal(
                        sum(
                            1
                            for row in audits
                            if row["baseline_portfolio_beta"] is not None
                        )
                        or 1
                    )
                ),
                "baseline_beta_complete_rebalances": sum(
                    1 for row in audits if row["baseline_portfolio_beta"] is not None
                ),
                "average_constrained_target_beta": _metric(
                    sum(
                        (_decimal(row["candidate_portfolio_beta"]) for row in audits),
                        Decimal("0"),
                    )
                    / Decimal(len(audits))
                ),
                "minimum_evidence_security_count": min(
                    int(row["evidence_security_count"]) for row in audits
                ),
            },
            "integrity_ready": integrity_ready,
            "model_parameters_changed": False,
            "raw_model_ranking_changed": False,
            "same_tradeability_run": True,
        }

    @staticmethod
    def _assessment(evidence: dict[str, Any]) -> str:
        if not evidence["integrity_ready"]:
            return "invalid"
        audit = evidence["constraint_audit"]
        if not audit["all_rebalances_satisfied"]:
            return "invalid"
        active_delta = _decimal(evidence["delta"]["active_return"])
        drawdown_delta = _decimal(evidence["delta"]["maximum_drawdown"])
        if active_delta > 0 and drawdown_delta >= Decimal("-0.02"):
            return "promising"
        return "mixed"

    def _mark_failed(
        self, batch_id: UUID, candidate_run_id: UUID | None, message: str
    ) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_port_beta_comparison_batch
                    set status='failed', candidate_backtest_run_id=%s,
                        error_message=%s, completed_at=clock_timestamp(),
                        model_parameter_changed=false, ranking_changed=false,
                        automatic_execution_allowed=false
                    where id=%s
                    """,
                    (candidate_run_id, message[:1000], batch_id),
                )
                connection.commit()
        except Exception:
            return
