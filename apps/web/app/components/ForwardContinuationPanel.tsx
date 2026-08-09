"use client";

import { useCallback, useEffect, useState } from "react";

const API =
  "/api/v1/models/forward-advancement/overview";

type ShadowSummary = {
  id: string;
  status: string;
  governance_status: string;
  signal_count: number;
  constituent_row_count: number;
  order_row_count: number;
  executed_buy_count: number;
  executed_sell_count: number;
  blocked_buy_count: number;
  blocked_sell_count: number;
  missing_snapshot_count: number;
  illegal_execution_count: number;
  readiness_passed: boolean | null;
};

type AccountSummary = {
  id: string;
  parent_broker_run_id: string;
  forward_shadow_run_id: string;
  status: string;
  governance_status: string;
  evaluation_start: string;
  evaluation_end: string;
  daily_row_count: number;
  source_audit_row_count: number;
  executed_order_count: number;
  blocked_source_count: number;
  corporate_action_count: number;
  missing_market_data_count: number;
  negative_cash_day_count: number;
  lot_violation_count: number;
  participation_violation_count: number;
  stamp_duty_violation_count: number;
  accounting_identity_break_count: number;
  terminal_unresolved_day_count: number;
  governed_nav_complete: boolean | null;
  readiness_passed: boolean | null;
  closing_cash: string | null;
  observable_nav: string | null;
  zero_recovery_stress_nav: string | null;
  governed_nav: string | null;
  position_count: number | null;
};

type Overview = {
  readiness_passed: boolean | null;
  shadow: ShadowSummary | null;
  account: AccountSummary | null;
};

function amount(value: string | null) {
  if (value === null) return "—";
  return new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "CNY",
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function status(value: boolean | null) {
  return (
    <span className={value ? "gate-ready" : "gate-blocked"}>
      {value ? "通过" : "阻断"}
    </span>
  );
}

export function ForwardContinuationPanel() {
  const [overview, setOverview] = useState<Overview>();
  const [message, setMessage] = useState("正在读取影子订单与账户延伸证据");

  const load = useCallback(async () => {
    try {
      const response = await fetch(API);
      if (!response.ok) throw new Error("overview unavailable");
      const current = (await response.json()) as Overview;
      setOverview(current);
      setMessage(
        current.account?.readiness_passed
          ? "冻结信号、交易门禁与原账户结算引擎已形成完整增量链路"
          : "账户延伸尚未通过，系统保持只读并禁止任何实盘声明",
      );
    } catch {
      setMessage("暂无可读取的 V1.8 影子订单与账户延伸证据");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external request resolves.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const shadow = overview?.shadow;
  const account = overview?.account;
  const violations = account
    ? account.missing_market_data_count +
      account.negative_cash_day_count +
      account.lot_violation_count +
      account.participation_violation_count +
      account.stamp_duty_violation_count +
      account.accounting_identity_break_count
    : 0;

  return (
    <section className="terminal-panel governance-batches">
      <div className="module-panel-header">
        <div>
          <span>FORWARD SHADOW &amp; ACCOUNT · MODEL V1.8-B</span>
          <h2>冻结信号影子订单、真实交易约束与参考账户增量结算</h2>
        </div>
        <div className="panel-meta">只读研究环境 · 不调参 · 不重训 · 不升级 LightGBM</div>
      </div>

      <div className="data-boundary-notice" role="status">
        <strong>
          {account?.readiness_passed ? "账户延伸门禁通过" : "账户延伸保持阻断"}
        </strong>
        <span>
          {message}。可观察净值与退市零回收压力净值分列，受治理净值在退市遗留仓位处置前保持空值。
        </span>
      </div>

      <div className="governance-metrics">
        <article>
          <span>输入门禁</span>
          <strong>{status(overview?.readiness_passed ?? null)}</strong>
        </article>
        <article>
          <span>影子信号</span>
          <strong>{shadow?.signal_count ?? 0}</strong>
        </article>
        <article>
          <span>源订单审计</span>
          <strong>{account?.source_audit_row_count ?? 0}</strong>
        </article>
        <article>
          <span>账户成交</span>
          <strong>{account?.executed_order_count ?? 0}</strong>
        </article>
        <article>
          <span>规则违规</span>
          <strong>{violations}</strong>
        </article>
        <article>
          <span>账户延伸</span>
          <strong>{status(account?.readiness_passed ?? null)}</strong>
        </article>
      </div>

      <div className="real-table-wrap">
        <table className="real-data-table">
          <thead>
            <tr>
              <th>证据层</th>
              <th>区间 / 信号</th>
              <th>通过 / 成交</th>
              <th>阻断</th>
              <th>完整性</th>
              <th>治理状态</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>影子订单</td>
              <td>{shadow?.signal_count ?? 0} 个再平衡信号</td>
              <td>
                买 {shadow?.executed_buy_count ?? 0} / 卖{" "}
                {shadow?.executed_sell_count ?? 0}
              </td>
              <td>
                买 {shadow?.blocked_buy_count ?? 0} / 卖{" "}
                {shadow?.blocked_sell_count ?? 0}
              </td>
              <td>
                缺失 {shadow?.missing_snapshot_count ?? 0} / 非法{" "}
                {shadow?.illegal_execution_count ?? 0}
              </td>
              <td>{shadow?.governance_status ?? "—"}</td>
            </tr>
            <tr>
              <td>参考账户</td>
              <td>
                {account
                  ? `${account.evaluation_start} → ${account.evaluation_end}`
                  : "—"}
              </td>
              <td>{account?.executed_order_count ?? 0} 笔</td>
              <td>{account?.blocked_source_count ?? 0} 笔源订单</td>
              <td>{account?.daily_row_count ?? 0} 个交易日</td>
              <td>{account?.governance_status ?? "—"}</td>
            </tr>
            <tr>
              <td>期末估值</td>
              <td>{account?.position_count ?? 0} 个账户仓位</td>
              <td>{amount(account?.observable_nav ?? null)}</td>
              <td>
                退市未处置 {account?.terminal_unresolved_day_count ?? 0} 日
              </td>
              <td>
                零回收压力 {amount(account?.zero_recovery_stress_nav ?? null)}
              </td>
              <td>{account?.governed_nav === null ? "受治理净值留空" : amount(account?.governed_nav ?? null)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="panel-meta forward-gate-footnote">
        影子运行 {shadow?.id ?? "—"} · 账户运行 {account?.id ?? "—"} ·
        公司行动 {account?.corporate_action_count ?? 0} 条 · 期末现金{" "}
        {amount(account?.closing_cash ?? null)}
      </div>
    </section>
  );
}
