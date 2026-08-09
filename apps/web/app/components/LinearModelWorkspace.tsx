"use client";

import { useCallback, useEffect, useState } from "react";
import { AppShell } from "./AppShell";
import { authFetch } from "./ApplicationAuthGate";

const API_BASE = "/api/v1/models/linear";

type LinearOverview = {
  run_id: string | null;
  model_version: string | null;
  status: string | null;
  governance_status: string | null;
  stage: string | null;
  progress_percent: number;
  preprocessing_version: string | null;
  primary_horizon_days: number;
  train_start: string | null;
  train_end: string | null;
  validation_start: string | null;
  validation_end: string | null;
  test_start: string | null;
  test_end: string | null;
  minimum_signal_amount_cny: string | null;
  top_n: number | null;
  rebalance_interval_days: number | null;
  round_trip_cost_bps: string | null;
  scored_row_count: number;
  evaluation_row_count: number;
  rebalance_row_count: number;
  validation_gate_passed: boolean | null;
  result_boundary: string;
};

type ModelWeight = {
  factor_code: string;
  factor_name: string;
  train_half_a_days: number;
  train_half_a_mean_rank_ic: number | null;
  train_half_b_days: number;
  train_half_b_mean_rank_ic: number | null;
  included: boolean;
  learned_sign: number | null;
  weight: number;
  exclusion_reason: string | null;
};

type PeriodMetric = {
  period: "train" | "validation" | "test";
  horizon_days: 5 | 10 | 20;
  evaluated_trade_days: number;
  average_sample_count: number;
  mean_ic: number | null;
  icir: number | null;
  mean_rank_ic: number | null;
  rank_icir: number | null;
  positive_rank_ic_ratio: number;
  mean_q1_return: number | null;
  mean_q5_return: number | null;
  mean_long_short_return: number | null;
  earliest_trade_date: string;
  latest_trade_date: string;
};

type PortfolioMetric = {
  period: "validation" | "test";
  rebalance_count: number;
  average_selected_count: number;
  average_one_way_turnover: number;
  mean_gross_return: number | null;
  mean_net_return: number | null;
  cumulative_gross_return: number | null;
  cumulative_net_return: number | null;
  positive_net_return_ratio: number;
  worst_net_return: number | null;
};

type RebalanceItem = {
  period: "validation" | "test";
  signal_trade_date: string;
  entry_date: string;
  exit_date: string;
  evaluation_available_date: string;
  selected_count: number;
  overlap_count: number;
  one_way_turnover: number;
  gross_return: number | null;
  friction_cost: number;
  net_return: number | null;
};

function numberText(value: number | null | undefined): string {
  return value === null || value === undefined
    ? "—"
    : value.toLocaleString("zh-CN");
}

function metricText(value: number | null, digits = 4): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`;
}

function percentText(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return "—";
  const percentage = value * 100;
  return `${percentage >= 0 ? "+" : ""}${percentage.toFixed(digits)}%`;
}

function periodText(period: string): string {
  if (period === "train") return "训练";
  if (period === "validation") return "验证";
  if (period === "test") return "样本外测试";
  return period;
}

function exclusionText(reason: string | null): string {
  if (!reason) return "通过训练期门禁";
  if (reason === "train_half_direction_inconsistent") return "训练前后段方向不一致";
  if (reason === "weak_train_rank_ic") return "训练期RankIC强度不足";
  if (reason === "insufficient_train_observations") return "训练观察不足";
  return reason;
}

export function LinearModelWorkspace() {
  const [overview, setOverview] = useState<LinearOverview>();
  const [weights, setWeights] = useState<ModelWeight[]>([]);
  const [metrics, setMetrics] = useState<PeriodMetric[]>([]);
  const [portfolios, setPortfolios] = useState<PortfolioMetric[]>([]);
  const [rebalances, setRebalances] = useState<RebalanceItem[]>([]);
  const [horizon, setHorizon] = useState<5 | 10 | 20>(20);
  const [message, setMessage] = useState("正在读取线性模型权威层");
  const [busy, setBusy] = useState(false);

  const loadModel = useCallback(async () => {
    const responses = await Promise.all([
      fetch(`${API_BASE}/overview`),
      fetch(`${API_BASE}/weights`),
      fetch(`${API_BASE}/metrics`),
      fetch(`${API_BASE}/portfolio`),
      fetch(`${API_BASE}/rebalances?limit=40`),
    ]);
    if (responses.some((response) => !response.ok)) {
      throw new Error("linear model unavailable");
    }
    const currentOverview = (await responses[0].json()) as LinearOverview;
    setOverview(currentOverview);
    setWeights((await responses[1].json()) as ModelWeight[]);
    setMetrics((await responses[2].json()) as PeriodMetric[]);
    setPortfolios((await responses[3].json()) as PortfolioMetric[]);
    const series = (await responses[4].json()) as { items: RebalanceItem[] };
    setRebalances(series.items);
    if (currentOverview.status === "running") {
      setMessage(
        `基线计算进行中：${currentOverview.stage ?? "prepared"} · ${
          currentOverview.progress_percent
        }%`,
      );
    } else if (currentOverview.status === "succeeded") {
      setMessage("线性基线、样本外指标与摩擦压力结果已从 PostgreSQL 更新");
    } else {
      setMessage("尚无已完成的线性基线运行");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadModel().catch(() => setMessage("线性模型接口暂不可用"));
  }, [loadModel]);

  async function calculateModel() {
    setBusy(true);
    try {
      const response = await authFetch(`${API_BASE}/calculate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!response.ok) throw new Error("calculation rejected");
      setMessage("线性基线任务已提交，训练方向只读取训练期结果");
      await loadModel();
    } catch {
      setMessage("无法提交线性基线任务，请检查因子研究层和数据库状态");
    } finally {
      setBusy(false);
    }
  }

  const visibleMetrics = metrics.filter(
    (item) => item.horizon_days === horizon,
  );

  return (
    <AppShell active="策略实验室">
      <main className="content governance-workspace">
        <header className="module-heading">
          <div>
            <div className="module-code">JZ-FACTOR SCORE · LINEAR BASELINE V1</div>
            <h1>线性多因子基线</h1>
            <p>训练期方向冻结、时间隔离验证、样本外检验与成本压力测试的可解释模型工作台</p>
          </div>
          <div className="module-heading-actions">
            <div className="trust-status verified">
              <span />
              <div>
                <strong>{message}</strong>
                <em>{overview?.model_version ?? "等待首轮模型计算"}</em>
              </div>
            </div>
            <button type="button" onClick={() => void calculateModel()} disabled={busy}>
              {busy ? "提交中" : "重新计算基线"}
            </button>
          </div>
        </header>

        <div className="data-boundary-notice" role="status">
          <strong>模型治理边界</strong>
          <span>
            {overview?.result_boundary ??
              "模型方向不得读取验证和测试结果；缺少历史ST与涨跌停状态时不得标记为完整回测。"}
          </span>
        </div>

        <section className="governance-metrics">
          <article>
            <span>治理状态</span>
            <strong>{overview?.governance_status ?? "—"}</strong>
          </article>
          <article>
            <span>模型评分</span>
            <strong>{numberText(overview?.scored_row_count)}</strong>
          </article>
          <article>
            <span>日度评估</span>
            <strong>{numberText(overview?.evaluation_row_count)}</strong>
          </article>
          <article>
            <span>调仓诊断</span>
            <strong>{numberText(overview?.rebalance_row_count)}</strong>
          </article>
          <article>
            <span>验证门禁</span>
            <strong>
              {overview?.validation_gate_passed === true
                ? "通过"
                : overview?.validation_gate_passed === false
                  ? "未通过"
                  : "—"}
            </strong>
          </article>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>TIME SPLIT · PURGE & EMBARGO</span>
                <h2>时间切分与冻结规则</h2>
              </div>
              <div className="panel-meta">主目标 {overview?.primary_horizon_days ?? 20}日</div>
            </div>
            <div className="settings-summary-grid">
              <div>
                <span>训练期</span>
                <strong>
                  {overview?.train_start ?? "—"} 至 {overview?.train_end ?? "—"}
                </strong>
              </div>
              <div>
                <span>验证期</span>
                <strong>
                  {overview?.validation_start ?? "—"} 至{" "}
                  {overview?.validation_end ?? "—"}
                </strong>
              </div>
              <div>
                <span>样本外测试</span>
                <strong>
                  {overview?.test_start ?? "—"} 至 {overview?.test_end ?? "—"}
                </strong>
              </div>
              <div>
                <span>权重方法</span>
                <strong>训练期双分段同向 · 等权有符号</strong>
              </div>
              <div>
                <span>调仓诊断</span>
                <strong>
                  每{overview?.rebalance_interval_days ?? 5}日 · Top
                  {overview?.top_n ?? 100}
                </strong>
              </div>
              <div>
                <span>摩擦压力</span>
                <strong>{overview?.round_trip_cost_bps ?? "30"} bp往返</strong>
              </div>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>TRAIN-ONLY DIRECTION GOVERNANCE</span>
                <h2>因子方向与权重</h2>
              </div>
              <div className="panel-meta">验证期与测试期不参与拟合</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>因子</th>
                    <th>训练前段RankIC</th>
                    <th>训练后段RankIC</th>
                    <th>纳入</th>
                    <th>方向</th>
                    <th>权重</th>
                    <th>治理结论</th>
                  </tr>
                </thead>
                <tbody>
                  {weights.map((item) => (
                    <tr key={item.factor_code}>
                      <td>{item.factor_name}</td>
                      <td>{metricText(item.train_half_a_mean_rank_ic)}</td>
                      <td>{metricText(item.train_half_b_mean_rank_ic)}</td>
                      <td>{item.included ? "是" : "否"}</td>
                      <td>
                        {item.learned_sign === 1
                          ? "正向"
                          : item.learned_sign === -1
                            ? "负向"
                            : "—"}
                      </td>
                      <td>{metricText(item.weight, 2)}</td>
                      <td>{exclusionText(item.exclusion_reason)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {weights.length === 0 && <p className="table-empty">尚无训练期方向结果</p>}
            </div>
          </article>
        </section>

        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>OUT-OF-SAMPLE DIAGNOSTICS</span>
                <h2>分期有效性</h2>
              </div>
              <label className="compact-select">
                <span>预测周期</span>
                <select
                  value={horizon}
                  onChange={(event) =>
                    setHorizon(Number(event.target.value) as 5 | 10 | 20)
                  }
                >
                  <option value={5}>5日</option>
                  <option value={10}>10日</option>
                  <option value={20}>20日</option>
                </select>
              </label>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>区间</th>
                    <th>样本日</th>
                    <th>平均样本</th>
                    <th>IC</th>
                    <th>ICIR</th>
                    <th>RankIC</th>
                    <th>RankICIR</th>
                    <th>RankIC&gt;0</th>
                    <th>Q1</th>
                    <th>Q5</th>
                    <th>Q5-Q1</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleMetrics.map((item) => (
                    <tr key={`${item.period}-${item.horizon_days}`}>
                      <td>{periodText(item.period)}</td>
                      <td>{numberText(item.evaluated_trade_days)}</td>
                      <td>{Math.round(item.average_sample_count).toLocaleString("zh-CN")}</td>
                      <td>{metricText(item.mean_ic)}</td>
                      <td>{metricText(item.icir)}</td>
                      <td>{metricText(item.mean_rank_ic)}</td>
                      <td>{metricText(item.rank_icir)}</td>
                      <td>{percentText(item.positive_rank_ic_ratio, 1)}</td>
                      <td>{percentText(item.mean_q1_return)}</td>
                      <td>{percentText(item.mean_q5_return)}</td>
                      <td>{percentText(item.mean_long_short_return)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {visibleMetrics.length === 0 && (
                <p className="table-empty">尚无满足结果可用日门禁的分期指标</p>
              )}
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>TRADABILITY & FRICTION STRESS</span>
                <h2>Top100调仓压力诊断</h2>
              </div>
              <div className="panel-meta">
                信号日成交额 ≥{" "}
                {overview?.minimum_signal_amount_cny
                  ? `${(Number(overview.minimum_signal_amount_cny) / 10_000).toFixed(0)}万元`
                  : "—"}
              </div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>区间</th>
                    <th>调仓次数</th>
                    <th>平均持股</th>
                    <th>单边换手</th>
                    <th>平均毛收益</th>
                    <th>平均净收益</th>
                    <th>累计净收益</th>
                    <th>净收益&gt;0</th>
                    <th>最差一期</th>
                  </tr>
                </thead>
                <tbody>
                  {portfolios.map((item) => (
                    <tr key={item.period}>
                      <td>{periodText(item.period)}</td>
                      <td>{numberText(item.rebalance_count)}</td>
                      <td>{Math.round(item.average_selected_count)}</td>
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
              {portfolios.length === 0 && (
                <p className="table-empty">尚无通过流动性和结果可用日门禁的调仓诊断</p>
              )}
            </div>
          </article>
        </section>

        <section className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div>
              <span>REBALANCE AUDIT TRAIL</span>
              <h2>最近调仓诊断记录</h2>
            </div>
            <div className="panel-meta">不是订单、持仓或实盘建议</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead>
                <tr>
                  <th>区间</th>
                  <th>信号日</th>
                  <th>入场日</th>
                  <th>退出日</th>
                  <th>结果可用日</th>
                  <th>证券数</th>
                  <th>重合数</th>
                  <th>单边换手</th>
                  <th>毛收益</th>
                  <th>摩擦成本</th>
                  <th>净收益</th>
                </tr>
              </thead>
              <tbody>
                {rebalances.map((item) => (
                  <tr key={`${item.period}-${item.signal_trade_date}`}>
                    <td>{periodText(item.period)}</td>
                    <td>{item.signal_trade_date}</td>
                    <td>{item.entry_date}</td>
                    <td>{item.exit_date}</td>
                    <td>{item.evaluation_available_date}</td>
                    <td>{item.selected_count}</td>
                    <td>{item.overlap_count}</td>
                    <td>{percentText(item.one_way_turnover)}</td>
                    <td>{percentText(item.gross_return)}</td>
                    <td>{percentText(item.friction_cost)}</td>
                    <td>{percentText(item.net_return)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rebalances.length === 0 && (
              <p className="table-empty">尚无可展示的真实调仓诊断记录</p>
            )}
          </div>
        </section>
      </main>
    </AppShell>
  );
}
