"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { VerifiedTimeSeriesChart, type VerifiedSeries } from "./QuantCharts";

const API = "/api/v1/models/forward-stability";

type Overview = {
  id: string;
  model_version: string;
  governance_status:
    | "draft"
    | "accumulating"
    | "stable_observation"
    | "review_required"
    | "incomplete";
  forward_start: string;
  forward_end: string;
  forward_observation_day_count: number;
  minimum_gate_day_count: number;
  promotion_review_day_count: number;
  complete_weekly_period_count: number;
  complete_monthly_period_count: number;
  partial_period_count: number;
  drift_metric_count: number;
  drift_breach_count: number;
  critical_alert_count: number;
  warning_alert_count: number;
  hard_integrity_violation_count: number;
  evidence_ready: boolean | null;
  stability_gate_eligible: boolean;
  stability_gate_passed: boolean | null;
};

type Period = {
  frequency: "weekly_5d" | "monthly_20d";
  period_index: number;
  period_start: string;
  period_end: string;
  observation_day_count: number;
  expected_day_count: number;
  complete: boolean;
  account_compounded_return: string | null;
  benchmark_compounded_return: string | null;
  observed_return_spread: string | null;
  average_one_way_turnover: string;
  worst_drawdown: string;
  minimum_factor_coverage: string;
  critical_alert_count: number;
  warning_alert_count: number;
};

type Drift = {
  metric_code: string;
  baseline_observation_count: number;
  forward_observation_count: number;
  baseline_mean: string | null;
  forward_mean: string | null;
  normalized_shift: string | null;
  absolute_shift_threshold: string;
  insufficient_reference: boolean;
  breach: boolean;
};

const metricNames: Record<string, string> = {
  observable_return: "账户日收益",
  universe_equal_weight_return: "内部等权代理日收益",
  active_return: "主动与交易时点观察差",
  one_way_turnover: "单边换手",
  cash_weight: "现金权重",
  maximum_security_weight: "单一证券最大权重",
  top10_weight: "前十大权重",
  momentum_20_exposure: "20日动量暴露",
  reversal_5_exposure: "5日反转暴露",
  volatility_20_exposure: "20日波动暴露",
  liquidity_20_exposure: "流动性暴露",
  size_log_mv_exposure: "市值暴露",
};

function percent(value: string | null) {
  if (value === null) return "—";
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function number(value: string | null) {
  if (value === null) return "—";
  return Number(value).toFixed(3);
}

export function ForwardStabilityPanel() {
  const [overview, setOverview] = useState<Overview>();
  const [periods, setPeriods] = useState<Period[]>([]);
  const [drifts, setDrifts] = useState<Drift[]>([]);
  const [driftFilter, setDriftFilter] = useState<"breach" | "all">("breach");
  const [message, setMessage] = useState("正在读取冻结参数稳定性证据");

  const load = useCallback(async () => {
    try {
      const overviewResponse = await fetch(`${API}/overview`);
      if (!overviewResponse.ok) throw new Error("overview unavailable");
      const current = (await overviewResponse.json()) as Overview;
      const [periodResponse, driftResponse] = await Promise.all([
        fetch(`${API}/periods?run_id=${current.id}`),
        fetch(`${API}/drifts?run_id=${current.id}`),
      ]);
      if (!periodResponse.ok || !driftResponse.ok) {
        throw new Error("evidence unavailable");
      }
      setOverview(current);
      setPeriods(((await periodResponse.json()) as { items: Period[] }).items);
      setDrifts(((await driftResponse.json()) as { items: Drift[] }).items);
      setMessage(
        current.stability_gate_eligible
          ? "前瞻样本已达到最低判断数量，漂移结果进入人工治理复核"
          : `当前${current.forward_observation_day_count}日，至少累计${current.minimum_gate_day_count}日后才允许判断稳定性`,
      );
    } catch {
      setMessage("尚无可读取的 V1.9 前瞻稳定性证据");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const progress = overview
    ? Math.min(
        100,
        (overview.forward_observation_day_count /
          overview.minimum_gate_day_count) *
          100,
      )
    : 0;
  const weeklySeries = useMemo<VerifiedSeries[]>(() => {
    if (!overview) return [];
    const weeklyPeriods = periods.filter(
      (item) =>
        item.frequency === "weekly_5d" &&
        item.complete &&
        item.account_compounded_return !== null &&
        item.benchmark_compounded_return !== null,
    );
    if (weeklyPeriods.length === 0) return [];
    return [
      {
        name: "账户五日复合收益(%)",
        source: "PostgreSQL · forward_stability_period",
        version: overview.model_version,
        points: weeklyPeriods.map((item) => ({
          timestamp: item.period_end,
          value: Number(item.account_compounded_return) * 100,
        })),
      },
      {
        name: "内部代理五日复合收益(%)",
        source: "PostgreSQL · forward_stability_period",
        version: overview.model_version,
        points: weeklyPeriods.map((item) => ({
          timestamp: item.period_end,
          value: Number(item.benchmark_compounded_return) * 100,
        })),
      },
    ];
  }, [overview, periods]);
  const orderedDrifts = useMemo(
    () =>
      [...drifts].sort(
        (left, right) =>
          Math.abs(Number(right.normalized_shift ?? 0)) -
          Math.abs(Number(left.normalized_shift ?? 0)),
      ),
    [drifts],
  );
  const driftItems =
    driftFilter === "breach"
      ? orderedDrifts.filter((item) => item.breach)
      : orderedDrifts;

  return (
    <section className="terminal-panel governance-batches">
      <div className="module-panel-header">
        <div>
          <span>FORWARD STABILITY &amp; DRIFT · MODEL V1.9</span>
          <h2>冻结参数周月稳定性、分布漂移与最小样本门禁</h2>
        </div>
        <div className="panel-meta">
          连续交易日窗口 · 5日 / 20日 · 最低判断样本60日
        </div>
      </div>

      <div className="data-boundary-notice" role="status">
        <strong>
          {overview?.governance_status === "accumulating"
            ? "观察累计中"
            : overview?.governance_status ?? "尚无运行"}
        </strong>
        <span>
          {message}。诊断性漂移不等于模型失效，也不得用于自动调参、模型晋级或实盘交易。
        </span>
      </div>

      <div className="governance-metrics">
        <article>
          <span>前瞻观察</span>
          <strong>
            {overview?.forward_observation_day_count ?? 0}/
            {overview?.minimum_gate_day_count ?? 60}
          </strong>
        </article>
        <article>
          <span>完整五日窗口</span>
          <strong>{overview?.complete_weekly_period_count ?? 0}</strong>
        </article>
        <article>
          <span>完整二十日窗口</span>
          <strong>{overview?.complete_monthly_period_count ?? 0}</strong>
        </article>
        <article>
          <span>诊断漂移项</span>
          <strong>{overview?.drift_breach_count ?? 0}</strong>
        </article>
        <article>
          <span>硬完整性违规</span>
          <strong>{overview?.hard_integrity_violation_count ?? 0}</strong>
        </article>
        <article>
          <span>稳定性判断资格</span>
          <strong>
            {overview?.stability_gate_eligible ? "具备" : "尚未具备"}
          </strong>
        </article>
      </div>

      <div className="stability-progress" aria-label="稳定性最小样本进度">
        <div style={{ width: `${progress}%` }} />
      </div>

      <div className="stability-insight-grid">
        <article className="terminal-panel security-chart-panel">
          <div className="module-panel-header">
            <div>
              <span>VERIFIED PERIOD PATH</span>
              <h2>完整五日窗口账户与内部代理路径</h2>
            </div>
            <div className="panel-meta">单位：% · 仅完整窗口</div>
          </div>
          <VerifiedTimeSeriesChart
            series={weeklySeries}
            emptyTitle="暂无完整五日窗口"
            emptyDescription="只有 PostgreSQL 中已闭合且通过完整性检查的五日窗口才会进入曲线。"
          />
          <div className="series-lineage">
            <span>来源 forward_stability_period</span>
            <span>观察差不命名为 Alpha</span>
            <span>不用于自动调参</span>
          </div>
        </article>

        <article className="terminal-panel stability-drift-panel">
          <div className="module-panel-header">
            <div>
              <span>NORMALIZED DISTRIBUTION SHIFT</span>
              <h2>标准化偏移观察清单</h2>
            </div>
            <div className="panel-meta">阈值 ±1.0 · 展示范围 ±3.0</div>
          </div>
          <div className="table-toolbar" aria-label="漂移筛选">
            <button
              type="button"
              className={driftFilter === "breach" ? "active" : ""}
              aria-pressed={driftFilter === "breach"}
              onClick={() => setDriftFilter("breach")}
            >
              仅看观察项 {overview?.drift_breach_count ?? 0}
            </button>
            <button
              type="button"
              className={driftFilter === "all" ? "active" : ""}
              aria-pressed={driftFilter === "all"}
              onClick={() => setDriftFilter("all")}
            >
              查看全部 {overview?.drift_metric_count ?? 0}
            </button>
          </div>
          <div className="drift-chart">
            {driftItems.map((item) => {
              const shift = Number(item.normalized_shift ?? 0);
              const clamped = Math.max(-3, Math.min(3, shift));
              const zero = 50;
              const end = zero + (clamped / 3) * 50;
              return (
                <div className="drift-row" key={item.metric_code}>
                  <div>
                    <strong>{metricNames[item.metric_code] ?? item.metric_code}</strong>
                    <span>{item.insufficient_reference ? "样本不足" : number(item.normalized_shift)}</span>
                  </div>
                  <div
                    className="drift-track"
                    data-breach={item.breach ? "true" : "false"}
                    aria-label={`${metricNames[item.metric_code] ?? item.metric_code} 标准化偏移 ${number(item.normalized_shift)}`}
                  >
                    <i className="threshold negative" />
                    <i className="zero" />
                    <i className="threshold positive" />
                    <b
                      style={{
                        left: `${Math.min(zero, end)}%`,
                        width: `${Math.abs(end - zero)}%`,
                      }}
                    />
                    <em style={{ left: `${end}%` }} />
                  </div>
                </div>
              );
            })}
            {driftItems.length === 0 && (
              <div className="verified-empty compact">
                <strong>当前没有越过诊断阈值的指标</strong>
                <span>可切换“查看全部”核对完整漂移证据。</span>
              </div>
            )}
          </div>
        </article>
      </div>

      <div className="module-panel-header stability-table-heading">
        <div>
          <span>PERIOD EVIDENCE</span>
          <h2>周月窗口逐期证据</h2>
        </div>
        <div className="panel-meta">{periods.length} 条真实窗口记录</div>
      </div>
      <div className="real-table-wrap">
        <table className="real-data-table">
          <thead>
            <tr>
              <th>窗口</th>
              <th>区间</th>
              <th>账户复合收益</th>
              <th>内部代理复合收益</th>
              <th>观察差</th>
              <th>平均换手</th>
              <th>最深回撤</th>
              <th>最低覆盖率</th>
              <th>告警</th>
            </tr>
          </thead>
          <tbody>
            {periods.map((item) => (
              <tr key={`${item.frequency}-${item.period_index}`}>
                <td>
                  {item.frequency === "weekly_5d" ? "五日" : "二十日"} #
                  {item.period_index}
                  {!item.complete && "（未完整）"}
                </td>
                <td>
                  {item.period_start} → {item.period_end}
                </td>
                <td>{percent(item.account_compounded_return)}</td>
                <td>{percent(item.benchmark_compounded_return)}</td>
                <td>{percent(item.observed_return_spread)}</td>
                <td>{percent(item.average_one_way_turnover)}</td>
                <td>{percent(item.worst_drawdown)}</td>
                <td>{percent(item.minimum_factor_coverage)}</td>
                <td>
                  C {item.critical_alert_count} / W {item.warning_alert_count}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="module-panel-header stability-table-heading">
        <div>
          <span>DRIFT EVIDENCE</span>
          <h2>漂移字段完整审计表</h2>
        </div>
        <div className="panel-meta">按绝对偏移降序</div>
      </div>
      <div className="real-table-wrap">
        <table className="real-data-table">
          <thead>
            <tr>
              <th>漂移字段</th>
              <th>历史样本</th>
              <th>前瞻样本</th>
              <th>历史均值</th>
              <th>前瞻均值</th>
              <th>标准化偏移</th>
              <th>诊断状态</th>
            </tr>
          </thead>
          <tbody>
            {orderedDrifts.map((item) => (
              <tr key={item.metric_code}>
                <td>{metricNames[item.metric_code] ?? item.metric_code}</td>
                <td>{item.baseline_observation_count}</td>
                <td>{item.forward_observation_count}</td>
                <td>{number(item.baseline_mean)}</td>
                <td>{number(item.forward_mean)}</td>
                <td>{number(item.normalized_shift)}</td>
                <td>
                  {item.insufficient_reference
                    ? "样本不足"
                    : item.breach
                      ? "进入观察清单"
                      : "阈值内"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel-meta forward-gate-footnote">
        区间 {overview?.forward_start ?? "—"} → {overview?.forward_end ?? "—"} ·
        运行 {overview?.id ?? "—"} · 漂移阈值 |标准化偏移| &gt; 1.0 ·
        120日前不进入人工模型晋级复核
      </div>
    </section>
  );
}
