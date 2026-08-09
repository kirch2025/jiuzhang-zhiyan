"use client";

import { LineChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppShell } from "./AppShell";
import { ResearchPageHeader } from "./ResearchPageHeader";

echarts.use([LineChart, GridComponent, TooltipComponent, CanvasRenderer]);

const API_BASE = "/api/v1/data/tradeability";

type Overview = {
  run_id: string | null;
  engine_version: string | null;
  governance_status: string | null;
  requested_start: string | null;
  requested_end: string | null;
  minimum_listing_trade_days: number;
  snapshot_row_count: number;
  st_known_row_count: number;
  price_limit_known_row_count: number;
  eligible_research_row_count: number;
  readiness_passed: boolean | null;
  result_boundary: string;
};

type Reason = {
  code: string;
  label: string;
  layer: "market" | "research" | "liquidity" | "execution" | "data";
  blocking: boolean;
  evidence: string;
};

type DefenseItem = {
  ts_code: string;
  current_name: string;
  industry: string | null;
  exchange: string;
  trade_date: string;
  listing_stage: "first_5" | "first_20" | "seasoned";
  can_buy_at_open: boolean;
  can_sell_at_open: boolean;
  eligible_for_research: boolean;
  defense_buy_allowed: boolean;
  liquidity_observations: number;
  average_amount_cny: string | null;
  average_turnover_rate: string | null;
  liquidity_passed: boolean;
  one_word_up_limit: boolean;
  one_word_down_limit: boolean;
  severity: "critical" | "warning" | "clear";
  reason_chain: Reason[];
};

type DefenseState = {
  calculation_run_id: string;
  engine_version: string;
  policy_version: string;
  trade_date: string;
  liquidity_start_date: string;
  liquidity_end_date: string;
  lookback_days: number;
  required_observations: number;
  minimum_average_amount_cny: string;
  minimum_average_turnover_rate: string | null;
  total_count: number;
  research_eligible_count: number;
  defense_eligible_count: number;
  liquidity_known_count: number;
  liquidity_pass_count: number;
  one_word_up_limit_count: number;
  one_word_down_limit_count: number;
  new_listing_stage_count: number;
  trend: Array<{
    trade_date: string;
    total_count: number;
    research_eligible_count: number;
    buy_open_allowed_count: number;
    sell_open_allowed_count: number;
    coverage_ratio: number;
    abrupt_drop: boolean;
  }>;
  capabilities: Array<{
    capability_code: string;
    name: string;
    status: "available" | "locked";
    evidence: string;
    boundary: string;
  }>;
  items: DefenseItem[];
  blocked_only: boolean;
  result_boundary: string;
};

function count(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : value.toLocaleString("zh-CN");
}

function percent(numerator: number | undefined, denominator: number | undefined) {
  if (!denominator) return "—";
  return `${((Number(numerator ?? 0) / denominator) * 100).toFixed(1)}%`;
}

function money(value: string | null) {
  if (value === null) return "—";
  const amount = Number(value);
  if (amount >= 100_000_000) return `${(amount / 100_000_000).toFixed(2)}亿`;
  return `${(amount / 10_000).toFixed(0)}万`;
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "主动防御证据暂不可用";
}

function CoverageTrend({ state }: { state: DefenseState }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current || !state.trend.length) return;
    const chart = echarts.init(container.current);
    const render = () => {
      const styles = getComputedStyle(document.documentElement);
      const text = styles.getPropertyValue("--muted").trim() || "#8195ad";
      const grid = styles.getPropertyValue("--border").trim() || "rgba(111,146,184,.16)";
      const option: EChartsCoreOption = {
        animation: false,
        grid: { left: 44, right: 16, top: 18, bottom: 28 },
        tooltip: { trigger: "axis", confine: true },
        xAxis: {
          type: "category",
          data: state.trend.map((item) => item.trade_date.slice(5)),
          boundaryGap: false,
          axisLabel: { color: text, fontSize: 9, interval: 4 },
          axisLine: { lineStyle: { color: grid } },
          axisTick: { show: false },
        },
        yAxis: {
          type: "value",
          scale: true,
          axisLabel: { color: text, fontSize: 9 },
          splitLine: { lineStyle: { color: grid, type: "dashed" } },
        },
        series: [
          {
            name: "研究合格",
            type: "line",
            data: state.trend.map((item) => item.research_eligible_count),
            showSymbol: false,
            lineStyle: { color: "#35decf", width: 2 },
            areaStyle: { color: "rgba(53,222,207,.08)" },
          },
          {
            name: "开盘可买",
            type: "line",
            data: state.trend.map((item) => item.buy_open_allowed_count),
            showSymbol: false,
            lineStyle: { color: "#4b91ff", width: 1 },
          },
          {
            name: "开盘可卖",
            type: "line",
            data: state.trend.map((item) => item.sell_open_allowed_count),
            showSymbol: false,
            lineStyle: { color: "#f4b545", width: 1 },
          },
        ],
      };
      chart.setOption(option, true);
    };
    render();
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [state]);

  return <div className="trade-defense-trend-chart" ref={container} role="img" aria-label="最近30个交易日可交易覆盖趋势" />;
}

export function TradeabilityWorkspace({ embedded = false }: { embedded?: boolean } = {}) {
  const [overview, setOverview] = useState<Overview>();
  const [defense, setDefense] = useState<DefenseState>();
  const [tradeDate, setTradeDate] = useState("");
  const [lookbackDays, setLookbackDays] = useState(20);
  const [minimumAmountWan, setMinimumAmountWan] = useState(1000);
  const [minimumTurnover, setMinimumTurnover] = useState("");
  const [blockedOnly, setBlockedOnly] = useState(true);
  const [selectedCode, setSelectedCode] = useState<string>();
  const [message, setMessage] = useState("正在装载主动防御证据");
  const [busy, setBusy] = useState(false);

  const loadDefense = useCallback(async (
    dateValue: string,
    nextBlockedOnly = blockedOnly,
  ) => {
    const parameters = new URLSearchParams({
      lookback_days: String(lookbackDays),
      minimum_average_amount_cny: String(minimumAmountWan * 10_000),
      blocked_only: String(nextBlockedOnly),
      limit: "100",
    });
    if (dateValue) parameters.set("trade_date", dateValue);
    if (minimumTurnover.trim()) {
      parameters.set("minimum_average_turnover_rate", minimumTurnover.trim());
    }
    const response = await fetch(`${API_BASE}/defense?${parameters.toString()}`);
    const body = (await response.json().catch(() => ({}))) as DefenseState | { detail?: string };
    if (!response.ok) throw new Error("detail" in body ? body.detail : "主动防御计算失败");
    const next = body as DefenseState;
    setDefense(next);
    setTradeDate(next.trade_date);
    setSelectedCode(next.items[0]?.ts_code);
    setMessage(`主动防御已对齐 ${next.trade_date} · 策略 ${next.policy_version}`);
  }, [blockedOnly, lookbackDays, minimumAmountWan, minimumTurnover]);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const response = await fetch(`${API_BASE}/overview`);
      if (!response.ok) throw new Error("可交易性总览读取失败");
      const nextOverview = (await response.json()) as Overview;
      setOverview(nextOverview);
      await loadDefense(tradeDate || nextOverview.requested_end || "");
    } catch (error: unknown) {
      setMessage(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }, [loadDefense, tradeDate]);

  useEffect(() => {
    // External requests establish the authoritative trade date and policy evidence.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    // Initial load intentionally uses the server-selected latest successful run.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selected = useMemo(
    () => defense?.items.find((item) => item.ts_code === selectedCode),
    [defense, selectedCode],
  );
  const abruptDates = defense?.trend.filter((item) => item.abrupt_drop) ?? [];

  async function applyPolicy() {
    setBusy(true);
    try {
      await loadDefense(tradeDate);
    } catch (error: unknown) {
      setMessage(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function toggleBlockedOnly() {
    const next = !blockedOnly;
    setBlockedOnly(next);
    setBusy(true);
    try {
      await loadDefense(tradeDate, next);
    } catch (error: unknown) {
      setMessage(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  const content = (
      <main className={`trade-defense-workspace${embedded ? " is-embedded" : ""}`}>
        <ResearchPageHeader
          code={`ACTIVE DEFENSE · ${overview?.engine_version ?? "ENGINE PENDING"}`}
          title="可交易性门禁"
          description="从历史时点规则校验升级为流动性、涨跌停、数据覆盖和订单方向协同的主动防御工作台"
          status={message}
          detail={defense ? `运行 ${defense.calculation_run_id.slice(0, 8)} · 日级证据 ${defense.trade_date}` : "等待可信证据"}
          action={<button className="header-inline-refresh" type="button" onClick={() => void load()} disabled={busy}>{busy ? "核验中" : "刷新证据"}</button>}
        />

        <section className="trade-defense-boundary" role="status">
          <strong>{overview?.readiness_passed ? "基础覆盖门禁通过" : "基础覆盖门禁未通过"}</strong>
          <span>{defense?.result_boundary ?? overview?.result_boundary ?? "未知状态保持未知，不生成乐观成交假设。"}</span>
        </section>

        <section className="trade-defense-metrics">
          <article><span>主动防御合格</span><strong>{count(defense?.defense_eligible_count)}</strong><em>{percent(defense?.defense_eligible_count, defense?.total_count)} · 买入候选口径</em></article>
          <article><span>研究门禁合格</span><strong>{count(defense?.research_eligible_count)}</strong><em>{percent(defense?.research_eligible_count, defense?.total_count)} · 不含流动性阈值</em></article>
          <article><span>滚动流动性通过</span><strong>{count(defense?.liquidity_pass_count)}</strong><em>{percent(defense?.liquidity_pass_count, defense?.total_count)} · 有效观察 {defense?.required_observations ?? "—"} 日</em></article>
          <article><span>全天一字板</span><strong>{count((defense?.one_word_up_limit_count ?? 0) + (defense?.one_word_down_limit_count ?? 0))}</strong><em>涨停 {count(defense?.one_word_up_limit_count)} · 跌停 {count(defense?.one_word_down_limit_count)}</em></article>
          <article><span>新股特殊阶段</span><strong>{count(defense?.new_listing_stage_count)}</strong><em>交易阶段，不等于限售解禁</em></article>
        </section>

        <section className="trade-defense-command-grid">
          <article className="trade-defense-panel trade-defense-policy">
            <div className="trade-defense-title"><div><span>POLICY CONTROL</span><h2>动态流动性策略</h2></div><em>参数不改写底层快照</em></div>
            <div className="trade-defense-policy-form">
              <label>证据交易日<input type="date" value={tradeDate} onChange={(event) => setTradeDate(event.target.value)} /></label>
              <label>滚动窗口<select value={lookbackDays} onChange={(event) => setLookbackDays(Number(event.target.value))}><option value="10">10个交易日</option><option value="20">20个交易日</option><option value="40">40个交易日</option><option value="60">60个交易日</option></select></label>
              <label>最低平均成交额（万元）<input type="number" min="0" step="100" value={minimumAmountWan} onChange={(event) => setMinimumAmountWan(Math.max(0, Number(event.target.value)))} /></label>
              <label>最低平均换手率（%）<input type="number" min="0" step="0.1" value={minimumTurnover} onChange={(event) => setMinimumTurnover(event.target.value)} placeholder="留空则不启用" /></label>
            </div>
            <button className="trade-defense-apply" type="button" onClick={() => void applyPolicy()} disabled={busy}>{busy ? "正在核验" : "应用策略并重算"}</button>
            <p>成交额与换手率阈值服务于候选池买入防御；未提供委托金额和盘口深度时，不宣称可以完全成交。</p>
          </article>

          <article className="trade-defense-panel trade-defense-trend">
            <div className="trade-defense-title"><div><span>COVERAGE TREND</span><h2>近30日门禁覆盖趋势</h2></div><em>{abruptDates.length ? `${abruptDates.length} 个突降点` : "未发现单日骤降"}</em></div>
            {defense ? <CoverageTrend state={defense} /> : <div className="trade-defense-loading">等待覆盖趋势</div>}
            <div className="trade-defense-legend"><span className="is-cyan">研究合格</span><span className="is-blue">开盘可买</span><span className="is-amber">开盘可卖</span></div>
          </article>

          <article className="trade-defense-panel trade-defense-capabilities">
            <div className="trade-defense-title"><div><span>CAPABILITY MATRIX</span><h2>证据能力矩阵</h2></div><em>缺数即锁定</em></div>
            <div className="trade-defense-capability-list">
              {(defense?.capabilities ?? []).map((capability) => <div key={capability.capability_code} className={`is-${capability.status}`}><span>{capability.status === "available" ? "可执行" : "已锁定"}</span><strong>{capability.name}</strong><em>{capability.evidence}</em><small>{capability.boundary}</small></div>)}
            </div>
          </article>
        </section>

        <section className="trade-defense-layers">
          <div className="trade-defense-title"><div><span>POINT-IN-TIME LAYERS</span><h2>时点状态与主动防御分层</h2></div><em>规则层、研究层与执行层不得混写</em></div>
          <div className="trade-defense-layer-grid">
            <article><span>01</span><strong>上市状态</strong><em>真实上市日、退市日和交易日龄</em><small>前5日与前20日独立标记</small></article>
            <article><span>02</span><strong>ST与停复牌</strong><em>逐日批次决定已知状态</em><small>未知不按非ST处理</small></article>
            <article><span>03</span><strong>涨跌停方向</strong><em>供应商逐日上下限</em><small>涨停限制买，跌停限制卖</small></article>
            <article><span>04</span><strong>流动性陷阱</strong><em>滚动成交额与换手率</em><small>观察不足或低于阈值即阻断候选</small></article>
            <article><span>05</span><strong>T+1持仓资格</strong><em>必须绑定持仓取得日期</em><small>此页不替代逐订单校验</small></article>
            <article className="is-locked"><span>06</span><strong>盘口与解禁</strong><em>Level-2、封板时刻、限售解禁</em><small>数据契约未验收，保持锁定</small></article>
          </div>
        </section>

        <section className="trade-defense-audit-grid">
          <article className="trade-defense-panel trade-defense-list-panel">
            <div className="trade-defense-title">
              <div><span>DEFENSE AUDIT</span><h2>证券主动防御审计</h2></div>
              <button type="button" className={blockedOnly ? "is-active" : ""} onClick={() => void toggleBlockedOnly()}>{blockedOnly ? "仅看受阻" : "查看全部"}</button>
            </div>
            <div className="trade-defense-table-head"><span>证券</span><span>主动防御</span><span>{defense?.lookback_days ?? lookbackDays}日均额</span><span>换手率</span><span>一字板</span><span>原因数</span></div>
            <div className="trade-defense-table-body">
              {(defense?.items ?? []).map((item) => <button key={item.ts_code} type="button" className={`${selectedCode === item.ts_code ? "is-selected" : ""} is-${item.severity}`} onClick={() => setSelectedCode(item.ts_code)}><span><strong>{item.current_name}</strong><small>{item.ts_code} · {item.industry ?? "未分类"}</small></span><span className={item.defense_buy_allowed ? "is-pass" : "is-blocked"}>{item.defense_buy_allowed ? "通过" : "阻断"}</span><span>{money(item.average_amount_cny)}<small>{item.liquidity_observations}日</small></span><span>{item.average_turnover_rate === null ? "—" : `${Number(item.average_turnover_rate).toFixed(2)}%`}</span><span>{item.one_word_up_limit ? "一字涨停" : item.one_word_down_limit ? "一字跌停" : "否"}</span><span>{item.reason_chain.length}</span></button>)}
              {!defense?.items.length && <p>当前条件下没有可展示的真实证券审计记录</p>}
            </div>
          </article>

          <aside className="trade-defense-panel trade-defense-reason-panel">
            <div className="trade-defense-title"><div><span>REASON CHAIN</span><h2>阻断原因链</h2></div><em>{selected?.trade_date ?? "—"}</em></div>
            {selected ? <>
              <div className="trade-defense-selected"><span>{selected.ts_code}</span><strong>{selected.current_name}</strong><em>{selected.defense_buy_allowed ? "主动防御通过" : "主动防御阻断"}</em></div>
              <div className="trade-defense-direction"><div><span>开盘买入</span><strong className={selected.can_buy_at_open ? "is-pass" : "is-blocked"}>{selected.can_buy_at_open ? "允许" : "受阻"}</strong></div><div><span>开盘卖出</span><strong className={selected.can_sell_at_open ? "is-pass" : "is-blocked"}>{selected.can_sell_at_open ? "允许" : "受阻"}</strong></div><div><span>研究资格</span><strong className={selected.eligible_for_research ? "is-pass" : "is-blocked"}>{selected.eligible_for_research ? "通过" : "受阻"}</strong></div></div>
              <ol className="trade-defense-reasons">{selected.reason_chain.map((reason, index) => <li key={`${reason.code}-${index}`} className={`is-${reason.layer}`}><span>{String(index + 1).padStart(2, "0")}</span><div><strong>{reason.label}</strong><em>{reason.layer.toUpperCase()} · {reason.blocking ? "阻断" : "观察"}</em><small>{reason.evidence}</small></div></li>)}</ol>
              {!selected.reason_chain.length && <p className="trade-defense-clear">当前策略与数据证据未发现阻断原因</p>}
            </> : <p className="trade-defense-clear">选择左侧证券查看完整原因链与证据来源</p>}
          </aside>
        </section>

        <footer className="trade-defense-footer">
          <span>策略 {defense?.policy_version ?? "—"} · 引擎 {defense?.engine_version ?? "—"}</span>
          <strong>T+1必须结合账户持仓批次判断；新股交易阶段不等同于限售股解禁。</strong>
          <small>禁止模型v1.3重算 · 当前主数据名称（仅展示） · 盘口深度和封板时间戳在数据契约完成前不会用日线代替。</small>
        </footer>
      </main>
  );
  if (embedded) return content;
  return <AppShell active="回测中心">{content}</AppShell>;
}
