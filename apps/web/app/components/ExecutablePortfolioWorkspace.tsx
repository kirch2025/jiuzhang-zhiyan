"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";
import { BrokerExecutionPanel } from "./BrokerExecutionPanel";
import { ForwardAdvancementPanel } from "./ForwardAdvancementPanel";
import { ForwardContinuationPanel } from "./ForwardContinuationPanel";
import { ForwardStabilityPanel } from "./ForwardStabilityPanel";
import { VerifiedTimeSeriesChart, type VerifiedSeries } from "./QuantCharts";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { ResearchDecisionBar } from "./ResearchDecisionBar";
import { RiskMonitorPanel } from "./RiskMonitorPanel";
import {
  StrategyResearchHeader,
  type StrategyView,
} from "./StrategyResearchHeader";
import { StrategyAiDrawer } from "./StrategyAiDrawer";

const API_BASE = "/api/v1/models/executable-portfolio";
const BASELINE_API = "/api/v1/models/score-stability";
const TERMINAL_API = "/api/v1/models/terminal-positions";
const NAV_API = "/api/v1/models/portfolio-nav";

type Overview = {
  run_id: string | null;
  base_model_run_id: string | null;
  base_score_stability_run_id: string | null;
  tradeability_run_id: string | null;
  model_version: string | null;
  status: string | null;
  governance_status: string | null;
  stage: string | null;
  progress_percent: number;
  evaluation_start: string | null;
  evaluation_end: string | null;
  target_size: number | null;
  max_active_replacements: number | null;
  rebalance_interval_days: number | null;
  holding_horizon_days: number;
  round_trip_cost_bps: string | null;
  rebalance_row_count: number;
  constituent_row_count: number;
  order_audit_row_count: number;
  blocked_buy_row_count: number;
  blocked_sell_row_count: number;
  missing_snapshot_row_count: number;
  illegal_execution_row_count: number;
  unevaluable_rebalance_count: number;
  shadow_gate_passed: boolean | null;
  result_boundary: string;
};

type Metric = {
  fold_label: string;
  fold_start: string;
  fold_end: string;
  rebalance_count: number;
  evaluable_rebalance_count: number;
  average_selected_count: number;
  average_one_way_turnover: number;
  mean_gross_return: number | null;
  mean_net_return: number | null;
  cumulative_net_return: number | null;
  positive_net_return_ratio: number | null;
  worst_net_return: number | null;
  blocked_buy_count: number;
  blocked_sell_count: number;
};

type BaselineMetric = {
  variant: "raw_top100" | "smoothed_top100" | "smoothed_turnover_cap20";
  fold_label: string;
  rebalance_count: number;
  average_one_way_turnover: number;
  mean_net_return: number;
  cumulative_net_return: number;
  positive_net_return_ratio: number;
  worst_net_return: number;
};

type Rebalance = {
  signal_trade_date: string;
  execution_trade_date: string;
  selected_count: number;
  retained_count: number;
  requested_active_exit_count: number;
  forced_exit_count: number;
  executed_sell_count: number;
  blocked_sell_count: number;
  executed_buy_count: number;
  blocked_buy_count: number;
  missing_snapshot_count: number;
  missing_return_count: number;
  one_way_turnover: number;
  gross_return: number | null;
  friction_cost: number;
  net_return: number | null;
  evaluable: boolean;
};

type Constituent = {
  ts_code: string;
  name: string;
  smoothed_rank: number | null;
  selection_reason: string;
  acquired_trade_date: string;
  signal_eligible: boolean;
  can_buy_at_open: boolean;
  can_sell_at_open: boolean;
  restriction_reasons: string[];
  smoothed_score: number | null;
  forward_return_10: number | null;
};

type Order = {
  sequence_number: number;
  ts_code: string;
  name: string;
  side: "BUY" | "SELL";
  intent_reason: string;
  snapshot_found: boolean;
  direction_allowed: boolean;
  executed: boolean;
  restriction_reasons: string[];
};

type TerminalOverview = {
  run_id: string | null;
  model_version: string | null;
  status: string | null;
  governance_status: string | null;
  evaluation_start: string | null;
  evaluation_end: string | null;
  episode_count: number;
  retry_row_count: number;
  resolved_market_exit_count: number;
  delisted_unresolved_count: number;
  right_censored_count: number;
  data_incomplete_count: number;
  missing_snapshot_count: number;
  illegal_execution_count: number;
  readiness_passed: boolean | null;
  result_boundary: string;
};

type TerminalEpisode = {
  ts_code: string;
  name: string;
  acquired_trade_date: string;
  first_blocked_trade_date: string;
  first_blocked_reasons: string[];
  source_order_count: number;
  delist_date: string | null;
  retry_end_date: string;
  resolution_status:
    | "resolved_market_exit"
    | "delisted_unresolved"
    | "right_censored"
    | "data_incomplete";
  resolution_trade_date: string | null;
  resolution_reasons: string[];
  acquisition_hfq_open: string | null;
  resolution_hfq_open: string | null;
  last_observable_trade_date: string | null;
  last_observable_hfq_close: string | null;
  realized_return: string | null;
  zero_recovery_return: string | null;
  last_observable_mark_return: string | null;
};

type TerminalRetry = {
  retry_trade_date: string;
  sequence_number: number;
  snapshot_found: boolean;
  can_sell_at_open: boolean;
  t_plus_one_satisfied: boolean;
  direction_allowed: boolean;
  executed: boolean;
  restriction_reasons: string[];
  raw_open: string | null;
  adjustment_factor: string | null;
  hfq_open: string | null;
};

type NavOverview = {
  run_id: string | null;
  model_version: string | null;
  status: string | null;
  governance_status: string | null;
  evaluation_start: string | null;
  evaluation_end: string | null;
  initial_unit_nav: string | null;
  target_size: number | null;
  side_cost_bps: string | null;
  daily_row_count: number;
  position_row_count: number;
  trade_audit_row_count: number;
  executed_trade_count: number;
  blocked_order_count: number;
  expected_duplicate_skip_count: number;
  unexpected_skip_count: number;
  corporate_action_audit_count: number;
  stale_mark_day_count: number;
  terminal_unresolved_day_count: number;
  missing_execution_price_count: number;
  negative_cash_day_count: number;
  accounting_identity_break_count: number;
  governed_nav_complete: boolean | null;
  readiness_passed: boolean | null;
  first_trade_date: string | null;
  latest_trade_date: string | null;
  latest_observable_nav: string | null;
  latest_zero_recovery_stress_nav: string | null;
  latest_governed_nav: string | null;
  latest_valuation_status: string | null;
  result_boundary: string;
};

type NavDay = {
  trade_date: string;
  closing_cash: string;
  observable_position_value: string;
  stress_position_value: string;
  observable_nav: string;
  zero_recovery_stress_nav: string;
  governed_nav: string | null;
  observable_daily_return: string | null;
  stress_daily_return: string | null;
  position_count: number;
  observed_mark_count: number;
  stale_mark_count: number;
  terminal_unresolved_count: number;
  executed_trade_count: number;
  blocked_order_count: number;
  skipped_trade_count: number;
  corporate_action_event_count: number;
  valuation_status: "complete" | "stale_mark" | "terminal_unresolved";
};

type NavPosition = {
  ts_code: string;
  name: string;
  acquired_trade_date: string;
  economic_units: string;
  mark_status: "observed" | "stale_carried" | "terminal_unresolved";
  last_observed_trade_date: string;
  hfq_close_used: string;
  observable_market_value: string;
  stress_market_value: string;
  observable_weight: string | null;
};

type NavTrade = {
  ledger_sequence: number;
  source_type: "v13_order" | "v14_standing_exit";
  ts_code: string;
  name: string;
  side: "BUY" | "SELL";
  source_executed: boolean;
  ledger_status: string;
  gross_notional: string;
  transaction_cost: string;
  cash_delta: string;
  restriction_reasons: string[];
};

type NavCorporateAction = {
  trade_date: string;
  ts_code: string;
  name: string;
  acquired_trade_date: string;
  cash_div: string | null;
  cash_div_tax: string | null;
  stock_distribution_rate: string | null;
  accounting_treatment: "embedded_in_hfq_no_cash_posting";
};

function percent(value: number | null | undefined, signed = true) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const scaled = value * 100;
  return `${signed && scaled > 0 ? "+" : ""}${scaled.toFixed(2)}%`;
}

function compactId(value: string | null | undefined) {
  return value ? `${value.slice(0, 8)}…${value.slice(-4)}` : "—";
}

function unitValue(value: string | null | undefined, digits = 6) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : "—";
}

const selectionNames: Record<string, string> = {
  initial_buy: "初始买入",
  retained: "规则保留",
  active_replacement: "主动替换",
  forced_replacement: "强制退出后补位",
  active_exit_blocked: "主动退出受阻",
  forced_exit_blocked: "强制退出受阻",
};

const intentNames: Record<string, string> = {
  initial_entry: "初始建仓",
  active_replacement: "主动替换",
  forced_replacement: "强制补位",
  active_exit: "主动退出",
  forced_exit: "强制退出",
};

const terminalStatusNames: Record<TerminalEpisode["resolution_status"], string> = {
  resolved_market_exit: "首个可卖开盘退出",
  delisted_unresolved: "退市仍未解决",
  right_censored: "观察期末仍受阻",
  data_incomplete: "数据不完整",
};

export function ExecutablePortfolioWorkspace() {
  const [overview, setOverview] = useState<Overview>();
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [baseline, setBaseline] = useState<BaselineMetric[]>([]);
  const [rebalances, setRebalances] = useState<Rebalance[]>([]);
  const [constituents, setConstituents] = useState<Constituent[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [terminalOverview, setTerminalOverview] = useState<TerminalOverview>();
  const [terminalEpisodes, setTerminalEpisodes] = useState<TerminalEpisode[]>([]);
  const [terminalRetries, setTerminalRetries] = useState<TerminalRetry[]>([]);
  const [navOverview, setNavOverview] = useState<NavOverview>();
  const [navDays, setNavDays] = useState<NavDay[]>([]);
  const [navPositions, setNavPositions] = useState<NavPosition[]>([]);
  const [navTrades, setNavTrades] = useState<NavTrade[]>([]);
  const [navActions, setNavActions] = useState<NavCorporateAction[]>([]);
  const [selectedDate, setSelectedDate] = useState<string>();
  const [selectedTerminal, setSelectedTerminal] = useState<TerminalEpisode>();
  const [selectedNavDate, setSelectedNavDate] = useState<string>();
  const [activeView, setActiveView] = useState<StrategyView>("overview");
  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);
  const [message, setMessage] = useState("正在读取可执行组合审计");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const responses = await Promise.all([
        fetch(`${API_BASE}/overview`),
        fetch(`${API_BASE}/metrics`),
        fetch(`${API_BASE}/rebalances?limit=1000`),
        fetch(`${BASELINE_API}/metrics`),
        fetch(`${TERMINAL_API}/overview`),
        fetch(`${TERMINAL_API}/episodes`),
        fetch(`${NAV_API}/overview`),
        fetch(`${NAV_API}/daily?limit=2000`),
        fetch(`${NAV_API}/corporate-actions?limit=200`),
      ]);
      if (responses.some((response) => !response.ok)) throw new Error("API unavailable");
      const current = (await responses[0].json()) as Overview;
      setOverview(current);
      setMetrics((await responses[1].json()) as Metric[]);
      setRebalances(((await responses[2].json()) as { items: Rebalance[] }).items);
      setBaseline((await responses[3].json()) as BaselineMetric[]);
      setTerminalOverview((await responses[4].json()) as TerminalOverview);
      setTerminalEpisodes(
        ((await responses[5].json()) as { items: TerminalEpisode[] }).items,
      );
      setNavOverview((await responses[6].json()) as NavOverview);
      setNavDays(((await responses[7].json()) as { items: NavDay[] }).items);
      setNavActions(
        ((await responses[8].json()) as { items: NavCorporateAction[] }).items,
      );
      setMessage(
        current.status === "succeeded"
          ? "PostgreSQL 执行与拒单证据已加载"
          : current.status === "running"
            ? `计算中：${current.stage ?? "prepared"} · ${current.progress_percent}%`
            : "当前没有可展示的成功运行",
      );
    } catch {
      setMessage("可执行组合接口暂不可用");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const aggregate = metrics.find((item) => item.fold_label === "aggregate");
  const annual = metrics.filter((item) => item.fold_label !== "aggregate");
  const baselineAggregate = baseline.filter((item) => item.fold_label === "aggregate");
  const smoothedBaseline = baselineAggregate.find((item) => item.variant === "smoothed_top100");
  const cappedBaseline = baselineAggregate.find(
    (item) => item.variant === "smoothed_turnover_cap20",
  );
  const chronological = useMemo(
    () => [...rebalances].sort((a, b) => a.signal_trade_date.localeCompare(b.signal_trade_date)),
    [rebalances],
  );
  const recent = useMemo(() => [...chronological].reverse().slice(0, 24), [chronological]);
  const postInitial = chronological.slice(1);
  const maxTurnover = Math.max(0, ...postInitial.map((item) => item.one_way_turnover));
  const maxActive = Math.max(0, ...chronological.map((item) => item.requested_active_exit_count));
  const annualPositive = annual.filter(
    (item) => item.mean_net_return !== null && item.mean_net_return > 0,
  ).length;
  const relativeTurnover =
    aggregate && smoothedBaseline && smoothedBaseline.average_one_way_turnover > 0
      ? aggregate.average_one_way_turnover / smoothedBaseline.average_one_way_turnover
      : null;
  const recentNavDays = useMemo(() => [...navDays].reverse().slice(0, 24), [navDays]);
  const navSeries = useMemo<VerifiedSeries[]>(() => {
    if (!navOverview?.run_id || navDays.length === 0) return [];
    const lineage = navOverview.model_version ?? "jz-daily-portfolio-nav-v1.5.0";
    return [
      {
        name: "最后可观察净值",
        source: "PostgreSQL · portfolio_nav_daily",
        version: lineage,
        points: navDays.map((item) => ({
          timestamp: item.trade_date,
          value: Number(item.observable_nav),
        })),
      },
      {
        name: "零回收压力净值",
        source: "PostgreSQL · portfolio_nav_daily",
        version: lineage,
        points: navDays.map((item) => ({
          timestamp: item.trade_date,
          value: Number(item.zero_recovery_stress_nav),
        })),
      },
    ];
  }, [navDays, navOverview]);

  const gateRows = [
    {
      label: "订单日快照完整",
      value: `${overview?.missing_snapshot_row_count ?? 0} 条缺失`,
      pass: overview?.missing_snapshot_row_count === 0,
    },
    {
      label: "无方向非法成交",
      value: `${overview?.illegal_execution_row_count ?? 0} 条`,
      pass: overview?.illegal_execution_row_count === 0,
    },
    {
      label: "主动替换意图不超过 20 只",
      value: `${maxActive} 只`,
      pass: chronological.length > 0 && maxActive <= 20,
    },
    {
      label: "初始后实际单边换手不超过 20%",
      value: percent(maxTurnover, false),
      pass: postInitial.length > 0 && maxTurnover <= 0.2 + 1e-12,
    },
    {
      label: "所有调仓期均可评估",
      value: `${overview?.unevaluable_rebalance_count ?? 0} 期不可评估`,
      pass: overview?.unevaluable_rebalance_count === 0,
    },
    {
      label: "平均与累计净诊断均为正",
      value: `${percent(aggregate?.mean_net_return)} / ${percent(aggregate?.cumulative_net_return)}`,
      pass: Boolean(
        aggregate &&
          aggregate.mean_net_return !== null &&
          aggregate.cumulative_net_return !== null &&
          aggregate.mean_net_return > 0 &&
          aggregate.cumulative_net_return > 0,
      ),
    },
    {
      label: "正收益期占比高于 50%",
      value: percent(aggregate?.positive_net_return_ratio, false),
      pass: Boolean(
        aggregate?.positive_net_return_ratio !== null &&
          aggregate?.positive_net_return_ratio !== undefined &&
          aggregate.positive_net_return_ratio > 0.5,
      ),
    },
    {
      label: "至少 4 个年度窗口平均净收益为正",
      value: `${annualPositive} / ${annual.length}`,
      pass: annualPositive >= 4,
    },
  ];

  const openAudit = useCallback(async (tradeDate: string) => {
    setSelectedDate(tradeDate);
    const [constituentResponse, orderResponse] = await Promise.all([
      fetch(`${API_BASE}/rebalances/${tradeDate}/constituents`),
      fetch(`${API_BASE}/rebalances/${tradeDate}/orders`),
    ]);
    setConstituents(
      constituentResponse.ok
        ? ((await constituentResponse.json()) as { items: Constituent[] }).items
        : [],
    );
    setOrders(
      orderResponse.ok ? ((await orderResponse.json()) as { items: Order[] }).items : [],
    );
  }, []);

  const openTerminalAudit = useCallback(async (episode: TerminalEpisode) => {
    setSelectedTerminal(episode);
    const response = await fetch(
      `${TERMINAL_API}/episodes/${episode.ts_code}/${episode.acquired_trade_date}/retries`,
    );
    setTerminalRetries(
      response.ok
        ? ((await response.json()) as { items: TerminalRetry[] }).items
        : [],
    );
  }, []);

  const openNavAudit = useCallback(async (tradeDate: string) => {
    setSelectedNavDate(tradeDate);
    const [positionResponse, tradeResponse] = await Promise.all([
      fetch(`${NAV_API}/daily/${tradeDate}/positions`),
      fetch(`${NAV_API}/daily/${tradeDate}/trades`),
    ]);
    setNavPositions(
      positionResponse.ok
        ? ((await positionResponse.json()) as { items: NavPosition[] }).items
        : [],
    );
    setNavTrades(
      tradeResponse.ok
        ? ((await tradeResponse.json()) as { items: NavTrade[] }).items
        : [],
    );
  }, []);

  return (
    <AppShell active="策略实验室">
      <main className="content governance-workspace strategy-laboratory-workspace market-research-terminal institutional-workspace">
        <ResearchPageHeader
          showModelEvidence
          code="JZ EXECUTABLE PORTFOLIO · MODEL V1.3"
          title="策略实验室"
          description="将五日均分、20%主动替换预算与ST、停牌、上市阶段、涨跌停及T+1逐订单联结；卖不掉真实留仓，买不进按排名顺延。"
          status={message}
          detail={`${overview?.model_version ?? "等待模型运行"} · ${compactId(overview?.run_id)}`}
        />

        <StrategyResearchHeader
          activeView={activeView}
          onViewChange={setActiveView}
          v13Governance={overview?.governance_status}
          v13RunId={overview?.run_id}
          busy={busy}
          onRefresh={load}
          onOpenAi={() => setAiDrawerOpen(true)}
        />

        <ResearchDecisionBar
          ariaLabel="策略实验室决策摘要"
          code="STRATEGY DECISION PATH"
          title="冻结规则、验证执行、人工决策"
          description="工程、数据、研究和执行证据分层放行；收益未通过只影响策略评价，不阻断继续研究与回测。"
          steps={["冻结规则", "执行审计", "稳定观察", "人工决策"]}
          items={[
            {
              label: "当前工作区",
              value: ({ overview: "研究总览", execution: "执行与账本", forward: "前瞻推进", risk: "风险监控", stability: "稳定性", audit: "审计证据" } as const)[activeView],
              detail: overview?.model_version ?? "等待策略版本",
              tone: "accent",
            },
            {
              label: "研究截止",
              value: overview?.evaluation_end ?? "—",
              detail: overview?.evaluation_start ? `起始 ${overview.evaluation_start}` : "等待权威区间",
              tone: overview?.evaluation_end ? "ready" : "blocked",
            },
            {
              label: "硬门禁",
              value: `${gateRows.filter((row) => row.pass).length}/${gateRows.length}`,
              detail: "逐项保留原始判定",
              tone: gateRows.length > 0 && gateRows.every((row) => row.pass) ? "ready" : "watch",
            },
            {
              label: "历史研究结论",
              value: overview?.governance_status === "rejected" ? "V1.3候选未晋级" : overview?.governance_status === "shadow" ? "研究可观察" : "等待计算",
              detail: "冻结历史结论，不代表当前系统或前瞻研究不可用",
              tone: overview?.governance_status === "rejected" ? "watch" : "ready",
            },
            {
              label: "交易执行",
              value: "仅人工决策",
              detail: "自动买卖永久关闭",
              tone: "manual",
            },
          ]}
        />

        <StrategyAiDrawer
          open={aiDrawerOpen}
          scope={activeView}
          onClose={() => setAiDrawerOpen(false)}
        />

        {activeView === "overview" && (
          <div
            className="strategy-view"
            id="strategy-view-overview"
            role="tabpanel"
          >
        <div className="data-boundary-notice" role="status">
          <strong>
            治理结论：
            {overview?.governance_status === "shadow"
              ? "通过影子门禁"
              : overview?.governance_status === "rejected"
                ? "拒绝晋级"
                : "等待计算"}
          </strong>
          <span>
            {overview?.result_boundary ??
              "历史区间已经被观察；执行约束诊断不构成收益预测、交易建议或实盘成交。"}
          </span>
        </div>

        <section className="governance-metrics">
          <article><span>可评估调仓期</span><strong>{aggregate ? `${aggregate.evaluable_rebalance_count}/${aggregate.rebalance_count}` : "—"}</strong></article>
          <article><span>实际平均单边换手</span><strong>{percent(aggregate?.average_one_way_turnover, false)}</strong></article>
          <article><span>卖出受阻</span><strong>{overview?.blocked_sell_row_count?.toLocaleString("zh-CN") ?? "—"} 笔</strong></article>
          <article><span>缺快照 / 非法成交</span><strong>{overview?.missing_snapshot_row_count ?? "—"} / {overview?.illegal_execution_row_count ?? "—"}</strong></article>
          <article><span>订单审计记录</span><strong>{overview?.order_audit_row_count?.toLocaleString("zh-CN") ?? "—"}</strong></article>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>FROZEN LINEAGE</span><h2>预注册规则与三层血缘</h2></div>
              <div className="panel-meta">无参数搜索 · 无基础分数重训</div>
            </div>
            <div className="settings-summary-grid">
              <div><span>基础评分运行</span><strong>{compactId(overview?.base_model_run_id)}</strong></div>
              <div><span>V1.2 对照运行</span><strong>{compactId(overview?.base_score_stability_run_id)}</strong></div>
              <div><span>可交易性运行</span><strong>{compactId(overview?.tradeability_run_id)}</strong></div>
              <div><span>已观察区间</span><strong>{overview?.evaluation_start ?? "—"} 至 {overview?.evaluation_end ?? "—"}</strong></div>
              <div><span>目标与主动预算</span><strong>{overview?.target_size ?? 100} 只 · 最多 {overview?.max_active_replacements ?? 20} 只</strong></div>
              <div><span>调仓 / 持有 / 成本</span><strong>{overview?.rebalance_interval_days ?? 10} 日 / {overview?.holding_horizon_days ?? 10} 日 / {overview?.round_trip_cost_bps ?? "30"} bp</strong></div>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>PRE-REGISTERED GATE</span><h2>硬门槛逐项判定</h2></div>
              <div className="panel-meta">不因结果事后放宽</div>
            </div>
            <div className="settings-summary-grid">
              {gateRows.map((row) => (
                <div key={row.label}>
                  <span>{row.label}</span>
                  <strong>{row.pass ? "通过" : "未通过"} · {row.value}</strong>
                </div>
              ))}
            </div>
          </article>
        </section>
          </div>
        )}

        {activeView === "execution" && (
          <div
            className="strategy-view"
            id="strategy-view-execution"
            role="tabpanel"
          >
        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div>
              <span>TERMINAL POSITION RESOLUTION · MODEL V1.4</span>
              <h2>受阻卖出终端处置与逐日重试审计</h2>
            </div>
            <div className="panel-meta">
              {terminalOverview?.model_version ?? "等待运行"} · {compactId(terminalOverview?.run_id)}
            </div>
          </div>
          <div className="data-boundary-notice" role="status">
            <strong>
              {terminalOverview?.readiness_passed ? "处置证据就绪" : "处置证据未就绪"}
            </strong>
            <span>
              {terminalOverview?.result_boundary ??
                "未解决事件不生成实际收益；本阶段不调参、不升级 LightGBM，也不改变 V1.3 拒绝晋级结论。"}
            </span>
          </div>
          <div className="governance-metrics">
            <article><span>独立受阻事件</span><strong>{terminalOverview?.episode_count ?? "—"}</strong></article>
            <article><span>首个可卖开盘退出</span><strong>{terminalOverview?.resolved_market_exit_count ?? "—"}</strong></article>
            <article><span>退市仍未解决</span><strong>{terminalOverview?.delisted_unresolved_count ?? "—"}</strong></article>
            <article><span>逐日重试记录</span><strong>{terminalOverview?.retry_row_count ?? "—"}</strong></article>
            <article><span>缺快照 / 非法成交</span><strong>{terminalOverview?.missing_snapshot_count ?? "—"} / {terminalOverview?.illegal_execution_count ?? "—"}</strong></article>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead>
                <tr>
                  <th>代码 / 名称</th><th>取得日</th><th>首次受阻</th><th>来源拒单</th>
                  <th>处置状态</th><th>退出日</th><th>实际收益</th><th>零回收压力</th>
                  <th>最后可观察标记</th><th>审计</th>
                </tr>
              </thead>
              <tbody>
                {terminalEpisodes.map((item) => (
                  <tr key={`${item.ts_code}-${item.acquired_trade_date}`}>
                    <td>{item.ts_code}<br />{item.name}</td>
                    <td>{item.acquired_trade_date}</td>
                    <td>{item.first_blocked_trade_date}</td>
                    <td>{item.source_order_count}</td>
                    <td>{terminalStatusNames[item.resolution_status]}</td>
                    <td>{item.resolution_trade_date ?? "—"}</td>
                    <td>
                      {item.realized_return === null
                        ? "不生成实际收益"
                        : percent(Number(item.realized_return))}
                    </td>
                    <td>
                      {item.zero_recovery_return === null
                        ? "不适用"
                        : percent(Number(item.zero_recovery_return))}
                    </td>
                    <td>
                      {item.last_observable_trade_date ?? "—"} ·{" "}
                      {item.last_observable_mark_return === null
                        ? "—"
                        : percent(Number(item.last_observable_mark_return))}
                    </td>
                    <td>
                      <button type="button" onClick={() => void openTerminalAudit(item)}>
                        逐日重试
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="panel-meta">
            已恢复事件的最后可观察标记截止实际退出日；零回收仅为退市未解决压力情景，不得冒充实际成交收益。
          </div>
        </section>

        {selectedTerminal && (
          <section className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>DAILY STANDING SELL AUDIT</span>
                <h2>{selectedTerminal.ts_code} · {selectedTerminal.name} 逐日常驻卖单</h2>
              </div>
              <div className="panel-meta">
                {terminalRetries.length} 条 · 取得日 {selectedTerminal.acquired_trade_date}
              </div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>序号</th><th>重试日</th><th>快照</th><th>T+1</th><th>可卖开盘</th>
                    <th>方向允许</th><th>执行</th><th>后复权开盘</th><th>限制原因</th>
                  </tr>
                </thead>
                <tbody>
                  {terminalRetries.map((item) => (
                    <tr key={`${item.retry_trade_date}-${item.sequence_number}`}>
                      <td>{item.sequence_number}</td>
                      <td>{item.retry_trade_date}</td>
                      <td>{item.snapshot_found ? "完整" : "缺失"}</td>
                      <td>{item.t_plus_one_satisfied ? "满足" : "不满足"}</td>
                      <td>{item.can_sell_at_open ? "可卖" : "不可卖"}</td>
                      <td>{item.direction_allowed ? "允许" : "拒绝"}</td>
                      <td>{item.executed ? "已执行" : "未执行"}</td>
                      <td>{item.hfq_open ?? "—"}</td>
                      <td>{item.restriction_reasons.join(" / ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div>
              <span>DAILY PORTFOLIO NAV LEDGER · MODEL V1.5</span>
              <h2>逐日持仓、现金、成交与双情景净值总账</h2>
            </div>
            <div className="panel-meta">
              {navOverview?.model_version ?? "等待运行"} · {compactId(navOverview?.run_id)}
            </div>
          </div>
          <div className="data-boundary-notice" role="status">
            <strong>
              {navOverview?.governance_status === "scenario_ready"
                ? "情景账本证据就绪"
                : "账本证据未就绪"}
            </strong>
            <span>
              {navOverview?.result_boundary ??
                "终端回收未知期间不生成正式治理净值；不调参、不升级 LightGBM。"}
            </span>
          </div>
          <div className="governance-metrics">
            <article><span>逐日总账</span><strong>{navOverview?.daily_row_count?.toLocaleString("zh-CN") ?? "—"}</strong></article>
            <article><span>持仓日记录</span><strong>{navOverview?.position_row_count?.toLocaleString("zh-CN") ?? "—"}</strong></article>
            <article><span>订单与重试审计</span><strong>{navOverview?.trade_audit_row_count?.toLocaleString("zh-CN") ?? "—"}</strong></article>
            <article><span>公司行动审计</span><strong>{navOverview?.corporate_action_audit_count?.toLocaleString("zh-CN") ?? "—"}</strong></article>
            <article><span>恒等式破坏 / 负现金</span><strong>{navOverview?.accounting_identity_break_count ?? "—"} / {navOverview?.negative_cash_day_count ?? "—"}</strong></article>
          </div>

          <div className="governance-grid">
            <article className="terminal-panel security-chart-panel">
              <div className="module-panel-header">
                <div><span>VERIFIED NAV SERIES</span><h2>最后可观察与零回收压力路径</h2></div>
                <div className="panel-meta">
                  {navOverview?.first_trade_date ?? "—"} 至 {navOverview?.latest_trade_date ?? "—"}
                </div>
              </div>
              <VerifiedTimeSeriesChart
                series={navSeries}
                emptyTitle="暂无已验收逐日净值"
                emptyDescription="只有通过现金非负、逐笔血缘和每日会计恒等式校验的PostgreSQL总账才会生成曲线。"
              />
              <div className="series-lineage">
                <span>来源 portfolio_nav_daily</span>
                <span>初始单位净值 {navOverview?.initial_unit_nav ?? "—"}</span>
                <span>单侧成本 {navOverview?.side_cost_bps ?? "—"} bp</span>
                <span>经济单位 · 非券商整手</span>
              </div>
            </article>

            <article className="terminal-panel governance-batches">
              <div className="module-panel-header">
                <div><span>ACCOUNTING GATE</span><h2>路径账本完整性</h2></div>
                <div className="panel-meta">双情景并列 · 禁止挑选有利结果</div>
              </div>
              <div className="settings-summary-grid">
                <div><span>最新最后可观察净值</span><strong>{unitValue(navOverview?.latest_observable_nav)}</strong></div>
                <div><span>最新零回收压力净值</span><strong>{unitValue(navOverview?.latest_zero_recovery_stress_nav)}</strong></div>
                <div><span>最新正式治理净值</span><strong>{unitValue(navOverview?.latest_governed_nav)}</strong></div>
                <div><span>终端未知估值日</span><strong>{navOverview?.terminal_unresolved_day_count ?? "—"} 日</strong></div>
                <div><span>临时陈旧标记日</span><strong>{navOverview?.stale_mark_day_count ?? "—"} 日</strong></div>
                <div><span>意外路径跳过</span><strong>{navOverview?.unexpected_skip_count ?? "—"} 条</strong></div>
                <div><span>缺执行价格</span><strong>{navOverview?.missing_execution_price_count ?? "—"} 条</strong></div>
                <div><span>正式净值完整</span><strong>{navOverview?.governed_nav_complete ? "是" : "否，存在未知回收"}</strong></div>
              </div>
            </article>
          </div>

          <div className="module-panel-header">
            <div><span>DAILY LEDGER</span><h2>最近交易日会计快照</h2></div>
            <div className="panel-meta">{navDays.length} 个交易日来自PostgreSQL</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead>
                <tr>
                  <th>交易日</th><th>持仓</th><th>现金</th><th>最后可观察净值</th>
                  <th>零回收压力净值</th><th>正式净值</th><th>陈旧/终端</th>
                  <th>成交/受阻/跳过</th><th>状态</th><th>审计</th>
                </tr>
              </thead>
              <tbody>
                {recentNavDays.map((item) => (
                  <tr key={item.trade_date}>
                    <td>{item.trade_date}</td>
                    <td>{item.position_count}</td>
                    <td>{unitValue(item.closing_cash)}</td>
                    <td>{unitValue(item.observable_nav)}</td>
                    <td>{unitValue(item.zero_recovery_stress_nav)}</td>
                    <td>{unitValue(item.governed_nav)}</td>
                    <td>{item.stale_mark_count}/{item.terminal_unresolved_count}</td>
                    <td>{item.executed_trade_count}/{item.blocked_order_count}/{item.skipped_trade_count}</td>
                    <td>
                      {item.valuation_status === "complete"
                        ? "完整"
                        : item.valuation_status === "stale_mark"
                          ? "最近价标记"
                          : "终端回收未知"}
                    </td>
                    <td><button type="button" onClick={() => void openNavAudit(item.trade_date)}>持仓/订单</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {selectedNavDate && (
          <section className="governance-grid">
            <article className="terminal-panel governance-batches">
              <div className="module-panel-header">
                <div><span>DAILY POSITIONS</span><h2>{selectedNavDate} 日末实际持仓批次</h2></div>
                <div className="panel-meta">{navPositions.length} 个经济单位持仓</div>
              </div>
              <div className="real-table-wrap">
                <table className="real-data-table">
                  <thead><tr><th>代码/名称</th><th>取得日</th><th>标记状态</th><th>最后观察日</th><th>观察市值</th><th>压力市值</th><th>权重</th></tr></thead>
                  <tbody>
                    {navPositions.map((item) => (
                      <tr key={item.ts_code}>
                        <td>{item.ts_code}<br />{item.name}</td>
                        <td>{item.acquired_trade_date}</td>
                        <td>{item.mark_status}</td>
                        <td>{item.last_observed_trade_date}</td>
                        <td>{unitValue(item.observable_market_value)}</td>
                        <td>{unitValue(item.stress_market_value)}</td>
                        <td>{item.observable_weight === null ? "—" : percent(Number(item.observable_weight), false)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>

            <article className="terminal-panel governance-batches">
              <div className="module-panel-header">
                <div><span>DAILY TRADE AUDIT</span><h2>{selectedNavDate} 订单与现金变化</h2></div>
                <div className="panel-meta">{navTrades.length} 条源订单/重试</div>
              </div>
              <div className="real-table-wrap">
                <table className="real-data-table">
                  <thead><tr><th>序号</th><th>来源</th><th>代码/名称</th><th>方向</th><th>账本状态</th><th>名义金额</th><th>成本</th><th>现金变化</th><th>限制</th></tr></thead>
                  <tbody>
                    {navTrades.map((item) => (
                      <tr key={item.ledger_sequence}>
                        <td>{item.ledger_sequence}</td>
                        <td>{item.source_type === "v13_order" ? "V1.3" : "V1.4常驻卖单"}</td>
                        <td>{item.ts_code}<br />{item.name}</td>
                        <td>{item.side}</td>
                        <td>{item.ledger_status}</td>
                        <td>{unitValue(item.gross_notional)}</td>
                        <td>{unitValue(item.transaction_cost, 8)}</td>
                        <td>{unitValue(item.cash_delta)}</td>
                        <td>{item.restriction_reasons.join(" / ") || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          </section>
        )}

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>CORPORATE ACTION AUDIT</span><h2>持仓期间公司行动与防重复入账</h2></div>
            <div className="panel-meta">后复权已内嵌 · 现金过账固定为0</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>除权日</th><th>代码/名称</th><th>取得日</th><th>税前现金</th><th>税后现金</th><th>送转率</th><th>会计处理</th></tr></thead>
              <tbody>
                {navActions.slice(0, 40).map((item, index) => (
                  <tr key={`${item.trade_date}-${item.ts_code}-${index}`}>
                    <td>{item.trade_date}</td>
                    <td>{item.ts_code}<br />{item.name}</td>
                    <td>{item.acquired_trade_date}</td>
                    <td>{item.cash_div ?? "—"}</td>
                    <td>{item.cash_div_tax ?? "—"}</td>
                    <td>{item.stock_distribution_rate ?? "—"}</td>
                    <td>已内嵌后复权，不重复增加现金</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <BrokerExecutionPanel />
          </div>
        )}

        {activeView === "forward" && (
          <div
            className="strategy-view"
            id="strategy-view-forward"
            role="tabpanel"
          >
        <ForwardAdvancementPanel />

        <ForwardContinuationPanel />
          </div>
        )}

        {activeView === "risk" && (
          <div
            className="strategy-view"
            id="strategy-view-risk"
            role="tabpanel"
          >
        <RiskMonitorPanel />
          </div>
        )}

        {activeView === "stability" && (
          <div
            className="strategy-view"
            id="strategy-view-stability"
            role="tabpanel"
          >
        <ForwardStabilityPanel />
          </div>
        )}

        {activeView === "audit" && (
          <div
            className="strategy-view"
            id="strategy-view-audit"
            role="tabpanel"
          >
        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>CONTROLLED COMPARISON</span><h2>冻结对照与可执行结果</h2></div>
            <div className="panel-meta">同一基础评分 · 同一 10 日标签 · 同一 30bp 压力</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>方案</th><th>有效期</th><th>平均换手</th><th>平均净诊断</th><th>累计净诊断</th><th>正收益期</th><th>最差一期</th></tr></thead>
              <tbody>
                {cappedBaseline && (
                  <tr><td>V1.2 五日均分 + 20% 替换</td><td>{cappedBaseline.rebalance_count}</td><td>{percent(cappedBaseline.average_one_way_turnover, false)}</td><td>{percent(cappedBaseline.mean_net_return)}</td><td>{percent(cappedBaseline.cumulative_net_return)}</td><td>{percent(cappedBaseline.positive_net_return_ratio, false)}</td><td>{percent(cappedBaseline.worst_net_return)}</td></tr>
                )}
                {aggregate && (
                  <tr><td>V1.3 历史时点可执行组合</td><td>{aggregate.evaluable_rebalance_count}/{aggregate.rebalance_count}</td><td>{percent(aggregate.average_one_way_turnover, false)}</td><td>{percent(aggregate.mean_net_return)}</td><td>{percent(aggregate.cumulative_net_return)}</td><td>{percent(aggregate.positive_net_return_ratio, false)}</td><td>{percent(aggregate.worst_net_return)}</td></tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="panel-meta">
            V1.3 换手 / 五日均分 Top100 对照：{percent(relativeTurnover, false)}
          </div>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>ANNUAL DIAGNOSTICS</span><h2>年度可评估性与净诊断</h2></div>
              <div className="panel-meta">不可评估期不被静默剔除</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead><tr><th>年度</th><th>有效期</th><th>平均换手</th><th>平均净诊断</th><th>正收益期</th><th>卖出受阻</th></tr></thead>
                <tbody>
                  {annual.map((item) => (
                    <tr key={item.fold_label}>
                      <td>{item.fold_label.replace("wf_", "")}</td>
                      <td>{item.evaluable_rebalance_count}/{item.rebalance_count}</td>
                      <td>{percent(item.average_one_way_turnover, false)}</td>
                      <td>{percent(item.mean_net_return)}</td>
                      <td>{percent(item.positive_net_return_ratio, false)}</td>
                      <td>{item.blocked_sell_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>EXECUTION AUDIT</span><h2>执行质量总账</h2></div>
              <div className="panel-meta">缺数不等于可成交</div>
            </div>
            <div className="settings-summary-grid">
              <div><span>最大非初始换手</span><strong>{percent(maxTurnover, false)}</strong></div>
              <div><span>最大主动退出意图</span><strong>{maxActive} 只</strong></div>
              <div><span>买入受阻</span><strong>{overview?.blocked_buy_row_count ?? "—"} 笔</strong></div>
              <div><span>卖出受阻</span><strong>{overview?.blocked_sell_row_count ?? "—"} 笔</strong></div>
              <div><span>不可评估调仓</span><strong>{overview?.unevaluable_rebalance_count ?? "—"} 期</strong></div>
              <div><span>最终处置</span><strong>{overview?.shadow_gate_passed ? "保留影子观察" : "保留证据，拒绝晋级"}</strong></div>
            </div>
          </article>
        </section>

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>REBALANCE LEDGER</span><h2>最近调仓与阻塞记录</h2></div>
            <div className="panel-meta">{chronological.length} 期完整审计</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>信号日</th><th>执行日</th><th>保留</th><th>强制退出</th><th>卖出/受阻</th><th>买入/受阻</th><th>换手</th><th>缺标签</th><th>净诊断</th><th>审计</th></tr></thead>
              <tbody>
                {recent.map((item) => (
                  <tr key={item.signal_trade_date}>
                    <td>{item.signal_trade_date}</td><td>{item.execution_trade_date}</td>
                    <td>{item.retained_count}</td><td>{item.forced_exit_count}</td>
                    <td>{item.executed_sell_count}/{item.blocked_sell_count}</td>
                    <td>{item.executed_buy_count}/{item.blocked_buy_count}</td>
                    <td>{percent(item.one_way_turnover, false)}</td><td>{item.missing_return_count}</td>
                    <td>{item.evaluable ? percent(item.net_return) : "不可评估"}</td>
                    <td><button type="button" onClick={() => void openAudit(item.signal_trade_date)}>订单/持仓</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {selectedDate && (
          <>
            <section className="terminal-panel governance-batches">
              <div className="module-panel-header">
                <div><span>ORDER AUDIT</span><h2>{selectedDate} 逐订单方向审计</h2></div>
                <div className="panel-meta">{orders.length} 条意图与拒单</div>
              </div>
              <div className="real-table-wrap">
                <table className="real-data-table">
                  <thead><tr><th>序号</th><th>代码</th><th>名称</th><th>方向</th><th>意图</th><th>快照</th><th>方向允许</th><th>执行</th><th>限制原因</th></tr></thead>
                  <tbody>
                    {orders.map((item) => (
                      <tr key={`${item.sequence_number}-${item.ts_code}-${item.side}`}>
                        <td>{item.sequence_number}</td><td>{item.ts_code}</td><td>{item.name}</td><td>{item.side}</td>
                        <td>{intentNames[item.intent_reason] ?? item.intent_reason}</td>
                        <td>{item.snapshot_found ? "完整" : "缺失"}</td>
                        <td>{item.direction_allowed ? "允许" : "拒绝"}</td>
                        <td>{item.executed ? "已执行" : "未执行"}</td>
                        <td>{item.restriction_reasons.join(" / ") || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="terminal-panel governance-batches">
              <div className="module-panel-header">
                <div><span>POSITION LINEAGE</span><h2>{selectedDate} 执行后实际持仓</h2></div>
                <div className="panel-meta">{constituents.length} 只持仓证据</div>
              </div>
              <div className="real-table-wrap">
                <table className="real-data-table">
                  <thead><tr><th>代码</th><th>名称</th><th>排名</th><th>持仓原因</th><th>取得日</th><th>信号资格</th><th>买/卖</th><th>五日均分</th><th>10日标签</th></tr></thead>
                  <tbody>
                    {constituents.map((item) => (
                      <tr key={item.ts_code}>
                        <td>{item.ts_code}</td><td>{item.name}</td><td>{item.smoothed_rank ?? "—"}</td>
                        <td>{selectionNames[item.selection_reason] ?? item.selection_reason}</td><td>{item.acquired_trade_date}</td>
                        <td>{item.signal_eligible ? "合格" : "不合格/受阻留仓"}</td>
                        <td>{item.can_buy_at_open ? "可买" : "禁买"} / {item.can_sell_at_open ? "可卖" : "禁卖"}</td>
                        <td>{item.smoothed_score?.toFixed(6) ?? "—"}</td><td>{percent(item.forward_return_10)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}
          </div>
        )}
      </main>
    </AppShell>
  );
}
