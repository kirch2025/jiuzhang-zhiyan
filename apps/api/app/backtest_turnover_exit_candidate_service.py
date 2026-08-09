from typing import Any

from .backtest_center_service import BacktestCenterService
from .backtest_turnover_candidate_service import (
    BacktestTurnoverCandidateService,
)
from .database import open_database
from .migrations import apply_migrations

COMPARISON_VERSION = "jz-turn-r1b-comparison-p2.2"
CANDIDATE_VERSION = "2.2.0-candidate"
PROPOSAL_CODE = "short-turnover-exit-repair"
APPROVED_RULE = "TURN-R1B"
LOCK_NAME = "jiuzhang_turn_r1b_comparison_p2"


class BacktestTurnoverExitCandidateService(BacktestTurnoverCandidateService):
    """Run the user-approved exit-lag repair without changing model signals."""

    comparison_version = COMPARISON_VERSION
    candidate_version = CANDIDATE_VERSION
    proposal_code = PROPOSAL_CODE
    approved_rule = APPROVED_RULE
    lock_name = LOCK_NAME
    candidate_strategy_name = "短期多因子确认·双边缓冲越界退出候选"
    candidate_created_by = "p2-b7-turn-r1b-user-approved"
    portfolio_selection_rule = "turn_r1b_top20_entry_top40_retain_forced_exit"
    maximum_replacements_per_rebalance = None
    force_exit_rank_gt = 40
    exit_audit_required = True

    def additional_candidate_configuration(self) -> dict[str, Any]:
        return {
            "outside_buffer_exit_rule": "rank_gt_40_exit_next_rebalance",
            "fixed_replacement_cap_applies_to_forced_exit": False,
            "soft_turnover_optimizer_enabled": False,
            "external_method_evidence": [
                {
                    "authority": "CSI",
                    "principle": "asymmetric_entry_exit_buffer",
                    "application": "concept_only_not_parameter_copy",
                },
                {
                    "authority": "FTSE_Russell",
                    "principle": "buffer_with_explicit_deletion_boundary",
                    "application": "concept_only_not_parameter_copy",
                },
                {
                    "authority": "transaction_cost_no_trade_region_research",
                    "principle": "trade_back_after_boundary_breach",
                    "application": "concept_only_not_parameter_copy",
                },
            ],
        }

    def additional_governance(self) -> dict[str, Any]:
        return {
            "parameter_tuning_performed": False,
            "turn_r2_implemented": False,
            "cost_optimizer_implemented": False,
            "external_parameters_copied": False,
        }

    def approve(self) -> dict[str, Any]:
        # Register the immutable proposal against the latest frozen stability batch.
        BacktestCenterService(self.store).readiness()
        approval = super().approve()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                update backtest_strategy_version
                set lifecycle_status='retired'
                where strategy_code='jz-multifactor-short'
                  and version='2.1.0-candidate'
                  and lifecycle_status='draft'
                """
            )
            connection.execute(
                """
                update backtest_research_proposal
                set lifecycle_status='retired'
                where proposal_code='short-turnover-control'
                  and proposal_version='2.1.0-draft'
                  and lifecycle_status='approved'
                """
            )
            connection.commit()
        return approval
