"use client";

import { BarChart, CandlestickChart, LineChart } from "echarts/charts";
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";
import {
  targetQuoteFreshnessLabel,
  useTargetQuotes,
  type TargetQuoteFreshnessStatus,
  type TargetQuoteTradingActivity,
} from "./useTargetQuotes";

echarts.use([
  CandlestickChart,
  BarChart,
  LineChart,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
  DataZoomComponent,
  CanvasRenderer,
]);

const API_BASE = "/api/v1";

export type SecuritySelection = {
  ts_code: string;
  name: string;
  industry: string;
};

type DrawerTab =
  | "market"
  | "capital"
  | "linkage"
  | "financial"
  | "factors"
  | "technical"
  | "events"
  | "ai";

export type DailyBar = {
  trade_date: string;
  open: string;
  high: string;
  low: string;
  close: string;
  pct_change: string | null;
  volume: string;
  amount: string;
  source: string;
  source_batch_id: string;
  quality_status: string;
};

type IntradaySecuritySnapshot = {
  status: "ready" | "stale" | "unavailable";
  session: "preopen" | "open" | "lunch" | "closed";
  trade_date: string | null;
  authority_date: string | null;
  captured_at: string | null;
  source_event_time: string | null;
  received_at: string | null;
  freshness_status: TargetQuoteFreshnessStatus;
  transport_latency_ms: number | null;
  open: string | null;
  high: string | null;
  low: string | null;
  price: string | null;
  previous_close: string | null;
  pct_change: string | null;
  volume: string | null;
  amount: string | null;
  vwap: string | null;
  up_limit: string | null;
  down_limit: string | null;
  limit_source: string | null;
  ohlc_complete: boolean;
  source: string | null;
  quality_status: string | null;
  coverage_ratio: string | null;
  capture_skew_ms: number | null;
  duration_ms: number | null;
  age_seconds: number | null;
  refresh_seconds: number;
  evidence_boundary: string;
  manual_verification_status: "not_applicable" | "pending" | "confirmed";
  manual_verified_at: string | null;
  manual_verified_by: string | null;
};

export type SecurityProfile = {
  ts_code: string;
  symbol: string;
  name: string;
  industry: string | null;
  market: string | null;
  exchange: string;
  list_status: string;
  list_date: string | null;
  area: string | null;
  company_name: string | null;
  legal_representative: string | null;
  general_manager: string | null;
  registered_capital_wan: string | null;
  setup_date: string | null;
  company_province: string | null;
  company_city: string | null;
  website: string | null;
  employees: number | null;
  main_business: string | null;
  company_observed_on: string | null;
  company_source: string | null;
  company_quality_status: string | null;
  trade_date: string | null;
  close: string | null;
  pct_change: string | null;
  amount: string | null;
  turnover_rate: string | null;
  volume_ratio: string | null;
  pe_ttm: string | null;
  pb: string | null;
  ps_ttm: string | null;
  dividend_yield_ttm: string | null;
  total_market_value: string | null;
  circulating_market_value: string | null;
  market_source: string | null;
  factor_trade_date: string | null;
  signal_available_date: string | null;
  momentum_20: string | null;
  reversal_5: string | null;
  volatility_20: string | null;
  liquidity_20: string | null;
  size_log_mv: string | null;
  momentum_20_exposure: number | null;
  reversal_5_exposure: number | null;
  volatility_20_exposure: number | null;
  liquidity_20_exposure: number | null;
  size_log_mv_exposure: number | null;
  observed_tradeable: boolean | null;
  factor_version: string | null;
  preprocessing_version: string | null;
  factor_quality_status: string | null;
  tradeability_trade_date: string | null;
  st_status_known: boolean | null;
  is_st: boolean | null;
  price_limit_known: boolean | null;
  close_at_up_limit: boolean | null;
  close_at_down_limit: boolean | null;
  eligible_for_research: boolean | null;
  restriction_reasons: string[];
};

type SecurityFinancialReport = {
  report_period: string;
  announcement_date: string;
  known_at: string;
  report_type: "annual" | "semiannual" | "quarterly" | "other";
  statement_scope: "consolidated" | "parent";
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
  cash_and_equivalents: string | null;
  accounts_receivable: string | null;
  inventories: string | null;
  goodwill: string | null;
  current_assets: string | null;
  total_assets: string | null;
  short_term_borrowings: string | null;
  long_term_borrowings: string | null;
  bonds_payable: string | null;
  current_liabilities: string | null;
  total_liabilities: string | null;
  source: string;
  source_batch_id: string;
  source_version: string;
  is_restated: boolean;
  quality_status: "valid" | "partial";
};

type SecurityShareholderNumber = {
  announcement_date: string;
  report_period: string;
  holder_count: number;
  source: string;
  source_batch_id: string;
};

type SecurityFinancialState = {
  ts_code: string;
  as_of: string;
  status: "ready" | "partial" | "unavailable";
  industry_profile: "general" | "financial";
  cumulative_interim_values: boolean;
  reports: SecurityFinancialReport[];
  valuation: null | {
    trade_date: string;
    pe_ttm: string | null;
    pb: string | null;
    ps_ttm: string | null;
    dividend_yield_ttm: string | null;
    history_sample_count: number;
    pe_percentile_252: string | null;
    pb_percentile_252: string | null;
    dividend_yield_percentile_252: string | null;
    source: string;
    source_batch_id: string;
    quality_status: string;
  };
  shareholder_structure: {
    status: "ready" | "partial" | "unavailable";
    latest_known_at: string | null;
    staleness_days: number | null;
    holder_numbers: SecurityShareholderNumber[];
    latest_float_report_period: string | null;
    previous_float_report_period: string | null;
    top_float_holders: Array<{
      holder_name: string;
      hold_amount: string | null;
      hold_ratio: string | null;
      identifiable_institution: boolean;
      source: string;
      source_batch_id: string;
    }>;
    holder_count_change_ratio: string | null;
    identifiable_institution_holding_ratio: string | null;
    identifiable_institution_count: number;
    institution_ratio_coverage_count: number;
    institution_increase_count: number;
    new_identifiable_institution_count: number;
    first_shareholder_holding_ratio: string | null;
    first_shareholder_name: string | null;
    controlling_shareholder_metric_status: "locked";
    institution_classification_rule: string;
    production_weight: string;
    research_weight_ceiling: string;
    evidence_boundary: string;
  };
  unavailable_capabilities: string[];
  evidence_boundary: string;
};

type SecurityResearchRadarState = {
  ts_code: string;
  as_of: string;
  status: "ready" | "partial" | "unavailable";
  score_version: string;
  production_scoring_enabled: false;
  composite_score: null;
  dimensions: Array<{
    code: "financial" | "valuation" | "technical" | "capital" | "shareholder";
    label: string;
    score: string | null;
    evidence_completeness: string;
    status: "ready" | "partial" | "unavailable" | "research_only";
    as_of: string | null;
    target_tab: "financial" | "technical" | "capital";
    inputs: Array<{
      code: string;
      label: string;
      value: string | null;
      score: string | null;
      weight: string;
      available: boolean;
    }>;
    evidence_summary: string;
    limitations: string[];
  }>;
  evidence_boundary: string;
};

export type SecurityResearchContext = {
  ts_code: string;
  as_of: string;
  factor_trade_date: string | null;
  industry_linkage: null | {
    industry: string;
    trade_date: string;
    security_count: number;
    advances: number;
    declines: number;
    flats: number;
    equal_weight_return: string | null;
    amount_weight_return: string | null;
    selected_return: string | null;
    selected_excess_return: string | null;
    selected_rank: number | null;
    classification_boundary: string;
    peers: Array<{
      ts_code: string;
      name: string;
      pct_change: string;
      amount: string;
      rank: number;
      is_selected: boolean;
    }>;
  };
  factor_percentiles: Array<{
    factor_code: string;
    label: string;
    exposure: number | null;
    cross_section_percentile: number | null;
    cross_section_sample_count: number;
    history_percentile_252: number | null;
    history_sample_count: number;
    interpretation: string;
  }>;
  quant_research_rating: {
    status: "unrated" | "research_live" | "rated";
    rating: "strong_buy" | "buy" | "neutral" | "sell" | "strong_sell" | null;
    display_label: string;
    horizon_trading_days: number;
    score: string | null;
    universe_percentile: string | null;
    universe_count: number;
    confidence: "unavailable" | "low" | "medium" | "high";
    input_coverage: string;
    factor_date: string | null;
    signal_available_date: string | null;
    model_version: string;
    model_run_id: string | null;
    calibration_state: "pending_historical_validation" | "historically_validated" | "validated";
    release_scope: "research_only" | "production";
    execution_performance_passed: boolean;
    automatic_ordering_enabled: boolean;
    positive_contributors: Array<{
      factor_code: string;
      label: string;
      contribution: string;
      evidence_date: string | null;
    }>;
    negative_contributors: Array<{
      factor_code: string;
      label: string;
      contribution: string;
      evidence_date: string | null;
    }>;
    challenger_scores?: {
      inference_run_id?: string;
      factor_trade_date?: string;
      signal_available_date?: string;
      research_only?: boolean;
      affects_rating?: false;
      algorithms?: Record<string, {
        model_version: string;
        universe_rank: number;
        universe_percentile: string;
        universe_count: number;
      }>;
    };
    blocking_reasons: string[];
    warnings: string[];
    methodology: string;
    evidence_boundary: string;
  };
  index_correlations: Array<{
    code: string;
    name: string;
    correlation: number | null;
    sample_count: number;
    stock_data_date: string | null;
    index_data_date: string | null;
    source: string;
    status: "available" | "insufficient_overlap";
  }>;
  index_correlation_status: "available" | "unavailable";
  index_correlation_message: string;
  verified_events: Array<{
    event_key: string;
    event_type: "dividend";
    title: string;
    known_at: string;
    event_date: string;
    source: string;
    quality_status: string;
    detail: string;
  }>;
  moneyflow: Array<{
    trade_date: string;
    buy_sm_amount: string | null;
    sell_sm_amount: string | null;
    buy_md_amount: string | null;
    sell_md_amount: string | null;
    buy_lg_amount: string | null;
    sell_lg_amount: string | null;
    buy_elg_amount: string | null;
    sell_elg_amount: string | null;
    net_mf_amount: string | null;
    source: string;
    source_batch_id: string;
    quality_status: string;
    availability_scope: "post_close";
  }>;
  margin: Array<{
    trade_date: string;
    financing_balance: string | null;
    financing_buy: string | null;
    financing_repay: string | null;
    securities_lending_balance: string | null;
    securities_lending_balance_volume: string | null;
    securities_lending_sell_volume: string | null;
    securities_lending_repay_volume: string | null;
    margin_balance: string | null;
    source: string;
    source_batch_id: string;
    quality_status: string;
    availability_scope: "next_morning";
  }>;
  index_weights: Array<{
    index_code: string;
    trade_date: string;
    weight: string;
    source: string;
    source_batch_id: string;
    quality_status: string;
  }>;
  disclosures: Array<{
    event_key: string;
    announcement_date: string;
    report_period: string;
    planned_date: string | null;
    actual_date: string | null;
    previous_date: string | null;
    source: string;
    quality_status: string;
  }>;
  share_float: Array<{
    event_key: string;
    announcement_date: string;
    float_date: string;
    float_share: string | null;
    float_ratio: string | null;
    holder_name: string | null;
    share_type: string | null;
    source: string;
    quality_status: string;
  }>;
  dragon_tiger: Array<{
    event_key: string;
    trade_date: string;
    net_amount: string | null;
    net_rate: string | null;
    reason: string;
    source: string;
    quality_status: string;
    availability_scope: "post_close";
  }>;
  dragon_tiger_seats: Array<{
    event_key: string;
    trade_date: string;
    exalter: string;
    side: "buy" | "sell";
    buy_amount: string | null;
    sell_amount: string | null;
    net_buy: string | null;
    reason: string | null;
    source: string;
    quality_status: string;
    availability_scope: "post_close";
  }>;
  pledge: Array<{
    end_date: string;
    observed_on: string;
    pledge_count: number | null;
    pledge_ratio: string | null;
    total_shares: string | null;
    source: string;
    source_batch_id: string;
    quality_status: string;
    availability_scope: "observation_snapshot";
  }>;
  repurchase: Array<{
    event_key: string;
    announcement_date: string;
    end_date: string | null;
    process: string | null;
    expiry_date: string | null;
    volume: string | null;
    amount_yuan: string | null;
    source: string;
    quality_status: string;
  }>;
  holder_trades: Array<{
    event_key: string;
    announcement_date: string;
    holder_name: string;
    holder_type: string | null;
    direction: "increase" | "decrease";
    change_volume: string | null;
    change_ratio: string | null;
    average_price: string | null;
    source: string;
    quality_status: string;
  }>;
  broker_recommendations: Array<{
    recommendation_month: string;
    broker: string;
    security_name: string;
    first_observed_on: string;
    source: string;
    quality_status: string;
  }>;
  concepts: Array<{
    concept_code: string;
    concept_name: string;
    weight: string | null;
    in_date: string | null;
    out_date: string | null;
    is_current: boolean | null;
    source: string;
    quality_status: string;
  }>;
  capabilities: Array<{
    code: string;
    status: "pending_contract";
    reason: string;
  }>;
  evidence_boundary: string;
};

type Insight = { text: string; evidence_keys: string[] };
type SecurityAnalysisMode = "standard" | "deep";

type StandardSecurityAnalysis = {
  summary: string;
  facts: Insight[];
  anomalies: Insight[];
  hypotheses: Insight[];
  risks: Insight[];
  recommendations: Insight[];
  limitations: Insight[];
};

type DeepSecurityAnalysis = {
  mode: "deep";
  summary: string;
  overall_state: string;
  confidence: "high" | "medium" | "low";
  consensus_label: string;
  key_conflict: string;
  invalidation_condition: string;
  dimensions: Array<{
    key: string;
    label: string;
    state: string;
    strength: "strong" | "moderate" | "weak" | "unknown";
    role: "support" | "conflict" | "neutral" | "unknown";
    freshness: "current" | "lagged" | "unavailable";
    summary: string;
    evidence_keys: string[];
  }>;
  logic_chain: Insight[];
  conflicts: Insight[];
  scenarios: Array<{
    name: "偏强情景" | "中性情景" | "偏弱情景";
    trigger: string;
    confirmation: string;
    invalidation: string;
    evidence_keys: string[];
  }>;
  risks: Insight[];
  next_checks: Insight[];
  limitations: Insight[];
  report_sections: Array<{
    key: "core_evidence" | "market_context" | "deep_reasoning";
    title: string;
    summary: string;
    evidence_keys: string[];
  }>;
  quantitative_rating: {
    status: "rated" | "insufficient";
    stars: number | null;
    label: string;
    base_label: string;
    confidence: "high" | "medium" | "low" | "unavailable";
    data_completeness_pct: number;
    tradeability_status: "research_only" | "blocked" | "unknown";
    effective_date: string | null;
    cap_reasons: string[];
    methodology: string;
    boundary: string;
  } | null;
};

type SecurityAnalysisState = {
  id: string;
  ts_code: string;
  status: "succeeded";
  provider: string;
  analysis_mode: SecurityAnalysisMode;
  model_id: string;
  prompt_version: string;
  data_cutoff: string | null;
  generated_at: string;
  stale: boolean;
  analysis: StandardSecurityAnalysis | DeepSecurityAnalysis;
  references: Array<{ key: string; source: string; data_cutoff: string | null }>;
  evidence_coverage: Array<{
    key: string;
    label: string;
    status: "available" | "partial" | "unavailable";
    data_cutoff: string | null;
    detail: string;
  }>;
  result_boundary: string;
};

type AiModelState = {
  configured: boolean;
  provider_name: string | null;
  model: string | null;
};

type SecurityTechnicalPosition = {
  status: "ready" | "unavailable";
  ts_code: string;
  trade_date: string | null;
  requested_cutoff: string;
  inputs_aligned: boolean;
  indicator_version: "bollinger-20-2-252pct-v1";
  window: number;
  standard_deviation_multiplier: number;
  percentile_window: number;
  minimum_bandwidth_history: number;
  history_count: number;
  price_source: string | null;
  factor_version: string | null;
  adjusted_close: string | null;
  upper_band: string | null;
  middle_band: string | null;
  lower_band: string | null;
  percent_b: string | null;
  position_state: string;
  bandwidth: string | null;
  bandwidth_percentile_252: string | null;
  bandwidth_change_5d: string | null;
  bandwidth_change_rate_5d: string | null;
  bandwidth_change_percentile_252: string | null;
  bandwidth_state: string;
  observed_tradeable: boolean | null;
  liquidity_20: string | null;
  liquidity_evidence_ready: boolean;
  squeeze_highlight_eligible: boolean;
  history: Array<{ trade_date: string; bandwidth: string }>;
  indicator_suite_version: "security-technical-suite-v1.0.0";
  indicator_series: Array<{
    trade_date: string;
    open: string;
    high: string;
    low: string;
    close: string;
    amount: string;
    ma5: string | null;
    ma10: string | null;
    ma20: string | null;
    ma60: string | null;
    boll_upper: string | null;
    boll_middle: string | null;
    boll_lower: string | null;
    macd_dif: string | null;
    macd_dea: string | null;
    macd_histogram: string | null;
    kdj_k: string | null;
    kdj_d: string | null;
    kdj_j: string | null;
    rsi14: string | null;
  }>;
  resonance: null | {
    status: "aligned" | "conflicted" | "neutral" | "insufficient";
    direction: "bullish" | "bearish" | "mixed" | "neutral" | "unknown";
    label: string;
    bullish_count: number;
    bearish_count: number;
    neutral_count: number;
    items: Array<{
      code: "trend" | "momentum" | "short_position" | "volatility" | "volume_price";
      label: string;
      direction: "bullish" | "bearish" | "neutral" | "unknown";
      state: string;
      evidence: string;
    }>;
    methodology: string;
    evidence_boundary: string;
  };
  unavailable_reason: string | null;
  evidence_boundary: string;
};

type SecurityChipDistribution = {
  status: "ready" | "unavailable";
  ts_code: string;
  requested_cutoff: string;
  trade_date: string | null;
  source: "tushare";
  availability_scope: "post_close";
  model_estimate: true;
  algorithm_version: "tushare-triangular-distribution";
  historical_low: string | null;
  historical_high: string | null;
  cost_5pct: string | null;
  cost_15pct: string | null;
  cost_50pct: string | null;
  cost_85pct: string | null;
  cost_95pct: string | null;
  weighted_average: string | null;
  winner_rate: string | null;
  distribution: Array<{ price: string; percent: string }>;
  unavailable_reason: string | null;
  evidence_boundary: string;
};

type SecurityChipHistory = {
  status: "ready" | "partial" | "unavailable";
  ts_code: string;
  requested_cutoff: string;
  requested_window: number;
  available_count: number;
  missing_dates: string[];
  snapshots: SecurityChipDistribution[];
  source: "PostgreSQL · tushare";
  model_estimate: true;
  evidence_boundary: string;
};

type PriceOverlayMode = "ma" | "boll" | "plain";
type TechnicalIndicatorMode = "macd" | "kdj" | "rsi";

const factorRows: Array<{
  label: string;
  code: keyof SecurityProfile;
  raw: keyof SecurityProfile;
  description: string;
}> = [
  {
    label: "20日动量",
    code: "momentum_20_exposure",
    raw: "momentum_20",
    description: "后复权价格20日变化的横截面暴露",
  },
  {
    label: "5日反转",
    code: "reversal_5_exposure",
    raw: "reversal_5",
    description: "短周期反向变化的横截面暴露",
  },
  {
    label: "20日波动",
    code: "volatility_20_exposure",
    raw: "volatility_20",
    description: "日收益率20日样本波动的横截面暴露",
  },
  {
    label: "20日流动性",
    code: "liquidity_20_exposure",
    raw: "liquidity_20",
    description: "20日平均换手率的横截面暴露",
  },
  {
    label: "规模",
    code: "size_log_mv_exposure",
    raw: "size_log_mv",
    description: "对数总市值的横截面暴露",
  },
];

const quantRatingScale = [
  { code: "strong_sell", label: "强烈卖出" },
  { code: "sell", label: "卖出" },
  { code: "neutral", label: "中性" },
  { code: "buy", label: "买入" },
  { code: "strong_buy", label: "强烈买入" },
] as const;

const quantRatingConfidenceLabels = {
  unavailable: "暂不可计算",
  low: "低",
  medium: "中",
  high: "高",
} as const;

const analysisSections: Array<{
  key: keyof StandardSecurityAnalysis;
  label: string;
}> = [
  { key: "facts", label: "证据事实" },
  { key: "anomalies", label: "异常与门禁" },
  { key: "hypotheses", label: "研究假设" },
  { key: "risks", label: "风险提示" },
  { key: "recommendations", label: "后续研究" },
  { key: "limitations", label: "数据限制" },
];

function isDeepSecurityAnalysis(
  analysis: StandardSecurityAnalysis | DeepSecurityAnalysis,
): analysis is DeepSecurityAnalysis {
  return "mode" in analysis && analysis.mode === "deep";
}

const deepRoleLabels: Record<DeepSecurityAnalysis["dimensions"][number]["role"], string> = {
  support: "支持共识",
  conflict: "形成冲突",
  neutral: "中性证据",
  unknown: "证据不足",
};

const deepFreshnessLabels: Record<DeepSecurityAnalysis["dimensions"][number]["freshness"], string> = {
  current: "时点一致",
  lagged: "数据滞后",
  unavailable: "尚不可用",
};

const deepConfidenceLabels: Record<DeepSecurityAnalysis["confidence"], string> = {
  high: "高",
  medium: "中",
  low: "低",
};

const capabilityLabels: Record<string, string> = {
  index_contribution: "指数贡献度",
  etf_membership: "ETF归属",
  capital_flow: "主力资金流向",
  order_book_snapshot: "收盘盘口快照",
  industry_chain: "产业链关系",
  margin_trading: "融资融券",
  dragon_tiger: "龙虎榜席位",
  research_rating: "研报评级变化",
  disclosure_calendar: "财报披露计划",
  share_float: "限售解禁",
  announcements: "重大公告",
};

function numberText(value: string | number | null, digits = 2): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function moneyText(value: string | null): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  const amount = Number(value);
  if (amount >= 1e12) return `${(amount / 1e12).toFixed(2)}万亿`;
  if (amount >= 1e8) return `${(amount / 1e8).toFixed(2)}亿`;
  if (amount >= 1e4) return `${(amount / 1e4).toFixed(2)}万`;
  return numberText(value, 0);
}

function financialAmountText(value: string | null): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  const amount = Number(value);
  if (Math.abs(amount) >= 1e8) return `${(amount / 1e8).toFixed(2)}亿`;
  if (Math.abs(amount) >= 1e4) return `${(amount / 1e4).toFixed(2)}万`;
  return numberText(value, 0);
}

function registeredCapitalText(value: string | null): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  const capitalWan = Number(value);
  if (Math.abs(capitalWan) >= 10_000) return `${(capitalWan / 10_000).toFixed(2)}亿`;
  return `${capitalWan.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}万`;
}

function companyWebsiteUrl(value: string | null): string | null {
  const website = value?.trim();
  if (!website) return null;
  try {
    const url = new URL(/^https?:\/\//i.test(website) ? website : `https://${website}`);
    return url.protocol === "http:" || url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

function exchangeText(value: string): string {
  return ({ SSE: "上交所", SZSE: "深交所", BSE: "北交所" } as Record<string, string>)[value] ?? value;
}

function executiveText(legalRepresentative: string | null, generalManager: string | null): string {
  if (legalRepresentative && legalRepresentative === generalManager) {
    return `${legalRepresentative}（兼任）`;
  }
  return [legalRepresentative, generalManager].filter(Boolean).join(" / ") || "—";
}

function percentText(value: string | null): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  const parsed = Number(value);
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

type CrossEvidenceDirection = "bullish" | "bearish" | "neutral" | "unknown";

function tradingEvidenceDiagnosis(
  activity: TargetQuoteTradingActivity | null | undefined,
  technical: SecurityTechnicalPosition | undefined,
  chip: SecurityChipDistribution | undefined,
  displayedPrice: string | null | undefined,
) {
  const series = technical?.indicator_series ?? [];
  const latest = series.length ? series[series.length - 1] : undefined;
  const price = Number(displayedPrice);
  const ma20 = Number(latest?.ma20);
  const ma60 = Number(latest?.ma60);
  const dif = Number(latest?.macd_dif);
  const dea = Number(latest?.macd_dea);
  const histogram = Number(latest?.macd_histogram);
  const chipCost = Number(chip?.weighted_average);
  const direction = (
    positive: boolean,
    negative: boolean,
    available: boolean,
  ): CrossEvidenceDirection => !available ? "unknown" : positive ? "bullish" : negative ? "bearish" : "neutral";
  const items: Array<{ label: string; direction: CrossEvidenceDirection; state: string; evidence: string }> = [
    {
      label: "量价",
      direction: activity?.price_volume_direction ?? "unknown",
      state: activity ? `${activity.volume_label} · ${activity.turnover_label}` : "证据待补",
      evidence: activity?.diagnosis ?? "盘中量比或换手率尚未形成。",
    },
    {
      label: "均线趋势",
      direction: direction(price > ma20 && ma20 > ma60, price < ma20 && ma20 < ma60, [price, ma20, ma60].every(Number.isFinite)),
      state: [price, ma20, ma60].every(Number.isFinite)
        ? price > ma20 && ma20 > ma60 ? "价格与中期均线偏强" : price < ma20 && ma20 < ma60 ? "价格与中期均线偏弱" : "均线结构交错"
        : "均线证据待补",
      evidence: [price, ma20, ma60].every(Number.isFinite) ? `价格 ${numberText(price)} · MA20 ${numberText(ma20)} · MA60 ${numberText(ma60)}` : "缺少同一权威日的MA20或MA60。",
    },
    {
      label: "MACD",
      direction: direction(dif > dea && histogram > 0, dif < dea && histogram < 0, [dif, dea, histogram].every(Number.isFinite)),
      state: [dif, dea, histogram].every(Number.isFinite)
        ? dif > dea && histogram > 0 ? "动量偏强" : dif < dea && histogram < 0 ? "动量偏弱" : "动量信号交错"
        : "MACD证据待补",
      evidence: [dif, dea, histogram].every(Number.isFinite) ? `DIF ${numberText(dif, 4)} · DEA ${numberText(dea, 4)} · 柱值 ${numberText(histogram, 4)}` : "MACD结构化数值尚未形成。",
    },
    {
      label: "筹码位置",
      direction: direction(price > chipCost, price < chipCost, Number.isFinite(price) && Number.isFinite(chipCost) && chip?.status === "ready"),
      state: Number.isFinite(price) && Number.isFinite(chipCost) && chip?.status === "ready" ? price >= chipCost ? "价格高于平均成本" : "价格低于平均成本" : "筹码证据待补",
      evidence: Number.isFinite(price) && Number.isFinite(chipCost) && chip?.status === "ready" ? `价格 ${numberText(price)} · 盘后估算平均成本 ${numberText(chipCost)} · 筹码日 ${chip.trade_date}` : "筹码模型不可用时不替代估算。",
    },
  ];
  const bullish = items.filter((item) => item.direction === "bullish").length;
  const bearish = items.filter((item) => item.direction === "bearish").length;
  const known = items.filter((item) => item.direction !== "unknown").length;
  const label = known < 3
    ? "证据不足"
    : bullish >= 3 && bearish === 0
      ? "量价筹码偏强共振"
      : bearish >= 3 && bullish === 0
        ? "量价筹码偏弱共振"
        : bullish > 0 && bearish > 0
          ? "量价筹码信号冲突"
          : "量价筹码尚未统一";
  return { label, bullish, bearish, known, items };
}

function ratioPercentText(value: string | null, digits = 1): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  const parsed = Number(value) * 100;
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(digits)}%`;
}

function ratioLevelText(value: string | null, digits = 1): string {
  if (value === null || !Number.isFinite(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(digits)}%`;
}

function stateText(value: boolean | null, positive: string, negative: string) {
  if (value === null) return "未知";
  return value ? positive : negative;
}

function CapitalDataPlaceholder({
  title,
  detail,
  source,
}: {
  title: string;
  detail: string;
  source: string;
}) {
  return <article className="market-research-placeholder">
    <span>DATA CONTRACT PENDING</span>
    <strong>{title}</strong>
    <p>{detail}</p>
    <em>{source}</em>
  </article>;
}

export function SecurityCandleChart({
  bars,
  intraday,
  technical,
  overlayMode = "ma",
  indicatorMode = "macd",
  selectedTradeDate = null,
  onTradeDateSelect,
}: {
  bars: DailyBar[];
  intraday?: IntradaySecuritySnapshot;
  technical?: SecurityTechnicalPosition;
  overlayMode?: PriceOverlayMode;
  indicatorMode?: TechnicalIndicatorMode;
  selectedTradeDate?: string | null;
  onTradeDateSelect?: (tradeDate: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const ordered = useMemo(() => {
    const governedSeries = technical?.status === "ready" && technical.indicator_series.length
      ? technical.indicator_series.map((item) => ({ ...item, provisional: false }))
      : [...bars].reverse().map((item) => ({
          ...item,
          ma5: null,
          ma10: null,
          ma20: null,
          ma60: null,
          boll_upper: null,
          boll_middle: null,
          boll_lower: null,
          macd_dif: null,
          macd_dea: null,
          macd_histogram: null,
          kdj_k: null,
          kdj_d: null,
          kdj_j: null,
          rsi14: null,
          provisional: false,
        }));
    const authorityBars = governedSeries;
    const latestAuthorityDate = authorityBars.at(-1)?.trade_date;
    const shadowReady = Boolean(
      intraday?.status === "ready"
        && intraday.ohlc_complete
        && intraday.trade_date
        && intraday.open
        && intraday.high
        && intraday.low
        && intraday.price
        && intraday.amount
        && intraday.volume
        && (!latestAuthorityDate || intraday.trade_date > latestAuthorityDate),
    );
    if (!shadowReady || !intraday?.trade_date) return authorityBars;
    return [
      ...authorityBars,
      {
        trade_date: intraday.trade_date,
        open: intraday.open as string,
        high: intraday.high as string,
        low: intraday.low as string,
        close: intraday.price as string,
        pct_change: intraday.pct_change,
        volume: intraday.volume as string,
        amount: intraday.amount as string,
        ma5: null,
        ma10: null,
        ma20: null,
        ma60: null,
        boll_upper: null,
        boll_middle: null,
        boll_lower: null,
        macd_dif: null,
        macd_dea: null,
        macd_histogram: null,
        kdj_k: null,
        kdj_d: null,
        kdj_j: null,
        rsi14: null,
        provisional: true,
      },
    ];
  }, [bars, intraday, technical]);

  useEffect(() => {
    if (!container.current || ordered.length === 0) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const rootStyle = getComputedStyle(document.documentElement);
    const text = rootStyle.getPropertyValue("--text").trim();
    const muted = rootStyle.getPropertyValue("--faint").trim();
    const border = rootStyle.getPropertyValue("--border").trim();
    const panel = rootStyle.getPropertyValue("--panel-solid").trim();
    const shadowPhase = intraday?.session === "closed"
      ? "待核验"
      : intraday?.session === "lunch"
        ? "午休"
        : "盘中";
    const activeSession = intraday?.session === "open" || intraday?.session === "lunch";
    const xAxisData = ordered.map((item) =>
      item.provisional ? `${item.trade_date} ${shadowPhase}` : item.trade_date,
    );
    const referenceLines = intraday?.status === "ready"
      ? [
          intraday.previous_close
            ? {
                name: "昨收",
                yAxis: Number(intraday.previous_close),
                lineStyle: { color: muted, type: "dashed", width: 1 },
                label: { formatter: `昨收 ${numberText(intraday.previous_close)}` },
              }
            : undefined,
          intraday.vwap
            ? {
                name: "VWAP",
                yAxis: Number(intraday.vwap),
                lineStyle: { color: "#d5a33f", type: "dashed", width: 1 },
                label: { formatter: `VWAP ${numberText(intraday.vwap)}` },
              }
            : undefined,
          intraday.up_limit
            ? {
                name: "涨停",
                yAxis: Number(intraday.up_limit),
                lineStyle: { color: "#dc4650", type: "dotted", opacity: 0.55 },
                label: { formatter: `涨停 ${numberText(intraday.up_limit)}` },
              }
            : undefined,
          intraday.down_limit
            ? {
                name: "跌停",
                yAxis: Number(intraday.down_limit),
                lineStyle: { color: "#11855d", type: "dotted", opacity: 0.55 },
                label: { formatter: `跌停 ${numberText(intraday.down_limit)}` },
              }
            : undefined,
        ].filter(Boolean)
      : [];
    const commonLine = (name: string, field: keyof (typeof ordered)[number], color: string, xAxisIndex = 0, yAxisIndex = 0) => ({
      name,
      type: "line",
      xAxisIndex,
      yAxisIndex,
      data: ordered.map((item) => item[field] === null ? null : Number(item[field])),
      showSymbol: false,
      connectNulls: false,
      lineStyle: { color, width: 1.25 },
      emphasis: { focus: "series" },
    });
    const priceOverlays = overlayMode === "ma"
      ? [
          commonLine("MA5", "ma5", "#f0c36a"),
          commonLine("MA10", "ma10", "#4aa3ff"),
          commonLine("MA20", "ma20", "#35c8b5"),
          commonLine("MA60", "ma60", "#b38cff"),
        ]
      : overlayMode === "boll"
        ? [
            commonLine("BOLL上轨", "boll_upper", "#d5a33f"),
            commonLine("BOLL中轨", "boll_middle", "#35c8b5"),
            commonLine("BOLL下轨", "boll_lower", "#d5a33f"),
          ]
        : [];
    const indicatorSeries = indicatorMode === "macd"
      ? [
          {
            name: "MACD柱",
            type: "bar",
            xAxisIndex: 2,
            yAxisIndex: 2,
            data: ordered.map((item) => ({
              value: item.macd_histogram === null ? null : Number(item.macd_histogram),
              itemStyle: { color: Number(item.macd_histogram ?? 0) >= 0 ? "#dc4650" : "#11855d" },
            })),
          },
          commonLine("DIF", "macd_dif", "#f0c36a", 2, 2),
          commonLine("DEA", "macd_dea", "#4aa3ff", 2, 2),
        ]
      : indicatorMode === "kdj"
        ? [
            commonLine("K", "kdj_k", "#f0c36a", 2, 2),
            commonLine("D", "kdj_d", "#4aa3ff", 2, 2),
            commonLine("J", "kdj_j", "#b38cff", 2, 2),
          ]
        : [commonLine("RSI14", "rsi14", "#35c8b5", 2, 2)];
    const option: EChartsCoreOption = {
      animation: false,
      grid: [
        { left: 58, right: 18, top: 24, height: "43%" },
        { left: 58, right: 18, top: "54%", height: "11%" },
        { left: 58, right: 18, top: "70%", height: "16%" },
      ],
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "cross" },
        backgroundColor: panel,
        borderColor: border,
        textStyle: { color: text, fontSize: 11 },
      },
      xAxis: [
        {
          type: "category",
          data: xAxisData,
          boundaryGap: true,
          axisLine: { lineStyle: { color: border } },
          axisLabel: { color: muted, fontSize: 9, hideOverlap: true },
        },
        {
          type: "category",
          gridIndex: 1,
          data: xAxisData,
          axisLabel: { show: false },
          axisLine: { lineStyle: { color: border } },
        },
        {
          type: "category",
          gridIndex: 2,
          data: xAxisData,
          axisLabel: { show: false },
          axisLine: { lineStyle: { color: border } },
        },
      ],
      yAxis: [
        {
          scale: true,
          splitLine: { lineStyle: { color: border, type: "dashed" } },
          axisLabel: { color: muted, fontSize: 9 },
        },
        {
          gridIndex: 1,
          scale: true,
          splitNumber: 2,
          splitLine: { show: false },
          axisLabel: {
            color: muted,
            fontSize: 8,
            formatter: (value: number) => `${(value / 1e8).toFixed(0)}亿`,
          },
        },
        {
          gridIndex: 2,
          scale: indicatorMode === "macd",
          min: indicatorMode === "rsi" ? 0 : undefined,
          max: indicatorMode === "rsi" ? 100 : undefined,
          splitNumber: 3,
          splitLine: { lineStyle: { color: border, type: "dashed" } },
          axisLabel: { color: muted, fontSize: 8 },
        },
      ],
      dataZoom: [
        { type: "inside", xAxisIndex: [0, 1, 2], start: 45, end: 100 },
        {
          type: "slider",
          xAxisIndex: [0, 1, 2],
          bottom: 4,
          height: 16,
          borderColor: border,
          fillerColor: rootStyle.getPropertyValue("--accent-soft").trim(),
          textStyle: { color: muted, fontSize: 8 },
        },
      ],
      series: [
        {
          name: "前复权日K",
          type: "candlestick",
          data: ordered.map((item) => {
            const value = [
              Number(item.open),
              Number(item.close),
              Number(item.low),
              Number(item.high),
            ];
            return item.provisional
              ? {
                  value,
                  itemStyle: {
                    color: "rgba(220, 70, 80, 0.28)",
                    color0: "rgba(17, 133, 93, 0.28)",
                    borderColor: "#d5a33f",
                    borderColor0: "#d5a33f",
                    borderWidth: 2,
                  },
                }
              : value;
          }),
          itemStyle: {
            color: "#dc4650",
            color0: "#11855d",
            borderColor: "#dc4650",
            borderColor0: "#11855d",
          },
          markLine: referenceLines.length
            ? {
                silent: true,
                symbol: ["none", "none"],
                label: { color: muted, fontSize: 8, position: "insideEndTop" },
                data: referenceLines,
              }
            : undefined,
          markPoint: ordered.at(-1)?.provisional && activeSession
            ? {
                symbol: "pin",
                symbolSize: 34,
                itemStyle: { color: "#d5a33f" },
                label: { color: "#07111f", fontSize: 8, formatter: shadowPhase },
                data: [
                  {
                    coord: [xAxisData.length - 1, Number(ordered.at(-1)?.high)],
                    value: intraday?.session === "lunch" ? "午休冻结" : "盘中未收盘",
                  },
                ],
              }
            : undefined,
        },
        {
          name: "成交额",
          type: "bar",
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: ordered.map((item) => ({
            value: Number(item.amount),
            itemStyle: {
              color: item.provisional
                ? "rgba(213, 163, 63, 0.62)"
                : Number(item.close) >= Number(item.open)
                  ? "#a94952"
                  : "#167653",
            },
          })),
        },
        ...priceOverlays,
        ...indicatorSeries,
      ],
    };
    chart.setOption(option);
    if (onTradeDateSelect) {
      chart.on("click", (params: { dataIndex?: number }) => {
        if (typeof params.dataIndex !== "number") return;
        const selected = ordered[params.dataIndex];
        if (selected && !selected.provisional) onTradeDateSelect(selected.trade_date);
      });
    }
    if (selectedTradeDate) {
      const selectedIndex = ordered.findIndex((item) => item.trade_date === selectedTradeDate);
      if (selectedIndex >= 0) {
        chart.dispatchAction({ type: "showTip", seriesIndex: 0, dataIndex: selectedIndex });
      }
    }
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [indicatorMode, intraday, onTradeDateSelect, ordered, overlayMode, selectedTradeDate]);

  if (ordered.length === 0) {
    return <div className="security-research-empty">暂无通过质量门禁的日线序列</div>;
  }
  return <div className="security-candle-chart security-candle-chart-technical" ref={container} role="img" aria-label="个股前复权日K线、成交额与技术指标" />;
}

function SecurityChipDistributionChart({
  data,
  authorityClose,
  authorityTradeDate,
}: {
  data?: SecurityChipDistribution;
  authorityClose: string | null;
  authorityTradeDate: string | null;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [rangeMode, setRangeMode] = useState<"core90" | "full">("core90");
  const diagnostics = useMemo(() => {
    if (data?.status !== "ready") return null;
    const finiteNumber = (value: string | null | undefined): number => (
      value !== null && value !== undefined && Number.isFinite(Number(value)) ? Number(value) : Number.NaN
    );
    const alignedClose = data.trade_date && authorityTradeDate === data.trade_date
      ? finiteNumber(authorityClose)
      : Number.NaN;
    const average = finiteNumber(data.weighted_average);
    const cost5 = finiteNumber(data.cost_5pct);
    const cost50 = finiteNumber(data.cost_50pct);
    const cost95 = finiteNumber(data.cost_95pct);
    const points = [...data.distribution]
      .filter((item) => Number.isFinite(Number(item.price)) && Number.isFinite(Number(item.percent)))
      .sort((left, right) => Number(left.price) - Number(right.price));
    const peak = points.reduce<(typeof points)[number] | null>(
      (current, item) => !current || Number(item.percent) > Number(current.percent) ? item : current,
      null,
    );
    const costDeviation = Number.isFinite(alignedClose) && Number.isFinite(average) && average > 0
      ? ((alignedClose / average) - 1) * 100
      : null;
    const bandwidth = Number.isFinite(cost5) && Number.isFinite(cost95) ? cost95 - cost5 : null;
    const bandwidthRatio = bandwidth !== null && Number.isFinite(average) && average > 0
      ? (bandwidth / average) * 100
      : null;
    return { alignedClose, average, cost5, cost50, cost95, points, peak, costDeviation, bandwidth, bandwidthRatio };
  }, [authorityClose, authorityTradeDate, data]);

  useEffect(() => {
    if (!container.current || data?.status !== "ready" || !diagnostics || diagnostics.points.length === 0) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const root = getComputedStyle(document.documentElement);
    const faint = root.getPropertyValue("--faint").trim();
    const border = root.getPropertyValue("--border").trim();
    const panel = root.getPropertyValue("--panel-solid").trim();
    const text = root.getPropertyValue("--text").trim();
    const { alignedClose, average, cost5, cost50, cost95, points, peak } = diagnostics;
    let visiblePoints = points;
    if (rangeMode === "core90" && Number.isFinite(cost5) && Number.isFinite(cost95)) {
      const firstCore = points.findIndex((item) => Number(item.price) >= cost5);
      let lastCore = -1;
      for (let index = points.length - 1; index >= 0; index -= 1) {
        if (Number(points[index]?.price) <= cost95) {
          lastCore = index;
          break;
        }
      }
      if (firstCore >= 0 && lastCore >= firstCore) {
        visiblePoints = points.slice(Math.max(0, firstCore - 1), Math.min(points.length, lastCore + 2));
      }
    }
    const nearestAxisPrice = (target: number): string | null => {
      if (!Number.isFinite(target) || visiblePoints.length === 0) return null;
      const minimum = Number(visiblePoints[0]?.price);
      const maximum = Number(visiblePoints[visiblePoints.length - 1]?.price);
      if (target < minimum || target > maximum) return null;
      return Number(visiblePoints.reduce((nearest, item) => (
        Math.abs(Number(item.price) - target) < Math.abs(Number(nearest.price) - target) ? item : nearest
      )).price).toFixed(2);
    };
    const closeAxis = nearestAxisPrice(alignedClose);
    const averageAxis = nearestAxisPrice(average);
    const medianAxis = nearestAxisPrice(cost50);
    const lowerAxis = nearestAxisPrice(cost5);
    const upperAxis = nearestAxisPrice(cost95);
    const referenceLines = [
      closeAxis ? {
        yAxis: closeAxis,
        name: "权威收盘",
        lineStyle: { color: text, width: 1.5 },
        label: { show: true, formatter: `收 ${alignedClose.toFixed(2)}`, color: text, fontSize: 8, position: "insideEndTop" },
      } : null,
      averageAxis ? {
        yAxis: averageAxis,
        name: "平均成本",
        lineStyle: { color: "#d5a33f", width: 1.5 },
        label: { show: true, formatter: `均 ${average.toFixed(2)}`, color: "#d5a33f", fontSize: 8, position: "insideEndBottom" },
      } : null,
      medianAxis ? {
        yAxis: medianAxis,
        name: "50%成本",
        lineStyle: { color: "#35c8b5", width: 1, type: "dashed" },
        label: { show: false },
      } : null,
      lowerAxis ? {
        yAxis: lowerAxis,
        name: "90%成本下沿",
        lineStyle: { color: "#4a78b8", width: 1, type: "dashed" },
        label: { show: false },
      } : null,
      upperAxis ? {
        yAxis: upperAxis,
        name: "90%成本上沿",
        lineStyle: { color: "#4a78b8", width: 1, type: "dashed" },
        label: { show: false },
      } : null,
    ].filter(Boolean);
    chart.setOption({
      animation: false,
      grid: { left: 52, right: 12, top: 16, bottom: 34 },
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        backgroundColor: panel,
        borderColor: border,
        textStyle: { color: text, fontSize: 11 },
        formatter: (params: Array<{ axisValue: string; value: number }>) => {
          const axisPrice = Number(params[0]?.axisValue);
          const zone = Number.isFinite(alignedClose)
            ? axisPrice <= alignedClose ? "模型估算获利区" : "模型估算套牢区"
            : "未对齐权威收盘";
          return `${params[0]?.axisValue ?? "—"}元<br/>筹码占比 ${Number(params[0]?.value ?? 0).toFixed(2)}%<br/>${zone}`;
        },
      },
      xAxis: {
        type: "value",
        name: "占比%",
        nameTextStyle: { color: faint, fontSize: 9 },
        axisLabel: { color: faint, fontSize: 8 },
        splitLine: { lineStyle: { color: border, type: "dashed" } },
      },
      yAxis: {
        type: "category",
        data: visiblePoints.map((item) => Number(item.price).toFixed(2)),
        axisLabel: { color: faint, fontSize: 8, interval: 4 },
        axisLine: { lineStyle: { color: border } },
      },
      series: [{
        name: "筹码占比",
        type: "bar",
        barMaxWidth: 9,
        data: visiblePoints.map((item) => {
          const itemPrice = Number(item.price);
          const isPeak = peak?.price === item.price;
          return {
            value: Number(item.percent),
            itemStyle: {
              color: Number.isFinite(alignedClose) && itemPrice <= alignedClose
                  ? "#35c8b5"
                  : "#4a78b8",
              borderColor: isPeak ? text : "transparent",
              borderWidth: isPeak ? 1 : 0,
            },
          };
        }),
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: referenceLines,
        },
      }],
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [data, diagnostics, rangeMode]);

  const deviationLabel = diagnostics?.costDeviation === null || diagnostics?.costDeviation === undefined
    ? "—"
    : `${diagnostics.costDeviation >= 0 ? "+" : ""}${numberText(diagnostics.costDeviation)}%`;
  const deviationDirection = diagnostics?.costDeviation === null || diagnostics?.costDeviation === undefined
    ? "neutral"
    : diagnostics.costDeviation > 0 ? "above" : diagnostics.costDeviation < 0 ? "below" : "neutral";

  return (
    <aside className="security-chip-panel" data-state={data?.status ?? "unavailable"}>
      <div className="security-chip-heading">
        <div>
          <span>CHIP DISTRIBUTION</span>
          <h4>筹码成本证据</h4>
          <em>{data?.trade_date ?? "尚未形成"} · Tushare盘后模型</em>
        </div>
        {data?.status === "ready" ? (
          <div className="security-chip-range-toggle" aria-label="筹码分布显示范围">
            <button type="button" data-active={rangeMode === "core90"} onClick={() => setRangeMode("core90")}>核心90%</button>
            <button type="button" data-active={rangeMode === "full"} onClick={() => setRangeMode("full")}>完整分布</button>
          </div>
        ) : null}
      </div>
      {data?.status === "ready" ? (
        <>
          <div className="security-chip-summary">
            <div><span>权威收盘</span><strong>{numberText(diagnostics?.alignedClose ?? null)}</strong><em>{authorityTradeDate === data.trade_date ? data.trade_date : "日期未对齐"}</em></div>
            <div><span>平均成本</span><strong>{numberText(data.weighted_average)}</strong><em>供应商模型</em></div>
            <div data-direction={deviationDirection}><span>成本偏离</span><strong>{deviationLabel}</strong><em>收盘 ÷ 平均成本 - 1</em></div>
            <div><span>模型获利盘</span><strong>{data.winner_rate === null ? "—" : `${numberText(data.winner_rate)}%`}</strong><em>非账户真实持仓</em></div>
          </div>
          <div className="security-chip-diagnostics">
            <div><span>最大模型峰</span><strong>{numberText(diagnostics?.peak?.price ?? null)}</strong><em>{diagnostics?.peak ? `占比 ${numberText(diagnostics.peak.percent)}%` : "—"}</em></div>
            <div><span>50%成本</span><strong>{numberText(data.cost_50pct)}</strong><em>累计成本中位</em></div>
            <div><span>90%带宽</span><strong>{numberText(diagnostics?.bandwidth ?? null)}</strong><em>{diagnostics?.bandwidthRatio === null || diagnostics?.bandwidthRatio === undefined ? "—" : `占平均成本 ${numberText(diagnostics.bandwidthRatio)}%`}</em></div>
          </div>
          <div className="security-chip-chart" ref={container} role="img" aria-label="Tushare模型估算筹码成本分布" />
          <div className="security-chip-legend" aria-label="筹码成本图例">
            <span data-legend="profit">收盘价以下 · 模型获利区</span>
            <span data-legend="trapped">收盘价以上 · 模型套牢区</span>
            <span data-legend="close">权威收盘</span>
            <span data-legend="average">平均成本</span>
            <span data-legend="median">50%成本</span>
            <span data-legend="range">90%区间 {numberText(data.cost_5pct)}–{numberText(data.cost_95pct)}</span>
          </div>
          <p><strong>证据边界</strong>{data.evidence_boundary}</p>
        </>
      ) : (
        <div className="security-chip-empty">
          <strong>筹码模型暂不可用</strong>
          <p>{data?.unavailable_reason ?? "正在核验Tushare权限与研究截止日数据。"}</p>
        </div>
      )}
    </aside>
  );
}

function SecurityChipHistoryChart({
  data,
  selectedTradeDate,
  onSelect,
}: {
  data?: SecurityChipHistory;
  selectedTradeDate: string | null;
  onSelect: (tradeDate: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!container.current || !data || data.snapshots.length === 0) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const root = getComputedStyle(document.documentElement);
    const text = root.getPropertyValue("--text").trim();
    const faint = root.getPropertyValue("--faint").trim();
    const border = root.getPropertyValue("--border").trim();
    const panel = root.getPropertyValue("--panel-solid").trim();
    const dates = data.snapshots.map((item) => item.trade_date ?? "");
    chart.setOption({
      animation: false,
      grid: { left: 48, right: 16, top: 24, bottom: 34 },
      tooltip: {
        trigger: "axis",
        backgroundColor: panel,
        borderColor: border,
        textStyle: { color: text, fontSize: 10 },
      },
      xAxis: {
        type: "category",
        data: dates,
        axisLine: { lineStyle: { color: border } },
        axisLabel: { color: faint, fontSize: 8, hideOverlap: true },
      },
      yAxis: {
        type: "value",
        scale: true,
        axisLabel: { color: faint, fontSize: 8 },
        splitLine: { lineStyle: { color: border, type: "dashed" } },
      },
      series: [
        {
          name: "平均成本",
          type: "line",
          data: data.snapshots.map((item) => item.weighted_average === null ? null : Number(item.weighted_average)),
          showSymbol: false,
          connectNulls: false,
          lineStyle: { color: "#d5a33f", width: 1.8 },
        },
        {
          name: "50%成本",
          type: "line",
          data: data.snapshots.map((item) => item.cost_50pct === null ? null : Number(item.cost_50pct)),
          showSymbol: false,
          connectNulls: false,
          lineStyle: { color: "#35c8b5", width: 1.4 },
        },
        {
          name: "90%下沿",
          type: "line",
          data: data.snapshots.map((item) => item.cost_5pct === null ? null : Number(item.cost_5pct)),
          showSymbol: false,
          connectNulls: false,
          lineStyle: { color: "#4a78b8", width: 1, type: "dashed" },
        },
        {
          name: "90%上沿",
          type: "line",
          data: data.snapshots.map((item) => item.cost_95pct === null ? null : Number(item.cost_95pct)),
          showSymbol: false,
          connectNulls: false,
          lineStyle: { color: "#4a78b8", width: 1, type: "dashed" },
        },
      ],
    });
    chart.on("click", (params: { dataIndex?: number }) => {
      if (typeof params.dataIndex !== "number") return;
      const tradeDate = dates[params.dataIndex];
      if (tradeDate) onSelect(tradeDate);
    });
    const activeIndex = dates.indexOf(selectedTradeDate ?? "");
    if (activeIndex >= 0) chart.dispatchAction({ type: "showTip", seriesIndex: 0, dataIndex: activeIndex });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [data, onSelect, selectedTradeDate]);

  if (!data || data.snapshots.length === 0) return null;
  return (
    <section className="security-chip-history" data-state={data.status}>
      <header>
        <div><span>20-DAY CHIP MIGRATION</span><h4>近20个交易日筹码迁移</h4></div>
        <strong>{data.available_count}/{data.requested_window}日</strong>
      </header>
      <div className="security-chip-history-chart" ref={container} role="img" aria-label="近20个交易日筹码成本迁移轨迹" />
      <footer>
        <span>黄线平均成本 · 青线50%成本 · 蓝虚线90%区间</span>
        <em>{data.missing_dates.length ? `缺口 ${data.missing_dates.join("、")}` : "20日证据完整"}</em>
      </footer>
      <p>{data.evidence_boundary}</p>
    </section>
  );
}

function SecurityFinancialTrendChart({
  reports,
}: {
  reports: SecurityFinancialReport[];
}) {
  const container = useRef<HTMLDivElement>(null);
  const ordered = useMemo(() => [...reports].reverse(), [reports]);

  useEffect(() => {
    if (!container.current || ordered.length === 0) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const root = getComputedStyle(document.documentElement);
      const text = root.getPropertyValue("--text-strong").trim();
      const faint = root.getPropertyValue("--faint").trim();
      const border = root.getPropertyValue("--border").trim();
      const panel = root.getPropertyValue("--panel-solid").trim();
      chart.setOption({
        animationDuration: 260,
        grid: { left: 62, right: 62, top: 58, bottom: 42 },
        legend: {
          top: 16,
          textStyle: { color: faint, fontSize: 10 },
          data: ["营业收入", "归母净利润", "经营现金流"],
        },
        tooltip: {
          trigger: "axis",
          backgroundColor: panel,
          borderColor: border,
          textStyle: { color: text, fontSize: 11 },
          valueFormatter: (value: unknown) =>
            financialAmountText(String(Number(value) * 1e8)),
        },
        xAxis: {
          type: "category",
          data: ordered.map((item) => item.report_period),
          axisLine: { lineStyle: { color: border } },
          axisLabel: { color: faint, fontSize: 9, hideOverlap: true },
        },
        yAxis: [
          {
            type: "value",
            name: "营收/亿元",
            nameTextStyle: { color: faint, fontSize: 9 },
            axisLabel: { color: faint, fontSize: 9 },
            splitLine: { lineStyle: { color: border, type: "dashed" } },
          },
          {
            type: "value",
            name: "利润与现金流/亿元",
            nameTextStyle: { color: faint, fontSize: 9 },
            axisLabel: { color: faint, fontSize: 9 },
            splitLine: { show: false },
          },
        ],
        series: [
          {
            name: "营业收入",
            type: "bar",
            data: ordered.map((item) =>
              item.revenue === null ? null : Number(item.revenue) / 1e8,
            ),
            itemStyle: { color: "#2b70bb" },
          },
          {
            name: "归母净利润",
            type: "line",
            yAxisIndex: 1,
            data: ordered.map((item) =>
              item.net_profit_parent === null
                ? null
                : Number(item.net_profit_parent) / 1e8,
            ),
            showSymbol: true,
            symbolSize: 5,
            lineStyle: { color: "#e25a64", width: 2 },
            itemStyle: { color: "#e25a64" },
          },
          {
            name: "经营现金流",
            type: "line",
            yAxisIndex: 1,
            data: ordered.map((item) =>
              item.operating_cash_flow === null
                ? null
                : Number(item.operating_cash_flow) / 1e8,
            ),
            showSymbol: true,
            symbolSize: 5,
            lineStyle: { color: "#28b889", width: 2 },
            itemStyle: { color: "#28b889" },
          },
        ],
      }, true);
    };
    render();
    const resizeObserver = new ResizeObserver(() => chart.resize());
    resizeObserver.observe(container.current);
    const themeObserver = new MutationObserver(render);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => {
      resizeObserver.disconnect();
      themeObserver.disconnect();
      chart.dispose();
    };
  }, [ordered]);

  if (ordered.length === 0) return null;
  return (
    <div
      className="security-financial-trend-chart"
      ref={container}
      role="img"
      aria-label="营业收入、归母净利润和经营现金流报告期趋势"
    />
  );
}

function SecurityShareholderPriceVolumeChart({
  bars,
  holderNumbers,
}: {
  bars: DailyBar[];
  holderNumbers: SecurityShareholderNumber[];
}) {
  const container = useRef<HTMLDivElement>(null);
  const evidence = useMemo(() => {
    const orderedBars = [...bars].reverse();
    const orderedHolders = [...holderNumbers].sort((left, right) =>
      left.announcement_date.localeCompare(right.announcement_date)
      || left.report_period.localeCompare(right.report_period),
    );
    const mapped = orderedHolders.flatMap((item, index) => {
      const tradingIndex = orderedBars.findIndex(
        (bar) => bar.trade_date >= item.announcement_date,
      );
      if (tradingIndex < 0) return [];
      const previous = index > 0 ? orderedHolders[index - 1] : undefined;
      return [{
        ...item,
        tradingIndex,
        displayDate: orderedBars[tradingIndex].trade_date,
        changeRatio: previous && previous.holder_count > 0
          ? item.holder_count / previous.holder_count - 1
          : null,
      }];
    });
    const latestDisclosureAtTradingIndex = new Map<number, (typeof mapped)[number]>();
    for (const item of mapped) latestDisclosureAtTradingIndex.set(item.tradingIndex, item);
    const visibleDisclosures = [...latestDisclosureAtTradingIndex.values()]
      .sort((left, right) => left.tradingIndex - right.tradingIndex)
      .map((item, index, items) => {
        const previous = index > 0 ? items[index - 1] : undefined;
        return {
          ...item,
          changeRatio: previous && previous.holder_count > 0
            ? item.holder_count / previous.holder_count - 1
            : null,
        };
      });
    const latestAtTradingIndex = new Map(
      visibleDisclosures.map((item) => [item.tradingIndex, item]),
    );
    const dailyHolderCounts = orderedBars.map((_, index) =>
      visibleDisclosures
        .filter((item) => item.tradingIndex <= index)
        .at(-1)?.holder_count ?? null,
    );
    const latest = visibleDisclosures.at(-1);
    const previous = visibleDisclosures.at(-2);
    const startClose = previous
      ? Number(orderedBars[previous.tradingIndex]?.close)
      : Number.NaN;
    const endClose = latest
      ? Number(orderedBars[latest.tradingIndex]?.close)
      : Number.NaN;
    const priceChange = Number.isFinite(startClose)
      && Number.isFinite(endClose)
      && startClose !== 0
      ? endClose / startClose - 1
      : null;
    const relationship = latest?.changeRatio === null
      || latest?.changeRatio === undefined
      || priceChange === null
      ? "样本不足"
      : `${priceChange >= 0 ? "价升" : "价跌"}${latest.changeRatio <= 0 ? "户减" : "户增"}`;
    const intervalAmounts = previous && latest
      ? orderedBars
          .slice(previous.tradingIndex, latest.tradingIndex + 1)
          .map((item) => Number(item.amount))
          .filter(Number.isFinite)
      : [];
    return {
      orderedBars,
      mapped: visibleDisclosures,
      latestAtTradingIndex,
      dailyHolderCounts,
      latest,
      priceChange,
      relationship,
      averageAmount: intervalAmounts.length
        ? intervalAmounts.reduce((total, value) => total + value, 0) / intervalAmounts.length
        : null,
    };
  }, [bars, holderNumbers]);

  useEffect(() => {
    if (!container.current || evidence.mapped.length < 4) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const root = getComputedStyle(document.documentElement);
      const text = root.getPropertyValue("--text-strong").trim();
      const faint = root.getPropertyValue("--faint").trim();
      const border = root.getPropertyValue("--border").trim();
      const panel = root.getPropertyValue("--panel-solid").trim();
      const cyan = root.getPropertyValue("--cyan").trim();
      const dates = evidence.orderedBars.map((item) => item.trade_date);
      const option: EChartsCoreOption = {
        animationDuration: 260,
        axisPointer: { link: [{ xAxisIndex: [0, 1, 2] }] },
        grid: [
          { left: 68, right: 26, top: 52, height: "36%" },
          { left: 68, right: 26, top: "52%", height: "13%" },
          { left: 68, right: 26, top: "72%", height: "15%" },
        ],
        legend: {
          top: 12,
          data: ["收盘价", "成交额", "最近已知股东户数"],
          textStyle: { color: faint, fontSize: 10 },
        },
        tooltip: {
          trigger: "axis",
          renderMode: "richText",
          backgroundColor: panel,
          borderColor: border,
          textStyle: { color: text, fontSize: 11 },
          formatter: (params: unknown) => {
            const rows = params as Array<{ dataIndex: number }>;
            const index = rows[0]?.dataIndex ?? 0;
            const bar = evidence.orderedBars[index];
            const disclosure = evidence.latestAtTradingIndex.get(index);
            const parts = [
              bar?.trade_date ?? "—",
              `收盘 ${numberText(bar?.close ?? null)}`,
              `成交额 ${moneyText(bar?.amount ?? null)}`,
              `最近已知户数 ${evidence.dailyHolderCounts[index]?.toLocaleString("zh-CN") ?? "—"}`,
            ];
            if (disclosure) {
              parts.push(
                `披露点：报告期 ${disclosure.report_period}`,
                `公告日 ${disclosure.announcement_date}`,
                `户数环比 ${disclosure.changeRatio === null ? "—" : ratioPercentText(String(disclosure.changeRatio))}`,
                `来源 ${disclosure.source}`,
              );
            }
            return parts.join("\n");
          },
        },
        xAxis: [0, 1, 2].map((gridIndex) => ({
          type: "category",
          gridIndex,
          data: dates,
          boundaryGap: gridIndex === 1,
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: {
            show: gridIndex === 2,
            color: faint,
            fontSize: 9,
            hideOverlap: true,
          },
        })),
        yAxis: [
          {
            type: "value",
            scale: true,
            name: "价格",
            nameTextStyle: { color: faint, fontSize: 9 },
            axisLabel: { color: faint, fontSize: 9 },
            splitLine: { lineStyle: { color: border, type: "dashed" } },
          },
          {
            type: "value",
            gridIndex: 1,
            name: "成交额",
            nameTextStyle: { color: faint, fontSize: 9 },
            axisLabel: {
              color: faint,
              fontSize: 8,
              formatter: (value: number) => `${(value / 1e8).toFixed(0)}亿`,
            },
            splitLine: { show: false },
          },
          {
            type: "value",
            gridIndex: 2,
            scale: true,
            name: "股东户数",
            nameTextStyle: { color: faint, fontSize: 9 },
            axisLabel: {
              color: faint,
              fontSize: 8,
              formatter: (value: number) => `${(value / 10000).toFixed(1)}万`,
            },
            splitLine: { lineStyle: { color: border, type: "dashed" } },
          },
        ],
        dataZoom: [
          { type: "inside", xAxisIndex: [0, 1, 2], start: 0, end: 100 },
          {
            type: "slider",
            xAxisIndex: [0, 1, 2],
            bottom: 5,
            height: 16,
            borderColor: border,
            fillerColor: root.getPropertyValue("--accent-soft").trim(),
            textStyle: { color: faint, fontSize: 8 },
          },
        ],
        series: [
          {
            name: "收盘价",
            type: "line",
            data: evidence.orderedBars.map((item) => Number(item.close)),
            showSymbol: false,
            lineStyle: { color: "#4f83dd", width: 2 },
          },
          {
            name: "成交额",
            type: "bar",
            xAxisIndex: 1,
            yAxisIndex: 1,
            data: evidence.orderedBars.map((item) => ({
              value: Number(item.amount),
              itemStyle: {
                color: Number(item.close) >= Number(item.open) ? "#a94952" : "#167653",
              },
            })),
          },
          {
            name: "最近已知股东户数",
            type: "line",
            xAxisIndex: 2,
            yAxisIndex: 2,
            data: evidence.dailyHolderCounts,
            connectNulls: false,
            step: "end",
            showSymbol: true,
            symbolSize: (_value: unknown, params: { dataIndex: number }) =>
              evidence.latestAtTradingIndex.has(params.dataIndex) ? 7 : 0,
            lineStyle: { color: cyan, width: 2 },
            itemStyle: { color: cyan, borderColor: panel, borderWidth: 2 },
            areaStyle: { color: `${cyan}10` },
          },
        ],
      };
      chart.setOption(option, true);
    };
    render();
    const resizeObserver = new ResizeObserver(() => chart.resize());
    resizeObserver.observe(container.current);
    const themeObserver = new MutationObserver(render);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => {
      resizeObserver.disconnect();
      themeObserver.disconnect();
      chart.dispose();
    };
  }, [evidence]);

  const latest = evidence.latest;
  return (
    <div className="security-shareholder-trend">
      <div className="security-shareholder-trend-heading">
        <div><span>HOLDER COUNT · PRICE · AMOUNT</span><h4>筹码集中与量价验证</h4></div>
        <em>按公告日进入研究 · 不回填报告期</em>
      </div>
      <div className="security-shareholder-trend-summary">
        <div><span>有效披露点</span><strong>{evidence.mapped.length}</strong><em>至少4点绘图</em></div>
        <div><span>最新股东户数</span><strong>{latest?.holder_count.toLocaleString("zh-CN") ?? "—"}</strong><em>{latest ? `报告期 ${latest.report_period}` : "—"}</em></div>
        <div><span>户数环比</span><strong>{latest?.changeRatio === null || latest?.changeRatio === undefined ? "—" : ratioPercentText(String(latest.changeRatio))}</strong><em>负值仅表示户数减少</em></div>
        <div><span>公告间价格</span><strong>{evidence.priceChange === null ? "—" : ratioPercentText(String(evidence.priceChange))}</strong><em>{evidence.relationship}</em></div>
        <div><span>区间日均成交额</span><strong>{evidence.averageAmount === null ? "—" : moneyText(String(evidence.averageAmount))}</strong><em>最近两次披露之间</em></div>
      </div>
      {evidence.mapped.length >= 4 ? (
        <div
          className="security-shareholder-trend-chart"
          ref={container}
          role="img"
          aria-label="按公告日可见的收盘价、成交额与最近已知股东户数共享时间轴趋势"
        />
      ) : (
        <div className="security-research-empty security-shareholder-trend-empty">
          <strong>股东户数趋势样本不足</strong>
          <p>当前仅有 {evidence.mapped.length} 个公告日与日线重叠的有效披露点；至少4点后才绘制趋势，不进行线性插值或历史回填。</p>
        </div>
      )}
      <p>“价升户减”等文字只描述最近两个披露点之间的同步状态，不代表筹码集中已导致价格变化，也不构成买卖信号。</p>
    </div>
  );
}

function BollingerBandwidthSparkline({
  points,
}: {
  points: SecurityTechnicalPosition["history"];
}) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current || points.length === 0) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const root = getComputedStyle(document.documentElement);
      const text = root.getPropertyValue("--text-strong").trim();
      const faint = root.getPropertyValue("--faint").trim();
      const border = root.getPropertyValue("--border").trim();
      const panel = root.getPropertyValue("--panel-solid").trim();
      const cyan = root.getPropertyValue("--cyan").trim();
      const option: EChartsCoreOption = {
        animationDuration: 260,
        grid: { left: 48, right: 14, top: 18, bottom: 28 },
        tooltip: {
          trigger: "axis",
          renderMode: "richText",
          backgroundColor: panel,
          borderColor: border,
          textStyle: { color: text, fontSize: 11 },
          formatter: (params: unknown) => {
            const first = (params as Array<{ dataIndex: number }>)[0];
            const item = points[first.dataIndex];
            return `${item.trade_date}<br/>布林带宽度 ${(Number(item.bandwidth) * 100).toFixed(2)}%`;
          },
        },
        xAxis: {
          type: "category",
          boundaryGap: false,
          data: points.map((item) => item.trade_date.slice(5)),
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: { color: faint, fontSize: 9, hideOverlap: true },
        },
        yAxis: {
          type: "value",
          axisLabel: {
            color: faint,
            fontSize: 9,
            formatter: (value: number) => `${(value * 100).toFixed(0)}%`,
          },
          splitLine: { lineStyle: { color: border, type: "dashed" } },
        },
        series: [
          {
            name: "布林带宽度",
            type: "line",
            data: points.map((item) => Number(item.bandwidth)),
            showSymbol: false,
            smooth: 0.16,
            lineStyle: { color: cyan, width: 2 },
            areaStyle: { color: `${cyan}18` },
          },
        ],
      };
      chart.setOption(option, true);
    };
    render();
    const resizeObserver = new ResizeObserver(() => chart.resize());
    resizeObserver.observe(container.current);
    const themeObserver = new MutationObserver(render);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => {
      resizeObserver.disconnect();
      themeObserver.disconnect();
      chart.dispose();
    };
  }, [points]);

  return (
    <div
      className="security-bandwidth-sparkline"
      ref={container}
      role="img"
      aria-label="最近120个交易日布林带宽度趋势"
    />
  );
}

function SecurityResearchRadar({
  radar,
  onNavigate,
}: {
  radar: SecurityResearchRadarState;
  onNavigate: (tab: DrawerTab) => void;
}) {
  const centerX = 170;
  const centerY = 155;
  const radius = 105;
  const labelRadius = 132;
  const dimensions = radar.dimensions;
  const coordinate = (index: number, scale: number, distance = radius) => {
    const angle = -Math.PI / 2 + index * Math.PI * 2 / dimensions.length;
    return {
      x: centerX + Math.cos(angle) * distance * scale,
      y: centerY + Math.sin(angle) * distance * scale,
    };
  };
  const polygon = (scale: number) =>
    dimensions.map((_, index) => {
      const point = coordinate(index, scale);
      return `${point.x},${point.y}`;
    }).join(" ");
  const scorePolygon = dimensions.map((item, index) => {
    const parsed = Number(item.score);
    const point = coordinate(index, Number.isFinite(parsed) ? parsed / 100 : 0);
    return `${point.x},${point.y}`;
  }).join(" ");

  return (
    <div className="security-radar-layout">
      <svg
        className="security-radar-chart"
        viewBox="0 0 340 310"
        role="img"
        aria-label="财务、估值、技术、资金和股东五维研究画像"
      >
        {[0.2, 0.4, 0.6, 0.8, 1].map((level) => (
          <polygon key={level} points={polygon(level)} className="security-radar-grid" />
        ))}
        {dimensions.map((item, index) => {
          const edge = coordinate(index, 1);
          const label = coordinate(index, 1, labelRadius);
          return (
            <g
              key={item.code}
              className="security-radar-axis"
              role="button"
              tabIndex={0}
              onClick={() => onNavigate(item.target_tab)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") onNavigate(item.target_tab);
              }}
            >
              <line x1={centerX} y1={centerY} x2={edge.x} y2={edge.y} />
              <text x={label.x} y={label.y - 3} textAnchor="middle">{item.label}</text>
              <text x={label.x} y={label.y + 13} textAnchor="middle" className="score">
                {item.score === null ? "—" : Math.round(Number(item.score))}
              </text>
            </g>
          );
        })}
        <polygon points={scorePolygon} className="security-radar-score" />
        {dimensions.map((item, index) => {
          const parsed = Number(item.score);
          const point = coordinate(index, Number.isFinite(parsed) ? parsed / 100 : 0);
          return <circle key={item.code} cx={point.x} cy={point.y} r="3.5" />;
        })}
      </svg>
      <div className="security-radar-dimensions">
        {dimensions.map((item) => (
          <button
            type="button"
            key={item.code}
            data-state={item.status}
            onClick={() => onNavigate(item.target_tab)}
          >
            <span>{item.label}<em>{item.status === "research_only" ? "研究专用" : item.status === "ready" ? "证据就绪" : item.status === "partial" ? "部分证据" : "不可评分"}</em></span>
            <strong>{item.score === null ? "—" : Math.round(Number(item.score))}<small>/100</small></strong>
            <p>{item.evidence_summary}</p>
            <footer><span>完整度 {Math.round(Number(item.evidence_completeness))}%</span><time>{item.as_of ?? "—"}</time></footer>
          </button>
        ))}
      </div>
    </div>
  );
}

export function SecurityResearchDrawer({
  selection,
  onClose,
}: {
  selection: SecuritySelection | undefined;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<DrawerTab>("market");
  const [profile, setProfile] = useState<SecurityProfile>();
  const [context, setContext] = useState<SecurityResearchContext>();
  const [radar, setRadar] = useState<SecurityResearchRadarState>();
  const [technical, setTechnical] = useState<SecurityTechnicalPosition>();
  const [chipDistribution, setChipDistribution] = useState<SecurityChipDistribution>();
  const [chipHistory, setChipHistory] = useState<SecurityChipHistory>();
  const [selectedChipDate, setSelectedChipDate] = useState<string | null>(null);
  const [chipExpanded, setChipExpanded] = useState(true);
  const [overlayMode, setOverlayMode] = useState<PriceOverlayMode>("ma");
  const [indicatorMode, setIndicatorMode] = useState<TechnicalIndicatorMode>("macd");
  const [financial, setFinancial] = useState<SecurityFinancialState>();
  const [financialLoading, setFinancialLoading] = useState(false);
  const [financialMessage, setFinancialMessage] = useState("");
  const [bars, setBars] = useState<DailyBar[]>([]);
  const [intraday, setIntraday] = useState<IntradaySecuritySnapshot>();
  const [deepAnalysis, setDeepAnalysis] = useState<SecurityAnalysisState>();
  const [aiLoadingMode, setAiLoadingMode] = useState<SecurityAnalysisMode>();
  const [aiProgress, setAiProgress] = useState(0);
  const aiProgressTimer = useRef<number | null>(null);
  const [model, setModel] = useState<AiModelState>();
  const [message, setMessage] = useState("正在读取证券研究证据");
  const [loading, setLoading] = useState(false);
  const targetedQuoteCodes = useMemo(
    () => (selection ? [selection.ts_code] : []),
    [selection],
  );
  const { batch: targetedQuoteBatch, byCode: targetedQuotes } =
    useTargetQuotes(targetedQuoteCodes, 60_000, true);

  const loadIntraday = useCallback(async (current: SecuritySelection) => {
    try {
      const encoded = encodeURIComponent(current.ts_code);
      const response = await fetch(
        `${API_BASE}/market/securities/${encoded}/intraday-snapshot`,
        { cache: "no-store" },
      );
      if (!response.ok) return;
      setIntraday((await response.json()) as IntradaySecuritySnapshot);
    } catch {
      // Preserve the last verified snapshot during a transient polling failure.
    }
  }, []);

  const loadEvidence = useCallback(async (current: SecuritySelection) => {
    setLoading(true);
    setProfile(undefined);
    setContext(undefined);
    setRadar(undefined);
    setTechnical(undefined);
    setChipDistribution(undefined);
    setChipHistory(undefined);
    setSelectedChipDate(null);
    setChipExpanded(true);
    setOverlayMode("ma");
    setIndicatorMode("macd");
    setFinancial(undefined);
    setFinancialMessage("");
    setBars([]);
    setIntraday(undefined);
    setDeepAnalysis(undefined);
    setMessage("正在读取证券研究证据");
    try {
      const encoded = encodeURIComponent(current.ts_code);
      const [
        profileResponse,
        contextResponse,
        radarResponse,
        modelResponse,
        deepAnalysisResponse,
      ] =
        await Promise.all([
          fetch(`${API_BASE}/market/securities/${encoded}/research-profile`),
          fetch(`${API_BASE}/market/securities/${encoded}/research-context`),
          fetch(`${API_BASE}/market/securities/${encoded}/research-radar`),
          fetch(`${API_BASE}/system/ai-model`),
          fetch(`${API_BASE}/ai/security-analysis/latest?ts_code=${encoded}&analysis_mode=deep`),
        ]);
      if (!profileResponse.ok) {
        throw new Error("证券研究证据暂不可用");
      }
      const nextProfile = (await profileResponse.json()) as SecurityProfile;
      const cutoff = nextProfile.trade_date
        ? `&end_date=${encodeURIComponent(nextProfile.trade_date)}`
        : "";
      const [dailyResponse, technicalResponse, chipHistoryResponse] = await Promise.all([
        fetch(`${API_BASE}/market/securities/${encoded}/daily?limit=260${cutoff}`),
        fetch(
          `${API_BASE}/market/securities/${encoded}/technical-position${
            nextProfile.trade_date
              ? `?end_date=${encodeURIComponent(nextProfile.trade_date)}`
              : ""
          }`,
        ),
        fetch(
          `${API_BASE}/market/securities/${encoded}/chip-history?window=20${cutoff}`,
        ),
      ]);
      if (!dailyResponse.ok) throw new Error("证券日线证据暂不可用");
      const daily = (await dailyResponse.json()) as { items: DailyBar[] };
      setProfile(nextProfile);
      setBars(daily.items);
      if (technicalResponse.ok) {
        setTechnical(
          (await technicalResponse.json()) as SecurityTechnicalPosition,
        );
      }
      if (chipHistoryResponse.ok) {
        const history = (await chipHistoryResponse.json()) as SecurityChipHistory;
        const latestChip = history.snapshots.at(-1);
        setChipHistory(history);
        if (latestChip) {
          setChipDistribution(latestChip);
          setSelectedChipDate(latestChip.trade_date);
        }
      }
      if (contextResponse.ok) {
        setContext((await contextResponse.json()) as SecurityResearchContext);
      }
      if (radarResponse.ok) {
        setRadar((await radarResponse.json()) as SecurityResearchRadarState);
      }
      if (modelResponse.ok) setModel((await modelResponse.json()) as AiModelState);
      if (deepAnalysisResponse.ok) {
        const currentAnalysis = (await deepAnalysisResponse.json()) as SecurityAnalysisState;
        setDeepAnalysis(currentAnalysis);
        setMessage(currentAnalysis.stale ? "基础证据已更新，建议重新生成" : "行情、市场、因子与门禁证据已对齐");
      } else if (deepAnalysisResponse.status === 404) {
        setMessage("证据已对齐，尚未生成AI综合研判");
      } else {
        setMessage("证据已对齐，已有综合研判暂不可读取");
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "证券研究证据读取失败");
    } finally {
      setLoading(false);
    }
  }, []);

  const selectChipDate = useCallback((tradeDate: string) => {
    const historical = chipHistory?.snapshots.find((item) => item.trade_date === tradeDate);
    if (historical) {
      setSelectedChipDate(tradeDate);
      setChipDistribution(historical);
      return;
    }
    if (chipHistory?.missing_dates.includes(tradeDate)) {
      setSelectedChipDate(tradeDate);
      setChipDistribution(undefined);
    }
  }, [chipHistory]);

  const loadFinancial = useCallback(
    async (current: SecuritySelection, cutoff: string) => {
      setFinancialLoading(true);
      setFinancialMessage("正在读取历史时点财报与估值证据");
      try {
        const encoded = encodeURIComponent(current.ts_code);
        const response = await fetch(
          `${API_BASE}/market/securities/${encoded}/financials?as_of=${encodeURIComponent(cutoff)}&limit=12`,
        );
        const body = (await response.json()) as SecurityFinancialState & {
          detail?: string;
        };
        if (!response.ok) throw new Error(body.detail ?? "财务证据暂不可用");
        setFinancial(body);
        setFinancialMessage(
          body.status === "ready"
            ? "财报、质量与估值证据已按研究截止日对齐"
            : body.status === "partial"
              ? "财务证据部分可用，缺失字段保持为空"
              : "研究截止日前尚无可用财务报表",
        );
      } catch (error) {
        setFinancialMessage(
          error instanceof Error ? error.message : "财务证据读取失败",
        );
      } finally {
        setFinancialLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    if (!selection) return;
    // State updates occur after the API requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTab("market");
    void loadEvidence(selection);
  }, [loadEvidence, selection]);

  useEffect(() => {
    if (!selection) return;
    const initialTimer = window.setTimeout(() => {
      void loadIntraday(selection);
    }, 0);
    const timer = window.setInterval(() => {
      void loadIntraday(selection);
    }, 60_000);
    return () => {
      window.clearTimeout(initialTimer);
      window.clearInterval(timer);
    };
  }, [loadIntraday, selection]);

  useEffect(() => () => {
    if (aiProgressTimer.current !== null) {
      window.clearInterval(aiProgressTimer.current);
    }
  }, []);

  useEffect(() => {
    if (!selection) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [onClose, selection]);

  function handleTabChange(nextTab: DrawerTab) {
    setTab(nextTab);
    if (
      nextTab === "financial"
      && selection
      && profile?.trade_date
      && !financial
      && !financialLoading
    ) {
      void loadFinancial(selection, profile.trade_date);
    }
  }

  async function generateAnalysis() {
    if (!selection) return;
    if (aiProgressTimer.current !== null) {
      window.clearInterval(aiProgressTimer.current);
    }
    setAiLoadingMode("deep");
    setAiProgress(6);
    const aiStartedAt = Date.now();
    aiProgressTimer.current = window.setInterval(() => {
      const elapsedSeconds = (Date.now() - aiStartedAt) / 1000;
      const estimated = elapsedSeconds <= 15
        ? 6 + (24 * elapsedSeconds / 15)
        : elapsedSeconds <= 60
          ? 30 + (45 * (elapsedSeconds - 15) / 45)
          : elapsedSeconds <= 120
            ? 75 + (13 * (elapsedSeconds - 60) / 60)
            : 88 + (4 * Math.min(60, elapsedSeconds - 120) / 60);
      setAiProgress(Math.min(92, Math.round(estimated)));
    }, 1000);
    setMessage(`${model?.provider_name ?? "AI模型"}正在进行量价、市场、因子与门禁证据交叉研究`);
    try {
      const response = await authFetch(`${API_BASE}/ai/security-analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ts_code: selection.ts_code,
          analysis_mode: "deep",
          regenerate: Boolean(deepAnalysis),
        }),
      });
      const body = (await response.json()) as SecurityAnalysisState & { detail?: string };
      if (!response.ok) throw new Error(body.detail ?? "AI个股研究解读生成失败");
      setAiProgress(100);
      setDeepAnalysis(body);
      setMessage("综合研判已归档，量价、市场、评级与门禁证据一致");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "AI个股研究解读生成失败");
    } finally {
      if (aiProgressTimer.current !== null) {
        window.clearInterval(aiProgressTimer.current);
        aiProgressTimer.current = null;
      }
      setAiLoadingMode(undefined);
      setAiProgress(0);
    }
  }

  if (!selection) return null;
  const displayedAnalysis = deepAnalysis;
  const percentBValue = Number(technical?.percent_b);
  const percentBMarker = Number.isFinite(percentBValue)
    ? Math.max(0, Math.min(100, (percentBValue * 100 + 20) / 140 * 100))
    : 50;
  const latestMoneyflow = context?.moneyflow[0];
  const quantRating = context?.quant_research_rating;
  const latestFinancial = financial?.reports[0];
  const financialCutoff = profile?.trade_date;
  const targetedQuote = selection ? targetedQuotes.get(selection.ts_code) : undefined;
  const tradingActivity = targetedQuote?.trading_activity;
  const targetedQuoteUsable = Boolean(
    targetedQuote?.trade_date
      && targetedQuote.price
      && (!profile?.trade_date || targetedQuote.trade_date >= profile.trade_date),
  );
  const activeIntraday: IntradaySecuritySnapshot | undefined = targetedQuoteUsable && targetedQuote
    ? {
        status: targetedQuote.status,
        session: targetedQuoteBatch?.session ?? "closed",
        trade_date: targetedQuote.trade_date,
        authority_date: profile?.trade_date ?? null,
        captured_at: targetedQuote.captured_at,
        source_event_time: targetedQuote.source_event_time,
        received_at: targetedQuote.received_at,
        freshness_status: targetedQuote.freshness_status,
        transport_latency_ms: targetedQuote.transport_latency_ms,
        open: targetedQuote.open,
        high: targetedQuote.high,
        low: targetedQuote.low,
        price: targetedQuote.price,
        previous_close: targetedQuote.previous_close,
        pct_change: targetedQuote.pct_change,
        volume: targetedQuote.volume,
        amount: targetedQuote.amount,
        vwap: targetedQuote.vwap,
        up_limit: targetedQuote.up_limit,
        down_limit: targetedQuote.down_limit,
        limit_source: targetedQuote.limit_source,
        ohlc_complete: Boolean(targetedQuote.open && targetedQuote.high && targetedQuote.low),
        source: targetedQuote.source,
        quality_status: targetedQuote.quality_status,
        coverage_ratio: null,
        capture_skew_ms: targetedQuote.age_seconds === null ? null : targetedQuote.age_seconds * 1000,
        duration_ms: targetedQuoteBatch?.latency_ms ?? null,
        age_seconds: targetedQuote.age_seconds,
        refresh_seconds: targetedQuoteBatch?.refresh_after_seconds ?? 3,
        evidence_boundary: targetedQuoteBatch?.evidence_boundary ?? "目标证券实时行情仅供人工核验。",
        manual_verification_status: intraday?.manual_verification_status ?? "not_applicable",
        manual_verified_at: intraday?.manual_verified_at ?? null,
        manual_verified_by: intraday?.manual_verified_by ?? null,
      }
    : intraday;
  const shadowQuoteReady = Boolean(
    activeIntraday?.trade_date
      && activeIntraday.price
      && (!profile?.trade_date || activeIntraday.trade_date >= profile.trade_date),
  );
  const quotePhaseLabel = !shadowQuoteReady
    ? "权威"
    : activeIntraday?.session === "open"
      ? "盘中"
      : activeIntraday?.session === "lunch"
        ? "午间"
        : activeIntraday?.session === "closed"
          ? "收盘快照"
          : "盘前参考";
  const displayedPrice = shadowQuoteReady ? activeIntraday?.price ?? null : profile?.close ?? null;
  const displayedChange = shadowQuoteReady
    ? activeIntraday?.pct_change ?? null
    : profile?.pct_change ?? null;
  const displayedAmount = shadowQuoteReady ? activeIntraday?.amount ?? null : profile?.amount ?? null;
  const displayedChangeNumber = Number(displayedChange ?? 0);
  const tradingCrossDiagnosis = tradingEvidenceDiagnosis(
    tradingActivity,
    technical,
    chipDistribution,
    displayedPrice,
  );
  const intradaySessionLabel = activeIntraday?.status === "stale"
    ? "降级快照"
    : activeIntraday?.status === "unavailable"
      ? "盘中快照未形成"
      : activeIntraday?.session === "open"
        ? "盘中实时"
        : activeIntraday?.session === "lunch"
          ? "午休冻结"
          : activeIntraday?.session === "closed"
            ? "收盘快照"
            : "等待开盘";
  const moneyflowBuckets = latestMoneyflow
    ? [
        ["特大单", Number(latestMoneyflow.buy_elg_amount ?? 0) - Number(latestMoneyflow.sell_elg_amount ?? 0)],
        ["大单", Number(latestMoneyflow.buy_lg_amount ?? 0) - Number(latestMoneyflow.sell_lg_amount ?? 0)],
        ["中单", Number(latestMoneyflow.buy_md_amount ?? 0) - Number(latestMoneyflow.sell_md_amount ?? 0)],
        ["小单", Number(latestMoneyflow.buy_sm_amount ?? 0) - Number(latestMoneyflow.sell_sm_amount ?? 0)],
      ] as Array<[string, number]>
    : [];
  const maxMoneyflowBucket = Math.max(
    1,
    ...moneyflowBuckets.map(([, value]) => Math.abs(value)),
  );

  return (
    <div className="security-research-layer" role="presentation">
      <button className="security-research-backdrop" type="button" aria-label="关闭个股研究抽屉" onClick={onClose} />
      <aside className="security-research-drawer" role="dialog" aria-modal="true" aria-labelledby="security-research-title">
        <header>
          <div>
            <span>SECURITY RESEARCH · EVIDENCE-GROUNDED</span>
            <h2 id="security-research-title">{selection.name}</h2>
            <p>{selection.ts_code} · {profile?.industry ?? selection.industry} · 权威日线截至 {profile?.trade_date ?? "—"}</p>
          </div>
          <button type="button" aria-label="关闭" onClick={onClose}>×</button>
        </header>

        <div className="security-profile-strip">
          <div><span>{quotePhaseLabel === "权威" ? "权威收盘" : `${quotePhaseLabel}价`}</span><strong>{numberText(displayedPrice)}</strong></div>
          <div><span>{quotePhaseLabel === "权威" ? "收盘涨跌幅" : `${quotePhaseLabel}涨跌幅`}</span><strong className={displayedChangeNumber > 0 ? "up" : displayedChangeNumber < 0 ? "down" : ""}>{percentText(displayedChange)}</strong></div>
          <div><span>{quotePhaseLabel === "权威" ? "权威成交额" : `${quotePhaseLabel}成交额`}</span><strong>{moneyText(displayedAmount)}</strong></div>
          <div><span>流通市值</span><strong>{moneyText(profile?.circulating_market_value ?? null)}</strong></div>
          <div><span>研究资格</span><strong>{stateText(profile?.eligible_for_research ?? null, "通过", "受限")}</strong></div>
        </div>

        <div className="security-market-clocks">
          <div data-state={activeIntraday?.status ?? "unavailable"}>
            <span>INTRADAY QUOTE</span>
            <strong>{intradaySessionLabel}</strong>
            <em>{targetedQuote
              ? `${new Date(targetedQuote.source_event_time ?? targetedQuote.captured_at).toLocaleString("zh-CN")} · ${targetedQuote.source.toUpperCase()} · ${targetQuoteFreshnessLabel(targetedQuote)}`
              : activeIntraday?.captured_at
                ? `${new Date(activeIntraday.source_event_time ?? activeIntraday.captured_at).toLocaleString("zh-CN")} · ${activeIntraday.source?.toUpperCase() ?? "TDX"} · ${activeIntraday.freshness_status === "unverified" ? "来源时间未核验" : `${activeIntraday.age_seconds ?? "—"}秒`}`
                : "等待合格盘中快照"}</em>
            {intraday?.manual_verification_status === "confirmed" ? (
              <em className="security-snapshot-verification-state" title={intraday.manual_verified_at ? `核验时间 ${new Date(intraday.manual_verified_at).toLocaleString("zh-CN")}` : undefined}>
                全量核验已通过 · {intraday.manual_verified_by ?? "已留痕"}
              </em>
            ) : null}
          </div>
          <div data-state="authority">
            <span>AUTHORITY DAILY</span>
            <strong>{profile?.trade_date ?? "尚未形成"}</strong>
            <em>{profile?.market_source ?? "PostgreSQL治理层"} · 仅权威日线参与研究计算</em>
          </div>
        </div>

        <div className="security-research-status">
          <span data-loading={loading}>{loading ? "读取中" : "权威证据"}</span>
          <strong>{message}</strong>
        </div>

        <nav className="security-research-tabs" role="tablist" aria-label="个股研究视图">
          {([['market', '走势与成交'], ['capital', '资金与盘口'], ['linkage', '同业与指数'], ['financial', '财务与估值'], ['factors', '因子画像'], ['technical', '技术位置'], ['events', '事件与数据'], ['ai', '九章AI']] as Array<[DrawerTab, string]>).map(([key, label]) => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => handleTabChange(key)}>{label}</button>
          ))}
        </nav>

        <div className="security-research-content">
          {tab === "market" && (
            <>
              <section className="security-evidence-panel">
                <div className="security-market-panel-heading">
                  <div className="security-section-heading"><span>PRICE · TREND · MOMENTUM</span><h3>前复权日K与技术共振</h3></div>
                  <div className="security-period-switch" aria-label="行情周期">
                    <button type="button" aria-pressed="true">日K</button>
                    <button type="button" disabled title="分钟K采集契约尚未启用">分时</button>
                    <button type="button" disabled title="分钟K采集契约尚未启用">1分钟</button>
                    <button type="button" disabled title="分钟K采集契约尚未启用">5分钟</button>
                  </div>
                </div>
                {activeIntraday && (
                  <div className="security-intraday-strip" data-state={activeIntraday.status}>
                    <div><span>行情状态</span><strong>{intradaySessionLabel}</strong></div>
                    <div><span>当前 / 昨收</span><strong>{numberText(activeIntraday.price)} / {numberText(activeIntraday.previous_close)}</strong></div>
                    <div><span>VWAP</span><strong>{numberText(activeIntraday.vwap)}</strong></div>
                    <div><span>累计成交额</span><strong>{moneyText(activeIntraday.amount)}</strong></div>
                    <div><span>行情来源</span><strong>{activeIntraday.source?.toUpperCase() ?? "—"}</strong></div>
                    <div><span>行情时差</span><strong>{activeIntraday.age_seconds === null ? "—" : `${activeIntraday.age_seconds}秒`}</strong></div>
                  </div>
                )}
                {tradingActivity && (
                  <div className="security-trading-activity" data-state={tradingActivity.status}>
                    <div className="security-trading-activity-lead">
                      <span>TRADING ACTIVITY</span>
                      <strong>交易活跃度</strong>
                      <em>{tradingActivity.phase === "intraday_estimate" ? "盘中估算" : tradingActivity.phase === "post_close_estimate" ? "盘后估算待权威" : "盘后权威"} · {tradingActivity.as_of ?? "—"}</em>
                    </div>
                    <div className="security-trading-activity-metrics">
                      <article>
                        <span>量比</span>
                        <strong>{numberText(tradingActivity.volume_ratio)}</strong>
                        <em>{tradingActivity.volume_label}</em>
                      </article>
                      <article>
                        <span>换手率</span>
                        <strong>{percentText(tradingActivity.turnover_rate)}</strong>
                        <em>{tradingActivity.turnover_label}</em>
                      </article>
                      <article>
                        <span>自由换手率</span>
                        <strong>{percentText(tradingActivity.turnover_rate_free)}</strong>
                        <em>{tradingActivity.share_basis_date ? `股本口径 ${tradingActivity.share_basis_date}` : "自由流通股本待补"}</em>
                      </article>
                      <article>
                        <span>252日换手分位</span>
                        <strong>{tradingActivity.turnover_percentile_252 === null ? "—" : `${numberText(tradingActivity.turnover_percentile_252, 1)}%`}</strong>
                        <em>{tradingActivity.history_sample_count}个权威样本</em>
                      </article>
                      <article>
                        <span>行业换手分位</span>
                        <strong>{tradingActivity.industry_turnover_percentile === null ? "—" : `${numberText(tradingActivity.industry_turnover_percentile, 1)}%`}</strong>
                        <em>{tradingActivity.industry_sample_count}只同业</em>
                      </article>
                    </div>
                    <div className="security-trading-activity-diagnosis">
                      <span>量价诊断</span>
                      <strong>{tradingActivity.diagnosis}</strong>
                      <em title={tradingActivity.evidence_boundary}>盘中值仅供人工观察，不改变排名、评级和门禁</em>
                    </div>
                  </div>
                )}
                <div className="security-indicator-toolbar">
                  <div><span>主图</span>{([['ma', 'MA均线'], ['boll', 'BOLL'], ['plain', '纯K线']] as Array<[PriceOverlayMode, string]>).map(([key, label]) => <button key={key} type="button" aria-pressed={overlayMode === key} onClick={() => setOverlayMode(key)}>{label}</button>)}</div>
                  <div><span>副图</span>{([['macd', 'MACD'], ['kdj', 'KDJ'], ['rsi', 'RSI(14)']] as Array<[TechnicalIndicatorMode, string]>).map(([key, label]) => <button key={key} type="button" aria-pressed={indicatorMode === key} onClick={() => setIndicatorMode(key)}>{label}</button>)}</div>
                  {chipDistribution?.status === "ready" && chipDistribution.distribution.length > 0 ? <div className="security-chip-visibility-control"><span>侧栏</span><button type="button" aria-expanded={chipExpanded} aria-controls="security-chip-distribution-panel" onClick={() => setChipExpanded((current) => !current)}>{chipExpanded ? "收起筹码" : "展开筹码"}</button></div> : null}
                  <em>一次只显示一组副图 · 盘中值不参与日线确认</em>
                </div>
                {technical?.resonance && (
                  <div className="security-resonance-panel" data-state={technical.resonance.status}>
                    <div className="security-resonance-lead">
                      <span>FIVE-DIMENSION RESONANCE</span>
                      <strong>{technical.resonance.label}</strong>
                      <em>偏强 {technical.resonance.bullish_count} · 偏弱 {technical.resonance.bearish_count} · 中性 {technical.resonance.neutral_count}</em>
                    </div>
                    <div className="security-resonance-items">
                      {technical.resonance.items.map((item) => <article key={item.code} data-direction={item.direction}><span>{item.label}</span><strong>{item.state}</strong><p>{item.evidence}</p></article>)}
                    </div>
                  </div>
                )}
                <div className="security-cross-evidence" data-state={tradingCrossDiagnosis.label.includes("冲突") ? "conflicted" : tradingCrossDiagnosis.label.includes("偏强") || tradingCrossDiagnosis.label.includes("偏弱") ? "aligned" : "neutral"}>
                  <div className="security-cross-evidence-lead">
                    <span>PRICE · VOLUME · CHIP</span>
                    <strong>{tradingCrossDiagnosis.label}</strong>
                    <em>偏强 {tradingCrossDiagnosis.bullish} · 偏弱 {tradingCrossDiagnosis.bearish} · 有效 {tradingCrossDiagnosis.known}/4</em>
                  </div>
                  <div className="security-cross-evidence-items">
                    {tradingCrossDiagnosis.items.map((item) => (
                      <article key={item.label} data-direction={item.direction}>
                        <span>{item.label}</span>
                        <strong>{item.state}</strong>
                        <p>{item.evidence}</p>
                      </article>
                    ))}
                  </div>
                </div>
                <div className="security-market-chart-layout" data-chip-ready={chipExpanded && chipDistribution?.status === "ready" && chipDistribution.distribution.length > 0}>
                  <SecurityCandleChart bars={bars} intraday={activeIntraday} technical={technical} overlayMode={overlayMode} indicatorMode={indicatorMode} selectedTradeDate={selectedChipDate} onTradeDateSelect={selectChipDate} />
                  {chipExpanded && chipDistribution?.status === "ready" && chipDistribution.distribution.length > 0 ? <div id="security-chip-distribution-panel"><SecurityChipDistributionChart key={`${chipDistribution.ts_code}-${chipDistribution.trade_date}`} data={chipDistribution} authorityClose={bars.find((item) => item.trade_date === chipDistribution.trade_date)?.close ?? null} authorityTradeDate={chipDistribution.trade_date} /></div> : null}
                </div>
                <SecurityChipHistoryChart data={chipHistory} selectedTradeDate={selectedChipDate} onSelect={selectChipDate} />
                {bars[0] && <footer>权威日线 {bars[0].source} · 批次 {bars[0].source_batch_id.slice(0, 8)} · 指标 {technical?.indicator_suite_version ?? "尚未形成"} · {bars.length} 个交易日{shadowQuoteReady ? ` · ${quotePhaseLabel}参考 ${activeIntraday?.source?.toUpperCase() ?? "TDX"} · ${intradaySessionLabel} · 仅核验人工执行` : ""}</footer>}
              </section>
              <section className="security-valuation-grid">
                <div><span>PE TTM</span><strong>{numberText(profile?.pe_ttm ?? null)}</strong></div>
                <div><span>PB</span><strong>{numberText(profile?.pb ?? null)}</strong></div>
                <div><span>PS TTM</span><strong>{numberText(profile?.ps_ttm ?? null)}</strong></div>
                <div><span>股息率 TTM</span><strong>{percentText(profile?.dividend_yield_ttm ?? null)}</strong></div>
                <div><span>权威换手率</span><strong>{percentText(profile?.turnover_rate ?? null)}</strong></div>
                <div><span>权威量比</span><strong>{numberText(profile?.volume_ratio ?? null)}</strong></div>
              </section>
            </>
          )}

          {tab === "capital" && (
            <>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>ORDER-SIZE MONEY FLOW</span><h3>主动买卖资金分档</h3></div>
                {latestMoneyflow ? (
                  <>
                    <div className="security-moneyflow-summary">
                      <div><span>数据日</span><strong>{latestMoneyflow.trade_date}</strong></div>
                      <div><span>供应商主力净额</span><strong className={Number(latestMoneyflow.net_mf_amount) >= 0 ? "up" : "down"}>{moneyText(latestMoneyflow.net_mf_amount)}</strong></div>
                      <div><span>可用边界</span><strong>盘后</strong></div>
                      <div><span>质量状态</span><strong>已验证</strong></div>
                    </div>
                    <div className="security-moneyflow-bars">
                      {moneyflowBuckets.map(([label, value]) => (
                        <article key={label}>
                          <span>{label}</span>
                          <i><b data-sign={value < 0 ? "negative" : "positive"} style={{ width: `${Math.abs(value) / maxMoneyflowBucket * 100}%` }} /></i>
                          <strong className={value >= 0 ? "up" : "down"}>{value > 0 ? "+" : ""}{moneyText(String(value))}</strong>
                        </article>
                      ))}
                    </div>
                    <footer>来源 {latestMoneyflow.source} · 批次 {latestMoneyflow.source_batch_id.slice(0, 8)} · 金额统一为人民币元 · 仅作盘后证据</footer>
                  </>
                ) : <div className="security-research-empty"><strong>资金分档尚无有效记录</strong><p>不会根据成交额或涨跌幅反推大中小单；请先执行市场证据同步。</p></div>}
              </section>
              <section className="security-capital-grid">
                <article className="market-orderbook-contract">
                  <div><span>收盘盘口快照</span><strong>Imbalance —</strong></div>
                  <div className="market-orderbook-ladder">
                    {["卖五", "卖四", "卖三", "卖二", "卖一", "买一", "买二", "买三", "买四", "买五"].map((level) => <p data-side={level.startsWith("卖") ? "ask" : "bid"} key={level}><span>{level}</span><strong>—</strong><em>—</em></p>)}
                  </div>
                  <small>待通达信接收器归档收盘五档；未接入前不计算承接或抛压。</small>
                </article>
                <article className="market-margin-contract">
                  <div><span>融资融券趋势</span><strong>{context?.margin?.length ? "已接入" : "暂无记录"}</strong></div>
                  {context?.margin?.length ? (
                    <div className="security-margin-list">
                      {context.margin.slice(0, 8).map((item) => (
                        <p key={item.trade_date}><time>{item.trade_date}</time><span>融资余额 {moneyText(item.financing_balance)}</span><strong>融资买入 {moneyText(item.financing_buy)}</strong></p>
                      ))}
                    </div>
                  ) : <div className="market-margin-empty"><i /><strong>等待两融明细通过质量门禁</strong></div>}
                  <small>来源 · Tushare margin_detail · 交易所次日上午披露口径，不回写为当日盘中已知</small>
                </article>
              </section>
              <CapitalDataPlaceholder title="北向持仓变化" detail="等待沪深股通持股明细完成历史时点与复权校验。" source="计划来源 · 授权沪深股通持股明细" />
              <p className="security-evidence-note">资金分档和两融按供应商原始口径独立落库；盘口仍等待通达信接收器归档。不根据K线、成交额或涨跌幅生成替代数值，所有记录均保留来源、批次与披露边界。</p>
            </>
          )}

          {tab === "linkage" && (
            <>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>INDUSTRY LINKAGE</span><h3>同业联动与相对表现</h3></div>
                {context?.industry_linkage ? (
                  <>
                    <div className="security-linkage-summary">
                      <div><span>行业</span><strong>{context.industry_linkage.industry}</strong></div>
                      <div><span>行业样本</span><strong>{context.industry_linkage.security_count}只</strong></div>
                      <div><span>个股排名</span><strong>{context.industry_linkage.selected_rank ?? "—"}/{context.industry_linkage.security_count}</strong></div>
                      <div><span>相对行业</span><strong className={Number(context.industry_linkage.selected_excess_return) >= 0 ? "up" : "down"}>{percentText(context.industry_linkage.selected_excess_return)}</strong></div>
                    </div>
                    <div className="security-peer-table">
                      <div className="security-peer-head"><span>排名 / 证券</span><span>涨跌幅</span><span>成交额</span></div>
                      {context.industry_linkage.peers.map((peer) => (
                        <div data-selected={peer.is_selected} key={peer.ts_code}>
                          <span><i>{peer.rank}</i><strong>{peer.name}</strong><em>{peer.ts_code}</em></span>
                          <strong className={Number(peer.pct_change) >= 0 ? "up" : "down"}>{percentText(peer.pct_change)}</strong>
                          <em>{moneyText(peer.amount)}</em>
                        </div>
                      ))}
                    </div>
                    <footer>{context.industry_linkage.trade_date} · {context.industry_linkage.classification_boundary}</footer>
                  </>
                ) : <div className="security-research-empty">当前证券缺少可核验的同业横截面</div>}
              </section>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>INDEX CORRELATION</span><h3>主要指数联动</h3></div>
                <div className="security-index-grid">
                  {context?.index_correlations?.map((item) => (
                    <article key={item.code}>
                      <span>{item.name}<em>{item.code}</em></span>
                      <strong>{item.correlation === null ? "样本不足" : item.correlation.toFixed(3)}</strong>
                      <i><b style={{ width: `${item.correlation === null ? 0 : Math.abs(item.correlation) * 100}%` }} data-sign={Number(item.correlation) < 0 ? "negative" : "positive"} /></i>
                      <small>共同收益样本 {item.sample_count} · 指数截止 {item.index_data_date ?? "—"}</small>
                    </article>
                  ))}
                </div>
                <footer>{context?.index_correlation_message ?? "等待通达信指数序列"}</footer>
              </section>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>POINT-IN-TIME INDEX MEMBERSHIP</span><h3>指数成分与权重</h3></div>
                {context?.index_weights?.length ? (
                  <div className="security-index-membership">
                    {context.index_weights.map((item) => <article key={item.index_code}><span>{item.index_code}</span><strong>{numberText(item.weight, 4)}%</strong><small>权重日 {item.trade_date} · {item.source} · 批次 {item.source_batch_id.slice(0, 8)}</small></article>)}
                  </div>
                ) : <div className="security-research-empty"><strong>暂无时点化指数权重</strong><p>系统不会用当前成分关系回填历史。</p></div>}
                {context?.concepts?.length ? (
                  <div className="security-index-membership">
                    {context.concepts.slice(0, 12).map((item) => (
                      <article key={item.concept_code}>
                        <span>{item.concept_name}</span>
                        <strong>{item.is_current ? "当前成分" : "历史成分"}</strong>
                        <small>{item.concept_code} · 纳入 {item.in_date ?? "未披露"} · {item.source}</small>
                      </article>
                    ))}
                  </div>
                ) : null}
              </section>
              <p className="security-evidence-note">指数相关性衡量共同交易日日收益的线性同步；成分权重是时点化事实。指数贡献度仍需联合指数收益口径验收后才展示。</p>
            </>
          )}

          {tab === "financial" && (
            financialLoading && !financial ? (
              <div className="security-research-empty">
                <strong>正在读取历史时点财务证据</strong>
                <p>仅查询研究截止日前已经公开的报告版本，不使用当前报表回填历史。</p>
              </div>
            ) : financial && latestFinancial ? (
              <>
                <section className="security-evidence-panel">
                  <div className="security-section-heading">
                    <span>FINANCIAL SNAPSHOT · POINT-IN-TIME</span>
                    <h3>最新已知财务摘要</h3>
                  </div>
                  <div className="security-financial-summary">
                    <div><span>报告期</span><strong>{latestFinancial.report_period}</strong><em>已知日 {latestFinancial.known_at}</em></div>
                    <div><span>营业收入</span><strong>{financialAmountText(latestFinancial.revenue)}</strong><em>同比 {percentText(latestFinancial.revenue_yoy)}</em></div>
                    <div><span>归母净利润</span><strong>{financialAmountText(latestFinancial.net_profit_parent)}</strong><em>同比 {percentText(latestFinancial.net_profit_parent_yoy)}</em></div>
                    <div><span>扣非净利润</span><strong>{financialAmountText(latestFinancial.deducted_net_profit)}</strong><em>同比 {percentText(latestFinancial.deducted_net_profit_yoy)}</em></div>
                    <div><span>经营现金流</span><strong>{financialAmountText(latestFinancial.operating_cash_flow)}</strong><em>现金/净利 {ratioPercentText(latestFinancial.operating_cash_flow_to_net_profit)}</em></div>
                    <div><span>证据状态</span><strong>{latestFinancial.quality_status === "valid" ? "完整" : "部分可用"}</strong><em>{latestFinancial.is_restated ? "重述版本" : "原始版本"}</em></div>
                  </div>
                  <footer>来源 {latestFinancial.source} · 批次 {latestFinancial.source_batch_id.slice(0, 8)} · 公告日 {latestFinancial.announcement_date} · {financialMessage}</footer>
                </section>

                <section className="security-evidence-panel">
                  <div className="security-section-heading">
                    <span>REVENUE · PROFIT · OPERATING CASH FLOW</span>
                    <h3>财务表现趋势</h3>
                  </div>
                  <SecurityFinancialTrendChart reports={financial.reports} />
                  <footer>最近 {financial.reports.length} 个已知报告期 · 中报与季报金额为年内累计口径，不等同于单季度值</footer>
                </section>

                <section className="security-financial-grid">
                  <article className="security-evidence-panel">
                    <div className="security-section-heading"><span>PROFITABILITY & QUALITY</span><h3>盈利能力与现金质量</h3></div>
                    <div className="security-financial-metrics">
                      <div><span>ROE</span><strong>{percentText(latestFinancial.roe)}</strong></div>
                      <div><span>毛利率</span><strong>{percentText(latestFinancial.gross_margin)}</strong></div>
                      <div><span>净利率</span><strong>{percentText(latestFinancial.net_margin)}</strong></div>
                      <div><span>每股收益</span><strong>{numberText(latestFinancial.eps, 3)}</strong></div>
                      <div><span>现金/净利</span><strong>{ratioPercentText(latestFinancial.operating_cash_flow_to_net_profit)}</strong></div>
                      <div><span>数据口径</span><strong>合并报表</strong></div>
                    </div>
                  </article>
                  <article className="security-evidence-panel">
                    <div className="security-section-heading"><span>BALANCE SHEET</span><h3>资产结构与有息负债</h3></div>
                    <div className="security-financial-metrics">
                      <div><span>总资产</span><strong>{financialAmountText(latestFinancial.total_assets)}</strong></div>
                      <div><span>总负债</span><strong>{financialAmountText(latestFinancial.total_liabilities)}</strong></div>
                      <div><span>货币资金</span><strong>{financialAmountText(latestFinancial.cash_and_equivalents)}</strong></div>
                      <div><span>应收 / 存货</span><strong>{financialAmountText(latestFinancial.accounts_receivable)}</strong><em>{financialAmountText(latestFinancial.inventories)}</em></div>
                      <div><span>短期 / 长期借款</span><strong>{financialAmountText(latestFinancial.short_term_borrowings)}</strong><em>{financialAmountText(latestFinancial.long_term_borrowings)}</em></div>
                      <div><span>商誉</span><strong>{financialAmountText(latestFinancial.goodwill)}</strong></div>
                    </div>
                    <footer>资产负债表仅在供应商公告日后进入研究；金融行业科目结构与普通企业不可直接横向比较。</footer>
                  </article>
                  <article className="security-evidence-panel">
                    <div className="security-section-heading"><span>SOLVENCY & VALUATION</span><h3>偿债能力与估值位置</h3></div>
                    <div className="security-financial-metrics">
                      <div><span>资产负债率</span><strong>{financial.industry_profile === "financial" ? "不适用" : percentText(latestFinancial.debt_to_assets)}</strong></div>
                      <div><span>流动比率</span><strong>{financial.industry_profile === "financial" ? "不适用" : numberText(latestFinancial.current_ratio, 2)}</strong></div>
                      <div><span>PE TTM</span><strong>{numberText(financial.valuation?.pe_ttm ?? null, 2)}</strong><em>252日 {ratioLevelText(financial.valuation?.pe_percentile_252 ?? null)}</em></div>
                      <div><span>PB</span><strong>{numberText(financial.valuation?.pb ?? null, 2)}</strong><em>252日 {ratioLevelText(financial.valuation?.pb_percentile_252 ?? null)}</em></div>
                      <div><span>PS TTM</span><strong>{numberText(financial.valuation?.ps_ttm ?? null, 2)}</strong></div>
                      <div><span>股息率 TTM</span><strong>{percentText(financial.valuation?.dividend_yield_ttm ?? null)}</strong><em>252日 {ratioLevelText(financial.valuation?.dividend_yield_percentile_252 ?? null)}</em></div>
                    </div>
                    <footer>估值日 {financial.valuation?.trade_date ?? "—"} · 历史样本 {financial.valuation?.history_sample_count ?? 0} · 金融行业不套用普通企业偿债指标</footer>
                  </article>
                  <article className="security-evidence-panel security-company-profile-card">
                    <div className="security-section-heading"><span>COMPANY PROFILE</span><h3>公司概况与上市信息</h3></div>
                    <div className="security-financial-metrics">
                      <div><span>成立日期</span><strong>{profile?.setup_date ?? "—"}</strong></div>
                      <div><span>上市日期</span><strong>{profile?.list_date ?? "—"}</strong></div>
                      <div><span>注册资本</span><strong>{registeredCapitalText(profile?.registered_capital_wan ?? null)}</strong></div>
                      <div><span>所在地区</span><strong>{[profile?.company_province ?? profile?.area, profile?.company_city].filter(Boolean).join(" · ") || "—"}</strong></div>
                      <div><span>上市市场</span><strong>{profile ? `${exchangeText(profile.exchange)} · ${profile.market ?? "—"}` : "—"}</strong></div>
                      <div><span>员工人数</span><strong>{profile?.employees === null || profile?.employees === undefined ? "—" : `${numberText(profile.employees, 0)}人`}</strong></div>
                    </div>
                    <div className="security-company-profile-detail">
                      <div><span>主要业务</span><strong>{profile?.main_business ?? "公司资料快照待同步"}</strong></div>
                      <div><span>法人代表 / 总经理</span><strong>{executiveText(profile?.legal_representative ?? null, profile?.general_manager ?? null)}</strong></div>
                      {companyWebsiteUrl(profile?.website ?? null) ? (
                        <a href={companyWebsiteUrl(profile?.website ?? null) ?? undefined} target="_blank" rel="noreferrer">访问公司主页</a>
                      ) : null}
                    </div>
                    <footer>资料观察日 {profile?.company_observed_on ?? "—"} · 来源 {profile?.company_source ?? "待同步"} · 当前参考资料，不回填历史研究</footer>
                  </article>
                </section>

                <section className="security-evidence-panel">
                  <div className="security-section-heading">
                    <span>SHAREHOLDER STRUCTURE · POINT-IN-TIME</span>
                    <h3>股东与筹码</h3>
                  </div>
                  {financial.shareholder_structure.status === "unavailable" ? (
                    <div className="security-research-empty">
                      <strong>研究截止日前尚无可用股东结构证据</strong>
                      <p>空状态不代表公司没有股东数据，只表示公告日增量尚未覆盖该证券。</p>
                    </div>
                  ) : (
                    <>
                      <div className="security-financial-summary">
                        <div><span>股东户数变动</span><strong>{ratioPercentText(financial.shareholder_structure.holder_count_change_ratio)}</strong><em>减少代表筹码趋于集中</em></div>
                        <div><span>可识别机构持股</span><strong>{percentText(financial.shareholder_structure.identifiable_institution_holding_ratio)}</strong><em>仅前十大流通股东</em></div>
                        <div><span>可识别机构数</span><strong>{financial.shareholder_structure.identifiable_institution_count}</strong><em>比例可用 {financial.shareholder_structure.institution_ratio_coverage_count} 家</em></div>
                        <div><span>连续两期增持</span><strong>{financial.shareholder_structure.institution_increase_count} 家</strong><em>新进入 {financial.shareholder_structure.new_identifiable_institution_count} 家另列</em></div>
                        <div><span>第一大股东比例</span><strong>{percentText(financial.shareholder_structure.first_shareholder_holding_ratio)}</strong><em>{financial.shareholder_structure.first_shareholder_name ?? "未披露"}</em></div>
                        <div><span>生产评分</span><strong>锁定</strong><em>研究上限 {ratioLevelText(financial.shareholder_structure.research_weight_ceiling)}</em></div>
                      </div>
                      <SecurityShareholderPriceVolumeChart
                        bars={bars}
                        holderNumbers={financial.shareholder_structure.holder_numbers}
                      />
                      <div className="security-financial-table shareholder-holder-table">
                        <div className="is-head"><span>前十大流通股东</span><span>持股数量</span><span>持股比例</span><span>机构识别</span><span>报告期</span><span>来源</span></div>
                        {financial.shareholder_structure.top_float_holders.map((item) => (
                          <div key={`${item.holder_name}-${financial.shareholder_structure.latest_float_report_period}`}>
                            <span data-label="股东"><strong>{item.holder_name}</strong></span>
                            <span data-label="持股数量"><strong>{financialAmountText(item.hold_amount)}</strong></span>
                            <span data-label="持股比例"><strong>{percentText(item.hold_ratio)}</strong></span>
                            <span data-label="机构识别"><strong>{item.identifiable_institution ? "规则可识别" : "未识别"}</strong></span>
                            <span data-label="报告期"><strong>{financial.shareholder_structure.latest_float_report_period ?? "—"}</strong></span>
                            <span data-label="来源"><strong>{item.source}</strong></span>
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                  <footer>已知日 {financial.shareholder_structure.latest_known_at ?? "—"} · 陈旧度 {financial.shareholder_structure.staleness_days ?? "—"} 日 · 控股股东比例未获官方身份字段，禁止用第一大股东替代</footer>
                  <p className="security-evidence-note">{financial.shareholder_structure.evidence_boundary}</p>
                </section>

                <section className="security-evidence-panel">
                  <div className="security-section-heading"><span>REPORT LEDGER</span><h3>历史时点财报账本</h3></div>
                  <div className="security-financial-table">
                    <div className="is-head"><span>报告期 / 可用日</span><span>营收 / 同比</span><span>归母利润 / 同比</span><span>经营现金流</span><span>ROE / 毛利率</span><span>状态</span></div>
                    {financial.reports.map((item) => (
                      <div key={`${item.report_period}-${item.known_at}`}>
                        <span data-label="报告期 / 可用日"><strong>{item.report_period}</strong><em>{item.known_at}</em></span>
                        <span data-label="营收 / 同比"><strong>{financialAmountText(item.revenue)}</strong><em>{percentText(item.revenue_yoy)}</em></span>
                        <span data-label="归母利润 / 同比"><strong>{financialAmountText(item.net_profit_parent)}</strong><em>{percentText(item.net_profit_parent_yoy)}</em></span>
                        <span data-label="经营现金流"><strong>{financialAmountText(item.operating_cash_flow)}</strong><em>现金/净利 {ratioPercentText(item.operating_cash_flow_to_net_profit)}</em></span>
                        <span data-label="ROE / 毛利率"><strong>{percentText(item.roe)}</strong><em>{percentText(item.gross_margin)}</em></span>
                        <span data-label="证据状态"><strong>{item.quality_status === "valid" ? "完整" : "部分"}</strong><em>{item.is_restated ? "重述" : item.report_type}</em></span>
                      </div>
                    ))}
                  </div>
                </section>

                <section className="security-evidence-panel">
                  <div className="security-section-heading"><span>CAPABILITY BOUNDARY</span><h3>尚未开放的财务能力</h3></div>
                  <div className="security-financial-pending">
                    {financial.unavailable_capabilities.map((item) => <span key={item}>{item}</span>)}
                  </div>
                </section>
                <p className="security-evidence-note">{financial.evidence_boundary}</p>
              </>
            ) : (
              <div className="security-research-empty">
                <strong>{financial ? "研究截止日前尚无可用财务报表" : "财务证据读取失败"}</strong>
                <p>{financialMessage || "空状态不代表公司没有财报，只表示规范层没有通过时点与质量门禁的记录。"}</p>
                {!financial && selection && financialCutoff && (
                  <button
                    type="button"
                    onClick={() => void loadFinancial(selection, financialCutoff)}
                  >
                    重新读取财务证据
                  </button>
                )}
              </div>
            )
          )}

          {tab === "factors" && (
            <>
              {radar ? (
                <section className="security-evidence-panel security-radar-panel">
                  <div className="security-section-heading">
                    <span>FIVE-DIMENSION RESEARCH PROFILE</span>
                    <h3>五维研究画像</h3>
                  </div>
                  <SecurityResearchRadar radar={radar} onNavigate={handleTabChange} />
                  <footer>{radar.as_of} · {radar.score_version} · 不计算综合总分 · 生产评分关闭</footer>
                  <p className="security-evidence-note">{radar.evidence_boundary}</p>
                </section>
              ) : (
                <section className="security-evidence-panel">
                  <div className="security-research-empty">
                    <strong>五维研究画像暂不可用</strong>
                    <p>缺失维度保持为空，不使用行情涨跌或其他指标推测替代。</p>
                  </div>
                </section>
              )}
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>CROSS-SECTIONAL EXPOSURE</span><h3>最新因子暴露</h3></div>
                <div className="security-factor-list">
                  {factorRows.map((factor) => {
                    const exposure = profile?.[factor.code];
                    const parsed = typeof exposure === "number" ? exposure : null;
                    return <article key={factor.label}>
                      <div><span>{factor.label}</span><strong className={parsed !== null && parsed > 0 ? "up" : parsed !== null && parsed < 0 ? "down" : ""}>{numberText(parsed, 3)}</strong></div>
                      <i><b style={{ width: `${parsed === null ? 0 : Math.min(100, Math.abs(parsed) / 3 * 100)}%` }} data-sign={parsed !== null && parsed < 0 ? "negative" : "positive"} /></i>
                      <p>{factor.description} · 原始值 {numberText((profile?.[factor.raw] as string | null | undefined) ?? null, 4)}</p>
                    </article>;
                  })}
                </div>
                <footer>因子日 {profile?.factor_trade_date ?? "—"} · 信号可用日 {profile?.signal_available_date ?? "—"} · {profile?.preprocessing_version ?? "等待预处理版本"}</footer>
              </section>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>PERCENTILE PROFILE</span><h3>横截面与252日历史分位</h3></div>
                <div className="security-percentile-list">
                  {context?.factor_percentiles?.map((factor) => (
                    <article key={factor.factor_code}>
                      <div><strong>{factor.label}</strong><span>横截面 {numberText(factor.cross_section_percentile, 1)}%</span><span>历史 {numberText(factor.history_percentile_252, 1)}%</span></div>
                      <div className="percentile-track cross"><i style={{ width: `${factor.cross_section_percentile ?? 0}%` }} /></div>
                      <div className="percentile-track history"><i style={{ width: `${factor.history_percentile_252 ?? 0}%` }} /></div>
                      <p>{factor.interpretation} · 横截面 {factor.cross_section_sample_count} · 历史 {factor.history_sample_count}</p>
                    </article>
                  ))}
                </div>
              </section>
              <section className="security-gate-grid">
                <div><span>ST状态</span><strong>{profile?.st_status_known ? stateText(profile.is_st, "ST", "非ST") : "未知"}</strong></div>
                <div><span>涨跌停状态</span><strong>{profile?.price_limit_known ? profile.close_at_up_limit ? "涨停收盘" : profile.close_at_down_limit ? "跌停收盘" : "非涨跌停" : "未知"}</strong></div>
                <div><span>观察可交易</span><strong>{stateText(profile?.observed_tradeable ?? null, "是", "否")}</strong></div>
                <div><span>研究资格</span><strong>{stateText(profile?.eligible_for_research ?? null, "通过", "受限")}</strong></div>
              </section>
              {profile?.restriction_reasons.length ? <div className="security-restrictions"><span>限制原因</span>{profile.restriction_reasons.map((reason) => <code key={reason}>{reason}</code>)}</div> : null}
              <section className="security-quant-rating" data-status={quantRating?.status ?? "unrated"}>
                <div className="security-quant-rating-heading">
                  <div>
                    <span>20D QUANT RESEARCH RATING</span>
                    <h3>20日量化研究评级</h3>
                  </div>
                  <div className="security-quant-rating-result">
                    <em>{quantRating?.status === "rated" ? "正式评级" : quantRating?.status === "research_live" ? "研究评级可用" : "评级证据不足"}</em>
                    <strong>{quantRating?.display_label ?? "暂不评级"}</strong>
                  </div>
                </div>
                <div className="security-quant-rating-scale" aria-label="量化研究评级五档刻度">
                  {quantRatingScale.map((item) => (
                    <div
                      key={item.code}
                      data-rating={item.code}
                      data-active={quantRating?.rating === item.code}
                    >
                      <i />
                      <span>{item.label}</span>
                    </div>
                  ))}
                </div>
                <div className="security-quant-rating-metrics">
                  <div><span>评级周期</span><strong>{quantRating?.horizon_trading_days ?? 20}个交易日</strong></div>
                  <div><span>横截面评分</span><strong>{quantRating?.score != null ? `${Number(quantRating.score).toFixed(1)}/100` : "—"}</strong></div>
                  <div><span>模型可信度</span><strong>{quantRatingConfidenceLabels[quantRating?.confidence ?? "unavailable"]}</strong></div>
                  <div><span>输入证据完整度</span><strong>{quantRating ? `${Math.round(Number(quantRating.input_coverage) * 100)}%` : "—"}</strong></div>
                </div>
                <div className="security-challenger-evidence">
                  <div>
                    <span>LightGBM并行分位</span>
                    <strong>{quantRating?.challenger_scores?.algorithms?.lightgbm_lambdarank ? `${Number(quantRating.challenger_scores.algorithms.lightgbm_lambdarank.universe_percentile).toFixed(1)}%` : "—"}</strong>
                    <em>{quantRating?.challenger_scores?.algorithms?.lightgbm_lambdarank ? `第 ${quantRating.challenger_scores.algorithms.lightgbm_lambdarank.universe_rank} / ${quantRating.challenger_scores.algorithms.lightgbm_lambdarank.universe_count}` : "等待最新日推理"}</em>
                  </div>
                  <div>
                    <span>XGBoost并行分位</span>
                    <strong>{quantRating?.challenger_scores?.algorithms?.xgboost_ranker ? `${Number(quantRating.challenger_scores.algorithms.xgboost_ranker.universe_percentile).toFixed(1)}%` : "—"}</strong>
                    <em>{quantRating?.challenger_scores?.algorithms?.xgboost_ranker ? `第 ${quantRating.challenger_scores.algorithms.xgboost_ranker.universe_rank} / ${quantRating.challenger_scores.algorithms.xgboost_ranker.universe_count}` : "等待最新日推理"}</em>
                  </div>
                  <p>挑战模型仅作同日并行证据，暂不改变线性评级、不自动下单。</p>
                </div>
                <div className="security-quant-rating-body">
                  <div>
                    <span>当前阻断</span>
                    <p>{quantRating?.blocking_reasons.join(" · ") || quantRating?.warnings.join(" · ") || "评级证据已通过"}</p>
                  </div>
                  <div>
                    <span>评级方法</span>
                    <p>{quantRating?.methodology ?? "等待20日评级模型完成滚动样本外校准。"}</p>
                  </div>
                </div>
                <footer>
                  因子日 {quantRating?.factor_date ?? "—"} · 信号可用日 {quantRating?.signal_available_date ?? "—"} · 横截面 {quantRating?.universe_count ?? 0}只 · {quantRating?.model_version ?? "jz-quant-rating-20d-contract-v1"} · 仅供量化研究 · 人工决策 · 不自动下单
                </footer>
              </section>
              <p className="security-evidence-note">暴露值是同日横截面标准化和规模中性化后的研究变量，不是涨跌预测、评级或交易信号。</p>
            </>
          )}

          {tab === "technical" && (
            technical?.status === "ready" ? (
              <>
                <section className="security-evidence-panel security-percent-b-panel">
                  <div className="security-section-heading">
                    <span>BOLLINGER PRICE POSITION</span>
                    <h3>%B价格位置</h3>
                  </div>
                  <div className="security-technical-summary">
                    <div>
                      <span>当前%B</span>
                      <strong>{ratioLevelText(technical.percent_b)}</strong>
                      <em>{technical.position_state}</em>
                    </div>
                    <div>
                      <span>带宽分位</span>
                      <strong>{ratioLevelText(technical.bandwidth_percentile_252)}</strong>
                      <em>{technical.bandwidth_state}</em>
                    </div>
                    <div>
                      <span>近5日带宽变化</span>
                      <strong>{ratioPercentText(technical.bandwidth_change_rate_5d)}</strong>
                      <em>变化分位 {ratioLevelText(technical.bandwidth_change_percentile_252)}</em>
                    </div>
                    <div>
                      <span>流动性证据</span>
                      <strong>{technical.liquidity_evidence_ready ? "通过" : "不足"}</strong>
                      <em>观察可交易 {technical.observed_tradeable ? "是" : "否"}</em>
                    </div>
                  </div>
                  <div className="security-percent-b-meter">
                    <div className="percent-b-scale" aria-hidden="true">
                      <span className="extreme-low" />
                      <span className="weak-low" />
                      <span className="weak" />
                      <span className="balanced" />
                      <span className="strong" />
                      <span className="strong-high" />
                      <span className="extreme-high" />
                    </div>
                    <i
                      className={
                        percentBValue < 0
                          ? "below"
                          : percentBValue > 1
                            ? "above"
                            : "inside"
                      }
                      style={{ left: `${percentBMarker}%` }}
                    >
                      <b>{ratioLevelText(technical.percent_b)}</b>
                    </i>
                    <div className="percent-b-ticks" aria-hidden="true">
                      <span style={{ left: `${100 / 7}%` }}>0% · 下轨</span>
                      <span style={{ left: "50%" }}>50% · 中轨</span>
                      <span style={{ left: `${600 / 7}%` }}>100% · 上轨</span>
                    </div>
                  </div>
                  <div className="security-bollinger-levels">
                    <div><span>复权收盘</span><strong>{numberText(technical.adjusted_close, 4)}</strong></div>
                    <div><span>上轨</span><strong>{numberText(technical.upper_band, 4)}</strong></div>
                    <div><span>中轨</span><strong>{numberText(technical.middle_band, 4)}</strong></div>
                    <div><span>下轨</span><strong>{numberText(technical.lower_band, 4)}</strong></div>
                  </div>
                  <footer>
                    {technical.trade_date} · {technical.indicator_version} · 来源 {technical.price_source ?? "—"} · 历史样本 {technical.history_count}/{technical.percentile_window}
                  </footer>
                </section>

                <section className="security-evidence-panel security-bandwidth-panel">
                  <div className="security-section-heading">
                    <span>VOLATILITY COMPRESSION</span>
                    <h3>布林带宽度与压缩状态</h3>
                  </div>
                  <div className="security-bandwidth-heading">
                    <div>
                      <span>当前带宽</span>
                      <strong>{ratioLevelText(technical.bandwidth, 2)}</strong>
                      <em>{technical.bandwidth_state}</em>
                    </div>
                    <div data-highlight={technical.squeeze_highlight_eligible}>
                      <span>压缩观察</span>
                      <strong>
                        {technical.squeeze_highlight_eligible
                          ? "高亮观察"
                          : technical.liquidity_evidence_ready
                            ? "常规监测"
                            : "流动性门禁未通过"}
                      </strong>
                      <em>低带宽不等于确定性变盘</em>
                    </div>
                  </div>
                  <BollingerBandwidthSparkline points={technical.history} />
                  <footer>最近{technical.history.length}个交易日带宽轨迹 · 分位最多使用截止日前252个有效带宽观测</footer>
                </section>
                <p className="security-evidence-note">
                  {technical.evidence_boundary ||
                    "技术位置仅描述历史价格位置与波动状态，不代表估值、反转、突破方向或交易信号。"}
                </p>
              </>
            ) : (
              <div className="security-research-empty">
                <strong>技术位置证据暂不可用</strong>
                <p>{technical?.unavailable_reason ?? "正在等待复权价格、历史窗口与研究截止日完成对齐。"}</p>
              </div>
            )
          )}

          {tab === "events" && (
            <>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>POINT-IN-TIME EVENTS</span><h3>已验证公司事件 · 分红与披露日历</h3></div>
                {context?.verified_events?.length ? (
                  <div className="security-event-timeline">
                    {context.verified_events.map((event) => (
                      <article key={event.event_key}>
                        <time>{event.event_date}</time>
                        <div><strong>{event.title}</strong><p>{event.detail}</p><small>已知日 {event.known_at} · {event.source} · {event.quality_status}</small></div>
                      </article>
                    ))}
                  </div>
                ) : null}
                {context?.disclosures?.length ? (
                  <div className="security-event-timeline compact">
                    {context.disclosures.map((event) => (
                      <article key={event.event_key}>
                        <time>{event.actual_date ?? event.planned_date ?? event.report_period}</time>
                        <div><strong>{event.report_period} 定期报告披露</strong><p>{event.actual_date ? `实际披露 ${event.actual_date}` : event.planned_date ? `计划披露 ${event.planned_date}` : "尚无计划披露日"}</p><small>公告已知日 {event.announcement_date} · {event.source} · {event.quality_status}</small></div>
                      </article>
                    ))}
                  </div>
                ) : null}
                {!context?.verified_events?.length && !context?.disclosures?.length ? <div className="security-research-empty"><strong>当前时点没有已验收事件</strong><p>空白表示数据库中无通过门禁的事件，不代表公司一定没有相关事项。</p></div> : null}
              </section>
              <section className="security-event-grid">
                <article className="security-evidence-panel">
                  <div className="security-section-heading"><span>SHARE FLOAT</span><h3>限售解禁</h3></div>
                  {context?.share_float?.length ? <div className="security-compact-records">{context.share_float.slice(0, 8).map((item) => <p key={item.event_key}><time>{item.float_date}</time><span>{item.share_type ?? "限售股份"}</span><strong>{numberText(item.float_share, 2)}万股 · {numberText(item.float_ratio, 2)}%</strong><small>已知 {item.announcement_date} · {item.source}</small></p>)}</div> : <div className="security-research-empty"><strong>暂无已验证解禁记录</strong><p>只展示公告日在研究截止日之前的记录。</p></div>}
                </article>
                <article className="security-evidence-panel">
                  <div className="security-section-heading"><span>DRAGON TIGER</span><h3>龙虎榜与席位</h3></div>
                  {context?.dragon_tiger?.length ? <div className="security-compact-records">{context.dragon_tiger.slice(0, 6).map((item) => <p key={item.event_key}><time>{item.trade_date}</time><span>{item.reason}</span><strong className={Number(item.net_amount) >= 0 ? "up" : "down"}>净额 {moneyText(item.net_amount)}</strong><small>{item.source} · 盘后可用</small></p>)}</div> : <div className="security-research-empty"><strong>当前区间未上榜或尚未同步</strong><p>无记录不能解释为机构或游资没有交易。</p></div>}
                </article>
              </section>
              <section className="security-event-grid">
                <article className="security-evidence-panel">
                  <div className="security-section-heading"><span>PLEDGE SNAPSHOT</span><h3>股权质押风险快照</h3></div>
                  {context?.pledge?.length ? <div className="security-compact-records">{context.pledge.slice(0, 6).map((item) => <p key={`${item.end_date}-${item.observed_on}`}><time>{item.end_date}</time><span>质押次数 {item.pledge_count ?? "—"}</span><strong>{numberText(item.pledge_ratio, 2)}%</strong><small>观察日 {item.observed_on} · {item.source} · 不回填历史</small></p>)}</div> : <div className="security-research-empty"><strong>暂无质押快照</strong><p>质押统计缺少公告时间戳，只能从实际观察日开始使用。</p></div>}
                </article>
                <article className="security-evidence-panel">
                  <div className="security-section-heading"><span>REPURCHASE & HOLDER TRADE</span><h3>回购与重要股东增减持</h3></div>
                  <div className="security-compact-records">
                    {context?.repurchase?.slice(0, 3).map((item) => <p key={item.event_key}><time>{item.announcement_date}</time><span>回购 · {item.process ?? "进度未披露"}</span><strong>{moneyText(item.amount_yuan)}</strong><small>{item.source}</small></p>)}
                    {context?.holder_trades?.slice(0, 4).map((item) => <p key={item.event_key}><time>{item.announcement_date}</time><span>{item.holder_name}</span><strong className={item.direction === "increase" ? "up" : "down"}>{item.direction === "increase" ? "增持" : "减持"} {numberText(item.change_ratio, 3)}%</strong><small>{item.source}</small></p>)}
                  </div>
                  {!context?.repurchase?.length && !context?.holder_trades?.length ? <div className="security-research-empty"><strong>暂无已验证回购或增减持事件</strong><p>空白表示研究截止日前没有已同步且通过门禁的公告。</p></div> : null}
                </article>
              </section>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>BROKER MONTHLY LIST · FIRST OBSERVED</span><h3>券商月度金股证据</h3></div>
                {context?.broker_recommendations?.length ? (
                  <div className="security-compact-records">
                    {context.broker_recommendations.slice(0, 12).map((item) => <p key={`${item.recommendation_month}-${item.broker}`}><time>{item.recommendation_month.slice(0, 7)}</time><span>{item.broker}</span><strong>名单收录</strong><small>首次观测 {item.first_observed_on} · {item.source}</small></p>)}
                  </div>
                ) : <div className="security-research-empty"><strong>研究截止日前暂无可见券商月度名单</strong><p>空状态不代表券商未推荐，只表示尚无通过首次观测门禁的记录。</p></div>}
                <p className="security-evidence-note">月度金股只表示名单收录，不等于研究评级、目标价、买入建议或收益预测。</p>
              </section>
              <section className="security-evidence-panel">
                <div className="security-section-heading"><span>DATA CONTRACT ROADMAP</span><h3>待验证能力</h3></div>
                <div className="security-capability-grid">
                  {context?.capabilities?.map((item) => <article key={item.code}><span>待数据契约</span><strong>{capabilityLabels[item.code] ?? item.code}</strong><p>{item.reason}</p></article>)}
                </div>
              </section>
              <p className="security-evidence-note">事件只展示研究截止日前已知且通过质量门禁的记录；披露计划、解禁和龙虎榜均保留公告或盘后可用边界。未验证的资金、龙虎榜、研报和产业链数据不会用占位数值填充。</p>
            </>
          )}

          {tab === "ai" && (
            <>
              <div className="security-ai-actions">
                <div className="security-ai-action-buttons">
                  <button className="is-deep" type="button" disabled={loading || Boolean(aiLoadingMode) || !model?.configured} onClick={() => void generateAnalysis()}>{aiLoadingMode === "deep" ? "综合研判生成中…" : deepAnalysis ? "更新综合研判" : "生成综合研判"}</button>
                  {aiLoadingMode === "deep" ? (
                    <div
                      className="security-ai-progress"
                      role="progressbar"
                      aria-label="AI综合研判预计进度"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={aiProgress}
                    >
                      <svg viewBox="0 0 44 44" aria-hidden="true">
                        <circle className="security-ai-progress-track" cx="22" cy="22" r="18" pathLength="100" />
                        <circle className="security-ai-progress-value" cx="22" cy="22" r="18" pathLength="100" strokeDasharray={`${aiProgress} 100`} />
                      </svg>
                      <div><strong>{aiProgress}%</strong><small>预计进度</small></div>
                    </div>
                  ) : null}
                </div>
                <span>{model?.configured ? `${model.provider_name ?? "AI模型"} · ${model.model ?? "模型ID未知"}` : "AI模型尚未配置或状态不可用"} · 手动触发 · 最多约3600字 · 星级由冻结量化证据锁定 · 不产生交易指令</span>
              </div>
              {displayedAnalysis?.evidence_coverage.length ? (
                <section className="security-ai-coverage" aria-label="综合证据覆盖">
                  <header><span>EVIDENCE COVERAGE</span><strong>综合证据覆盖</strong><small>数据截止 {displayedAnalysis.data_cutoff ?? "—"}</small></header>
                  <div>{displayedAnalysis.evidence_coverage.map((item) => <article key={item.key} data-status={item.status}><span>{item.status === "available" ? "已接入" : item.status === "partial" ? "部分" : "缺失"}</span><strong>{item.label}</strong><small>{item.detail}</small><time>{item.data_cutoff ?? "无截止日"}</time></article>)}</div>
                </section>
              ) : null}
              {displayedAnalysis ? (
                <div className="security-ai-result">
                  {isDeepSecurityAnalysis(displayedAnalysis.analysis) ? (
                    <>
                      <section className="security-comprehensive-report" aria-label="四维综合研判报告">
                        {displayedAnalysis.analysis.report_sections.map((section, index) => (
                          <article key={section.key} data-section={section.key}>
                            <header><b>{String(index + 1).padStart(2, "0")}</b><div><span>{section.key === "core_evidence" ? "EVIDENCE SYNTHESIS" : section.key === "market_context" ? "MARKET CONTEXT" : "LOGIC & SCENARIOS"}</span><h3>{section.title}</h3></div></header>
                            <p>{section.summary}</p>
                            <footer>{section.evidence_keys.map((key) => <code key={key}>{key}</code>)}</footer>
                          </article>
                        ))}
                        <article className="security-comprehensive-rating" data-status={displayedAnalysis.analysis.quantitative_rating?.status ?? "insufficient"}>
                          <header><b>04</b><div><span>QUANTITATIVE RATING</span><h3>五星综合评定</h3></div></header>
                          <div className="security-rating-verdict">
                            <strong>{displayedAnalysis.analysis.quantitative_rating?.stars ? `${"★".repeat(displayedAnalysis.analysis.quantitative_rating.stars)}${"☆".repeat(5 - displayedAnalysis.analysis.quantitative_rating.stars)}` : "☆☆☆☆☆"}</strong>
                            <div><h4>{displayedAnalysis.analysis.quantitative_rating?.label ?? "证据不足，暂不评级"}</h4><p>基础评级 {displayedAnalysis.analysis.quantitative_rating?.base_label ?? "暂不评级"} · 数据完整度 {displayedAnalysis.analysis.quantitative_rating?.data_completeness_pct ?? 0}% · {displayedAnalysis.analysis.quantitative_rating?.tradeability_status === "blocked" ? "当前不可交易" : "仅限人工研究"}</p></div>
                          </div>
                          {displayedAnalysis.analysis.quantitative_rating?.cap_reasons.length ? <ul>{displayedAnalysis.analysis.quantitative_rating.cap_reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul> : null}
                          <footer><p>{displayedAnalysis.analysis.quantitative_rating?.methodology ?? "等待冻结量化评级证据。"}</p><small>{displayedAnalysis.analysis.quantitative_rating?.boundary ?? "AI模型不能生成或修改评级。"}</small></footer>
                        </article>
                      </section>
                      <section className="security-deep-overview">
                        <header><span>DEEP SYNTHESIS</span><strong>深度综合研判</strong><small>规则判定 + AI受控解释</small></header>
                        <p className="security-deep-summary">{displayedAnalysis.analysis.summary}</p>
                        <div className="security-deep-overview-grid">
                          <article><span>综合状态</span><strong>{displayedAnalysis.analysis.overall_state}</strong></article>
                          <article><span>证据共识</span><strong>{displayedAnalysis.analysis.consensus_label}</strong></article>
                          <article data-confidence={displayedAnalysis.analysis.confidence}><span>研判置信度</span><strong>{deepConfidenceLabels[displayedAnalysis.analysis.confidence]}</strong></article>
                        </div>
                        <div className="security-deep-critical">
                          <p><span>关键冲突</span><strong>{displayedAnalysis.analysis.key_conflict}</strong></p>
                          <p><span>失效条件</span><strong>{displayedAnalysis.analysis.invalidation_condition}</strong></p>
                        </div>
                      </section>

                      <section className="security-deep-dimensions">
                        <header><span>SIX-DIMENSION VERDICT</span><strong>六维证据裁决</strong><small>角色和时效由服务端规则锁定</small></header>
                        <div>
                          {displayedAnalysis.analysis.dimensions.map((dimension) => (
                            <article key={dimension.key} data-role={dimension.role}>
                              <header><strong>{dimension.label}</strong><span>{deepRoleLabels[dimension.role]}</span></header>
                              <h4>{dimension.state}</h4>
                              <p>{dimension.summary}</p>
                              <footer><span>{deepFreshnessLabels[dimension.freshness]}</span><span>{dimension.strength === "strong" ? "强证据" : dimension.strength === "moderate" ? "中等证据" : dimension.strength === "weak" ? "弱证据" : "未知强度"}</span></footer>
                            </article>
                          ))}
                        </div>
                      </section>

                      <section className="security-deep-logic">
                        <div className="security-section-heading"><span>CAUSAL CHAIN</span><h3>核心逻辑链</h3></div>
                        <ol>{displayedAnalysis.analysis.logic_chain.map((item, index) => <li key={`logic-${index}`}><b>{String(index + 1).padStart(2, "0")}</b><p>{item.text}</p><div>{item.evidence_keys.map((key) => <code key={key}>{key}</code>)}</div></li>)}</ol>
                      </section>

                      {displayedAnalysis.analysis.conflicts.length ? (
                        <section className="security-deep-conflicts">
                          <div className="security-section-heading"><span>CONFLICT AUDIT</span><h3>冲突与反证</h3></div>
                          <div>{displayedAnalysis.analysis.conflicts.map((item, index) => <article key={`conflict-${index}`}><p>{item.text}</p><footer>{item.evidence_keys.map((key) => <code key={key}>{key}</code>)}</footer></article>)}</div>
                        </section>
                      ) : null}

                      <section className="security-deep-scenarios">
                        <div className="security-section-heading"><span>SCENARIO MATRIX</span><h3>三情景条件矩阵</h3></div>
                        <div>{displayedAnalysis.analysis.scenarios.map((scenario) => <article key={scenario.name} data-scenario={scenario.name}><header>{scenario.name}</header><p><span>触发</span>{scenario.trigger}</p><p><span>确认</span>{scenario.confirmation}</p><p><span>失效</span>{scenario.invalidation}</p><footer>{scenario.evidence_keys.map((key) => <code key={key}>{key}</code>)}</footer></article>)}</div>
                      </section>

                      <section className="security-deep-followup">
                        {([
                          ["RISK REGISTER", "核心风险", displayedAnalysis.analysis.risks],
                          ["NEXT CHECK", "下一核验", displayedAnalysis.analysis.next_checks],
                          ["BOUNDARY", "数据限制", displayedAnalysis.analysis.limitations],
                        ] as const).map(([eyebrow, title, items]) => <article key={title}><header><span>{eyebrow}</span><strong>{title}</strong></header><ul>{items.map((item, index) => <li key={`${title}-${index}`}><p>{item.text}</p><div>{item.evidence_keys.map((key) => <code key={key}>{key}</code>)}</div></li>)}</ul></article>)}
                      </section>
                    </>
                  ) : (
                    <>
                      <section className="strategy-ai-summary"><span>EXECUTIVE SUMMARY</span><p>{displayedAnalysis.analysis.summary}</p></section>
                      {analysisSections.map((section) => {
                        const items = (displayedAnalysis.analysis as StandardSecurityAnalysis)[section.key];
                        if (!Array.isArray(items) || items.length === 0) return null;
                        return <section className="strategy-ai-section" key={section.key}><div><span>EVIDENCE REVIEW</span><h3>{section.label}</h3></div><ol>{items.map((item, index) => <li key={`${section.key}-${index}`}><p>{item.text}</p><div>{item.evidence_keys.map((key) => <code key={key}>{key}</code>)}</div></li>)}</ol></section>;
                      })}
                    </>
                  )}
                  <details className="strategy-ai-references"><summary>查看证据来源</summary><div>{displayedAnalysis.references.map((reference) => <p key={reference.key}><strong>{reference.key}</strong><span>{reference.source}</span><code>{reference.data_cutoff ?? "—"}</code></p>)}</div></details>
                  <footer className="security-ai-boundary">综合研判 · 数据截止 {displayedAnalysis.data_cutoff ?? "—"} · {displayedAnalysis.model_id} · 生成于 {new Date(displayedAnalysis.generated_at).toLocaleString("zh-CN")}<p>{displayedAnalysis.result_boundary}</p></footer>
                </div>
              ) : <div className="security-research-empty"><strong>等待手动生成综合研判</strong><p>系统将输出核心量价、市场大势、逻辑推演和服务端五星评级；只读取已核验结构化证据，不读取图形像素，也不生成买卖、仓位或目标价。</p></div>}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
