"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { VerifiedTimeSeriesChart, type VerifiedSeries } from "./QuantCharts";

const API = "/api/v1/models/risk-monitor";

type Overview = {
  run_id: string | null;
  model_version: string | null;
  governance_status: string | null;
  evaluation_start: string | null;
  evaluation_end: string | null;
  forward_boundary_date: string | null;
  market_data_latest_date: string | null;
  historical_baseline_day_count: number;
  forward_observation_day_count: number;
  forward_lineage_gap_day_count: number;
  daily_row_count: number;
  alert_row_count: number;
  critical_alert_row_count: number;
  warning_alert_row_count: number;
  factor_coverage_pass_day_count: number;
  attribution_identity_break_count: number;
  point_in_time_violation_count: number;
  industry_attribution_enabled: boolean;
  official_benchmark_enabled: boolean;
  readiness_passed: boolean | null;
  latest_trade_date: string | null;
  latest_available_date: string | null;
  latest_observable_nav: string | null;
  latest_observable_return: string | null;
  latest_universe_equal_weight_return: string | null;
  latest_active_return: string | null;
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
  total_reference_market_pnl: string;
  total_active_timing_residual_pnl: string;
  total_dividend_pnl: string;
  total_commission_drag: string;
  total_stamp_duty_drag: string;
  total_slippage_drag: string;
  total_net_pnl: string;
  result_boundary: string;
};

type Daily = {
  trade_date: string;
  available_date: string;
  observation_regime: "historical_baseline" | "forward_observation";
  observable_nav: string;
  observable_return: string | null;
  universe_equal_weight_return: string | null;
  universe_sample_count: number;
  active_return: string | null;
  net_pnl: string | null;
  reference_market_pnl: string | null;
  active_timing_residual_pnl: string | null;
  dividend_pnl: string;
  commission_drag: string;
  stamp_duty_drag: string;
  slippage_drag: string;
  volatility_20_annualized: string | null;
  volatility_60_annualized: string | null;
  tracking_error_60_annualized: string | null;
  beta_60: string | null;
  drawdown: string;
  one_way_turnover: string;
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
  terminal_unresolved_count: number;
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

type AlertSummary = {
  alert_code: string;
  severity: "warning" | "critical";
  alert_count: number;
  first_trade_date: string;
  latest_trade_date: string;
};

function percent(value: string | null | undefined, digits = 2) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${(parsed * 100).toFixed(digits)}%` : "—";
}

function number(value: string | null | undefined, digits = 3) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : "—";
}

function money(value: string | null | undefined) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? parsed.toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })
    : "—";
}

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

export function RiskMonitorPanel() {
  const [overview, setOverview] = useState<Overview>();
  const [days, setDays] = useState<Daily[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [summary, setSummary] = useState<AlertSummary[]>([]);
  const [message, setMessage] = useState("正在读取风险监控证据");

  const load = useCallback(async () => {
    try {
      const responses = await Promise.all([
        fetch(`${API}/overview`),
        fetch(`${API}/daily?limit=2000`),
        fetch(`${API}/alerts?limit=100`),
        fetch(`${API}/alert-summary`),
      ]);
      if (responses.some((response) => !response.ok)) {
        throw new Error("risk monitor API unavailable");
      }
      const current = (await responses[0].json()) as Overview;
      setOverview(current);
      setDays(((await responses[1].json()) as { items: Daily[] }).items);
      setAlerts(((await responses[2].json()) as { items: Alert[] }).items);
      setSummary(
        ((await responses[3].json()) as { items: AlertSummary[] }).items,
      );
      setMessage(
        current.governance_status === "forward_monitoring"
          ? "固定管线前瞻观察中"
          : current.readiness_passed
            ? "历史风险基线就绪，等待完整前瞻账户链"
            : "风险监控证据尚未就绪",
      );
    } catch {
      setMessage("风险监控接口暂不可用");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const recentDays = useMemo(() => [...days].reverse().slice(0, 20), [days]);
  const riskSeries = useMemo<VerifiedSeries[]>(() => {
    if (!overview?.run_id || days.length === 0) return [];
    const version = overview.model_version ?? "jz-forward-risk-monitor-v1.7.0";
    return [
      {
        name: "20日年化波动率",
        source: "PostgreSQL · risk_monitor_daily",
        version,
        points: days
          .filter((item) => item.volatility_20_annualized !== null)
          .map((item) => ({
            timestamp: item.trade_date,
            value: Number(item.volatility_20_annualized),
          })),
      },
      {
        name: "60日年化跟踪误差",
        source: "PostgreSQL · risk_monitor_daily",
        version,
        points: days
          .filter((item) => item.tracking_error_60_annualized !== null)
          .map((item) => ({
            timestamp: item.trade_date,
            value: Number(item.tracking_error_60_annualized),
          })),
      },
      {
        name: "回撤绝对值",
        source: "PostgreSQL · risk_monitor_daily",
        version,
        points: days.map((item) => ({
          timestamp: item.trade_date,
          value: Math.abs(Number(item.drawdown)),
        })),
      },
    ];
  }, [days, overview]);

  const latest = days.at(-1);
  const factorRows = latest
    ? [
        ["20日动量", latest.momentum_20_exposure],
        ["5日反转", latest.reversal_5_exposure],
        ["20日波动", latest.volatility_20_exposure],
        ["20日流动性", latest.liquidity_20_exposure],
        ["对数总市值", latest.size_log_mv_exposure],
      ]
    : [];

  return (
    <section className="terminal-panel governance-batches">
      <div className="module-panel-header">
        <div>
          <span>FORWARD RISK MONITOR · MODEL V1.7</span>
          <h2>固定参数滚动监控、算术归因与风险漂移告警</h2>
        </div>
        <div className="panel-meta">{message}</div>
      </div>

      <div className="data-boundary-notice" role="status">
        <strong>
          {overview?.governance_status === "baseline_ready"
            ? "历史基线就绪，尚无前瞻业绩"
            : overview?.governance_status === "forward_monitoring"
              ? "前瞻观察中"
              : "监控证据未就绪"}
        </strong>
        <span>
          {overview?.result_boundary ??
            "历史数据不得重新命名为前瞻观察；内部等权代理不是官方指数，主动残差不是纯Alpha。"}
        </span>
      </div>

      <div className="governance-metrics">
        <article>
          <span>历史基线日</span>
          <strong>{overview?.historical_baseline_day_count ?? "—"}</strong>
        </article>
        <article>
          <span>真实前瞻观察日</span>
          <strong>{overview?.forward_observation_day_count ?? "—"}</strong>
        </article>
        <article>
          <span>前瞻血缘缺口</span>
          <strong>{overview?.forward_lineage_gap_day_count ?? "—"} 日</strong>
        </article>
        <article>
          <span>归因 / 时点违规</span>
          <strong>
            {overview?.attribution_identity_break_count ?? "—"} /{" "}
            {overview?.point_in_time_violation_count ?? "—"}
          </strong>
        </article>
        <article>
          <span>最新风险告警</span>
          <strong>{overview?.latest_alert_count ?? "—"}</strong>
        </article>
      </div>

      <div className="governance-grid">
        <article className="terminal-panel security-chart-panel">
          <div className="module-panel-header">
            <div>
              <span>ROLLING RISK · VERIFIED SERIES</span>
              <h2>波动率、跟踪误差与回撤路径</h2>
            </div>
            <div className="panel-meta">
              数据可用至 {overview?.latest_available_date ?? "—"}
            </div>
          </div>
          <VerifiedTimeSeriesChart
            series={riskSeries}
            emptyTitle="暂无已验收滚动风险序列"
            emptyDescription="滚动窗口不足时保持为空，不使用短窗口替代。"
          />
          <div className="series-lineage">
            <span>20 / 60日冻结窗口</span>
            <span>年化因子 √252</span>
            <span>内部全市场等权代理 · 非官方指数</span>
          </div>
        </article>

        <article className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div>
              <span>LATEST RISK SNAPSHOT</span>
              <h2>最新风险与集中度</h2>
            </div>
            <div className="panel-meta">
              {overview?.latest_trade_date ?? "—"} · 历史基线
            </div>
          </div>
          <div className="settings-summary-grid">
            <div><span>20日 / 60日波动率</span><strong>{percent(overview?.latest_volatility_20_annualized)} / {percent(overview?.latest_volatility_60_annualized)}</strong></div>
            <div><span>60日跟踪误差</span><strong>{percent(overview?.latest_tracking_error_60_annualized)}</strong></div>
            <div><span>60日Beta</span><strong>{number(overview?.latest_beta_60)}</strong></div>
            <div><span>当前回撤</span><strong>{percent(overview?.latest_drawdown)}</strong></div>
            <div><span>现金权重</span><strong>{percent(overview?.latest_cash_weight)}</strong></div>
            <div><span>最大单券 / 前十大</span><strong>{percent(overview?.latest_maximum_security_weight)} / {percent(overview?.latest_top10_weight)}</strong></div>
            <div><span>因子权重覆盖</span><strong>{percent(overview?.latest_factor_coverage_weight)}</strong></div>
            <div><span>覆盖通过日</span><strong>{overview?.factor_coverage_pass_day_count ?? "—"} / {overview?.daily_row_count ?? "—"}</strong></div>
          </div>
        </article>
      </div>

      <div className="governance-grid">
        <article className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>ARITHMETIC ATTRIBUTION</span><h2>累计损益加总校验</h2></div>
            <div className="panel-meta">主动残差包含交易时点差异 · 不命名为Alpha</div>
          </div>
          <div className="settings-summary-grid">
            <div><span>内部等权市场代理</span><strong>¥{money(overview?.total_reference_market_pnl)}</strong></div>
            <div><span>主动与交易时点残差</span><strong>¥{money(overview?.total_active_timing_residual_pnl)}</strong></div>
            <div><span>到账现金分红</span><strong>¥{money(overview?.total_dividend_pnl)}</strong></div>
            <div><span>佣金拖累</span><strong>¥{money(overview?.total_commission_drag)}</strong></div>
            <div><span>印花税拖累</span><strong>¥{money(overview?.total_stamp_duty_drag)}</strong></div>
            <div><span>滑点拖累</span><strong>¥{money(overview?.total_slippage_drag)}</strong></div>
            <div><span>账户累计净损益</span><strong>¥{money(overview?.total_net_pnl)}</strong></div>
            <div><span>每日恒等式破坏</span><strong>{overview?.attribution_identity_break_count ?? "—"}</strong></div>
          </div>
        </article>

        <article className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>FACTOR DRIFT</span><h2>最新五因子标准化暴露</h2></div>
            <div className="panel-meta">日末已知 · 不使用当前行业回填历史</div>
          </div>
          <div className="settings-summary-grid">
            {factorRows.map(([label, value]) => (
              <div key={label}>
                <span>{label}</span>
                <strong>{number(value)}</strong>
              </div>
            ))}
          </div>
        </article>
      </div>

      <div className="module-panel-header">
        <div><span>DAILY RISK LEDGER</span><h2>最近交易日风险快照</h2></div>
        <div className="panel-meta">{days.length}日完整风险台账</div>
      </div>
      <div className="real-table-wrap">
        <table className="real-data-table">
          <thead>
            <tr>
              <th>交易日 / 可用日</th><th>观察属性</th><th>账户 / 代理收益</th>
              <th>主动差</th><th>20日波动</th><th>60日跟踪误差</th>
              <th>Beta</th><th>回撤</th><th>因子覆盖</th><th>告警</th>
            </tr>
          </thead>
          <tbody>
            {recentDays.map((item) => (
              <tr key={item.trade_date}>
                <td>{item.trade_date}<br />{item.available_date}</td>
                <td>{item.observation_regime === "historical_baseline" ? "历史基线" : "前瞻观察"}</td>
                <td>{percent(item.observable_return)} / {percent(item.universe_equal_weight_return)}</td>
                <td>{percent(item.active_return)}</td>
                <td>{percent(item.volatility_20_annualized)}</td>
                <td>{percent(item.tracking_error_60_annualized)}</td>
                <td>{number(item.beta_60)}</td>
                <td>{percent(item.drawdown)}</td>
                <td>{percent(item.factor_coverage_weight)}</td>
                <td>{item.alert_count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="governance-grid">
        <article className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>ALERT INVENTORY</span><h2>历史告警类型与持续区间</h2></div>
            <div className="panel-meta">{overview?.critical_alert_row_count ?? 0} critical · {overview?.warning_alert_row_count ?? 0} warning</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>告警</th><th>级别</th><th>次数</th><th>首次</th><th>最近</th></tr></thead>
              <tbody>
                {summary.map((item) => (
                  <tr key={item.alert_code}>
                    <td>{alertNames[item.alert_code] ?? item.alert_code}</td>
                    <td>{item.severity}</td>
                    <td>{item.alert_count}</td>
                    <td>{item.first_trade_date}</td>
                    <td>{item.latest_trade_date}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>

        <article className="terminal-panel governance-batches">
          <div className="module-panel-header">
            <div><span>RECENT ALERT EVIDENCE</span><h2>最近告警明细</h2></div>
            <div className="panel-meta">阈值冻结 · 不触发自动交易</div>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>日期</th><th>告警</th><th>级别</th><th>实际值</th><th>阈值</th></tr></thead>
              <tbody>
                {alerts.slice(0, 30).map((item) => (
                  <tr key={`${item.trade_date}-${item.alert_code}`}>
                    <td>{item.trade_date}</td>
                    <td>{alertNames[item.alert_code] ?? item.alert_code}</td>
                    <td>{item.severity}</td>
                    <td>{number(item.actual_value)}</td>
                    <td>{item.threshold_description}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>
      </div>
    </section>
  );
}
