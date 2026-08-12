from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .portfolio_beta_candidate_service import PortfolioBetaCandidateService
from .short_backtest_service import ShortBacktestService

COMPARISON_VERSION = "jz-port-beta-soft-r1-comparison-v1.0"
CANDIDATE_VERSION = "2.1.1-port-beta-soft-r1"
RULE_CODE = "PORT-BETA-SOFT-R1"
TWELVE = Decimal("0.000000000001")


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class PortfolioBetaSoftAdjustmentError(RuntimeError):
    """Raised when the preregistered soft-Beta comparison is not auditable."""


class PortfolioBetaSoftAdjustmentService:
    """Test one fixed portfolio-layer Beta blend against the frozen baseline."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self, source_ablation_batch_id: UUID | None = None) -> dict[str, Any]:
        batch_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            source = self._load_source(connection, source_ablation_batch_id)
            contract = self._registered_contract(source)
            strategy_id = self._ensure_candidate_strategy(connection, source, contract)
            connection.execute(
                """
                insert into backtest_port_beta_soft_comparison_batch(
                    id, comparison_version, status,
                    source_model_comparison_batch_id, source_ablation_batch_id,
                    source_research_model_run_id, baseline_backtest_run_id,
                    candidate_strategy_version_id, evaluation_start, evaluation_end,
                    registered_contract
                ) values (%s, %s, 'running', %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    batch_id,
                    COMPARISON_VERSION,
                    source["model_comparison_batch_id"],
                    source["ablation_batch_id"],
                    source["research_model_run_id"],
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
            service = ShortBacktestService(self.store)
            candidate_run_id = service.prepare(
                source["evaluation_start"],
                source["evaluation_end"],
                horizon_profile="medium",
                strategy_version_id=strategy_id,
                signal_source="lightgbm_lambdarank",
                source_research_model_run_id=source["research_model_run_id"],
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
                    "single_candidate": "fixed_90_model_10_beta_percentile_blend",
                    "source_ablation_batch_id": str(source["ablation_batch_id"]),
                    "source_model_comparison_batch_id": str(
                        source["model_comparison_batch_id"]
                    ),
                    "baseline_backtest_run_id": str(source["baseline_backtest_run_id"]),
                    "candidate_backtest_run_id": str(candidate_run_id),
                    "evaluation_start": source["evaluation_start"].isoformat(),
                    "evaluation_end": source["evaluation_end"].isoformat(),
                    "evidence": evidence,
                    "assessment": assessment,
                    "positive_return_required": False,
                    "parameter_search_performed": False,
                    "model_promotion_authorized": False,
                    "automatic_execution": False,
                }
                fingerprint = hashlib.sha256(
                    _canonical(summary).encode("utf-8")
                ).hexdigest()
                connection.execute(
                    """
                    update backtest_port_beta_soft_comparison_batch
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
        connection: Any, source_ablation_batch_id: UUID | None
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            select ablation.id as ablation_batch_id,
                   attribution.source_port_beta_batch_id,
                   port_beta.source_model_comparison_batch_id as model_comparison_batch_id,
                   port_beta.source_research_model_run_id as research_model_run_id,
                   port_beta.baseline_backtest_run_id,
                   port_beta.evaluation_start, port_beta.evaluation_end,
                   run.tradeability_run_id, run.configuration,
                   count(item.*) filter (where item.validation_gate_passed) as passed_count
            from model_lightgbm_ablation_batch ablation
            join backtest_port_beta_factor_attribution_snapshot attribution
              on attribution.id=ablation.source_factor_attribution_id
            join backtest_port_beta_comparison_batch port_beta
              on port_beta.id=attribution.source_port_beta_batch_id
            join backtest_run run on run.id=port_beta.baseline_backtest_run_id
            left join model_lightgbm_ablation_item item on item.batch_id=ablation.id
            where ablation.status='succeeded'
              and port_beta.status='succeeded'
              and run.status='succeeded'
              and (%s::uuid is null or ablation.id=%s)
            group by ablation.id, attribution.source_port_beta_batch_id,
                     port_beta.source_model_comparison_batch_id,
                     port_beta.source_research_model_run_id,
                     port_beta.baseline_backtest_run_id,
                     port_beta.evaluation_start, port_beta.evaluation_end,
                     run.tradeability_run_id, run.configuration,
                     ablation.completed_at
            order by ablation.completed_at desc
            limit 1
            """,
            (source_ablation_batch_id, source_ablation_batch_id),
        ).fetchone()
        if row is None:
            raise PortfolioBetaSoftAdjustmentError(
                "没有可追溯至冻结LightGBM公平回测的消融批次"
            )
        return dict(row)

    @staticmethod
    def _registered_contract(source: dict[str, Any]) -> dict[str, Any]:
        baseline_configuration = dict(source["configuration"] or {})
        return {
            "rule_code": RULE_CODE,
            "decision_time": "T-1_close_confirmed",
            "candidate_count": 1,
            "candidate_pool_size": 60,
            "portfolio_target_size": 30,
            "model_percentile_weight": "0.90",
            "trailing_beta_percentile_weight": "0.10",
            "beta_lookback_trade_days": 60,
            "beta_minimum_observations": 40,
            "missing_beta_policy": "no_beta_adjustment_keep_model_percentile",
            "raw_model_scores_changed": False,
            "raw_model_ranking_changed": False,
            "model_parameters_changed": False,
            "candidate_pool_expanded": False,
            "parameter_search_performed": False,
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
            "acceptance_criteria": {
                "realized_internal_beta_delta_minimum": "0.05",
                "active_return_delta_minimum": "-0.01",
                "maximum_drawdown_delta_minimum": "-0.02",
                "transaction_cost_ratio_maximum": "1.25",
                "point_in_time_violation_count": 0,
                "accounting_identity_break_count": 0,
            },
            "positive_return_required": False,
            "automatic_execution": False,
        }

    @staticmethod
    def _ensure_candidate_strategy(
        connection: Any, source: dict[str, Any], contract: dict[str, Any]
    ) -> UUID:
        strategy_id = uuid5(NAMESPACE_URL, "jiuzhang:strategy:port-beta-soft-r1")
        configuration = {
            **dict(source["configuration"] or {}),
            "portfolio_selection_rule": "port_beta_soft_r1_fixed_blend",
            "beta_lookback_trade_days": 60,
            "beta_minimum_observations": 40,
            "beta_candidate_pool_size": 60,
            "beta_blend_weight": "0.10",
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
                %s, 'jz-multifactor-medium-port-beta-soft-r1',
                '中期LightGBM温和Beta软校正研究', %s, 'medium', 'draft',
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

    @classmethod
    def _comparison_evidence(
        cls,
        connection: Any,
        baseline_run_id: UUID,
        candidate_run_id: UUID,
        expected_tradeability_run_id: UUID,
    ) -> dict[str, Any]:
        baseline = PortfolioBetaCandidateService._run_snapshot(connection, baseline_run_id)
        candidate = PortfolioBetaCandidateService._run_snapshot(connection, candidate_run_id)
        audits = connection.execute(
            """
            select signal_trade_date, evidence_security_count,
                   baseline_portfolio_beta, adjusted_portfolio_beta,
                   overlap_count, replacement_count
            from backtest_beta_soft_adjustment_audit
            where run_id=%s
            order by signal_trade_date
            """,
            (candidate_run_id,),
        ).fetchall()
        if not audits:
            raise PortfolioBetaSoftAdjustmentError("温和Beta软校正没有生成逐调仓日审计")

        def delta(metric: str) -> Decimal:
            return _decimal(candidate[metric]) - _decimal(baseline[metric])

        complete_audits = [
            row
            for row in audits
            if row["baseline_portfolio_beta"] is not None
            and row["adjusted_portfolio_beta"] is not None
        ]
        target_beta_delta = (
            sum(
                (
                    _decimal(row["adjusted_portfolio_beta"])
                    - _decimal(row["baseline_portfolio_beta"])
                    for row in complete_audits
                ),
                Decimal("0"),
            )
            / Decimal(len(complete_audits))
            if complete_audits
            else None
        )
        baseline_cost = _decimal(baseline["transaction_cost_cny"])
        candidate_cost = _decimal(candidate["transaction_cost_cny"])
        cost_ratio = candidate_cost / baseline_cost if baseline_cost > 0 else None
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
                "active_return": _metric(delta("active_return")),
                "maximum_drawdown": _metric(delta("maximum_drawdown")),
                "turnover": _metric(delta("turnover")),
                "transaction_cost_cny": _metric(candidate_cost - baseline_cost),
                "transaction_cost_ratio": _metric(cost_ratio),
                "realized_internal_beta": _metric(
                    delta("realized_internal_beta")
                ),
                "average_target_beta": _metric(target_beta_delta),
            },
            "soft_adjustment_audit": {
                "rebalance_count": len(audits),
                "beta_complete_rebalance_count": len(complete_audits),
                "minimum_evidence_security_count": min(
                    int(row["evidence_security_count"]) for row in audits
                ),
                "average_replacements": _metric(
                    Decimal(sum(int(row["replacement_count"]) for row in audits))
                    / Decimal(len(audits))
                ),
                "minimum_overlap": min(int(row["overlap_count"]) for row in audits),
            },
            "integrity_ready": integrity_ready,
            "model_parameters_changed": False,
            "raw_model_scores_changed": False,
            "raw_model_ranking_changed": False,
            "candidate_pool_expanded": False,
            "parameter_search_performed": False,
            "automatic_execution": False,
        }

    @staticmethod
    def _assessment(evidence: dict[str, Any]) -> str:
        if not evidence["integrity_ready"]:
            return "invalid"
        delta = evidence["delta"]
        realized_beta_delta = _decimal(delta["realized_internal_beta"])
        target_beta_delta = (
            _decimal(delta["average_target_beta"])
            if delta["average_target_beta"] is not None
            else Decimal("-1")
        )
        beta_improved = realized_beta_delta > 0 and target_beta_delta > 0
        if not beta_improved:
            return "rejected"
        cost_ratio = (
            _decimal(delta["transaction_cost_ratio"])
            if delta["transaction_cost_ratio"] is not None
            else Decimal("999")
        )
        if (
            realized_beta_delta >= Decimal("0.05")
            and _decimal(delta["active_return"]) >= Decimal("-0.01")
            and _decimal(delta["maximum_drawdown"]) >= Decimal("-0.02")
            and cost_ratio <= Decimal("1.25")
        ):
            return "promising"
        return "mixed"

    def _mark_failed(
        self, batch_id: UUID, candidate_run_id: UUID | None, message: str
    ) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_port_beta_soft_comparison_batch
                    set status='failed', candidate_backtest_run_id=%s,
                        error_message=%s, completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (candidate_run_id, message[:1000], batch_id),
                )
                connection.commit()
        except Exception:
            return
