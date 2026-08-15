"use client";

import {
  useEffect,
  useMemo,
  useState,
  type FormEvent,
} from "react";

import { authFetch } from "./ApplicationAuthGate";
import {
  formatApiErrorPayload,
  normalizeAshareTsCode,
} from "../lib/apiContract.mjs";
import type { MarketRegimeState } from "./MarketRegimeCenter";
import type { MarketTreemapSelection } from "./MarketTreemap";
import { ManualAccountCommandChart } from "./ManualAccountCommandChart";
import { targetQuoteFreshnessLabel, useTargetQuotes } from "./useTargetQuotes";

const BROKER_API =
  "/api/v1/models/broker-execution/overview";
const ADVANCEMENT_API =
  "/api/v1/models/forward-advancement/overview";
const RISK_API = "/api/v1/models/risk-monitor";
const CAPITAL_FLOW_API = "/api/v1/market/capital-flow";
const MACRO_CALENDAR_API = "/api/v1/market/macro-calendar/cockpit";
const MANUAL_ACCOUNT_API = "/api/v1/trading/manual-account";
const V14_FORWARD_TRIAL_API = "/api/v1/research/model-v14-forward-trial";
const TDX_HEALTH_API = "/api/v1/system/data-sources/tdx-health";
const TASK_CONTROL_API = "/api/v1/system/task-control";

type TdxConnectivityState = {
  status: "ok" | "error" | "unconfigured";
  message: string;
  checked_at: string;
  latency_ms: number | null;
};

type OperationsSupportState = {
  worker: {
    status: "healthy" | "stale" | "offline";
    state: string;
    heartbeat_at: string | null;
  };
  summary: {
    queued_jobs: number;
    running_jobs: number;
    today_attention: number;
  };
};

type BrokerOverview = {
  governance_status: string | null;
  status: string | null;
  latest_trade_date: string | null;
  latest_observable_nav: string | null;
  latest_governed_nav: string | null;
  latest_closing_cash: string | null;
  latest_valuation_status: string | null;
  position_row_count: number;
  corporate_action_count: number;
  terminal_unresolved_day_count: number;
  readiness_passed: boolean | null;
};

type AdvancementOverview = {
  governance_status: string;
  status: string;
  actual_ready_end: string | null;
  order_generation_enabled: boolean;
  account_advancement_enabled: boolean;
  readiness_passed: boolean;
  account?: {
    position_count: number;
  };
};

type RiskOverview = {
  governance_status: string | null;
  latest_trade_date: string | null;
  latest_available_date: string | null;
  latest_observable_return: string | null;
  latest_universe_equal_weight_return: string | null;
  latest_active_return: string | null;
  latest_drawdown: string | null;
  latest_cash_weight: string | null;
  latest_maximum_security_weight: string | null;
  latest_top10_weight: string | null;
  latest_alert_count: number;
  critical_alert_row_count: number;
  warning_alert_row_count: number;
  forward_lineage_gap_day_count: number;
  attribution_identity_break_count: number;
  point_in_time_violation_count: number;
};

type RiskAlert = {
  trade_date: string;
  alert_code: string;
  severity: "warning" | "critical";
  metric_name: string;
  actual_value: string;
  threshold_description: string;
  observation_regime: "historical_baseline" | "forward_observation";
};

type CapitalFlowItem = {
  code: string;
  name: string;
  pct_change: string | null;
  net_inflow_yuan: string | null;
  lead_stock_name: string | null;
  company_count: number | null;
  source: string;
  availability_scope: "post_close";
};

type CapitalFlowState = {
  trade_date: string | null;
  industries: CapitalFlowItem[];
  concepts: CapitalFlowItem[];
  evidence_boundary: string;
};

type MacroCalendarEvent = {
  publish_date: string;
  title: string;
  issuing_org: string;
  data_api: string | null;
  observed_on: string;
  attention_level: "high" | "medium" | "routine";
  calendar_status: "scheduled";
};

type MacroCalendarState = {
  as_of: string;
  window_end: string | null;
  window_status: "ready" | "calendar_unavailable";
  priority_rule: string;
  events: MacroCalendarEvent[];
  evidence_boundary: string;
};

type CommandEvidence = {
  broker?: BrokerOverview;
  advancement?: AdvancementOverview;
  risk?: RiskOverview;
  alerts: RiskAlert[];
  capitalFlow?: CapitalFlowState;
  macroCalendar?: MacroCalendarState;
  manualAccount?: ManualAccountOverview;
  tdx?: TdxConnectivityState;
  operationsSupport?: OperationsSupportState;
  v14ForwardTrial?: ModelV14ForwardTrial;
};

type ModelV14ForwardTrial = {
  plan: {
    id: string;
    lifecycle: "scheduled" | "active" | "awaiting_evaluation";
    model_version: string;
    planned_start_date: string;
    evidence_fingerprint: string;
  };
  shadow: {
    strategy_code: "V14-TOP30-FWD-R1";
    member_count: number;
    proves_model_performance: true;
  };
  micro_pilot: {
    strategy_code: "V14-MICRO-PILOT-R1";
    member_count: number;
    proves_model_performance: false;
    budget: {
      reference_nav_cny: string | null;
      reference_total_limit_cny: string | null;
      reference_single_limit_cny: string | null;
      maximum_simultaneous_holdings: number;
    };
    members: Array<{
      observation_rank: number;
      ts_code: string;
      name: string;
      industry: string | null;
      selection_reason: string;
      risk_items: string[];
    }>;
  };
  automatic_execution_allowed: false;
  boundary: string;
};

export type ManualStrategy = {
  strategy_name: string;
  strategy_code: string;
  version: string;
  horizon_profile: "short" | "medium" | "long";
  activation_status: "active_observation" | "initialized_disabled";
  allocation_limit_rate: string;
  configuration: {
    holding_trade_days?: number;
  };
};

export type ManualAccountOverview = {
  initialized: boolean;
  account: {
    account_name: string;
    lifecycle_status: "initialized" | "active" | "suspended" | "closed";
    start_trade_date: string;
    initial_capital_cny: string;
    cash_balance_cny: string;
    total_position_limit_rate: string;
    single_position_limit_rate: string;
    maximum_holding_count: number;
    automatic_order_allowed: false;
    post_exit_review_mode: "automatic_on_full_exit";
    risk_controls_mode: "advisory";
    performance_primary: true;
  } | null;
  strategies: ManualStrategy[];
  positions: Array<{
    ts_code: string;
    name: string;
    shares: string;
    acquired_trade_date: string;
    remaining_cost: string;
    mark_trade_date: string | null;
    mark_price: string | null;
    market_value: string | null;
    average_cost: string | null;
    unrealized_pnl: string | null;
    unrealized_return: string | null;
    observed_trade_days: number;
    maximum_favorable_excursion: string | null;
    maximum_adverse_excursion: string | null;
  }>;
  position_count: number;
  equity_market_value_cny: string;
  observable_nav_cny: string;
  net_external_cash_flow_cny: string;
  deposit_cny: string;
  withdrawal_cny: string;
  account_pnl_cny: string;
  realized_pnl_cny: string;
  unrealized_pnl_cny: string;
  capital_based_return: string;
  initial_position_budget_cny: string;
  single_position_budget_cny: string;
  current_position_budget_cny?: string;
  current_single_position_budget_cny?: string;
  fill_count: number;
  closed_episode_count: number;
  completed_review_count: number;
  cash_flow_count: number;
  recent_cash_flows: Array<{
    id: string;
    flow_type: "DEPOSIT" | "WITHDRAWAL";
    occurred_at: string;
    amount_cny: string;
    cash_balance_after_cny: string;
  }>;
  operational_readiness: {
    ready_for_manual_pilot: boolean;
    authority_trade_date: string | null;
    factor_trade_date: string | null;
    score_trade_date: string | null;
    score_signal_available_date: string | null;
    tradeability_trade_date: string | null;
    next_open_trade_date: string | null;
    passed_count: number;
    total_count: number;
    items: Array<{
      code: string;
      name: string;
      status: "passed" | "waiting" | "blocked";
      evidence: string;
      blocking: boolean;
    }>;
    conclusion: string;
  } | null;
  daily_cash_confirmation: {
    trade_date?: string;
    broker_cash_balance_cny?: string;
    ledger_cash_balance_cny?: string;
    difference_cny?: string;
    confirmation_status?: "matched" | "mismatch";
    valid_for_pretrade?: boolean;
    confirmed_at?: string;
    confirmed_by?: string;
  };
  daily_candidate_freeze: {
    freeze_id?: string;
    trade_date?: string;
    screener_run_id?: string;
    result_digest?: string;
    candidate_count?: number;
    factor_trade_date?: string;
    signal_available_date?: string;
    ranking_model?: string;
    ranking_policy_version?: string;
    frozen_by?: string;
    frozen_at?: string;
  };
  performance_policy: {
    release_stage: "live_observation";
    profitability_required_for_manual_release: false;
    monitoring_mode: "continuous_mark_to_market";
    stage_checkpoints_trade_days: number[];
    day_20_role: "research_comparison_only";
    final_review_trigger: "full_exit";
    automatic_order_allowed: false;
    conclusion: string;
  };
  action_items: Array<{
    action_code: "BUY_REVIEW" | "SELL_REVIEW";
    priority: number;
    ts_code: string;
    name: string;
    rating: "strong_buy" | "buy" | "sell" | "strong_sell";
    rating_label: string;
    rating_score: string;
    screener_rank: number | null;
    factor_date: string;
    signal_available_date: string;
    current_position: boolean;
    reason: string;
    automatic_order: false;
  }>;
  position_events: Array<{
    event_key: string;
    ts_code: string;
    name: string;
    event_type: "disclosure" | "share_float" | "holder_trade" | "dividend_ex_date" | "dividend_pay_date";
    event_date: string;
    observed_on: string;
    title: string;
    detail: string;
    severity: "info" | "watch" | "attention";
    source: string;
  }>;
  position_event_state: {
    status: "ready" | "no_positions" | "unavailable";
    as_of: string | null;
    window_end: string | null;
    held_security_count: number;
    covered_security_count: number;
    event_count: number;
    evidence_boundary: string;
  } | null;
};

type ManualPrecheck = {
  id: string;
  allowed: boolean;
  reasons: string[];
  warnings: string[];
  hard_block_reasons: string[];
  acknowledgement_required: boolean;
  expires_at: string;
  quote_source: string | null;
  quote_captured_at: string | null;
  tradeability_date: string | null;
  quant_rating_label: string | null;
  quant_rating_score: string | null;
  quant_rating_signal_available_date: string | null;
  market_regime: {
    status: "ready" | "unavailable";
    trade_date?: string;
    regime_label?: string;
    affects_ranking: false;
  };
  decision_sheet: {
    status: "ready" | "limited_evidence";
    side: "BUY" | "SELL";
    risk_budget_rate: string;
    risk_budget_cny: string;
    risk_reference_price: string;
    risk_reference_source: string;
    risk_per_share_cny: string;
    suggested_share_quantity: number | null;
    requested_share_quantity: number;
    requested_exceeds_suggestion: boolean;
    current_position_rate: string;
    post_trade_position_rate: string;
    post_trade_security_rate: string;
    industry_l1_code: string;
    industry_l1_name: string;
    post_trade_industry_rate: string;
    suggested_position_min_rate: string;
    suggested_position_max_rate: string;
    constraint_share_allowances: Record<string, number>;
    evidence_trade_date: string | null;
    automatic_order_allowed: false;
    conclusion: string;
  };
};

type ManualFeeQuote = {
  side: "BUY" | "SELL";
  share_quantity: number;
  execution_price: string;
  gross_amount_cny: string;
  commission_cny: string;
  stamp_duty_cny: string;
  transfer_fee_cny: string;
  total_fee_cny: string;
  cash_delta_cny: string;
  policy_snapshot: {
    policy_version: string;
    commission_rate: string;
    minimum_commission_cny: string;
    stamp_duty_sell_rate: string;
    transfer_fee_rate: string;
  };
  quote_fingerprint: string;
  fee_source: "system_standard_estimate";
  requires_user_confirmation: true;
  result_boundary: string;
};

const alertLabels: Record<string, string> = {
  terminal_unresolved: "终端持仓价值待确认",
  beta_60_outside_band: "60日 Beta 超出预设区间",
  liquidity_20_exposure_high: "流动性因子暴露偏高",
  momentum_20_exposure_high: "动量因子暴露偏高",
  size_log_mv_exposure_high: "市值因子暴露偏高",
  tracking_error_60_high: "60日跟踪误差越线",
  volatility_20_exposure_high: "波动率因子暴露偏高",
  maximum_security_weight_high: "单券权重越线",
  top10_weight_high: "前十大集中度越线",
  cash_weight_high: "现金权重越线",
};

async function optionalJson<T>(url: string, signal: AbortSignal): Promise<T | undefined> {
  try {
    const response = await fetch(url, { signal });
    if (!response.ok) return undefined;
    return (await response.json()) as T;
  } catch (error) {
    if ((error as Error).name === "AbortError") throw error;
    return undefined;
  }
}

function money(value: string | null | undefined): string {
  if (value == null) return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  if (Math.abs(parsed) >= 1e8) return `¥${(parsed / 1e8).toFixed(2)}亿`;
  if (Math.abs(parsed) >= 1e4) return `¥${(parsed / 1e4).toFixed(2)}万`;
  return `¥${parsed.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}`;
}

function percent(value: string | null | undefined, digits = 2): string {
  if (value == null) return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return `${parsed > 0 ? "+" : ""}${(parsed * 100).toFixed(digits)}%`;
}

function ratioPercent(value: string | null | undefined, digits = 1): string {
  if (value == null) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${(parsed * 100).toFixed(digits)}%` : "—";
}

function tone(value: string | null | undefined): string {
  const parsed = Number(value);
  return parsed > 0 ? "up" : parsed < 0 ? "down" : "flat";
}

function metricValue(alert: RiskAlert): string {
  const parsed = Number(alert.actual_value);
  if (!Number.isFinite(parsed)) return alert.actual_value;
  if (
    alert.metric_name.includes("return") ||
    alert.metric_name.includes("weight") ||
    alert.metric_name.includes("error") ||
    alert.metric_name.includes("drawdown")
  ) {
    return `${(parsed * 100).toFixed(2)}%`;
  }
  return parsed.toFixed(2);
}

function ReservedSlot({ title, note }: { title: string; note: string }) {
  return (
    <div className="quant-reserved-slot">
      <div aria-hidden="true" className="quant-reserved-glyph">
        <i />
        <i />
        <i />
        <i />
        <i />
      </div>
      <div>
        <strong>{title}</strong>
        <span>数据契约未验收，不展示数值</span>
        <em>{note}</em>
      </div>
    </div>
  );
}

const macroAttentionLabels = {
  high: "重点",
  medium: "关注",
  routine: "常规",
} as const;

function MacroCalendar({ state }: { state?: MacroCalendarState }) {
  const events = state?.events.slice(0, 5) ?? [];
  const [next, ...following] = events;
  return (
    <div className="quant-macro-calendar" data-state={state?.window_status ?? "loading"}>
      <header>
        <div>
          <span>NEXT OFFICIAL RELEASE</span>
          <strong>{next?.title ?? (state ? "窗口内暂无已观测发布计划" : "正在读取宏观发布计划")}</strong>
        </div>
        <time>{next?.publish_date ?? "—"}</time>
      </header>
      {next && (
        <div className="quant-macro-next-meta">
          <b data-level={next.attention_level}>{macroAttentionLabels[next.attention_level]}</b>
          <span>{next.issuing_org}</span>
          <em>计划发布</em>
        </div>
      )}
      <div className="quant-macro-event-list">
        {following.map((item) => (
          <div key={`${item.publish_date}-${item.title}-${item.issuing_org}`}>
            <time>{item.publish_date}</time>
            <span>{item.title}</span>
            <b data-level={item.attention_level}>{macroAttentionLabels[item.attention_level]}</b>
          </div>
        ))}
        {state && events.length <= 1 && (
          <p>{events.length ? "当前窗口内无其他已观测计划" : "缺失保持空状态，不以推测事件补齐"}</p>
        )}
      </div>
      <footer>
        <span>{state?.as_of ?? "—"} — {state?.window_end ?? "交易日窗口待校验"}</span>
        <em>今日及未来3个交易日 · 计划日≠数值已发布</em>
      </footer>
    </div>
  );
}

function CapitalFlowList({
  title,
  items,
  tradeDate,
}: {
  title: string;
  items: CapitalFlowItem[];
  tradeDate: string | null;
}) {
  return (
    <div className="quant-capital-flow-list">
      <header><strong>{title}</strong><span>{tradeDate ?? "无截止日"} · 盘后</span></header>
      {items.slice(0, 3).map((item) => (
        <div key={item.code}>
          <span>{item.name}</span>
          <strong className={tone(item.net_inflow_yuan)}>{money(item.net_inflow_yuan)}</strong>
          <em>{item.lead_stock_name ?? `${item.company_count ?? "—"}家公司`}</em>
        </div>
      ))}
    </div>
  );
}

function localDateInput(now = new Date()): string {
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 10);
}

function localDateTimeInput(now = new Date()): string {
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 16);
}

export function ManualTradeWorkbench({
  onUpdated,
  expandedByDefault = false,
  initialTsCode = "",
  initialSide = "BUY",
  researchContext,
}: {
  onUpdated: () => void;
  expandedByDefault?: boolean;
  initialTsCode?: string;
  initialSide?: "BUY" | "SELL";
  researchContext?: {
    templateCode: "industry_leader";
    observationRunId: string;
    label: string;
  } | {
    templateCode: "v14_micro_pilot";
    planId: string;
    label: string;
  };
}) {
  const [tsCode, setTsCode] = useState(initialTsCode);
  const [side, setSide] = useState<"BUY" | "SELL">(initialSide);
  const [shares, setShares] = useState("100");
  const [referencePrice, setReferencePrice] = useState("");
  const [precheck, setPrecheck] = useState<ManualPrecheck>();
  const [executedAt, setExecutedAt] = useState(localDateTimeInput());
  const [executionPrice, setExecutionPrice] = useState("");
  const [feeQuote, setFeeQuote] = useState<ManualFeeQuote>();
  const [feeBusy, setFeeBusy] = useState(false);
  const [feeMessage, setFeeMessage] = useState("");
  const [gateExceptionReason, setGateExceptionReason] = useState("");
  const [brokerReference, setBrokerReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!precheck?.allowed || !executionPrice || Number(executionPrice) <= 0) {
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setFeeBusy(true);
      setFeeMessage("");
      try {
        const response = await authFetch(`${MANUAL_ACCOUNT_API}/fee-quote`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            pretrade_check_id: precheck.id,
            execution_price: executionPrice,
          }),
          signal: controller.signal,
        });
        const payload: unknown = await response.json().catch(() => null);
        if (!response.ok) {
          throw new Error(formatApiErrorPayload(payload, "自动费用计算失败"));
        }
        setFeeQuote(payload as ManualFeeQuote);
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setFeeQuote(undefined);
          setFeeMessage((error as Error).message);
        }
      } finally {
        if (!controller.signal.aborted) setFeeBusy(false);
      }
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [executionPrice, precheck]);

  const runPrecheck = async (event: FormEvent) => {
    event.preventDefault();
    const normalizedTsCode = normalizeAshareTsCode(tsCode);
    setTsCode(normalizedTsCode);
    if (!/^\d{6}\.(SH|SZ)$/.test(normalizedTsCode)) {
      setPrecheck(undefined);
      setMessage("证券代码格式不正确，请输入6位沪深A股代码，例如 001289 或 001289.SZ");
      return;
    }
    setBusy(true);
    setMessage("");
    setPrecheck(undefined);
    setFeeQuote(undefined);
    setGateExceptionReason("");
    try {
      const response = await authFetch(`${MANUAL_ACCOUNT_API}/precheck`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ts_code: normalizedTsCode,
          side,
          trade_date: localDateInput(),
          share_quantity: Number(shares),
          reference_price: referencePrice,
          research_template_code: researchContext?.templateCode ?? null,
          research_observation_run_id:
            researchContext && "observationRunId" in researchContext
              ? researchContext.observationRunId
              : null,
          model_trial_plan_id:
            researchContext && "planId" in researchContext
              ? researchContext.planId
              : null,
        }),
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(formatApiErrorPayload(payload, "预交易门禁执行失败"));
      }
      const result = payload as ManualPrecheck;
      setPrecheck(result);
      setExecutionPrice(referencePrice);
      setMessage(
        result.allowed
          ? result.acknowledgement_required
            ? "硬约束已通过；存在研究预警，请复核并填写人工确认理由。"
            : "硬约束已通过，请先在券商端人工下单。"
          : "交易所或账户账务硬约束未通过，禁止录入成交。",
      );
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const recordFill = async () => {
    if (!precheck?.allowed || !feeQuote) return;
    setBusy(true);
    setMessage("");
    try {
      const response = await authFetch(`${MANUAL_ACCOUNT_API}/fills`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          pretrade_check_id: precheck.id,
          executed_at: new Date(executedAt).toISOString(),
          execution_price: executionPrice,
          fee_quote_fingerprint: feeQuote.quote_fingerprint,
          fee_quote_confirmed: true,
          broker_reference: brokerReference.trim(),
          gate_exception_reason: gateExceptionReason.trim() || null,
        }),
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(formatApiErrorPayload(payload, "成交回报录入失败"));
      }
      const result = payload as {
        closed_episode_id?: string | null;
      };
      setMessage(
        result.closed_episode_id
          ? "卖出已入账，持仓闭合并已自动生成卖后复盘。"
          : "券商成交回报已按人工录入方式入账。",
      );
      setPrecheck(undefined);
      setFeeQuote(undefined);
      setGateExceptionReason("");
      setBrokerReference("");
      onUpdated();
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="manual-trade-workbench" open={expandedByDefault || undefined}>
      <summary>人工实操工作台</summary>
      <p>先执行门禁，再到券商端人工限价下单；这里只录入已经成交的回报。</p>
      {researchContext ? (
        <div className="manual-rating-evidence">
          <span>研究血缘</span>
          <strong>{researchContext.label}</strong>
          <em>成交回报将归入对应观察批次绩效；不改变门禁，不产生自动订单</em>
        </div>
      ) : null}
      <form onSubmit={runPrecheck}>
        <label>
          证券代码
          <input
            aria-label="证券代码"
            autoComplete="off"
            onChange={(event) => setTsCode(event.target.value)}
            onBlur={() => setTsCode(normalizeAshareTsCode(tsCode))}
            placeholder="例如 001289 或 001289.SZ"
            required
            value={tsCode}
          />
        </label>
        <label>
          方向
          <select value={side} onChange={(event) => setSide(event.target.value as "BUY" | "SELL")}>
            <option value="BUY">买入</option>
            <option value="SELL">卖出</option>
          </select>
        </label>
        <label>
          数量
          <input min="1" onChange={(event) => setShares(event.target.value)} required type="number" value={shares} />
        </label>
        <label>
          限价参考
          <input min="0.01" onChange={(event) => setReferencePrice(event.target.value)} required step="0.01" type="number" value={referencePrice} />
        </label>
        <button disabled={busy} type="submit">执行预交易门禁</button>
      </form>
      {message && <div className="manual-trade-message" data-state={precheck?.allowed ? "ready" : "warning"} role="status">{message}</div>}
      {!!precheck?.hard_block_reasons.length && (
        <ul className="manual-check-reasons" data-state="blocked">
          {precheck.hard_block_reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
      {!!precheck?.warnings.length && (
        <ul className="manual-check-reasons" data-state="warning">
          {precheck.warnings.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
      {precheck?.allowed && precheck.acknowledgement_required && (
        <label className="manual-pretrade-acknowledgement">
          <span>软预警人工确认理由（必填）</span>
          <input
            maxLength={500}
            onChange={(event) => setGateExceptionReason(event.target.value)}
            placeholder="说明已复核上述预警及仍决定成交的原因"
            required
            value={gateExceptionReason}
          />
          <em>{gateExceptionReason.trim() ? "确认理由已填写，可以登记真实成交回报。" : "硬门禁已通过；填写后即可登记真实成交，不会向券商发送订单。"}</em>
        </label>
      )}
      {precheck?.quant_rating_label && (
        <div className="manual-rating-evidence">
          <span>冻结20日研究评级</span>
          <strong>{precheck.quant_rating_label}</strong>
          <em>
            {precheck.quant_rating_score
              ? `${Number(precheck.quant_rating_score).toFixed(1)}/100`
              : "—"}
            {` · 信号可用 ${precheck.quant_rating_signal_available_date ?? "—"}`}
          </em>
        </div>
      )}
      {precheck?.market_regime.status === "ready" && (
        <div className="manual-rating-evidence">
          <span>冻结市场状态</span>
          <strong>{precheck.market_regime.regime_label}</strong>
          <em>{precheck.market_regime.trade_date} · 只作实战分组观察，不改变门禁与订单</em>
        </div>
      )}
      {precheck?.decision_sheet && (
        <section className="manual-decision-sheet" aria-label="买入前一页决策单">
          <header>
            <div><span>ONE-PAGE DECISION SHEET</span><strong>买入前一页决策单</strong></div>
            <em>{precheck.decision_sheet.evidence_trade_date ?? "证据日待核验"} · 仅供人工决策</em>
          </header>
          <div className="manual-decision-sheet-grid">
            <article><span>单笔风险预算</span><strong>{money(precheck.decision_sheet.risk_budget_cny)}</strong><em>账户净值的 {(Number(precheck.decision_sheet.risk_budget_rate) * 100).toFixed(2)}%</em></article>
            <article><span>研究风险线</span><strong>{Number(precheck.decision_sheet.risk_reference_price).toFixed(2)}</strong><em>{precheck.decision_sheet.risk_reference_source}</em></article>
            <article><span>系统建议数量</span><strong>{precheck.decision_sheet.suggested_share_quantity == null ? "卖出不适用" : `${precheck.decision_sheet.suggested_share_quantity}股`}</strong><em>五项约束取最小并向下取整手</em></article>
            <article data-warning={precheck.decision_sheet.requested_exceeds_suggestion || undefined}><span>申请数量</span><strong>{precheck.decision_sheet.requested_share_quantity}股</strong><em>{precheck.decision_sheet.requested_exceeds_suggestion ? "超过建议，须说明理由" : "未超过系统建议"}</em></article>
            <article><span>成交后总仓位</span><strong>{(Number(precheck.decision_sheet.post_trade_position_rate) * 100).toFixed(1)}%</strong><em>建议区间 {(Number(precheck.decision_sheet.suggested_position_min_rate) * 100).toFixed(0)}%–{(Number(precheck.decision_sheet.suggested_position_max_rate) * 100).toFixed(0)}%</em></article>
            <article><span>成交后单券</span><strong>{(Number(precheck.decision_sheet.post_trade_security_rate) * 100).toFixed(1)}%</strong><em>以当前账户净值计算</em></article>
            <article><span>成交后行业</span><strong>{(Number(precheck.decision_sheet.post_trade_industry_rate) * 100).toFixed(1)}%</strong><em>{precheck.decision_sheet.industry_l1_name}</em></article>
            <article><span>执行边界</span><strong>人工确认</strong><em>系统永久不向券商发送订单</em></article>
          </div>
          <p>{precheck.decision_sheet.conclusion}</p>
        </section>
      )}
      {precheck?.allowed && (
        <div aria-label="券商成交回报录入" className="manual-fill-form">
          <header className="manual-fill-heading">
            <strong>录入券商已成交回报</strong>
            <em>成交时间和成交价须与券商记录一致；费用由系统测算并等待确认</em>
          </header>
          <div className="manual-fill-core-grid">
            <label>成交时间<input onChange={(event) => setExecutedAt(event.target.value)} type="datetime-local" value={executedAt} /></label>
            <label>成交价<input min="0.01" onChange={(event) => {
              setExecutionPrice(event.target.value);
              setFeeQuote(undefined);
              setFeeMessage("");
            }} step="0.01" type="number" value={executionPrice} /></label>
            <label>券商成交编号<input maxLength={128} onChange={(event) => setBrokerReference(event.target.value)} placeholder="必填，与券商成交回报一致" required value={brokerReference} /></label>
          </div>
          <div className="manual-fill-section-title">
            <strong>系统自动费用 · 由你确认</strong>
            <em>成交价变化后自动重算；后端再次复核，券商交割单仍是最终权威</em>
          </div>
          <div className="manual-fill-fee-grid">
            <div><span>佣金</span><strong>{feeBusy ? "计算中" : money(feeQuote?.commission_cny)}</strong><em>万2.5 · 最低5元</em></div>
            <div><span>印花税</span><strong>{feeBusy ? "计算中" : money(feeQuote?.stamp_duty_cny)}</strong><em>{side === "SELL" ? "卖出万5" : "买入不收"}</em></div>
            <div><span>A股过户费</span><strong>{feeBusy ? "计算中" : money(feeQuote?.transfer_fee_cny)}</strong><em>买卖双向万0.1</em></div>
          </div>
          <div className="manual-fee-summary" data-state={feeMessage ? "error" : feeQuote ? "ready" : "loading"}>
            <span><em>成交金额</em><strong>{money(feeQuote?.gross_amount_cny)}</strong></span>
            <span><em>费用合计</em><strong>{money(feeQuote?.total_fee_cny)}</strong></span>
            <span><em>{side === "BUY" ? "预计现金支出" : "预计现金收入"}</em><strong>{feeQuote ? money(feeQuote.cash_delta_cny.replace("-", "")) : "—"}</strong></span>
            <p>{feeMessage || feeQuote?.result_boundary || "正在按成交价读取后端费用口径…"}</p>
          </div>
          <footer className="manual-fill-actions">
            <div>
              <strong>{!brokerReference.trim() ? "还需填写券商成交编号" : precheck.acknowledgement_required && !gateExceptionReason.trim() ? "还需填写软预警确认理由" : feeQuote ? "可以登记真实成交回报" : "正在核算交易费用"}</strong>
              <em>门禁5分钟有效；系统仅登记券商已成交回报，不会向券商发送订单。</em>
            </div>
            <button
              disabled={busy || feeBusy || !feeQuote || !brokerReference.trim() || (precheck.acknowledgement_required && !gateExceptionReason.trim())}
              onClick={() => void recordFill()}
              type="button"
            >{!brokerReference.trim() ? "请填写券商成交编号" : precheck.acknowledgement_required && !gateExceptionReason.trim() ? "请先填写人工确认理由" : "确认费用并录入成交回报"}</button>
          </footer>
        </div>
      )}
    </details>
  );
}

export function ManualCashFlowWorkbench({
  onUpdated,
  defaultFlowType = "DEPOSIT",
  expandedByDefault = false,
}: {
  onUpdated: () => void;
  defaultFlowType?: "DEPOSIT" | "WITHDRAWAL";
  expandedByDefault?: boolean;
}) {
  const [flowType, setFlowType] = useState<"DEPOSIT" | "WITHDRAWAL">(defaultFlowType);
  const [amountCny, setAmountCny] = useState("");
  const [occurredAt, setOccurredAt] = useState(localDateTimeInput());
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [expanded, setExpanded] = useState(expandedByDefault);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      const response = await authFetch(`${MANUAL_ACCOUNT_API}/cash-flows`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          flow_type: flowType,
          occurred_at: new Date(occurredAt).toISOString(),
          amount_cny: amountCny,
          external_reference: reference.trim(),
          note: note.trim() || null,
        }),
      });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(formatApiErrorPayload(payload, "资金流水登记失败"));
      }
      const result = payload as { cash_balance_after_cny?: string };
      setMessage(`${flowType === "DEPOSIT" ? "充值" : "取现"}已登记，可用现金 ${money(result.cash_balance_after_cny)}。`);
      setAmountCny("");
      setReference("");
      setNote("");
      onUpdated();
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="manual-cash-workbench">
      <header>
        <strong>账户资金</strong>
        <div className="manual-cash-kind" role="group" aria-label="资金流水类型">
          <button className={expanded && flowType === "DEPOSIT" ? "active" : ""} onClick={() => { setFlowType("DEPOSIT"); setExpanded(true); }} type="button">充值</button>
          <button className={expanded && flowType === "WITHDRAWAL" ? "active" : ""} onClick={() => { setFlowType("WITHDRAWAL"); setExpanded(true); }} type="button">取现</button>
        </div>
      </header>
      {expanded && (
        <form onSubmit={submit}>
          <label>金额（元）<input min="0.01" onChange={(event) => setAmountCny(event.target.value)} required step="0.01" type="number" value={amountCny} /></label>
          <label>发生时间<input onChange={(event) => setOccurredAt(event.target.value)} required type="datetime-local" value={occurredAt} /></label>
          <label>银行/券商流水号<input maxLength={128} onChange={(event) => setReference(event.target.value)} placeholder="必填，用于去重与审计" required value={reference} /></label>
          <label>备注<input maxLength={500} onChange={(event) => setNote(event.target.value)} placeholder="选填" value={note} /></label>
          <button disabled={busy} type="submit">确认登记{flowType === "DEPOSIT" ? "充值" : "取现"}</button>
          {!expandedByDefault && <button className="manual-cash-cancel" onClick={() => setExpanded(false)} type="button">取消</button>}
        </form>
      )}
      <p>仅登记资金变化，不连接银行或券商；充值与取现不计入投资盈亏。</p>
      {message && <div className="manual-trade-message" data-state="ready">{message}</div>}
    </div>
  );
}

export function MarketOperationsPanel({
  regime,
  mode = "close",
  capturedAt,
  fallback = false,
  onSelectSecurity,
}: {
  regime?: MarketRegimeState;
  mode?: "close" | "intraday";
  capturedAt?: string;
  fallback?: boolean;
  onSelectSecurity?: (selection: MarketTreemapSelection) => void;
}) {
  const [evidence, setEvidence] = useState<CommandEvidence>({ alerts: [] });
  const [unavailable, setUnavailable] = useState(false);
  const [accountRefresh, setAccountRefresh] = useState(0);
  const [manualDialog, setManualDialog] = useState<"DEPOSIT" | "WITHDRAWAL" | "TRADE" | null>(null);
  const [manualAccountTab, setManualAccountTab] = useState<"overview" | "funds" | "performance" | "reference">("overview");
  const [manualAccountDetailsOpen, setManualAccountDetailsOpen] = useState(false);
  const [actionCenterTabOverride, setActionCenterTab] = useState<"manual" | "events" | "risk" | null>(null);
  const [selectedManualAction, setSelectedManualAction] = useState<
    ManualAccountOverview["action_items"][number]
  >();
  const [selectedTrialMember, setSelectedTrialMember] = useState<
    ModelV14ForwardTrial["micro_pilot"]["members"][number]
  >();

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      try {
        const [
          broker,
          advancement,
          risk,
          alertResponse,
          capitalFlow,
          macroCalendar,
          manualAccount,
          tdx,
          operationsSupport,
          v14ForwardTrial,
        ] = await Promise.all([
          optionalJson<BrokerOverview>(BROKER_API, controller.signal),
          optionalJson<AdvancementOverview>(ADVANCEMENT_API, controller.signal),
          optionalJson<RiskOverview>(`${RISK_API}/overview`, controller.signal),
          optionalJson<{ items: RiskAlert[] }>(
            `${RISK_API}/alerts?limit=8`,
            controller.signal,
          ),
          optionalJson<CapitalFlowState>(CAPITAL_FLOW_API, controller.signal),
          optionalJson<MacroCalendarState>(MACRO_CALENDAR_API, controller.signal),
          optionalJson<ManualAccountOverview>(
            `${MANUAL_ACCOUNT_API}/overview`,
            controller.signal,
          ),
          optionalJson<TdxConnectivityState>(TDX_HEALTH_API, controller.signal),
          optionalJson<OperationsSupportState>(TASK_CONTROL_API, controller.signal),
          optionalJson<ModelV14ForwardTrial>(
            V14_FORWARD_TRIAL_API,
            controller.signal,
          ),
        ]);
        setEvidence({
          broker,
          advancement,
          risk,
          alerts: alertResponse?.items ?? [],
          capitalFlow,
          macroCalendar,
          manualAccount,
          tdx,
          operationsSupport,
          v14ForwardTrial,
        });
        setUnavailable(!broker && !advancement && !risk);
      } catch (error) {
        if ((error as Error).name !== "AbortError") setUnavailable(true);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [accountRefresh]);

  const {
    broker,
    advancement,
    risk,
    alerts,
    capitalFlow,
    macroCalendar,
    manualAccount,
    tdx,
    operationsSupport,
    v14ForwardTrial,
  } = evidence;
  const manualPositionCodes = useMemo(
    () => manualAccount?.positions.map((position) => position.ts_code) ?? [],
    [manualAccount],
  );
  const { batch: manualQuoteBatch, byCode: manualPositionQuotes } =
    useTargetQuotes(manualPositionCodes);
  const cashWeight = Number(risk?.latest_cash_weight);
  const exposure = Number.isFinite(cashWeight)
    ? Math.max(0, Math.min(100, (1 - cashWeight) * 100))
    : null;
  const latestAlerts = useMemo(
    () => alerts.filter((item) => item.trade_date === risk?.latest_trade_date).slice(0, 4),
    [alerts, risk?.latest_trade_date],
  );
  const activeManualStrategy = manualAccount?.strategies.find(
    (item) => item.activation_status === "active_observation",
  );
  const manualNav = Number(manualAccount?.observable_nav_cny);
  const manualEquity = Number(manualAccount?.equity_market_value_cny);
  const manualExposure = Number.isFinite(manualNav) && manualNav > 0 && Number.isFinite(manualEquity)
    ? Math.max(0, Math.min(100, (manualEquity / manualNav) * 100))
    : 0;
  const manualReadiness = manualAccount?.operational_readiness;
  const manualReadinessItems = manualReadiness?.items ?? [];
  const manualBlockingItems = manualReadinessItems.filter(
    (item) => item.blocking && item.status === "blocked",
  );
  const manualPreparationItems = manualBlockingItems.filter((item) =>
    ["broker-cash-confirmation", "daily-candidate-freeze"].includes(item.code),
  );
  const manualHardBlockingItems = manualBlockingItems.filter((item) =>
    !["broker-cash-confirmation", "daily-candidate-freeze"].includes(item.code),
  );
  const manualWaitingItems = manualReadinessItems.filter((item) => item.status === "waiting");
  const manualTotalBudget =
    manualAccount?.current_position_budget_cny ?? manualAccount?.initial_position_budget_cny;
  const manualSingleBudget =
    manualAccount?.current_single_position_budget_cny ?? manualAccount?.single_position_budget_cny;
  const manualExposureLimit = manualAccount?.account
    ? Math.max(0, Math.min(100, Number(manualAccount.account.total_position_limit_rate) * 100))
    : 0;
  const positionEventCount = manualAccount?.position_event_state?.event_count ?? 0;
  const positionEventState = manualAccount?.position_event_state;
  const manualCash = Number(manualAccount?.account?.cash_balance_cny);
  const manualCashRate = Number.isFinite(manualNav) && manualNav > 0 && Number.isFinite(manualCash)
    ? Math.max(0, Math.min(100, (manualCash / manualNav) * 100))
    : null;
  const remainingHoldingCapacity = manualAccount?.account
    ? Math.max(0, manualAccount.account.maximum_holding_count - manualAccount.position_count)
    : null;
  const totalActionCount =
    (manualAccount?.action_items.length ?? 0) +
    positionEventCount +
    (risk?.latest_alert_count ?? 0);
  const actionCenterTab = actionCenterTabOverride
    ?? ((manualAccount?.action_items.length ?? 0) > 0
      ? "manual"
      : (risk?.latest_alert_count ?? 0) > 0
        ? "risk"
        : positionEventCount > 0
          ? "events"
          : "manual");
  const decisionPriority = !manualAccount || !risk
    ? {
        state: "loading",
        label: "决策证据读取中",
        detail: "账户或风险证据尚未完整返回，不形成优先级结论。",
      }
    : manualHardBlockingItems.length > 0
    ? {
        state: "blocked",
        label: "先处理硬阻断",
        detail: `${manualHardBlockingItems.map((item) => item.name).join("、")}未通过，暂不进入人工成交登记。`,
      }
    : manualPreparationItems.length > 0
      ? {
          state: "attention",
          label: "完成盘前人工确认",
          detail: `${manualPreparationItems.map((item) => item.name).join("、")}；登记成交前必须完成。`,
        }
    : (manualAccount?.action_items.length ?? 0) > 0
      ? {
          state: "attention",
          label: "先复核候选与持仓",
          detail: `${manualAccount?.action_items.length ?? 0} 项研究评级已进入人工复核队列。`,
        }
      : (risk?.latest_alert_count ?? 0) > 0
        ? {
            state: "attention",
            label: "先检查风险告警",
            detail: `${risk?.latest_alert_count ?? 0} 项风险阈值需要人工判读。`,
          }
        : positionEventCount > 0
          ? {
              state: "attention",
              label: "先核对持仓事件",
              detail: `${positionEventCount} 项未来持仓事件等待关注。`,
            }
          : {
              state: "clear",
              label: "当前无优先阻断",
              detail: "可继续观察市场与候选证据；任何成交仍由人工决定。",
            };
  const regimeTimestamp =
    mode === "intraday" && capturedAt
      ? new Date(capturedAt).toLocaleString("zh-CN", {
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        })
      : regime?.trade_date;

  return (
    <section
      aria-label="市场驾驶舱策略与风险实况"
      className="market-operations-panel"
      data-evidence={unavailable ? "unavailable" : "connected"}
      id="strategy-risk-status"
    >
      <header className="market-operations-header">
        <div>
          <span>01 · PORTFOLIO COMMAND DECK</span>
          <h2>账户决策中枢</h2>
          <p>资金、仓位、风险与人工行动统一研判；所有成交继续由人决定并在外部券商执行。</p>
        </div>
        <div className="market-operations-actions">
          <strong><i aria-hidden="true">LOCK</i> 自动交易永久关闭</strong>
          <button onClick={() => setManualAccountDetailsOpen(true)} type="button">
            {manualBlockingItems.length > 0 ? `查看${manualBlockingItems.length}项门禁` : "账户详情"}
          </button>
          <button onClick={() => { setSelectedManualAction(undefined); setSelectedTrialMember(undefined); setManualDialog("TRADE"); }} type="button">登记人工成交</button>
        </div>
      </header>
      <div className="cockpit-decision-brief" data-state={decisionPriority.state} aria-label="人工决策摘要">
        <div className="cockpit-decision-priority">
          <span>CURRENT PRIORITY · 当前优先事项</span>
          <strong>{decisionPriority.label}</strong>
          <em>{decisionPriority.detail}</em>
        </div>
        <div className="cockpit-decision-signals" aria-label="人工决策四项核验">
          <article data-state={manualHardBlockingItems.length > 0 ? "blocked" : manualPreparationItems.length > 0 ? "attention" : "ready"}>
            <span>账户门禁</span>
            <strong>
              {manualHardBlockingItems.length > 0
                ? `${manualHardBlockingItems.length} 项硬阻断`
                : manualPreparationItems.length > 0
                  ? `${manualPreparationItems.length} 项待确认`
                  : "可人工实操"}
            </strong>
            <em>{manualReadiness ? `${manualReadiness.passed_count}/${manualReadiness.total_count} 项通过` : "等待证据"}</em>
          </article>
          <article data-state="ready">
            <span>单券预算</span>
            <strong>{money(manualSingleBudget)}</strong>
            <em>{manualAccount ? `权益 ${manualExposure.toFixed(1)}% · 现金 ${manualCashRate === null ? "—" : `${manualCashRate.toFixed(1)}%`}` : "等待仓位"}</em>
          </article>
          <article data-state={fallback ? "attention" : "ready"}>
            <span>市场状态</span>
            <strong>{regime?.temperature_label ?? "等待截面"}</strong>
            <em>{mode === "intraday" && !fallback ? `盘中 ${regimeTimestamp ?? "—"}` : `收盘 ${regime?.trade_date ?? "—"}`}</em>
          </article>
          <article data-state={totalActionCount > 0 ? "attention" : "clear"}>
            <span>行动队列</span>
            <strong>{manualAccount && risk ? `${totalActionCount} 项` : "—"}</strong>
            <em>复核 {manualAccount?.action_items.length ?? "—"} · 事件 {manualAccount ? positionEventCount : "—"} · 风险 {risk?.latest_alert_count ?? "—"}</em>
          </article>
        </div>
        <div className="cockpit-execution-boundary">
          <span>EXECUTION BOUNDARY</span>
          <strong>仅人工决策</strong>
          <em>券商成交后登记 · 全程审计</em>
          <b>{remainingHoldingCapacity === null ? "容量待读取" : `剩余容量 ${remainingHoldingCapacity} 只`}</b>
        </div>
      </div>
      <div className="quant-command-grid">
        <article className="quant-strategy-card manual-account-command-card">
          <header className="manual-command-card-header">
            <div>
              <span>ASSET & EXPOSURE · PRIMARY PERFORMANCE</span>
              <h3>资产与仓位</h3>
              <p>真实净值、可用资金和仓位边界同屏呈现</p>
            </div>
            <div className="manual-account-status-stack">
              <em data-state={manualAccount?.account?.lifecycle_status === "active" ? "ready" : "pending"}>
                {manualAccount?.account?.lifecycle_status === "active" ? "人工账户运行中" : "等待初始化"}
              </em>
            </div>
          </header>

          <section className="manual-command-hero" aria-label="人工实操账户核心状态">
            <div className="manual-command-primary">
              <span>OBSERVABLE NAV · 权威可观察净值</span>
              <strong>{money(manualAccount?.observable_nav_cny)}</strong>
              <div>
                <b className={tone(manualAccount?.capital_based_return)}>
                  {percent(manualAccount?.capital_based_return)}
                </b>
                <em>累计投资收益 · {money(manualAccount?.account_pnl_cny)}</em>
              </div>
              <div className="manual-capital-structure" aria-label="人工账户资金结构">
                <div>
                  <span>权益市值</span>
                  <strong>{money(manualAccount?.equity_market_value_cny)}</strong>
                  <i data-kind="equity" style={{ width: `${manualExposure}%` }} />
                </div>
                <div>
                  <span>可用现金</span>
                  <strong>{money(manualAccount?.account?.cash_balance_cny)}</strong>
                  <i data-kind="cash" style={{ width: `${manualCashRate ?? 0}%` }} />
                </div>
              </div>
            </div>
            <div className="manual-allocation-visual">
              <ManualAccountCommandChart
                available={Boolean(manualAccount?.initialized && manualAccount.account)}
                exposure={manualExposure}
                exposureLimit={manualExposureLimit}
              />
              <p>
                <span><i data-kind="equity" />当前 {manualExposure.toFixed(1)}%</span>
                <span><i data-kind="limit" />上限 {manualAccount ? `${manualExposureLimit.toFixed(1)}%` : "—"}</span>
              </p>
            </div>
            <div className="manual-command-status-grid">
              <div><span>总仓位预算</span><strong>{money(manualTotalBudget)}</strong><em>当前净值动态计算</em></div>
              <div><span>单券预算</span><strong>{money(manualSingleBudget)}</strong><em>研究预警上限</em></div>
              <div><span>下一交易日</span><strong>{manualReadiness?.next_open_trade_date ?? "—"}</strong><em>交易日历权威口径</em></div>
              <div><span>持仓 / 成交</span><strong>{manualAccount?.position_count ?? "—"} / {manualAccount?.fill_count ?? "—"}</strong><em>证券数 / 真实回报</em></div>
            </div>
          </section>

          <details
            className="manual-account-details"
            open={manualAccountDetailsOpen}
            onToggle={(event) => setManualAccountDetailsOpen(event.currentTarget.open)}
          >
            <summary>
              <div><span>ACCOUNT EVIDENCE</span><strong>账户详情与审计</strong></div>
              <p><b>{manualReadiness ? `${manualReadiness.passed_count}/${manualReadiness.total_count} 门禁通过` : "证据读取中"}</b><em>持仓 · 资金成交 · 门禁证据 · 规则审计</em></p>
            </summary>
          <nav className="manual-account-tabs" role="tablist" aria-label="人工账户视图">
            {[
              ["overview", "决策总览", "DECISION"],
              ["funds", "资金与交易", "FUNDS & FILLS"],
              ["performance", "持仓与绩效", "POSITION & PNL"],
              ["reference", "规则与对照", "RULES & REFERENCE"],
            ].map(([id, label, code]) => (
              <button
                className={manualAccountTab === id ? "active" : ""}
                key={id}
                onClick={() => setManualAccountTab(id as typeof manualAccountTab)}
                role="tab"
                aria-selected={manualAccountTab === id}
                type="button"
              >
                <span>{code}</span>
                <strong>{label}</strong>
              </button>
            ))}
          </nav>

          {manualAccountTab === "overview" && (
            <div className="manual-account-tab-panel" role="tabpanel">
              <div className="manual-decision-strip" aria-label="人工账户决策边界">
                <div><span>组合仓位预算</span><strong>{money(manualTotalBudget)}</strong><em>随当前净值动态计算</em></div>
                <div><span>单券仓位预算</span><strong>{money(manualSingleBudget)}</strong><em>超限仅预警，人工确认</em></div>
                <div><span>当前执行策略</span><strong>{activeManualStrategy?.strategy_name ?? "等待策略绑定"}</strong><em>{activeManualStrategy?.version ?? "—"}</em></div>
                <div><span>持仓事件</span><strong data-state={positionEventCount > 0 ? "attention" : "clear"}>{positionEventCount} 项</strong><em>未来45日已知事项</em></div>
              </div>
              <section className="manual-account-activity-deck" aria-label="当前持仓与账户活动">
                <header>
                  <div><span>LIVE ACCOUNT LEDGER</span><strong>当前持仓与账户活动</strong></div>
                  <b>
                    {manualAccount ? `${manualAccount.position_count} 只持仓 · ${manualAccount.fill_count} 笔成交` : "读取中"}
                    {manualQuoteBatch ? ` · 行情 ${manualQuoteBatch.received_count}/${manualQuoteBatch.requested_count}` : ""}
                  </b>
                </header>
                <div>
                  <article className="manual-position-preview">
                    <span>POSITION SNAPSHOT</span>
                    {manualAccount?.positions.slice(0, 3).map((position) => {
                      const liveQuote = manualPositionQuotes.get(position.ts_code);
                      return <p key={position.ts_code}>
                        <strong>{position.name}</strong>
                        <em>{position.ts_code} · {Number(position.shares).toLocaleString("zh-CN")} 股 · {liveQuote ? `${targetQuoteFreshnessLabel(liveQuote)} · ¥${Number(liveQuote.price).toFixed(2)}` : `收盘估值 · 已观察${position.observed_trade_days}日`}</em>
                        <b className={tone(liveQuote?.pct_change ?? position.unrealized_return)}>{liveQuote ? percent(liveQuote.pct_change) : percent(position.unrealized_return)}</b>
                      </p>;
                    })}
                    {manualAccount && manualAccount.positions.length === 0 && (
                      <div className="manual-activity-empty"><strong>当前无持仓</strong><em>现金100%；首次真实成交登记后自动形成持仓快照</em></div>
                    )}
                    {!manualAccount && <div className="manual-activity-empty"><strong>持仓账本读取中</strong></div>}
                  </article>
                  <article className="manual-ledger-preview">
                    <span>ACCOUNT ACTIVITY</span>
                    <div>
                      <p><strong>{manualAccount?.fill_count ?? "—"}</strong><em>真实成交</em></p>
                      <p><strong>{manualAccount?.cash_flow_count ?? "—"}</strong><em>资金流水</em></p>
                      <p><strong>{manualAccount?.completed_review_count ?? "—"}</strong><em>卖后复盘</em></p>
                    </div>
                    {manualAccount?.recent_cash_flows[0] ? (
                      <small>最近{manualAccount.recent_cash_flows[0].flow_type === "DEPOSIT" ? "充值" : "取现"} · {money(manualAccount.recent_cash_flows[0].amount_cny)} · {new Date(manualAccount.recent_cash_flows[0].occurred_at).toLocaleString("zh-CN")}</small>
                    ) : <small>当前尚无外部资金流水；初始资金不计为投资收益。</small>}
                  </article>
                </div>
              </section>
              {manualReadiness && (
                <details className="manual-readiness-details" open={!manualReadiness.ready_for_manual_pilot}>
                  <summary>
                    <div><span>OPERATIONAL EVIDENCE</span><strong>实操证据与交易边界</strong></div>
                    <p>
                      <b data-state={manualBlockingItems.length > 0 ? "blocked" : "ready"}>
                        {manualBlockingItems.length > 0 ? `${manualBlockingItems.length} 项阻断` : "静态证据就绪"}
                      </b>
                      <em>{manualReadiness.passed_count} 项通过 · {manualWaitingItems.length} 项盘中/成交后核验</em>
                    </p>
                  </summary>
                  <div className="manual-readiness-evidence-grid">
                    {manualReadinessItems.map((item) => (
                      <article key={item.code} data-state={item.status}>
                        <i />
                        <span>{item.name}</span>
                        <strong>{item.status === "passed" ? "通过" : item.status === "waiting" ? "动态核验" : "阻断"}</strong>
                        <em>{item.evidence}</em>
                      </article>
                    ))}
                  </div>
                  <footer>
                    <span>{manualReadiness.conclusion}</span>
                    {manualBlockingItems.length > 0 && <a href="/settings?tab=manual">前往实操账户处理 →</a>}
                  </footer>
                </details>
              )}
              <section className="manual-operations-support" aria-label="实盘支持环境">
                <header>
                  <div><span>OPERATIONS SUPPORT</span><strong>实盘支持环境</strong></div>
                  <em>仅用于运行提示；真正成交仍以逐笔门禁和券商回报为准</em>
                </header>
                <div>
                  <article data-state={tdx?.status === "ok" ? "passed" : "blocked"}>
                    <span>通达信通信</span>
                    <strong>{tdx?.status === "ok" ? "正常" : tdx ? "异常" : "读取中"}</strong>
                    <em>{tdx?.latency_ms != null ? `${tdx.latency_ms}ms · ${new Date(tdx.checked_at).toLocaleTimeString("zh-CN", { hour12: false })}` : tdx?.message ?? "等待探测"}</em>
                  </article>
                  <article data-state={operationsSupport?.worker.status === "healthy" ? "passed" : "blocked"}>
                    <span>任务执行器</span>
                    <strong>{operationsSupport?.worker.status === "healthy" ? "心跳正常" : operationsSupport ? "需要检查" : "读取中"}</strong>
                    <em>{operationsSupport?.worker.heartbeat_at ? new Date(operationsSupport.worker.heartbeat_at).toLocaleString("zh-CN", { hour12: false }) : operationsSupport?.worker.state ?? "等待心跳"}</em>
                  </article>
                  <article data-state={(operationsSupport?.summary.today_attention ?? 0) === 0 ? "passed" : "waiting"}>
                    <span>任务队列</span>
                    <strong>{operationsSupport ? `${operationsSupport.summary.running_jobs} 运行 / ${operationsSupport.summary.queued_jobs} 排队` : "读取中"}</strong>
                    <em>今日异常关注 {operationsSupport?.summary.today_attention ?? "—"} 项</em>
                  </article>
                </div>
              </section>
            </div>
          )}

          {manualAccountTab === "funds" && manualAccount?.initialized && manualAccount.account && (
            <div className="manual-account-tab-panel" role="tabpanel">
              <div className="manual-account-fund-grid manual-account-fund-grid-v2">
                <span><em>INITIAL CAPITAL</em><b>{money(manualAccount.account.initial_capital_cny)}</b>初始资金</span>
                <span><em>AVAILABLE CASH</em><b>{money(manualAccount.account.cash_balance_cny)}</b>可用现金</span>
                <span><em>NET CASH FLOW</em><b>{money(manualAccount.net_external_cash_flow_cny)}</b>外部净入金</span>
                <span><em>DEPOSIT / WITHDRAWAL</em><b>{money(manualAccount.deposit_cny)} / {money(manualAccount.withdrawal_cny)}</b>累计充值 / 取现</span>
              </div>
              <div className="manual-operation-callout">
                <div><span>人工成交登记</span><strong>先在券商端成交，再录入真实回报</strong><em>系统执行门禁、费用核算和审计留痕，但不会向券商发送订单。</em></div>
                <b>交易所硬规则强制执行 · 研究风控仅友情提示</b>
              </div>
              {v14ForwardTrial ? (
                <section className="manual-v14-trial-panel">
                  <header>
                    <div><span>V1.4 DUAL-TRACK TRIAL</span><strong>Top30影子验证 · 人工微型试用</strong></div>
                    <em data-state={v14ForwardTrial.plan.lifecycle}>{v14ForwardTrial.plan.lifecycle === "scheduled" ? `${v14ForwardTrial.plan.planned_start_date} 启动` : v14ForwardTrial.plan.lifecycle === "active" ? "前向观察中" : "等待评价"}</em>
                  </header>
                  <div className="manual-v14-trial-budget">
                    <span><b>{v14ForwardTrial.shadow.member_count}只</b>科学影子池</span>
                    <span><b>{money(v14ForwardTrial.micro_pilot.budget.reference_total_limit_cny)}</b>试用总上限 5%</span>
                    <span><b>{money(v14ForwardTrial.micro_pilot.budget.reference_single_limit_cny)}</b>单券硬上限 1%</span>
                    <span><b>{v14ForwardTrial.micro_pilot.budget.maximum_simultaneous_holdings}只</b>同时持仓上限</span>
                  </div>
                  <div className="manual-v14-trial-members">
                    {v14ForwardTrial.micro_pilot.members.map((member) => (
                      <button
                        key={member.ts_code}
                        onClick={() => {
                          setSelectedManualAction(undefined);
                          setSelectedTrialMember(member);
                          setManualDialog("TRADE");
                        }}
                        type="button"
                      >
                        <b>{String(member.observation_rank).padStart(2, "0")}</b>
                        <span><strong>{member.name}</strong><em>{member.ts_code} · {member.industry ?? "行业待补"}</em></span>
                        <i>人工预检 →</i>
                      </button>
                    ))}
                  </div>
                  <footer>微型试用只积累人工操作与风险纪律记录，不计入V1.4 Top30晋级证据。</footer>
                </section>
              ) : null}
              <div className="manual-account-actions" aria-label="人工账户快捷操作">
                <button type="button" onClick={() => setManualDialog("DEPOSIT")}>充值</button>
                <button type="button" onClick={() => setManualDialog("WITHDRAWAL")}>取现</button>
                <button type="button" onClick={() => { setSelectedManualAction(undefined); setSelectedTrialMember(undefined); setManualDialog("TRADE"); }}>人工交易</button>
                <a href="/settings?tab=manual">完整账户管理</a>
              </div>
              <div className="manual-account-operation-note">
                <span>MANUAL PILOT · {manualAccount.account.start_trade_date}</span>
                <strong>自动下单永久关闭</strong>
                <em>仅登记外部券商真实资金和成交回报</em>
              </div>
            </div>
          )}

          {manualAccountTab === "performance" && (
            <div className="manual-account-tab-panel" role="tabpanel">
              <div className="manual-performance-grid manual-performance-grid-v2">
                <article><span>已实现盈亏</span><strong className={tone(manualAccount?.realized_pnl_cny)}>{money(manualAccount?.realized_pnl_cny)}</strong><em>已闭合交易周期</em></article>
                <article><span>未实现盈亏</span><strong className={tone(manualAccount?.unrealized_pnl_cny)}>{money(manualAccount?.unrealized_pnl_cny)}</strong><em>最新权威收盘估值</em></article>
                <article><span>真实成交 / 闭合周期</span><strong>{manualAccount?.fill_count ?? 0} / {manualAccount?.closed_episode_count ?? 0}</strong><em>只统计人工录入真实成交</em></article>
                <article><span>自动卖后复盘</span><strong>{manualAccount?.completed_review_count ?? 0}</strong><em>卖清后冻结参数同区间回放</em></article>
              </div>
              <div className="manual-performance-policy">
                <span>PERFORMANCE POLICY</span>
                <strong>{activeManualStrategy?.strategy_name ?? "等待策略绑定"} · {activeManualStrategy?.version ?? "—"}</strong>
                <p>{manualAccount?.performance_policy.conclusion ?? "绩效主口径为人工实操账户；充值与取现作为外部资金流剔除，不把入金误计为收益。"}</p>
              </div>
              {!!manualAccount?.positions.length && (
                <div className="manual-live-performance-list">
                  {manualAccount.positions.map((position) => {
                    const liveQuote = manualPositionQuotes.get(position.ts_code);
                    return <article key={position.ts_code}>
                      <span>{position.name} · {position.ts_code}</span>
                      <strong className={tone(liveQuote?.pct_change ?? position.unrealized_return)}>{liveQuote ? `¥${Number(liveQuote.price).toFixed(2)} · ${percent(liveQuote.pct_change)}` : percent(position.unrealized_return)}</strong>
                      <em>
                        {liveQuote ? `${liveQuote.source.toUpperCase()} · ${targetQuoteFreshnessLabel(liveQuote)}` : "权威收盘"} · 已观察{position.observed_trade_days}个交易日 · MFE {percent(position.maximum_favorable_excursion)} · MAE {percent(position.maximum_adverse_excursion)}
                      </em>
                    </article>;
                  })}
                </div>
              )}
            </div>
          )}

          {manualAccountTab === "reference" && (
            <div className="manual-account-tab-panel" role="tabpanel">
              <div className="manual-reference-layout">
                <section>
                  <span>ACCOUNT BOUNDARY</span>
                  <strong>人工账户是唯一正式绩效口径</strong>
                  <ul>
                    <li>自动下单永久关闭，所有买卖由人决定并在券商端执行。</li>
                    <li>交易所、资金、持仓与T+1属于硬约束；研究风控仅提示。</li>
                    <li>充值与取现作为外部资金流剔除，不计入投资收益。</li>
                    <li>卖清后自动生成复盘证据，不自动产生下一笔交易。</li>
                  </ul>
                </section>
                <section>
                  <span>RESEARCH REFERENCE</span>
                  <strong>旧研究账户仅用于模型对照</strong>
                  <div className="manual-reference-grid">
                    <span><b>{money(broker?.latest_observable_nav)}</b>参考净值</span>
                    <span><b className={tone(risk?.latest_observable_return)}>{percent(risk?.latest_observable_return)}</b>最近日收益</span>
                    <span><b>{exposure === null ? "—" : `${exposure.toFixed(1)}%`}</b>权益暴露</span>
                    <span><b>{advancement?.account?.position_count ?? "—"}</b>情景持仓</span>
                  </div>
                </section>
              </div>
            </div>
          )}

          <p className="quant-evidence-boundary manual-account-boundary">
            人工实操记录 · 交易所与账务规则硬约束 · 研究风控仅预警 · 不自动交易
          </p>
          </details>
          {manualDialog && (
            <div className="manual-account-modal-backdrop" role="presentation" onMouseDown={(event) => {
              if (event.target === event.currentTarget) {
                setManualDialog(null);
                setSelectedManualAction(undefined);
                setSelectedTrialMember(undefined);
              }
            }}>
              <section className="manual-account-modal" role="dialog" aria-modal="true" aria-label={manualDialog === "TRADE" ? "人工交易" : manualDialog === "DEPOSIT" ? "充值" : "取现"}>
                <header>
                  <div>
                    <span>{manualDialog === "TRADE" ? "MANUAL BROKER FILL" : "ACCOUNT CASH FLOW"}</span>
                    <strong>{manualDialog === "TRADE" ? "人工交易与成交回报" : manualDialog === "DEPOSIT" ? "登记充值" : "登记取现"}</strong>
                  </div>
                  <button type="button" aria-label="关闭账户操作弹窗" onClick={() => { setManualDialog(null); setSelectedManualAction(undefined); setSelectedTrialMember(undefined); }}>×</button>
                </header>
                {manualDialog === "TRADE" ? (
                  <ManualTradeWorkbench
                    expandedByDefault
                    initialSide={selectedManualAction?.action_code === "SELL_REVIEW" ? "SELL" : "BUY"}
                    initialTsCode={selectedTrialMember?.ts_code ?? selectedManualAction?.ts_code ?? ""}
                    researchContext={selectedTrialMember && v14ForwardTrial ? {
                      templateCode: "v14_micro_pilot",
                      planId: v14ForwardTrial.plan.id,
                      label: `${v14ForwardTrial.micro_pilot.strategy_code} · #${selectedTrialMember.observation_rank} ${selectedTrialMember.name}`,
                    } : undefined}
                    onUpdated={() => {
                      setAccountRefresh((value) => value + 1);
                      setSelectedManualAction(undefined);
                      setSelectedTrialMember(undefined);
                    }}
                  />
                ) : (
                  <ManualCashFlowWorkbench
                    defaultFlowType={manualDialog}
                    expandedByDefault
                    onUpdated={() => setAccountRefresh((value) => value + 1)}
                  />
                )}
              </section>
            </div>
          )}
        </article>

        <article className="quant-risk-card">
          <header>
            <div>
              <span>ACTION CENTER</span>
              <h3>行动、事件与风险</h3>
            </div>
            <em data-state={actionCenterTab === "manual" ? "ready" : actionCenterTab === "events" ? (positionEventCount ? "warning" : "ready") : risk?.latest_alert_count ? "warning" : "ready"}>
              {actionCenterTab === "manual"
                ? `${manualAccount?.action_items.length ?? 0} 项待人工复核`
                : actionCenterTab === "events"
                  ? `${positionEventCount} 项持仓事件`
                  : risk ? `${risk.latest_alert_count} 项当日告警` : "等待证据"}
            </em>
          </header>
          <div className="quant-action-overview">
            <div><span>人工复核</span><strong>{manualAccount?.action_items.length ?? "—"}</strong></div>
            <div><span>持仓事件</span><strong>{manualAccount ? positionEventCount : "—"}</strong></div>
            <div><span>风险告警</span><strong>{risk?.latest_alert_count ?? "—"}</strong></div>
          </div>
          <nav className="quant-action-tabs" role="tablist" aria-label="人工行动、持仓事件与风险视图">
            <button className={actionCenterTab === "manual" ? "active" : ""} onClick={() => setActionCenterTab("manual")} role="tab" aria-selected={actionCenterTab === "manual"} type="button">人工复核</button>
            <button className={actionCenterTab === "risk" ? "active" : ""} onClick={() => setActionCenterTab("risk")} role="tab" aria-selected={actionCenterTab === "risk"} type="button">风险告警</button>
            <button className={actionCenterTab === "events" ? "active" : ""} onClick={() => setActionCenterTab("events")} role="tab" aria-selected={actionCenterTab === "events"} type="button">持仓事件</button>
          </nav>
          {actionCenterTab === "manual" ? (
            <div className="quant-manual-action-list">
              {manualAccount?.action_items.map((item) => (
                <button
                  data-action={item.action_code === "BUY_REVIEW" ? "buy" : "sell"}
                  key={`${item.action_code}-${item.ts_code}`}
                  onClick={() => {
                    setSelectedManualAction(item);
                    setSelectedTrialMember(undefined);
                    setManualDialog("TRADE");
                  }}
                  type="button"
                >
                  <i />
                  <span><strong>{item.name} · {item.rating_label}</strong><em>{item.ts_code} · 信号可用 {item.signal_available_date}</em></span>
                  <b>{Number(item.rating_score).toFixed(1)}</b>
                  <small>{item.reason}</small>
                </button>
              ))}
              {manualAccount && manualAccount.action_items.length === 0 && (
                <div className="quant-alert-clear"><strong>暂无方向性人工复核项</strong><span>中性评级不进入行动清单；可在智能选股继续研究</span></div>
              )}
              {!manualAccount && <div className="quant-alert-empty">人工账户与研究评级证据读取中</div>}
            </div>
          ) : actionCenterTab === "events" ? (
            <div className="quant-position-event-list">
              {manualAccount?.position_events.map((event) => (
                <button
                  data-severity={event.severity}
                  key={event.event_key}
                  onClick={() => onSelectSecurity?.({ ts_code: event.ts_code, name: event.name, industry: "持仓事件" })}
                  type="button"
                >
                  <time>{event.event_date}</time>
                  <span><strong>{event.name} · {event.title}</strong><em>{event.ts_code} · {event.detail}</em></span>
                  <b>{event.event_date === positionEventState?.as_of ? "今日" : "待关注"}</b>
                  <small>{event.source} · 已知于 {event.observed_on}</small>
                </button>
              ))}
              {manualAccount && positionEventState?.status === "no_positions" && (
                <div className="quant-alert-clear"><strong>当前人工账户暂无持仓</strong><span>建立真实持仓后，系统按权威截止扫描未来45日已知事件</span></div>
              )}
              {manualAccount && positionEventState?.status === "ready" && positionEventCount === 0 && (
                <div className="quant-alert-clear"><strong>未来45日无已验证持仓事件</strong><span>已覆盖 {positionEventState.covered_security_count}/{positionEventState.held_security_count} 只当前持仓</span></div>
              )}
              {manualAccount && positionEventState?.status === "unavailable" && (
                <div className="quant-alert-empty">权威交易日缺失，持仓事件扫描未启用</div>
              )}
              {!manualAccount && <div className="quant-alert-empty">人工账户持仓与事件证据读取中</div>}
            </div>
          ) : (
            <div className="quant-risk-tab-panel">
              <div className="quant-risk-summary">
                <div><span>当前回撤</span><strong className={tone(risk?.latest_drawdown)}>{percent(risk?.latest_drawdown)}</strong></div>
                <div><span>最大单券</span><strong>{ratioPercent(risk?.latest_maximum_security_weight)}</strong></div>
                <div><span>前十大权重</span><strong>{ratioPercent(risk?.latest_top10_weight)}</strong></div>
              </div>
              <div className="quant-alert-list">
              {latestAlerts.map((alert) => (
                <div key={`${alert.trade_date}-${alert.alert_code}`} data-severity={alert.severity}>
                  <i />
                  <div>
                    <strong>{alertLabels[alert.alert_code] ?? alert.metric_name}</strong>
                    <span>{alert.trade_date} · {alert.observation_regime === "forward_observation" ? "前瞻观察" : "历史基线"}</span>
                  </div>
                  <em>{metricValue(alert)}</em>
                </div>
              ))}
              {risk && latestAlerts.length === 0 && (
                <div className="quant-alert-clear">
                  <strong>当日暂无风险阈值告警</strong>
                  <span>持续按 60 秒周期读取已治理风险证据</span>
                </div>
              )}
              {!risk && <div className="quant-alert-empty">风险证据接口读取中</div>}
              </div>
            </div>
          )}
          <footer>
            <span>血缘缺口 {risk?.forward_lineage_gap_day_count ?? "—"}</span>
            <span>时点违规 {risk?.point_in_time_violation_count ?? "—"}</span>
            <span>恒等式破坏 {risk?.attribution_identity_break_count ?? "—"}</span>
          </footer>
        </article>
      </div>

      <header className="cockpit-support-heading">
        <div><span>SUPPORTING EVIDENCE</span><h3>资金与事件证据</h3></div>
        <p>只展示已验证事实；缺失数据保持可信空状态，不以模型或样例补齐。</p>
      </header>
      <div className="quant-evidence-reserve">
        <article>
          <header>
            <div><span>CAPITAL FLOW & CROWDING</span><h3>资金流向与拥挤度</h3></div>
            <em>已验证市场代理 + 预留接口</em>
          </header>
          <div className="quant-verified-proxies">
            <div><span>成交额前十集中度</span><strong>{regime ? `${Number(regime.top10_amount_share).toFixed(2)}%` : "—"}</strong><em>PostgreSQL 日截面</em></div>
            <div><span>成交额 HHI</span><strong>{regime ? Number(regime.amount_hhi).toFixed(2) : "—"}</strong><em>0–10000 集中度刻度</em></div>
            <div><span>60日成交活跃分位</span><strong>{regime?.amount_percentile ? `${Number(regime.amount_percentile).toFixed(1)}%` : "—"}</strong><em>非资金流口径</em></div>
          </div>
          <div className="quant-reserved-grid">
            {capitalFlow?.industries.length ? (
              <CapitalFlowList
                title="行业净流入前三"
                items={capitalFlow.industries}
                tradeDate={capitalFlow.trade_date}
              />
            ) : <ReservedSlot title="行业资金流向" note="等待Tushare盘后资金证据同步" />}
            {capitalFlow?.concepts.length ? (
              <CapitalFlowList
                title="概念净流入前三"
                items={capitalFlow.concepts}
                tradeDate={capitalFlow.trade_date}
              />
            ) : <ReservedSlot title="概念资金流向" note="等待Tushare盘后资金证据同步" />}
          </div>
        </article>

        <article>
          <header>
            <div><span>EVENT-DRIVEN WATCH</span><h3>事件驱动与研究日历</h3></div>
            <em>不以模型猜测补齐事件</em>
          </header>
          <div className="quant-event-evidence">
            <div>
              <span>公司行动审计</span>
              <strong>{broker ? `${broker.corporate_action_count} 项` : "—"}</strong>
              <em>仅限当前参考账户已入账记录</em>
            </div>
            <div>
              <span>事件数据截止</span>
              <strong>{broker?.latest_trade_date ?? "—"}</strong>
              <em>不等同未来事件日历</em>
            </div>
          </div>
          <div className="quant-event-action-grid">
            <MacroCalendar state={macroCalendar} />
            <div className="quant-position-event-status" data-state={positionEventState?.status ?? "loading"}>
              <span>持仓事件提醒</span>
              <strong>{manualAccount ? `${positionEventCount} 项` : "读取中"}</strong>
              <em>{positionEventState?.status === "no_positions" ? "当前无持仓；事件扫描已就绪" : positionEventState?.status === "ready" ? `覆盖 ${positionEventState.covered_security_count}/${positionEventState.held_security_count} 只持仓 · 未来45日` : "等待权威截止与持仓证据"}</em>
            </div>
          </div>
        </article>
      </div>
    </section>
  );
}
