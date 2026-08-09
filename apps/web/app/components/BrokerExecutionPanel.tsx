"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { VerifiedTimeSeriesChart, type VerifiedSeries } from "./QuantCharts";

const API = "/api/v1/models/broker-execution";

type Overview = {
  run_id: string | null;
  model_version: string | null;
  status: string | null;
  governance_status: string | null;
  evaluation_start: string | null;
  evaluation_end: string | null;
  initial_capital_cny: string | null;
  target_size: number | null;
  board_lot_size: number | null;
  commission_rate: string | null;
  minimum_commission_cny: string | null;
  slippage_bps: string | null;
  max_participation_rate: string | null;
  daily_row_count: number;
  position_row_count: number;
  source_audit_row_count: number;
  executed_order_count: number;
  blocked_source_count: number;
  source_skip_count: number;
  board_lot_rejection_count: number;
  capacity_limited_buy_count: number;
  cash_limited_buy_count: number;
  capacity_rejection_count: number;
  cash_rejection_count: number;
  path_skip_count: number;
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
  first_trade_date: string | null;
  latest_trade_date: string | null;
  latest_observable_nav: string | null;
  latest_zero_recovery_stress_nav: string | null;
  latest_governed_nav: string | null;
  latest_closing_cash: string | null;
  latest_valuation_status: string | null;
  total_commission_amount: string;
  total_stamp_duty_amount: string;
  total_slippage_cost: string;
  result_boundary: string;
};

type Daily = {
  trade_date: string;
  dividend_cash_received: string;
  buy_gross_amount: string;
  sell_gross_amount: string;
  commission_amount: string;
  stamp_duty_amount: string;
  slippage_cost: string;
  closing_cash: string;
  cash_dividend_receivable: string;
  share_receivable_value: string;
  observable_nav: string;
  zero_recovery_stress_nav: string;
  governed_nav: string | null;
  position_count: number;
  stale_mark_count: number;
  terminal_unresolved_count: number;
  pending_cash_event_count: number;
  pending_share_event_count: number;
  executed_order_count: number;
  rejected_order_count: number;
  valuation_status: "complete" | "stale_mark" | "terminal_unresolved";
};

type Position = {
  ts_code: string;
  name: string;
  acquired_trade_date: string;
  share_quantity: string;
  pending_share_quantity: string;
  mark_status: "observed" | "stale_carried" | "terminal_unresolved";
  last_observed_trade_date: string;
  raw_close_used: string;
  observable_market_value: string;
  stress_market_value: string;
  observable_weight: string | null;
};

type Order = {
  ledger_sequence: number;
  source_type: string;
  source_ledger_status: string;
  ts_code: string;
  name: string;
  side: "BUY" | "SELL";
  requested_share_quantity: string | null;
  executed_share_quantity: string | null;
  raw_open: string | null;
  execution_price: string | null;
  daily_amount_cny: string | null;
  gross_amount: string;
  participation_rate: string | null;
  commission_amount: string;
  stamp_duty_rate: string;
  stamp_duty_amount: string;
  slippage_cost: string;
  cash_delta: string;
  execution_status: string;
  audit_reasons: string[];
};

type CorporateAction = {
  event_key: string;
  ts_code: string;
  name: string;
  acquired_trade_date: string;
  ex_date: string;
  cash_settlement_date: string | null;
  share_settlement_date: string | null;
  entitled_share_quantity: string;
  cash_dividend_per_share: string;
  cash_receivable_amount: string;
  stock_distribution_rate: string;
  pending_share_quantity: string;
  discarded_fractional_share: string;
  accounting_status: string;
};

function money(value: string | null | undefined, digits = 2) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return parsed.toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function percent(value: string | null | undefined, digits = 2) {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return `${(parsed * 100).toFixed(digits)}%`;
}

function compactId(value: string | null | undefined) {
  return value ? `${value.slice(0, 8)}…${value.slice(-4)}` : "—";
}

const statusName: Record<string, string> = {
  executed: "完整成交",
  executed_capacity_limited: "容量限制后成交",
  executed_cash_limited: "现金限制后成交",
  blocked_source_order: "上游规则拒单",
  source_skip: "上游预期跳过",
  rejected_board_lot: "不足一手拒单",
  rejected_capacity_all_or_none: "容量不足拒单",
  rejected_cash: "现金不足拒单",
  skipped_no_position: "账户无持仓跳过",
  skipped_existing_position: "账户已有持仓跳过",
  data_incomplete: "数据不完整",
};

export function BrokerExecutionPanel() {
  const [overview, setOverview] = useState<Overview>();
  const [days, setDays] = useState<Daily[]>([]);
  const [actions, setActions] = useState<CorporateAction[]>([]);
  const [positions, setPositions] = useState<Position[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [selectedDate, setSelectedDate] = useState<string>();
  const [message, setMessage] = useState("正在读取账户执行台账");

  const load = useCallback(async () => {
    try {
      const responses = await Promise.all([
        fetch(`${API}/overview`),
        fetch(`${API}/daily?limit=2000`),
        fetch(`${API}/corporate-actions?limit=200`),
      ]);
      if (responses.some((response) => !response.ok)) {
        throw new Error("broker execution API unavailable");
      }
      const current = (await responses[0].json()) as Overview;
      setOverview(current);
      setDays(((await responses[1].json()) as { items: Daily[] }).items);
      setActions(
        ((await responses[2].json()) as { items: CorporateAction[] }).items,
      );
      setMessage(
        current.readiness_passed
          ? "账户执行约束与会计门槛已通过"
          : current.status === "running"
            ? "账户执行台账正在计算"
            : "账户执行证据尚未就绪",
      );
    } catch {
      setMessage("账户执行接口暂不可用");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const recentDays = useMemo(() => [...days].reverse().slice(0, 24), [days]);
  const series = useMemo<VerifiedSeries[]>(() => {
    if (!overview?.run_id || days.length === 0) return [];
    const version = overview.model_version ?? "jz-broker-execution-v1.6.0";
    return [
      {
        name: "最后可观察账户净值",
        source: "PostgreSQL · broker_execution_daily",
        version,
        points: days.map((item) => ({
          timestamp: item.trade_date,
          value: Number(item.observable_nav),
        })),
      },
      {
        name: "零回收压力账户净值",
        source: "PostgreSQL · broker_execution_daily",
        version,
        points: days.map((item) => ({
          timestamp: item.trade_date,
          value: Number(item.zero_recovery_stress_nav),
        })),
      },
    ];
  }, [days, overview]);

  const openAudit = useCallback(async (tradeDate: string) => {
    setSelectedDate(tradeDate);
    const [positionResponse, orderResponse] = await Promise.all([
      fetch(`${API}/daily/${tradeDate}/positions`),
      fetch(`${API}/daily/${tradeDate}/orders`),
    ]);
    setPositions(
      positionResponse.ok
        ? ((await positionResponse.json()) as { items: Position[] }).items
        : [],
    );
    setOrders(
      orderResponse.ok
        ? ((await orderResponse.json()) as { items: Order[] }).items
        : [],
    );
  }, []);

  const invariantCount =
    (overview?.missing_market_data_count ?? 0) +
    (overview?.negative_cash_day_count ?? 0) +
    (overview?.lot_violation_count ?? 0) +
    (overview?.participation_violation_count ?? 0) +
    (overview?.stamp_duty_violation_count ?? 0) +
    (overview?.accounting_identity_break_count ?? 0);

  return (
    <>
      <section className="terminal-panel governance-batches">
        <div className="module-panel-header">
          <div>
            <span>BROKER EXECUTION SIMULATION · MODEL V1.6</span>
            <h2>参考账户资金、整手、税费、滑点与成交容量总账</h2>
          </div>
          <div className="panel-meta">
            {message} · {compactId(overview?.run_id)}
          </div>
        </div>

        <div className="data-boundary-notice" role="status">
          <strong>
            {overview?.governance_status === "scenario_ready"
              ? "固定规则情景证据就绪"
              : "执行证据尚未就绪"}
          </strong>
          <span>
            {overview?.result_boundary ??
              "仅展示 PostgreSQL 中可追溯的参考账户结果；不是券商成交单、实盘业绩或投资建议。"}
          </span>
        </div>

        <div className="governance-metrics">
          <article>
            <span>参考初始资金</span>
            <strong>¥{money(overview?.initial_capital_cny, 0)}</strong>
          </article>
          <article>
            <span>最新可观察净值</span>
            <strong>¥{money(overview?.latest_observable_nav)}</strong>
          </article>
          <article>
            <span>最新压力净值</span>
            <strong>¥{money(overview?.latest_zero_recovery_stress_nav)}</strong>
          </article>
          <article>
            <span>源订单 / 实际成交</span>
            <strong>
              {overview?.source_audit_row_count?.toLocaleString("zh-CN") ?? "—"} /{" "}
              {overview?.executed_order_count?.toLocaleString("zh-CN") ?? "—"}
            </strong>
          </article>
          <article>
            <span>关键规则违规</span>
            <strong>{invariantCount}</strong>
          </article>
        </div>

        <div className="governance-grid">
          <article className="terminal-panel security-chart-panel">
            <div className="module-panel-header">
              <div>
                <span>ACCOUNT NAV · VERIFIED SERIES</span>
                <h2>真实金额口径双情景账户净值</h2>
              </div>
              <div className="panel-meta">
                {overview?.first_trade_date ?? "—"} 至{" "}
                {overview?.latest_trade_date ?? "—"}
              </div>
            </div>
            <VerifiedTimeSeriesChart
              series={series}
              emptyTitle="暂无已验收账户净值"
              emptyDescription="只有通过资金、整手、税费、容量和会计恒等式检查的 PostgreSQL 台账才会生成曲线。"
            />
            <div className="series-lineage">
              <span>原始价格口径</span>
              <span>买入整手 {overview?.board_lot_size ?? "—"} 股</span>
              <span>滑点 {overview?.slippage_bps ?? "—"} bp</span>
              <span>
                日成交额参与上限 {percent(overview?.max_participation_rate)}
              </span>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>EXECUTION & ACCOUNTING GATE</span>
                <h2>冻结参数与独立验收</h2>
              </div>
              <div className="panel-meta">无调参 · 无 LightGBM 升级</div>
            </div>
            <div className="settings-summary-grid">
              <div>
                <span>佣金 / 单笔最低</span>
                <strong>
                  {percent(overview?.commission_rate, 3)} / ¥
                  {money(overview?.minimum_commission_cny)}
                </strong>
              </div>
              <div>
                <span>累计佣金 / 印花税</span>
                <strong>
                  ¥{money(overview?.total_commission_amount)} / ¥
                  {money(overview?.total_stamp_duty_amount)}
                </strong>
              </div>
              <div>
                <span>滑点机会成本</span>
                <strong>¥{money(overview?.total_slippage_cost)}</strong>
              </div>
              <div>
                <span>不足一手 / 容量 / 现金拒单</span>
                <strong>
                  {overview?.board_lot_rejection_count ?? "—"} /{" "}
                  {overview?.capacity_rejection_count ?? "—"} /{" "}
                  {overview?.cash_rejection_count ?? "—"}
                </strong>
              </div>
              <div>
                <span>路径差异跳过</span>
                <strong>{overview?.path_skip_count ?? "—"} 笔</strong>
              </div>
              <div>
                <span>公司行动入账</span>
                <strong>{overview?.corporate_action_count ?? "—"} 条</strong>
              </div>
              <div>
                <span>终端回收未知日</span>
                <strong>{overview?.terminal_unresolved_day_count ?? "—"} 日</strong>
              </div>
              <div>
                <span>正式治理净值</span>
                <strong>
                  {overview?.governed_nav_complete
                    ? "完整"
                    : "回收未知期间保持为空"}
                </strong>
              </div>
            </div>
          </article>
        </div>

        <div className="module-panel-header">
          <div>
            <span>ACCOUNT DAILY LEDGER</span>
            <h2>最近交易日资金与结算快照</h2>
          </div>
          <div className="panel-meta">
            {days.length.toLocaleString("zh-CN")} 个交易日来自 PostgreSQL
          </div>
        </div>
        <div className="real-table-wrap">
          <table className="real-data-table">
            <thead>
              <tr>
                <th>交易日</th><th>持仓</th><th>期末现金</th><th>可观察净值</th>
                <th>压力净值</th><th>买入 / 卖出</th><th>佣金 / 印花税</th>
                <th>待结算现金 / 股份</th><th>状态</th><th>审计</th>
              </tr>
            </thead>
            <tbody>
              {recentDays.map((item) => (
                <tr key={item.trade_date}>
                  <td>{item.trade_date}</td>
                  <td>{item.position_count}</td>
                  <td>¥{money(item.closing_cash)}</td>
                  <td>¥{money(item.observable_nav)}</td>
                  <td>¥{money(item.zero_recovery_stress_nav)}</td>
                  <td>
                    ¥{money(item.buy_gross_amount)} / ¥{money(item.sell_gross_amount)}
                  </td>
                  <td>
                    ¥{money(item.commission_amount)} / ¥{money(item.stamp_duty_amount)}
                  </td>
                  <td>
                    {item.pending_cash_event_count} / {item.pending_share_event_count}
                  </td>
                  <td>
                    {item.valuation_status === "complete"
                      ? "完整"
                      : item.valuation_status === "stale_mark"
                        ? "最近价标记"
                        : "终端回收未知"}
                  </td>
                  <td>
                    <button
                      type="button"
                      onClick={() => void openAudit(item.trade_date)}
                    >
                      持仓 / 订单
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {selectedDate && (
        <section className="governance-grid">
          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>ACCOUNT POSITIONS</span>
                <h2>{selectedDate} 日末持仓与在途股份</h2>
              </div>
              <div className="panel-meta">{positions.length} 个证券</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>代码 / 名称</th><th>实际股数</th><th>在途股数</th>
                    <th>原始收盘价</th><th>可观察市值</th><th>压力市值</th>
                    <th>权重</th><th>标记状态</th>
                  </tr>
                </thead>
                <tbody>
                  {positions.map((item) => (
                    <tr key={item.ts_code}>
                      <td>{item.ts_code}<br />{item.name}</td>
                      <td>{money(item.share_quantity, 0)}</td>
                      <td>{money(item.pending_share_quantity, 0)}</td>
                      <td>¥{money(item.raw_close_used)}</td>
                      <td>¥{money(item.observable_market_value)}</td>
                      <td>¥{money(item.stress_market_value)}</td>
                      <td>{percent(item.observable_weight)}</td>
                      <td>{item.mark_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>

          <article className="terminal-panel governance-batches">
            <div className="module-panel-header">
              <div>
                <span>ACCOUNT ORDER AUDIT</span>
                <h2>{selectedDate} 股数、价格、费用与容量</h2>
              </div>
              <div className="panel-meta">{orders.length} 条订单证据</div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>序号</th><th>代码 / 名称</th><th>方向</th>
                    <th>请求 / 成交股数</th><th>原始 / 成交价</th><th>成交额</th>
                    <th>参与率</th><th>佣金 / 印花税</th><th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {orders.map((item) => (
                    <tr key={item.ledger_sequence}>
                      <td>{item.ledger_sequence}</td>
                      <td>{item.ts_code}<br />{item.name}</td>
                      <td>{item.side}</td>
                      <td>
                        {money(item.requested_share_quantity, 0)} /{" "}
                        {money(item.executed_share_quantity, 0)}
                      </td>
                      <td>
                        {money(item.raw_open)} / {money(item.execution_price)}
                      </td>
                      <td>¥{money(item.gross_amount)}</td>
                      <td>{percent(item.participation_rate, 4)}</td>
                      <td>
                        ¥{money(item.commission_amount)} / ¥
                        {money(item.stamp_duty_amount)}
                      </td>
                      <td>{statusName[item.execution_status] ?? item.execution_status}</td>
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
          <div>
            <span>CORPORATE ACTION SETTLEMENT</span>
            <h2>除权权益、应收现金与送股上市日审计</h2>
          </div>
          <div className="panel-meta">
            展示最近 {Math.min(actions.length, 40)} 条 · 原始价格不重复复权
          </div>
        </div>
        <div className="real-table-wrap">
          <table className="real-data-table">
            <thead>
              <tr>
                <th>除权日</th><th>代码 / 名称</th><th>权益股数</th>
                <th>现金 / 股</th><th>现金应收</th><th>现金结算</th>
                <th>送股数量</th><th>股份结算</th><th>状态</th>
              </tr>
            </thead>
            <tbody>
              {actions.slice(0, 40).map((item) => (
                <tr key={`${item.event_key}-${item.ts_code}`}>
                  <td>{item.ex_date}</td>
                  <td>{item.ts_code}<br />{item.name}</td>
                  <td>{money(item.entitled_share_quantity, 0)}</td>
                  <td>¥{money(item.cash_dividend_per_share, 4)}</td>
                  <td>¥{money(item.cash_receivable_amount)}</td>
                  <td>{item.cash_settlement_date ?? "不适用"}</td>
                  <td>{money(item.pending_share_quantity, 0)}</td>
                  <td>{item.share_settlement_date ?? "不适用"}</td>
                  <td>{item.accounting_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
