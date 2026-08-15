"use client";

import { type CSSProperties, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { authFetch } from "./ApplicationAuthGate";
import {
  SecurityResearchDrawer,
  type SecuritySelection,
} from "./SecurityResearchDrawer";
import { ManualTradeWorkbench } from "./QuantCommandCenter";
import { targetQuoteFreshnessLabel, useTargetQuotes } from "./useTargetQuotes";

const API_BASE = "/api/v1";

type FactorCode =
  | "momentum_20"
  | "reversal_5"
  | "volatility_20"
  | "liquidity_20"
  | "size_log_mv";

type FactorWeight = {
  factor_code: FactorCode;
  weight: number;
  orientation: "high" | "low";
};

type Filters = {
  minimum_listing_trade_days: number;
  exchanges: Array<"SH" | "SZ" | "BJ">;
  minimum_market_value_yi: number | null;
  maximum_market_value_yi: number | null;
  maximum_pe_ttm: number | null;
  minimum_dividend_yield_ttm: number | null;
  minimum_amount_yi: number | null;
};

type FactorDefinition = {
  factor_code: FactorCode;
  factor_name: string;
  category: string;
  formula: string;
  version: string;
  research_direction: "positive" | "negative" | "research";
  governance_note: string;
};

type TemplateState = {
  template_code: string;
  name: string;
  description: string;
  style: "offensive" | "balanced" | "defensive" | "core";
  holding_period: string;
  core_evidence: string[];
  gate_summary: string;
  availability: "available" | "research_only" | "blocked";
  operational_stage: "manual_ready" | "refresh_required" | "live_observation" | "evidence_accumulated";
  release_sequence: number;
  release_plan: "released" | "next" | "queued" | "final";
  factors: FactorWeight[];
  filters: Filters;
  boundary: string;
};

type Configuration = {
  snapshot_id: string;
  as_of_date: string;
  factor_version: string;
  preprocessing_version: string;
  factors: FactorDefinition[];
  templates: TemplateState[];
  mandatory_gates: string[];
  scoring_boundary: string;
  primary_model: string;
  primary_model_state: {
    algorithm_code: "lightgbm_lambdarank";
    designated_role: "primary_ranking";
    registry_role: "champion" | "challenger" | null;
    research_status: "active_baseline" | "research_ready" | "paused" | null;
    candidate_model_run_id: string | null;
    candidate_model_version: string | null;
    candidate_artifact_status: "research_candidate" | "released" | "retired" | null;
    release_status: "released" | "not_released";
    active_for_ranking: boolean;
    release_version: string | null;
    released_model_run_id: string | null;
    effective_from: string | null;
    usage_scope: "research_candidate_ranking";
    automatic_execution_allowed: false;
  };
  auxiliary_models: string[];
  ranking_policy_version: string;
};

type ApiErrorBody = {
  detail?:
    | string
    | {
        code?: string;
        message?: string;
        request_id?: string | null;
      };
};

type IndustryLeader = {
  ts_code: string;
  name: string;
  industry_l1_code: string;
  industry_l1_name: string;
  industry_member_count: number;
  industry_rank: number;
  scale_percentile: string;
  profitability_percentile: string;
  liquidity_percentile: string;
  composite_score: string;
  total_market_value: string;
  roe: string;
  average_amount_20: string;
  report_period: string;
  report_known_at: string;
  dragon_tiger_status?: "listed" | "not_listed" | "uncovered";
  dragon_tiger_days_20?: number | null;
  dragon_tiger_latest_date?: string | null;
  broker_recommendation_status?: "recommended" | "not_recommended" | "uncovered";
  broker_recommendation_month?: string | null;
  broker_recommendation_count?: number | null;
  broker_recommendation_brokers?: string[];
};

type IndustryLeaderObservation = {
  id: string;
  observation_version: string;
  as_of_date: string;
  signal_available_date: string;
  status: "running" | "succeeded" | "failed";
  universe_count: number;
  scored_count: number;
  industry_count: number;
  coverage_ratio: string;
  readiness_status: "not_ready" | "research_only";
  summary: {
    selected_count?: number;
    selected_per_industry?: number;
  };
  evidence_fingerprint: string | null;
  automatic_execution_allowed: false;
  ranking_affected: false;
  lifecycle_status: "draft" | "active" | "superseded";
  effective_week_start: string | null;
  activated_by: string | null;
  activated_at: string | null;
  activation_reason: string | null;
  leaders: IndustryLeader[];
  weekly_comparison: {
    entered_count?: number;
    retained_count?: number;
    exited_count?: number;
    previous_ranks?: Record<string, number>;
    exited?: Array<{
      ts_code: string;
      name: string;
      industry_l1_name: string;
      industry_rank: number;
    }>;
  };
  manual_performance: {
    status?: "no_manual_evidence" | "open_observation" | "realized_observation";
    precheck_count?: number;
    direct_fill_count?: number;
    open_security_count?: number;
    open_cost_cny?: string;
    open_market_value_cny?: string;
    unrealized_pnl_cny?: string;
    realized_pnl_cny?: string;
    boundary?: string;
  };
};

type Evaluation = {
  run_id: string;
  snapshot_id: string;
  as_of_date: string;
  factor_trade_date: string;
  signal_available_date: string | null;
  preprocessing_version: string;
  factor_version: string;
  scoring_method: string;
  ranking_model: string;
  ranking_policy_version: string;
  ranking_mode: "lightgbm_primary" | "explicit_factor_fallback";
  primary_model_coverage: string;
  ranking_fallback_reason: string | null;
  template_code: string | null;
  operational_stage: "manual_ready" | "live_observation" | "evidence_accumulated";
  market_regime: {
    status: "ready" | "unavailable";
    trade_date: string;
    regime_code?: string;
    regime_label?: string;
    sample_count?: number;
    advancing_share?: string;
    median_momentum_20?: string;
    affects_ranking: false;
    boundary?: string;
  };
  live_observation_policy: {
    profitability_required_for_manual_release: false;
    minimum_wait_trade_days: number;
    monitoring_mode: string;
    stage_checkpoints_trade_days: number[];
    day_20_role: string;
    automatic_order_allowed: false;
  };
  funnel: Array<{ stage: string; label: string; count: number; removed_count: number }>;
  items: Array<{
    rank: number;
    ts_code: string;
    name: string;
    industry: string | null;
    exchange: string;
    close: string;
    pct_change: string | null;
    amount_yi: string;
    total_market_value_yi: string | null;
    pe_ttm: string | null;
    dividend_yield_ttm: string | null;
    listing_trade_day_number: number;
    composite_score: number;
    primary_model_score: number | null;
    auxiliary_factor_score: number;
    factor_values: Record<string, number>;
    factor_contributions: Record<string, number>;
    dragon_tiger_status?: "listed" | "not_listed" | "uncovered";
    dragon_tiger_days_20?: number | null;
    dragon_tiger_latest_date?: string | null;
    broker_recommendation_status?: "recommended" | "not_recommended" | "uncovered";
    broker_recommendation_month?: string | null;
    broker_recommendation_count?: number | null;
    broker_recommendation_brokers?: string[];
    shareholder_count_status?: "available" | "insufficient" | "uncovered";
    shareholder_count_latest?: number | null;
    shareholder_count_previous?: number | null;
    shareholder_count_change_ratio?: number | string | null;
    shareholder_count_announcement_date?: string | null;
    shareholder_count_report_period?: string | null;
    observation_signals: string[];
    challenger_scores?: {
      factor_trade_date?: string;
      signal_available_date?: string;
      consensus?: "both_high" | "both_low" | "divergent" | "neutral" | "single_model";
      multi_horizon?: {
        code: "multi_horizon_consistent" | "medium_long_strong_wait_short" | "short_term_spike" | "horizon_divergence" | "multi_horizon_weak" | "neutral" | "incomplete";
        label: string;
        explanation: string;
        percentiles: Partial<Record<"5d" | "20d" | "60d", number>>;
        missing_horizons: string[];
        affects_ranking: false;
      };
      algorithms?: Record<string, {
        universe_rank: number;
        universe_percentile: number;
        universe_count: number;
        model_version: string;
      }>;
      research_only?: boolean;
      primary_model?: string;
      auxiliary_models?: string[];
      affects_ranking?: boolean;
    };
  }>;
  venn_factors: FactorCode[];
  venn_segments: Array<{ membership: string; count: number }>;
  profile: {
    selected_count: number;
    industry_count: number;
    top_industry: string | null;
    top_industry_share: number | null;
    median_market_value_yi: string | null;
    median_pe_ttm: string | null;
    average_pct_change: string | null;
    average_factor_exposures: Record<string, number>;
    style_labels: string[];
  };
  attribution: Array<{
    factor_code: FactorCode;
    factor_name: string;
    observation_count: number;
    mean_rank_ic: number | null;
    mean_long_short_return: number | null;
    weighted_rank_ic_proxy: number | null;
  }>;
  result_boundary: string;
};

type FinancialQuality = {
  run_id: string;
  as_of_date: string;
  factor_trade_date: string;
  total_count: number;
  accounting_coverage_count: number;
  valuation_coverage_count: number;
  evidence_boundary: string;
  items: Array<{
    rank: number;
    ts_code: string;
    name: string;
    industry: string | null;
    report_period: string | null;
    announcement_date: string | null;
    known_at: string | null;
    source: string | null;
    source_version: string | null;
    report_type: "annual" | "semiannual" | "quarterly" | "other" | null;
    data_status: "verified" | "partial" | "stale" | "unavailable";
    revenue: string | null;
    revenue_yoy: string | null;
    net_profit_parent: string | null;
    net_profit_parent_yoy: string | null;
    deducted_net_profit: string | null;
    deducted_net_profit_yoy: string | null;
    roe: string | null;
    gross_margin: string | null;
    net_margin: string | null;
    operating_cash_flow: string | null;
    operating_cash_flow_to_net_profit: string | null;
    debt_to_assets: string | null;
    current_ratio: string | null;
    eps: string | null;
    pe_ttm: string | null;
    pb: string | null;
    dividend_yield_ttm: string | null;
    risk_flags: string[];
  }>;
};

type AiCandidateReview = {
  id: string;
  screener_run_id: string;
  status: "succeeded";
  source_candidate_count: number;
  target_count: number;
  retained_count: number;
  as_of_date: string;
  factor_trade_date: string;
  ranking_model: string;
  ranking_policy_version: string;
  provider: string;
  model_id: string;
  prompt_version: string;
  evidence_hash: string;
  candidate_fingerprint: string | null;
  output_hash: string;
  summary: string;
  policy_evidence_status: "unavailable" | "partial" | "available";
  requested_at: string;
  completed_at: string;
  reused_from_review_id: string | null;
  manual_only: true;
  automatic_execution_allowed: false;
  result_boundary: string;
  reliability: {
    status: "stable" | "observing" | "degraded";
    sample_size: number;
    succeeded_count: number;
    failed_count: number;
    consecutive_failure_count: number;
    success_ratio: string | number;
    target_success_ratio: string | number;
    minimum_sample_size: number;
    last_attempt_status: "succeeded" | "failed" | null;
    last_attempt_at: string | null;
    last_error: string | null;
    gate_passed: boolean;
    version_scope: string;
  };
  items: Array<{
    original_rank: number;
    review_rank: number | null;
    ts_code: string;
    name: string;
    industry: string | null;
    decision: "retain" | "watch" | "drop" | "insufficient";
    confidence: "high" | "medium" | "low";
    positive_evidence: string[];
    negative_evidence: string[];
    conflicts: string[];
    missing_evidence: string[];
    rationale: string;
    evidence_references: string[];
    policy_evidence_status: "unavailable" | "partial" | "available";
  }>;
};

type AiReviewAttempt = {
  screener_run_id: string;
  status: "not_started" | "running" | "succeeded" | "failed";
  attempt_id: string | null;
  review_id: string | null;
  target_count: number | null;
  model_id: string | null;
  prompt_version: string;
  candidate_fingerprint: string | null;
  requested_at: string | null;
  completed_at: string | null;
  elapsed_seconds: number;
  error_message: string | null;
  retryable: boolean;
  reused: boolean;
  reused_from_review_id: string | null;
  reliability: AiCandidateReview["reliability"];
};

type ShareholderFactorReadiness = {
  status: "not_ready" | "research_only";
  universe_count: number;
  number_security_count: number;
  float_holder_security_count: number;
  coverage_ratio: number;
  production_scoring_enabled: false;
  production_weight: number;
  research_weight_ceiling: number;
  locked_items: string[];
  evidence_boundary: string;
};

const DEFAULT_FILTERS: Filters = {
  minimum_listing_trade_days: 60,
  exchanges: ["SH", "SZ"],
  minimum_market_value_yi: null,
  maximum_market_value_yi: null,
  maximum_pe_ttm: null,
  minimum_dividend_yield_ttm: null,
  minimum_amount_yi: 0.5,
};

const DEFAULT_FACTORS: FactorWeight[] = [
  { factor_code: "reversal_5", weight: 60, orientation: "high" },
  { factor_code: "volatility_20", weight: 40, orientation: "low" },
];

function numeric(value: string): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function formatNumber(value: number | string | null, digits = 2) {
  if (value === null) return "—";
  return Number(value).toLocaleString("zh-CN", { maximumFractionDigits: digits });
}

function formatYi(value: string | null) {
  if (value === null) return "—";
  return `${formatNumber(Number(value) / 100_000_000)} 亿`;
}

const FINANCIAL_STATUS_LABELS: Record<
  FinancialQuality["items"][number]["data_status"],
  string
> = {
  verified: "已核验",
  partial: "字段不完整",
  stale: "财报偏旧",
  unavailable: "尚未接入",
};

const AI_REVIEW_DECISION_LABELS: Record<
  AiCandidateReview["items"][number]["decision"],
  string
> = {
  retain: "保留复核",
  watch: "继续观察",
  drop: "本轮剔除",
  insufficient: "证据不足",
};

const AI_REVIEW_CONFIDENCE_LABELS: Record<
  AiCandidateReview["items"][number]["confidence"],
  string
> = {
  high: "高置信",
  medium: "中置信",
  low: "低置信",
};

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "智能选股服务暂不可用";
}

function apiErrorMessage(body: ApiErrorBody, fallback: string): string {
  if (typeof body.detail === "string" && body.detail.trim()) return body.detail;
  if (body.detail && typeof body.detail === "object") {
    const message = body.detail.message?.trim() || fallback;
    return body.detail.request_id
      ? `${message} · 请求编号 ${body.detail.request_id}`
      : message;
  }
  return fallback;
}

function modelDisplayName(value: string | undefined): string {
  if (!value) return "核验中";
  if (value === "lightgbm_lambdarank") return "LightGBM LambdaRank";
  if (value === "xgboost_ranker") return "XGBoost Ranker";
  return value.replaceAll("_", " ");
}

function dragonTigerText(item: Evaluation["items"][number]): string {
  if (!item.dragon_tiger_status || item.dragon_tiger_status === "uncovered") return "未覆盖";
  return `${item.dragon_tiger_days_20 ?? 0}次`;
}

function dragonTigerTitle(item: Evaluation["items"][number]): string {
  if (!item.dragon_tiger_status || item.dragon_tiger_status === "uncovered") {
    return "最近20个交易日的龙虎榜证据尚未完整覆盖";
  }
  if (item.dragon_tiger_status === "not_listed") {
    return "最近20个交易日未发现该证券上榜记录";
  }
  return `最近20个交易日上榜${item.dragon_tiger_days_20}次；最新上榜${item.dragon_tiger_latest_date ?? "—"}`;
}

function brokerRecommendationText(item: Evaluation["items"][number]): string {
  if (!item.broker_recommendation_status || item.broker_recommendation_status === "uncovered") return "未覆盖";
  if (item.broker_recommendation_status === "not_recommended") return "未上榜";
  const count = item.broker_recommendation_count ?? 0;
  return count > 0 ? `${count}家` : "未上榜";
}

function currentBrokerRecommendationLabel(now = new Date()): string {
  return `${now.getMonth() + 1}月券商推荐`;
}

function brokerRecommendationTitle(item: Evaluation["items"][number]): string {
  const month = item.broker_recommendation_month?.slice(0, 7) ?? "当月";
  if (!item.broker_recommendation_status || item.broker_recommendation_status === "uncovered") {
    return `${month}券商月度名单在信号可用日前尚未形成可验证覆盖`;
  }
  if (item.broker_recommendation_status === "not_recommended") {
    return `${month}已覆盖名单中未发现该证券`;
  }
  return `${month}共${item.broker_recommendation_count}家券商收录：${(item.broker_recommendation_brokers ?? []).join(" / ")}`;
}

function industryLeaderDragonTigerText(item: IndustryLeader): string {
  if (!item.dragon_tiger_status || item.dragon_tiger_status === "uncovered") return "未覆盖";
  return `${item.dragon_tiger_days_20 ?? 0}次`;
}

function industryLeaderDragonTigerTitle(item: IndustryLeader): string {
  if (!item.dragon_tiger_status || item.dragon_tiger_status === "uncovered") {
    return "研究截止日之前最近20个交易日的龙虎榜证据尚未完整覆盖";
  }
  if (item.dragon_tiger_status === "not_listed") return "最近20个交易日未发现该证券上榜记录";
  return `最近20个交易日上榜${item.dragon_tiger_days_20 ?? 0}次；最新上榜${item.dragon_tiger_latest_date ?? "—"}`;
}

function industryLeaderBrokerText(item: IndustryLeader): string {
  if (!item.broker_recommendation_status || item.broker_recommendation_status === "uncovered") return "未覆盖";
  if (item.broker_recommendation_status === "not_recommended") return "未上榜";
  return `${item.broker_recommendation_count ?? 0}家`;
}

function industryLeaderBrokerTitle(item: IndustryLeader): string {
  const month = item.broker_recommendation_month?.slice(0, 7) ?? "当月";
  if (!item.broker_recommendation_status || item.broker_recommendation_status === "uncovered") {
    return `${month}券商月度名单在信号可用日前尚未形成可验证覆盖`;
  }
  if (item.broker_recommendation_status === "not_recommended") return `${month}已覆盖名单中未发现该证券`;
  return `${month}共${item.broker_recommendation_count ?? 0}家券商收录：${(item.broker_recommendation_brokers ?? []).join(" / ")}`;
}

function compactShareholderCount(value: number | null | undefined): string {
  if (!value) return "—";
  if (value >= 10_000) {
    const digits = value >= 100_000 ? 1 : 2;
    return `${(value / 10_000).toFixed(digits)}万户`;
  }
  return `${value.toLocaleString("zh-CN")}户`;
}

function shareholderCountText(item: Evaluation["items"][number]): string {
  if (!item.shareholder_count_status || item.shareholder_count_status === "uncovered") return "未覆盖";
  if (item.shareholder_count_status === "insufficient") return "样本不足";
  const ratio = Number(item.shareholder_count_change_ratio);
  if (!Number.isFinite(ratio)) return "样本不足";
  if (Math.abs(ratio) < 0.0005) return "持平";
  return `${ratio < 0 ? "↓" : "↑"}${Math.abs(ratio * 100).toFixed(1)}%`;
}

function shareholderCountTone(item: Evaluation["items"][number]): string {
  if (item.shareholder_count_status !== "available") return item.shareholder_count_status ?? "uncovered";
  const ratio = Number(item.shareholder_count_change_ratio);
  if (!Number.isFinite(ratio) || Math.abs(ratio) < 0.0005) return "stable";
  return ratio < 0 ? "concentrating" : "dispersing";
}

function shareholderCountMeta(item: Evaluation["items"][number]): string {
  if (!item.shareholder_count_latest) return "公告时点证据";
  const announced = item.shareholder_count_announcement_date?.slice(5) ?? "日期未知";
  return `${compactShareholderCount(item.shareholder_count_latest)} · ${announced}公告`;
}

function shareholderCountTitle(item: Evaluation["items"][number]): string {
  if (!item.shareholder_count_status || item.shareholder_count_status === "uncovered") {
    return "信号可用日前没有可验证的股东户数公告，不能填零";
  }
  if (item.shareholder_count_status === "insufficient") {
    return `仅有一期可见记录：${compactShareholderCount(item.shareholder_count_latest)}；至少需要两期才能计算变化`;
  }
  const direction = Number(item.shareholder_count_change_ratio) < 0 ? "筹码趋于集中" : "筹码趋于分散";
  return `最新${compactShareholderCount(item.shareholder_count_latest)}，上期${compactShareholderCount(item.shareholder_count_previous)}；${direction}。报告期${item.shareholder_count_report_period ?? "—"}，公告日${item.shareholder_count_announcement_date ?? "—"}；该证据不等同机构增减持`;
}

export function ScreenerWorkspace() {
  const [configuration, setConfiguration] = useState<Configuration>();
  const [factors, setFactors] = useState<FactorWeight[]>(DEFAULT_FACTORS);
  const [filters, setFilters] = useState<Filters>(DEFAULT_FILTERS);
  const [neutralized, setNeutralized] = useState(true);
  const [resultLimit, setResultLimit] = useState(20);
  const [evaluation, setEvaluation] = useState<Evaluation>();
  const [message, setMessage] = useState("正在装载受治理因子与统一研究快照");
  const [loading, setLoading] = useState(false);
  const [selection, setSelection] = useState<SecuritySelection>();
  const [resultView, setResultView] = useState<"ranking" | "ai_review" | "financial">("ranking");
  const [financialQuality, setFinancialQuality] = useState<FinancialQuality>();
  const [financialLoading, setFinancialLoading] = useState(false);
  const [financialMessage, setFinancialMessage] = useState("");
  const [aiReview, setAiReview] = useState<AiCandidateReview>();
  const [aiReviewAttempt, setAiReviewAttempt] = useState<AiReviewAttempt>();
  const [aiReviewTarget, setAiReviewTarget] = useState(8);
  const [aiReviewLoading, setAiReviewLoading] = useState(false);
  const [aiReviewMessage, setAiReviewMessage] = useState("");
  const [aiReviewElapsedSeconds, setAiReviewElapsedSeconds] = useState(0);
  const [aiReviewStartedAt, setAiReviewStartedAt] = useState<number | null>(null);
  const [shareholderReadiness, setShareholderReadiness] =
    useState<ShareholderFactorReadiness>();
  const [activeTemplateCode, setActiveTemplateCode] = useState<string | null>(null);
  const [templateView, setTemplateView] = useState<
    "all" | TemplateState["availability"]
  >("all");
  const [industryLeader, setIndustryLeader] = useState<IndustryLeaderObservation>();
  const [industryLeaderDraft, setIndustryLeaderDraft] = useState<IndustryLeaderObservation>();
  const [industryLeaderView, setIndustryLeaderView] = useState<"active" | "draft">("active");
  const [industryLeaderBusy, setIndustryLeaderBusy] = useState(false);
  const [industryLeaderMessage, setIndustryLeaderMessage] = useState("");
  const [industryFilter, setIndustryFilter] = useState("all");
  const [leaderTrade, setLeaderTrade] = useState<IndustryLeader>();

  useEffect(() => {
    let cancelled = false;
    fetch(`${API_BASE}/screener/configuration`)
      .then(async (response) => {
        if (!response.ok) {
          const body = (await response.json().catch(() => ({}))) as ApiErrorBody;
          throw new Error(apiErrorMessage(body, "选股配置读取失败"));
        }
        return response.json() as Promise<Configuration>;
      })
      .then((next) => {
        if (cancelled) return;
        setConfiguration(next);
        setMessage(`可信快照 ${next.as_of_date} · ${next.factors.length} 个可计算因子`);
      })
      .catch((error: unknown) => {
        if (!cancelled) setMessage(errorMessage(error));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    authFetch(`${API_BASE}/screener/industry-leader-observation/draft`)
      .then(async (response) => {
        if (!response.ok) throw new Error("行业龙头周度草稿读取失败");
        return response.json() as Promise<IndustryLeaderObservation | null>;
      })
      .then((next) => {
        if (!cancelled && next) setIndustryLeaderDraft(next);
      })
      .catch(() => {
        if (!cancelled) setIndustryLeaderDraft(undefined);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    authFetch(`${API_BASE}/screener/industry-leader-observation`)
      .then(async (response) => {
        if (!response.ok) throw new Error("行业龙头观察池读取失败");
        return response.json() as Promise<IndustryLeaderObservation | null>;
      })
      .then((next) => {
        if (!cancelled && next) setIndustryLeader(next);
      })
      .catch((error: unknown) => {
        if (!cancelled) setIndustryLeaderMessage(errorMessage(error));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    authFetch(`${API_BASE}/factors/research/shareholders`)
      .then(async (response) => {
        if (!response.ok) throw new Error("股东结构研究状态读取失败");
        return response.json() as Promise<ShareholderFactorReadiness>;
      })
      .then((next) => {
        if (!cancelled) setShareholderReadiness(next);
      })
      .catch(() => {
        if (!cancelled) setShareholderReadiness(undefined);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!aiReviewLoading || aiReviewStartedAt === null) return;
    const updateElapsed = () => {
      setAiReviewElapsedSeconds(
        Math.max(0, Math.floor((Date.now() - aiReviewStartedAt) / 1000)),
      );
    };
    updateElapsed();
    const timer = window.setInterval(updateElapsed, 1000);
    return () => window.clearInterval(timer);
  }, [aiReviewLoading, aiReviewStartedAt]);

  const definitionByCode = useMemo(
    () =>
      new Map(
        (configuration?.factors ?? []).map((factor) => [factor.factor_code, factor]),
      ),
    [configuration],
  );
  const evaluationQuoteCodes = useMemo(
    () => evaluation?.items.map((item) => item.ts_code) ?? [],
    [evaluation],
  );
  const { batch: evaluationQuoteBatch, byCode: evaluationQuotes } =
    useTargetQuotes(evaluationQuoteCodes);
  const weightTotal = factors.reduce((total, factor) => total + factor.weight, 0);
  const templates = configuration?.templates ?? [];
  const activeTemplate = activeTemplateCode
    ? templates.find((template) => template.template_code === activeTemplateCode)
    : undefined;
  const activeTemplateBlocked = Boolean(
    activeTemplateCode &&
      (!activeTemplate || activeTemplate.availability === "blocked"),
  );
  const evaluationDisabled = Boolean(
    !configuration || loading || industryLeaderBusy || activeTemplateBlocked,
  );
  const aiReviewBusy = Boolean(
    aiReviewLoading || aiReviewAttempt?.status === "running",
  );
  const visibleTemplates = templates.filter(
    (template) => templateView === "all" || template.availability === templateView,
  );
  const templateCounts = {
    all: templates.length,
    available: templates.filter((template) => template.availability === "available").length,
    research_only: templates.filter((template) => template.availability === "research_only").length,
    blocked: templates.filter((template) => template.availability === "blocked").length,
  };
  const displayedIndustryLeader =
    industryLeaderView === "draft" && industryLeaderDraft
      ? industryLeaderDraft
      : industryLeader;
  const industryNames = useMemo(
    () => Array.from(new Set((displayedIndustryLeader?.leaders ?? []).map((item) => item.industry_l1_name))).sort(),
    [displayedIndustryLeader],
  );
  const resolvedIndustry = industryNames.includes(industryFilter)
    ? industryFilter
    : (industryNames[0] ?? "");
  const industryPageIndex = Math.max(0, industryNames.indexOf(resolvedIndustry));
  const visibleIndustryLeaders = (displayedIndustryLeader?.leaders ?? []).filter(
    (item) => item.industry_l1_name === resolvedIndustry,
  );
  const displayedPerIndustry = Number(
    displayedIndustryLeader?.summary.selected_per_industry ?? 10,
  );

  function applyTemplate(template: TemplateState) {
    if (template.availability === "blocked") {
      setMessage(`${template.name}研究未放行，不能生成候选池 · ${template.boundary}`);
      return;
    }
    if (template.template_code === "industry_leader") {
      setActiveTemplateCode(template.template_code);
      setEvaluation(undefined);
      setMessage(
        industryLeader
          ? "行业龙头周度观察池已装载；普通候选排名保持不变"
          : "行业龙头策略已放行；请生成本周Top10草稿并人工确认",
      );
      window.requestAnimationFrame(() => {
        document.getElementById("industry-leader-workbench")?.scrollIntoView({
          behavior: "smooth",
          block: "start",
        });
      });
      return;
    }
    if (template.factors.length > 0) {
      setFactors(template.factors.map((factor) => ({ ...factor })));
    }
    setFilters({ ...template.filters, exchanges: [...template.filters.exchanges] });
    setActiveTemplateCode(template.template_code);
    setEvaluation(undefined);
    setMessage(`${template.name}已装载 · ${template.boundary}`);
  }

  function toggleFactor(code: FactorCode) {
    setFactors((current) => {
      if (current.some((item) => item.factor_code === code)) {
        return current.length === 1
          ? current
          : current.filter((item) => item.factor_code !== code);
      }
      return [...current, { factor_code: code, weight: 20, orientation: "high" }];
    });
    setEvaluation(undefined);
  }

  function updateFactor(code: FactorCode, patch: Partial<FactorWeight>) {
    setFactors((current) =>
      current.map((item) =>
        item.factor_code === code ? { ...item, ...patch } : item,
      ),
    );
    setEvaluation(undefined);
  }

  function updateFilter<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters((current) => ({ ...current, [key]: value }));
    setEvaluation(undefined);
  }

  async function evaluate() {
    if (!configuration || loading) return;
    if (activeTemplateCode && (!activeTemplate || activeTemplate.availability === "blocked")) {
      setMessage(
        activeTemplate
          ? `${activeTemplate.name}研究未放行，不能生成候选池 · ${activeTemplate.boundary}`
          : "当前模板状态已失效，请重新选择已放行模板",
      );
      return;
    }
    if (activeTemplateCode === "industry_leader") {
      await refreshIndustryLeader();
      return;
    }
    if (weightTotal <= 0) {
      setMessage("因子权重合计必须大于0");
      return;
    }
    setLoading(true);
    setMessage("正在按统一快照执行门禁、过滤和多因子合成");
    try {
      const response = await authFetch(`${API_BASE}/screener/evaluate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          as_of_date: configuration.as_of_date,
          template_code: activeTemplateCode,
          use_size_neutralized: neutralized,
          factors,
          filters,
          result_limit: resultLimit,
        }),
      });
      const body = (await response.json().catch(() => ({}))) as Evaluation | ApiErrorBody;
      if (!response.ok) {
        throw new Error(
          apiErrorMessage("detail" in body ? body : {}, "可信筛选执行失败"),
        );
      }
      const next = body as Evaluation;
      setEvaluation(next);
      setResultView("ranking");
      setFinancialQuality(undefined);
      setFinancialMessage("");
      setAiReview(undefined);
      setAiReviewAttempt(undefined);
      setAiReviewMessage("");
      setAiReviewElapsedSeconds(0);
      setAiReviewStartedAt(null);
      setMessage(
        `${next.ranking_mode === "lightgbm_primary" ? "LightGBM主模型排序" : "主模型不可用，已显式降级"} · ${next.profile.selected_count} 只候选 · 结果指纹 ${next.run_id.slice(0, 8)}`,
      );
    } catch (error: unknown) {
      setMessage(errorMessage(error));
    } finally {
      setLoading(false);
    }
  }

  async function refreshIndustryLeader() {
    if (industryLeaderBusy) return;
    setIndustryLeaderBusy(true);
    setIndustryLeaderMessage("正在按统一研究截止生成本周行业Top10草稿");
    try {
      const response = await authFetch(`${API_BASE}/screener/industry-leader-observation`, {
        method: "POST",
      });
      const body = (await response.json().catch(() => ({}))) as
        | IndustryLeaderObservation
        | { detail?: string };
      if (!response.ok) {
        throw new Error("detail" in body ? body.detail : "行业龙头观察池刷新失败");
      }
      const next = body as IndustryLeaderObservation;
      if (next.lifecycle_status === "active") {
        setIndustryLeader(next);
        setIndustryLeaderDraft(undefined);
        setIndustryLeaderView("active");
      } else {
        setIndustryLeaderDraft(next);
        setIndustryLeaderView("draft");
      }
      const configurationResponse = await authFetch(`${API_BASE}/screener/configuration`);
      if (configurationResponse.ok) {
        setConfiguration((await configurationResponse.json()) as Configuration);
      }
      setIndustryLeaderMessage(
        next.lifecycle_status === "active"
          ? "本周Top10已生效，无需重复生成或更换"
          : `${next.industry_count}个行业 · 每行业Top${next.summary.selected_per_industry ?? 10} · 草稿待人工确认`,
      );
      setMessage(
        next.lifecycle_status === "active"
          ? "本周行业Top10名单已生效；周内成员保持冻结"
          : "本周行业Top10草稿已生成；尚未替换当前生效批次",
      );
    } catch (error: unknown) {
      setIndustryLeaderMessage(errorMessage(error));
    } finally {
      setIndustryLeaderBusy(false);
    }
  }

  async function activateIndustryLeaderDraft() {
    if (!industryLeaderDraft || industryLeaderBusy) return;
    setIndustryLeaderBusy(true);
    setIndustryLeaderMessage("正在人工确认并启用本周Top10观察池");
    try {
      const response = await authFetch(
        `${API_BASE}/screener/industry-leader-observation/${industryLeaderDraft.id}/activate`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reason: "人工复核周度Top10草稿后确认启用" }),
        },
      );
      const body = (await response.json().catch(() => ({}))) as
        | IndustryLeaderObservation
        | { detail?: string };
      if (!response.ok) {
        throw new Error("detail" in body ? body.detail : "周度Top10草稿启用失败");
      }
      const next = body as IndustryLeaderObservation;
      setIndustryLeader(next);
      setIndustryLeaderDraft(undefined);
      setIndustryLeaderView("active");
      setIndustryLeaderMessage(`本周Top10已由人工启用 · ${next.leaders.length}只观察证券`);
      setMessage("行业龙头周度名单已人工更换；自动交易仍永久关闭");
    } catch (error: unknown) {
      setIndustryLeaderMessage(errorMessage(error));
    } finally {
      setIndustryLeaderBusy(false);
    }
  }

  async function reloadIndustryLeader() {
    try {
      const response = await authFetch(`${API_BASE}/screener/industry-leader-observation`);
      const body = (await response.json().catch(() => ({}))) as
        | IndustryLeaderObservation
        | { detail?: string };
      if (!response.ok) {
        throw new Error("detail" in body ? body.detail : "行业龙头观察池读取失败");
      }
      const next = body as IndustryLeaderObservation;
      setIndustryLeader(next);
      setIndustryLeaderMessage(
        `${next.industry_count}个行业 · 每行业Top${next.summary.selected_per_industry ?? 10} · ${next.leaders.length}只观察证券`,
      );
    } catch (error: unknown) {
      setIndustryLeaderMessage(errorMessage(error));
    }
  }

  async function loadFinancialQuality(current: Evaluation): Promise<FinancialQuality> {
    if (financialQuality?.run_id === current.run_id) return financialQuality;
    const response = await authFetch(
      `${API_BASE}/screener/evaluations/${current.run_id}/financial-quality`,
    );
    const body = (await response.json().catch(() => ({}))) as
      | FinancialQuality
      | { detail?: string };
    if (!response.ok) {
      throw new Error("detail" in body ? body.detail : "财报证据读取失败");
    }
    const next = body as FinancialQuality;
    setFinancialQuality(next);
    return next;
  }

  async function showFinancialQuality() {
    if (!evaluation) return;
    setResultView("financial");
    if (financialQuality?.run_id === evaluation.run_id || financialLoading) return;
    setFinancialLoading(true);
    setFinancialMessage("正在核对候选池的财报历史时点与估值快照");
    try {
      await loadFinancialQuality(evaluation);
      setFinancialMessage("");
    } catch (error: unknown) {
      setFinancialMessage(errorMessage(error));
    } finally {
      setFinancialLoading(false);
    }
  }

  async function loadAiReviewStatus(current: Evaluation): Promise<AiReviewAttempt> {
    const response = await authFetch(
      `${API_BASE}/screener/evaluations/${current.run_id}/ai-review/status`,
    );
    const body = (await response.json().catch(() => ({}))) as AiReviewAttempt | ApiErrorBody;
    if (!response.ok) {
      throw new Error(apiErrorMessage("detail" in body ? body : {}, "AI复核运行状态读取失败"));
    }
    const next = body as AiReviewAttempt;
    setAiReviewAttempt(next);
    setAiReviewElapsedSeconds(next.elapsed_seconds);
    return next;
  }

  async function loadAiReviewResult(current: Evaluation): Promise<AiCandidateReview> {
    const response = await authFetch(
      `${API_BASE}/screener/evaluations/${current.run_id}/ai-review`,
    );
    const body = (await response.json().catch(() => ({}))) as
      | AiCandidateReview
      | ApiErrorBody;
    if (!response.ok) {
      throw new Error(apiErrorMessage("detail" in body ? body : {}, "AI复核结果读取失败"));
    }
    const next = body as AiCandidateReview;
    setAiReview(next);
    setAiReviewTarget(next.target_count);
    return next;
  }

  async function showAiReview() {
    if (!evaluation) return;
    setResultView("ai_review");
    if (aiReviewLoading) return;
    setAiReviewLoading(true);
    setAiReviewMessage("正在读取当前候选池的AI二次复核运行状态");
    try {
      const attempt = await loadAiReviewStatus(evaluation);
      if (attempt.status === "succeeded") {
        const next = await loadAiReviewResult(evaluation);
        setAiReviewMessage(
          attempt.reused
            ? `已复用等价冻结证据的复核结果 · 保留${next.retained_count}/${next.target_count}只`
            : "",
        );
      } else if (attempt.status === "failed") {
        setAiReview(undefined);
        setAiReviewMessage(
          `上次AI二次复核已失败 · ${attempt.error_message ?? "未形成有效结构化结果"} · 可重试当前候选池`,
        );
      } else if (attempt.status === "running") {
        setAiReview(undefined);
        setAiReviewMessage(
          `AI二次复核正在执行 · 已用时${attempt.elapsed_seconds}秒 · 请勿重复提交`,
        );
      } else {
        setAiReview(undefined);
        setAiReviewMessage("当前候选池尚未复核；点击“生成AI二次复核”后按冻结证据执行");
      }
    } catch (error: unknown) {
      setAiReviewMessage(errorMessage(error));
    } finally {
      setAiReviewLoading(false);
    }
  }

  async function generateAiReview(regenerate = false) {
    if (!evaluation || aiReviewBusy) return;
    setResultView("ai_review");
    setAiReviewLoading(true);
    setAiReview(undefined);
    setAiReviewStartedAt(Date.now());
    setAiReviewElapsedSeconds(0);
    setAiReviewMessage(
      `正在用冻结模型、趋势、行情、行业和基本面证据复核前20名，目标保留${aiReviewTarget}只`,
    );
    try {
      const response = await authFetch(
        `${API_BASE}/screener/evaluations/${evaluation.run_id}/ai-review`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ target_count: aiReviewTarget, regenerate }),
        },
      );
      const body = (await response.json().catch(() => ({}))) as
        | AiCandidateReview
        | ApiErrorBody;
      if (!response.ok) {
        throw new Error(apiErrorMessage("detail" in body ? body : {}, "AI二次复核执行失败"));
      }
      const next = body as AiCandidateReview;
      setAiReview(next);
      const attempt = await loadAiReviewStatus(evaluation);
      setAiReviewMessage(
        `${attempt.reused ? "等价证据复用完成" : "AI二次复核完成"} · 保留${next.retained_count}/${next.target_count}只 · 后端连续排名 · 复核指纹 ${next.output_hash.slice(0, 8)}`,
      );
    } catch (error: unknown) {
      const requestError = errorMessage(error);
      try {
        const attempt = await loadAiReviewStatus(evaluation);
        setAiReviewMessage(
          attempt.status === "failed"
            ? `AI二次复核已失败 · ${attempt.error_message ?? requestError} · 原始量化排名未改变，可重试当前候选池`
            : requestError,
        );
      } catch {
        setAiReviewMessage(requestError);
      }
    } finally {
      setAiReviewLoading(false);
      setAiReviewStartedAt(null);
    }
  }

  const vennTotals = evaluation?.venn_factors.map((code) => ({
    code,
    count: evaluation.venn_segments
      .filter((segment) => segment.membership.split("&").includes(code))
      .reduce((total, segment) => total + segment.count, 0),
  }));
  const allIntersection = evaluation?.venn_factors.length
    ? evaluation.venn_segments.find(
        (segment) =>
          segment.membership.split("&").length === evaluation.venn_factors.length,
      )?.count ?? 0
    : 0;
  const intersectionUniverseCount =
    evaluation?.funnel.find((stage) => stage.stage === "filters")?.count ?? 0;
  const aiReviewProgressPhase = aiReviewElapsedSeconds < 10
    ? "正在冻结并校验证据"
    : aiReviewElapsedSeconds < 30
      ? "当前AI模型正在比对候选证据"
      : aiReviewElapsedSeconds < 90
        ? "模型正在形成有序保留列表"
        : "正在执行结构校验与一次受控修复";

  return (
    <AppShell active="智能选股">
      <main className="screener-workspace institutional-workspace">
        <ResearchPageHeader
          showModelEvidence
          code="ALPHA ASSEMBLY WORKBENCH"
          title="智能选股"
          description="以目标LightGBM主排序、XGBoost独立核验和线性因子显式降级，形成可追溯研究候选池"
          status={configuration
            ? configuration.primary_model_state.active_for_ranking
              ? "主排序制品与统一快照已装载"
              : "统一快照已装载 · 主模型尚未发布"
            : "正在核验研究底座"}
          detail={
            configuration
              ? `截止 ${configuration.as_of_date} · 因子 ${configuration.factor_version} · 预处理 ${configuration.preprocessing_version}`
              : message
          }
          action={
            <button className="screener-header-button" onClick={evaluate} disabled={evaluationDisabled}>
              {industryLeaderBusy
                ? "生成Top10中"
                : loading
                  ? "计算中"
                  : activeTemplateBlocked
                    ? "研究未放行"
                  : activeTemplateCode === "industry_leader"
                    ? "生成Top10草稿"
                    : "生成研究候选"}
            </button>
          }
        />

        <nav className="screener-local-nav workspace-local-nav" aria-label="智能选股工作区导航">
          <a href="#selection-snapshot"><span>01</span><strong>快照与模型</strong></a>
          <a href="#assembly-workbench"><span>02</span><strong>模板与组装</strong></a>
          <a href="#candidate-results"><span>03</span><strong>候选与AI</strong></a>
          <a href="#evidence-diagnostics"><span>04</span><strong>证据诊断</strong></a>
        </nav>

        <section className="screener-command-grid" id="selection-snapshot" aria-label="智能选股一秒状态">
          <article className="is-primary">
            <span>当前工作口径</span>
            <strong>{evaluation ? `${evaluation.items.length} 只候选` : "研究候选池"}</strong>
            <p>{evaluation ? `运行 ${evaluation.run_id.slice(0, 8)} · 排名已冻结` : "等待执行当前配置，不构成买入清单"}</p>
          </article>
          <article>
            <span>统一研究截止</span>
            <strong>{configuration?.as_of_date ?? "—"}</strong>
            <p>{evaluation ? `因子日 ${evaluation.factor_trade_date}` : `快照 ${configuration?.snapshot_id ?? "尚未装载"}`}</p>
          </article>
          <article className={`is-model ${evaluation?.ranking_mode === "explicit_factor_fallback" || (!evaluation && !configuration?.primary_model_state.active_for_ranking) ? "is-warning" : "is-ready"}`}>
            <span>主排序模型</span>
            <strong>{evaluation
              ? modelDisplayName(evaluation.ranking_model)
              : configuration?.primary_model_state.active_for_ranking
                ? modelDisplayName(configuration.primary_model)
                : "LightGBM 研究候选"}</strong>
            <p>{evaluation
              ? `覆盖 ${(Number(evaluation.primary_model_coverage) * 100).toFixed(1)}% · ${evaluation.ranking_mode === "lightgbm_primary" ? "已发布主模型接管" : "整批显式降级"}`
              : configuration?.primary_model_state.active_for_ranking
                ? `已发布 ${configuration.primary_model_state.release_version ?? "固定制品"} · XGBoost独立核验`
                : `尚未发布主排序 · 执行时使用线性因子显式降级`}</p>
          </article>
          <article className={weightTotal > 0 ? "is-ready" : "is-warning"}>
            <span>因子组装</span>
            <strong>{factors.length} 项 / {weightTotal}%</strong>
            <p>MAD去极值 · Z-Score标准化{neutralized ? " · 市值中性化" : ""}</p>
          </article>
          <article className="is-manual">
            <span>执行边界</span>
            <strong>仅人工决策</strong>
            <p>硬门禁 {configuration?.mandatory_gates.length ?? 0} 项 · 自动买卖永久关闭</p>
          </article>
        </section>

        <section className="screener-flow" aria-label="智能选股工作流">
          {["01 股票池过滤", "02 模型排序", "03 候选冻结", "04 AI证据复核", "05 人工决策"].map(
            (step, index) => (
              <div key={step} className={index < 2 || (evaluation && index === 2) || (aiReview?.screener_run_id === evaluation?.run_id && index === 3) ? "is-active" : evaluation ? "is-next" : ""}>
                <span>{step.slice(0, 2)}</span>
                <strong>{step.slice(3)}</strong>
              </div>
            ),
          )}
        </section>

        {evaluation ? <section className={`screener-primary-model-status is-${evaluation.ranking_mode}`}>
          <div><span>PRIMARY RANKING MODEL</span><strong>{evaluation.ranking_mode === "lightgbm_primary" ? "LightGBM 主模型已启用" : "LightGBM 主模型已降级"}</strong></div>
          <div><span>覆盖率</span><strong>{(Number(evaluation.primary_model_coverage) * 100).toFixed(1)}%</strong></div>
          <p>{evaluation.ranking_fallback_reason ?? "XGBoost与线性因子仅提供辅助核验；任何评分都不自动触发买卖。"}</p>
        </section> : null}

        {evaluation?.market_regime.status === "ready" ? (
          <section className="screener-live-observation-status">
            <div>
              <span>LIVE OBSERVATION · {evaluation.market_regime.trade_date}</span>
              <strong>{evaluation.market_regime.regime_label}</strong>
            </div>
            <p>
              上涨家数占比 {(Number(evaluation.market_regime.advancing_share) * 100).toFixed(1)}%
              {` · ${evaluation.operational_stage === "live_observation" ? "实战观察中" : "可人工实操"}`}
              {" · 不等待20日 · 不以正收益作为人工放行条件"}
            </p>
          </section>
        ) : null}

        <div className="screener-zone-heading" id="assembly-workbench">
          <div><span>02 · ALPHA ASSEMBLY</span><h2>模板选择与候选组装</h2></div>
          <p>先固定股票池与硬门禁，再配置因子方向；主模型只有完整覆盖过滤池时才接管排名。</p>
        </div>

        <section className="screener-template-section">
          <div className="screener-section-heading">
            <div><span>TEMPLATES</span><h2>经典研究模板</h2></div>
            <p>模板约束研究范围，LightGBM继续负责池内主排序</p>
          </div>
          <div className="screener-template-filters" role="tablist" aria-label="按研究状态筛选模板">
            {([
              ["all", "全部"],
              ["available", "可人工实操"],
              ["research_only", "实战观察"],
              ["blocked", "研究未放行"],
            ] as const).map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={templateView === value}
                className={templateView === value ? "is-selected" : ""}
                onClick={() => setTemplateView(value)}
              >
                <span>{label}</span>
                <strong>{templateCounts[value]}</strong>
              </button>
            ))}
          </div>
          <div className="screener-template-grid">
            {visibleTemplates.map((template) => (
              <button
                key={template.template_code}
                className={`screener-template-card is-${template.availability} ${activeTemplateCode === template.template_code ? "is-selected" : ""}`}
                disabled={template.availability === "blocked"}
                onClick={() => applyTemplate(template)}
                title={template.boundary}
              >
                <div className="screener-template-card-head">
                  <span>{template.operational_stage === "refresh_required" ? "策略已放行 · 证据待刷新" : template.release_plan === "next" ? `第 ${template.release_sequence} 放行 · 下一项` : template.release_plan === "final" ? "最终放行序列" : template.availability === "available" ? "可人工实操" : template.availability === "research_only" ? "实战观察中" : "研究未放行"}</span>
                  <em>{template.holding_period}</em>
                </div>
                <strong>{template.name}</strong>
                <div className="screener-template-meta">
                  <span>{template.style === "offensive" ? "进攻" : template.style === "defensive" ? "防守" : template.style === "core" ? "核心" : "均衡"}</span>
                  {template.core_evidence.slice(0, 3).map((evidence) => <span key={evidence}>{evidence}</span>)}
                </div>
                <p>{template.description}</p>
                <small><b>门禁</b>{template.gate_summary}</small>
              </button>
            ))}
          </div>
        </section>

        {activeTemplateCode === "industry_leader" ? (
          displayedIndustryLeader ? (
            <section className="screener-industry-leader-workbench" id="industry-leader-workbench">
            <header>
              <div>
                <span>02A · INDUSTRY LEADER OBSERVATION</span>
                <h2>行业龙头Top10周度观察池</h2>
                <p>每个SW2021一级行业固定10只、一个行业一页；新周度名单只有人工确认后才替换当前批次。</p>
              </div>
              <div className="screener-industry-leader-actions">
                <button className={industryLeaderView === "active" ? "is-selected" : ""} onClick={() => setIndustryLeaderView("active")} type="button">当前生效</button>
                <button className={industryLeaderView === "draft" ? "is-selected" : ""} disabled={!industryLeaderDraft} onClick={() => setIndustryLeaderView("draft")} type="button">本周草稿</button>
                <select aria-label="选择一级行业" onChange={(event) => setIndustryFilter(event.target.value)} value={resolvedIndustry}>
                  {industryNames.map((name) => <option key={name} value={name}>{name}</option>)}
                </select>
                <button disabled={industryLeaderBusy} onClick={() => void refreshIndustryLeader()} type="button">
                  {industryLeaderBusy ? "正在生成" : "生成本周Top10草稿"}
                </button>
                {industryLeaderView === "draft" && industryLeaderDraft ? (
                  <button disabled={industryLeaderBusy} onClick={() => void activateIndustryLeaderDraft()} type="button">人工确认启用</button>
                ) : null}
              </div>
            </header>
            <div className="screener-industry-leader-summary">
              <div><span>批次状态</span><strong>{displayedIndustryLeader.lifecycle_status === "active" ? "当前生效" : "待人工确认"}</strong><em>周起始 {displayedIndustryLeader.effective_week_start ?? "—"}</em></div>
              <div><span>研究截止</span><strong>{displayedIndustryLeader.as_of_date}</strong><em>信号可用 {displayedIndustryLeader.signal_available_date}</em></div>
              <div><span>覆盖范围</span><strong>{displayedIndustryLeader.scored_count.toLocaleString()}/{displayedIndustryLeader.universe_count.toLocaleString()}</strong><em>{displayedIndustryLeader.industry_count}个一级行业</em></div>
              <div><span>当前行业</span><strong>{resolvedIndustry}</strong><em>第{industryPageIndex + 1}/{industryNames.length}页 · 固定{displayedPerIndustry}只</em></div>
              <div><span>周度变化</span><strong>{displayedIndustryLeader.weekly_comparison.entered_count ?? 0}进 / {displayedIndustryLeader.weekly_comparison.exited_count ?? 0}出</strong><em>保留 {displayedIndustryLeader.weekly_comparison.retained_count ?? displayedIndustryLeader.leaders.length}只</em></div>
              <div><span>人工成交</span><strong>{displayedIndustryLeader.manual_performance.direct_fill_count ?? 0}</strong><em>当前持有{displayedIndustryLeader.manual_performance.open_security_count ?? 0}只</em></div>
              <div><span>归因盈亏</span><strong>{formatNumber(displayedIndustryLeader.manual_performance.realized_pnl_cny ?? "0")}元</strong><em>浮动 {formatNumber(displayedIndustryLeader.manual_performance.unrealized_pnl_cny ?? "0")}元</em></div>
            </div>
            {industryLeaderMessage ? <p className="screener-industry-leader-message">{industryLeaderMessage}</p> : null}
            <div className="screener-industry-leader-pagination">
              <button disabled={industryPageIndex <= 0} onClick={() => setIndustryFilter(industryNames[industryPageIndex - 1] ?? resolvedIndustry)} type="button">上一行业</button>
              <span>{resolvedIndustry} · {displayedPerIndustry}只/页</span>
              <button disabled={industryPageIndex >= industryNames.length - 1} onClick={() => setIndustryFilter(industryNames[industryPageIndex + 1] ?? resolvedIndustry)} type="button">下一行业</button>
            </div>
            <div className="screener-industry-leader-table">
              <div className="is-header"><span>行业排名 / 证券</span><span>综合分</span><span>规模分位</span><span>盈利分位</span><span>流动性分位</span><span>20日龙虎榜</span><span>{currentBrokerRecommendationLabel()}</span><span>研究操作</span></div>
              {visibleIndustryLeaders.map((item) => (
                <div key={`${item.industry_l1_code}-${item.ts_code}`}>
                  <span><b>{String(item.industry_rank).padStart(2, "0")}</b><strong>{item.name}</strong><small>{item.ts_code} · {item.industry_l1_name}{displayedIndustryLeader.lifecycle_status === "draft" ? ` · ${displayedIndustryLeader.weekly_comparison.previous_ranks?.[item.ts_code] ? `上周${displayedIndustryLeader.weekly_comparison.previous_ranks[item.ts_code]}名` : "新进入"}` : ""}</small></span>
                  <span className="score">{Number(item.composite_score).toFixed(1)}</span>
                  <span>{Number(item.scale_percentile).toFixed(1)}%</span>
                  <span>{Number(item.profitability_percentile).toFixed(1)}%<small>ROE {Number(item.roe).toFixed(2)}%</small></span>
                  <span>{Number(item.liquidity_percentile).toFixed(1)}%</span>
                  <span className="evidence" title={industryLeaderDragonTigerTitle(item)}>{industryLeaderDragonTigerText(item)}<small>截至{displayedIndustryLeader.signal_available_date}</small></span>
                  <span className="evidence" title={industryLeaderBrokerTitle(item)}>{industryLeaderBrokerText(item)}<small>{item.broker_recommendation_month?.slice(0, 7) ?? "证据待核验"}</small></span>
                  <span className="actions">
                    <button onClick={() => setSelection({ ts_code: item.ts_code, name: item.name, industry: item.industry_l1_name })} type="button">完整证据</button>
                    <button disabled={displayedIndustryLeader.lifecycle_status !== "active"} onClick={() => setLeaderTrade(item)} type="button">{displayedIndustryLeader.lifecycle_status === "active" ? "人工门禁" : "启用后门禁"}</button>
                  </span>
                </div>
              ))}
            </div>
            <footer>
              <span>批次 {displayedIndustryLeader.id.slice(0, 8)} · {displayedIndustryLeader.observation_version}</span>
              <strong>{displayedIndustryLeader.manual_performance.boundary ?? "研究观察不构成买卖指令"}</strong>
            </footer>
            </section>
          ) : (
            <section className="screener-empty-state" id="industry-leader-workbench">
              <span>INDUSTRY LEADER · TOP10 WEEKLY</span>
              <h2>行业龙头观察池尚未生成</h2>
              <p>{industryLeaderMessage || "请生成每行业Top10周度草稿；人工确认后才成为当前生效名单。"}</p>
              <button disabled={industryLeaderBusy} onClick={() => void refreshIndustryLeader()} type="button">
                {industryLeaderBusy ? "正在生成Top10" : "生成本周Top10草稿"}
              </button>
            </section>
          )
        ) : null}

        {activeTemplateCode !== "industry_leader" ? <>
          <section className="screener-builder-grid">
          <article className="screener-panel screener-filter-panel">
            <div className="screener-panel-title"><span>UNIVERSE</span><h2>条件过滤漏斗</h2></div>
            <div className="screener-gate-list">
              {(configuration?.mandatory_gates ?? []).map((gate) => <span key={gate}>✓ {gate}</span>)}
            </div>
            <div className="screener-form-grid">
              <label>最少上市交易日<input type="number" min="20" value={filters.minimum_listing_trade_days} onChange={(event) => updateFilter("minimum_listing_trade_days", Number(event.target.value))} /></label>
              <label>最低成交额（亿元）<input type="number" min="0" step="0.1" value={filters.minimum_amount_yi ?? ""} onChange={(event) => updateFilter("minimum_amount_yi", numeric(event.target.value))} /></label>
              <label>最小市值（亿元）<input type="number" min="0" value={filters.minimum_market_value_yi ?? ""} onChange={(event) => updateFilter("minimum_market_value_yi", numeric(event.target.value))} placeholder="不限制" /></label>
              <label>最大市值（亿元）<input type="number" min="0" value={filters.maximum_market_value_yi ?? ""} onChange={(event) => updateFilter("maximum_market_value_yi", numeric(event.target.value))} placeholder="不限制" /></label>
              <label>最大 PE TTM<input type="number" min="0" value={filters.maximum_pe_ttm ?? ""} onChange={(event) => updateFilter("maximum_pe_ttm", numeric(event.target.value))} placeholder="不限制" /></label>
              <label>最低股息率 TTM（%）<input type="number" min="0" step="0.1" value={filters.minimum_dividend_yield_ttm ?? ""} onChange={(event) => updateFilter("minimum_dividend_yield_ttm", numeric(event.target.value))} placeholder="不限制" /></label>
            </div>
            <div className="screener-exchanges">
              <small>交易所范围</small>
              {(["SH", "SZ", "BJ"] as const).map((exchange) => (
                <button
                  key={exchange}
                  className={filters.exchanges.includes(exchange) ? "is-selected" : ""}
                  onClick={() => {
                    const next = filters.exchanges.includes(exchange)
                      ? filters.exchanges.filter((item) => item !== exchange)
                      : [...filters.exchanges, exchange];
                    if (next.length) updateFilter("exchanges", next);
                  }}
                >{exchange}</button>
              ))}
            </div>
          </article>

          <article className="screener-panel screener-factor-panel">
            <div className="screener-panel-title">
              <div><span>SCORING ENGINE</span><h2>多因子合成器</h2></div>
              <strong className={weightTotal === 100 ? "is-balanced" : ""}>原始权重 {weightTotal}%</strong>
            </div>
            <div className="screener-normalization-banner">
              <strong>LightGBM 主排序 · XGBoost / 线性因子辅助</strong>
              <span>MAD 去极值 → Z-Score 标准化 · 用于模型输入、解释和显式降级</span>
            </div>
            <div className="screener-shareholder-boundary">
              <div>
                <strong>股东结构候选因子</strong>
                <span>
                  {shareholderReadiness
                    ? `户数覆盖 ${shareholderReadiness.number_security_count}/${shareholderReadiness.universe_count} · 流通股东覆盖 ${shareholderReadiness.float_holder_security_count}/${shareholderReadiness.universe_count}`
                    : "正在核验公告时点覆盖"}
                </span>
              </div>
              <div>
                <b>生产权重 0%</b>
                <em>研究上限 {shareholderReadiness ? `${Math.round(shareholderReadiness.research_weight_ceiling * 100)}%` : "20%"}</em>
              </div>
              <small>
                默认关闭；完成全市场覆盖、分层收益、IC 与样本外稳定性验证后，才允许进入合成器。
              </small>
            </div>
            <div className="screener-factor-list">
              {(configuration?.factors ?? []).map((definition) => {
                const selected = factors.find((item) => item.factor_code === definition.factor_code);
                return (
                  <div key={definition.factor_code} className={selected ? "is-selected" : ""}>
                    <button className="screener-factor-check" onClick={() => toggleFactor(definition.factor_code)} aria-label={`选择${definition.factor_name}`}>{selected ? "✓" : "+"}</button>
                    <div className="screener-factor-copy"><strong>{definition.factor_name}</strong><span>{definition.factor_code} · {definition.version}</span><em>{definition.governance_note}</em></div>
                    {selected ? <>
                      <label>权重<input type="number" min="1" max="100" value={selected.weight} onChange={(event) => updateFactor(definition.factor_code, { weight: Math.max(1, Number(event.target.value)) })} /></label>
                      <select value={selected.orientation} onChange={(event) => updateFactor(definition.factor_code, { orientation: event.target.value as "high" | "low" })} aria-label={`${definition.factor_name}方向`}><option value="high">高暴露优先</option><option value="low">低暴露优先</option></select>
                    </> : <span className="screener-factor-off">未参与</span>}
                  </div>
                );
              })}
            </div>
            <div className="screener-engine-controls">
              <button className={neutralized ? "is-selected" : ""} onClick={() => { setNeutralized((value) => !value); setEvaluation(undefined); }} title="当前仅支持市值中性化；历史行业分类契约完成后再开放行业中性化"><span>市值中性化</span><strong>{neutralized ? "已启用" : "未启用"}</strong></button>
              <label>候选数量<select value={resultLimit} onChange={(event) => setResultLimit(Number(event.target.value))}><option value="20">20</option><option value="50">50</option><option value="100">100</option><option value="200">200</option></select></label>
              <button className="screener-run-button" onClick={evaluate} disabled={evaluationDisabled}>
                {loading ? "正在计算" : activeTemplateBlocked ? "研究未放行" : "生成候选池 →"}
              </button>
            </div>
          </article>
          </section>

          <section className={`screener-message ${evaluation ? "is-success" : ""}`}><span>{evaluation ? "✓" : "i"}</span><strong>{message}</strong></section>

        {evaluation ? <div className="screener-evaluation-workspace">
          <section className="screener-panel screener-funnel-panel">
            <div className="screener-panel-title"><div><span>SELECTION FUNNEL</span><h2>筛选过程与损耗</h2></div><em>因子日 {evaluation.factor_trade_date} · 最早可用 {evaluation.signal_available_date ?? "—"}</em></div>
            <div className="screener-funnel">
              {evaluation.funnel.map((stage, index) => (
                <div className={index === evaluation.funnel.length - 1 ? "is-final" : ""} key={stage.stage} style={{ "--funnel-width": `${Math.max(18, 100 - index * 13)}%` } as CSSProperties}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <strong>{stage.count.toLocaleString()}</strong>
                  <em>{stage.label}</em>
                  <small>{stage.removed_count ? <>本阶段剔除 <b>{stage.removed_count.toLocaleString()}</b></> : "输入全集"}</small>
                </div>
              ))}
            </div>
          </section>

          <div className="screener-zone-heading screener-diagnostic-heading" id="evidence-diagnostics">
            <div><span>04 · EVIDENCE DIAGNOSTICS</span><h2>候选池结构与模型证据</h2></div>
            <p>解释候选为何形成以及风险集中在哪里；诊断指标不替代收益回测和人工判断。</p>
          </div>

          <section className="screener-insight-grid">
            <article className="screener-panel screener-venn-panel">
              <div className="screener-panel-title"><div><span>INTERSECTION</span><h2>因子方向交叉诊断</h2></div><em>诊断池 {intersectionUniverseCount.toLocaleString()} 只</em></div>
              <div className="screener-venn">
                {(vennTotals ?? []).map((item, index) => <div key={item.code} className={`venn-${index + 1}`}><strong>{item.count}</strong><span>{definitionByCode.get(item.code)?.factor_name ?? item.code}</span></div>)}
                <b>{allIntersection}<small>三项同向暴露</small></b>
              </div>
              <div className="screener-intersection-summary"><span>诊断池 <strong>{intersectionUniverseCount.toLocaleString()}</strong></span><span>三项同向 <strong>{allIntersection.toLocaleString()}</strong></span><span>排名输出 <strong>{evaluation.items.length.toLocaleString()}</strong></span></div>
              <p>交集是在过滤池中统计方向调整后的标准化暴露 ≥ 0，仅用于诊断因子一致性；最终候选按综合得分取 Top {evaluation.items.length}，不要求每项因子均为正。</p>
            </article>

            <article className="screener-panel screener-profile-panel">
              <div className="screener-panel-title"><span>POOL PROFILE</span><h2>候选池画像</h2></div>
              <div className="screener-profile-metrics">
                <div><span>行业覆盖</span><strong>{evaluation.profile.industry_count}</strong></div>
                <div><span>最大行业</span><strong>{evaluation.profile.top_industry ?? "—"}</strong><em>{evaluation.profile.top_industry_share === null ? "—" : `${(evaluation.profile.top_industry_share * 100).toFixed(1)}%`}</em></div>
                <div><span>市值中位数</span><strong>{formatNumber(evaluation.profile.median_market_value_yi)} 亿</strong></div>
                <div><span>PE 中位数</span><strong>{formatNumber(evaluation.profile.median_pe_ttm)}</strong></div>
              </div>
              <div className="screener-style-tags">{evaluation.profile.style_labels.map((label) => <span key={label}>{label}</span>)}</div>
              <div className="screener-exposure-bars">
                {Object.entries(evaluation.profile.average_factor_exposures).map(([code, value]) => <div key={code}><span>{definitionByCode.get(code as FactorCode)?.factor_name ?? code}</span><i><b style={{ width: `${Math.min(100, Math.abs(value) * 35 + 8)}%` }} /></i><strong>{value > 0 ? "+" : ""}{value.toFixed(2)}σ</strong></div>)}
              </div>
            </article>

            <article className="screener-panel screener-attribution-panel">
              <div className="screener-panel-title"><span>RESEARCH PROXY</span><h2>因子贡献预览</h2></div>
              <div className="screener-attribution-list">
                {evaluation.attribution.map((item) => {
                  const value = item.weighted_rank_ic_proxy;
                  return <div key={item.factor_code}><span>{item.factor_name}</span><i><b className={value !== null && value < 0 ? "is-negative" : ""} style={{ width: `${value === null ? 0 : Math.min(100, Math.abs(value) * 900)}%` }} /></i><strong>{value === null ? "证据不足" : `${value >= 0 ? "+" : ""}${value.toFixed(4)}`}</strong><small>{item.observation_count} 期</small></div>;
                })}
              </div>
              <p>加权 RankIC 研究代理，仅说明历史横截面关系，不是组合收益归因。</p>
            </article>
          </section>

          <section className="screener-panel screener-results-panel" id="candidate-results">
            <div className="screener-panel-title screener-results-heading">
              <div>
                <span>03 · RANKED UNIVERSE</span>
                <h2>{resultView === "ranking" ? "候选证券排名" : resultView === "ai_review" ? "AI二次证据复核" : "财报与质量核验"}</h2>
                {resultView === "ranking" && evaluationQuoteBatch ? (
                  <small className="screener-live-quote-status" data-state={evaluationQuoteBatch.status}>
                    目标行情 {evaluationQuoteBatch.received_count}/{evaluationQuoteBatch.requested_count}
                    {' · '}{evaluationQuoteBatch.session === "open" ? "每60秒读取一次服务端证据" : "最新快照"}
                    {' · '}本分钟最新{evaluationQuoteBatch.realtime_count} / 分钟缓存{evaluationQuoteBatch.delayed_count}
                    {evaluationQuoteBatch.unverified_count || evaluationQuoteBatch.stale_count
                      ? ` / 待核验${evaluationQuoteBatch.unverified_count + evaluationQuoteBatch.stale_count}`
                      : ""}
                  </small>
                ) : null}
              </div>
              <div className="screener-result-actions">
                <div className="screener-result-tabs" role="tablist" aria-label="候选证券结果视图">
                  <button className={resultView === "ranking" ? "is-active" : ""} onClick={() => setResultView("ranking")} role="tab">候选排名</button>
                  <button className={resultView === "ai_review" ? "is-active" : ""} onClick={showAiReview} role="tab">AI二次复核</button>
                  <button className={resultView === "financial" ? "is-active" : ""} onClick={showFinancialQuality} role="tab">财报与质量</button>
                </div>
                <div className="screener-ai-review-controls">
                  <label>AI保留
                    <select value={aiReviewTarget} onChange={(event) => setAiReviewTarget(Number(event.target.value))} disabled={aiReviewBusy}>
                      {[5, 6, 7, 8, 9, 10].map((value) => <option key={value} value={value}>{value}只</option>)}
                    </select>
                  </label>
                  <button onClick={() => generateAiReview(Boolean(aiReview && aiReview.screener_run_id === evaluation.run_id && aiReview.target_count === aiReviewTarget))} disabled={aiReviewBusy}>
                    {aiReviewBusy ? `复核中 ${aiReviewElapsedSeconds}s` : aiReviewAttempt?.status === "failed" ? "重试当前候选池" : aiReview?.screener_run_id === evaluation.run_id ? "重新复核" : "生成AI二次复核"}
                  </button>
                </div>
              </div>
            </div>
            {resultView === "ranking" ? <>
              <div className="screener-results-table">
                <div className="is-header"><span>排名 / 证券</span><span>行业</span><span>LightGBM主分位</span><span>实时价 / 涨跌幅</span><span>市值 / PE</span><span>股东户数变化</span><span>20日龙虎榜</span><span>{currentBrokerRecommendationLabel()}</span><span>辅助模型证据</span></div>
                {evaluation.items.map((item) => {
                  const liveQuote = evaluationQuotes.get(item.ts_code);
                  const change = liveQuote?.pct_change ?? item.pct_change;
                  return (
                  <button key={item.ts_code} onClick={() => setSelection({ ts_code: item.ts_code, name: item.name, industry: item.industry ?? "未分类" })}>
                    <span><b>{String(item.rank).padStart(2, "0")}</b><strong>{item.name}</strong><small>{item.ts_code}</small></span>
                    <span>{item.industry ?? "未分类"}</span>
                    <span className="score">{item.primary_model_score === null ? `降级 ${item.auxiliary_factor_score >= 0 ? "+" : ""}${item.auxiliary_factor_score.toFixed(4)}` : `${item.primary_model_score.toFixed(1)}%`}</span>
                    <span className={Number(change) >= 0 ? "is-up" : "is-down"}>
                      {liveQuote ? formatNumber(liveQuote.price) : formatNumber(item.close)}
                      <small>{change === null ? "—" : `${Number(change) >= 0 ? "+" : ""}${formatNumber(change)}%`}{liveQuote ? ` · ${targetQuoteFreshnessLabel(liveQuote)}` : " · 收盘"}</small>
                    </span>
                    <span>{formatNumber(item.total_market_value_yi)} 亿<small>PE {formatNumber(item.pe_ttm)}</small></span>
                    <span className={`market-evidence is-${shareholderCountTone(item)}`} title={shareholderCountTitle(item)}>{shareholderCountText(item)}<small>{shareholderCountMeta(item)}</small></span>
                    <span className={`market-evidence is-${item.dragon_tiger_status ?? "uncovered"}`} title={dragonTigerTitle(item)}>{dragonTigerText(item)}<small>{item.dragon_tiger_latest_date ? `最新 ${item.dragon_tiger_latest_date.slice(5)}` : "去重交易日"}</small></span>
                    <span className={`market-evidence is-${item.broker_recommendation_status ?? "uncovered"}`} title={brokerRecommendationTitle(item)}>{brokerRecommendationText(item)}<small>{item.broker_recommendation_month?.slice(0, 7) ?? "时点受控"}</small></span>
                    <span className="contributions">
                      {item.observation_signals.length > 0 ? <em title={item.observation_signals.join("；")}>{item.observation_signals[0]}</em> : null}
                      {item.challenger_scores?.multi_horizon ? <em className={`is-${item.challenger_scores.multi_horizon.code}`} title={`${item.challenger_scores.multi_horizon.explanation} · 5日 ${item.challenger_scores.multi_horizon.percentiles["5d"]?.toFixed(1) ?? "—"}% / 20日 ${item.challenger_scores.multi_horizon.percentiles["20d"]?.toFixed(1) ?? "—"}% / 60日 ${item.challenger_scores.multi_horizon.percentiles["60d"]?.toFixed(1) ?? "—"}%`}>{item.challenger_scores.multi_horizon.label}</em> : null}
                      <em>因子 {item.auxiliary_factor_score >= 0 ? "+" : ""}{item.auxiliary_factor_score.toFixed(3)}</em>
                      {item.challenger_scores?.algorithms?.xgboost_ranker ? <em>XGBoost {Number(item.challenger_scores.algorithms.xgboost_ranker.universe_percentile).toFixed(1)}%</em> : <em>XGBoost —</em>}
                    </span>
                  </button>
                );})}
              </div>
              <footer><span>快照 {evaluation.snapshot_id} · {evaluation.ranking_policy_version}</span><strong>{evaluation.ranking_fallback_reason ?? evaluation.result_boundary}</strong></footer>
            </> : resultView === "ai_review" ? <>
              {aiReviewBusy ? <div className="screener-ai-review-progress" role="status" aria-live="polite"><strong>{aiReviewProgressPhase}</strong><span>已用时 {aiReviewElapsedSeconds} 秒 · 原始量化排名保持冻结 · 请勿重复提交</span><i><b style={{ width: `${Math.min(92, 12 + aiReviewElapsedSeconds * 0.75)}%` }} /></i></div> : null}
              {aiReviewMessage ? <div className={`screener-ai-review-message ${aiReview ? "is-ready" : aiReviewAttempt?.status === "failed" ? "is-error" : ""}`}>{aiReviewMessage}</div> : null}
              {aiReview ? <>
                <div className="screener-ai-review-summary">
                  <div><span>量化输入池</span><strong>{aiReview.source_candidate_count}</strong><small>只读取原排名前20</small></div>
                  <div><span>AI保留</span><strong>{aiReview.retained_count}/{aiReview.target_count}</strong><small>人工核验优先级</small></div>
                  <div><span>调用模型</span><strong>{aiReview.model_id}</strong><small>{aiReview.prompt_version} · 最多1次契约修复</small></div>
                  <div><span>政策证据</span><strong className={`is-${aiReview.policy_evidence_status}`}>{aiReview.policy_evidence_status === "available" ? "已接入" : aiReview.policy_evidence_status === "partial" ? "部分可用" : "不可用"}</strong><small>不允许模型自行推断</small></div>
                  <div><span>证据截止</span><strong>{aiReview.factor_trade_date}</strong><small>运行 {aiReview.id.slice(0, 8)}</small></div>
                </div>
                <div className="screener-ai-review-boundary">
                  <div><strong>复核摘要</strong><span>{aiReview.summary}</span></div>
                  <div><strong>近期稳定性</strong><span>{aiReview.reliability.gate_passed ? "稳定性门禁通过" : aiReview.reliability.status === "degraded" ? "降级观察" : "样本积累中"} · 当前版本近{aiReview.reliability.sample_size}次成功 {aiReview.reliability.succeeded_count} 次 · 门槛≥{aiReview.reliability.minimum_sample_size}次且成功率≥{Number(aiReview.reliability.target_success_ratio) * 100}%{aiReview.reliability.last_error ? ` · 最近失败：${aiReview.reliability.last_error}` : ""}</span></div>
                  <div><strong>真实边界</strong><span>{aiReview.result_boundary}</span></div>
                </div>
                <div className="screener-results-table screener-ai-review-table">
                  <div className="is-header"><span>复核 / 原排名</span><span>结论</span><span>正向证据</span><span>负向与冲突</span><span>缺失证据</span><span>理由 / 引用</span></div>
                  {aiReview.items.map((item) => (
                    <button className={`is-${item.decision}`} key={item.ts_code} onClick={() => setSelection({ ts_code: item.ts_code, name: item.name, industry: item.industry ?? "未分类" })}>
                      <span><b>{item.review_rank === null ? "—" : String(item.review_rank).padStart(2, "0")}</b><strong>{item.name}</strong><small>{item.ts_code} · 原排名 {item.original_rank}</small></span>
                      <span className="ai-review-verdict"><em className={`is-${item.decision}`}>{AI_REVIEW_DECISION_LABELS[item.decision]}</em><small>{AI_REVIEW_CONFIDENCE_LABELS[item.confidence]} · {item.industry ?? "未分类"}</small></span>
                      <span>{item.positive_evidence.slice(0, 2).map((value) => <small key={value}>+ {value}</small>)}{item.positive_evidence.length === 0 ? <small>未形成正向共识</small> : null}</span>
                      <span>{[...item.negative_evidence, ...item.conflicts].slice(0, 2).map((value) => <small className="is-risk" key={value}>· {value}</small>)}{item.negative_evidence.length + item.conflicts.length === 0 ? <small>未记录显著冲突</small> : null}</span>
                      <span>{item.missing_evidence.slice(0, 2).map((value) => <small className="is-missing" key={value}>· {value}</small>)}{item.missing_evidence.length === 0 ? <small>关键证据已覆盖</small> : null}</span>
                      <span className="ai-review-rationale">{item.rationale}<small>{item.evidence_references.slice(0, 3).join(" · ")}</small></span>
                    </button>
                  ))}
                </div>
                <footer><span>候选 {aiReview.candidate_fingerprint?.slice(0, 12) ?? "旧版未记录"} · 输入 {aiReview.evidence_hash.slice(0, 12)} · 输出 {aiReview.output_hash.slice(0, 12)}{aiReview.reused_from_review_id ? " · 等价证据复用" : ""}</span><strong>公开证券数据无需脱敏；凭据、账户、持仓、订单和成交未发送给模型。</strong></footer>
              </> : aiReviewAttempt?.status === "failed" && !aiReviewBusy ? <div className="screener-ai-review-empty is-error"><strong>本次复核未形成可用结果</strong><span>{aiReviewAttempt.error_message ?? "模型输出未通过本地证据契约"}。原始候选排名未改变，可点击“重试当前候选池”。</span></div> : !aiReviewBusy ? <div className="screener-ai-review-empty"><strong>尚未生成AI二次复核</strong><span>量化排名保持不变。点击上方按钮后，受控AI只依据当前候选池的冻结、可追溯证据执行一次按需复核。</span></div> : null}
            </> : <>
              {financialLoading ? <div className="screener-financial-loading">正在读取受控财报证据…</div> : null}
              {financialMessage ? <div className="screener-financial-loading is-error">{financialMessage}</div> : null}
              {financialQuality ? <>
                <div className="screener-financial-summary">
                  <div><span>候选证券</span><strong>{financialQuality.total_count}</strong><small>运行绑定</small></div>
                  <div><span>财报覆盖</span><strong>{financialQuality.accounting_coverage_count}/{financialQuality.total_count}</strong><small>公告日在截止日前</small></div>
                  <div><span>估值覆盖</span><strong>{financialQuality.valuation_coverage_count}/{financialQuality.total_count}</strong><small>因子日快照</small></div>
                  <div><span>研究截止</span><strong>{financialQuality.as_of_date}</strong><small>因子日 {financialQuality.factor_trade_date}</small></div>
                </div>
                {financialQuality.accounting_coverage_count === 0 ? <div className="screener-financial-notice"><strong>财务报表尚未规范化入库</strong><span>当前仅展示真实估值快照；营收、利润、现金流、ROE等字段保持“未接入”，不会以零值或模拟数据补齐。</span></div> : null}
                <div className="screener-results-table screener-financial-table">
                  <div className="is-header"><span>排名 / 证券</span><span>报告时点</span><span>营收 / 同比</span><span>归母净利 / 同比</span><span>ROE / 现金质量</span><span>估值 / 核验</span></div>
                  {financialQuality.items.map((item) => (
                    <button key={item.ts_code} onClick={() => setSelection({ ts_code: item.ts_code, name: item.name, industry: item.industry ?? "未分类" })}>
                      <span><b>{String(item.rank).padStart(2, "0")}</b><strong>{item.name}</strong><small>{item.ts_code} · {item.industry ?? "未分类"}</small></span>
                      <span>{item.report_period ?? "未接入"}<small>{item.announcement_date ? `公告 ${item.announcement_date}` : "公告日未入库"}</small></span>
                      <span>{formatYi(item.revenue)}<small>同比 {item.revenue_yoy === null ? "—" : `${formatNumber(item.revenue_yoy)}%`}</small></span>
                      <span>{formatYi(item.net_profit_parent)}<small>同比 {item.net_profit_parent_yoy === null ? "—" : `${formatNumber(item.net_profit_parent_yoy)}%`}</small></span>
                      <span>{item.roe === null ? "—" : `${formatNumber(item.roe)}%`}<small>现金/净利 {formatNumber(item.operating_cash_flow_to_net_profit)}</small></span>
                      <span className="financial-verdict"><em className={`is-${item.data_status}`}>{FINANCIAL_STATUS_LABELS[item.data_status]}</em><small>PE {formatNumber(item.pe_ttm)} · PB {formatNumber(item.pb)} · 股息 {item.dividend_yield_ttm === null ? "—" : `${formatNumber(item.dividend_yield_ttm)}%`}</small>{item.risk_flags.slice(0, 1).map((flag) => <small className="is-risk" key={flag}>{flag}</small>)}</span>
                    </button>
                  ))}
                </div>
                <footer><span>财报可用日不晚于 {financialQuality.as_of_date}</span><strong>{financialQuality.evidence_boundary}</strong></footer>
              </> : null}
            </>}
          </section>

          <aside className="screener-manual-boundary" aria-label="候选池人工实操边界">
            <div><span>HUMAN DECISION ONLY</span><strong>候选池进入人工复核，不直接进入订单</strong></div>
            <ol>
              <li><b>01</b><span>保留原始模型排名</span></li>
              <li><b>02</b><span>核对AI证据复核</span></li>
              <li><b>03</b><span>核验财报与质量</span></li>
              <li><b>04</b><span>盘中检查可交易性</span></li>
              <li><b>05</b><span>外部券商人工操作</span></li>
            </ol>
            <p>系统不创建、路由或提交券商订单；实时行情仅用于价格新鲜度、停牌、涨跌停、T+1、现金与仓位核验。</p>
          </aside>
          </div> : <section className="screener-empty-state" id="candidate-results"><span>ASSEMBLY READY</span><h2>从零件仓库进入组装车间</h2><p>配置真实过滤条件与因子方向后执行筛选；系统会返回筛选损耗、候选画像、模型覆盖、财报质量和证据绑定结果。</p></section>}
        </> : null}
      </main>
      {leaderTrade && industryLeader ? (
        <div className="manual-account-modal-backdrop" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setLeaderTrade(undefined);
        }}>
          <section className="manual-account-modal screener-leader-trade-modal" role="dialog" aria-modal="true" aria-label="行业龙头人工交易门禁">
            <header>
              <div><span>INDUSTRY LEADER · TOP{industryLeader.summary.selected_per_industry ?? 10}</span><strong>{leaderTrade.name}人工门禁与成交回报</strong></div>
              <button aria-label="关闭人工门禁" onClick={() => setLeaderTrade(undefined)} type="button">×</button>
            </header>
            <ManualTradeWorkbench
              expandedByDefault
              initialSide="BUY"
              initialTsCode={leaderTrade.ts_code}
              key={`${industryLeader.id}-${leaderTrade.ts_code}`}
              onUpdated={() => void reloadIndustryLeader()}
              researchContext={{
                templateCode: "industry_leader",
                observationRunId: industryLeader.id,
                label: `${leaderTrade.industry_l1_name}第${leaderTrade.industry_rank}名 · ${industryLeader.as_of_date}`,
              }}
            />
          </section>
        </div>
      ) : null}
      <SecurityResearchDrawer selection={selection} onClose={() => setSelection(undefined)} />
    </AppShell>
  );
}
