"use client";

import { LineChart, RadarChart } from "echarts/charts";
import { GridComponent, RadarComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";
import { AppShell } from "./AppShell";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { ResearchDecisionBar } from "./ResearchDecisionBar";

echarts.use([LineChart, RadarChart, GridComponent, RadarComponent, TooltipComponent, CanvasRenderer]);

const API = "/api/v1/models/risk-monitor";
const ADVANCEMENT_API = "/api/v1/models/forward-advancement/overview";
const MANUAL_ACCOUNT_API = "/api/v1/trading/manual-account/overview";

type Overview = {
  run_id: string | null;
  base_broker_run_id: string | null;
  model_version: string | null;
  governance_status: string | null;
  status: string | null;
  evaluation_start: string | null;
  evaluation_end: string | null;
  forward_boundary_date: string | null;
  latest_trade_date: string | null;
  latest_available_date: string | null;
  daily_row_count: number;
  historical_baseline_day_count: number;
  forward_observation_day_count: number;
  forward_lineage_gap_day_count: number;
  attribution_identity_break_count: number;
  point_in_time_violation_count: number;
  factor_coverage_pass_day_count: number;
  industry_attribution_enabled: boolean;
  official_benchmark_enabled: boolean;
  readiness_passed: boolean | null;
  latest_observable_nav: string | null;
  latest_volatility_20_annualized: string | null;
  latest_volatility_60_annualized: string | null;
  latest_tracking_error_60_annualized: string | null;
  latest_beta_60: string | null;
  latest_drawdown: string | null;
  latest_cash_weight: string | null;
  latest_maximum_security_weight: string | null;
  latest_top10_weight: string | null;
  latest_factor_coverage_weight: string | null;
  latest_alert_count: number;
  completed_at: string | null;
  result_boundary: string;
};

type Daily = {
  trade_date: string;
  available_date: string;
  observation_regime: "historical_baseline" | "forward_observation";
  observable_nav: string;
  universe_equal_weight_return: string | null;
  volatility_20_annualized: string | null;
  volatility_60_annualized: string | null;
  tracking_error_60_annualized: string | null;
  beta_60: string | null;
  drawdown: string;
  cash_weight: string;
  maximum_security_weight: string;
  top10_weight: string;
  concentration_hhi: string;
  factor_coverage_weight: string;
  momentum_20_exposure: string | null;
  reversal_5_exposure: string | null;
  volatility_20_exposure: string | null;
  liquidity_20_exposure: string | null;
  size_log_mv_exposure: string | null;
  alert_count: number;
};

type Alert = {
  trade_date: string;
  alert_code: string;
  severity: "warning" | "critical";
  metric_name: string;
  actual_value: string;
  threshold_description: string;
  observation_regime: "historical_baseline" | "forward_observation";
};

type RunState = {
  id: string;
  base_broker_run_id: string;
  model_version: string;
  governance_status: string;
  evaluation_start: string;
  evaluation_end: string;
  forward_boundary_date: string;
  readiness_passed: boolean | null;
  configuration: Record<string, unknown>;
  completed_at: string | null;
};

type AdvancementOverview = {
  status: string;
  governance_status: string;
  actual_ready_end: string | null;
  order_generation_enabled: boolean;
  account_advancement_enabled: boolean;
  readiness_passed: boolean;
  shadow: {
    status: string;
    governance_status: string;
    signal_count: number;
    order_row_count: number;
    executed_buy_count: number;
    executed_sell_count: number;
    readiness_passed: boolean | null;
  } | null;
  account: {
    status: string;
    governance_status: string;
    evaluation_end: string;
    executed_order_count: number;
    position_count: number | null;
    readiness_passed: boolean | null;
  } | null;
};

type ManualAccountOverview = {
  initialized: boolean;
  account: {
    account_name: string;
    lifecycle_status: string;
    start_trade_date: string;
    automatic_order_allowed: false;
  } | null;
  fill_count: number;
  position_count: number;
};

type MetricKey = "volatility" | "drawdown" | "beta" | "tracking" | "concentration";
type ExposureKey = "momentum" | "reversal" | "volatility" | "liquidity" | "size";
type ScenarioKey = "covid_2020" | "crash_2015" | "rate_up";
type Horizon = "60" | "252" | "all";

async function loadOptionalEvidence<T>(url: string): Promise<T | undefined> {
  try {
    const response = await authFetch(url);
    return response.ok ? await response.json() as T : undefined;
  } catch {
    return undefined;
  }
}

const metricLabels: Record<MetricKey, string> = {
  volatility: "年化波动",
  drawdown: "当前回撤",
  beta: "市场Beta",
  tracking: "跟踪误差",
  concentration: "集中度",
};

const exposureDefinitions: Array<[ExposureKey, string, keyof Daily]> = [
  ["momentum", "20日动量", "momentum_20_exposure"],
  ["reversal", "5日反转", "reversal_5_exposure"],
  ["volatility", "20日波动", "volatility_20_exposure"],
  ["liquidity", "20日流动性", "liquidity_20_exposure"],
  ["size", "对数市值", "size_log_mv_exposure"],
];

const alertNames: Record<string, string> = {
  terminal_unresolved: "终端回收未知",
  factor_coverage_low: "因子覆盖不足",
  drawdown_20pct: "回撤超过20%",
  volatility_20_high: "20日波动率过高",
  tracking_error_60_high: "60日跟踪误差过高",
  beta_60_outside_band: "60日Beta偏离",
  maximum_security_weight_high: "单一证券集中",
  top10_weight_high: "前十大集中",
  cash_weight_high: "现金权重过高",
  momentum_20_exposure_high: "动量暴露偏离",
  reversal_5_exposure_high: "反转暴露偏离",
  volatility_20_exposure_high: "波动暴露偏离",
  liquidity_20_exposure_high: "流动性暴露偏离",
  size_log_mv_exposure_high: "市值暴露偏离",
};

function percentage(value: string | null | undefined, digits = 2) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${(parsed * 100).toFixed(digits)}%` : "—";
}

function decimal(value: string | null | undefined, digits = 3) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : "—";
}

function compactNav(value: string | null | undefined) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return parsed >= 100_000_000
    ? `${(parsed / 100_000_000).toFixed(2)}亿`
    : `${(parsed / 10_000).toFixed(1)}万`;
}

function chartPalette() {
  const root = getComputedStyle(document.documentElement);
  return {
    text: root.getPropertyValue("--muted").trim() || "#8195ad",
    border: root.getPropertyValue("--border").trim() || "rgba(111,146,184,.16)",
  };
}

function PortfolioBenchmarkChart({ days }: { days: Daily[] }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current || days.length < 2) return;
    const firstNav = Number(days[0].observable_nav);
    if (!Number.isFinite(firstNav) || firstNav === 0) return;
    let benchmark = 100;
    const benchmarkPoints = days.map((day, index) => {
      if (index > 0 && day.universe_equal_weight_return !== null) {
        benchmark *= 1 + Number(day.universe_equal_weight_return);
      }
      return Number.isFinite(benchmark) ? benchmark : null;
    });
    const chart = echarts.init(container.current);
    const colors = chartPalette();
    const option: EChartsCoreOption = {
      animation: false,
      grid: { left: 42, right: 16, top: 18, bottom: 28 },
      tooltip: { trigger: "axis", confine: true },
      xAxis: {
        type: "category",
        data: days.map((day) => day.trade_date.slice(5)),
        boundaryGap: false,
        axisLabel: { color: colors.text, fontSize: 9, interval: Math.max(0, Math.floor(days.length / 6)) },
        axisLine: { lineStyle: { color: colors.border } },
        axisTick: { show: false },
      },
      yAxis: {
        type: "value",
        scale: true,
        axisLabel: { color: colors.text, fontSize: 9 },
        splitLine: { lineStyle: { color: colors.border, type: "dashed" } },
      },
      series: [
        {
          name: "参考组合",
          type: "line",
          data: days.map((day) => (Number(day.observable_nav) / firstNav) * 100),
          showSymbol: false,
          lineStyle: { color: "#35decf", width: 2 },
          areaStyle: { color: "rgba(53,222,207,.08)" },
        },
        {
          name: "内部等权代理",
          type: "line",
          data: benchmarkPoints,
          showSymbol: false,
          lineStyle: { color: "#4b91ff", width: 1.4 },
        },
      ],
    };
    chart.setOption(option, true);
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [days]);

  return <div className="portfolio-nav-chart" ref={container} role="img" aria-label="组合与内部等权代理归一化走势" />;
}

function RiskRadar({ latest, configuration }: { latest: Daily; configuration: Record<string, unknown> }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current) return;
    const values = [
      [latest.volatility_20_annualized, configuration.volatility_20_threshold],
      [latest.maximum_security_weight, configuration.maximum_security_weight_threshold],
      [latest.top10_weight, configuration.top10_weight_threshold],
      [latest.cash_weight, configuration.cash_weight_threshold],
      [
        String(Math.max(...exposureDefinitions.map(([, , field]) => Math.abs(Number(latest[field] ?? 0))))),
        configuration.absolute_factor_exposure_threshold,
      ],
    ].map(([actual, threshold]) => {
      const normalized = (Math.abs(Number(actual)) / Math.abs(Number(threshold))) * 100;
      return Number.isFinite(normalized) ? Math.min(150, normalized) : 0;
    });
    const chart = echarts.init(container.current);
    const colors = chartPalette();
    chart.setOption({
      animation: false,
      tooltip: { trigger: "item", confine: true, formatter: "{b}<br/>风险阈值占用：{c}" },
      radar: {
        radius: "66%",
        splitNumber: 3,
        indicator: ["波动", "单券", "前十", "现金", "风格"].map((name) => ({ name, max: 150 })),
        axisName: { color: colors.text, fontSize: 10 },
        splitLine: { lineStyle: { color: colors.border } },
        splitArea: { areaStyle: { color: ["rgba(53,222,207,.018)", "rgba(75,145,255,.025)"] } },
        axisLine: { lineStyle: { color: colors.border } },
      },
      series: [{
        name: "风险阈值占用",
        type: "radar",
        data: [{ name: "当前组合", value: values }],
        lineStyle: { color: "#35decf", width: 2 },
        itemStyle: { color: "#35decf" },
        areaStyle: { color: "rgba(53,222,207,.18)" },
      }],
    }, true);
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [configuration, latest]);

  return <div className="portfolio-risk-radar" ref={container} role="img" aria-label="风险阈值占用雷达图" />;
}

export function PortfolioRiskWorkspace() {
  const [overview, setOverview] = useState<Overview>();
  const [run, setRun] = useState<RunState>();
  const [advancement, setAdvancement] = useState<AdvancementOverview>();
  const [manualAccount, setManualAccount] = useState<ManualAccountOverview>();
  const [days, setDays] = useState<Daily[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [message, setMessage] = useState("正在装载组合风险证据");
  const [busy, setBusy] = useState(false);
  const [horizon, setHorizon] = useState<Horizon>("252");
  const [metrics, setMetrics] = useState<MetricKey[]>(["volatility", "drawdown", "beta", "tracking", "concentration"]);
  const [exposures, setExposures] = useState<ExposureKey[]>(["momentum", "reversal", "volatility", "liquidity", "size"]);
  const [scenario, setScenario] = useState<ScenarioKey>("covid_2020");
  const [showLineage, setShowLineage] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const [overviewResponse, currentAdvancement, currentManualAccount] = await Promise.all([
        authFetch(`${API}/overview`),
        loadOptionalEvidence<AdvancementOverview>(ADVANCEMENT_API),
        loadOptionalEvidence<ManualAccountOverview>(MANUAL_ACCOUNT_API),
      ]);
      if (!overviewResponse.ok) throw new Error("组合风险总览不可用");
      const current = (await overviewResponse.json()) as Overview;
      setOverview(current);
      setAdvancement(currentAdvancement);
      setManualAccount(currentManualAccount);
      if (!current.run_id) {
        setRun(undefined);
        setDays([]);
        setAlerts([]);
        setMessage("暂无通过治理门禁的组合风险快照");
        return;
      }
      const [dailyResponse, alertsResponse, runResponse] = await Promise.all([
        authFetch(`${API}/daily?limit=2000`),
        authFetch(`${API}/alerts?limit=100`),
        authFetch(`${API}/runs/${current.run_id}`),
      ]);
      if (![dailyResponse, alertsResponse, runResponse].every((response) => response.ok)) {
        throw new Error("组合风险证据链不完整");
      }
      setDays(((await dailyResponse.json()) as { items: Daily[] }).items);
      setAlerts(((await alertsResponse.json()) as { items: Alert[] }).items);
      setRun((await runResponse.json()) as RunState);
      setMessage(current.governance_status === "forward_monitoring" ? "固定管线前瞻监控中" : "历史风险基线已验收");
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "组合风险证据暂不可用");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    // External requests establish the authoritative portfolio and calculation lineage.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const latest = days.at(-1);
  const visibleDays = useMemo(() => {
    if (horizon === "all") return days;
    return days.slice(-Number(horizon));
  }, [days, horizon]);
  const latestAlerts = useMemo(
    () => alerts.filter((alert) => alert.trade_date === overview?.latest_trade_date),
    [alerts, overview?.latest_trade_date],
  );
  const scenarioEvidence = useMemo(() => {
    if (scenario !== "covid_2020") return null;
    const window = days.filter((day) => day.trade_date >= "2020-02-04" && day.trade_date <= "2020-03-31");
    if (window.length < 2) return null;
    const first = Number(window[0].observable_nav);
    const last = Number(window.at(-1)?.observable_nav);
    const minimumDrawdown = Math.min(...window.map((day) => Number(day.drawdown)));
    return {
      start: window[0].trade_date,
      end: window.at(-1)?.trade_date ?? window[0].trade_date,
      dayCount: window.length,
      observedReturn: first ? last / first - 1 : null,
      minimumDrawdown,
    };
  }, [days, scenario]);

  function toggleMetric(metric: MetricKey) {
    setMetrics((current) => current.includes(metric) ? current.filter((item) => item !== metric) : [...current, metric]);
  }

  function toggleExposure(exposure: ExposureKey) {
    setExposures((current) => current.includes(exposure) ? current.filter((item) => item !== exposure) : [...current, exposure]);
  }

  const metricValues: Record<MetricKey, [string, string]> = {
    volatility: ["20日 / 60日年化波动", `${percentage(overview?.latest_volatility_20_annualized)} / ${percentage(overview?.latest_volatility_60_annualized)}`],
    drawdown: ["当前回撤", percentage(overview?.latest_drawdown)],
    beta: ["60日Beta", decimal(overview?.latest_beta_60)],
    tracking: ["60日跟踪误差", percentage(overview?.latest_tracking_error_60_annualized)],
    concentration: ["最大单券 / 前十大", `${percentage(overview?.latest_maximum_security_weight)} / ${percentage(overview?.latest_top10_weight)}`],
  };

  return (
    <AppShell active="组合与风险">
      <main className="portfolio-risk-workspace institutional-workspace">
        <ResearchPageHeader
          code={`PORTFOLIO RISK CONTROL · ${overview?.model_version ?? "EVIDENCE PENDING"}`}
          title="组合与风险"
          description="将组合净值、暴露、集中度、风险告警和计算血缘统一到同一历史时点的动态分析驾驶舱"
          status={message}
          detail={overview?.latest_available_date ? `证据可用至 ${overview.latest_available_date}` : "等待可信组合证据"}
          action={<button className="header-inline-refresh" type="button" onClick={() => void load()} disabled={busy}>{busy ? "核验中" : "刷新证据"}</button>}
        />

        <ResearchDecisionBar
          ariaLabel="组合风险决策摘要"
          code="PORTFOLIO DECISION PATH"
          title="从持仓账本到可处置风险"
          description="历史基准、自动仿真和人工实操严格隔离；系统可以自动研究与模拟成交，但券商订单发送永久关闭。"
          steps={["持仓账本", "风险计量", "告警处置", "血缘审计"]}
          items={[
            {
              label: "组合证据",
              value: overview?.run_id ? "受控账户已绑定" : "等待受控组合",
              detail: overview?.model_version ?? "无计算版本",
              tone: overview?.run_id ? "ready" : "blocked",
            },
            {
              label: "证据可用至",
              value: overview?.latest_available_date ?? "—",
              detail: overview?.latest_trade_date ? `组合日 ${overview.latest_trade_date}` : "等待持仓与价格对齐",
              tone: overview?.latest_available_date ? "ready" : "watch",
            },
            {
              label: "当前回撤",
              value: percentage(overview?.latest_drawdown),
              detail: `20日波动 ${percentage(overview?.latest_volatility_20_annualized)}`,
              tone: overview?.latest_drawdown === null || overview?.latest_drawdown === undefined ? "watch" : "accent",
            },
            {
              label: "风险告警",
              value: `${overview?.latest_alert_count ?? 0}项`,
              detail: `${latestAlerts.filter((item) => item.severity === "critical").length}项严重`,
              tone: latestAlerts.some((item) => item.severity === "critical") ? "blocked" : latestAlerts.length ? "watch" : "ready",
            },
            {
              label: "处置边界",
              value: "人工复核",
              detail: "仿真可自动 · 实盘只人工",
              tone: "manual",
            },
          ]}
        />

        <nav className="portfolio-local-nav workspace-local-nav" aria-label="组合与风险工作区导航">
          <a href="#portfolio-overview"><span>01</span><strong>总览与状态</strong></a>
          <a href="#portfolio-accounts"><span>02</span><strong>组合与口径</strong></a>
          <a href="#portfolio-diagnostics"><span>03</span><strong>风险诊断</strong></a>
          <a href="#portfolio-lineage"><span>04</span><strong>证据血缘</strong></a>
        </nav>

        <section className="portfolio-risk-boundary" id="portfolio-overview" role="status">
          <strong>{overview?.readiness_passed ? "已验证风险证据" : "风险结果未通过门禁"}</strong>
          <span>{overview?.result_boundary ?? "只有持仓、价格、计算版本与质量状态完整对齐后，结果才进入分析层。"}</span>
        </section>

        {!overview?.run_id || !latest || !run ? (
          <section className="portfolio-guided-empty">
            <span>VERIFIED DATA REQUIRED</span>
            <h2>暂无可计算风险的受控组合</h2>
            <p>可以先检查策略账本和数据库状态；导入持仓与盘中估算将在持仓、价格和账户权限契约验收后开放。</p>
            <div>
              <Link href="/strategies">查看策略账本</Link>
              <Link href="/settings">检查数据配置</Link>
              <button type="button" disabled>导入持仓 · 待接入</button>
            </div>
          </section>
        ) : (
          <>
            <section className="portfolio-decision-strip">
              <article><span>组合估值</span><strong>{compactNav(overview.latest_observable_nav)}</strong><em>{overview.latest_trade_date}</em></article>
              <article><span>当前回撤</span><strong>{percentage(overview.latest_drawdown)}</strong><em>历史高水位口径</em></article>
              <article><span>20日波动</span><strong>{percentage(overview.latest_volatility_20_annualized)}</strong><em>年化 √252</em></article>
              <article><span>最新告警</span><strong>{overview.latest_alert_count}</strong><em>{latestAlerts.filter((item) => item.severity === "critical").length} 项严重</em></article>
              <article><span>因子覆盖</span><strong>{percentage(overview.latest_factor_coverage_weight)}</strong><em>{overview.factor_coverage_pass_day_count}日通过</em></article>
            </section>

            <section className="portfolio-command-grid" id="portfolio-accounts">
              <article className="portfolio-panel portfolio-registry">
                <div className="portfolio-panel-title"><div><span>THREE-ACCOUNT REGISTRY</span><h2>三账户隔离</h2></div><em>基准 · 仿真 · 人工</em></div>
                <div className="portfolio-account-stack" role="list" aria-label="三账户隔离状态">
                  <article className="portfolio-account-card is-baseline" role="listitem">
                    <header><span><i className="is-green" />历史基准账户</span><em>只读冻结</em></header>
                    <strong>{overview.model_version}</strong>
                    <p>保留既有净值、风险与{overview.daily_row_count.toLocaleString("zh-CN")}日历史血缘，不参与自动前瞻交易。</p>
                    <small>{overview.latest_trade_date ?? "等待历史基准"}</small>
                  </article>
                  <article className="portfolio-account-card is-simulation" role="listitem">
                    <header><span><i className={advancement?.shadow?.readiness_passed ? "is-green" : "is-amber"} />自动仿真账户</span><em>{advancement?.shadow?.readiness_passed ? "运行就绪" : "等待前瞻证据"}</em></header>
                    <strong>{advancement?.shadow ? `${advancement.shadow.executed_buy_count}买 / ${advancement.shadow.executed_sell_count}卖` : "尚无仿真运行"}</strong>
                    <p>自动生成信号、模拟成交和绩效归因；不连接券商，不发送真实订单。</p>
                    <small>{advancement?.actual_ready_end ?? "等待权威交易日"}</small>
                  </article>
                  <article className="portfolio-account-card is-manual" role="listitem">
                    <header><span><i className={manualAccount?.initialized ? "is-green" : "is-amber"} />20万元人工实操账户</span><em>{manualAccount?.account?.lifecycle_status === "active" ? "人工运行中" : "等待初始化"}</em></header>
                    <strong>{manualAccount?.initialized ? `${manualAccount.position_count}只持仓 / ${manualAccount.fill_count}笔成交` : "尚未初始化"}</strong>
                    <p>系统提供信号、门禁和对照，实际委托与成交回报始终由人工完成。</p>
                    <small>{manualAccount?.account?.start_trade_date ?? "—"}</small>
                  </article>
                </div>
                <p>三个账户分别核算，禁止相互回填持仓、订单、资金或绩效。</p>
              </article>

              <aside className="portfolio-panel portfolio-control-panel">
                <div className="portfolio-panel-title"><div><span>ANALYSIS CONTROL</span><h2>研究口径控制</h2></div><em>仅影响展示</em></div>
                <div className="portfolio-control-block">
                  <strong>结果模式</strong>
                  <div className="portfolio-segmented"><button className="is-active" type="button">已验证</button><button type="button" disabled>盘中估算 · 锁定</button></div>
                  <small>盘中估算缺少同截面持仓与可信实时价格，不用昨日收盘价伪装实时风险。</small>
                </div>
                <div className="portfolio-control-block">
                  <strong>自动仿真权限</strong>
                  <div className="portfolio-policy-list">
                    <span><i className="is-on" />自动生成信号</span>
                    <span><i className="is-on" />自动模拟成交</span>
                    <span><i className="is-on" />自动绩效归因</span>
                    <span><i className="is-locked" />券商订单发送</span>
                  </div>
                  <small>前三项仅作用于仿真账户；券商适配器与真实订单发送永久关闭。</small>
                </div>
                <div className="portfolio-control-block">
                  <strong>风险指标</strong>
                  <div className="portfolio-chip-grid">{(Object.keys(metricLabels) as MetricKey[]).map((metric) => <button className={metrics.includes(metric) ? "is-active" : ""} type="button" key={metric} onClick={() => toggleMetric(metric)}>{metricLabels[metric]}</button>)}</div>
                </div>
                <div className="portfolio-control-block">
                  <strong>暴露维度</strong>
                  <div className="portfolio-chip-grid">{exposureDefinitions.map(([key, label]) => <button className={exposures.includes(key) ? "is-active" : ""} type="button" key={key} onClick={() => toggleExposure(key)}>{label}</button>)}<button type="button" disabled>行业暴露 · 锁定</button></div>
                </div>
                <div className="portfolio-control-block">
                  <strong>压力场景</strong>
                  <select value={scenario} onChange={(event) => setScenario(event.target.value as ScenarioKey)}>
                    <option value="covid_2020">2020疫情窗口 · 真实历史回放</option>
                    <option value="crash_2015">2015股灾 · 数据窗口未覆盖</option>
                    <option value="rate_up">利率上行 · 敏感度契约未接入</option>
                  </select>
                </div>
              </aside>
            </section>

            <section className="portfolio-workbench-grid">
              <article className="portfolio-panel portfolio-overview-card">
                <div className="portfolio-panel-title"><div><span>PORTFOLIO OVERVIEW</span><h2>组合与内部代理走势</h2></div><div className="portfolio-segmented is-compact">{(["60", "252", "all"] as Horizon[]).map((item) => <button className={horizon === item ? "is-active" : ""} type="button" key={item} onClick={() => setHorizon(item)}>{item === "all" ? "全期" : `${item}日`}</button>)}</div></div>
                <PortfolioBenchmarkChart days={visibleDays} />
                <p>归一化至100 · 内部全市场等权代理不是官方指数</p>
              </article>

              <article className="portfolio-panel portfolio-radar-card">
                <div className="portfolio-panel-title"><div><span>RISK RADAR</span><h2>风险阈值占用</h2></div><em>100 = 预注册阈值</em></div>
                <RiskRadar latest={latest} configuration={run.configuration} />
                <p>波动、单券、前十、现金和最大绝对风格暴露；超过外圈需要优先复核。</p>
              </article>

              <article className="portfolio-panel portfolio-action-card" id="portfolio-alerts">
                <div className="portfolio-panel-title"><div><span>ACTIONABLE RISK</span><h2>处置与告警</h2></div><em>{latestAlerts.length}项当前告警</em></div>
                <div className="portfolio-alert-list">
                  {latestAlerts.slice(0, 4).map((alert) => <div key={`${alert.trade_date}-${alert.alert_code}`} className={`is-${alert.severity}`}><span>{alert.severity === "critical" ? "严重" : "观察"}</span><strong>{alertNames[alert.alert_code] ?? alert.metric_name}</strong><small>{alert.threshold_description}</small></div>)}
                  {!latestAlerts.length && <p>最新交易日没有风险告警，仍需持续监控。</p>}
                </div>
                <button type="button" className={latestAlerts.length ? "portfolio-action-button is-alert" : "portfolio-action-button"} onClick={() => document.getElementById("portfolio-diagnostics")?.scrollIntoView({ behavior: "smooth" })}>{latestAlerts.length ? "查看完整风险诊断" : "查看风险证据"}</button>
                  <small>仿真账户可自动再平衡；人工实操账户不自动再平衡、不自动下单，任何委托仍需门禁、人工确认和外部券商操作。</small>
              </article>
            </section>

            <section className="portfolio-analysis-grid" id="portfolio-diagnostics">
              <article className="portfolio-panel portfolio-metric-panel">
                <div className="portfolio-panel-title"><div><span>SELECTED METRICS</span><h2>已选风险指标</h2></div><em>{metrics.length}项</em></div>
                <div className="portfolio-metric-grid">{metrics.map((metric) => <div key={metric}><span>{metricValues[metric][0]}</span><strong>{metricValues[metric][1]}</strong></div>)}</div>
              </article>

              <article className="portfolio-panel portfolio-exposure-panel">
                <div className="portfolio-panel-title"><div><span>FACTOR EXPOSURE</span><h2>最新标准化暴露</h2></div><em>{latest.trade_date}</em></div>
                <div className="portfolio-exposure-list">{exposureDefinitions.filter(([key]) => exposures.includes(key)).map(([key, label, field]) => {
                  const value = latest[field] === null ? null : Number(latest[field]);
                  return <div key={key}><span>{label}</span><div><i style={{ width: value === null ? "0" : `${Math.min(50, Math.abs(value) * 50)}%`, marginLeft: value !== null && value < 0 ? `${50 - Math.min(50, Math.abs(value) * 50)}%` : "50%" }} className={value !== null && value < 0 ? "is-negative" : "is-positive"} /></div><strong>{value === null ? "未知" : value.toFixed(3)}</strong></div>;
                })}</div>
                {!overview.industry_attribution_enabled && <p className="portfolio-locked-note">行业归因锁定：缺少历史时点行业观察，不使用当前行业回填历史。</p>}
              </article>

              <article className="portfolio-panel portfolio-scenario-panel">
                <div className="portfolio-panel-title"><div><span>STRESS & REPLAY</span><h2>压力场景证据</h2></div><em>回放不等于预测</em></div>
                {scenario === "covid_2020" && scenarioEvidence ? <div className="portfolio-scenario-result"><span>真实历史路径</span><strong>{scenarioEvidence.start} → {scenarioEvidence.end}</strong><div><p><b>{scenarioEvidence.dayCount}</b><small>观测日</small></p><p><b>{scenarioEvidence.observedReturn === null ? "—" : `${(scenarioEvidence.observedReturn * 100).toFixed(2)}%`}</b><small>区间组合变化</small></p><p><b>{(scenarioEvidence.minimumDrawdown * 100).toFixed(2)}%</b><small>窗口最深回撤</small></p></div><em>这是当时参考账户的实际历史路径，不是将当前持仓重新施压后的结果。</em></div> : <div className="portfolio-scenario-locked"><span>SCENARIO LOCKED</span><strong>{scenario === "crash_2015" ? "风险序列未覆盖2015年窗口" : "尚无利率曲线与持仓敏感度契约"}</strong><p>数据和方法未验收前不生成压力损失数值。</p></div>}
              </article>
            </section>

            <section className="portfolio-panel portfolio-lineage-panel" id="portfolio-lineage">
              <div className="portfolio-panel-title"><div><span>RESULT LINEAGE</span><h2>可穿透计算血缘</h2></div><button type="button" onClick={() => setShowLineage(true)}>打开计算版本</button></div>
              <div className="portfolio-lineage-flow">
                <div><i className="is-green" /><span>组合账户</span><strong>{overview.base_broker_run_id?.slice(0, 8)}</strong><small>券商仿真链</small></div>
                <div><i className={overview.point_in_time_violation_count ? "is-red" : "is-green"} /><span>时点校验</span><strong>{overview.point_in_time_violation_count} 违规</strong><small>必须为0</small></div>
                <div><i className={Number(overview.latest_factor_coverage_weight) >= Number(run.configuration.factor_coverage_threshold) ? "is-green" : "is-amber"} /><span>因子覆盖</span><strong>{percentage(overview.latest_factor_coverage_weight)}</strong><small>缺失不填充</small></div>
                <div><i className={overview.attribution_identity_break_count ? "is-red" : "is-green"} /><span>恒等式</span><strong>{overview.attribution_identity_break_count} 破坏</strong><small>算术校验</small></div>
                <div><i className={overview.readiness_passed ? "is-green" : "is-red"} /><span>计算版本</span><strong>{overview.model_version}</strong><small>{overview.completed_at?.slice(0, 10) ?? "—"}</small></div>
              </div>
            </section>
          </>
        )}

        {showLineage && run && <div className="portfolio-lineage-modal" role="dialog" aria-modal="true" aria-label="风险计算版本参数">
          <button className="portfolio-modal-backdrop" type="button" aria-label="关闭计算版本" onClick={() => setShowLineage(false)} />
          <section>
            <div className="portfolio-panel-title"><div><span>CALCULATION VERSION</span><h2>{run.model_version}</h2></div><button type="button" onClick={() => setShowLineage(false)}>关闭</button></div>
            <div className="portfolio-modal-ledger"><p><span>运行编号</span><strong>{run.id}</strong></p><p><span>账户运行</span><strong>{run.base_broker_run_id}</strong></p><p><span>评估区间</span><strong>{run.evaluation_start} → {run.evaluation_end}</strong></p><p><span>前瞻边界</span><strong>{run.forward_boundary_date}</strong></p><p><span>治理状态</span><strong>{run.governance_status}</strong></p><p><span>完成时间</span><strong>{run.completed_at ?? "—"}</strong></p></div>
            <div className="portfolio-config-grid">{Object.entries(run.configuration).map(([key, value]) => <div key={key}><span>{key}</span><strong>{String(value)}</strong></div>)}</div>
            <p className="portfolio-modal-boundary">参数快照只用于复现和审计，页面筛选不会改写预注册阈值、重算模型或生成交易指令。</p>
          </section>
        </div>}
      </main>
    </AppShell>
  );
}
