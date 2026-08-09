"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";

const API_BASE = "/api/v1/models/score-stability";

type Variant =
  | "raw_top100"
  | "smoothed_top100"
  | "smoothed_turnover_cap20";

type Overview = {
  run_id: string | null;
  base_model_run_id: string | null;
  model_version: string | null;
  status: string | null;
  governance_status: string | null;
  stage: string | null;
  progress_percent: number;
  evaluation_start: string | null;
  evaluation_end: string | null;
  smoothing_window_days: number;
  target_size: number | null;
  max_replacements: number | null;
  rebalance_interval_days: number | null;
  holding_horizon_days: number;
  minimum_signal_amount_cny: string | null;
  round_trip_cost_bps: string | null;
  rebalance_row_count: number;
  constituent_row_count: number;
  shadow_gate_passed: boolean | null;
  completed_at: string | null;
  result_boundary: string;
};

type Metric = {
  variant: Variant;
  fold_label: string;
  fold_start: string;
  fold_end: string;
  rebalance_count: number;
  average_selected_count: number;
  average_one_way_turnover: number;
  mean_gross_return: number;
  mean_net_return: number;
  cumulative_gross_return: number;
  cumulative_net_return: number;
  positive_net_return_ratio: number;
  worst_net_return: number;
};

type Rebalance = {
  variant: Variant;
  fold_year: number;
  signal_trade_date: string;
  entry_date: string;
  exit_date: string;
  evaluation_available_date: string;
  selected_count: number;
  overlap_count: number;
  forced_exit_count: number;
  one_way_turnover: number;
  gross_return: number;
  friction_cost: number;
  net_return: number;
};

type Constituent = {
  ts_code: string;
  name: string;
  raw_rank: number;
  smoothed_rank: number;
  selection_reason: string;
  raw_score: number;
  smoothed_score: number;
  signal_amount_cny: string;
  forward_return_10: number;
};

const variantNames: Record<Variant, string> = {
  raw_top100: "原始分数 Top100",
  smoothed_top100: "五日均分 Top100",
  smoothed_turnover_cap20: "五日均分 + 20% 替换上限",
};

function percent(value: number | null | undefined, digits = 2) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const scaled = value * 100;
  return `${scaled > 0 ? "+" : ""}${scaled.toFixed(digits)}%`;
}

function plainPercent(value: number | null | undefined, digits = 2) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

function compactId(value: string | null | undefined) {
  return value ? `${value.slice(0, 8)}…${value.slice(-4)}` : "—";
}

function reasonText(value: string) {
  if (value === "retained") return "沿用持仓";
  if (value === "cap_replacement") return "限额替换";
  if (value === "initial") return "初始建仓";
  return value;
}

export function ScoreStabilityWorkspace() {
  const [overview, setOverview] = useState<Overview>();
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [rebalances, setRebalances] = useState<Rebalance[]>([]);
  const [constituents, setConstituents] = useState<Constituent[]>([]);
  const [selectedDate, setSelectedDate] = useState<string>();
  const [message, setMessage] = useState("正在读取评分稳定性研究结果");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const responses = await Promise.all([
        fetch(`${API_BASE}/overview`),
        fetch(`${API_BASE}/metrics`),
        fetch(`${API_BASE}/rebalances?limit=1000`),
      ]);
      if (responses.some((response) => !response.ok)) throw new Error("API unavailable");
      const current = (await responses[0].json()) as Overview;
      const metricRows = (await responses[1].json()) as Metric[];
      const rebalanceRows = (await responses[2].json()) as { items: Rebalance[] };
      setOverview(current);
      setMetrics(metricRows);
      setRebalances(rebalanceRows.items);
      setMessage(
        current.status === "succeeded"
          ? "PostgreSQL 真实结果已加载，治理结论保持冻结"
          : current.status === "running"
            ? `计算中：${current.stage ?? "prepared"} · ${current.progress_percent}%`
            : "当前没有可展示的成功运行",
      );
    } catch {
      setMessage("评分稳定性接口暂不可用");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const aggregate = useMemo(
    () => metrics.filter((item) => item.fold_label === "aggregate"),
    [metrics],
  );
  const annual = useMemo(
    () => metrics.filter((item) => item.variant === "smoothed_turnover_cap20" && item.fold_label !== "aggregate"),
    [metrics],
  );
  const cappedRebalances = useMemo(
    () =>
      rebalances
        .filter((item) => item.variant === "smoothed_turnover_cap20")
        .sort((a, b) => a.signal_trade_date.localeCompare(b.signal_trade_date)),
    [rebalances],
  );
  const recentCapped = useMemo(
    () => [...cappedRebalances].reverse().slice(0, 24),
    [cappedRebalances],
  );
  const smoothed = aggregate.find((item) => item.variant === "smoothed_top100");
  const capped = aggregate.find((item) => item.variant === "smoothed_turnover_cap20");
  const relativeTurnover =
    capped && smoothed && smoothed.average_one_way_turnover > 0
      ? capped.average_one_way_turnover / smoothed.average_one_way_turnover
      : null;
  const annualPositive = annual.filter((item) => item.mean_net_return > 0).length;
  const capBreaches = cappedRebalances.filter(
    (item, index) => index > 0 && item.one_way_turnover > 0.2 + 1e-12,
  );
  const forcedOverrides = cappedRebalances.filter((item) => item.forced_exit_count > 20);

  const gateRows = [
    {
      label: "平均单边换手不高于 25%",
      value: plainPercent(capped?.average_one_way_turnover),
      pass: Boolean(capped && capped.average_one_way_turnover <= 0.25),
    },
    {
      label: "换手不高于五日均分对照的 40%",
      value: plainPercent(relativeTurnover),
      pass: Boolean(relativeTurnover !== null && relativeTurnover <= 0.4),
    },
    {
      label: "平均与累计净收益均为正",
      value: `${percent(capped?.mean_net_return)} / ${percent(capped?.cumulative_net_return)}`,
      pass: Boolean(capped && capped.mean_net_return > 0 && capped.cumulative_net_return > 0),
    },
    {
      label: "正收益期占比高于 50%",
      value: plainPercent(capped?.positive_net_return_ratio),
      pass: Boolean(capped && capped.positive_net_return_ratio > 0.5),
    },
    {
      label: "至少 4 个年度窗口平均净收益为正",
      value: `${annualPositive} / ${annual.length}`,
      pass: annualPositive >= 4,
    },
    {
      label: "初始建仓后无 20% 上限突破",
      value: `${capBreaches.length} 次`,
      pass: capBreaches.length === 0 && cappedRebalances.length > 0,
    },
  ];

  const loadConstituents = useCallback(async (tradeDate: string) => {
    setSelectedDate(tradeDate);
    const response = await fetch(
      `${API_BASE}/rebalances/${tradeDate}/constituents?variant=smoothed_turnover_cap20`,
    );
    if (!response.ok) {
      setConstituents([]);
      return;
    }
    const payload = (await response.json()) as { items: Constituent[] };
    setConstituents(payload.items);
  }, []);

  return (
    <AppShell active="策略实验室">
      <main className="content governance-workspace">
        <header className="module-heading">
          <div>
            <div className="module-code">JZ SCORE STABILITY · PORTFOLIO V1.2</div>
            <h1>评分稳定性与换手硬约束</h1>
            <p>
              在不重拟合基础因子分数的前提下，同口径比较原始分数、五日均分与
              20% 主动替换上限；所有展示均来自 PostgreSQL 审计记录。
            </p>
          </div>
          <div className="module-heading-actions">
            <div className="trust-status verified">
              <span />
              <div>
                <strong>{message}</strong>
                <em>{overview?.model_version ?? "等待模型运行"} · 运行 {compactId(overview?.run_id)}</em>
              </div>
            </div>
            <button type="button" onClick={() => void load()} disabled={busy}>
              {busy ? "刷新中" : "刷新真实结果"}
            </button>
          </div>
        </header>

        <div className="data-boundary-notice" role="status">
          <strong>治理结论：未通过</strong>
          <span>
            历史区间已经被观察，本轮只具有影子研究资格。强制退出导致 1
            期换手为 21%，触发预注册硬门槛；不得据此进入候选池、生产或实盘。
          </span>
        </div>

        <section className="governance-metrics">
          <article><span>治理状态</span><strong>{overview?.governance_status === "rejected" ? "拒绝" : "—"}</strong></article>
          <article><span>受限组合平均换手</span><strong>{plainPercent(capped?.average_one_way_turnover)}</strong></article>
          <article><span>平均净收益</span><strong>{percent(capped?.mean_net_return)}</strong></article>
          <article><span>累计净诊断</span><strong>{percent(capped?.cumulative_net_return)}</strong></article>
          <article><span>持仓审计记录</span><strong>{overview?.constituent_row_count?.toLocaleString("zh-CN") ?? "—"}</strong></article>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>PRE-REGISTERED DESIGN</span><h2>冻结规则与数据血缘</h2></div>
              <div className="panel-meta">无参数搜索 · 无基础分数重拟合</div>
            </div>
            <div className="settings-summary-grid">
              <div><span>基础评分运行</span><strong>{compactId(overview?.base_model_run_id)}</strong></div>
              <div><span>已观察研究区间</span><strong>{overview?.evaluation_start ?? "—"} 至 {overview?.evaluation_end ?? "—"}</strong></div>
              <div><span>分数稳定规则</span><strong>过去 {overview?.smoothing_window_days ?? 5} 个交易日算术均值</strong></div>
              <div><span>持仓与主动替换</span><strong>等权 {overview?.target_size ?? 100} 只 · 每期最多 {overview?.max_replacements ?? 20} 只</strong></div>
              <div><span>调仓与持有</span><strong>每 {overview?.rebalance_interval_days ?? 10} 个交易日 · 持有 {overview?.holding_horizon_days ?? 10} 日</strong></div>
              <div><span>成本压力</span><strong>{overview?.round_trip_cost_bps ?? "30"} bp 往返 · 单边换手计提</strong></div>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>GOVERNANCE GATE</span><h2>预注册门槛逐项判定</h2></div>
              <div className="panel-meta">规则不因结果临时修改</div>
            </div>
            <div className="settings-summary-grid">
              {gateRows.map((row) => (
                <div key={row.label}><span>{row.label}</span><strong>{row.pass ? "通过" : "未通过"} · {row.value}</strong></div>
              ))}
            </div>
          </article>
        </section>

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>CONTROLLED COMPARISON</span><h2>三变体同日期、同成本比较</h2></div>
            <div className="panel-meta">156 期 · Top100 等权 · 10 日持有</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>变体</th><th>调仓期</th><th>平均单边换手</th><th>平均毛收益</th><th>平均净收益</th><th>累计净诊断</th><th>净收益&gt;0</th><th>最差一期</th></tr></thead>
              <tbody>
                {aggregate.map((item) => (
                  <tr key={item.variant}>
                    <td>{variantNames[item.variant]}</td><td>{item.rebalance_count}</td>
                    <td>{plainPercent(item.average_one_way_turnover)}</td><td>{percent(item.mean_gross_return)}</td>
                    <td>{percent(item.mean_net_return)}</td><td>{percent(item.cumulative_net_return)}</td>
                    <td>{plainPercent(item.positive_net_return_ratio, 1)}</td><td>{percent(item.worst_net_return)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>ANNUAL DIAGNOSTICS</span><h2>受限组合年度观察</h2></div>
              <div className="panel-meta">不宣称为未见测试集</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead><tr><th>年度</th><th>调仓期</th><th>平均换手</th><th>平均净收益</th><th>累计净诊断</th><th>正收益期</th></tr></thead>
                <tbody>
                  {annual.map((item) => (
                    <tr key={item.fold_label}>
                      <td>{item.fold_label.replace("wf_", "")}</td><td>{item.rebalance_count}</td>
                      <td>{plainPercent(item.average_one_way_turnover)}</td><td>{percent(item.mean_net_return)}</td>
                      <td>{percent(item.cumulative_net_return)}</td><td>{plainPercent(item.positive_net_return_ratio, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>EXCEPTION AUDIT</span><h2>硬约束例外说明</h2></div>
              <div className="panel-meta">强制退出优先于主动替换上限</div>
            </div>
            <div className="settings-summary-grid">
              <div><span>上限突破期数</span><strong>{capBreaches.length} 期</strong></div>
              <div><span>强制退出超限期数</span><strong>{forcedOverrides.length} 期</strong></div>
              <div><span>最大强制退出数</span><strong>{Math.max(0, ...cappedRebalances.map((item) => item.forced_exit_count))} 只</strong></div>
              <div><span>最大非初始单边换手</span><strong>{plainPercent(Math.max(0, ...cappedRebalances.slice(1).map((item) => item.one_way_turnover)))}</strong></div>
              <div><span>处理原则</span><strong>不保留失去资格的证券</strong></div>
              <div><span>最终处置</span><strong>保留研究证据，拒绝晋级</strong></div>
            </div>
          </article>
        </section>

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>REBALANCE AUDIT TRAIL</span><h2>最近受限组合调仓记录</h2></div>
            <div className="panel-meta">{cappedRebalances.length} 期完整审计</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>信号日</th><th>入场日</th><th>退出日</th><th>重合数</th><th>强制退出</th><th>单边换手</th><th>毛收益</th><th>成本</th><th>净收益</th><th>持仓</th></tr></thead>
              <tbody>
                {recentCapped.map((item) => (
                  <tr key={item.signal_trade_date}>
                    <td>{item.signal_trade_date}</td><td>{item.entry_date}</td><td>{item.exit_date}</td>
                    <td>{item.overlap_count}</td><td>{item.forced_exit_count}</td><td>{plainPercent(item.one_way_turnover)}</td>
                    <td>{percent(item.gross_return)}</td><td>{plainPercent(item.friction_cost)}</td><td>{percent(item.net_return)}</td>
                    <td><button type="button" onClick={() => void loadConstituents(item.signal_trade_date)}>审计</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {selectedDate && (
          <section className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>CONSTITUENT LINEAGE</span><h2>{selectedDate} 成分与评分血缘</h2></div>
              <div className="panel-meta">{constituents.length} 只真实成分</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead><tr><th>代码</th><th>名称</th><th>原始排名</th><th>五日均分排名</th><th>入选原因</th><th>原始分</th><th>平滑分</th><th>10日收益标签</th></tr></thead>
                <tbody>
                  {constituents.map((item) => (
                    <tr key={item.ts_code}>
                      <td>{item.ts_code}</td><td>{item.name}</td><td>{item.raw_rank}</td><td>{item.smoothed_rank}</td>
                      <td>{reasonText(item.selection_reason)}</td><td>{item.raw_score.toFixed(6)}</td>
                      <td>{item.smoothed_score.toFixed(6)}</td><td>{percent(item.forward_return_10)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </main>
    </AppShell>
  );
}
