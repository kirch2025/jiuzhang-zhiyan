"use client";

import { useCallback, useEffect, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";

const API = "/api/v1/models/forward-advancement";

type Signal = {
  trade_date: string;
  execution_trade_date: string | null;
  full_input_ready: boolean;
  signal_security_count: number;
  blocking_reasons: string[];
};

type Overview = {
  id: string;
  model_version: string;
  status: "running" | "succeeded" | "failed";
  governance_status: "draft" | "input_ready" | "incomplete";
  stage: string;
  forward_boundary_date: string;
  requested_start: string;
  requested_end: string;
  actual_ready_end: string | null;
  open_trade_day_count: number;
  ready_trade_day_count: number;
  blocked_trade_day_count: number;
  rebalance_signal_count: number;
  ready_rebalance_signal_count: number;
  order_generation_enabled: boolean;
  account_advancement_enabled: boolean;
  readiness_passed: boolean | null;
  daily_bar_ready_days: number;
  factor_ready_days: number;
  frozen_score_ready_days: number;
  price_limit_ready_days: number;
  st_status_ready_days: number;
  tradeability_ready_days: number;
  rebalance_signals: Signal[];
};

type DailyGate = {
  trade_date: string;
  daily_bar_ready: boolean;
  factor_ready: boolean;
  frozen_score_ready: boolean;
  price_limit_ready: boolean;
  st_status_ready: boolean;
  tradeability_ready: boolean;
  full_input_ready: boolean;
  is_rebalance_signal: boolean;
  execution_trade_date: string | null;
  signal_security_count: number;
  blocking_reasons: string[];
};

const reasonNames: Record<string, string> = {
  daily_bar_missing: "行情缺失",
  factor_missing: "因子缺失",
  frozen_score_missing: "冻结评分缺失",
  price_limit_unknown: "涨跌停未知",
  st_status_unknown: "ST 状态未知",
};

function gate(value: boolean) {
  return (
    <span className={value ? "gate-ready" : "gate-blocked"}>
      {value ? "就绪" : "阻断"}
    </span>
  );
}

export function ForwardAdvancementPanel() {
  const [overview, setOverview] = useState<Overview>();
  const [days, setDays] = useState<DailyGate[]>([]);
  const [message, setMessage] = useState("正在读取前瞻推进门禁");
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    try {
      const overviewResponse = await fetch(`${API}/overview`);
      if (!overviewResponse.ok) throw new Error("overview unavailable");
      const current = (await overviewResponse.json()) as Overview;
      const dailyResponse = await fetch(
        `${API}/daily?run_id=${current.id}&limit=60`,
      );
      if (!dailyResponse.ok) throw new Error("daily gate unavailable");
      setOverview(current);
      setDays(
        ((await dailyResponse.json()) as { items: DailyGate[] }).items,
      );
      setMessage(
        current.readiness_passed
          ? "全量输入门禁通过，可进入受控订单推进"
          : "输入证据不完整，订单与账户推进已硬阻断",
      );
    } catch {
      setMessage("尚无可读取的 V1.8 前瞻推进证据");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function recalculate() {
    setRunning(true);
    setMessage("正在重新审计逐日前瞻输入");
    try {
      const response = await authFetch(`${API}/calculate`, { method: "POST" });
      if (!response.ok) throw new Error("calculation unavailable");
      const created = (await response.json()) as { run_id: string };
      for (let attempt = 0; attempt < 20; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 750));
        const stateResponse = await fetch(`${API}/runs/${created.run_id}`);
        if (!stateResponse.ok) continue;
        const state = (await stateResponse.json()) as {
          status: string;
        };
        if (state.status !== "running") break;
      }
      await load();
    } catch {
      setMessage("前瞻门禁审计启动失败，请检查 API 与数据库状态");
    } finally {
      setRunning(false);
    }
  }

  const total = overview?.open_trade_day_count ?? 0;
  const visualRows: Array<{
    label: string;
    value: (item: DailyGate) => boolean;
  }> = [
    { label: "日行情", value: (item) => item.daily_bar_ready },
    { label: "因子", value: (item) => item.factor_ready },
    { label: "冻结评分", value: (item) => item.frozen_score_ready },
    { label: "涨跌停", value: (item) => item.price_limit_ready },
    { label: "ST状态", value: (item) => item.st_status_ready },
    { label: "全门禁", value: (item) => item.full_input_ready },
  ];

  return (
    <section className="terminal-panel governance-batches">
      <div className="module-panel-header">
        <div>
          <span>FORWARD ADVANCEMENT GATE · MODEL V1.8</span>
          <h2>冻结模型增量推进、时间点证据门禁与再平衡续接</h2>
        </div>
        <button
          className="terminal-button secondary"
          type="button"
          disabled={running}
          onClick={() => void recalculate()}
        >
          {running ? "审计中" : "重新审计"}
        </button>
      </div>

      <div className="data-boundary-notice" role="status">
        <strong>
          {overview?.readiness_passed ? "输入门禁通过" : "前瞻推进已阻断"}
        </strong>
        <span>
          {message}。未知 ST 不按非 ST 处理，涨跌停不使用推算值；门禁未通过时
          不生成订单、不推进账户净值。
        </span>
      </div>

      <div className="governance-metrics">
        <article>
          <span>冻结账户边界</span>
          <strong>{overview?.forward_boundary_date ?? "—"}</strong>
        </article>
        <article>
          <span>共同数据终点</span>
          <strong>{overview?.requested_end ?? "—"}</strong>
        </article>
        <article>
          <span>完整就绪交易日</span>
          <strong>
            {overview?.ready_trade_day_count ?? 0}/{total}
          </strong>
        </article>
        <article>
          <span>阻断交易日</span>
          <strong>{overview?.blocked_trade_day_count ?? 0}</strong>
        </article>
        <article>
          <span>续接再平衡信号</span>
          <strong>{overview?.rebalance_signal_count ?? 0}</strong>
        </article>
        <article>
          <span>实际推进终点</span>
          <strong>{overview?.actual_ready_end ?? "—"}</strong>
        </article>
      </div>

      <div className="forward-layer-strip" aria-label="数据层覆盖">
        {[
          ["日行情", overview?.daily_bar_ready_days ?? 0],
          ["因子处理", overview?.factor_ready_days ?? 0],
          ["冻结评分", overview?.frozen_score_ready_days ?? 0],
          ["涨跌停", overview?.price_limit_ready_days ?? 0],
          ["ST 状态", overview?.st_status_ready_days ?? 0],
          ["可交易性", overview?.tradeability_ready_days ?? 0],
        ].map(([label, count]) => (
          <div key={String(label)}>
            <span>{label}</span>
            <strong>
              {count}/{total}
            </strong>
          </div>
        ))}
      </div>

      <article className="forward-readiness-visual" aria-label="逐日输入完整性热力图">
        <div className="module-panel-header">
          <div>
            <span>POINT-IN-TIME READINESS MAP</span>
            <h2>逐日输入完整性热力图</h2>
          </div>
          <div className="panel-meta">绿色就绪 · 红色阻断 · 圆点为再平衡信号</div>
        </div>
        <div className="readiness-heatmap">
          {visualRows.map((row) => (
            <div className="readiness-row" key={row.label}>
              <strong>{row.label}</strong>
              <div>
                {days.map((item) => (
                  <span
                    key={`${row.label}-${item.trade_date}`}
                    data-ready={row.value(item) ? "true" : "false"}
                    data-signal={item.is_rebalance_signal ? "true" : "false"}
                    title={`${item.trade_date} · ${row.label} · ${
                      row.value(item) ? "就绪" : "阻断"
                    }`}
                  />
                ))}
              </div>
            </div>
          ))}
          <div className="readiness-dates">
            <span>{days.at(0)?.trade_date ?? "—"}</span>
            <span>{days.at(-1)?.trade_date ?? "—"}</span>
          </div>
        </div>
      </article>

      <div className="real-table-wrap">
        <table className="real-data-table">
          <thead>
            <tr>
              <th>交易日</th>
              <th>行情</th>
              <th>因子</th>
              <th>冻结评分</th>
              <th>涨跌停</th>
              <th>ST 状态</th>
              <th>全门禁</th>
              <th>再平衡 / 执行</th>
              <th>阻断原因</th>
            </tr>
          </thead>
          <tbody>
            {days.map((item) => (
              <tr key={item.trade_date}>
                <td>{item.trade_date}</td>
                <td>{gate(item.daily_bar_ready)}</td>
                <td>{gate(item.factor_ready)}</td>
                <td>{gate(item.frozen_score_ready)}</td>
                <td>{gate(item.price_limit_ready)}</td>
                <td>{gate(item.st_status_ready)}</td>
                <td>{gate(item.full_input_ready)}</td>
                <td>
                  {item.is_rebalance_signal
                    ? `${item.trade_date} → ${item.execution_trade_date ?? "未知"}`
                    : "—"}
                </td>
                <td>
                  {item.blocking_reasons.length
                    ? item.blocking_reasons
                        .map((reason) => reasonNames[reason] ?? reason)
                        .join("、")
                    : "无"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel-meta forward-gate-footnote">
        运行 {overview?.id ?? "—"} · {overview?.model_version ?? "V1.8"} ·
        模型不调参、不重训、不升级 LightGBM ·
        计划信号：
        {overview?.rebalance_signals.length
          ? overview.rebalance_signals
              .map(
                (item) =>
                  `${item.trade_date}→${item.execution_trade_date ?? "未知"}`,
              )
              .join("；")
          : "无"}
      </div>
    </section>
  );
}
