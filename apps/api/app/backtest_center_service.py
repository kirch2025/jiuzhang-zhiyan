import hashlib
import json
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_runtime import runtime_available, runtime_detail
from .research_asset_governance_service import ResearchAssetGovernanceService

ENGINE_VERSION = "jz-daily-backtest-p2.0"

PROFILE_CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "strategy_code": "jz-multifactor-short",
        "strategy_name": "短期多因子确认",
        "version": "2.0.0-draft",
        "horizon_profile": "short",
        "holding_trade_days": 5,
        "rebalance_trade_days": 5,
        "target_size": 20,
        "signal_rule": "frozen_linear_factor_score_top_n",
        "signal_available_rule": "signal_available_date_lte_execution_date",
        "execution_rule": "next_open_with_tradeability_and_t_plus_one",
        "cost_rule": "commission_stamp_duty_slippage_capacity",
        "benchmark_rule": "internal_equal_weight_proxy_until_official_index_is_persisted",
    },
    {
        "strategy_code": "jz-multifactor-medium",
        "strategy_name": "中期多因子轮动",
        "version": "2.0.0-draft",
        "horizon_profile": "medium",
        "holding_trade_days": 20,
        "rebalance_trade_days": 10,
        "target_size": 30,
        "signal_rule": "frozen_linear_factor_score_top_n",
        "signal_available_rule": "signal_available_date_lte_execution_date",
        "execution_rule": "next_open_with_tradeability_and_t_plus_one",
        "cost_rule": "commission_stamp_duty_slippage_capacity",
        "benchmark_rule": "internal_equal_weight_proxy_until_official_index_is_persisted",
    },
    {
        "strategy_code": "jz-quality-value-long",
        "strategy_name": "长期质量估值",
        "version": "2.0.0-draft",
        "horizon_profile": "long",
        "holding_trade_days": 60,
        "rebalance_trade_days": 20,
        "target_size": 30,
        "signal_rule": "financial_quality_value_shareholder_composite_pending",
        "signal_available_rule": "announcement_date_and_signal_available_date_lte_execution_date",
        "execution_rule": "next_open_with_tradeability_and_t_plus_one",
        "cost_rule": "commission_stamp_duty_slippage_capacity",
        "benchmark_rule": "internal_equal_weight_proxy_until_official_index_is_persisted",
    },
)

PROPOSAL_CONFIGS: tuple[dict[str, Any], ...] = (
    {
        "proposal_code": "short-regime-gate",
        "proposal_title": "短期反转策略市场状态门禁",
        "proposal_version": "2.1.0-draft",
        "proposal_category": "market_regime_gate",
        "hypothesis": (
            "冻结策略在下跌环境相对抗跌、上涨环境跟随不足；仅在历史时点可知的"
            "防守状态启用，可能降低跨时期失效，但必须防止事后挑选行情。"
        ),
        "observed_evidence": {
            "fixed_windows": 13,
            "positive_active_windows": 5,
            "validation_positive": "0/6",
            "test_positive": "5/7",
            "latest_window_active_return": "-0.142494724490",
            "classification": "unstable",
        },
        "candidate_rules": [
            {
                "rule_code": "REGIME-R1",
                "label": "20日内部等权趋势门禁",
                "decision_time": "T-1_close_confirmed",
                "condition": "internal_equal_weight_return_20d_lte_0",
                "action": "allow_existing_short_strategy_or_hold_cash",
                "minimum_state_duration_trade_days": 5,
            },
            {
                "rule_code": "REGIME-R2",
                "label": "趋势与广度复合门禁",
                "decision_time": "T-1_close_confirmed",
                "condition": (
                    "internal_equal_weight_return_20d_lte_0_or_"
                    "advance_ratio_5d_lte_0_45"
                ),
                "action": "allow_existing_short_strategy_or_hold_cash",
                "minimum_state_duration_trade_days": 5,
            },
        ],
        "acceptance_criteria": [
            {"metric": "point_in_time_violations", "operator": "eq", "value": 0},
            {"metric": "accounting_identity_breaks", "operator": "eq", "value": 0},
            {"metric": "minimum_state_sample_days", "operator": "gte", "value": 60},
            {"metric": "invested_day_ratio", "operator": "gte", "value": "0.30"},
            {"metric": "positive_active_windows", "operator": "gte", "value": 8},
            {"metric": "validation_positive_windows", "operator": "gte", "value": 3},
            {"metric": "test_positive_windows", "operator": "gte", "value": 5},
            {"metric": "worst_active_return", "operator": "gte", "value": "-0.15"},
            {"metric": "future_shadow_trade_days", "operator": "gte", "value": 60},
        ],
    },
    {
        "proposal_code": "short-turnover-control",
        "proposal_title": "短期组合换手缓冲与替换上限",
        "proposal_version": "2.1.0-draft",
        "proposal_category": "turnover_control",
        "hypothesis": (
            "当前Top20每5日全量重排导致单次双边换手约155.75%、多窗口平均累计"
            "换手41倍；排名缓冲和替换上限可能降低摩擦，同时保留主要信号。"
        ),
        "observed_evidence": {
            "baseline_average_turnover_per_rebalance": "1.557470527855",
            "multi_window_average_cumulative_turnover": "41.003140638211",
            "baseline_cost_share_of_initial": "0.017727700000",
            "classification": "high_turnover",
        },
        "candidate_rules": [
            {
                "rule_code": "TURN-R1",
                "label": "Top20进入、Top40保留缓冲",
                "entry_rank_lte": 20,
                "retain_rank_lte": 40,
                "maximum_replacements_per_rebalance": 4,
                "decision_time": "T-1_close_confirmed",
            },
            {
                "rule_code": "TURN-R2",
                "label": "排名改善与替换上限",
                "minimum_rank_improvement": 10,
                "maximum_replacements_per_rebalance": 4,
                "replacement_priority": "largest_rank_improvement_first",
                "decision_time": "T-1_close_confirmed",
            },
        ],
        "acceptance_criteria": [
            {"metric": "point_in_time_violations", "operator": "eq", "value": 0},
            {"metric": "accounting_identity_breaks", "operator": "eq", "value": 0},
            {
                "metric": "average_two_way_turnover_per_rebalance",
                "operator": "lte",
                "value": "0.80",
            },
            {
                "metric": "median_window_cost_share_of_initial",
                "operator": "lte",
                "value": "0.025",
            },
            {
                "metric": "median_active_return_delta_vs_baseline",
                "operator": "gte",
                "value": "-0.02",
            },
            {"metric": "positive_active_windows", "operator": "gte", "value": 5},
            {
                "metric": "maximum_drawdown_deterioration_per_window",
                "operator": "lte",
                "value": "0.02",
            },
            {"metric": "future_shadow_trade_days", "operator": "gte", "value": 60},
        ],
    },
    {
        "proposal_code": "short-turnover-exit-repair",
        "proposal_title": "短期双边缓冲与越界退出修复",
        "proposal_version": "2.2.0-draft",
        "proposal_category": "turnover_control",
        "hypothesis": (
            "TURN-R1显著降低换手，但单次最多替换4只使已跌出Top40的旧持仓"
            "退出迟滞；保留Top20进入和Top40缓冲，同时让越界持仓在下一调仓日"
            "进入退出队列，可隔离验证回撤恶化是否来自固定替换上限。"
        ),
        "observed_evidence": {
            "source_diagnostic_version": "jz-turn-r1-failure-diagnostic-p2.2",
            "outside_top40_position_observations": 653,
            "candidate_only_position_observations": 682,
            "outside_top40_position_ratio": "0.957478005865",
            "mean_five_day_divergence_spread": "-0.005916166415",
            "classification": "replacement_limit_lag_dominant",
        },
        "method_evidence": [
            {
                "authority": "CSI_FTSE_Russell",
                "principle": "asymmetric_entry_exit_buffer",
                "parameter_copy": False,
            },
            {
                "authority": "transaction_cost_no_trade_region_research",
                "principle": "rebalance_after_boundary_breach",
                "parameter_copy": False,
            },
        ],
        "candidate_rules": [
            {
                "rule_code": "TURN-R1B",
                "label": "Top20进入、Top40保留、越界退出",
                "entry_rank_lte": 20,
                "retain_rank_lte": 40,
                "force_exit_rank_gt": 40,
                "maximum_replacements_per_rebalance": None,
                "fixed_cap_applies_to_forced_exit": False,
                "decision_time": "T-1_close_confirmed",
            }
        ],
        "acceptance_criteria": [
            {"metric": "point_in_time_violations", "operator": "eq", "value": 0},
            {"metric": "accounting_identity_breaks", "operator": "eq", "value": 0},
            {
                "metric": "eligible_outside_top40_carryovers",
                "operator": "eq",
                "value": 0,
            },
            {
                "metric": "blocked_exit_reason_missing",
                "operator": "eq",
                "value": 0,
            },
            {
                "metric": "average_two_way_turnover_per_rebalance",
                "operator": "lte",
                "value": "0.80",
            },
            {
                "metric": "median_window_cost_share_of_initial",
                "operator": "lte",
                "value": "0.025",
            },
            {
                "metric": "median_active_return_delta_vs_baseline",
                "operator": "gte",
                "value": "-0.02",
            },
            {"metric": "positive_active_windows", "operator": "gte", "value": 5},
            {
                "metric": "maximum_drawdown_deterioration_per_window",
                "operator": "lte",
                "value": "0.02",
            },
            {"metric": "future_shadow_trade_days", "operator": "gte", "value": 60},
        ],
    },
)


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class BacktestCenterService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def readiness(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            profiles = self._ensure_profiles(connection)
            evidence = connection.execute(
                """
                select
                    (select count(*) from daily_bar) as daily_bar_rows,
                    (select min(trade_date) from daily_bar) as daily_bar_start,
                    (select max(trade_date) from daily_bar) as daily_bar_end,
                    (select count(*) from daily_linear_factor_score) as score_rows,
                    (select count(distinct ts_code)
                     from daily_linear_factor_score) as score_security_count,
                    (select count(distinct trade_date)
                     from daily_linear_factor_score) as score_trade_days,
                    (select min(trade_date)
                     from daily_linear_factor_score) as score_start,
                    (select max(trade_date)
                     from daily_linear_factor_score) as score_end,
                    (select count(*) from daily_factor_snapshot) as factor_snapshot_rows
                """
            ).fetchone()
            tradeability = connection.execute(
                """
                select id, requested_start, requested_end, snapshot_row_count,
                       readiness_passed
                from tradeability_calculation_run
                where status='succeeded' and readiness_passed=true
                order by (requested_end-requested_start) desc, completed_at desc
                limit 1
                """
            ).fetchone()
            model = connection.execute(
                """
                select id, model_version, train_start, train_end,
                       validation_start, validation_end, test_start, test_end,
                       scored_row_count, validation_gate_passed
                from linear_factor_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            broker = connection.execute(
                """
                select id, model_version, evaluation_start, evaluation_end,
                       daily_row_count, executed_order_count, readiness_passed
                from broker_execution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            run_count = connection.execute(
                "select count(*)::integer as run_count from backtest_run"
            ).fetchone()
            latest_baseline = connection.execute(
                """
                select run.id, profile.horizon_profile, run.status,
                       run.governance_status, run.evaluation_start,
                       run.evaluation_end, run.benchmark_code,
                       run.benchmark_kind, run.nav_row_count,
                       run.order_row_count, run.position_row_count,
                       run.rejection_row_count,
                       run.accounting_identity_break_count,
                       run.point_in_time_violation_count, run.metrics,
                       run.completed_at
                from backtest_run run
                join backtest_strategy_version profile
                  on profile.id=run.strategy_version_id
                where run.status='succeeded'
                  and run.governance_status='evidence_ready'
                  and run.signal_source='linear_factor'
                  and profile.strategy_code='jz-multifactor-short'
                  and profile.version='2.0.0-draft'
                  and not exists (
                      select 1 from backtest_stability_window stability_window
                      where stability_window.backtest_run_id=run.id
                  )
                order by run.completed_at desc
                limit 1
                """
            ).fetchone()
            latest_medium = connection.execute(
                """
                select run.id, profile.horizon_profile, run.status,
                       run.governance_status, run.evaluation_start,
                       run.evaluation_end, run.benchmark_code,
                       run.benchmark_kind, run.nav_row_count,
                       run.order_row_count, run.position_row_count,
                       run.rejection_row_count,
                       run.accounting_identity_break_count,
                       run.point_in_time_violation_count, run.metrics,
                       run.completed_at
                from backtest_run run
                join backtest_strategy_version profile
                  on profile.id=run.strategy_version_id
                where run.status='succeeded'
                  and run.governance_status='evidence_ready'
                  and run.signal_source='linear_factor'
                  and profile.strategy_code='jz-multifactor-medium'
                  and profile.version='2.0.0-draft'
                order by run.completed_at desc
                limit 1
                """
            ).fetchone()
            latest_diagnostic = connection.execute(
                """
                select diagnostic.run_id, diagnostic.diagnostic_version,
                       diagnostic.status, diagnostic.performance_assessment,
                       diagnostic.evidence_fingerprint,
                       diagnostic.diagnostic, diagnostic.calculated_at
                from backtest_diagnostic_snapshot diagnostic
                join backtest_run run on run.id=diagnostic.run_id
                where run.status='succeeded'
                  and run.governance_status='evidence_ready'
                order by diagnostic.calculated_at desc
                limit 1
                """
            ).fetchone()
            latest_stability = connection.execute(
                """
                select id, stability_version, status, assessment,
                       target_trade_days, window_count,
                       succeeded_window_count, evidence_fingerprint,
                       summary, completed_at
                from backtest_stability_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_turnover_comparison = connection.execute(
                """
                select batch.id, batch.comparison_version, batch.status,
                       batch.assessment, batch.window_count,
                       batch.succeeded_window_count,
                       batch.historical_acceptance_passed,
                       batch.shadow_acceptance_passed,
                       batch.overall_acceptance_passed,
                       batch.research_evaluation_status,
                       batch.permitted_usage_scope,
                       batch.diagnostic_shadow_allowed,
                       batch.production_shadow_required_days,
                       batch.live_trade_authorized,
                       batch.evidence_fingerprint, batch.summary,
                       batch.completed_at
                from backtest_turnover_comparison_batch batch
                where batch.status='succeeded'
                order by batch.completed_at desc limit 1
                """
            ).fetchone()
            model_research_tracks = connection.execute(
                """
                select algorithm_code, algorithm_name, role, decision_role,
                       selection_ranking_enabled, selection_priority,
                       research_status,
                       training_allowed, backtest_allowed,
                       may_replace_champion, automatic_execution_allowed,
                       required_evidence
                from model_research_track
                order by selection_priority, algorithm_code
                """
            ).fetchall()
            latest_model_comparison = connection.execute(
                """
                select id, evaluation_start, evaluation_end, status,
                       comparison_version, cost_configuration, summary,
                       automatic_execution_allowed, completed_at
                from backtest_model_comparison_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_model_comparison_items = (
                connection.execute(
                    """
                    select signal_source, backtest_run_id, total_return,
                           benchmark_return, active_return, maximum_drawdown,
                           turnover, transaction_cost_cny,
                           point_in_time_violation_count,
                           accounting_identity_break_count
                    from backtest_model_comparison_item
                    where batch_id=%s
                    order by case signal_source
                        when 'linear_factor' then 1
                        when 'lightgbm_lambdarank' then 2
                        else 3 end
                    """,
                    (latest_model_comparison["id"],),
                ).fetchall()
                if latest_model_comparison
                else []
            )
            latest_model_portfolio_attribution = (
                connection.execute(
                    """
                    select diagnostic_version, status, evidence_fingerprint,
                           diagnostic, calculated_at
                    from backtest_model_portfolio_attribution_snapshot
                    where batch_id=%s
                    order by calculated_at desc
                    limit 1
                    """,
                    (latest_model_comparison["id"],),
                ).fetchone()
                if latest_model_comparison
                else None
            )
            latest_medium_turnover_comparison = connection.execute(
                """
                select id, comparison_version, status, assessment,
                       source_model_comparison_batch_id,
                       source_research_model_run_id, baseline_backtest_run_id,
                       candidate_backtest_run_id, evaluation_start, evaluation_end,
                       registered_contract, summary, evidence_fingerprint,
                       model_parameter_changed, raw_model_score_changed,
                       raw_model_ranking_changed, portfolio_membership_changed,
                       parameter_search_performed, automatic_execution_allowed,
                       completed_at
                from backtest_medium_turnover_comparison_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_port_beta_comparison = connection.execute(
                """
                select id, comparison_version, assessment,
                       source_model_comparison_batch_id,
                       baseline_backtest_run_id, candidate_backtest_run_id,
                       evaluation_start, evaluation_end, registered_contract,
                       summary, evidence_fingerprint,
                       model_parameter_changed, ranking_changed,
                       automatic_execution_allowed, completed_at
                from backtest_port_beta_comparison_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_port_beta_exposure_diagnostic = connection.execute(
                """
                select id, diagnostic_version, status,
                       source_port_beta_batch_id,
                       source_model_comparison_batch_id,
                       source_research_model_run_id, source_backtest_run_id,
                       evaluation_start, evaluation_end, signal_date_count,
                       diagnostic, evidence_fingerprint,
                       model_parameter_changed, ranking_changed,
                       automatic_execution_allowed, completed_at
                from backtest_port_beta_exposure_diagnostic_snapshot
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_port_beta_factor_attribution = connection.execute(
                """
                select id, attribution_version, status,
                       source_exposure_diagnostic_id,
                       source_port_beta_batch_id,
                       source_research_model_run_id, source_backtest_run_id,
                       evaluation_start, evaluation_end, signal_date_count,
                       attribution, evidence_fingerprint,
                       model_parameter_changed, raw_score_changed,
                       ranking_changed, portfolio_membership_changed,
                       automatic_execution_allowed, completed_at
                from backtest_port_beta_factor_attribution_snapshot
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_lightgbm_ablation = connection.execute(
                """
                select id, protocol_version, status,
                       source_factor_attribution_id,
                       source_research_model_run_id,
                       source_artifact_checksum,
                       evaluation_start, evaluation_end,
                       registered_contract, summary,
                       evidence_fingerprint, candidate_count,
                       parameter_search_performed,
                       sealed_test_used_for_selection,
                       model_promotion_authorized,
                       production_ranking_changed,
                       automatic_execution_allowed, completed_at
                from model_lightgbm_ablation_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_port_beta_soft_adjustment = connection.execute(
                """
                select id, comparison_version, status, assessment,
                       source_model_comparison_batch_id, source_ablation_batch_id,
                       source_research_model_run_id, baseline_backtest_run_id,
                       candidate_backtest_run_id, evaluation_start, evaluation_end,
                       registered_contract, summary, evidence_fingerprint,
                       model_parameter_changed, raw_model_score_changed,
                       raw_model_ranking_changed, portfolio_membership_changed,
                       parameter_search_performed, automatic_execution_allowed,
                       completed_at
                from backtest_port_beta_soft_comparison_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_model_stability = connection.execute(
                """
                select id, stability_version, status, assessment,
                       source_research_model_run_id, training_end,
                       evaluation_start, evaluation_end, window_count,
                       succeeded_window_count, summary, evidence_fingerprint,
                       automatic_execution_allowed,
                       model_promotion_authorized, completed_at
                from backtest_model_stability_batch
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            latest_turnover_diagnostic = (
                connection.execute(
                    """
                    select snapshot.comparison_batch_id,
                           snapshot.diagnostic_version, snapshot.status,
                           snapshot.assessment, snapshot.diagnostic,
                           snapshot.evidence_boundaries,
                           snapshot.evidence_fingerprint,
                           snapshot.calculated_at
                    from backtest_turnover_diagnostic_snapshot snapshot
                    where snapshot.comparison_batch_id=%s
                    order by snapshot.calculated_at desc
                    limit 1
                    """,
                    (latest_turnover_comparison["id"],),
                ).fetchone()
                if latest_turnover_comparison
                else None
            )
            proposals = self._ensure_proposals(
                connection,
                profiles,
                dict(latest_stability) if latest_stability else None,
            )

        research_assets = ResearchAssetGovernanceService(self.store).overview(limit=80)

        evidence_state = dict(evidence or {})
        actual_score_rows = int(evidence_state.get("score_rows") or 0)
        recorded_score_rows = int(model["scored_row_count"] or 0) if model else 0
        score_lineage_consistent = (
            recorded_score_rows > 0
            and actual_score_rows >= recorded_score_rows
            and evidence_state.get("score_end") is not None
        )
        daily_ready = int(evidence_state.get("daily_bar_rows") or 0) > 1_000_000
        tradeability_ready = bool(
            tradeability
            and tradeability["readiness_passed"]
            and int(tradeability["snapshot_row_count"] or 0) > 1_000_000
        )
        frozen_baseline_ready = bool(model and score_lineage_consistent)
        input_ready = daily_ready and tradeability_ready and frozen_baseline_ready
        generic_execution_ready = bool(
            latest_baseline
            and int(latest_baseline["accounting_identity_break_count"] or 0) == 0
            and int(latest_baseline["point_in_time_violation_count"] or 0) == 0
            and int(latest_baseline["nav_row_count"] or 0) >= 60
        )
        medium_execution_ready = bool(
            latest_medium
            and int(latest_medium["accounting_identity_break_count"] or 0) == 0
            and int(latest_medium["point_in_time_violation_count"] or 0) == 0
            and int(latest_medium["nav_row_count"] or 0) >= 60
        )
        diagnostic_ready = bool(latest_diagnostic)
        stability_ready = bool(latest_stability)
        proposal_ready = len(proposals) == len(PROPOSAL_CONFIGS)
        turnover_comparison_ready = bool(latest_turnover_comparison)
        turnover_diagnostic_ready = bool(latest_turnover_diagnostic)
        turnover_summary = (
            dict(latest_turnover_comparison["summary"])
            if latest_turnover_comparison
            else {}
        )
        latest_turnover_rule = str(turnover_summary.get("approved_rule_code") or "")
        research_enabled = input_ready
        backtest_enabled = input_ready and generic_execution_ready
        diagnostic_shadow_enabled = bool(
            backtest_enabled
            and latest_turnover_comparison
            and latest_turnover_comparison["diagnostic_shadow_allowed"]
        )
        production_shadow_days = int(
            latest_turnover_comparison["production_shadow_required_days"]
            if latest_turnover_comparison
            else 60
        )
        release_planes = [
            {
                "code": "engineering",
                "label": "工程与账本",
                "status": "ready" if generic_execution_ready else "blocked",
                "enabled": generic_execution_ready,
                "detail": (
                    "撮合、会计与历史时点证据可复核"
                    if generic_execution_ready
                    else "通用撮合或完整性证据尚未就绪"
                ),
            },
            {
                "code": "data",
                "label": "权威数据",
                "status": "ready" if input_ready else "blocked",
                "enabled": input_ready,
                "detail": (
                    "核心行情、可交易性与冻结因子可用于研究"
                    if input_ready
                    else "仅阻断受影响的数据域和依赖研究"
                ),
            },
            {
                "code": "research",
                "label": "模型研究",
                "status": "ready" if research_enabled else "blocked",
                "enabled": research_enabled,
                "detail": (
                    "线性基线、LightGBM与XGBoost允许持续训练和比较"
                    if research_enabled
                    else "等待核心研究输入，不以策略收益作为工程门禁"
                ),
            },
            {
                "code": "simulation",
                "label": "回测与诊断影子",
                "status": "ready" if diagnostic_shadow_enabled else (
                    "degraded" if backtest_enabled else "blocked"
                ),
                "enabled": backtest_enabled,
                "detail": (
                    "允许诊断影子收集证据，不代表生产晋级"
                    if diagnostic_shadow_enabled
                    else "回测可用；诊断影子等待已登记候选"
                    if backtest_enabled
                    else "等待通用回测引擎证据"
                ),
            },
            {
                "code": "production",
                "label": "自动执行",
                "status": "not_authorized",
                "enabled": False,
                "detail": f"保持关闭；{production_shadow_days}日仅用于生产晋级评审",
            },
        ]
        profile_states = []
        for profile in profiles:
            horizon = str(profile["horizon_profile"])
            blockers: list[str] = []
            if not input_ready:
                blockers.append("authoritative_input_gate_not_passed")
            if horizon == "long":
                blockers.append("fundamental_shareholder_composite_not_frozen")
            elif horizon == "medium" and not medium_execution_ready:
                blockers.append("medium_profile_not_run")
            elif not generic_execution_ready:
                blockers.append("generic_daily_execution_engine_not_run")
            readiness = "blocked"
            if input_ready:
                if horizon == "short" and generic_execution_ready:
                    readiness = "evidence_ready"
                elif horizon == "medium" and medium_execution_ready:
                    readiness = "evidence_ready"
                elif horizon != "long":
                    readiness = "contract_ready"
            profile_states.append(
                {
                    **profile,
                    "readiness": readiness,
                    "blockers": blockers,
                }
            )
        return {
            "status": "contract_ready" if input_ready else "blocked",
            "engine_version": ENGINE_VERSION,
            "generic_execution_enabled": generic_execution_ready,
            "live_trading_enabled": False,
            "input_ready": input_ready,
            "profiles": profile_states,
            "release_planes": release_planes,
            "model_research_tracks": [
                {
                    **dict(row),
                    "runtime_available": runtime_available(str(row["algorithm_code"])),
                    "runtime_detail": runtime_detail(str(row["algorithm_code"])),
                }
                for row in model_research_tracks
            ],
            "production_shadow_required_days": production_shadow_days,
            "evidence": {
                **evidence_state,
                "score_lineage_consistent": score_lineage_consistent,
                "recorded_score_rows": recorded_score_rows,
                "tradeability": dict(tradeability) if tradeability else None,
                "linear_model": dict(model) if model else None,
                "latest_reference_account": dict(broker) if broker else None,
                "generic_backtest_run_count": int(run_count["run_count"] or 0)
                if run_count
                else 0,
                "latest_baseline": dict(latest_baseline)
                if latest_baseline
                else None,
                "latest_medium": dict(latest_medium)
                if latest_medium
                else None,
                "latest_model_comparison": (
                    {
                        **dict(latest_model_comparison),
                        "items": [
                            dict(item) for item in latest_model_comparison_items
                        ],
                        "portfolio_attribution": (
                            dict(latest_model_portfolio_attribution)
                            if latest_model_portfolio_attribution
                            else None
                        ),
                    }
                    if latest_model_comparison
                    else None
                ),
                "latest_model_stability": (
                    dict(latest_model_stability)
                    if latest_model_stability
                    else None
                ),
                "latest_medium_turnover_comparison": (
                    dict(latest_medium_turnover_comparison)
                    if latest_medium_turnover_comparison
                    else None
                ),
                "latest_port_beta_comparison": (
                    dict(latest_port_beta_comparison)
                    if latest_port_beta_comparison
                    else None
                ),
                "latest_port_beta_exposure_diagnostic": (
                    dict(latest_port_beta_exposure_diagnostic)
                    if latest_port_beta_exposure_diagnostic
                    else None
                ),
                "latest_port_beta_factor_attribution": (
                    dict(latest_port_beta_factor_attribution)
                    if latest_port_beta_factor_attribution
                    else None
                ),
                "latest_lightgbm_ablation": (
                    dict(latest_lightgbm_ablation)
                    if latest_lightgbm_ablation
                    else None
                ),
                "latest_port_beta_soft_adjustment": (
                    dict(latest_port_beta_soft_adjustment)
                    if latest_port_beta_soft_adjustment
                    else None
                ),
                "latest_diagnostic": dict(latest_diagnostic)
                if latest_diagnostic
                else None,
                "latest_stability": dict(latest_stability)
                if latest_stability
                else None,
                "research_proposals": proposals,
                "latest_turnover_comparison": dict(latest_turnover_comparison)
                if latest_turnover_comparison
                else None,
                "latest_turnover_diagnostic": dict(latest_turnover_diagnostic)
                if latest_turnover_diagnostic
                else None,
                "research_asset_governance": research_assets,
            },
            "next_gate": (
                "TURN-R1B已解除跌出Top40持仓的退出迟滞，跑赢窗口、回撤和退出审计"
                "均通过；但单次双边换手161.98%、成本占比中位数3.69%仍未过线。"
                "该结论仅表示暂不替换基线；研究、回测、诊断影子以及LightGBM/XGBoost"
                "挑战实验继续开放，自动执行仍关闭。"
                if latest_turnover_rule == "TURN-R1B"
                else
                "P2.2失败窗口诊断确认：单次最多替换4只造成退出迟滞，"
                "差异持仓中95.75%已经跌出Top40。TURN-R1暂不替换基线；"
                "允许建立独立新候选和挑战模型实验，不自动调参或下单。"
                if turnover_diagnostic_ready
                else
                "TURN-R1虽显著降低换手，但未通过跑赢窗口数与回撤劣化门禁；"
                "仅标记为暂不替换基线；允许继续回测和诊断影子，不把60日生产观察"
                "作为模型研发前置。"
                if turnover_comparison_ready
                else "两份研究提案已冻结待审；建议优先评审换手约束R1，市场状态门禁"
                "继续保持设计态。任何批准均须创建新策略版本并重新验证。"
                if proposal_ready
                else "固定参数多窗口复核结论为跨时期不稳定；保留证据并继续挑战模型"
                "研究，不以负收益阻断训练、回测或新版本实验。"
                if stability_ready
                else "负收益诊断已冻结；下一步保持参数不变，使用多个非重叠历史窗口"
                "复核这是市场状态偏差还是持续失效。"
                if diagnostic_ready
                else "短期撮合证据已通过；允许诊断、模型训练和挑战者回测，"
                "但不得据此自动替换基线或用于实盘。"
                if generic_execution_ready
                else "实现并验证通用日频撮合器；在首个运行通过前，"
                "三周期账户只展示冻结契约。"
            ),
            "result_boundary": (
                "短期运行仅证明历史时点、订单、持仓和净值账本可复核；"
                "负收益属于研究结论，不阻断后续实验；当前结果不构成买卖建议。"
                if generic_execution_ready
                else "当前确认P2输入数据与不可变策略契约已经就绪；"
                "尚未生成通用三周期回测收益，不得把既有固定10日参考账户"
                "改名为短中长期策略绩效。"
            ),
        }

    @staticmethod
    def _ensure_profiles(connection: Any) -> list[dict[str, Any]]:
        for config in PROFILE_CONFIGS:
            strategy_id = uuid5(
                NAMESPACE_URL,
                f"jiuzhang://backtest/{config['strategy_code']}/{config['version']}",
            )
            fingerprint = hashlib.sha256(_canonical(config).encode("utf-8")).hexdigest()
            connection.execute(
                """
                insert into backtest_strategy_version(
                    id, strategy_code, strategy_name, version, horizon_profile,
                    lifecycle_status, configuration, configuration_fingerprint,
                    created_by
                ) values (%s, %s, %s, %s, %s, 'draft', %s, %s, %s)
                on conflict(strategy_code, version) do nothing
                """,
                (
                    strategy_id,
                    config["strategy_code"],
                    config["strategy_name"],
                    config["version"],
                    config["horizon_profile"],
                    Jsonb(config),
                    fingerprint,
                    "p2-contract-bootstrap",
                ),
            )
        connection.commit()
        rows = connection.execute(
            """
            select id, strategy_code, strategy_name, version, horizon_profile,
                   lifecycle_status, configuration, configuration_fingerprint
            from backtest_strategy_version
            where created_by='p2-contract-bootstrap'
            order by case horizon_profile
                when 'short' then 1 when 'medium' then 2 else 3 end
            """
        ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _ensure_proposals(
        connection: Any,
        profiles: list[dict[str, Any]],
        latest_stability: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        if latest_stability is None:
            return []
        short_profile = next(
            (item for item in profiles if item["horizon_profile"] == "short"),
            None,
        )
        if short_profile is None:
            return []
        for config in PROPOSAL_CONFIGS:
            identity = (
                f"jiuzhang://backtest-proposal/{config['proposal_code']}/"
                f"{config['proposal_version']}"
            )
            proposal_id = uuid5(NAMESPACE_URL, identity)
            governed_config = {
                **config,
                "strategy_version_id": str(short_profile["id"]),
                "stability_batch_id": str(latest_stability["id"]),
                "governance": {
                    "automatic_execution": False,
                    "approval_required": True,
                    "parameter_tuning_performed": False,
                    "model_upgrade_performed": False,
                    "creates_new_strategy_version_if_approved": True,
                },
            }
            fingerprint = hashlib.sha256(
                _canonical(governed_config).encode("utf-8")
            ).hexdigest()
            connection.execute(
                """
                insert into backtest_research_proposal(
                    id, proposal_code, proposal_title, proposal_version,
                    proposal_category, strategy_version_id, stability_batch_id,
                    lifecycle_status, hypothesis, observed_evidence,
                    candidate_rules, acceptance_criteria, governance,
                    configuration_fingerprint, created_by
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, 'draft_review', %s, %s,
                    %s, %s, %s, %s, 'p2-b4-proposal-bootstrap'
                )
                on conflict(proposal_code, proposal_version) do nothing
                """,
                (
                    proposal_id,
                    config["proposal_code"],
                    config["proposal_title"],
                    config["proposal_version"],
                    config["proposal_category"],
                    short_profile["id"],
                    latest_stability["id"],
                    config["hypothesis"],
                    Jsonb(config["observed_evidence"]),
                    Jsonb(config["candidate_rules"]),
                    Jsonb(config["acceptance_criteria"]),
                    Jsonb(governed_config["governance"]),
                    fingerprint,
                ),
            )
        connection.commit()
        rows = connection.execute(
            """
            select id, proposal_code, proposal_title, proposal_version,
                   proposal_category, lifecycle_status, hypothesis,
                   observed_evidence, candidate_rules, acceptance_criteria,
                   governance, configuration_fingerprint, created_at
            from backtest_research_proposal
            where strategy_version_id=%s and stability_batch_id=%s
            order by proposal_category, proposal_code
            """,
            (short_profile["id"], latest_stability["id"]),
        ).fetchall()
        return [dict(row) for row in rows]
