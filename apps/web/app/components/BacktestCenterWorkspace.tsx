"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "./AppShell";
import { authFetch } from "./ApplicationAuthGate";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { ResearchDecisionBar } from "./ResearchDecisionBar";
import { TradeabilityWorkspace } from "./TradeabilityWorkspace";

type Horizon = "short" | "medium" | "long";
type Tab = "overview" | "promotion" | "assets" | "profiles" | "tradeability";

type ResearchAssetGovernance = {
  status: "ready";
  registry_version: string;
  summary: {
    total_assets: number;
    pending_review_count: number;
    observing_count: number;
    mixed_count: number;
    rejected_count: number;
    released_count: number;
    frozen_count: number;
    production_pointer_count: number;
    lineage_edge_count: number;
  };
  production_releases: Array<{
    release_slot: string;
    release_version: string;
    effective_from: string;
    asset_name: string;
    asset_version: string;
    lifecycle_status: string;
    automatic_promotion: false;
    automatic_execution_allowed: false;
  }>;
  triage: {
    current_research_count: number;
    manual_review_queue_count: number;
    frozen_history_count: number;
    released_count: number;
    automatic_lifecycle_change_allowed: false;
    personal_research_boundary: string;
    review_queue_by_type: Array<{
      asset_type: string;
      total_count: number;
      pending_review_count: number;
      observing_count: number;
      frozen_count: number;
    }>;
  };
  assets: Array<{
    id: string;
    asset_type: string;
    asset_name: string;
    asset_version: string;
    lifecycle_status: string;
    conclusion_summary: string;
    data_cutoff: string | null;
    evidence_fingerprint: string | null;
    production_impact: boolean;
    automatic_schedule_allowed: boolean;
    reevaluation_condition: Record<string, unknown>;
    source_table: string | null;
    parent_count: number;
    child_count: number;
    updated_at: string;
  }>;
  governance: {
    frozen_statuses: string[];
    automatic_promotion_allowed: false;
    automatic_execution_allowed: false;
    cold_archive_started: false;
    source_evidence_copied: false;
  };
};

type Profile = {
  id: string;
  strategy_code: string;
  strategy_name: string;
  version: string;
  horizon_profile: Horizon;
  lifecycle_status: "draft" | "frozen" | "retired";
  configuration_fingerprint: string;
  configuration: {
    holding_trade_days: number;
    rebalance_trade_days: number;
    target_size: number;
    signal_rule: string;
    execution_rule: string;
    benchmark_rule: string;
  };
  readiness: "contract_ready" | "evidence_ready" | "blocked";
  blockers: string[];
};

type ResearchProposal = {
  id: string;
  proposal_code: string;
  proposal_title: string;
  proposal_version: string;
  proposal_category: "market_regime_gate" | "turnover_control";
  lifecycle_status: "draft_review" | "approved" | "rejected" | "retired";
  hypothesis: string;
  observed_evidence: Record<string, string | number>;
  candidate_rules: Array<{
    rule_code: string;
    label: string;
    decision_time: string;
    minimum_state_duration_trade_days?: number;
    entry_rank_lte?: number;
    retain_rank_lte?: number;
    minimum_rank_improvement?: number;
    maximum_replacements_per_rebalance?: number;
    force_exit_rank_gt?: number;
    fixed_cap_applies_to_forced_exit?: boolean;
  }>;
  acceptance_criteria: Array<{
    metric: string;
    operator: "eq" | "gte" | "lte";
    value: string | number;
  }>;
  governance: {
    automatic_execution: false;
    approval_required: true;
    parameter_tuning_performed: false;
    model_upgrade_performed: false;
    creates_new_strategy_version_if_approved: true;
  };
  configuration_fingerprint: string;
};

type Readiness = {
  status: "contract_ready" | "blocked";
  engine_version: string;
  generic_execution_enabled: boolean;
  live_trading_enabled: boolean;
  input_ready: boolean;
  profiles: Profile[];
  release_planes: Array<{
    code: "engineering" | "data" | "research" | "simulation" | "production";
    label: string;
    status: "ready" | "degraded" | "blocked" | "not_authorized";
    enabled: boolean;
    detail: string;
  }>;
  model_research_tracks: Array<{
    algorithm_code: string;
    algorithm_name: string;
    role: "champion" | "challenger";
    decision_role: "primary" | "auxiliary";
    selection_ranking_enabled: boolean;
    selection_priority: number;
    research_status: "active_baseline" | "research_ready" | "paused";
    training_allowed: boolean;
    backtest_allowed: boolean;
    may_replace_champion: boolean;
    automatic_execution_allowed: boolean;
    required_evidence: string[];
    runtime_available: boolean;
    runtime_detail: string;
  }>;
  production_shadow_required_days: number;
  evidence: {
    daily_bar_rows: number;
    daily_bar_start: string | null;
    daily_bar_end: string | null;
    score_rows: number;
    score_security_count: number;
    score_trade_days: number;
    score_start: string | null;
    score_end: string | null;
    factor_snapshot_rows: number;
    score_lineage_consistent: boolean;
    recorded_score_rows: number;
    generic_backtest_run_count: number;
    tradeability: null | {
      requested_start: string;
      requested_end: string;
      snapshot_row_count: number;
      readiness_passed: boolean;
    };
    linear_model: null | {
      model_version: string;
      validation_gate_passed: boolean | null;
    };
    latest_reference_account: null | {
      evaluation_start: string;
      evaluation_end: string;
      daily_row_count: number;
      executed_order_count: number;
      readiness_passed: boolean;
    };
    latest_baseline: null | {
      id: string;
      horizon_profile: Horizon;
      status: "succeeded";
      governance_status: "evidence_ready";
      evaluation_start: string;
      evaluation_end: string;
      benchmark_code: string;
      benchmark_kind: string;
      nav_row_count: number;
      order_row_count: number;
      position_row_count: number;
      rejection_row_count: number;
      accounting_identity_break_count: number;
      point_in_time_violation_count: number;
      metrics: Record<string, string | number | boolean>;
      completed_at: string;
    };
    latest_medium: null | {
      id: string;
      evaluation_start: string;
      evaluation_end: string;
      nav_row_count: number;
      order_row_count: number;
      position_row_count: number;
      accounting_identity_break_count: number;
      point_in_time_violation_count: number;
      metrics: Record<string, string | number | boolean>;
      completed_at: string;
    };
    latest_model_comparison: null | {
      id: string;
      evaluation_start: string;
      evaluation_end: string;
      comparison_version: string;
      automatic_execution_allowed: false;
      completed_at: string;
      items: Array<{
        signal_source: "linear_factor" | "lightgbm_lambdarank" | "xgboost_ranker";
        backtest_run_id: string;
        total_return: string;
        benchmark_return: string;
        active_return: string;
        maximum_drawdown: string;
        turnover: string;
        transaction_cost_cny: string;
        point_in_time_violation_count: number;
        accounting_identity_break_count: number;
      }>;
      portfolio_attribution: null | {
        diagnostic_version: string;
        status: "evidence_ready" | "rejected";
        evidence_fingerprint: string;
        calculated_at: string;
        diagnostic: {
          comparison: {
            best_active_signal_source: "linear_factor" | "lightgbm_lambdarank" | "xgboost_ranker";
            lightgbm_active_improvement_vs_linear: string;
            xgboost_active_improvement_vs_linear: string;
          };
          items: Array<{
            signal_source: "linear_factor" | "lightgbm_lambdarank" | "xgboost_ranker";
            return_transmission: {
              net_total_return: string;
              benchmark_return: string;
              active_return: string;
              gross_active_static_proxy: string;
            };
            market_beta: {
              beta: string | null;
              aligned_day_count: number;
              market_state_evidence: Array<{
                state: "market_up" | "market_balanced" | "market_down";
                days: number;
                mean_active_return: string;
              }>;
            };
            portfolio_construction: {
              average_position_count: string;
              underfilled_day_count: number;
              average_cash_weight: string;
              maximum_cash_weight: string;
              industry_concentration: {
                coverage_ratio: string;
                average_top_industry_weight: string;
                maximum_top_industry_weight: string;
                average_hhi: string;
                effective_industry_count: string;
                top_industries: Array<{
                  industry_name: string;
                  average_portfolio_weight: string;
                  maximum_portfolio_weight: string;
                }>;
              };
            };
            turnover_and_cost: {
              total_turnover: string;
              average_turnover_per_rebalance: string;
              transaction_cost_cny: string;
              cost_share_of_initial_capital: string;
              unexecuted_order_ratio: string;
            };
            evidence_findings: string[];
          }>;
          next_research_step: string;
        };
      };
    };
    latest_medium_turnover_comparison: null | {
      id: string;
      comparison_version: string;
      status: "succeeded";
      assessment: "promising" | "mixed" | "rejected" | "invalid";
      evaluation_start: string;
      evaluation_end: string;
      evidence_fingerprint: string;
      model_parameter_changed: false;
      raw_model_score_changed: false;
      raw_model_ranking_changed: false;
      parameter_search_performed: false;
      automatic_execution_allowed: false;
      completed_at: string;
      summary: {
        rule_code: "PORT-TURN-M1";
        assessment: "promising" | "mixed" | "rejected" | "invalid";
        evaluation_role: "historical_replay_not_sealed";
        active_return_positive: boolean;
        evidence: {
          baseline: {
            active_return: string;
            total_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
            realized_internal_beta: string | null;
          };
          candidate: {
            active_return: string;
            total_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
            realized_internal_beta: string | null;
          };
          delta: {
            active_return: string;
            maximum_drawdown: string;
            turnover: string;
            turnover_reduction_ratio: string;
            transaction_cost_cny: string;
            transaction_cost_reduction_ratio: string;
            realized_internal_beta: string | null;
          };
          rebalance_audit: {
            rebalance_count: number;
            average_overlap_vs_baseline: string;
            average_buffered_retentions: string;
            maximum_buffered_retentions: number;
            forced_exit_count: number;
            all_target_counts_complete: boolean;
          };
          integrity_ready: boolean;
          raw_model_ranking_identical: boolean;
        };
      };
    };
    latest_port_beta_comparison: null | {
      id: string;
      comparison_version: string;
      assessment: "promising" | "mixed" | "invalid";
      evaluation_start: string;
      evaluation_end: string;
      evidence_fingerprint: string;
      model_parameter_changed: false;
      ranking_changed: false;
      automatic_execution_allowed: false;
      completed_at: string;
      summary: {
        rule_code: "PORT-BETA-R1";
        assessment: "promising" | "mixed" | "invalid";
        positive_return_required: false;
        evidence: {
          baseline: {
            active_return: string;
            total_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
            realized_internal_beta: string | null;
          };
          candidate: {
            active_return: string;
            total_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
            realized_internal_beta: string | null;
          };
          delta: {
            active_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
          };
          constraint_audit: {
            rebalance_count: number;
            satisfied_count: number;
            all_rebalances_satisfied: boolean;
            average_replacements: string;
            maximum_replacements: number;
            average_baseline_target_beta: string;
            average_constrained_target_beta: string;
            minimum_evidence_security_count: number;
          };
          integrity_ready: boolean;
          model_parameters_changed: false;
          raw_model_ranking_changed: false;
          same_tradeability_run: boolean;
        };
      };
    };
    latest_port_beta_exposure_diagnostic: null | {
      id: string;
      diagnostic_version: string;
      status: "succeeded";
      signal_date_count: number;
      evidence_fingerprint: string;
      model_parameter_changed: false;
      ranking_changed: false;
      automatic_execution_allowed: false;
      completed_at: string;
      diagnostic: {
        aggregate: {
          feasible_rebalances: {
            top60: number;
            top120: number;
            full: number;
          };
          mean_rank_beta_pearson: string | null;
          findings: string[];
        };
        boundaries: {
          read_only_diagnostic: true;
          model_parameter_changed: false;
          raw_score_changed: false;
          ranking_changed: false;
          portfolio_membership_changed: false;
          automatic_execution_allowed: false;
        };
      };
    };
    latest_port_beta_factor_attribution: null | {
      id: string;
      attribution_version: string;
      status: "succeeded";
      signal_date_count: number;
      evidence_fingerprint: string;
      model_parameter_changed: false;
      raw_score_changed: false;
      ranking_changed: false;
      portfolio_membership_changed: false;
      automatic_execution_allowed: false;
      completed_at: string;
      attribution: {
        aggregate: {
          mean_model_score_beta_pearson: string | null;
          low_beta_drivers: string[];
          findings: string[];
          factors: Array<{
            feature: string;
            label: string;
            mean_raw_beta_pearson: string | null;
            mean_feature_score_pearson: string | null;
            mean_shap_beta_pearson: string | null;
            mean_shap_beta_spearman: string | null;
            mean_importance_share: string | null;
            low_beta_date_count: number;
            high_beta_date_count: number;
            neutral_date_count: number;
          }>;
        };
        boundaries: {
          association_not_causation: true;
          read_only_diagnostic: true;
          model_parameter_changed: false;
          raw_score_changed: false;
          ranking_changed: false;
          portfolio_membership_changed: false;
          automatic_execution_allowed: false;
        };
      };
    };
    latest_lightgbm_ablation: null | {
      id: string;
      protocol_version: string;
      status: "succeeded";
      candidate_count: number;
      evidence_fingerprint: string;
      parameter_search_performed: false;
      sealed_test_used_for_selection: false;
      model_promotion_authorized: false;
      production_ranking_changed: false;
      automatic_execution_allowed: false;
      completed_at: string;
      summary: {
        future_observation_candidates: string[];
        items: Array<{
          candidate_code: string;
          removed_feature: string;
          best_tree_count: number;
          validation_deltas: {
            mean_rank_ic: string;
            mean_ndcg_at_20: string;
            mean_top20_return_after_cost_proxy: string;
            positive_rank_ic_ratio: string;
          };
          sealed_test_deltas: {
            mean_rank_ic: string;
            mean_ndcg_at_20: string;
            mean_top20_return_after_cost_proxy: string;
            positive_rank_ic_ratio: string;
          };
          beta_diagnostic: {
            baseline_mean_model_score_beta_pearson: string | null;
            candidate_mean_model_score_beta_pearson: string | null;
            change_toward_higher_beta: string | null;
            used_for_selection: false;
          };
          validation_gate_passed: boolean;
          assessment: "future_observation_candidate" | "validation_rejected";
          sealed_test_used_for_selection: false;
          post_hoc_beta_used_for_selection: false;
        }>;
        boundaries: {
          diagnostic_ablation_only: true;
          parameter_search_performed: false;
          sealed_test_used_for_selection: false;
          post_hoc_beta_used_for_selection: false;
          model_promotion_authorized: false;
          production_ranking_changed: false;
          automatic_execution_allowed: false;
        };
      };
    };
    latest_port_beta_soft_adjustment: null | {
      id: string;
      comparison_version: string;
      status: "succeeded";
      assessment: "promising" | "mixed" | "rejected" | "invalid";
      evidence_fingerprint: string;
      parameter_search_performed: false;
      automatic_execution_allowed: false;
      completed_at: string;
      summary: {
        rule_code: "PORT-BETA-SOFT-R1";
        assessment: "promising" | "mixed" | "rejected" | "invalid";
        single_candidate: string;
        evidence: {
          baseline: {
            realized_internal_beta: string | null;
            active_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
          };
          candidate: {
            realized_internal_beta: string | null;
            active_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
          };
          delta: {
            realized_internal_beta: string;
            average_target_beta: string | null;
            active_return: string;
            maximum_drawdown: string;
            turnover: string;
            transaction_cost_cny: string;
            transaction_cost_ratio: string | null;
          };
          soft_adjustment_audit: {
            rebalance_count: number;
            beta_complete_rebalance_count: number;
            minimum_evidence_security_count: number;
            average_replacements: string;
            minimum_overlap: number;
          };
          integrity_ready: boolean;
          candidate_pool_expanded: false;
          parameter_search_performed: false;
          automatic_execution: false;
        };
      };
    };
    latest_model_stability: null | {
      id: string;
      stability_version: string;
      assessment: "challenger_candidate" | "mixed" | "persistent_negative";
      evaluation_start: string;
      evaluation_end: string;
      window_count: number;
      succeeded_window_count: number;
      evidence_fingerprint: string;
      automatic_execution_allowed: false;
      model_promotion_authorized: false;
      completed_at: string;
      summary: {
        train_end: string;
        integrity_ready: boolean;
        model_summary: Array<{
          signal_source: "linear_factor" | "lightgbm_lambdarank" | "xgboost_ranker";
          assessment: "stable_positive_candidate" | "mixed" | "persistent_negative";
          window_count: number;
          positive_active_windows: number;
          positive_active_ratio: string;
          median_total_return: string;
          median_active_return: string;
          worst_active_return: string;
          best_active_return: string;
          median_turnover: string;
          windows_beating_linear: number;
          beat_linear_ratio: string;
        }>;
      };
    };
    latest_diagnostic: null | {
      diagnostic_version: string;
      performance_assessment: "positive_evidence" | "negative_evidence" | "mixed";
      evidence_fingerprint: string;
      calculated_at: string;
      diagnostic: {
        negative_evidence: string[];
        return_and_cost: {
          net_total_return: string;
          benchmark_return: string;
          active_return: string;
          transaction_cost_cny: string;
          cost_share_of_initial_capital: string;
          gross_return_static_proxy: string;
          gross_proxy_is_exact: boolean;
        };
        turnover: {
          total: string;
          rebalance_days: number;
          average_per_rebalance: string;
          order_rows: number;
        };
        market_direction_diagnostic: Array<{
          state: "market_up" | "market_balanced" | "market_down";
          days: number;
          strategy_return: string;
          benchmark_return: string;
          mean_active_return: string;
        }>;
        industry_concentration: {
          coverage_ratio: string;
          ambiguous_position_rows: number;
          top_industries: Array<{
            industry_name: string;
            average_weight: string;
            maximum_weight: string;
          }>;
        };
        factor_selection_exposure: Array<{
          factor_code: string;
          factor_name: string;
          included: boolean;
          model_weight: string;
          learned_sign: number | null;
          selection_exposure_z: string | null;
        }>;
        evidence_boundaries: Record<string, boolean>;
      };
    };
    latest_stability: null | {
      stability_version: string;
      assessment: "persistent_negative" | "unstable" | "positive_candidate";
      window_count: number;
      succeeded_window_count: number;
      evidence_fingerprint: string;
      completed_at: string;
      summary: {
        train_end: string;
        parameters_frozen: boolean;
        positive_total_windows: number;
        positive_active_windows: number;
        positive_active_ratio: string;
        median_total_return: string;
        median_active_return: string;
        worst_active_return: string;
        best_active_return: string;
        average_turnover: string;
        accounting_identity_breaks: number;
        point_in_time_violations: number;
        period_summary: Array<{
          period: "validation" | "test";
          windows: number;
          positive_active_windows: number;
          median_active_return: string;
          worst_active_return: string;
          best_active_return: string;
        }>;
        windows: Array<{
          sequence_number: number;
          period: "validation" | "test";
          evaluation_start: string;
          evaluation_end: string;
          trade_days: number;
          total_return: string;
          benchmark_return: string;
          active_return: string;
          maximum_drawdown: string;
          turnover: string;
        }>;
      };
    };
    research_proposals: ResearchProposal[];
    research_asset_governance: ResearchAssetGovernance;
    latest_turnover_comparison: null | {
      id: string;
      comparison_version: string;
      assessment: "historical_candidate" | "historical_rejected";
      window_count: number;
      succeeded_window_count: number;
      historical_acceptance_passed: boolean;
      shadow_acceptance_passed: boolean;
      overall_acceptance_passed: boolean;
      evidence_fingerprint: string;
      completed_at: string;
      summary: {
        approved_rule_code: "TURN-R1" | "TURN-R1B";
        baseline_strategy_version: string;
        candidate_strategy_version: string;
        average_two_way_turnover_per_rebalance: string;
        average_candidate_window_turnover: string;
        average_baseline_window_turnover: string;
        turnover_reduction_ratio: string;
        median_candidate_total_return: string;
        median_candidate_active_return: string;
        median_active_return_delta_vs_baseline: string;
        positive_active_windows: number;
        historical_criteria: Array<{
          metric: string;
          actual: string | number;
          operator: "eq" | "gte" | "lte";
          threshold: string | number;
          passed: boolean;
        }>;
        future_shadow: {
          required_trade_days: number;
          observed_trade_days: number;
          passed: boolean;
        };
        windows: Array<{
          sequence_number: number;
          period: "validation" | "test";
          evaluation_start: string;
          evaluation_end: string;
          baseline_active_return: string;
          candidate_active_return: string;
          active_return_delta: string;
          maximum_drawdown_deterioration: string;
        }>;
      };
    };
    latest_turnover_diagnostic: null | {
      comparison_batch_id: string;
      diagnostic_version: string;
      status: "succeeded";
      assessment: "replacement_limit_lag_dominant" | "retention_drag_dominant" | "insufficient_evidence";
      evidence_fingerprint: string;
      calculated_at: string;
      evidence_boundaries: Record<string, boolean>;
      diagnostic: {
        assessment: string;
        target_sequences: number[];
        mean_five_day_divergence_spread: string;
        negative_spread_events: number;
        evaluable_divergence_events: number;
        candidate_only_position_observations: number;
        outside_top40_position_observations: number;
        outside_top40_position_ratio: string;
        transaction_cost_saving_cny: string;
        windows: Array<{
          sequence_number: number;
          period: "validation" | "test";
          evaluation_start: string;
          evaluation_end: string;
          baseline_active_return: string;
          candidate_active_return: string;
          active_return_delta: string;
          maximum_drawdown_deterioration: string;
          average_position_overlap_ratio: string;
          transaction_cost_saving_cny: string;
          order_audit: {
            baseline: { orders: number; rejected: number };
            candidate: { orders: number; rejected: number };
          };
          worst_relative_days: Array<{
            trade_date: string;
            baseline_return: string;
            candidate_return: string;
            candidate_minus_baseline: string;
          }>;
        }>;
      };
    };
  };
  next_gate: string;
  result_boundary: string;
};

type ModelResearchOperations = {
  control: {
    trigger_mode: "manual" | "automatic";
    schedule_frequency: "weekly" | "monthly";
    weekly_day: number;
    scheduled_time: string;
    algorithms: string[];
    max_rows: number;
    max_trade_days: number;
    per_day_cap: number;
    hard_timeout_seconds: number;
    daily_inference_enabled: boolean;
    daily_inference_time: string;
    automatic_execution_allowed: false;
    quarterly_manual_review_required: true;
  };
  latest_run: null | {
    id: string;
    job_id: string;
    trigger_mode: "manual" | "automatic";
    status: "queued" | "running" | "succeeded" | "failed";
    queue_status: "queued" | "running" | "succeeded" | "partial" | "failed";
    stage: string;
    progress_percent: number;
    data_cutoff: string;
    train_start: string | null;
    train_end: string | null;
    validation_start: string | null;
    validation_end: string | null;
    test_start: string | null;
    test_end: string | null;
    purge_trade_days: number;
    sample_row_count: number;
    train_row_count: number;
    validation_row_count: number;
    test_row_count: number;
    model_result_count: number;
    assessment: "promising" | "mixed" | "weak" | null;
    requested_by: string;
    error_message: string | null;
    live_trade_authorized: false;
    automatic_execution_allowed: false;
    requested_at: string;
    completed_at: string | null;
  };
  latest_results: Array<{
    algorithm_code: string;
    model_version: string;
    status: "succeeded" | "failed";
    verdict: "promising" | "mixed" | "weak" | null;
    metrics: {
      horizon_days?: number;
      parameter_search?: {
        protocol_version: string;
        bounded: boolean;
        trial_budget: number;
        selection_set: "validation";
        test_used_for_selection: false;
        selected_trial_code: string;
      };
      validation?: Record<string, number>;
      test?: Record<string, number>;
      training?: {
        protocol_version: string;
        optimization_metric: string;
        evaluation_set: "validation";
        test_used_for_training: false;
        early_stopping_rounds: number;
        maximum_iterations: number;
        iterations_evaluated: number;
        best_tree_count: number;
        best_validation_score: number;
        stopped_early: boolean;
        early_stop_diagnosis?: {
          version: string;
          diagnosis_code: string;
          next_action: string;
          automatic_parameter_change_allowed: false;
          best_iteration_ratio: number;
          first_validation_score: number;
          best_history_score: number;
          last_validation_score: number;
          score_range: number;
          score_std: number;
          post_best_score_change: number;
        };
        split_fingerprints: {
          train: string;
          validation: string;
          test: string;
        };
      };
    };
    performance_scorecard: {
      prediction_quality?: number;
      cross_period_stability?: number;
      portfolio_return_proxy?: number;
      tradability_proxy?: number;
      composite_score?: number;
      boundary?: string;
    };
    feature_importance: Array<{ factor_code: string; importance: number }>;
    artifact_checksum: string | null;
    error_message: string | null;
  }>;
  latest_inference: null | {
    id: string;
    model_run_id: string;
    status: "queued" | "running" | "succeeded" | "failed";
    queue_status: "queued" | "running" | "succeeded" | "partial" | "failed";
    stage: string;
    progress_percent: number;
    factor_trade_date: string;
    signal_available_date: string;
    requested_by: string;
    algorithm_count: number;
    security_count: number;
    score_row_count: number;
    coverage_ratio: string;
    error_message: string | null;
  };
  latest_score_summaries: Array<{
    algorithm_code: string;
    model_version: string;
    factor_trade_date: string;
    signal_available_date: string;
    security_count: number;
    minimum_percentile: string;
    maximum_percentile: string;
  }>;
  latest_mature_data_cutoff: string | null;
  horizon_clocks: Record<string, {
    horizon_days: number;
    mature_factor_date: string | null;
    evidence_available_date: string | null;
    mature_row_count: number;
    independent_clock: boolean;
  }>;
  new_research_available: boolean;
  repeat_run_block_reason: string | null;
  boundary: string;
};

type ModelHorizonStability = {
  id: string;
  source_model_run_id: string;
  stability_version: string;
  status: "running" | "succeeded" | "failed";
  window_trade_days: number;
  window_count: number;
  evidence_fingerprint: string | null;
  error_message: string | null;
  summary: {
    assessment?: "cross_horizon_stable" | "mixed_but_observable" | "horizon_divergence";
    parameter_frozen?: boolean;
    test_used_for_tuning?: false;
    ranking_policy_changed?: false;
    boundary?: string;
    horizons?: Array<{
      algorithm_code: string;
      horizon_days: number;
      window_count: number;
      positive_rank_ic_windows: number;
      positive_cost_proxy_windows: number;
      median_rank_ic: number;
      worst_rank_ic: number;
      best_rank_ic: number;
      median_ndcg_at_20: number;
      assessment: "stable_positive" | "mixed" | "weak";
    }>;
  };
};

type ModelFridayAction = {
  freeze: {
    id: string;
    model_run_id: string;
    inference_run_id: string;
    model_version: string;
    artifact_checksum: string;
    data_cutoff: string;
    factor_trade_date: string;
    signal_available_date: string;
    input_fingerprint: string;
    evidence_fingerprint: string;
    freeze_reason: string;
    frozen_at: string;
  };
  gate: {
    status: "eligible" | "observing" | "not_eligible";
    passed_count: number;
    failed_count: number;
    insufficient_count: number;
    criteria: Array<{
      key: string;
      label: string;
      status: "passed" | "failed" | "insufficient";
      observed: string | number | boolean | null;
      threshold: string;
      detail: string;
    }>;
    next_action: string;
    evidence_fingerprint: string;
  };
  pool: {
    id: string;
    screener_run_id: string;
    factor_trade_date: string;
    signal_available_date: string;
    policy_version: string;
    strict_overlap_count: number;
    strict_eligible_count: number;
    candidate_count: number;
    target_count: number;
    top30_evidence: {
      lightgbm_top30: Array<{ rank: number; ts_code: string; name: string; tradeability_eligible: boolean }>;
      xgboost_top30: Array<{ rank: number; ts_code: string; name: string; tradeability_eligible: boolean }>;
      strict_overlap_codes: string[];
      strict_eligible_codes: string[];
    };
    selection_policy: Record<string, string | number | boolean>;
    data_quality: Record<string, string | number | boolean | null>;
    evidence_fingerprint: string;
  };
  items: Array<{
    consensus_rank: number;
    ts_code: string;
    name: string;
    industry: string | null;
    lightgbm_rank: number;
    lightgbm_percentile: string;
    xgboost_rank: number;
    xgboost_percentile: string;
    linear_rank: number;
    linear_percentile: string;
    linear_score: number;
    consensus_score: string;
    strict_top30_overlap: boolean;
  }>;
  ai_review: null | {
    id: string;
    status: "succeeded" | "failed";
    retained_count: number;
    target_count: number;
    model_id: string;
    prompt_version: string;
    summary: string | null;
    error_message: string | null;
    reused_from_review_id: string | null;
    items: Array<{
      ts_code: string;
      name: string;
      industry: string | null;
      original_rank: number;
      review_rank: number | null;
      decision: "retain" | "watch" | "drop" | "insufficient";
      confidence: "high" | "medium" | "low";
      rationale: string;
    }>;
  };
  boundary: string;
};

type ModelFridayAiReviewQueued = {
  job_id: string;
  pool_id: string;
  status: "queued" | "running";
};

type ModelImprovementWorkbench = {
  clocks: Record<string, {
    role: string;
    horizon_days: number;
    mature_factor_date: string | null;
    evidence_available_date: string | null;
    mature_row_count: number;
    independent_clock: boolean;
  }>;
  current_gate: {
    status: "eligible" | "observing" | "not_eligible";
    passed_count: number;
    failed_count: number;
    insufficient_count: number;
    next_action: string;
    criteria: ModelFridayAction["gate"]["criteria"];
  };
  experiment: null | {
    id: string;
    job_id: string;
    base_model_version: string;
    base_artifact_checksum: string;
    candidate_model_version: string;
    experiment_code: string;
    label_protocol_version: string;
    label_definition: { levels: Array<{ level: number; percentile: string }> };
    only_changed_variable: string;
    status: "queued" | "running" | "succeeded" | "failed";
    stage: string;
    progress_percent: number;
    artifact_checksum: string | null;
    result_summary: null | {
      hypothesis_supported_on_validation: boolean;
      candidate_disposition: string;
      reason: string;
      historical_replay_boundary: string;
      validation: Record<string, { v14: number | null; v15: number | null; delta: number | null }>;
      historical_replay_diagnostic: Record<string, { v14: number | null; v15: number | null; delta: number | null }>;
    };
    error_message: string | null;
  };
  v14_review_plan: null | {
    model_version: string;
    artifact_checksum: string;
    signal_available_date: string;
    window_trade_days: number;
    required_window_count: number;
    status: string;
    binding_fingerprint: string;
    resolved_calendar_through: string | null;
    windows: Array<{
      sequence_number: number;
      observation_positions: [number, number];
      resolved_start: string | null;
      resolved_end: string | null;
      resolved_trade_days: number;
      status: string;
    }>;
  };
  top30_disagreement: null | {
    factor_trade_date: string;
    item_count: number;
    evidence_fingerprint: string;
    summary: {
      strict_overlap_count: number;
      lightgbm_only_count: number;
      xgboost_only_count: number;
      buckets: Record<string, {
        security_count: number;
        mean_size_log_mv: number | null;
        mean_liquidity_20: number | null;
        mean_beta_60: number | null;
        beta_coverage: number;
        top_industries: Array<{ industry_code: string; count: number }>;
      }>;
      lightgbm_minus_xgboost: Record<string, number | null>;
      interpretation_boundary: string;
    };
  };
  v14_attribution: null | {
    id: string;
    model_version: string;
    artifact_checksum: string;
    diagnostic_version: string;
    evidence_fingerprint: string;
    diagnostic: {
      conclusion_code: string;
      conclusion: string;
      next_action: string;
      periods: Record<"validation" | "historical_replay", {
        period: string;
        start: string;
        end: string;
        trade_days: number;
        deciles: Array<{ code: string; mean_forward_return: number }>;
        decile_monotonic_pair_ratio: number;
        middle_decile_monotonic_pair_ratio: number;
        decile_rank_return_correlation: number;
        d1_minus_d10: number;
        mean_top20_return: number;
        mean_top20_active_return: number;
        mean_top30_active_return: number;
        mean_rank21_30_active_return: number;
        top20_minus_rank21_30: number;
        positive_top20_active_ratio: number;
        top20_minus_d1_remainder: number;
        pattern_code: "ranking_effective" | "directional_but_non_monotonic" | "top_tail_failure" | "broad_ranking_instability";
        market_regimes: Array<{
          code: "up" | "balanced" | "down";
          label: string;
          days: number;
          mean_market_forward_return: number;
          mean_top20_return: number;
          mean_top20_active_return: number;
          positive_top20_active_ratio: number;
        }>;
        style_attribution: Record<"size" | "liquidity", {
          top20_mean_market_percentile: number;
          buckets: Array<{ code: string; label: string; mean_top20_share: number; mean_active_contribution: number }>;
        }>;
        bottom_industry_contributors: Array<{ industry: string; mean_top20_share: number; mean_active_contribution: number }>;
      }>;
      portfolio_transmission: {
        net_active_return: number;
        gross_active_static_proxy: number;
        transaction_cost_share: number;
        cost_gap_share_static_proxy: number | null;
        internal_benchmark_beta: number | null;
        average_cash_weight: number;
        unexecuted_order_ratio: number;
        average_top_industry_weight: number;
        effective_industry_count: number;
        target_size: number;
        holding_trade_days: number;
        rebalance_trade_days: number;
      };
      loss_drivers: Array<{
        code: string;
        label: string;
        status: "primary" | "secondary" | "watch" | "not_dominant";
        evidence: string;
      }>;
      rule_evaluations: {
        middle_monotonic_top_failed: boolean;
        all_deciles_unstable: boolean;
        cross_period_ranking_instability: boolean;
        deciles_strictly_monotonic: boolean;
        model_signal_valid_portfolio_negative: boolean;
        rank21_30_dilutes_top20: boolean;
      };
    };
  };
  v14_horizon_comparison: null | {
    id: string;
    status: "running" | "succeeded" | "failed";
    comparison_version: string;
    rule_code: "PORT-HORIZON-R1";
    only_changed_variable: "rebalance_trade_days_10_to_20";
    assessment: "promising" | "mixed" | "rejected" | "invalid" | null;
    evidence_fingerprint: string | null;
    error_message: string | null;
    summary: {
      model_version: string;
      evaluation_start: string;
      evaluation_end: string;
      evaluation_role: "historical_replay_not_sealed";
      assessment: "promising" | "mixed" | "rejected" | "invalid";
      decision: string;
      evidence: {
        baseline: {
          active_return: string;
          maximum_drawdown: string;
          turnover: string;
          transaction_cost_cny: string;
          rebalance_trade_days: number;
        };
        candidate: {
          active_return: string;
          maximum_drawdown: string;
          turnover: string;
          transaction_cost_cny: string;
          rebalance_trade_days: number;
        };
        delta: {
          active_return: string;
          maximum_drawdown: string;
          turnover_reduction_ratio: string;
          transaction_cost_reduction_ratio: string;
          realized_internal_beta: string;
        };
        schedule_audit: {
          baseline_rebalance_count: number;
          candidate_rebalance_count: number;
          candidate_dates_are_every_other_baseline_date: boolean;
          shared_date_raw_rankings_identical: boolean;
          shared_date_top30_identical: boolean;
        };
        windows: Array<{
          sequence_number: number;
          evaluation_start: string;
          evaluation_end: string;
          observation_days: number;
          baseline_active_return: string;
          candidate_active_return: string;
          active_return_delta: string;
          maximum_drawdown_delta: string;
        }>;
        positive_active_delta_windows: number;
        required_positive_windows: number;
        median_window_active_delta: string;
        integrity_ready: boolean;
        only_changed_variable_verified: boolean;
      };
    };
  };
  boundary: string;
};

type ModelV14ForwardTrial = {
  plan: {
    id: string;
    lifecycle: "scheduled" | "active" | "awaiting_evaluation";
    model_version: string;
    artifact_checksum: string;
    planned_start_date: string;
    required_window_count: number;
    window_schedule: Array<{
      sequence_number: number;
      resolved_start: string | null;
      resolved_end: string | null;
      status: string;
    }>;
    evidence_fingerprint: string;
  };
  shadow: {
    strategy_code: string;
    member_count: number;
    proves_model_performance: true;
  };
  micro_pilot: {
    strategy_code: string;
    member_count: number;
    proves_model_performance: false;
    budget: {
      reference_total_limit_cny: string | null;
      reference_single_limit_cny: string | null;
      maximum_simultaneous_holdings: number;
    };
  };
  boundary: string;
};

type ModelMondayFreeze = {
  acceptance: {
    id: string;
    policy_version: string;
    passed_count: number;
    failed_count: number;
    insufficient_count: number;
    decision: "accepted_for_manual_observation" | "rejected_consensus_only";
    disposition: string;
    evidence_fingerprint: string;
    criteria: ModelFridayAction["gate"]["criteria"];
  };
  freeze: {
    id: string;
    observation_date: string;
    observation_mode: "v15_manual_observation" | "three_model_consensus_only";
    model_versions: Record<string, unknown>;
    data_cutoffs: Record<string, string | null>;
    risk_budget: Record<string, string | number | boolean>;
    readiness: {
      ready_for_manual_pilot: boolean;
      passed_count: number;
      total_count: number;
      blocking_items: Array<{ code: string; name: string; evidence: string }>;
      remaining_actions: string[];
    };
    candidate_count: number;
    evidence_fingerprint: string;
    intraday_model_changes_allowed: false;
    automatic_execution_allowed: false;
  };
  items: Array<{
    observation_rank: number;
    ts_code: string;
    name: string;
    industry: string | null;
    selection_reason: string;
    opposing_evidence: string[];
    risk_items: string[];
    data_cutoff: Record<string, string | null>;
    model_evidence: Record<string, string | number | null>;
  }>;
  boundary: string;
};

type DurableJobState = {
  status: "queued" | "running" | "succeeded" | "failed" | "partial";
  error_message: string | null;
};

const profileLabels: Record<Horizon, { code: string; label: string; description: string }> = {
  short: { code: "SHORT", label: "短期", description: "5日持有 · 5日调仓 · 量价确认" },
  medium: { code: "MEDIUM", label: "中期", description: "20日持有 · 10日调仓 · 多因子轮动" },
  long: { code: "LONG", label: "长期", description: "60日持有 · 20日调仓 · 质量与估值" },
};

const blockerLabels: Record<string, string> = {
  authoritative_input_gate_not_passed: "权威输入门禁未通过",
  generic_daily_execution_engine_not_run: "通用日频撮合尚未试跑",
  medium_profile_not_run: "中期策略尚未试跑",
  fundamental_shareholder_composite_not_frozen: "财务与股东复合信号尚未冻结",
};

const proposalMetricLabels: Record<string, string> = {
  point_in_time_violations: "历史时点违规",
  accounting_identity_breaks: "会计恒等式破坏",
  minimum_state_sample_days: "每类状态样本",
  invested_day_ratio: "在场交易日比例",
  positive_active_windows: "跑赢窗口",
  validation_positive_windows: "验证期跑赢",
  test_positive_windows: "测试期跑赢",
  worst_active_return: "最差主动收益",
  average_two_way_turnover_per_rebalance: "单次双边换手",
  median_window_cost_share_of_initial: "窗口成本占比中位数",
  median_active_return_delta_vs_baseline: "主动收益劣化",
  maximum_drawdown_deterioration_per_window: "最大回撤劣化",
  eligible_outside_top40_carryovers: "可卖越界持仓滞留",
  blocked_exit_reason_missing: "受阻退出原因缺失",
  future_shadow_trade_days: "自动模型替换观察",
};

function integer(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : new Intl.NumberFormat("zh-CN").format(value);
}

function cny(value: string | null | undefined) {
  return value === null || value === undefined
    ? "—"
    : `¥${Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function shortFingerprint(value: string) {
  return `${value.slice(0, 10)}…${value.slice(-8)}`;
}

function researchModelLabel(algorithmCode: string) {
  if (algorithmCode === "lightgbm_lambdarank_5d") return "LightGBM LambdaRank · 5日";
  if (algorithmCode === "lightgbm_lambdarank") return "LightGBM LambdaRank · 20日主模型";
  if (algorithmCode === "lightgbm_lambdarank_60d") return "LightGBM LambdaRank · 60日";
  if (algorithmCode === "xgboost_ranker") return "XGBoost Ranker · 20日辅助";
  return algorithmCode;
}

function earlyStopDiagnosisLabel(code: string | undefined) {
  if (code === "early_peak_then_degradation") return "极早见顶，后续加树退化";
  if (code === "early_validation_plateau") return "极早进入验证平台";
  if (code === "ordinary_early_stopping") return "正常早停";
  if (code === "iteration_budget_reached") return "触及预注册树数上限";
  return "等待新制品诊断";
}

function attributionFindingLabel(code: string) {
  const labels: Record<string, string> = {
    selection_or_exposure_gap: "选股或暴露传导缺口",
    cost_dominant_gap: "交易成本主导缺口",
    market_participation_gap: "上涨参与度不足",
    industry_concentration: "行业集中偏高",
    low_industry_diversification: "行业分散不足",
    cash_drag: "现金拖累",
    material_cost_drag: "成本拖累显著",
    no_single_dominant_gap: "未发现单一主导缺口",
  };
  return labels[code] ?? code;
}

function percent(value: string | number | boolean | undefined) {
  if (typeof value === "boolean" || value === undefined) return "—";
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `${(numeric * 100).toFixed(2)}%` : "—";
}

function observedValue(value: string | number | boolean | null) {
  if (value === null) return "—";
  if (typeof value === "boolean") return value ? "是" : "否";
  const numeric = Number(value);
  if (Number.isFinite(numeric) && Math.abs(numeric) <= 1 && String(value).includes(".")) return `${(numeric * 100).toFixed(2)}%`;
  return String(value);
}

function acceptanceText(item: ResearchProposal["acceptance_criteria"][number]) {
  const operator = { eq: "=", gte: "≥", lte: "≤" }[item.operator];
  const ratioMetrics = new Set([
    "invested_day_ratio",
    "worst_active_return",
    "average_two_way_turnover_per_rebalance",
    "median_window_cost_share_of_initial",
    "median_active_return_delta_vs_baseline",
    "maximum_drawdown_deterioration_per_window",
  ]);
  const value = ratioMetrics.has(item.metric)
    ? `${(Number(item.value) * 100).toFixed(Number(item.value) === 0.025 ? 1 : 0)}%`
    : String(item.value);
  const suffix = item.metric.includes("days") ? "日" : item.metric.includes("windows") ? "段" : "";
  return `${operator} ${value}${suffix}`;
}

export function BacktestCenterWorkspace() {
  const [state, setState] = useState<Readiness>();
  const [modelOperations, setModelOperations] = useState<ModelResearchOperations>();
  const [horizonStability, setHorizonStability] = useState<ModelHorizonStability | null>();
  const [fridayAction, setFridayAction] = useState<ModelFridayAction | null>();
  const [modelImprovement, setModelImprovement] = useState<ModelImprovementWorkbench>();
  const [mondayFreeze, setMondayFreeze] = useState<ModelMondayFreeze | null>();
  const [v14ForwardTrial, setV14ForwardTrial] = useState<ModelV14ForwardTrial | null>();
  const [tab, setTab] = useState<Tab>("overview");
  const [message, setMessage] = useState("正在核验回测输入与策略版本");
  const [busy, setBusy] = useState(false);
  const [operationBusy, setOperationBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const [response, operationResponse, stabilityResponse, fridayResponse, improvementResponse, mondayResponse, trialResponse] = await Promise.all([
        fetch("/api/v1/backtests/readiness", { cache: "no-store" }),
        fetch("/api/v1/backtests/model-research", { cache: "no-store" }),
        fetch("/api/v1/backtests/model-horizon-stability", { cache: "no-store" }),
        fetch("/api/v1/research/model-friday-action", { cache: "no-store" }),
        fetch("/api/v1/research/model-improvement-workbench", { cache: "no-store" }),
        fetch("/api/v1/research/model-monday-freeze", { cache: "no-store" }),
        fetch("/api/v1/research/model-v14-forward-trial", { cache: "no-store" }),
      ]);
      const body = (await response.json().catch(() => ({}))) as Readiness | { detail?: string };
      const operationBody = (await operationResponse.json().catch(() => ({}))) as ModelResearchOperations | { detail?: string };
      const stabilityBody = (await stabilityResponse.json().catch(() => null)) as ModelHorizonStability | { detail?: string } | null;
      const fridayBody = (await fridayResponse.json().catch(() => null)) as ModelFridayAction | { detail?: string } | null;
      const improvementBody = (await improvementResponse.json().catch(() => null)) as ModelImprovementWorkbench | { detail?: string } | null;
      const mondayBody = (await mondayResponse.json().catch(() => null)) as ModelMondayFreeze | { detail?: string } | null;
      const trialBody = (await trialResponse.json().catch(() => null)) as ModelV14ForwardTrial | { detail?: string } | null;
      if (!response.ok) throw new Error("detail" in body ? body.detail : "回测中心就绪度读取失败");
      if (!operationResponse.ok) throw new Error("detail" in operationBody ? operationBody.detail : "模型研究状态读取失败");
      if (!stabilityResponse.ok) throw new Error(stabilityBody && "detail" in stabilityBody ? stabilityBody.detail : "多周期稳定性读取失败");
      if (!fridayResponse.ok) throw new Error(fridayBody && "detail" in fridayBody ? fridayBody.detail : "周五收盘行动快照读取失败");
      if (!improvementResponse.ok) throw new Error(improvementBody && "detail" in improvementBody ? improvementBody.detail : "模型晋级工作台读取失败");
      if (!mondayResponse.ok) throw new Error(mondayBody && "detail" in mondayBody ? mondayBody.detail : "周一冻结方案读取失败");
      if (!trialResponse.ok) throw new Error(trialBody && "detail" in trialBody ? trialBody.detail : "V1.4前向试用计划读取失败");
      const next = body as Readiness;
      setState(next);
      setModelOperations(operationBody as ModelResearchOperations);
      setHorizonStability(stabilityBody && "status" in stabilityBody ? stabilityBody : null);
      setFridayAction(fridayBody && "freeze" in fridayBody ? fridayBody : null);
      setModelImprovement(improvementBody && "clocks" in improvementBody ? improvementBody : undefined);
      setMondayFreeze(mondayBody && "acceptance" in mondayBody ? mondayBody : null);
      setV14ForwardTrial(trialBody && "plan" in trialBody ? trialBody : null);
      const latestRule = next.evidence.latest_turnover_comparison?.summary.approved_rule_code;
      setMessage(latestRule === "TURN-R1B" ? "TURN-R1B证据已记录 · 研究继续开放，暂不替换基线" : next.evidence.latest_stability ? "固定窗口复核完成 · 研究继续开放" : next.evidence.latest_diagnostic ? "负收益诊断已冻结 · 可继续挑战模型" : next.generic_execution_enabled ? "短期撮合证据已通过 · 可研究、可回测" : next.input_ready ? "权威输入已通过 · 通用撮合待首轮验证" : "权威输入存在阻断");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "回测中心暂不可用");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    // The server response is the authoritative source for the initial cockpit state.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  useEffect(() => {
    if (![modelOperations?.latest_run?.status, modelOperations?.latest_inference?.status, modelImprovement?.experiment?.status].some((status) => status && ["queued", "running"].includes(status))) return;
    const timer = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(timer);
  }, [load, modelImprovement?.experiment?.status, modelOperations?.latest_run?.status, modelOperations?.latest_inference?.status]);

  const updateResearchMode = useCallback(async (triggerMode: "manual" | "automatic") => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/backtests/model-research/control", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ trigger_mode: triggerMode }),
      });
      const body = (await response.json().catch(() => ({}))) as ModelResearchOperations | { detail?: string };
      if (!response.ok) throw new Error("detail" in body ? body.detail : "研究运行模式保存失败");
      setModelOperations(body as ModelResearchOperations);
      setMessage(triggerMode === "automatic" ? "自动研究已开启 · 仅训练、回测和绩效评估" : "已切换为手动研究模式");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "研究运行模式保存失败");
    } finally {
      setOperationBusy(false);
    }
  }, []);

  const startResearch = useCallback(async () => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/backtests/model-research/runs", { method: "POST" });
      const body = (await response.json().catch(() => ({}))) as { run_id?: string; detail?: string };
      if (!response.ok) throw new Error(body.detail ?? "模型研究任务启动失败");
      setMessage("真实数据挑战模型已进入有界队列 · 最长15分钟");
      await load();
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "模型研究任务启动失败");
    } finally {
      setOperationBusy(false);
    }
  }, [load]);

  const reviewFrozenHorizons = useCallback(async () => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/backtests/model-horizon-stability", { method: "POST" });
      const body = (await response.json().catch(() => ({}))) as ModelHorizonStability | { detail?: string };
      if (!response.ok) throw new Error("detail" in body ? body.detail : "冻结窗口复核失败");
      setHorizonStability(body as ModelHorizonStability);
      setMessage("5日、20日、60日冻结制品已完成非重叠窗口复核 · 主排序未改变");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "冻结窗口复核失败");
    } finally {
      setOperationBusy(false);
    }
  }, []);

  const prepareFridayAction = useCallback(async () => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/research/model-friday-action/prepare", { method: "POST" });
      const body = (await response.json().catch(() => ({}))) as ModelFridayAction | { detail?: string };
      if (!response.ok) throw new Error("detail" in body ? body.detail : "周五收盘行动快照生成失败");
      setFridayAction(body as ModelFridayAction);
      setMessage("V1.4基线、九项门禁和三模型共识池已冻结 · 未触发重复训练");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "周五收盘行动快照生成失败");
    } finally {
      setOperationBusy(false);
    }
  }, []);

  const reviewFridayConsensus = useCallback(async () => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/research/model-friday-action/ai-review", { method: "POST" });
      const body = (await response.json().catch(() => ({}))) as ModelFridayAiReviewQueued | { detail?: string };
      if (!response.ok) throw new Error("detail" in body ? body.detail : "周一观察池AI复核失败");
      const queued = body as ModelFridayAiReviewQueued;
      setMessage("AI复核已进入耐久队列 · 正在核验19只冻结研究证据");
      for (let attempt = 0; attempt < 40; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 3000));
        const jobResponse = await authFetch(`/api/v1/data/sync/jobs/${queued.job_id}`, { cache: "no-store" });
        const job = (await jobResponse.json().catch(() => ({}))) as DurableJobState | { detail?: string };
        if (!jobResponse.ok) throw new Error("detail" in job ? job.detail : "AI复核任务状态读取失败");
        const durable = job as DurableJobState;
        if (durable.status === "failed" || durable.status === "partial") throw new Error(durable.error_message ?? "周一观察池AI复核失败");
        if (durable.status === "succeeded") {
          await load();
          setMessage("三模型共识池AI二次复核已完成 · 只形成周一人工观察清单");
          return;
        }
      }
      throw new Error("AI复核仍在后台运行，请稍后刷新模型晋级页签查看结果");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "周一观察池AI复核失败");
    } finally {
      setOperationBusy(false);
    }
  }, [load]);

  const runV15LabelExperiment = useCallback(async () => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/research/model-improvement-workbench/prepare", { method: "POST" });
      const body = (await response.json().catch(() => ({}))) as ModelImprovementWorkbench | { detail?: string };
      if (!response.ok) throw new Error("detail" in body ? body.detail : "V1.5单变量实验提交失败");
      setModelImprovement(body as ModelImprovementWorkbench);
      setMessage("V1.5顶部细分标签实验已排队 · 特征、P3参数、日期切分和组合规则保持冻结");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "V1.5单变量实验提交失败");
    } finally {
      setOperationBusy(false);
    }
  }, []);

  const finalizeMondayFreeze = useCallback(async () => {
    setOperationBusy(true);
    try {
      const response = await authFetch("/api/v1/research/model-monday-freeze/finalize", { method: "POST" });
      const body = (await response.json().catch(() => ({}))) as ModelMondayFreeze | { detail?: string };
      if (!response.ok) throw new Error("detail" in body ? body.detail : "周一验收与冻结失败");
      setMondayFreeze(body as ModelMondayFreeze);
      setMessage("六项固定验收已落档 · 周一观察池、模型版本与风险预算已冻结 · 盘中禁止改模型");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "周一验收与冻结失败");
    } finally {
      setOperationBusy(false);
    }
  }, []);

  const evidence = state?.evidence;
  const reference = evidence?.latest_reference_account;
  const baseline = evidence?.latest_baseline;
  const medium = evidence?.latest_medium;
  const fairComparison = evidence?.latest_model_comparison;
  const portfolioAttribution = fairComparison?.portfolio_attribution?.diagnostic;
  const mediumTurnover = evidence?.latest_medium_turnover_comparison?.summary;
  const portBetaComparison = evidence?.latest_port_beta_comparison?.summary;
  const portBetaDiagnostic = evidence?.latest_port_beta_exposure_diagnostic;
  const portBetaAttribution = evidence?.latest_port_beta_factor_attribution;
  const lightgbmAblation = evidence?.latest_lightgbm_ablation;
  const portBetaSoftAdjustment = evidence?.latest_port_beta_soft_adjustment?.summary;
  const modelStability = evidence?.latest_model_stability?.summary;
  const diagnostic = evidence?.latest_diagnostic?.diagnostic;
  const stability = evidence?.latest_stability?.summary;
  const proposals = evidence?.research_proposals ?? [];
  const proposalGovernance = {
    approved: proposals.filter((item) => item.lifecycle_status === "approved").length,
    pending: proposals.filter((item) => item.lifecycle_status === "draft_review").length,
    retired: proposals.filter((item) => item.lifecycle_status === "retired").length,
    rejected: proposals.filter((item) => item.lifecycle_status === "rejected").length,
    approvalRequired: proposals.filter((item) => item.governance.approval_required).length,
    automaticExecutionEnabled: proposals.filter((item) => item.governance.automatic_execution !== false).length,
    parameterTuningPerformed: proposals.filter((item) => item.governance.parameter_tuning_performed).length,
    modelUpgradePerformed: proposals.filter((item) => item.governance.model_upgrade_performed).length,
  };
  const turnoverComparison = evidence?.latest_turnover_comparison?.summary;
  const turnoverDiagnostic = evidence?.latest_turnover_diagnostic;
  const researchAssets = evidence?.research_asset_governance;

  return (
    <AppShell active="回测中心">
      <main className="backtest-center-workspace institutional-workspace">
        <ResearchPageHeader
          showModelEvidence
          code={`BACKTEST CENTER · ${state?.engine_version ?? "P2 CONTRACT"}`}
          title="回测中心"
          description="把历史时点选股、可交易性门禁、模拟订单、逐日净值和绩效证据组织为可复核的研究闭环"
          status={message}
          detail={evidence?.daily_bar_end ? `权威日线截至 ${evidence.daily_bar_end}` : "等待权威数据"}
          action={<button className="header-inline-refresh" type="button" onClick={() => void load()} disabled={busy}>{busy ? "核验中" : "刷新证据"}</button>}
        />

        <nav className="backtest-center-tabs workspace-local-nav" aria-label="回测中心功能">
          <button type="button" className={tab === "overview" ? "is-active" : ""} onClick={() => setTab("overview")}>回测总览</button>
          <button type="button" className={tab === "promotion" ? "is-active" : ""} onClick={() => setTab("promotion")}>模型晋级</button>
          <button type="button" className={tab === "assets" ? "is-active" : ""} onClick={() => setTab("assets")}>研究资产台账</button>
          <button type="button" className={tab === "profiles" ? "is-active" : ""} onClick={() => setTab("profiles")}>三周期策略</button>
          <button type="button" className={tab === "tradeability" ? "is-active" : ""} onClick={() => setTab("tradeability")}>可交易性门禁</button>
        </nav>

        <ResearchDecisionBar
          ariaLabel="回测中心决策摘要"
          code="BACKTEST DECISION PATH"
          title="同口径撮合、成本与模型复核"
          description="历史测试成熟截止与最新评分日分开管理；任何模型比较必须使用相同日期、门禁、成本和账户规则。"
          steps={["输入校验", "历史撮合", "成本绩效", "模型复核"]}
          items={[
            {
              label: "当前工作区",
              value: tab === "overview" ? "回测总览" : tab === "promotion" ? "模型晋级" : tab === "assets" ? "研究资产台账" : tab === "profiles" ? "三周期策略" : "可交易性门禁",
              detail: state?.engine_version ?? "等待引擎契约",
              tone: "accent",
            },
            {
              label: "权威数据截止",
              value: evidence?.daily_bar_end ?? "—",
              detail: evidence?.daily_bar_start ? `覆盖 ${evidence.daily_bar_start} 起` : "等待日线证据",
              tone: evidence?.daily_bar_end ? "ready" : "blocked",
            },
            {
              label: "回测链路",
              value: state?.input_ready ? "输入已就绪" : "输入被阻断",
              detail: `${integer(evidence?.generic_backtest_run_count)}次受控运行`,
              tone: state?.input_ready ? "ready" : "blocked",
            },
            {
              label: "主模型研究",
              value: modelOperations?.latest_run?.status === "succeeded" ? "证据已生成" : modelOperations?.latest_run?.status === "running" ? "运行中" : modelOperations?.latest_run?.status === "failed" ? "运行失败" : "等待运行",
              detail: modelOperations?.latest_run?.data_cutoff ? `测试截止 ${modelOperations.latest_run.data_cutoff}` : "LightGBM主排序",
              tone: modelOperations?.latest_run?.status === "succeeded" ? "ready" : modelOperations?.latest_run?.status === "failed" ? "blocked" : "watch",
            },
            {
              label: "交易执行",
              value: "全面禁止自动买卖",
              detail: "回测只生成研究证据",
              tone: "manual",
            },
          ]}
        />

        {tab === "promotion" ? <section className="model-promotion-workbench">
          <header>
            <div><span>MODEL PROMOTION · CONTROLLED IMPROVEMENT</span><h2>V1.4冻结基线与V1.5单变量候选</h2></div>
            <div className="model-promotion-actions">
              <button type="button" onClick={() => void prepareFridayAction()} disabled={operationBusy || Boolean(fridayAction)}>{fridayAction ? "今日证据已冻结" : operationBusy ? "冻结中" : "冻结今日证据"}</button>
              <button type="button" onClick={() => void reviewFridayConsensus()} disabled={operationBusy || !fridayAction || fridayAction.ai_review?.status === "succeeded"}>{fridayAction?.ai_review?.status === "succeeded" ? "AI复核已完成" : operationBusy ? "复核中" : "执行AI二次复核"}</button>
              <button type="button" onClick={() => void runV15LabelExperiment()} disabled={operationBusy || Boolean(modelImprovement?.experiment)}>{modelImprovement?.experiment?.status === "succeeded" ? "V1.5证据已生成" : modelImprovement?.experiment?.status === "running" ? `V1.5运行 ${modelImprovement.experiment.progress_percent}%` : modelImprovement?.experiment ? "V1.5已排队" : "运行V1.5单变量实验"}</button>
              <button type="button" onClick={() => void finalizeMondayFreeze()} disabled={operationBusy || Boolean(mondayFreeze)}>{mondayFreeze ? "周一方案已冻结" : operationBusy ? "验收中" : "验收并冻结周一方案"}</button>
            </div>
          </header>
          {fridayAction ? <>
            <div className="model-promotion-kpis">
              <article><span>冻结模型</span><strong>{fridayAction.freeze.model_version}</strong><em>制品 {shortFingerprint(fridayAction.freeze.artifact_checksum)}</em></article>
              <article><span>当前晋级门禁</span><strong>{modelImprovement?.current_gate.passed_count ?? fridayAction.gate.passed_count}过 / {modelImprovement?.current_gate.failed_count ?? fridayAction.gate.failed_count}败 / {modelImprovement?.current_gate.insufficient_count ?? fridayAction.gate.insufficient_count}不足</strong><em>冻结快照原值 {fridayAction.gate.passed_count}/{fridayAction.gate.failed_count}/{fridayAction.gate.insufficient_count} 保留审计</em></article>
              <article><span>严格Top30共识</span><strong>{fridayAction.pool.strict_eligible_count}/{fridayAction.pool.strict_overlap_count}只可用</strong><em>不足8只时不伪造名单</em></article>
              <article><span>扩展共识池</span><strong>{fridayAction.pool.candidate_count} → {fridayAction.ai_review?.retained_count ?? fridayAction.pool.target_count}只</strong><em>8月17日信号可用</em></article>
              <article><span>收盘数据</span><strong>{fridayAction.pool.data_quality.status === "ready" ? "核心数据就绪" : "存在阻断"}</strong><em>日线 {String(fridayAction.pool.data_quality.daily_bar_valid ?? "—")} · 因子 {String(fridayAction.pool.data_quality.factor_rows ?? "—")}</em></article>
            </div>
            {modelImprovement ? <div className="model-improvement-grid">
              <section className="model-clock-panel">
                <header><span>INDEPENDENT DATA CLOCKS</span><h3>20日主模型 / 60日辅助模型分时钟</h3></header>
                <div>{Object.values(modelImprovement.clocks).map((clock) => <article key={clock.horizon_days}>
                  <span>{clock.role}</span><strong>样本成熟至 {clock.mature_factor_date ?? "—"}</strong><em>证据到达 {clock.evidence_available_date ?? "—"} · {integer(clock.mature_row_count)}行</em>
                </article>)}</div>
              </section>
              <section className="model-v15-panel" data-state={modelImprovement.experiment?.status ?? "planned"}>
                <header><span>ONE-VARIABLE V1.5</span><h3>只细化原Top20标签</h3></header>
                <div className="model-v15-levels">{(modelImprovement.experiment?.label_definition.levels ?? [
                  { level: 0, percentile: "0–20%" }, { level: 1, percentile: "20–40%" }, { level: 2, percentile: "40–60%" }, { level: 3, percentile: "60–80%" }, { level: 4, percentile: "80–90%" }, { level: 5, percentile: "90–95%" }, { level: 6, percentile: "95–100%" },
                ]).map((level) => <span key={level.level}>L{level.level}<b>{level.percentile}</b></span>)}</div>
                <strong>{modelImprovement.experiment ? modelImprovement.experiment.status === "succeeded" ? (modelImprovement.experiment.result_summary?.hypothesis_supported_on_validation ? "验证期支持进入前瞻观察" : "验证期未支持，不叠加调参") : `${modelImprovement.experiment.stage} · ${modelImprovement.experiment.progress_percent}%` : "等待运行唯一V1.5候选"}</strong>
                <p>{modelImprovement.experiment?.result_summary?.reason ?? "特征、P3参数、训练/验证/历史重放区间、成本与组合规则全部冻结。"}</p>
                {modelImprovement.experiment?.result_summary ? <div className="model-v15-metrics">{["mean_rank_ic", "mean_ndcg_at_20", "mean_top_bottom_spread", "mean_top20_return_after_cost_proxy"].map((key) => {
                  const item = modelImprovement.experiment?.result_summary?.validation[key];
                  return <span key={key}><em>{({ mean_rank_ic: "验证RankIC", mean_ndcg_at_20: "验证NDCG@20", mean_top_bottom_spread: "验证Top-Bottom", mean_top20_return_after_cost_proxy: "验证成本后Top20" } as Record<string, string>)[key]}</em><b>{item?.v14 === null || item?.v14 === undefined ? "—" : percent(item.v14)} → {item?.v15 === null || item?.v15 === undefined ? "—" : percent(item.v15)}</b></span>;
                })}</div> : null}
              </section>
            </div> : null}
            {mondayFreeze ? <section className="model-monday-freeze" data-state={mondayFreeze.acceptance.decision}>
              <header>
                <div><span>MONDAY ACCEPTANCE · IMMUTABLE FREEZE</span><h3>周一人工观察方案</h3></div>
                <strong>{mondayFreeze.acceptance.decision === "accepted_for_manual_observation" ? "V1.5仅进入人工观察" : "V1.5未通过 · 仅用三模型共识"}</strong>
              </header>
              <div className="model-monday-summary">
                <article><span>固定六项验收</span><b>{mondayFreeze.acceptance.passed_count}过 / {mondayFreeze.acceptance.failed_count}败 / {mondayFreeze.acceptance.insufficient_count}不足</b><em>{mondayFreeze.acceptance.policy_version}</em></article>
                <article><span>周一观察池</span><b>{mondayFreeze.freeze.candidate_count}只 · {mondayFreeze.freeze.observation_date}</b><em>盘中模型变更：禁止</em></article>
                <article><span>冻结风险预算</span><b>建议总仓 {percent(mondayFreeze.freeze.risk_budget.suggested_total_position_min_rate)}—{percent(mondayFreeze.freeze.risk_budget.suggested_total_position_max_rate)}</b><em>硬上限 {percent(mondayFreeze.freeze.risk_budget.hard_total_position_limit_rate)} · 单券 {percent(mondayFreeze.freeze.risk_budget.single_position_limit_rate)}</em></article>
                <article><span>盘前剩余门禁</span><b>{mondayFreeze.freeze.readiness.blocking_items.length}项人工确认</b><em>{mondayFreeze.freeze.readiness.blocking_items.map((item) => item.name).join(" · ")}</em></article>
              </div>
              <div className="model-monday-criteria">
                {mondayFreeze.acceptance.criteria.map((criterion) => <article key={criterion.key} data-state={criterion.status}>
                  <span>{criterion.label}</span><strong>{criterion.status === "passed" ? "通过" : criterion.status === "failed" ? "失败" : "证据不足"}</strong>
                  <b>{String(criterion.observed ?? "—")}</b><em>{criterion.threshold}</em><p>{criterion.detail}</p>
                </article>)}
              </div>
              <div className="model-monday-items">
                {mondayFreeze.items.map((item) => <article key={item.ts_code}>
                  <header><b>{String(item.observation_rank).padStart(2, "0")}</b><div><strong>{item.name}</strong><span>{item.ts_code} · {item.industry ?? "行业待补"}</span></div></header>
                  <p><em>入选</em>{item.selection_reason}</p>
                  <p><em>反对</em>{item.opposing_evidence.join("；") || "无额外反对证据"}</p>
                  <p><em>风险</em>{item.risk_items.join("；") || "无额外风险项"}</p>
                  <footer>数据截止 {item.data_cutoff.authority_close_date ?? "—"} · LGBM #{String(item.model_evidence.lightgbm_rank ?? "—")} · XGB #{String(item.model_evidence.xgboost_rank ?? "—")}</footer>
                </article>)}
              </div>
              <footer><span>{mondayFreeze.acceptance.disposition}</span><strong>冻结指纹 {shortFingerprint(mondayFreeze.freeze.evidence_fingerprint)}</strong></footer>
            </section> : null}
            <div className="model-promotion-gates">
              <header><div><span>NINE-CRITERIA GAP · DIRECT VIEW</span><h3>当前九项晋级工作台</h3></div><p>{modelImprovement?.current_gate.next_action ?? fridayAction.gate.next_action}</p></header>
              <div>{(modelImprovement?.current_gate.criteria ?? fridayAction.gate.criteria).map((criterion) => <article key={criterion.key} data-state={criterion.status}>
                <span>{criterion.label}</span><strong>{criterion.status === "passed" ? "通过" : criterion.status === "failed" ? "失败" : "证据不足"}</strong>
                <b>{observedValue(criterion.observed)}</b><em>门槛 {criterion.threshold}</em><p>{criterion.detail}</p>
              </article>)}</div>
            </div>
            {modelImprovement?.v14_review_plan ? <div className="model-review-diagnostic-grid">
              <section className="model-forward-plan">
                <header><span>ARTIFACT-BOUND FORWARD PLAN</span><h3>V1.4三个非重叠窗口</h3></header>
                <p>绑定 {shortFingerprint(modelImprovement.v14_review_plan.artifact_checksum)} · 从 {modelImprovement.v14_review_plan.signal_available_date} 起，每窗20个交易日</p>
                <div>{modelImprovement.v14_review_plan.windows.map((window) => <article key={window.sequence_number} data-state={window.status}>
                  <b>W{window.sequence_number}</b><span>第{window.observation_positions[0]}–{window.observation_positions[1]}个交易日</span><em>{window.resolved_start ?? "待交易日历"} → {window.resolved_end ?? `已解析${window.resolved_trade_days}日`}</em>
                </article>)}</div>
              </section>
              {modelImprovement.top30_disagreement ? <section className="model-disagreement-panel">
                <header><span>TOP30 DISAGREEMENT</span><h3>LightGBM / XGBoost暴露分歧</h3></header>
                <p>共同 {modelImprovement.top30_disagreement.summary.strict_overlap_count} · LightGBM独有 {modelImprovement.top30_disagreement.summary.lightgbm_only_count} · XGBoost独有 {modelImprovement.top30_disagreement.summary.xgboost_only_count}</p>
                <div>{(["lightgbm_only", "xgboost_only"] as const).map((bucket) => {
                  const item = modelImprovement.top30_disagreement?.summary.buckets[bucket];
                  return <article key={bucket}><strong>{bucket === "lightgbm_only" ? "LightGBM独有" : "XGBoost独有"}</strong><span>规模 {item?.mean_size_log_mv?.toFixed(2) ?? "—"}</span><span>流动性 {item?.mean_liquidity_20?.toFixed(4) ?? "—"}</span><span>Beta {item?.mean_beta_60?.toFixed(2) ?? "—"} · 覆盖 {percent(item?.beta_coverage)}</span><em>{item?.top_industries.map((entry) => `${entry.industry_code} ${entry.count}`).join(" · ") || "行业待补"}</em></article>;
                })}</div>
                <footer>{modelImprovement.top30_disagreement.summary.interpretation_boundary}</footer>
              </section> : null}
            </div> : null}
            {modelImprovement?.v14_attribution ? (() => {
              const attribution = modelImprovement.v14_attribution.diagnostic;
              const periodEntries = (["validation", "historical_replay"] as const).map((key) => [key, attribution.periods[key]] as const);
              return <section className="model-v14-attribution" data-state={attribution.conclusion_code}>
                <header>
                  <div><span>V1.4 ECONOMIC ATTRIBUTION · INFERENCE ONLY</span><h3>十分位、Top20与组合传导归因</h3></div>
                  <strong>{attribution.conclusion}</strong>
                </header>
                <div className="model-v14-attribution-kpis">
                  <article><span>十分位严格单调</span><b>{attribution.rule_evaluations.deciles_strictly_monotonic ? "是" : "否"}</b><em>两个时期均只有5/9组相邻分层顺序正确</em></article>
                  <article><span>验证Top20超额</span><b>{percent(attribution.periods.validation.mean_top20_active_return)}</b><em>正超额日 {percent(attribution.periods.validation.positive_top20_active_ratio)}</em></article>
                  <article><span>重放Top20超额</span><b>{percent(attribution.periods.historical_replay.mean_top20_active_return)}</b><em>已观察诊断，不作新测试</em></article>
                  <article data-state="blocked"><span>同成本组合超额</span><b>{percent(attribution.portfolio_transmission.net_active_return)}</b><em>静态加回成本仍 {percent(attribution.portfolio_transmission.gross_active_static_proxy)}</em></article>
                  <article><span>成本解释代理</span><b>{percent(attribution.portfolio_transmission.transaction_cost_share)}</b><em>约占净主动缺口 {percent(attribution.portfolio_transmission.cost_gap_share_static_proxy ?? undefined)}</em></article>
                  <article><span>组合周期契约</span><b>Top{attribution.portfolio_transmission.target_size} · {attribution.portfolio_transmission.rebalance_trade_days}日调仓</b><em>{attribution.portfolio_transmission.holding_trade_days}日持有 · 下一步只核验周期对齐</em></article>
                </div>
                <div className="model-v14-period-grid">
                  {periodEntries.map(([key, period]) => {
                    const maxMagnitude = Math.max(...period.deciles.map((item) => Math.abs(item.mean_forward_return)), 0.0001);
                    return <section className="model-v14-period" key={key}>
                      <header><div><span>{key === "validation" ? "VALIDATION" : "HISTORICAL REPLAY"}</span><h4>{key === "validation" ? "验证期" : "历史重放"} · {period.trade_days}日</h4></div><b>{period.pattern_code === "directional_but_non_monotonic" ? "方向有效 · 内部不单调" : period.pattern_code === "ranking_effective" ? "分层有效" : period.pattern_code === "top_tail_failure" ? "顶部失效" : "整体不稳定"}</b></header>
                      <div className="model-decile-chart" aria-label={`${key === "validation" ? "验证期" : "历史重放"}十分位收益`}>
                        {period.deciles.map((item) => <article key={item.code} data-state={item.mean_forward_return >= 0 ? "positive" : "negative"}>
                          <em>{percent(item.mean_forward_return)}</em><div><i style={{ height: `${Math.max(4, Math.abs(item.mean_forward_return) / maxMagnitude * 100)}%` }} /></div><b>{item.code}</b>
                        </article>)}
                      </div>
                      <div className="model-v14-period-metrics">
                        <span><em>相邻单调</em><b>{percent(period.decile_monotonic_pair_ratio)}</b></span>
                        <span><em>秩序相关</em><b>{period.decile_rank_return_correlation.toFixed(3)}</b></span>
                        <span><em>D1 − D10</em><b>{percent(period.d1_minus_d10)}</b></span>
                        <span><em>Top20 − D1其余</em><b>{percent(period.top20_minus_d1_remainder)}</b></span>
                        <span><em>第21—30名超额</em><b>{percent(period.mean_rank21_30_active_return)}</b></span>
                        <span><em>Top20相对21—30</em><b>{percent(period.top20_minus_rank21_30)}</b></span>
                      </div>
                      <div className="model-v14-regimes">
                        {period.market_regimes.map((regime) => <article key={regime.code} data-state={regime.code}>
                          <span>{regime.label} · {regime.days}日</span><b>Top20超额 {percent(regime.mean_top20_active_return)}</b><em>胜率 {percent(regime.positive_top20_active_ratio)}</em>
                        </article>)}
                      </div>
                      <div className="model-v14-style">
                        <article><span>规模暴露</span><b>市场分位 {percent(period.style_attribution.size.top20_mean_market_percentile)}</b><em>{period.style_attribution.size.buckets.map((bucket) => `${bucket.label}${percent(bucket.mean_top20_share)}`).join(" · ")}</em></article>
                        <article><span>流动性暴露</span><b>市场分位 {percent(period.style_attribution.liquidity.top20_mean_market_percentile)}</b><em>{period.style_attribution.liquidity.buckets.map((bucket) => `${bucket.label}${percent(bucket.mean_top20_share)}`).join(" · ")}</em></article>
                      </div>
                    </section>;
                  })}
                </div>
                <div className="model-v14-driver-grid">
                  <section><header><span>LOSS DRIVERS</span><h4>亏损来源分级</h4></header><div>{attribution.loss_drivers.map((driver) => <article key={driver.code} data-state={driver.status}><span>{driver.label}</span><b>{driver.status === "primary" ? "主缺口" : driver.status === "secondary" ? "次要拖累" : driver.status === "watch" ? "观察" : "非主因"}</b><em>{driver.evidence}</em></article>)}</div></section>
                  <section><header><span>NEGATIVE INDUSTRY CONTRIBUTION</span><h4>重放期Top20负贡献行业</h4></header><div>{attribution.periods.historical_replay.bottom_industry_contributors.map((item) => <article key={item.industry}><span>{item.industry}</span><b>{percent(item.mean_active_contribution)}</b><em>平均占Top20 {percent(item.mean_top20_share)}</em></article>)}</div></section>
                </div>
                <footer><span>{attribution.next_action}</span><strong>证据 {shortFingerprint(modelImprovement.v14_attribution.evidence_fingerprint)} · 未训练、未改模型、未改组合</strong></footer>
              </section>;
            })() : null}
            {modelImprovement?.v14_horizon_comparison?.status === "succeeded" ? (() => {
              const comparison = modelImprovement.v14_horizon_comparison;
              const summary = comparison.summary;
              const evidence = summary.evidence;
              const assessmentLabel = comparison.assessment === "promising" ? "历史候选通过" : comparison.assessment === "mixed" ? "局部改善" : comparison.assessment === "rejected" ? "候选拒绝" : "证据无效";
              return <section className="model-horizon-comparison" data-state={comparison.assessment ?? "invalid"}>
                <header>
                  <div><span>PORT-HORIZON-R1 · SINGLE VARIABLE</span><h3>V1.4组合周期对齐验收</h3></div>
                  <strong>{assessmentLabel}</strong>
                </header>
                <div className="model-horizon-contract">
                  <article><span>唯一变量</span><b>10日调仓 → 20日调仓</b><em>V1.4 · Top30 · 持有20日 · 成本与可交易域不变</em></article>
                  <article><span>完整性</span><b>{evidence.integrity_ready && evidence.only_changed_variable_verified ? "契约通过" : "证据阻断"}</b><em>共享日模型分数、排名与Top30完全一致</em></article>
                  <article><span>历史窗口</span><b>{summary.evaluation_start} → {summary.evaluation_end}</b><em>已观察重放，不是新封存测试</em></article>
                </div>
                <div className="model-horizon-scoreboard">
                  <article><span>成本后主动收益</span><div><em>10日</em><b>{percent(evidence.baseline.active_return)}</b></div><div data-state="candidate"><em>20日</em><b>{percent(evidence.candidate.active_return)}</b></div><strong>改善 {percent(evidence.delta.active_return)}</strong></article>
                  <article><span>组合换手</span><div><em>10日</em><b>{Number(evidence.baseline.turnover).toFixed(2)}×</b></div><div data-state="candidate"><em>20日</em><b>{Number(evidence.candidate.turnover).toFixed(2)}×</b></div><strong>下降 {percent(evidence.delta.turnover_reduction_ratio)}</strong></article>
                  <article><span>交易成本</span><div><em>10日</em><b>¥{Number(evidence.baseline.transaction_cost_cny).toLocaleString("zh-CN")}</b></div><div data-state="candidate"><em>20日</em><b>¥{Number(evidence.candidate.transaction_cost_cny).toLocaleString("zh-CN")}</b></div><strong>下降 {percent(evidence.delta.transaction_cost_reduction_ratio)}</strong></article>
                  <article><span>最大回撤</span><div><em>10日</em><b>{percent(evidence.baseline.maximum_drawdown)}</b></div><div data-state="candidate"><em>20日</em><b>{percent(evidence.candidate.maximum_drawdown)}</b></div><strong>改善 {percent(evidence.delta.maximum_drawdown)}</strong></article>
                </div>
                <div className="model-horizon-windows">
                  {evidence.windows.map((window) => <article key={window.sequence_number} data-state={Number(window.active_return_delta) > 0 ? "passed" : "failed"}>
                    <span>W{window.sequence_number} · {window.observation_days}日</span>
                    <b>{window.evaluation_start} → {window.evaluation_end}</b>
                    <div><em>基线 {percent(window.baseline_active_return)}</em><em>候选 {percent(window.candidate_active_return)}</em><strong>改善 {percent(window.active_return_delta)}</strong></div>
                  </article>)}
                  <article className="model-horizon-audit"><span>调仓日审计</span><b>{evidence.schedule_audit.baseline_rebalance_count}次 → {evidence.schedule_audit.candidate_rebalance_count}次</b><em>跨窗口 {evidence.positive_active_delta_windows}/{evidence.required_positive_windows} 改善 · 中位改善 {percent(evidence.median_window_active_delta)}</em></article>
                </div>
                <footer><span>{summary.decision}</span><strong>证据 {comparison.evidence_fingerprint ? shortFingerprint(comparison.evidence_fingerprint) : "—"} · 未训练 · 未调参 · 不授权交易</strong></footer>
              </section>;
            })() : null}
            {v14ForwardTrial ? <section className="model-v14-forward-trial" data-state={v14ForwardTrial.plan.lifecycle}>
              <header>
                <div><span>V1.4 FORWARD TRIAL · DUAL IDENTITY</span><h3>Top30科学影子与人工微型试用已分轨</h3></div>
                <strong>{v14ForwardTrial.plan.lifecycle === "scheduled" ? `${v14ForwardTrial.plan.planned_start_date} 启动` : v14ForwardTrial.plan.lifecycle === "active" ? "前向观察中" : "等待评价"}</strong>
              </header>
              <div className="model-v14-forward-trial-kpis">
                <article><span>科学主口径</span><b>{v14ForwardTrial.shadow.strategy_code}</b><em>{v14ForwardTrial.shadow.member_count}只 · 20日调仓 · 3个不重叠窗口</em></article>
                <article><span>人工试用口径</span><b>{v14ForwardTrial.micro_pilot.strategy_code}</b><em>{v14ForwardTrial.micro_pilot.member_count}只观察 · 同时最多{v14ForwardTrial.micro_pilot.budget.maximum_simultaneous_holdings}只</em></article>
                <article><span>试用资金硬上限</span><b>{cny(v14ForwardTrial.micro_pilot.budget.reference_total_limit_cny)}</b><em>总资金5% · 单券{cny(v14ForwardTrial.micro_pilot.budget.reference_single_limit_cny)}（1%）</em></article>
              </div>
              <div className="model-v14-forward-trial-windows">
                {v14ForwardTrial.plan.window_schedule.map((window) => <article key={window.sequence_number}>
                  <span>W{window.sequence_number}</span><b>{window.resolved_start ?? "待日历"} → {window.resolved_end ?? "待日历"}</b><em>{window.status}</em>
                </article>)}
              </div>
              <footer><span>{v14ForwardTrial.boundary}</span><strong>制品 {shortFingerprint(v14ForwardTrial.plan.artifact_checksum)} · 计划 {shortFingerprint(v14ForwardTrial.plan.evidence_fingerprint)}</strong></footer>
            </section> : null}
            <div className="model-consensus-pool">
              <header><div><span>THREE-MODEL CONSENSUS</span><h3>周一初始观察池</h3></div><p>严格Top30交集如实保留；当前采用双模型Top100＋线性正向＋权威可交易的显式扩展口径。</p></header>
              <div className="model-consensus-table">
                <div><span>共识</span><span>证券</span><span>LightGBM</span><span>XGBoost</span><span>线性方向</span><span>AI复核</span></div>
                {fridayAction.items.map((item) => {
                  const review = fridayAction.ai_review?.items.find((candidate) => candidate.ts_code === item.ts_code);
                  return <article key={item.ts_code}>
                    <b>{String(item.consensus_rank).padStart(2, "0")}</b>
                    <span><strong>{item.name}</strong><em>{item.ts_code} · {item.industry ?? "行业待补"}</em></span>
                    <span><strong>#{item.lightgbm_rank}</strong><em>{Number(item.lightgbm_percentile).toFixed(2)}%</em></span>
                    <span><strong>#{item.xgboost_rank}</strong><em>{Number(item.xgboost_percentile).toFixed(2)}%</em></span>
                    <span><strong>{item.linear_score > 0 ? "正向" : "反对"}</strong><em>#{item.linear_rank}</em></span>
                    <span data-state={review?.decision ?? "pending"}><strong>{review ? review.decision === "retain" ? `保留 #${review.review_rank}` : review.decision === "watch" ? "观察" : review.decision === "drop" ? "剔除" : "证据不足" : "等待复核"}</strong><em>{review?.confidence ?? "—"}</em></span>
                  </article>;
                })}
              </div>
              <footer><span>冻结 {shortFingerprint(fridayAction.freeze.evidence_fingerprint)} · 门禁 {shortFingerprint(fridayAction.gate.evidence_fingerprint)} · 共识池 {shortFingerprint(fridayAction.pool.evidence_fingerprint)}</span><strong>仅人工研究 · 不生成交易指令</strong></footer>
            </div>
          </> : <div className="model-promotion-empty"><strong>尚未冻结8月14日收盘行动证据</strong><span>先核验权威收盘数据，再一次性形成V1.4基线、九项门禁和三模型共识池。</span></div>}
        </section> : null}

        {tab === "tradeability" ? <TradeabilityWorkspace embedded /> : null}

        {tab === "assets" ? <section className="research-asset-workspace">
          <header>
            <div><span>RESEARCH ASSET REGISTRY</span><h2>研究资产生命周期与生产隔离</h2></div>
            <p>失败不删除、混合不重跑、历史不进入生产热路径</p>
          </header>
          <div className="research-asset-kpis">
            <article><span>资产总数</span><strong>{integer(researchAssets?.summary.total_assets)}</strong><em>引用现有权威批次，不复制明细</em></article>
            <article><span>待人工复核</span><strong>{integer(researchAssets?.summary.pending_review_count)}</strong><em>仅提示，不阻断后续研究</em></article>
            <article><span>已冻结调度</span><strong>{integer(researchAssets?.summary.frozen_count)}</strong><em>混合、拒绝、替代、过期与归档</em></article>
            <article><span>生产发布指针</span><strong>{integer(researchAssets?.summary.production_pointer_count)}</strong><em>生产不按“最新批次”自动切换</em></article>
            <article><span>血缘关系</span><strong>{integer(researchAssets?.summary.lineage_edge_count)}</strong><em>可追溯来源、诊断与派生研究</em></article>
          </div>
          <div className="research-asset-triage">
            <header><div><span>PERSONAL RESEARCH TRIAGE</span><h3>待复核资产按类型分组</h3></div><b>{integer(researchAssets?.triage.manual_review_queue_count)} 项仅待人工判断</b></header>
            <div>
              {(researchAssets?.triage.review_queue_by_type ?? []).map((group) => <article key={group.asset_type}><strong>{group.asset_type}</strong><span>待复核 {group.pending_review_count}</span><em>观察 {group.observing_count} · 冻结 {group.frozen_count} · 共 {group.total_count}</em></article>)}
            </div>
            <footer>{researchAssets?.triage.personal_research_boundary ?? "只分组提示，不自动改变研究结论。"}</footer>
          </div>
          <div className="research-asset-release">
            <header><div><span>PRODUCTION POINTER</span><h3>唯一生产发布口径</h3></div><b>自动晋级关闭 · 自动交易关闭</b></header>
            {(researchAssets?.production_releases ?? []).map((release) => <article key={release.release_slot}>
              <div><span>{release.release_slot}</span><strong>{release.asset_name}</strong></div>
              <p><b>{release.release_version}</b><em>生效 {release.effective_from.slice(0, 10)}</em></p>
              <strong>已发布</strong>
            </article>)}
          </div>
          <div className="research-asset-list">
            <header><span>研究资产</span><span>生命周期</span><span>结论与复核条件</span><span>数据与血缘</span></header>
            {(researchAssets?.assets ?? []).map((asset) => <article key={asset.id}>
              <div><strong>{asset.asset_name}</strong><em>{asset.asset_type} · {asset.asset_version}</em></div>
              <div><b data-state={asset.lifecycle_status}>{asset.lifecycle_status === "pending_review" ? "待复核" : asset.lifecycle_status === "observing" ? "观察中" : asset.lifecycle_status === "mixed" ? "证据混合" : asset.lifecycle_status === "rejected" ? "已拒绝" : asset.lifecycle_status === "released" ? "已发布" : asset.lifecycle_status === "superseded" ? "已替代" : asset.lifecycle_status === "stale" ? "已过期" : asset.lifecycle_status === "archived" ? "已归档" : "草稿"}</b><em>{asset.automatic_schedule_allowed ? "允许有界自动研究" : "自动调度冻结"}</em></div>
              <div><strong>{asset.conclusion_summary}</strong><em>{asset.production_impact ? "影响生产" : "不影响生产"} · 仅在新证据或人工复核后重启</em></div>
              <div><strong>{asset.data_cutoff ?? "未绑定截止日"}</strong><em>{asset.parent_count}个来源 / {asset.child_count}个下游 · {asset.evidence_fingerprint ? shortFingerprint(asset.evidence_fingerprint) : "无指纹"}</em></div>
            </article>)}
          </div>
          <footer>当前只完成热路径隔离与生命周期治理；未迁移、未删除任何历史证据，冷归档将在容量门槛触发后另行实施。</footer>
        </section> : null}

        {tab === "overview" ? <>
          <section className={`backtest-boundary is-${state?.status ?? "blocked"}`}>
            <strong>{state?.input_ready ? "研究与回测链路已开放" : "核心输入证据被阻断"}</strong>
            <span>{state?.result_boundary ?? "所有结果必须由权威数据和可审计订单生成。"}</span>
          </section>

          <section className="backtest-release-zone">
            <header>
              <div><span>SEPARATED RELEASE PLANES</span><h2>分层放行状态</h2></div>
              <p>研究失败不再阻断后续实验；自动执行仍单独关闭</p>
            </header>
            <div className="backtest-release-grid">
              {(state?.release_planes ?? []).map((plane) => <article key={plane.code} data-state={plane.status}>
                <span>{plane.label}</span>
                <strong>{plane.status === "ready" ? "已开放" : plane.status === "degraded" ? "降级可用" : plane.status === "not_authorized" ? "未授权" : "阻断"}</strong>
                <em>{plane.detail}</em>
              </article>)}
            </div>
            <div className="backtest-model-track-grid">
              {(state?.model_research_tracks ?? []).map((track) => <article key={track.algorithm_code}>
                <header><span>{track.decision_role === "primary" ? "PRIMARY" : "AUXILIARY"}</span><b>{track.selection_ranking_enabled ? "主排序模型" : "辅助证据"}</b></header>
                <strong>{track.algorithm_name}</strong>
                <p>{track.training_allowed && track.backtest_allowed ? "治理允许训练与回测，不等待60日生产观察" : "当前训练或回测受限"}</p>
                <em className={track.runtime_available ? "is-ready" : "is-pending"}>{track.runtime_detail}</em>
                <footer>{track.automatic_execution_allowed ? "允许自动执行" : "自动执行关闭"}</footer>
              </article>)}
            </div>
          </section>

          <section className="backtest-ml-operations">
            <header>
              <div><span>GOVERNED MODEL RESEARCH</span><h2>主辅模型运行与绩效考核</h2></div>
              <p>自动仅代表研究自动化；买入、卖出、调仓和下单永久不进入自动链路</p>
            </header>
            <div className="backtest-ml-control-row">
              <div className="backtest-ml-mode" role="group" aria-label="模型研究运行模式">
                <button type="button" className={modelOperations?.control.trigger_mode === "manual" ? "is-active" : ""} onClick={() => void updateResearchMode("manual")} disabled={operationBusy}>手动研究</button>
                <button type="button" className={modelOperations?.control.trigger_mode === "automatic" ? "is-active" : ""} onClick={() => void updateResearchMode("automatic")} disabled={operationBusy}>自动研究</button>
              </div>
              <div className="backtest-ml-schedule">
                <strong>{modelOperations?.control.trigger_mode === "automatic" ? (modelOperations.control.schedule_frequency === "monthly" ? "每月首个周六 09:30 训练候选版本" : "每周六 09:30 训练候选版本") : "仅在人工点击后运行"}</strong>
                <span>最多 {integer(modelOperations?.control.max_rows)} 行 · {modelOperations?.control.max_trade_days ?? 1400}交易日 · 硬超时 {Math.round((modelOperations?.control.hard_timeout_seconds ?? 3600) / 60)}分钟</span>
              </div>
              <button className="backtest-ml-run" type="button" onClick={() => void startResearch()} title={modelOperations?.repeat_run_block_reason ?? "仅在出现新的成熟数据截止日后训练新研究候选"} disabled={operationBusy || !modelOperations?.new_research_available || ["queued", "running"].includes(modelOperations?.latest_run?.status ?? "")}>{operationBusy ? "提交中" : modelOperations?.new_research_available ? "训练新研究候选" : "同截止日已冻结"}</button>
              <button className="backtest-ml-run is-secondary" type="button" onClick={() => void reviewFrozenHorizons()} disabled={operationBusy || !modelOperations?.latest_run || modelOperations.latest_run.status !== "succeeded"}>复核冻结窗口</button>
              <div className="backtest-ml-trade-lock"><span>交易执行</span><strong>全面禁止自动买卖</strong><em>只输出研究证据，由人决定、由人操作</em></div>
            </div>

            {modelOperations?.latest_run ? <div className="backtest-ml-latest">
              <header>
                <div><span>{modelOperations.latest_run.trigger_mode === "automatic" ? "AUTO RESEARCH" : "MANUAL RESEARCH"}</span><strong>数据截至 {modelOperations.latest_run.data_cutoff}</strong></div>
                <b data-state={modelOperations.latest_run.status}>{modelOperations.latest_run.status === "queued" ? "等待工作进程" : modelOperations.latest_run.status === "running" ? `运行中 ${modelOperations.latest_run.progress_percent}%` : modelOperations.latest_run.status === "succeeded" ? "证据已生成" : "运行失败"}</b>
              </header>
              <i><b style={{ width: `${modelOperations.latest_run.progress_percent}%` }} /></i>
              <div>
                <span>阶段 {modelOperations.latest_run.stage}</span>
                <span>样本 {integer(modelOperations.latest_run.sample_row_count)} 行</span>
                <span>训练 / 验证 / 测试 {integer(modelOperations.latest_run.train_row_count)} / {integer(modelOperations.latest_run.validation_row_count)} / {integer(modelOperations.latest_run.test_row_count)}</span>
                <span>{modelOperations.latest_run.purge_trade_days}日隔离带 × 2</span>
              </div>
              {modelOperations.latest_run.error_message ? <p>{modelOperations.latest_run.error_message}</p> : null}
            </div> : <p className="backtest-empty">尚未运行真实数据挑战模型。运行时不会改写线性基线，也不会生成交易指令。</p>}

            <div className="backtest-ml-inference" data-state={modelOperations?.latest_inference?.status ?? "pending"}>
              <header>
                <div><span>LATEST DAILY INFERENCE</span><h3>最新因子日主辅模型评分</h3></div>
                <b>{modelOperations?.latest_inference?.status === "succeeded" ? "评分已形成" : modelOperations?.latest_inference?.status === "running" ? `推理中 ${modelOperations.latest_inference.progress_percent}%` : modelOperations?.latest_inference?.status === "queued" ? "等待工作进程" : modelOperations?.latest_inference?.status === "failed" ? "推理失败" : "等待首轮推理"}</b>
              </header>
              <div className="backtest-ml-clock-grid">
                <div><span>20日主模型时钟</span><strong>{modelOperations?.horizon_clocks?.primary_20d?.mature_factor_date ?? "—"}</strong><em>证据到达 {modelOperations?.horizon_clocks?.primary_20d?.evidence_available_date ?? "—"}</em></div>
                <div><span>60日辅助时钟</span><strong>{modelOperations?.horizon_clocks?.auxiliary_60d?.mature_factor_date ?? "—"}</strong><em>证据到达 {modelOperations?.horizon_clocks?.auxiliary_60d?.evidence_available_date ?? "—"}</em></div>
                <div><span>最新因子评分日</span><strong>{modelOperations?.latest_inference?.factor_trade_date ?? "—"}</strong><em>不等待未来收益即可推理</em></div>
                <div><span>信号可用日</span><strong>{modelOperations?.latest_inference?.signal_available_date ?? "—"}</strong><em>用于下一交易日人工研判</em></div>
                <div><span>评分覆盖</span><strong>{modelOperations?.latest_inference ? `${integer(modelOperations.latest_inference.security_count)}只 / ${integer(modelOperations.latest_inference.score_row_count)}行` : "—"}</strong><em>{modelOperations?.latest_inference ? `${Number(modelOperations.latest_inference.coverage_ratio).toFixed(1)}% · ${modelOperations.latest_inference.algorithm_count}个模型` : "等待可重载模型制品"}</em></div>
              </div>
              {modelOperations?.latest_score_summaries?.length ? <div className="backtest-ml-inference-models">{modelOperations.latest_score_summaries.map((item) => <span key={item.algorithm_code}><b>{researchModelLabel(item.algorithm_code)}</b>{item.security_count}只 · {item.model_version}</span>)}</div> : null}
              <p>测试成熟日与最新评分日是两只时钟：前者检验过去是否有效，后者保证每天使用最新可用数据；二者混用会产生未来数据泄露。</p>
              {modelOperations?.latest_inference?.error_message ? <em className="backtest-ml-inference-error">{modelOperations.latest_inference.error_message}</em> : null}
            </div>

            {modelOperations?.latest_results?.length ? <div className="backtest-ml-results">
              {modelOperations.latest_results.map((result) => <article key={result.algorithm_code} data-verdict={result.verdict ?? "failed"}>
                <header><div><span>{result.algorithm_code === "lightgbm_lambdarank" ? "PRIMARY · 20D" : "AUXILIARY RESEARCH"}</span><h3>{researchModelLabel(result.algorithm_code)}</h3></div><b>{result.status === "failed" ? "训练失败" : result.verdict === "promising" ? "值得继续" : result.verdict === "mixed" ? "混合证据" : "较弱证据"}</b></header>
                {result.status === "succeeded" ? <>
                  <div className="backtest-ml-scorecard">
                    <div><span>预测质量</span><strong>{result.performance_scorecard.prediction_quality ?? 0}</strong></div>
                    <div><span>跨期稳定</span><strong>{result.performance_scorecard.cross_period_stability ?? 0}</strong></div>
                    <div><span>收益代理</span><strong>{result.performance_scorecard.portfolio_return_proxy ?? 0}</strong></div>
                    <div><span>可交易性</span><strong>{result.performance_scorecard.tradability_proxy ?? 0}</strong></div>
                    <div className="is-composite"><span>综合</span><strong>{result.performance_scorecard.composite_score ?? 0}</strong></div>
                  </div>
                  <div className="backtest-ml-metrics">
                    <p><span>验证 RankIC</span><b>{percent(result.metrics.validation?.mean_rank_ic)}</b><span>测试 RankIC</span><b>{percent(result.metrics.test?.mean_rank_ic)}</b></p>
                    <p><span>验证成本后代理</span><b>{percent(result.metrics.validation?.mean_top20_return_after_cost_proxy)}</b><span>测试成本后代理</span><b>{percent(result.metrics.test?.mean_top20_return_after_cost_proxy)}</b></p>
                    <p><span>验证集 Early Stopping</span><b>{result.metrics.training ? `${result.metrics.training.best_tree_count}/${result.metrics.training.maximum_iterations} 棵` : "旧制品未记录"}</b><span>验证 NDCG@20</span><b>{result.metrics.training ? Number(result.metrics.training.best_validation_score).toFixed(4) : "—"}</b></p>
                    <p><span>早停轨迹诊断</span><b>{earlyStopDiagnosisLabel(result.metrics.training?.early_stop_diagnosis?.diagnosis_code)}</b><span>自动调参</span><b>禁止</b></p>
                    <p><span>预测周期</span><b>{result.metrics.horizon_days ? `${result.metrics.horizon_days}日` : "20日"}</b><span>有限选参</span><b>{result.metrics.parameter_search ? `${result.metrics.parameter_search.selected_trial_code} / ${result.metrics.parameter_search.trial_budget}组` : "固定参数"}</b></p>
                  </div>
                  <footer>{result.algorithm_code === "lightgbm_lambdarank" ? "20日主模型负责候选池排序" : "辅助周期仅提供交叉核验"} · 验证集选参 / 测试集封存 · 不授权交易 · 指纹 {result.artifact_checksum ? shortFingerprint(result.artifact_checksum) : "—"}</footer>
                </> : <p>{result.error_message ?? "未生成模型证据"}</p>}
              </article>)}
            </div> : null}
            {horizonStability?.status === "succeeded" ? <section className="backtest-fair-comparison backtest-horizon-stability">
              <header>
                <div><span>FROZEN 5D / 20D / 60D · NON-OVERLAP</span><h3>多周期LightGBM稳定性复核</h3></div>
                <b>{horizonStability.window_count}个窗口 · {horizonStability.summary.assessment === "cross_horizon_stable" ? "跨周期稳定" : horizonStability.summary.assessment === "horizon_divergence" ? "周期存在分歧" : "混合但可观察"}</b>
              </header>
              <div className="backtest-fair-grid">
                {(horizonStability.summary.horizons ?? []).map((item) => <article key={item.algorithm_code}>
                  <span>{item.horizon_days}日冻结模型 · {item.assessment === "stable_positive" ? "多数窗口同向" : item.assessment === "weak" ? "弱证据" : "混合证据"}</span>
                  <strong className={item.median_rank_ic >= 0 ? "is-positive" : "is-negative"}>{percent(item.median_rank_ic)}</strong>
                  <dl>
                    <div><dt>RankIC为正</dt><dd>{item.positive_rank_ic_windows}/{item.window_count}</dd></div>
                    <div><dt>成本代理为正</dt><dd>{item.positive_cost_proxy_windows}/{item.window_count}</dd></div>
                    <div><dt>最差RankIC</dt><dd>{percent(item.worst_rank_ic)}</dd></div>
                    <div><dt>NDCG@20中位</dt><dd>{item.median_ndcg_at_20.toFixed(4)}</dd></div>
                  </dl>
                  <em>固定参数 · 测试集未参与选参</em>
                </article>)}
              </div>
              <footer>{horizonStability.summary.boundary} · 指纹 {horizonStability.evidence_fingerprint ? shortFingerprint(horizonStability.evidence_fingerprint) : "—"}</footer>
            </section> : null}
            {fairComparison ? <section className="backtest-fair-comparison">
              <header>
                <div><span>SAME DATE · SAME GATE · SAME COST</span><h3>中期20日三模型公平回测</h3></div>
                <b>{fairComparison.evaluation_start} → {fairComparison.evaluation_end}</b>
              </header>
              <div className="backtest-fair-grid">
                {fairComparison.items.map((item) => {
                  const label = item.signal_source === "linear_factor" ? "线性基线" : item.signal_source === "lightgbm_lambdarank" ? "LightGBM" : "XGBoost";
                  return <article key={item.signal_source}>
                    <span>{label}</span>
                    <strong className={Number(item.total_return) >= 0 ? "is-positive" : "is-negative"}>{percent(item.total_return)}</strong>
                    <dl>
                      <div><dt>相对基准</dt><dd>{percent(item.active_return)}</dd></div>
                      <div><dt>最大回撤</dt><dd>{percent(item.maximum_drawdown)}</dd></div>
                      <div><dt>累计换手</dt><dd>{Number(item.turnover).toFixed(2)}×</dd></div>
                      <div><dt>交易成本</dt><dd>¥{Number(item.transaction_cost_cny).toLocaleString("zh-CN")}</dd></div>
                    </dl>
                    <em>{item.point_in_time_violation_count + item.accounting_identity_break_count === 0 ? "历史时点与会计证据完整" : "完整性异常"}</em>
                  </article>;
                })}
              </div>
              <footer>只替换评分来源；不自动替换Champion，不授权调仓或买卖。</footer>
            </section> : null}
            {portfolioAttribution ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>RANKING → PORTFOLIO · IMMUTABLE EVIDENCE</span><h3>排序到组合的传导归因</h3></div>
                <b>同一183日窗口 · 不改模型与排名</b>
              </header>
              <div className="backtest-fair-grid">
                {portfolioAttribution.items.map((item) => {
                  const modelLabel = item.signal_source === "linear_factor" ? "线性基线" : item.signal_source === "lightgbm_lambdarank" ? "LightGBM主模型" : "XGBoost辅助";
                  const upState = item.market_beta.market_state_evidence.find((state) => state.state === "market_up");
                  const industry = item.portfolio_construction.industry_concentration;
                  return <article key={item.signal_source}>
                    <span>{modelLabel} · 证据分类</span>
                    <strong className={Number(item.return_transmission.active_return) >= 0 ? "is-positive" : "is-negative"}>{percent(item.return_transmission.active_return)}</strong>
                    <dl>
                      <div><dt>市场Beta</dt><dd>{item.market_beta.beta === null ? "—" : Number(item.market_beta.beta).toFixed(2)}</dd></div>
                      <div><dt>上涨日平均主动</dt><dd>{percent(upState?.mean_active_return)}</dd></div>
                      <div><dt>平均现金</dt><dd>{percent(item.portfolio_construction.average_cash_weight)}</dd></div>
                      <div><dt>平均第一行业</dt><dd>{percent(industry.average_top_industry_weight)}</dd></div>
                      <div><dt>行业有效数</dt><dd>{Number(industry.effective_industry_count).toFixed(1)}</dd></div>
                      <div><dt>成本/初始资金</dt><dd>{percent(item.turnover_and_cost.cost_share_of_initial_capital)}</dd></div>
                    </dl>
                    <em>{item.evidence_findings.map(attributionFindingLabel).join(" · ")}</em>
                  </article>;
                })}
              </div>
              <footer>{portfolioAttribution.next_research_step}</footer>
            </section> : null}
            {mediumTurnover ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>PORT-TURN-M1 · FROZEN LIGHTGBM</span><h3>中期Top30/Top60换手缓冲对照</h3></div>
                <b>{mediumTurnover.assessment === "promising" ? "达到预注册门槛" : mediumTurnover.assessment === "mixed" ? "证据混合" : mediumTurnover.assessment === "rejected" ? "历史门禁拒绝" : "证据无效"}</b>
              </header>
              <div className="backtest-fair-grid">
                <article>
                  <span>原始 LightGBM Top30</span>
                  <strong className={Number(mediumTurnover.evidence.baseline.active_return) >= 0 ? "is-positive" : "is-negative"}>{percent(mediumTurnover.evidence.baseline.active_return)}</strong>
                  <dl>
                    <div><dt>总收益</dt><dd>{percent(mediumTurnover.evidence.baseline.total_return)}</dd></div>
                    <div><dt>最大回撤</dt><dd>{percent(mediumTurnover.evidence.baseline.maximum_drawdown)}</dd></div>
                    <div><dt>累计换手</dt><dd>{Number(mediumTurnover.evidence.baseline.turnover).toFixed(2)}×</dd></div>
                    <div><dt>交易成本</dt><dd>¥{Number(mediumTurnover.evidence.baseline.transaction_cost_cny).toLocaleString("zh-CN")}</dd></div>
                  </dl>
                  <em>冻结V1.4制品、原始分数与原始排名</em>
                </article>
                <article>
                  <span>Top30进入 · Top60保留 · 越界退出</span>
                  <strong className={Number(mediumTurnover.evidence.delta.active_return) >= 0 ? "is-positive" : "is-negative"}>{percent(mediumTurnover.evidence.delta.active_return)}</strong>
                  <dl>
                    <div><dt>候选主动收益</dt><dd>{percent(mediumTurnover.evidence.candidate.active_return)}</dd></div>
                    <div><dt>换手降幅</dt><dd>{percent(mediumTurnover.evidence.delta.turnover_reduction_ratio)}</dd></div>
                    <div><dt>成本降幅</dt><dd>{percent(mediumTurnover.evidence.delta.transaction_cost_reduction_ratio)}</dd></div>
                    <div><dt>回撤变化</dt><dd>{percent(mediumTurnover.evidence.delta.maximum_drawdown)}</dd></div>
                  </dl>
                  <em>{mediumTurnover.evidence.rebalance_audit.rebalance_count}次调仓 · 平均保留 {Number(mediumTurnover.evidence.rebalance_audit.average_buffered_retentions).toFixed(1)}只 · 排名未变</em>
                </article>
              </div>
              <footer>历史重放结论为拒绝：降低换手和成本未改善主动收益；不事后调整Top60参数，不改主模型，不授权自动交易。</footer>
            </section> : null}
            {portBetaComparison ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>PORT-BETA-R1 · SINGLE VARIABLE</span><h3>上涨参与约束对照</h3></div>
                <b>{portBetaComparison.assessment === "promising" ? "相对证据改善" : portBetaComparison.assessment === "mixed" ? "证据混合" : "证据无效"}</b>
              </header>
              <div className="backtest-fair-grid">
                <article>
                  <span>原始 LightGBM Top30</span>
                  <strong>{portBetaComparison.evidence.baseline.realized_internal_beta === null ? "—" : Number(portBetaComparison.evidence.baseline.realized_internal_beta).toFixed(2)}</strong>
                  <dl>
                    <div><dt>主动收益</dt><dd>{percent(portBetaComparison.evidence.baseline.active_return)}</dd></div>
                    <div><dt>最大回撤</dt><dd>{percent(portBetaComparison.evidence.baseline.maximum_drawdown)}</dd></div>
                    <div><dt>累计换手</dt><dd>{Number(portBetaComparison.evidence.baseline.turnover).toFixed(2)}×</dd></div>
                    <div><dt>交易成本</dt><dd>¥{Number(portBetaComparison.evidence.baseline.transaction_cost_cny).toLocaleString("zh-CN")}</dd></div>
                  </dl>
                  <em>冻结模型、原始分数与原始排名</em>
                </article>
                <article>
                  <span>Top60内最少Beta替换</span>
                  <strong>{portBetaComparison.evidence.candidate.realized_internal_beta === null ? "—" : Number(portBetaComparison.evidence.candidate.realized_internal_beta).toFixed(2)}</strong>
                  <dl>
                    <div><dt>主动收益变化</dt><dd>{percent(portBetaComparison.evidence.delta.active_return)}</dd></div>
                    <div><dt>回撤变化</dt><dd>{percent(portBetaComparison.evidence.delta.maximum_drawdown)}</dd></div>
                    <div><dt>平均替换</dt><dd>{Number(portBetaComparison.evidence.constraint_audit.average_replacements).toFixed(1)}只</dd></div>
                    <div><dt>约束覆盖</dt><dd>{portBetaComparison.evidence.constraint_audit.satisfied_count}/{portBetaComparison.evidence.constraint_audit.rebalance_count}</dd></div>
                  </dl>
                  <em>目标Beta 0.80 · 最低证据覆盖 {portBetaComparison.evidence.constraint_audit.minimum_evidence_security_count}只</em>
                </article>
              </div>
              <footer>只改变组合形成约束，不改LightGBM参数和原始排名；不要求收益为正，不授权自动交易。</footer>
            </section> : null}
            {portBetaDiagnostic ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>PORT-BETA · READ-ONLY DIAGNOSTIC</span><h3>上涨参与暴露分布诊断</h3></div>
                <b>{portBetaDiagnostic.signal_date_count} 个真实调仓日</b>
              </header>
              <div className="backtest-fair-grid">
                <article>
                  <span>Beta 0.80 容量可达次数</span>
                  <strong>{portBetaDiagnostic.diagnostic.aggregate.feasible_rebalances.top60}/{portBetaDiagnostic.signal_date_count}</strong>
                  <dl>
                    <div><dt>Top60</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.feasible_rebalances.top60}</dd></div>
                    <div><dt>Top120</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.feasible_rebalances.top120}</dd></div>
                    <div><dt>完整合格集</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.feasible_rebalances.full}</dd></div>
                    <div><dt>排名-Beta相关</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.mean_rank_beta_pearson === null ? "—" : Number(portBetaDiagnostic.diagnostic.aggregate.mean_rank_beta_pearson).toFixed(3)}</dd></div>
                  </dl>
                  <em>正相关表示高Beta证券更常出现在靠后名次</em>
                </article>
                <article>
                  <span>诊断结论</span>
                  <strong>{portBetaDiagnostic.diagnostic.aggregate.findings.includes("market_universe_capacity_gap") ? "市场容量不足" : portBetaDiagnostic.diagnostic.aggregate.findings.includes("top60_truncation_gap") ? "Top60存在截断" : portBetaDiagnostic.diagnostic.aggregate.findings.includes("model_ranking_beta_tilt") ? "排序存在Beta倾斜" : "无单一主导缺口"}</strong>
                  <dl>
                    <div><dt>市场容量</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.findings.includes("market_universe_capacity_gap") ? "存在缺口" : "非主因"}</dd></div>
                    <div><dt>Top60截断</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.findings.includes("top60_truncation_gap") ? "存在" : "未确认"}</dd></div>
                    <div><dt>Top120截断</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.findings.includes("top120_truncation_gap") ? "存在" : "未确认"}</dd></div>
                    <div><dt>模型排序倾斜</dt><dd>{portBetaDiagnostic.diagnostic.aggregate.findings.includes("model_ranking_beta_tilt") ? "存在" : "未确认"}</dd></div>
                  </dl>
                  <em>证据指纹 {shortFingerprint(portBetaDiagnostic.evidence_fingerprint)}</em>
                </article>
              </div>
              <footer>只读诊断：不改参数、分数、排名和组合成员；Top120与完整候选集仅用于解释失败原因，不授权扩池或自动交易。</footer>
            </section> : null}
            {portBetaAttribution ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>FROZEN LIGHTGBM · BETA ATTRIBUTION</span><h3>低Beta倾向因子归因</h3></div>
                <b>{portBetaAttribution.signal_date_count} 个真实调仓日</b>
              </header>
              <div className="backtest-fair-grid">
                <article>
                  <span>模型分数与Beta平均相关</span>
                  <strong>{portBetaAttribution.attribution.aggregate.mean_model_score_beta_pearson === null ? "—" : Number(portBetaAttribution.attribution.aggregate.mean_model_score_beta_pearson).toFixed(3)}</strong>
                  <dl>
                    {portBetaAttribution.attribution.aggregate.factors.slice(0, 3).map((factor) => <div key={factor.feature}>
                      <dt>{factor.label}</dt>
                      <dd>{factor.mean_shap_beta_pearson === null ? "—" : Number(factor.mean_shap_beta_pearson).toFixed(3)}</dd>
                    </div>)}
                  </dl>
                  <em>负值表示该模型贡献更偏向低Beta证券</em>
                </article>
                <article>
                  <span>持续传导线索</span>
                  <strong>{portBetaAttribution.attribution.aggregate.low_beta_drivers.length} 项</strong>
                  <dl>
                    {portBetaAttribution.attribution.aggregate.factors.map((factor) => <div key={factor.feature}>
                      <dt>{factor.label}</dt>
                      <dd>{factor.low_beta_date_count}/{portBetaAttribution.signal_date_count} · {factor.mean_importance_share === null ? "—" : percent(factor.mean_importance_share)}</dd>
                    </div>)}
                  </dl>
                  <em>次数为低Beta方向窗口；百分比为模型平均绝对贡献占比</em>
                </article>
              </div>
              <footer>SHAP与相关性仅用于解释冻结模型，不等于因果；本诊断不调参、不改分数、排名、候选池或组合，自动交易仍关闭。</footer>
            </section> : null}
            {lightgbmAblation ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>PREREGISTERED ABLATION · VALIDATION ONLY</span><h3>LightGBM单变量消融复核</h3></div>
                <b>{lightgbmAblation.summary.future_observation_candidates.length}/{lightgbmAblation.candidate_count} 通过验证门槛</b>
              </header>
              <div className="backtest-fair-grid">
                {lightgbmAblation.summary.items.map((item) => {
                  const featureLabel = item.removed_feature === "liquidity_20_neutralized" ? "移除20日流动性" : "移除对数总市值";
                  return <article key={item.candidate_code}>
                    <span>{item.candidate_code} · {featureLabel}</span>
                    <strong className={item.validation_gate_passed ? "is-positive" : "is-negative"}>{item.validation_gate_passed ? "可进入未来观察" : "验证拒绝"}</strong>
                    <dl>
                      <div><dt>验证RankIC变化</dt><dd>{Number(item.validation_deltas.mean_rank_ic) >= 0 ? "+" : ""}{Number(item.validation_deltas.mean_rank_ic).toFixed(4)}</dd></div>
                      <div><dt>验证NDCG变化</dt><dd>{Number(item.validation_deltas.mean_ndcg_at_20) >= 0 ? "+" : ""}{Number(item.validation_deltas.mean_ndcg_at_20).toFixed(4)}</dd></div>
                      <div><dt>成本后代理变化</dt><dd>{percent(item.validation_deltas.mean_top20_return_after_cost_proxy)}</dd></div>
                      <div><dt>Beta倾向变化</dt><dd>{item.beta_diagnostic.change_toward_higher_beta === null ? "—" : `${Number(item.beta_diagnostic.change_toward_higher_beta) >= 0 ? "+" : ""}${Number(item.beta_diagnostic.change_toward_higher_beta).toFixed(3)}`}</dd></div>
                    </dl>
                    <em>固定参数 · Early Stopping {item.best_tree_count}棵 · 测试与Beta诊断不参与选择</em>
                  </article>;
                })}
              </div>
              <footer>两个直接删因子候选均未获放行；现有LightGBM主模型、特征、分数和生产排名保持不变，自动交易继续关闭。</footer>
            </section> : null}
            {portBetaSoftAdjustment ? <section className="backtest-fair-comparison backtest-portfolio-attribution">
              <header>
                <div><span>PORT-BETA-SOFT-R1 · FIXED 90/10 BLEND</span><h3>温和Beta软校正公平对照</h3></div>
                <b>{portBetaSoftAdjustment.assessment === "promising" ? "达到预注册门槛" : portBetaSoftAdjustment.assessment === "mixed" ? "方向有效，幅度不足" : portBetaSoftAdjustment.assessment === "rejected" ? "未改善Beta" : "证据无效"}</b>
              </header>
              <div className="backtest-fair-grid">
                <article>
                  <span>冻结 LightGBM Top30</span>
                  <strong>{portBetaSoftAdjustment.evidence.baseline.realized_internal_beta === null ? "—" : Number(portBetaSoftAdjustment.evidence.baseline.realized_internal_beta).toFixed(3)}</strong>
                  <dl>
                    <div><dt>主动收益</dt><dd>{percent(portBetaSoftAdjustment.evidence.baseline.active_return)}</dd></div>
                    <div><dt>最大回撤</dt><dd>{percent(portBetaSoftAdjustment.evidence.baseline.maximum_drawdown)}</dd></div>
                    <div><dt>累计换手</dt><dd>{Number(portBetaSoftAdjustment.evidence.baseline.turnover).toFixed(2)}×</dd></div>
                    <div><dt>交易成本</dt><dd>¥{Number(portBetaSoftAdjustment.evidence.baseline.transaction_cost_cny).toLocaleString("zh-CN")}</dd></div>
                  </dl>
                  <em>原始模型参数、分数、排名和Top60范围均冻结</em>
                </article>
                <article>
                  <span>90%模型分位 + 10%历史Beta分位</span>
                  <strong>{portBetaSoftAdjustment.evidence.candidate.realized_internal_beta === null ? "—" : Number(portBetaSoftAdjustment.evidence.candidate.realized_internal_beta).toFixed(3)}</strong>
                  <dl>
                    <div><dt>实现Beta变化</dt><dd>{Number(portBetaSoftAdjustment.evidence.delta.realized_internal_beta) >= 0 ? "+" : ""}{Number(portBetaSoftAdjustment.evidence.delta.realized_internal_beta).toFixed(3)}</dd></div>
                    <div><dt>主动收益变化</dt><dd>{percent(portBetaSoftAdjustment.evidence.delta.active_return)}</dd></div>
                    <div><dt>回撤变化</dt><dd>{percent(portBetaSoftAdjustment.evidence.delta.maximum_drawdown)}</dd></div>
                    <div><dt>平均替换</dt><dd>{Number(portBetaSoftAdjustment.evidence.soft_adjustment_audit.average_replacements).toFixed(1)}只</dd></div>
                  </dl>
                  <em>12次调仓 · 最低证据覆盖 {portBetaSoftAdjustment.evidence.soft_adjustment_audit.minimum_evidence_security_count}只 · 未搜索权重</em>
                </article>
              </div>
              <footer>真实结果仅为 mixed：Beta方向改善但未达到 +0.05 预注册底线；不事后加大权重，不改主模型，不授权自动交易。</footer>
            </section> : null}
            {modelStability ? <section className="backtest-fair-comparison">
              <header>
                <div><span>FROZEN ARTIFACT · NON-OVERLAP</span><h3>挑战模型跨窗口稳定性复核</h3></div>
                <b>{evidence?.latest_model_stability?.window_count} 个正式窗口 · {evidence?.latest_model_stability?.assessment}</b>
              </header>
              <div className="backtest-fair-grid">
                {modelStability.model_summary.map((item) => {
                  const label = item.signal_source === "linear_factor" ? "线性基线" : item.signal_source === "lightgbm_lambdarank" ? "LightGBM" : "XGBoost";
                  return <article key={item.signal_source}>
                    <span>{label} · {item.assessment}</span>
                    <strong className={Number(item.median_active_return) >= 0 ? "is-positive" : "is-negative"}>{percent(item.median_active_return)}</strong>
                    <dl>
                      <div><dt>主动收益为正</dt><dd>{item.positive_active_windows}/{item.window_count}</dd></div>
                      <div><dt>优于线性基线</dt><dd>{item.windows_beating_linear}/{item.window_count}</dd></div>
                      <div><dt>最差主动收益</dt><dd>{percent(item.worst_active_return)}</dd></div>
                      <div><dt>中位换手</dt><dd>{Number(item.median_turnover).toFixed(2)}×</dd></div>
                    </dl>
                    <em>{modelStability.integrity_ready ? "历史时点与账务证据完整" : "完整性异常"}</em>
                  </article>;
                })}
              </div>
              <footer>训练截止 {modelStability.train_end}；样本仅有两个正式窗口，当前不替换 Champion，不授权自动交易。</footer>
            </section> : null}
            <footer className="backtest-ml-boundary">{modelOperations?.boundary ?? "自动研究与人工交易严格隔离。"}</footer>
          </section>

          <section className="backtest-evidence-metrics">
            <article><span>权威日线</span><strong>{integer(evidence?.daily_bar_rows)}</strong><em>{evidence?.daily_bar_start ?? "—"} → {evidence?.daily_bar_end ?? "—"}</em></article>
            <article><span>因子评分</span><strong>{integer(evidence?.score_rows)}</strong><em>{integer(evidence?.score_security_count)}只 · {integer(evidence?.score_trade_days)}日</em></article>
            <article><span>因子快照</span><strong>{integer(evidence?.factor_snapshot_rows)}</strong><em>{evidence?.score_lineage_consistent ? "运行元数据与实表一致" : "血缘数量不一致"}</em></article>
            <article><span>可交易性证据</span><strong>{integer(evidence?.tradeability?.snapshot_row_count)}</strong><em>{evidence?.tradeability ? `${evidence.tradeability.requested_start} → ${evidence.tradeability.requested_end}` : "无就绪运行"}</em></article>
            <article><span>通用回测运行</span><strong>{integer(evidence?.generic_backtest_run_count)}</strong><em>{baseline ? "最新短期证据可复核" : "未运行不展示收益"}</em></article>
          </section>

          {medium ? <section className="backtest-baseline-strip is-medium">
            <div><span>MEDIUM 20D</span><strong>{medium.evaluation_start} → {medium.evaluation_end}</strong><em>30只 · 10日调仓 · 人工研究</em></div>
            <div><span>区间收益</span><strong className={Number(medium.metrics.total_return) >= 0 ? "is-positive" : "is-negative"}>{percent(medium.metrics.total_return)}</strong><em>绩效不合格不影响工程放行</em></div>
            <div><span>最大回撤</span><strong>{percent(medium.metrics.maximum_drawdown)}</strong><em>逐日净值证据</em></div>
            <div><span>相对基准</span><strong>{percent(medium.metrics.active_return)}</strong><em>内部等权代理</em></div>
            <div><span>交易成本</span><strong>¥{Number(medium.metrics.transaction_cost_cny).toLocaleString("zh-CN")}</strong><em>{integer(medium.order_row_count)}笔订单</em></div>
            <div><span>会计断裂</span><strong>{integer(medium.accounting_identity_break_count)}</strong><em>{integer(medium.point_in_time_violation_count)}项时点违规</em></div>
          </section> : null}

          {baseline ? <section className="backtest-baseline-strip">
            <div><span>SHORT BASELINE</span><strong>{baseline.evaluation_start} → {baseline.evaluation_end}</strong><em>研究账户 · 非实盘股份</em></div>
            <div><span>区间收益</span><strong className={Number(baseline.metrics.total_return) >= 0 ? "is-positive" : "is-negative"}>{percent(baseline.metrics.total_return)}</strong><em>研究证据 · 非收益承诺</em></div>
            <div><span>最大回撤</span><strong>{percent(baseline.metrics.maximum_drawdown)}</strong><em>逐日净值证据</em></div>
            <div><span>相对基准</span><strong>{percent(baseline.metrics.active_return)}</strong><em>{baseline.benchmark_code}</em></div>
            <div><span>交易成本</span><strong>¥{Number(baseline.metrics.transaction_cost_cny).toLocaleString("zh-CN")}</strong><em>{integer(baseline.order_row_count)}笔订单</em></div>
            <div><span>会计断裂</span><strong>{integer(baseline.accounting_identity_break_count)}</strong><em>{integer(baseline.point_in_time_violation_count)}项时点违规</em></div>
          </section> : null}

          {diagnostic ? <section className="backtest-diagnostic-zone">
            <header>
              <div><span>LOSS DIAGNOSTIC · IMMUTABLE EVIDENCE</span><h2>短期基线负收益诊断</h2></div>
              <p>保留既有诊断，不改写历史结果；挑战模型研究可独立继续</p>
            </header>
            <div className="backtest-diagnostic-grid">
              <article className="backtest-diagnostic-verdict">
                <span>PERFORMANCE ASSESSMENT</span>
                <h3>基线绩效未达替换线</h3>
                <ul>{diagnostic.negative_evidence.map((item) => <li key={item}>{item}</li>)}</ul>
              </article>
              <article>
                <span>RETURN & COST</span>
                <h3>成本不是亏损主因</h3>
                <dl className="backtest-diagnostic-values">
                  <div><dt>净收益</dt><dd>{percent(diagnostic.return_and_cost.net_total_return)}</dd></div>
                  <div><dt>静态加回成本</dt><dd>{percent(diagnostic.return_and_cost.gross_return_static_proxy)}</dd></div>
                  <div><dt>成本/初始资金</dt><dd>{percent(diagnostic.return_and_cost.cost_share_of_initial_capital)}</dd></div>
                  <div><dt>每次平均换手</dt><dd>{percent(diagnostic.turnover.average_per_rebalance)}</dd></div>
                </dl>
                <em>静态加回不是精确毛收益；{diagnostic.turnover.rebalance_days}个调仓日、{diagnostic.turnover.order_rows}条订单。</em>
              </article>
              <article>
                <span>MARKET DIRECTION</span>
                <h3>市场方向适应性</h3>
                <div className="backtest-regime-list">{diagnostic.market_direction_diagnostic.map((item) => {
                  const label = item.state === "market_up" ? "上涨日" : item.state === "market_down" ? "下跌日" : "平衡日";
                  return <div key={item.state}><b>{label}</b><span>{item.days}日</span><strong>{percent(item.strategy_return)}</strong><em>基准 {percent(item.benchmark_return)}</em></div>;
                })}</div>
              </article>
              <article>
                <span>INDUSTRY CONCENTRATION</span>
                <h3>历史时点行业暴露</h3>
                <div className="backtest-industry-list">{diagnostic.industry_concentration.top_industries.slice(0, 5).map((item) => <div key={item.industry_name}><span>{item.industry_name}</span><i><b style={{ width: `${Math.min(100, Number(item.maximum_weight) * 100)}%` }} /></i><strong>{percent(item.maximum_weight)}</strong></div>)}</div>
                <em>行业覆盖 {percent(diagnostic.industry_concentration.coverage_ratio)} · 展示单日最高权重</em>
              </article>
              <article className="backtest-factor-diagnostic">
                <span>FACTOR SELECTION EXPOSURE</span>
                <h3>选股暴露，不等同收益贡献</h3>
                <div>{diagnostic.factor_selection_exposure.map((item) => <p key={item.factor_code} className={item.included ? "" : "is-excluded"}><b>{item.factor_name}</b><span>{item.selection_exposure_z === null ? "—" : `${Number(item.selection_exposure_z) >= 0 ? "+" : ""}${Number(item.selection_exposure_z).toFixed(2)}σ`}</span><em>{item.included ? `权重 ${Number(item.model_weight) >= 0 ? "+" : ""}${item.model_weight}` : "模型排除"}</em></p>)}</div>
              </article>
              <article className="backtest-diagnostic-boundary">
                <span>EVIDENCE BOUNDARY</span>
                <h3>暂不能声称的结论</h3>
                <ul><li>尚无严格个股批次盈亏归因</li><li>因子暴露不能解释为因子收益贡献</li><li>基准仍是内部全市场等权代理</li><li>诊断未执行调参、重训或模型升级</li></ul>
              </article>
            </div>
          </section> : null}

          {stability ? <section className="backtest-stability-zone">
            <header>
              <div><span>FIXED-PARAMETER STABILITY · 2020—2026</span><h2>非重叠窗口稳定性复核</h2></div>
              <p>训练截止 {stability.train_end} · 参数冻结 · 全区间覆盖</p>
            </header>
            <div className="backtest-stability-summary">
              <article><span>稳定性结论</span><strong>跨时期不稳定</strong><em>暂不替换基线</em></article>
              <article><span>跑赢窗口</span><strong>{stability.positive_active_windows} / {evidence?.latest_stability?.window_count}</strong><em>{percent(stability.positive_active_ratio)}</em></article>
              <article><span>中位区间收益</span><strong>{percent(stability.median_total_return)}</strong><em>固定参数</em></article>
              <article><span>中位主动收益</span><strong>{percent(stability.median_active_return)}</strong><em>内部等权代理</em></article>
              <article><span>平均窗口换手</span><strong>{Number(stability.average_turnover).toFixed(2)}×</strong><em>仍然偏高</em></article>
              <article><span>证据违规</span><strong>{stability.accounting_identity_breaks + stability.point_in_time_violations}</strong><em>会计 + 历史时点</em></article>
            </div>
            <div className="backtest-stability-periods">{stability.period_summary.map((item) => <article key={item.period}>
              <header><b>{item.period === "validation" ? "VALIDATION · 验证期" : "TEST · 测试期"}</b><strong>{item.positive_active_windows}/{item.windows} 跑赢</strong></header>
              <div><span>主动收益中位数</span><strong>{percent(item.median_active_return)}</strong></div>
              <div><span>最差 / 最好</span><em>{percent(item.worst_active_return)} / {percent(item.best_active_return)}</em></div>
            </article>)}</div>
            <div className="backtest-stability-windows">{stability.windows.map((item) => <article key={item.sequence_number} className={Number(item.active_return) >= 0 ? "is-positive" : "is-negative"}>
              <header><span>{String(item.sequence_number).padStart(2, "0")}</span><em>{item.period === "validation" ? "验证" : "测试"}</em></header>
              <strong>{percent(item.active_return)}</strong>
              <span>{item.evaluation_start.slice(0, 7)} → {item.evaluation_end.slice(0, 7)}</span>
              <i><b style={{ width: `${Math.min(100, Math.abs(Number(item.active_return)) * 300)}%` }} /></i>
            </article>)}</div>
            <footer>验证期6段全部跑输；测试期7段中5段跑赢，但首段与最新一段再次失效。结果说明策略具有明显市场状态依赖，尚不具备稳定实操条件。</footer>
          </section> : null}

          {proposals.length ? <section className="backtest-proposal-zone">
            <header>
              <div><span>RESEARCH PROPOSALS · GOVERNED</span><h2>研究提案与审批状态</h2></div>
              <p>2.0基线保持不变 · 只有明确批准的规则可创建候选版本</p>
            </header>
            <div className="backtest-proposal-grid">{proposals.map((proposal) => <article key={proposal.id} className={`is-${proposal.proposal_category}`}>
              <header><div><span>{proposal.proposal_category === "turnover_control" ? "TURNOVER CONTROL" : "MARKET REGIME GATE"}</span><h3>{proposal.proposal_title}</h3></div><b>{proposal.lifecycle_status === "approved" ? "已批准研究" : proposal.lifecycle_status === "retired" ? "已结束" : proposal.lifecycle_status === "rejected" ? "未采纳" : "待审批"}</b></header>
              <p className="backtest-proposal-hypothesis">{proposal.hypothesis}</p>
              <div className="backtest-proposal-rules">{proposal.candidate_rules.map((rule) => <section key={rule.rule_code}>
                <header><strong>{rule.rule_code}</strong><span>{rule.rule_code === "TURN-R1B" ? "本轮已批准" : rule.rule_code === "TURN-R1" ? "历史候选" : "候选"}</span></header>
                <h4>{rule.label}</h4>
                <p>T-1收盘确认{rule.minimum_state_duration_trade_days ? ` · 状态至少持续${rule.minimum_state_duration_trade_days}日` : ""}{rule.entry_rank_lte ? ` · Top${rule.entry_rank_lte}进入 / Top${rule.retain_rank_lte}保留` : ""}{rule.force_exit_rank_gt ? ` · 跌出Top${rule.force_exit_rank_gt}进入退出队列` : ""}{rule.minimum_rank_improvement ? ` · 排名改善至少${rule.minimum_rank_improvement}位` : ""}{rule.maximum_replacements_per_rebalance ? ` · 单次最多替换${rule.maximum_replacements_per_rebalance}只` : ""}</p>
              </section>)}</div>
              <div className="backtest-proposal-acceptance">
                <strong>预注册验收线</strong>
                <div>{proposal.acceptance_criteria.map((item) => <p key={item.metric}><span>{proposalMetricLabels[item.metric] ?? item.metric}</span><b>{acceptanceText(item)}</b></p>)}</div>
              </div>
              <footer><span>v{proposal.proposal_version} · {shortFingerprint(proposal.configuration_fingerprint)}</span><strong>{proposal.lifecycle_status === "approved" ? `已创建独立${proposal.proposal_version.replace("-draft", "")}候选版本` : proposal.lifecycle_status === "retired" ? "历史证据保留，禁止继续运行" : "批准后必须创建新策略版本"}</strong></footer>
            </article>)}
              <article className="is-governance-summary" aria-label="研究提案治理汇总">
                <header>
                  <div><span>GOVERNANCE CONTROL</span><h3>提案治理与执行边界</h3></div>
                  <b>{proposalGovernance.automaticExecutionEnabled === 0 ? "自动执行关闭" : "存在授权异常"}</b>
                </header>
                <p className="backtest-proposal-hypothesis">汇总当前提案的审批、版本隔离和执行权限。批准只开放独立候选版本研究，不改变2.0基线，不产生自动订单。</p>
                <div className="backtest-proposal-rules">
                  <section>
                    <header><strong>APPROVAL</strong><span>{proposalGovernance.approvalRequired}/{proposals.length} 需审批</span></header>
                    <h4>人工审批与版本隔离</h4>
                    <p>已批准研究 {proposalGovernance.approved} 项 · 待审批 {proposalGovernance.pending} 项；批准后仍必须创建独立策略版本。</p>
                  </section>
                  <section>
                    <header><strong>EXECUTION</strong><span>{proposalGovernance.automaticExecutionEnabled} 项获自动授权</span></header>
                    <h4>研究开放，交易关闭</h4>
                    <p>参数调优已执行 {proposalGovernance.parameterTuningPerformed} 项 · 模型升级已执行 {proposalGovernance.modelUpgradePerformed} 项；均以提案证据为准。</p>
                  </section>
                </div>
                <div className="backtest-proposal-acceptance">
                  <strong>当前提案组合</strong>
                  <div>
                    <p><span>已批准研究</span><b>{proposalGovernance.approved} 项</b></p>
                    <p><span>待人工审批</span><b>{proposalGovernance.pending} 项</b></p>
                    <p><span>历史结束</span><b>{proposalGovernance.retired} 项</b></p>
                    <p><span>未采纳</span><b>{proposalGovernance.rejected} 项</b></p>
                    <p><span>自动执行授权</span><b>{proposalGovernance.automaticExecutionEnabled} 项</b></p>
                    <p><span>审批覆盖</span><b>{proposalGovernance.approvalRequired}/{proposals.length}</b></p>
                  </div>
                </div>
                <footer><span>GOVERNED PROPOSAL SET · {proposals.length} 项真实提案</span><strong>研究可继续 · 自动交易永久关闭</strong></footer>
              </article>
            </div>
            <footer>研究阈值是预注册的比较标准，不代表已经验证有效。模型挑战研究独立开放；自动执行、自动替换基线和实盘授权仍关闭。</footer>
          </section> : null}

          {turnoverComparison ? <section className="backtest-comparison-zone">
            <header>
              <div><span>{turnoverComparison.approved_rule_code} · SAME-WINDOW COMPARISON</span><h2>{turnoverComparison.candidate_strategy_version.replace(".0-candidate", "")}候选与2.0基线对照</h2></div>
              <p>13个固定窗口 · 同模型、同门禁、同成本与基准</p>
            </header>
            <div className="backtest-comparison-verdict">
              <article><span>历史比较线</span><strong>部分未达</strong><em>暂不替换基线</em></article>
              <article><span>单次双边换手</span><strong>{percent(turnoverComparison.average_two_way_turnover_per_rebalance)}</strong><em>门槛 ≤ 80%</em></article>
              <article><span>累计换手下降</span><strong>{percent(turnoverComparison.turnover_reduction_ratio)}</strong><em>{Number(turnoverComparison.average_baseline_window_turnover).toFixed(2)}× → {Number(turnoverComparison.average_candidate_window_turnover).toFixed(2)}×</em></article>
              <article><span>候选收益中位数</span><strong>{percent(turnoverComparison.median_candidate_total_return)}</strong><em>主动 {percent(turnoverComparison.median_candidate_active_return)}</em></article>
              <article><span>主动收益中位改善</span><strong>{percent(turnoverComparison.median_active_return_delta_vs_baseline)}</strong><em>相对2.0基线</em></article>
              <article><span>主动跑赢窗口</span><strong>{turnoverComparison.positive_active_windows} / 13</strong><em>门槛 ≥ 5</em></article>
            </div>
            <div className="backtest-comparison-body">
              <div className="backtest-comparison-criteria">
                <h3>预注册验收结果</h3>
                {turnoverComparison.historical_criteria.map((item) => <p key={item.metric} className={item.passed ? "is-pass" : "is-fail"}>
                  <span>{proposalMetricLabels[item.metric] ?? item.metric}</span>
                  <b>{item.passed ? "通过" : "未通过"}</b>
                  <em>实际 {item.metric.includes("return") || item.metric.includes("turnover") || item.metric.includes("share") || item.metric.includes("drawdown") ? percent(item.actual) : item.actual} · 门槛 {acceptanceText({ metric: item.metric, operator: item.operator, value: item.threshold })}</em>
                </p>)}
                <footer>失败项：{turnoverComparison.historical_criteria.filter((item) => !item.passed).map((item) => proposalMetricLabels[item.metric] ?? item.metric).join("、") || "无"}。</footer>
              </div>
              <div className="backtest-comparison-windows">
                <h3>逐窗口主动收益变化</h3>
                <div>{turnoverComparison.windows.map((item) => <article key={item.sequence_number} className={Number(item.active_return_delta) >= 0 ? "is-positive" : "is-negative"}>
                  <header><span>{String(item.sequence_number).padStart(2, "0")} · {item.period === "validation" ? "验证" : "测试"}</span><b>{percent(item.active_return_delta)}</b></header>
                  <p><span>2.0</span><em>{percent(item.baseline_active_return)}</em><span>{turnoverComparison.candidate_strategy_version.startsWith("2.2") ? "2.2" : "2.1"}</span><strong>{percent(item.candidate_active_return)}</strong></p>
                  <small>{item.evaluation_start.slice(0, 7)} → {item.evaluation_end.slice(0, 7)}</small>
                </article>)}</div>
              </div>
            </div>
            <footer><strong>自动模型替换观察：{turnoverComparison.future_shadow.observed_trade_days}/{turnoverComparison.future_shadow.required_trade_days}日</strong><span>只约束自动替换基线模型；不阻断研究评级、人工实操、新候选训练和独立回测。自动下单永久关闭。</span></footer>
          </section> : null}

          {turnoverDiagnostic ? <section className="backtest-turnover-diagnostic-zone">
            <header>
              <div><span>FAILURE WINDOW DIAGNOSTIC · EX-POST ONLY</span><h2>TURN-R1 失败窗口归因</h2></div>
              <p>{turnoverDiagnostic.diagnostic_version} · {shortFingerprint(turnoverDiagnostic.evidence_fingerprint)}</p>
            </header>
            <div className="backtest-turnover-diagnostic-summary">
              <article className="is-verdict">
                <span>主导原因</span>
                <strong>替换上限导致退出迟滞</strong>
                <em>并非 Top40 缓冲本身，也非交易成本或拒单主导</em>
              </article>
              <article>
                <span>跌出 Top40 的差异持仓</span>
                <strong>{percent(turnoverDiagnostic.diagnostic.outside_top40_position_ratio)}</strong>
                <em>{integer(turnoverDiagnostic.diagnostic.outside_top40_position_observations)} / {integer(turnoverDiagnostic.diagnostic.candidate_only_position_observations)} 次持仓观察</em>
              </article>
              <article>
                <span>后验 5 日差异收益</span>
                <strong className="is-negative">{percent(turnoverDiagnostic.diagnostic.mean_five_day_divergence_spread)}</strong>
                <em>{turnoverDiagnostic.diagnostic.negative_spread_events} / {turnoverDiagnostic.diagnostic.evaluable_divergence_events} 次为负</em>
              </article>
              <article>
                <span>两窗口节省成本</span>
                <strong>¥{Number(turnoverDiagnostic.diagnostic.transaction_cost_saving_cny).toLocaleString("zh-CN", { maximumFractionDigits: 0 })}</strong>
                <em>成本改善不足以覆盖持仓迟滞</em>
              </article>
            </div>
            <div className="backtest-turnover-diagnostic-windows">
              {turnoverDiagnostic.diagnostic.windows.map((window) => <article key={window.sequence_number}>
                <header>
                  <div><span>WINDOW {String(window.sequence_number).padStart(2, "0")} · {window.period === "validation" ? "验证" : "测试"}</span><strong>{window.evaluation_start} → {window.evaluation_end}</strong></div>
                  <b>{percent(window.active_return_delta)}</b>
                </header>
                <div className="backtest-turnover-window-metrics">
                  <p><span>候选主动收益</span><strong>{percent(window.candidate_active_return)}</strong></p>
                  <p><span>回撤劣化</span><strong>{percent(window.maximum_drawdown_deterioration)}</strong></p>
                  <p><span>平均持仓重合</span><strong>{percent(window.average_position_overlap_ratio)}</strong></p>
                  <p><span>节省成本</span><strong>¥{Number(window.transaction_cost_saving_cny).toLocaleString("zh-CN", { maximumFractionDigits: 0 })}</strong></p>
                </div>
                <div className="backtest-turnover-order-audit">
                  <span>订单 / 拒单</span>
                  <p><b>2.0</b> {window.order_audit.baseline.orders} / {window.order_audit.baseline.rejected}</p>
                  <p><b>2.1</b> {window.order_audit.candidate.orders} / {window.order_audit.candidate.rejected}</p>
                </div>
                <div className="backtest-turnover-worst-days">
                  <strong>相对最差交易日</strong>
                  {window.worst_relative_days.slice(0, 3).map((day) => <p key={day.trade_date}><span>{day.trade_date}</span><b>{percent(day.candidate_minus_baseline)}</b></p>)}
                </div>
              </article>)}
            </div>
            <footer>
              <strong>结论：本候选暂不替换基线</strong>
              <span>5日收益为后验等权代理，不是严格逐笔盈亏归因，也不得作为选股信号；本轮证据不阻断LightGBM、XGBoost及后续独立候选研究。</span>
            </footer>
          </section> : null}

          <section className="backtest-command-grid">
            <article className="backtest-panel">
              <header><div><span>WORKFLOW</span><h2>可信回测闭环</h2></div><em>严格按历史时点推进</em></header>
              <ol className="backtest-flow">
                <li className="is-ready"><b>01</b><div><strong>冻结策略版本</strong><span>参数修改必须生成新版本和新指纹</span></div></li>
                <li className="is-ready"><b>02</b><div><strong>历史时点信号</strong><span>仅使用执行日前已经可知的数据</span></div></li>
                <li className="is-ready"><b>03</b><div><strong>可交易性与T+1</strong><span>ST、停牌、涨跌停和持仓取得日共同校验</span></div></li>
                <li className={state?.generic_execution_enabled ? "is-ready" : ""}><b>04</b><div><strong>日频撮合与费用</strong><span>下一交易日开盘、经济单位账本、滑点、容量和税费</span></div></li>
                <li className={state?.generic_execution_enabled ? "is-ready" : ""}><b>05</b><div><strong>净值与绩效归因</strong><span>逐日净值、回撤、基准、成本和拒单证据</span></div></li>
              </ol>
            </article>

            <article className="backtest-panel">
              <header><div><span>REFERENCE CHAIN</span><h2>既有固定基线</h2></div><em>不可冒充三周期绩效</em></header>
              {reference ? <div className="backtest-reference">
                <div><span>观察区间</span><strong>{reference.evaluation_start} → {reference.evaluation_end}</strong></div>
                <div><span>逐日证据</span><strong>{integer(reference.daily_row_count)} 日</strong></div>
                <div><span>执行订单</span><strong>{integer(reference.executed_order_count)} 笔</strong></div>
                <div><span>会计门禁</span><strong>{reference.readiness_passed ? "通过" : "未通过"}</strong></div>
              </div> : <p className="backtest-empty">尚无可复用的真实参考账户运行。</p>}
              <p className="backtest-note">该账户用于验证订单、现金和持仓账本，不代表短期、中期或长期策略已经完成回测。</p>
            </article>

            <article className="backtest-panel">
              <header><div><span>NEXT GATE</span><h2>下一放行节点</h2></div><em>自动交易关闭</em></header>
              <div className="backtest-gate-state"><strong>{turnoverComparison ? "研究可继续" : state?.generic_execution_enabled ? "可研究、可回测" : "工程证据待补"}</strong><span>{turnoverComparison ? `${turnoverComparison.approved_rule_code} 暂不替换基线` : "通用日频撮合器"}</span></div>
              <p>{state?.next_gate ?? "等待契约核验。"}</p>
              {turnoverComparison?.approved_rule_code === "TURN-R1B" ? <ul><li>越界退出、跑赢窗口和回撤证据已通过</li><li>单次双边换手与成本仍需优化</li><li>允许回测、并行诊断监测和挑战模型研究</li><li>{state?.production_shadow_required_days ?? 60}日观察仅约束自动模型替换</li></ul> : <ul><li>既有候选结果继续保留，不追溯改写</li><li>允许新版本、模型训练和独立回测</li><li>并行诊断监测不阻断研究评级和人工实操</li><li>自动执行永久关闭</li></ul>}
            </article>
          </section>
        </> : null}

        {tab === "profiles" ? <section className="backtest-profile-zone">
          <header><div><span>IMMUTABLE STRATEGY VERSIONS</span><h2>短期、中期、长期独立策略契约</h2></div><p>当前仅冻结研究参数与数据边界，没有生成收益率或买卖建议。</p></header>
          <div className="backtest-profile-grid">
            {(state?.profiles ?? []).map((profile) => {
              const labels = profileLabels[profile.horizon_profile];
              return <article key={profile.id} className={`is-${profile.horizon_profile}`}>
                <header><span>{labels.code}</span><b>{profile.lifecycle_status === "draft" ? "草案" : profile.lifecycle_status}</b></header>
                <h3>{profile.strategy_name}</h3>
                <p>{labels.description}</p>
                <div className="backtest-profile-values">
                  <div><span>持有期</span><strong>{profile.configuration.holding_trade_days}日</strong></div>
                  <div><span>调仓</span><strong>{profile.configuration.rebalance_trade_days}日</strong></div>
                  <div><span>目标持仓</span><strong>{profile.configuration.target_size}只</strong></div>
                </div>
                <dl><div><dt>版本</dt><dd>{profile.version}</dd></div><div><dt>配置指纹</dt><dd>{shortFingerprint(profile.configuration_fingerprint)}</dd></div><div><dt>执行</dt><dd>次日开盘 + 门禁 + T+1</dd></div><div><dt>基准</dt><dd>内部等权代理，官方指数尚未持久化</dd></div></dl>
                <footer><strong>{profile.readiness === "evidence_ready" ? "撮合证据通过" : profile.readiness === "contract_ready" ? "契约就绪" : "阻断"}</strong><span>{profile.blockers.map((item) => blockerLabels[item] ?? item).join(" · ") || "历史时点与会计证据完整，绩效仍需评审"}</span></footer>
              </article>;
            })}
          </div>
        </section> : null}
      </main>
    </AppShell>
  );
}
