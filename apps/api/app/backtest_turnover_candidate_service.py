import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from time import monotonic
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from psycopg.types.json import Jsonb

from .backtest_center_service import ENGINE_VERSION
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .short_backtest_service import INITIAL_CAPITAL, ShortBacktestService

COMPARISON_VERSION = "jz-turn-r1-comparison-p2.1"
BASE_VERSION = "2.0.0-draft"
CANDIDATE_VERSION = "2.1.0-candidate"
PROPOSAL_CODE = "short-turnover-control"
APPROVED_RULE = "TURN-R1"
LOCK_NAME = "jiuzhang_turn_r1_comparison_p2"
WINDOW_RUNTIME_SECONDS = 10.0
BATCH_RUNTIME_SECONDS = 150.0
SCALE = Decimal("0.000000000001")


class BacktestTurnoverCandidateError(RuntimeError):
    """Raised when the approved TURN-R1 comparison cannot complete safely."""


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal) -> str:
    return str(value.quantize(SCALE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class BacktestTurnoverCandidateService:
    comparison_version = COMPARISON_VERSION
    candidate_version = CANDIDATE_VERSION
    proposal_code = PROPOSAL_CODE
    approved_rule = APPROVED_RULE
    lock_name = LOCK_NAME
    candidate_strategy_name = "短期多因子确认·换手缓冲候选"
    candidate_created_by = "p2-b5-turn-r1-user-approved"
    portfolio_selection_rule = "turn_r1_top20_entry_top40_retain_max4"
    maximum_replacements_per_rebalance: int | None = 4
    force_exit_rank_gt: int | None = None
    exit_audit_required = False

    def additional_candidate_configuration(self) -> dict[str, Any]:
        return {}

    def additional_governance(self) -> dict[str, Any]:
        return {}

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.short_service = ShortBacktestService(self.store)

    def approve(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            proposal = connection.execute(
                """
                select id, proposal_version, stability_batch_id,
                       configuration_fingerprint, lifecycle_status
                from backtest_research_proposal
                where proposal_code=%s
                order by created_at desc limit 1
                """,
                (self.proposal_code,),
            ).fetchone()
            baseline = connection.execute(
                """
                select id, strategy_code, strategy_name, configuration
                from backtest_strategy_version
                where strategy_code='jz-multifactor-short' and version=%s
                limit 1
                """,
                (BASE_VERSION,),
            ).fetchone()
            if proposal is None or baseline is None:
                raise BacktestTurnoverCandidateError(
                    f"{self.approved_rule}提案或2.0基线不存在"
                )

            candidate_id = uuid5(
                NAMESPACE_URL,
                f"jiuzhang://backtest/{baseline['strategy_code']}/{self.candidate_version}",
            )
            candidate_config = {
                **dict(baseline["configuration"]),
                "strategy_name": self.candidate_strategy_name,
                "version": self.candidate_version,
                "base_strategy_version": BASE_VERSION,
                "approved_proposal_code": self.proposal_code,
                "approved_rule_code": self.approved_rule,
                "portfolio_selection_rule": self.portfolio_selection_rule,
                "entry_rank_lte": 20,
                "retain_rank_lte": 40,
                "maximum_replacements_per_rebalance": (
                    self.maximum_replacements_per_rebalance
                ),
                "force_exit_rank_gt": self.force_exit_rank_gt,
                "decision_time": "T-1_close_confirmed",
                "automatic_execution": False,
                "live_trading_enabled": False,
            }
            if self.maximum_replacements_per_rebalance is None:
                candidate_config.pop("maximum_replacements_per_rebalance")
            if self.force_exit_rank_gt is None:
                candidate_config.pop("force_exit_rank_gt")
            candidate_config.update(self.additional_candidate_configuration())
            candidate_fingerprint = hashlib.sha256(
                _canonical(candidate_config).encode("utf-8")
            ).hexdigest()
            connection.execute(
                """
                insert into backtest_strategy_version(
                    id, strategy_code, strategy_name, version, horizon_profile,
                    lifecycle_status, configuration, configuration_fingerprint,
                    created_by
                ) values (%s, %s, %s, %s, 'short', 'draft', %s, %s, %s)
                on conflict(strategy_code, version) do nothing
                """,
                (
                    candidate_id,
                    baseline["strategy_code"],
                    candidate_config["strategy_name"],
                    self.candidate_version,
                    Jsonb(candidate_config),
                    candidate_fingerprint,
                    self.candidate_created_by,
                ),
            )
            stored_candidate = connection.execute(
                """
                select id, configuration_fingerprint
                from backtest_strategy_version
                where strategy_code=%s and version=%s
                """,
                (baseline["strategy_code"], self.candidate_version),
            ).fetchone()
            if (
                stored_candidate is None
                or stored_candidate["configuration_fingerprint"]
                != candidate_fingerprint
            ):
                raise BacktestTurnoverCandidateError(
                    f"{self.candidate_version}候选版本指纹冲突"
                )

            decision_id = uuid5(
                NAMESPACE_URL,
                f"jiuzhang://proposal-decision/{proposal['id']}/{self.approved_rule}",
            )
            decision_evidence = {
                "approval_source": "interactive_user_instruction",
                "proposal_version": proposal["proposal_version"],
                "proposal_fingerprint": proposal["configuration_fingerprint"],
                "baseline_strategy_version": BASE_VERSION,
                "candidate_strategy_version": self.candidate_version,
                "approved_rule_code": self.approved_rule,
            }
            governance = {
                "research_implementation_only": True,
                "automatic_execution": False,
                "live_trade_authorized": False,
                "model_upgrade_performed": False,
                "market_regime_gate_implemented": False,
                "future_shadow_trade_days_required": 60,
            }
            governance.update(self.additional_governance())
            decision_contract = {
                "decision_evidence": decision_evidence,
                "governance": governance,
                "candidate_fingerprint": candidate_fingerprint,
            }
            decision_fingerprint = hashlib.sha256(
                _canonical(decision_contract).encode("utf-8")
            ).hexdigest()
            connection.execute(
                """
                insert into backtest_proposal_decision(
                    id, proposal_id, decision_status, approved_rule_code,
                    candidate_strategy_version_id, decision_evidence,
                    governance, decision_fingerprint, decided_by
                ) values (
                    %s, %s, 'approved_for_research', %s, %s, %s, %s, %s,
                    'interactive-user'
                )
                on conflict(proposal_id) do nothing
                """,
                (
                    decision_id,
                    proposal["id"],
                    self.approved_rule,
                    candidate_id,
                    Jsonb(decision_evidence),
                    Jsonb(governance),
                    decision_fingerprint,
                ),
            )
            stored_decision = connection.execute(
                """
                select id, approved_rule_code, candidate_strategy_version_id,
                       decision_fingerprint
                from backtest_proposal_decision where proposal_id=%s
                """,
                (proposal["id"],),
            ).fetchone()
            if (
                stored_decision is None
                or stored_decision["approved_rule_code"] != self.approved_rule
                or stored_decision["candidate_strategy_version_id"] != candidate_id
                or stored_decision["decision_fingerprint"] != decision_fingerprint
            ):
                raise BacktestTurnoverCandidateError(
                    f"{self.approved_rule}审批记录冲突"
                )
            connection.execute(
                """
                update backtest_research_proposal
                set lifecycle_status='approved'
                where id=%s and lifecycle_status in ('draft_review', 'approved')
                """,
                (proposal["id"],),
            )
            connection.commit()
            return {
                "proposal_id": str(proposal["id"]),
                "decision_id": str(stored_decision["id"]),
                "approved_rule_code": self.approved_rule,
                "candidate_strategy_version_id": str(candidate_id),
                "candidate_version": self.candidate_version,
                "candidate_fingerprint": candidate_fingerprint,
                "automatic_execution": False,
                "live_trade_authorized": False,
            }

    def run(self) -> dict[str, Any]:
        approval = self.approve()
        batch_id = uuid4()
        started = monotonic()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                lock = connection.execute(
                    "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                    (self.lock_name,),
                ).fetchone()
                if not lock or not bool(lock["acquired"]):
                    raise BacktestTurnoverCandidateError(
                        f"已有{self.approved_rule}对照批次正在运行"
                    )
                try:
                    contract = self._contract(connection, approval)
                    windows = connection.execute(
                        """
                        select sequence_number, evaluation_period,
                               evaluation_start, evaluation_end,
                               backtest_run_id, metrics
                        from backtest_stability_window
                        where batch_id=%s order by sequence_number
                        """,
                        (contract["baseline_stability_batch_id"],),
                    ).fetchall()
                    if not 1 <= len(windows) <= 14:
                        raise BacktestTurnoverCandidateError("基线稳定性窗口数量不合法")
                    connection.execute(
                        """
                        insert into backtest_turnover_comparison_batch(
                            id, comparison_version, proposal_decision_id,
                            baseline_stability_batch_id,
                            candidate_strategy_version_id, status, window_count
                        ) values (%s, %s, %s, %s, %s, 'running', %s)
                        """,
                        (
                            batch_id,
                            self.comparison_version,
                            contract["proposal_decision_id"],
                            contract["baseline_stability_batch_id"],
                            contract["candidate_strategy_version_id"],
                            len(windows),
                        ),
                    )
                    connection.commit()
                    evidence: list[dict[str, Any]] = []
                    for window in windows:
                        if monotonic() - started >= BATCH_RUNTIME_SECONDS:
                            raise BacktestTurnoverCandidateError(
                                f"{self.approved_rule}对照批次超过150秒硬时限"
                            )
                        item = dict(window)
                        candidate_run_id, reused = self._run_window(
                            connection, contract, item
                        )
                        candidate = connection.execute(
                            """
                            select metrics, accounting_identity_break_count,
                                   point_in_time_violation_count
                            from backtest_run where id=%s
                            """,
                            (candidate_run_id,),
                        ).fetchone()
                        turnover = connection.execute(
                            """
                            select count(*) filter (where turnover>0) as days,
                                   coalesce(sum(turnover), 0) as total
                            from backtest_nav_daily where run_id=%s
                            """,
                            (candidate_run_id,),
                        ).fetchone()
                        if candidate is None or turnover is None:
                            raise BacktestTurnoverCandidateError("候选窗口证据未落库")
                        base_metrics = dict(item["metrics"])
                        candidate_metrics = dict(candidate["metrics"])
                        base_active = _decimal(base_metrics["active_return"])
                        candidate_active = _decimal(candidate_metrics["active_return"])
                        base_drawdown = _decimal(base_metrics["maximum_drawdown"])
                        candidate_drawdown = _decimal(
                            candidate_metrics["maximum_drawdown"]
                        )
                        turnover_days = int(turnover["days"] or 0)
                        window_evidence = {
                            "sequence_number": int(item["sequence_number"]),
                            "period": item["evaluation_period"],
                            "evaluation_start": item["evaluation_start"].isoformat(),
                            "evaluation_end": item["evaluation_end"].isoformat(),
                            "baseline_run_id": str(item["backtest_run_id"]),
                            "candidate_run_id": str(candidate_run_id),
                            "reused_candidate_run": reused,
                            "baseline_total_return": str(base_metrics["total_return"]),
                            "candidate_total_return": str(
                                candidate_metrics["total_return"]
                            ),
                            "baseline_active_return": str(base_active),
                            "candidate_active_return": str(candidate_active),
                            "active_return_delta": _metric(
                                candidate_active - base_active
                            ),
                            "baseline_maximum_drawdown": str(base_drawdown),
                            "candidate_maximum_drawdown": str(candidate_drawdown),
                            "maximum_drawdown_deterioration": _metric(
                                max(Decimal("0"), base_drawdown - candidate_drawdown)
                            ),
                            "baseline_turnover": str(base_metrics["turnover"]),
                            "candidate_turnover": str(candidate_metrics["turnover"]),
                            "candidate_rebalance_days": turnover_days,
                            "candidate_average_turnover_per_rebalance": _metric(
                                _decimal(turnover["total"]) / Decimal(turnover_days)
                                if turnover_days
                                else Decimal("0")
                            ),
                            "candidate_transaction_cost_cny": str(
                                candidate_metrics["transaction_cost_cny"]
                            ),
                            "candidate_cost_share_of_initial": _metric(
                                _decimal(candidate_metrics["transaction_cost_cny"])
                                / INITIAL_CAPITAL
                            ),
                            "accounting_identity_breaks": int(
                                candidate["accounting_identity_break_count"]
                            ),
                            "point_in_time_violations": int(
                                candidate["point_in_time_violation_count"]
                            ),
                        }
                        if self.exit_audit_required:
                            window_evidence.update(
                                self._exit_audit(connection, candidate_run_id)
                            )
                        evidence.append(window_evidence)
                        connection.execute(
                            """
                            insert into backtest_turnover_comparison_window(
                                batch_id, sequence_number, evaluation_period,
                                evaluation_start, evaluation_end,
                                baseline_run_id, candidate_run_id, metrics
                            ) values (%s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                batch_id,
                                item["sequence_number"],
                                item["evaluation_period"],
                                item["evaluation_start"],
                                item["evaluation_end"],
                                item["backtest_run_id"],
                                candidate_run_id,
                                Jsonb(window_evidence),
                            ),
                        )
                        connection.execute(
                            """
                            update backtest_turnover_comparison_batch
                            set succeeded_window_count=%s,
                                heartbeat_at=clock_timestamp()
                            where id=%s
                            """,
                            (len(evidence), batch_id),
                        )
                        connection.commit()

                    summary = self._summarize(batch_id, evidence, started)
                    fingerprint = hashlib.sha256(
                        _canonical(summary).encode("utf-8")
                    ).hexdigest()
                    connection.execute(
                        """
                        update backtest_turnover_comparison_batch
                        set status='succeeded', assessment=%s,
                            historical_acceptance_passed=%s,
                            shadow_acceptance_passed=false,
                            overall_acceptance_passed=false,
                            evidence_fingerprint=%s, summary=%s,
                            heartbeat_at=clock_timestamp(),
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            summary["assessment"],
                            summary["historical_acceptance_passed"],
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
                        "select pg_advisory_unlock(hashtext(%s))", (self.lock_name,)
                    )
                    connection.commit()
        except Exception as exc:
            self._mark_failed(batch_id, exc)
            raise

    def _contract(
        self, connection: Any, approval: dict[str, Any]
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            select decision.id as proposal_decision_id,
                   proposal.stability_batch_id as baseline_stability_batch_id,
                   decision.candidate_strategy_version_id,
                   stability.source_model_run_id,
                   stability.tradeability_run_id
            from backtest_proposal_decision decision
            join backtest_research_proposal proposal
              on proposal.id=decision.proposal_id
            join backtest_stability_batch stability
              on stability.id=proposal.stability_batch_id
            where decision.id=%s
              and decision.decision_status='approved_for_research'
              and decision.approved_rule_code=%s
              and stability.status='succeeded'
            """,
            (UUID(approval["decision_id"]), self.approved_rule),
        ).fetchone()
        if row is None:
            raise BacktestTurnoverCandidateError(
                f"{self.approved_rule}审批或基线批次不可用"
            )
        return dict(row)

    @staticmethod
    def _exit_audit(connection: Any, run_id: UUID) -> dict[str, int]:
        audit = connection.execute(
            """
            select
                count(*) filter (
                    where orders.execution_status='executed'
                      and positions.ts_code is not null
                ) as eligible_outside_top40_carryovers,
                count(*) filter (
                    where orders.execution_status<>'executed'
                      and jsonb_array_length(orders.restriction_reasons)=0
                ) as blocked_exit_reason_missing,
                count(*) filter (
                    where orders.execution_status<>'executed'
                ) as blocked_exit_count
            from backtest_order_audit orders
            left join backtest_position_daily positions
              on positions.run_id=orders.run_id
             and positions.trade_date=orders.trade_date
             and positions.ts_code=orders.ts_code
            where orders.run_id=%s and orders.side='SELL'
            """,
            (run_id,),
        ).fetchone()
        if audit is None:
            raise BacktestTurnoverCandidateError("TURN-R1B退出审计未生成")
        return {
            "eligible_outside_top40_carryovers": int(
                audit["eligible_outside_top40_carryovers"] or 0
            ),
            "blocked_exit_reason_missing": int(
                audit["blocked_exit_reason_missing"] or 0
            ),
            "blocked_exit_count": int(audit["blocked_exit_count"] or 0),
        }

    def _run_window(
        self,
        connection: Any,
        contract: dict[str, Any],
        window: dict[str, Any],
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
                contract["candidate_strategy_version_id"],
                contract["source_model_run_id"],
                contract["tradeability_run_id"],
                ENGINE_VERSION,
                window["evaluation_start"],
                window["evaluation_end"],
            ),
        ).fetchone()
        if existing is not None:
            return existing["id"], True
        run_id = self.short_service.prepare(
            window["evaluation_start"],
            window["evaluation_end"],
            strategy_version_id=contract["candidate_strategy_version_id"],
        )
        self.short_service.run(run_id, max_runtime_seconds=WINDOW_RUNTIME_SECONDS)
        return run_id, False

    def _summarize(
        self,
        batch_id: UUID,
        evidence: list[dict[str, Any]],
        started: float,
    ) -> dict[str, Any]:
        candidate_turnover = [_decimal(row["candidate_turnover"]) for row in evidence]
        baseline_turnover = [_decimal(row["baseline_turnover"]) for row in evidence]
        turnover_total = sum(candidate_turnover, Decimal("0"))
        rebalance_days = sum(int(row["candidate_rebalance_days"]) for row in evidence)
        average_rebalance_turnover = (
            turnover_total / Decimal(rebalance_days)
            if rebalance_days
            else Decimal("0")
        )
        cost_shares = [
            _decimal(row["candidate_cost_share_of_initial"]) for row in evidence
        ]
        active_deltas = [_decimal(row["active_return_delta"]) for row in evidence]
        candidate_active = [
            _decimal(row["candidate_active_return"]) for row in evidence
        ]
        candidate_total = [
            _decimal(row["candidate_total_return"]) for row in evidence
        ]
        drawdown_deterioration = [
            _decimal(row["maximum_drawdown_deterioration"]) for row in evidence
        ]
        criteria: list[dict[str, Any]] = [
            {
                "metric": "point_in_time_violations",
                "actual": sum(int(row["point_in_time_violations"]) for row in evidence),
                "operator": "eq",
                "threshold": 0,
            },
            {
                "metric": "accounting_identity_breaks",
                "actual": sum(int(row["accounting_identity_breaks"]) for row in evidence),
                "operator": "eq",
                "threshold": 0,
            },
            {
                "metric": "average_two_way_turnover_per_rebalance",
                "actual": _metric(average_rebalance_turnover),
                "operator": "lte",
                "threshold": "0.80",
            },
            {
                "metric": "median_window_cost_share_of_initial",
                "actual": _metric(_decimal(median(cost_shares))),
                "operator": "lte",
                "threshold": "0.025",
            },
            {
                "metric": "median_active_return_delta_vs_baseline",
                "actual": _metric(_decimal(median(active_deltas))),
                "operator": "gte",
                "threshold": "-0.02",
            },
            {
                "metric": "positive_active_windows",
                "actual": sum(value > 0 for value in candidate_active),
                "operator": "gte",
                "threshold": 5,
            },
            {
                "metric": "maximum_drawdown_deterioration_per_window",
                "actual": _metric(max(drawdown_deterioration)),
                "operator": "lte",
                "threshold": "0.02",
            },
        ]
        if self.exit_audit_required:
            criteria.extend(
                [
                    {
                        "metric": "eligible_outside_top40_carryovers",
                        "actual": sum(
                            int(row["eligible_outside_top40_carryovers"])
                            for row in evidence
                        ),
                        "operator": "eq",
                        "threshold": 0,
                    },
                    {
                        "metric": "blocked_exit_reason_missing",
                        "actual": sum(
                            int(row["blocked_exit_reason_missing"])
                            for row in evidence
                        ),
                        "operator": "eq",
                        "threshold": 0,
                    },
                ]
            )
        for criterion in criteria:
            actual = _decimal(criterion["actual"])
            threshold = _decimal(criterion["threshold"])
            operator = criterion["operator"]
            criterion["passed"] = (
                actual == threshold
                if operator == "eq"
                else actual <= threshold
                if operator == "lte"
                else actual >= threshold
            )
        historical_passed = all(bool(item["passed"]) for item in criteria)
        average_candidate_window_turnover = sum(
            candidate_turnover, Decimal("0")
        ) / Decimal(len(candidate_turnover))
        average_baseline_window_turnover = sum(
            baseline_turnover, Decimal("0")
        ) / Decimal(len(baseline_turnover))
        return {
            "batch_id": str(batch_id),
            "comparison_version": self.comparison_version,
            "approved_rule_code": self.approved_rule,
            "baseline_strategy_version": BASE_VERSION,
            "candidate_strategy_version": self.candidate_version,
            "assessment": (
                "historical_candidate" if historical_passed else "historical_rejected"
            ),
            "window_count": len(evidence),
            "historical_acceptance_passed": historical_passed,
            "shadow_acceptance_passed": False,
            "overall_acceptance_passed": False,
            "automatic_execution": False,
            "live_trade_authorized": False,
            "model_upgrade_performed": False,
            "market_regime_gate_implemented": False,
            "average_two_way_turnover_per_rebalance": _metric(
                average_rebalance_turnover
            ),
            "average_candidate_window_turnover": _metric(
                average_candidate_window_turnover
            ),
            "average_baseline_window_turnover": _metric(
                average_baseline_window_turnover
            ),
            "turnover_reduction_ratio": _metric(
                Decimal("1")
                - average_candidate_window_turnover
                / average_baseline_window_turnover
            ),
            "median_candidate_total_return": _metric(
                _decimal(median(candidate_total))
            ),
            "median_candidate_active_return": _metric(
                _decimal(median(candidate_active))
            ),
            "median_active_return_delta_vs_baseline": _metric(
                _decimal(median(active_deltas))
            ),
            "positive_active_windows": sum(value > 0 for value in candidate_active),
            "historical_criteria": criteria,
            "future_shadow": {
                "required_trade_days": 60,
                "observed_trade_days": 0,
                "passed": False,
            },
            "windows": evidence,
            "runtime_ms": int((monotonic() - started) * 1000),
        }

    def _mark_failed(self, batch_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update backtest_turnover_comparison_batch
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
