"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";
import { authFetch } from "./ApplicationAuthGate";

const API_BASE = "/api/v1/models/turnover-control";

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
  target_size: number | null;
  retention_rank: number | null;
  rebalance_interval_days: number | null;
  holding_horizon_days: number;
  minimum_signal_amount_cny: string | null;
  round_trip_cost_bps: string | null;
  rebalance_row_count: number;
  constituent_row_count: number;
  shadow_gate_passed: boolean | null;
  result_boundary: string;
};

type Metric = {
  variant: "control_top100" | "buffered_top100_r150";
  fold_label: string;
  fold_start: string;
  fold_end: string;
  rebalance_count: number;
  average_selected_count: number;
  average_one_way_turnover: number;
  mean_gross_return: number;
  mean_net_return: number;
  cumulative_net_return: number;
  positive_net_return_ratio: number;
  worst_net_return: number;
};

type Rebalance = {
  variant: Metric["variant"];
  fold_year: number;
  signal_trade_date: string;
  entry_date: string;
  exit_date: string;
  evaluation_available_date: string;
  selected_count: number;
  overlap_count: number;
  one_way_turnover: number;
  gross_return: number;
  friction_cost: number;
  net_return: number;
};

function percentText(value: number | null | undefined, digits = 2) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const percent = value * 100;
  return `${percent >= 0 ? "+" : ""}${percent.toFixed(digits)}%`;
}

function countText(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : value.toLocaleString("zh-CN");
}

function governanceText(value: string | null | undefined) {
  if (value === "shadow") return "影子观察";
  if (value === "rejected") return "未通过";
  if (value === "draft") return "计算中";
  return "等待运行";
}

export function TurnoverControlWorkspace() {
  const [overview, setOverview] = useState<Overview>();
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [rebalances, setRebalances] = useState<Rebalance[]>([]);
  const [message, setMessage] = useState("正在读取换手约束研究结果");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const responses = await Promise.all([
      fetch(`${API_BASE}/overview`),
      fetch(`${API_BASE}/metrics`),
      fetch(`${API_BASE}/rebalances?limit=60`),
    ]);
    if (responses.some((response) => !response.ok)) throw new Error("API unavailable");
    const current = (await responses[0].json()) as Overview;
    const metricRows = (await responses[1].json()) as Metric[];
    const series = (await responses[2].json()) as { items: Rebalance[] };
    setOverview(current);
    setMetrics(metricRows);
    setRebalances(
      series.items.filter((item) => item.variant === "buffered_top100_r150"),
    );
    if (current.status === "running") {
      setMessage(
        `换手约束诊断进行中：${current.stage ?? "prepared"} · ${current.progress_percent}%`,
      );
    } else if (current.status === "succeeded") {
      setMessage("双变体、年度窗口和成分审计已从 PostgreSQL 更新");
    } else if (current.status === "failed") {
      setMessage("最近一次诊断失败，请查看运行审计");
    } else {
      setMessage("尚无换手约束模型运行");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load().catch(() => setMessage("换手约束模型接口暂不可用"));
  }, [load]);

  useEffect(() => {
    if (overview?.status !== "running") return;
    const timer = window.setInterval(() => void load().catch(() => undefined), 3000);
    return () => window.clearInterval(timer);
  }, [load, overview?.status]);

  async function calculate() {
    setBusy(true);
    try {
      const response = await authFetch(`${API_BASE}/calculate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!response.ok) throw new Error("rejected");
      setMessage("v1.1任务已提交；参数冻结，不对历史区间寻优");
      await load();
    } catch {
      setMessage("任务提交失败，请检查基础评分和数据库状态");
    } finally {
      setBusy(false);
    }
  }

  const aggregate = useMemo(
    () => metrics.filter((item) => item.fold_label === "aggregate"),
    [metrics],
  );
  const annual = useMemo(
    () =>
      metrics.filter(
        (item) =>
          item.fold_label !== "aggregate" &&
          item.variant === "buffered_top100_r150",
      ),
    [metrics],
  );
  const control = aggregate.find((item) => item.variant === "control_top100");
  const buffered = aggregate.find(
    (item) => item.variant === "buffered_top100_r150",
  );
  const turnoverReduction =
    control && buffered
      ? 1 - buffered.average_one_way_turnover / control.average_one_way_turnover
      : null;

  return (
    <AppShell active="策略实验室">
      <main className="content governance-workspace">
        <header className="module-heading">
          <div>
            <div className="module-code">JZ-TURNOVER CONTROL · PORTFOLIO V1.1</div>
            <h1>换手约束与影子组合研究</h1>
            <p>复用训练期冻结的因子分数，以同日期、同成本对照实验审计排名缓冲的真实作用</p>
          </div>
          <div className="module-heading-actions">
            <div className="trust-status verified">
              <span />
              <div>
                <strong>{message}</strong>
                <em>{overview?.model_version ?? "等待首轮 v1.1 运行"}</em>
              </div>
            </div>
            <button
              type="button"
              onClick={() => void calculate()}
              disabled={busy || overview?.status === "running"}
            >
              {busy || overview?.status === "running" ? "计算中" : "重新计算 v1.1"}
            </button>
          </div>
        </header>

        <div className="data-boundary-notice" role="status">
          <strong>研究与发布边界</strong>
          <span>
            {overview?.result_boundary ??
              "历史区间已经被观察，结果只能用于影子研究；未通过门禁不得进入候选策略池。"}
          </span>
        </div>

        <section className="governance-metrics">
          <article><span>治理状态</span><strong>{governanceText(overview?.governance_status)}</strong></article>
          <article><span>缓冲组换手</span><strong>{percentText(buffered?.average_one_way_turnover)}</strong></article>
          <article><span>相对降幅</span><strong>{percentText(turnoverReduction)}</strong></article>
          <article><span>平均净收益</span><strong>{percentText(buffered?.mean_net_return)}</strong></article>
          <article>
            <span>影子门禁</span>
            <strong>{overview?.shadow_gate_passed === true ? "通过" : overview?.shadow_gate_passed === false ? "未通过" : "—"}</strong>
          </article>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>PRE-REGISTERED RULE</span><h2>冻结规则与数据血缘</h2></div>
              <div className="panel-meta">不重新拟合因子权重</div>
            </div>
            <div className="settings-summary-grid">
              <div><span>基础评分运行</span><strong>{overview?.base_model_run_id ?? "—"}</strong></div>
              <div><span>研究区间</span><strong>{overview?.evaluation_start ?? "—"} 至 {overview?.evaluation_end ?? "—"}</strong></div>
              <div><span>持仓缓冲</span><strong>目标 {overview?.target_size ?? 100} · 保留至排名 {overview?.retention_rank ?? 150}</strong></div>
              <div><span>调仓与持有</span><strong>每 {overview?.rebalance_interval_days ?? 10} 个交易日 · 持有 {overview?.holding_horizon_days ?? 10} 日</strong></div>
              <div><span>流动性门槛</span><strong>信号日成交额不低于 {overview?.minimum_signal_amount_cny ? `${(Number(overview.minimum_signal_amount_cny) / 10_000).toFixed(0)}万元` : "—"}</strong></div>
              <div><span>摩擦压力</span><strong>{overview?.round_trip_cost_bps ?? "30"} bp 往返</strong></div>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>CONTROLLED COMPARISON</span><h2>同口径变体对照</h2></div>
              <div className="panel-meta">10日持有期 · 等权</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead><tr><th>变体</th><th>调仓</th><th>单边换手</th><th>平均毛收益</th><th>平均净收益</th><th>累计净诊断</th><th>净收益&gt;0</th><th>最差一期</th></tr></thead>
                <tbody>
                  {aggregate.map((item) => (
                    <tr key={item.variant}>
                      <td>{item.variant === "control_top100" ? "无缓冲对照" : "排名缓冲组合"}</td>
                      <td>{countText(item.rebalance_count)}</td>
                      <td>{percentText(item.average_one_way_turnover)}</td>
                      <td>{percentText(item.mean_gross_return)}</td>
                      <td>{percentText(item.mean_net_return)}</td>
                      <td>{percentText(item.cumulative_net_return)}</td>
                      <td>{percentText(item.positive_net_return_ratio, 1)}</td>
                      <td>{percentText(item.worst_net_return)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {aggregate.length === 0 && <p className="table-empty">尚无完成的同口径对照结果</p>}
            </div>
          </article>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>ANCHORED WALK-FORWARD</span><h2>年度滚动观察窗口</h2></div>
              <div className="panel-meta">不得宣称为未见测试集</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead><tr><th>窗口</th><th>日期</th><th>调仓</th><th>单边换手</th><th>平均毛收益</th><th>平均净收益</th><th>累计净诊断</th><th>净收益&gt;0</th></tr></thead>
                <tbody>
                  {annual.map((item) => (
                    <tr key={item.fold_label}>
                      <td>{item.fold_label.replace("wf_", "")}</td>
                      <td>{item.fold_start} 至 {item.fold_end}</td>
                      <td>{item.rebalance_count}</td>
                      <td>{percentText(item.average_one_way_turnover)}</td>
                      <td>{percentText(item.mean_gross_return)}</td>
                      <td>{percentText(item.mean_net_return)}</td>
                      <td>{percentText(item.cumulative_net_return)}</td>
                      <td>{percentText(item.positive_net_return_ratio, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div><span>GOVERNANCE VERDICT</span><h2>本轮结论</h2></div>
              <div className="panel-meta">规则不因结果临时修改</div>
            </div>
            <div className="settings-summary-grid">
              <div><span>换手上限</span><strong>缓冲组平均单边换手 ≤ 55%</strong></div>
              <div><span>相对改善</span><strong>较无缓冲对照至少降低 25%</strong></div>
              <div><span>收益门槛</span><strong>平均和累计净诊断均为正</strong></div>
              <div><span>稳定性</span><strong>正收益比例&gt;50% · 至少4个年度窗口为正</strong></div>
              <div><span>当前判断</span><strong>{overview?.shadow_gate_passed ? "达到内部影子门槛" : "未达到内部影子门槛"}</strong></div>
              <div><span>发布权限</span><strong>禁止直接进入实盘或候选发布</strong></div>
            </div>
          </article>
        </section>

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>BUFFERED AUDIT TRAIL</span><h2>最近缓冲组合调仓审计</h2></div>
            <div className="panel-meta">{countText(overview?.constituent_row_count)} 条成分级记录</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>窗口</th><th>信号日</th><th>入场日</th><th>退出日</th><th>结果可用日</th><th>重合数</th><th>单边换手</th><th>毛收益</th><th>成本</th><th>净收益</th></tr></thead>
              <tbody>
                {rebalances.map((item) => (
                  <tr key={item.signal_trade_date}>
                    <td>{item.fold_year}</td><td>{item.signal_trade_date}</td><td>{item.entry_date}</td><td>{item.exit_date}</td><td>{item.evaluation_available_date}</td><td>{item.overlap_count}</td><td>{percentText(item.one_way_turnover)}</td><td>{percentText(item.gross_return)}</td><td>{percentText(item.friction_cost)}</td><td>{percentText(item.net_return)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rebalances.length === 0 && <p className="table-empty">尚无真实缓冲组合调仓记录</p>}
          </div>
        </section>
      </main>
    </AppShell>
  );
}
