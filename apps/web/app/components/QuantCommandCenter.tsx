"use client";

import {
  useEffect,
  useMemo,
  useState,
  type CSSProperties,
  type FormEvent,
} from "react";

import { authFetch } from "./ApplicationAuthGate";
import {
  formatApiErrorPayload,
  normalizeAshareTsCode,
} from "../lib/apiContract.mjs";
import type { MarketRegimeState } from "./MarketRegimeCenter";
import type { MarketTreemapSelection } from "./MarketTreemap";

const BROKER_API =
  "/api/v1/models/broker-execution/overview";
const ADVANCEMENT_API =
  "/api/v1/models/forward-advancement/overview";
const RISK_API = "/api/v1/models/risk-monitor";
const CAPITAL_FLOW_API = "/api/v1/market/capital-flow";
const MACRO_CALENDAR_API = "/api/v1/market/macro-calendar/cockpit";
const MANUAL_ACCOUNT_API = "/api/v1/trading/manual-account";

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

function amount(value: string | null | undefined): string {
  if (value == null) return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  if (parsed >= 1e12) return `${(parsed / 1e12).toFixed(2)}万亿`;
  return `${(parsed / 1e8).toFixed(2)}亿`;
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
          research_observation_run_id: researchContext?.observationRunId ?? null,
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
          {precheck.acknowledgement_required && (
            <label className="manual-gate-acknowledgement">
              人工确认理由（必填）
              <input
                maxLength={500}
                onChange={(event) => setGateExceptionReason(event.target.value)}
                placeholder="说明已复核的预警及仍决定成交的原因"
                required
                value={gateExceptionReason}
              />
            </label>
          )}
          <footer className="manual-fill-actions">
            <div>
              <strong>提交边界</strong>
              <em>门禁5分钟有效；仅登记已成交回报，不会向券商发送订单。</em>
            </div>
            <button
              disabled={busy || feeBusy || !feeQuote || (precheck.acknowledgement_required && !gateExceptionReason.trim())}
              onClick={() => void recordFill()}
              type="button"
            >确认费用并录入成交回报</button>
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
          external_reference: reference.trim() || null,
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
          <label>银行/券商流水号<input maxLength={128} onChange={(event) => setReference(event.target.value)} placeholder="选填，用于去重与审计" value={reference} /></label>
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
  const [actionCenterTab, setActionCenterTab] = useState<"manual" | "events" | "risk">("manual");
  const [selectedManualAction, setSelectedManualAction] = useState<
    ManualAccountOverview["action_items"][number]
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
        ]);
        setEvidence({
          broker,
          advancement,
          risk,
          alerts: alertResponse?.items ?? [],
          capitalFlow,
          macroCalendar,
          manualAccount,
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

  const { broker, advancement, risk, alerts, capitalFlow, macroCalendar, manualAccount } = evidence;
  const cashWeight = Number(risk?.latest_cash_weight);
  const exposure = Number.isFinite(cashWeight)
    ? Math.max(0, Math.min(100, (1 - cashWeight) * 100))
    : null;
  const temperature = Number(regime?.temperature_score);
  const gaugeValue = Number.isFinite(temperature)
    ? Math.max(0, Math.min(100, temperature))
    : 0;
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
  const positionEventCount = manualAccount?.position_event_state?.event_count ?? 0;
  const positionEventState = manualAccount?.position_event_state;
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
          <span>MANUAL DECISION DESK</span>
          <h2>人工决策工作台</h2>
          <p>把账户、市场状态和待处理风险收敛为同一人工工作流。</p>
        </div>
        <strong>自动交易永久关闭</strong>
      </header>
      <div className="quant-command-summary" aria-label="人工决策关键摘要">
        <article>
          <span>账户总资产</span>
          <strong>{money(manualAccount?.observable_nav_cny)}</strong>
          <em>{manualAccount?.account?.lifecycle_status === "active" ? "人工账户运行中" : "等待账户初始化"}</em>
        </article>
        <article>
          <span>可用现金</span>
          <strong>{money(manualAccount?.account?.cash_balance_cny)}</strong>
          <em>只登记外部券商真实资金</em>
        </article>
        <article data-state={(manualAccount?.action_items.length ?? 0) > 0 ? "attention" : "clear"}>
          <span>待人工复核</span>
          <strong>{manualAccount ? `${manualAccount.action_items.length} 项` : "—"}</strong>
          <em>评级与持仓交集，不形成订单</em>
        </article>
        <article data-state={(risk?.latest_alert_count ?? 0) > 0 ? "attention" : "clear"}>
          <span>当日风险告警</span>
          <strong>{risk ? `${risk.latest_alert_count} 项` : "—"}</strong>
          <em>{risk?.latest_trade_date ?? "等待风险证据"}</em>
        </article>
        <article data-state={positionEventCount > 0 ? "attention" : "clear"}>
          <span>未来持仓事件</span>
          <strong>{manualAccount ? `${positionEventCount} 项` : "—"}</strong>
          <em>{positionEventState?.status === "no_positions" ? "当前无持仓" : `未来45日 · 截止 ${positionEventState?.as_of ?? "—"}`}</em>
        </article>
      </div>
      <div className="quant-command-grid">
        <article className="quant-strategy-card">
          <header>
            <div>
              <span>MANUAL ACCOUNT · PRIMARY PERFORMANCE</span>
              <h3>人工实操账户</h3>
            </div>
            <em data-state={manualAccount?.account?.lifecycle_status === "active" ? "ready" : "pending"}>
              {manualAccount?.account?.lifecycle_status === "active" ? "人工运行中" : "等待初始化"}
            </em>
          </header>
          <nav className="manual-account-tabs" role="tablist" aria-label="人工账户视图">
            {[
              ["overview", "账户总览", "OVERVIEW"],
              ["funds", "实操与资金", "OPERATIONS"],
              ["performance", "策略与绩效", "PERFORMANCE"],
              ["reference", "研究对照", "REFERENCE"],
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
              <div className="quant-strategy-kpis">
                <div><span>账户总资产</span><strong>{money(manualAccount?.observable_nav_cny)}</strong><em>现金 + 权威收盘市值</em></div>
                <div><span>累计投资收益</span><strong className={tone(manualAccount?.capital_based_return)}>{percent(manualAccount?.capital_based_return)}</strong><em>{money(manualAccount?.account_pnl_cny)}</em></div>
                <div><span>权益暴露</span><strong>{manualExposure.toFixed(1)}%</strong><em>{money(manualAccount?.equity_market_value_cny)}</em></div>
                <div><span>持仓证券</span><strong>{manualAccount?.position_count ?? "—"}</strong><em>{activeManualStrategy?.strategy_name ?? "等待策略绑定"}</em></div>
              </div>
              <div className="quant-exposure-bar" aria-label="人工账户权益与现金权重">
                <i style={{ width: `${manualExposure}%` }} />
                <div><span>权益 {manualExposure.toFixed(1)}%</span><span>现金 {(100 - manualExposure).toFixed(1)}%</span></div>
              </div>
              <div className="quant-attribution-row">
                <div><span>已实现盈亏</span><strong className={tone(manualAccount?.realized_pnl_cny)}>{money(manualAccount?.realized_pnl_cny)}</strong><em>已闭合交易周期</em></div>
                <div><span>未实现盈亏</span><strong className={tone(manualAccount?.unrealized_pnl_cny)}>{money(manualAccount?.unrealized_pnl_cny)}</strong><em>最新权威收盘估值</em></div>
              </div>
              {manualAccount?.operational_readiness && (
                <section className="manual-pilot-readiness" aria-label="人工实操就绪核检">
                  <header>
                    <div><span>MANUAL PILOT READINESS</span><strong>人工实操就绪核检</strong></div>
                    <b data-state={manualAccount.operational_readiness.ready_for_manual_pilot ? "ready" : "blocked"}>
                      {manualAccount.operational_readiness.ready_for_manual_pilot ? "静态证据就绪" : "存在阻断"}
                    </b>
                  </header>
                  <div>
                    {manualAccount.operational_readiness.items.map((item) => (
                      <article key={item.code} data-state={item.status}>
                        <i />
                        <span>{item.name}</span>
                        <strong>{item.status === "passed" ? "通过" : item.status === "waiting" ? "盘中/成交后核验" : "阻断"}</strong>
                        <em>{item.evidence}</em>
                      </article>
                    ))}
                  </div>
                  <footer>{manualAccount.operational_readiness.conclusion}</footer>
                </section>
              )}
              <section className="manual-account-activity-deck" aria-label="当前持仓与账户活动">
                <header>
                  <div><span>LIVE ACCOUNT LEDGER</span><strong>当前持仓与账户活动</strong></div>
                  <b>{manualAccount ? `${manualAccount.position_count} 只持仓 · ${manualAccount.fill_count} 笔成交` : "读取中"}</b>
                </header>
                <div>
                  <article className="manual-position-preview">
                    <span>POSITION SNAPSHOT</span>
                    {manualAccount?.positions.slice(0, 3).map((position) => (
                      <p key={position.ts_code}>
                        <strong>{position.name}</strong>
                        <em>{position.ts_code} · {Number(position.shares).toLocaleString("zh-CN")} 股 · 已观察{position.observed_trade_days}日</em>
                        <b className={tone(position.unrealized_return)}>{percent(position.unrealized_return)}</b>
                      </p>
                    ))}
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
            </div>
          )}

          {manualAccountTab === "funds" && manualAccount?.initialized && manualAccount.account && (
            <div className="manual-account-tab-panel" role="tabpanel">
              <div className="manual-account-fund-grid">
                <span><b>{money(manualAccount.account.initial_capital_cny)}</b>初始资金</span>
                <span><b>{money(manualAccount.account.cash_balance_cny)}</b>可用现金</span>
                <span><b>{money(manualAccount.deposit_cny)}</b>累计充值</span>
                <span><b>{money(manualAccount.withdrawal_cny)}</b>累计取现</span>
              </div>
              <div className="manual-account-actions" aria-label="人工账户快捷操作">
                <button type="button" onClick={() => setManualDialog("DEPOSIT")}>充值</button>
                <button type="button" onClick={() => setManualDialog("WITHDRAWAL")}>取现</button>
                <button type="button" onClick={() => { setSelectedManualAction(undefined); setManualDialog("TRADE"); }}>人工交易</button>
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
              <div className="manual-performance-grid">
                <article><span>当前策略</span><strong>{activeManualStrategy?.strategy_name ?? "等待策略绑定"}</strong><em>{activeManualStrategy ? `${activeManualStrategy.version} · 持仓期间持续观察` : "—"}</em></article>
                <article><span>成交回报</span><strong>{manualAccount?.fill_count ?? 0}</strong><em>只统计人工录入真实成交</em></article>
                <article><span>闭合交易周期</span><strong>{manualAccount?.closed_episode_count ?? 0}</strong><em>单券卖清后闭合</em></article>
                <article><span>自动卖后复盘</span><strong>{manualAccount?.completed_review_count ?? 0}</strong><em>冻结参数同区间回放</em></article>
              </div>
              <p>{manualAccount?.performance_policy.conclusion ?? "绩效主口径为人工实操账户；充值与取现作为外部资金流剔除，不把入金误计为收益。"}</p>
              {!!manualAccount?.positions.length && (
                <div className="manual-live-performance-list">
                  {manualAccount.positions.map((position) => (
                    <article key={position.ts_code}>
                      <span>{position.name} · {position.ts_code}</span>
                      <strong className={tone(position.unrealized_return)}>{percent(position.unrealized_return)}</strong>
                      <em>
                        已观察{position.observed_trade_days}个交易日 · MFE {percent(position.maximum_favorable_excursion)} · MAE {percent(position.maximum_adverse_excursion)}
                      </em>
                    </article>
                  ))}
                </div>
              )}
            </div>
          )}

          {manualAccountTab === "reference" && (
            <div className="manual-account-tab-panel" role="tabpanel">
              <div className="manual-reference-grid">
                <span><b>{money(broker?.latest_observable_nav)}</b>参考净值</span>
                <span><b className={tone(risk?.latest_observable_return)}>{percent(risk?.latest_observable_return)}</b>最近日收益</span>
                <span><b>{exposure === null ? "—" : `${exposure.toFixed(1)}%`}</b>权益暴露</span>
                <span><b>{advancement?.account?.position_count ?? "—"}</b>情景持仓</span>
              </div>
              <p>旧研究参考账户只用于模型与标准化策略对照，不再作为首页绩效主口径，也不会产生自动交易。</p>
            </div>
          )}

          <p className="quant-evidence-boundary manual-account-boundary">
            人工实操记录 · 交易所与账务规则硬约束 · 研究风控仅预警 · 不自动交易
          </p>
          {manualDialog && (
            <div className="manual-account-modal-backdrop" role="presentation" onMouseDown={(event) => {
              if (event.target === event.currentTarget) {
                setManualDialog(null);
                setSelectedManualAction(undefined);
              }
            }}>
              <section className="manual-account-modal" role="dialog" aria-modal="true" aria-label={manualDialog === "TRADE" ? "人工交易" : manualDialog === "DEPOSIT" ? "充值" : "取现"}>
                <header>
                  <div>
                    <span>{manualDialog === "TRADE" ? "MANUAL BROKER FILL" : "ACCOUNT CASH FLOW"}</span>
                    <strong>{manualDialog === "TRADE" ? "人工交易与成交回报" : manualDialog === "DEPOSIT" ? "登记充值" : "登记取现"}</strong>
                  </div>
                  <button type="button" aria-label="关闭账户操作弹窗" onClick={() => { setManualDialog(null); setSelectedManualAction(undefined); }}>×</button>
                </header>
                {manualDialog === "TRADE" ? (
                  <ManualTradeWorkbench
                    expandedByDefault
                    initialSide={selectedManualAction?.action_code === "SELL_REVIEW" ? "SELL" : "BUY"}
                    initialTsCode={selectedManualAction?.ts_code ?? ""}
                    onUpdated={() => {
                      setAccountRefresh((value) => value + 1);
                      setSelectedManualAction(undefined);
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

        <article className="quant-regime-card">
          <header>
            <div>
              <span>MARKET REGIME · {mode === "intraday" ? "INTRADAY" : "CLOSE"}</span>
              <h3>市场温度</h3>
            </div>
            <em data-state={fallback ? "warning" : mode === "intraday" ? "ready" : undefined}>
              {fallback
                ? `收盘回退 · ${regime?.trade_date ?? "等待截面"}`
                : mode === "intraday"
                  ? `盘中 · ${regimeTimestamp ?? "等待快照"}`
                  : `收盘权威 · ${regimeTimestamp ?? "等待截面"}`}
            </em>
          </header>
          <div className="quant-temperature-gauge">
            <div style={{ "--gauge-value": `${gaugeValue * 3.6}deg` } as CSSProperties}>
              <strong>{regime?.temperature_score ? Number(regime.temperature_score).toFixed(1) : "—"}</strong>
              <span>/ 100</span>
            </div>
            <h4>{regime?.temperature_label ?? "计算中"}</h4>
            <p>{regime ? `${regime.advancers} 涨 · ${regime.decliners} 跌 · ${regime.flat} 平` : "等待权威市场截面"}</p>
          </div>
          <div className="quant-regime-facts">
            <div><span>{mode === "intraday" ? "当日累计成交额" : "全市场成交额"}</span><strong>{amount(regime?.total_amount)}</strong></div>
            <div><span>涨跌幅中位数</span><strong className={tone(regime?.median_pct_change)}>{regime ? `${Number(regime.median_pct_change) > 0 ? "+" : ""}${Number(regime.median_pct_change).toFixed(2)}%` : "—"}</strong></div>
            <div><span>评分覆盖</span><strong>{ratioPercent(regime?.score_coverage)}</strong></div>
          </div>
          <div className="quant-regime-components" aria-label="市场温度分项贡献">
            {regime?.components.map((component) => {
              const score = component.score === null ? 0 : Number(component.score);
              return (
                <article data-available={component.available} key={component.key}>
                  <div><span>{component.label}</span><strong>{component.available ? `${score.toFixed(1)}分` : "未纳入"}</strong></div>
                  <i><b style={{ width: `${Math.max(0, Math.min(100, score))}%` }} /></i>
                  <em>{component.evidence}</em>
                </article>
              );
            })}
            {!regime && <div className="quant-alert-empty">等待市场温度分项证据</div>}
          </div>
          <p className="quant-evidence-boundary">
            {fallback
              ? "盘中快照不可用 · 已明确回退收盘权威口径"
              : mode === "intraday"
                ? `通达信盘中实时参考 · 交易日 ${regime?.trade_date ?? "—"} · 只参与人工执行核验`
                : "收盘权威口径 · 用于研究、回测与正式报告"}
          </p>
        </article>

        <article className="quant-risk-card">
          <header>
            <div>
              <span>ACTION CENTER</span>
              <h3>人工行动中心</h3>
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
            <button className={actionCenterTab === "events" ? "active" : ""} onClick={() => setActionCenterTab("events")} role="tab" aria-selected={actionCenterTab === "events"} type="button">持仓事件</button>
            <button className={actionCenterTab === "risk" ? "active" : ""} onClick={() => setActionCenterTab("risk")} role="tab" aria-selected={actionCenterTab === "risk"} type="button">风险告警</button>
          </nav>
          {actionCenterTab === "manual" ? (
            <div className="quant-manual-action-list">
              {manualAccount?.action_items.map((item) => (
                <button
                  data-action={item.action_code === "BUY_REVIEW" ? "buy" : "sell"}
                  key={`${item.action_code}-${item.ts_code}`}
                  onClick={() => {
                    setSelectedManualAction(item);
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
