"use client";

import { useCallback, useEffect, useState } from "react";

import { authFetch } from "./ApplicationAuthGate";
import {
  ManualCashFlowWorkbench,
  type ManualAccountOverview,
} from "./QuantCommandCenter";

const API = "/api/v1/trading/manual-account";

type AccountView = "overview" | "funds" | "manager" | "risk" | "strategies" | "audit";

type PositionRiskManager = {
  as_of: string | null;
  observable_nav_cny: string;
  equity_market_value_cny: string;
  cash_cny: string;
  current_position_rate: string;
  suggested_position_min_rate: string;
  suggested_position_max_rate: string;
  total_position_limit_rate: string;
  single_position_limit_rate: string;
  industry_position_limit_rate: string;
  per_trade_risk_budget_rate: string;
  per_trade_risk_budget_cny: string;
  market_regime: { status: "ready" | "unavailable"; regime_label?: string; trade_date?: string };
  concentrations: {
    single_security_rate: string;
    top3_rate: string;
    largest_industry_code: string;
    largest_industry_name: string;
    largest_industry_rate: string;
  };
  performance_periods: Array<{
    period: "day" | "week" | "month";
    started_on: string;
    ended_on: string;
    fill_count: number;
    realized_pnl_cny: string;
    fee_cny: string;
    soft_gate_override_count: number;
    reconciliation_issue_count: number;
    discipline_score: number;
  }>;
  discipline_policy: { meaning: string };
  automatic_order_allowed: false;
  result_boundary: string;
};

type BrokerReconciliation = {
  statement_line_count: number;
  exact_match_count: number;
  mismatch_count: number;
  unmatched_count: number;
  items: Array<{
    id: string;
    broker_reference: string;
    ts_code: string;
    name: string;
    side: "BUY" | "SELL";
    trade_date: string;
    reconciliation_status: "exact_match" | "mismatch" | "unmatched";
  }>;
  result_boundary: string;
};

const views: Array<{ id: AccountView; label: string; code: string }> = [
  { id: "overview", label: "账户概况", code: "OVERVIEW" },
  { id: "funds", label: "资金管理", code: "CASH FLOW" },
  { id: "manager", label: "仓位与风险管家", code: "POSITION & RISK" },
  { id: "risk", label: "风险偏好", code: "RISK POLICY" },
  { id: "strategies", label: "策略绑定", code: "STRATEGY" },
  { id: "audit", label: "审计记录", code: "AUDIT" },
];

function money(value: string | null | undefined): string {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  if (Math.abs(parsed) >= 1e8) return `¥${(parsed / 1e8).toFixed(2)}亿`;
  if (Math.abs(parsed) >= 1e4) return `¥${(parsed / 1e4).toFixed(2)}万`;
  return `¥${parsed.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}`;
}

function dateTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

export function ManualAccountSettings() {
  const [view, setView] = useState<AccountView>("overview");
  const [fundMode, setFundMode] = useState<"DEPOSIT" | "WITHDRAWAL">("DEPOSIT");
  const [account, setAccount] = useState<ManualAccountOverview>();
  const [reconciliation, setReconciliation] = useState<BrokerReconciliation>();
  const [riskManager, setRiskManager] = useState<PositionRiskManager>();
  const [reconciliationError, setReconciliationError] = useState("");
  const [riskManagerError, setRiskManagerError] = useState("");
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [message, setMessage] = useState("正在读取人工账户权威状态…");
  const [brokerCash, setBrokerCash] = useState("");
  const [brokerAccountReference, setBrokerAccountReference] = useState("");
  const [cashConfirmationBusy, setCashConfirmationBusy] = useState(false);
  const [cashConfirmationMessage, setCashConfirmationMessage] = useState("");
  const [candidateFreezeBusy, setCandidateFreezeBusy] = useState(false);
  const [candidateFreezeMessage, setCandidateFreezeMessage] = useState("");

  const load = useCallback(async () => {
    setState("loading");
    setReconciliationError("");
    setRiskManagerError("");
    try {
      const response = await authFetch(`${API}/overview`);
      const result = (await response.json()) as ManualAccountOverview & { detail?: string };
      if (!response.ok) throw new Error(result.detail ?? "人工账户状态读取失败");
      setAccount(result);

      const [reconciliationOutcome, riskManagerOutcome] = await Promise.allSettled([
        authFetch(`${API}/broker-reconciliation`),
        authFetch(`${API}/position-risk-manager`),
      ]);
      if (reconciliationOutcome.status === "fulfilled") {
        const reconciliationResult = (await reconciliationOutcome.value.json()) as BrokerReconciliation & { detail?: string };
        if (reconciliationOutcome.value.ok) setReconciliation(reconciliationResult);
        else {
          setReconciliation(undefined);
          setReconciliationError(reconciliationResult.detail ?? "券商逐笔对账读取失败");
        }
      } else {
        setReconciliation(undefined);
        setReconciliationError("券商逐笔对账服务暂不可用");
      }
      if (riskManagerOutcome.status === "fulfilled") {
        const riskManagerResult = (await riskManagerOutcome.value.json()) as PositionRiskManager & { detail?: string };
        if (riskManagerOutcome.value.ok) setRiskManager(riskManagerResult);
        else {
          setRiskManager(undefined);
          setRiskManagerError(riskManagerResult.detail ?? "仓位与风险状态读取失败");
        }
      } else {
        setRiskManager(undefined);
        setRiskManagerError("仓位与风险服务暂不可用");
      }
      setState("ready");
      setMessage("人工账户主账本已就绪；子视图按各自接口独立核验");
    } catch (error) {
      setState("error");
      setMessage((error as Error).message);
    }
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, [load]);

  const current = account?.account;

  const confirmBrokerCash = async () => {
    setCashConfirmationBusy(true);
    setCashConfirmationMessage("");
    try {
      const response = await authFetch(`${API}/daily-cash-confirmation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          trade_date: new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Shanghai" }),
          broker_cash_balance_cny: brokerCash,
          broker_account_reference: brokerAccountReference.trim(),
          note: "每日首笔交易前人工核对券商可用资金",
        }),
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string; confirmation_status?: string; difference_cny?: string } | null;
      if (!response.ok) throw new Error(payload?.detail ?? "券商可用资金确认失败");
      setCashConfirmationMessage(
        payload?.confirmation_status === "matched"
          ? "核对一致：今日资金门禁已解锁；发生充值或取现后须重新确认。"
          : `核对不一致：差额 ${money(payload?.difference_cny)}，请先登记真实冲正流水。`,
      );
      await load();
    } catch (error) {
      setCashConfirmationMessage((error as Error).message);
    } finally {
      setCashConfirmationBusy(false);
    }
  };

  const freezeDailyCandidates = async () => {
    setCandidateFreezeBusy(true);
    setCandidateFreezeMessage("");
    try {
      const response = await authFetch(`${API}/daily-candidate-freeze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          trade_date: new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Shanghai" }),
          screener_run_id: null,
        }),
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string; candidate_count?: number; ranking_model?: string } | null;
      if (!response.ok) throw new Error(payload?.detail ?? "今日候选池冻结失败");
      setCandidateFreezeMessage(`今日候选池已冻结：${payload?.candidate_count ?? "—"}只 · ${payload?.ranking_model ?? "模型待核验"}`);
      await load();
    } catch (error) {
      setCandidateFreezeMessage((error as Error).message);
    } finally {
      setCandidateFreezeBusy(false);
    }
  };

  return (
    <div className="manual-settings-console">
      <div className="settings-content-header">
        <div>
          <span className="settings-kicker">MANUAL ACCOUNT · PRIMARY PERFORMANCE</span>
          <h2>实操账户</h2>
          <p>管理以20万元为初始资金、随真实充值取现动态变化的人工实操账户；仓位建议按当前可观察净值计算，系统永不连接券商自动下单。</p>
        </div>
        <span className={`config-badge ${state === "ready" ? "ready" : ""}`}>
          {state === "loading" ? "核验中" : state === "error" ? "状态不可用" : current?.lifecycle_status === "active" ? "人工运行中" : "已初始化"}
        </span>
      </div>

      <nav className="manual-settings-tabs" role="tablist" aria-label="实操账户管理视图">
        {views.map((item) => (
          <button
            className={view === item.id ? "active" : ""}
            key={item.id}
            onClick={() => setView(item.id)}
            role="tab"
            aria-selected={view === item.id}
            type="button"
          >
            <span>{item.code}</span>
            <strong>{item.label}</strong>
          </button>
        ))}
      </nav>

      {state === "error" && <div className="manual-settings-state error">{message}</div>}
      {state === "loading" && <div className="manual-settings-state">{message}</div>}

      {state === "ready" && account && current && view === "overview" && (
        <>
          <section className="manual-settings-kpis">
            <article><span>账户总资产</span><strong>{money(account.observable_nav_cny)}</strong><em>现金 + 权威收盘市值</em></article>
            <article><span>可用现金</span><strong>{money(current.cash_balance_cny)}</strong><em>可用于人工买入</em></article>
            <article><span>投资盈亏</span><strong>{money(account.account_pnl_cny)}</strong><em>已剔除充值与取现</em></article>
            <article><span>持仓证券</span><strong>{account.position_count}</strong><em>{account.fill_count}笔成交记录</em></article>
          </section>
          <section className="manual-settings-grid">
            <article className="settings-card">
              <div className="settings-section-label"><span>ACCOUNT IDENTITY</span><strong>账户身份与边界</strong></div>
              <dl className="manual-account-definition">
                <div><dt>账户名称</dt><dd>{current.account_name}</dd></div>
                <div><dt>启用日期</dt><dd>{current.start_trade_date}</dd></div>
                <div><dt>初始资金</dt><dd>{money(current.initial_capital_cny)}</dd></div>
                <div><dt>绩效口径</dt><dd>{current.performance_primary ? "默认主账户" : "对照账户"}</dd></div>
                <div><dt>研究风控</dt><dd>{current.risk_controls_mode === "advisory" ? "仅预警，需人工确认" : current.risk_controls_mode}</dd></div>
                <div><dt>自动下单</dt><dd className="locked">永久关闭</dd></div>
              </dl>
            </article>
            <article className="settings-card">
              <div className="settings-section-label"><span>CAPITAL RECONCILIATION</span><strong>资金核对</strong></div>
              <dl className="manual-account-definition">
                <div><dt>累计充值</dt><dd>{money(account.deposit_cny)}</dd></div>
                <div><dt>累计取现</dt><dd>{money(account.withdrawal_cny)}</dd></div>
                <div><dt>净外部资金流</dt><dd>{money(account.net_external_cash_flow_cny)}</dd></div>
                <div><dt>已实现盈亏</dt><dd>{money(account.realized_pnl_cny)}</dd></div>
                <div><dt>未实现盈亏</dt><dd>{money(account.unrealized_pnl_cny)}</dd></div>
                <div><dt>自动卖后复盘</dt><dd>{account.completed_review_count}次</dd></div>
              </dl>
            </article>
            <article className="settings-card settings-card-wide">
              <div className="settings-section-label"><span>DAILY EXECUTION LINEAGE</span><strong>当日候选证据</strong></div>
              <dl className="manual-account-definition">
                <div><dt>交易日</dt><dd>{account.daily_candidate_freeze?.trade_date ?? "未冻结"}</dd></div>
                <div><dt>候选数量</dt><dd>{account.daily_candidate_freeze?.candidate_count ?? "—"}</dd></div>
                <div><dt>主排序模型</dt><dd>{account.daily_candidate_freeze?.ranking_model ?? "—"}</dd></div>
                <div><dt>因子日</dt><dd>{account.daily_candidate_freeze?.factor_trade_date ?? "—"}</dd></div>
                <div><dt>信号可用日</dt><dd>{account.daily_candidate_freeze?.signal_available_date ?? "—"}</dd></div>
                <div><dt>冻结时间</dt><dd>{dateTime(account.daily_candidate_freeze?.frozen_at)}</dd></div>
              </dl>
              <div className="manual-daily-freeze-actions">
                <button type="button" onClick={() => void freezeDailyCandidates()} disabled={candidateFreezeBusy || Boolean(account.daily_candidate_freeze?.freeze_id)}>
                  {candidateFreezeBusy ? "正在冻结…" : account.daily_candidate_freeze?.freeze_id ? "今日候选池已冻结" : "冻结今日候选池"}
                </button>
                <span>{candidateFreezeMessage || "每天只冻结一次；池外证券仍可人工研究，但须保留预交易说明。"}</span>
              </div>
            </article>
          </section>
          <section className="settings-card manual-position-register">
            <div className="settings-section-label"><span>POSITION REGISTER</span><strong>当前持仓登记</strong></div>
            {account.positions.length ? (
              <div className="manual-settings-table">
                <div><b>证券</b><b>数量</b><b>取得日</b><b>剩余成本</b><b>权威市值</b></div>
                {account.positions.map((position) => (
                  <div key={position.ts_code}>
                    <span>{position.name}<small>{position.ts_code}</small></span>
                    <span>{position.shares}</span>
                    <span>{position.acquired_trade_date}</span>
                    <span>{money(position.remaining_cost)}</span>
                    <span>{money(position.market_value)}</span>
                  </div>
                ))}
              </div>
            ) : <p className="manual-empty-state">当前没有人工录入持仓；不以研究参考账户或模拟持仓填充。</p>}
          </section>
        </>
      )}

      {state === "ready" && account && current && view === "funds" && (
        <section className="manual-funds-layout">
          <article className="settings-card">
            <div className="settings-section-label"><span>CASH OPERATION</span><strong>登记外部资金变化</strong></div>
            <div className="manual-fund-switch" role="group" aria-label="选择资金操作">
              <button className={fundMode === "DEPOSIT" ? "active" : ""} onClick={() => setFundMode("DEPOSIT")} type="button">充值</button>
              <button className={fundMode === "WITHDRAWAL" ? "active" : ""} onClick={() => setFundMode("WITHDRAWAL")} type="button">取现</button>
            </div>
            <ManualCashFlowWorkbench
              key={fundMode}
              defaultFlowType={fundMode}
              expandedByDefault
              onUpdated={() => void load()}
            />
          </article>
          <aside className="settings-card manual-cash-boundary">
            <div className="settings-section-label"><span>ACCOUNTING BOUNDARY</span><strong>绩效与审计边界</strong></div>
            <strong>{money(current.cash_balance_cny)}</strong>
            <span>当前可用现金</span>
            <p>充值和取现只登记外部券商账户的真实资金变化，不连接银行，不产生付款或转账。</p>
            <p>外部资金流从投资盈亏中剔除；取现不得超过当前可用现金。</p>
          </aside>
          <article className="settings-card manual-daily-cash-confirmation">
            <div className="settings-section-label"><span>DAILY BROKER CASH GATE</span><strong>每日券商可用资金确认</strong></div>
            <p>首笔交易前，将券商端“可用资金”与系统账本逐分核对。该操作不改账；不一致时必须先用有流水号的充值、取现或冲正记录修复。</p>
            <div className="manual-confirmation-grid">
              <label>系统账本现金<input disabled value={current.cash_balance_cny} /></label>
              <label>券商可用资金<input min="0" onChange={(event) => setBrokerCash(event.target.value)} required step="0.01" type="number" value={brokerCash} /></label>
              <label>券商账户参考编号<input maxLength={128} onChange={(event) => setBrokerAccountReference(event.target.value)} placeholder="建议填写脱敏尾号或账户别名" required value={brokerAccountReference} /></label>
              <button disabled={cashConfirmationBusy || !brokerCash || !brokerAccountReference.trim()} onClick={() => void confirmBrokerCash()} type="button">{cashConfirmationBusy ? "核对中" : "确认今日可用资金"}</button>
            </div>
            {cashConfirmationMessage && <div className="manual-settings-message">{cashConfirmationMessage}</div>}
            <div className="manual-policy-note">
              当前状态：{account.daily_cash_confirmation?.valid_for_pretrade ? "已一致确认" : "未解锁"}
              {account.daily_cash_confirmation?.confirmed_at ? ` · ${dateTime(account.daily_cash_confirmation.confirmed_at)}` : ""}
            </div>
          </article>
        </section>
      )}

      {state === "ready" && account && current && riskManager && view === "manager" && (
        <section className="manual-position-manager">
          <div className="manual-manager-hero">
            <article>
              <span>当前总仓位</span>
              <strong>{(Number(riskManager.current_position_rate) * 100).toFixed(1)}%</strong>
              <em>建议区间 {(Number(riskManager.suggested_position_min_rate) * 100).toFixed(0)}%–{(Number(riskManager.suggested_position_max_rate) * 100).toFixed(0)}% · 硬上限 {(Number(riskManager.total_position_limit_rate) * 100).toFixed(0)}%</em>
              <div className="manual-position-track"><i style={{ width: `${Math.min(100, Number(riskManager.current_position_rate) / Number(riskManager.total_position_limit_rate) * 100)}%` }} /></div>
            </article>
            <article>
              <span>单笔风险预算</span>
              <strong>{money(riskManager.per_trade_risk_budget_cny)}</strong>
              <em>净值的 {(Number(riskManager.per_trade_risk_budget_rate) * 100).toFixed(2)}% · 每次预检按真实价格重算</em>
            </article>
            <article>
              <span>市场状态</span>
              <strong>{riskManager.market_regime.regime_label ?? "证据不足"}</strong>
              <em>{riskManager.market_regime.trade_date ?? riskManager.as_of ?? "—"} · 只调仓位建议，不代替人工判断</em>
            </article>
          </div>
          <div className="manual-manager-grid">
            <article className="settings-card">
              <div className="settings-section-label"><span>CONCENTRATION</span><strong>集中度体检</strong></div>
              <div className="manual-concentration-list">
                <div><span>最大单券</span><strong>{(Number(riskManager.concentrations.single_security_rate) * 100).toFixed(1)}%</strong><em>建议上限 {(Number(riskManager.single_position_limit_rate) * 100).toFixed(0)}%</em></div>
                <div><span>最大行业</span><strong>{(Number(riskManager.concentrations.largest_industry_rate) * 100).toFixed(1)}%</strong><em>{riskManager.concentrations.largest_industry_name} · 建议上限 {(Number(riskManager.industry_position_limit_rate) * 100).toFixed(0)}%</em></div>
                <div><span>前三大持仓</span><strong>{(Number(riskManager.concentrations.top3_rate) * 100).toFixed(1)}%</strong><em>用于识别名义分散、实际集中的组合</em></div>
                <div><span>可用现金</span><strong>{money(riskManager.cash_cny)}</strong><em>不使用杠杆，不自动补仓</em></div>
              </div>
            </article>
            <article className="settings-card">
              <div className="settings-section-label"><span>DECISION RULES</span><strong>生存优先的执行口径</strong></div>
              <div className="manual-hard-rule-list">
                <span>单笔建议数量由风险预算、现金、总仓、单券、行业五项约束共同决定</span>
                <span>硬门禁严格执行；软预警可人工覆盖，但必须填写理由并进入审计</span>
                <span>市场状态只改变建议区间，不修改候选排名，不产生买卖指令</span>
                <span>盈利不是纪律分；纪律只评价是否按既定流程执行与对账</span>
              </div>
            </article>
          </div>
          <article className="settings-card manual-performance-review">
            <div className="settings-section-label"><span>PERFORMANCE & DISCIPLINE</span><strong>日 / 周 / 月绩效与纪律复盘</strong></div>
            <div className="manual-performance-periods">
              {riskManager.performance_periods.map((period) => (
                <article key={period.period}>
                  <header><span>{period.period === "day" ? "今日" : period.period === "week" ? "本周" : "本月"}</span><strong>{period.discipline_score}分</strong></header>
                  <div><span>已实现盈亏</span><b>{money(period.realized_pnl_cny)}</b></div>
                  <div><span>费用</span><b>{money(period.fee_cny)}</b></div>
                  <div><span>成交</span><b>{period.fill_count}笔</b></div>
                  <div><span>软预警覆盖</span><b>{period.soft_gate_override_count}次</b></div>
                  <div><span>对账问题</span><b>{period.reconciliation_issue_count}项</b></div>
                  <em>{period.started_on} 至 {period.ended_on}</em>
                </article>
              ))}
            </div>
            <p className="manual-policy-note">{riskManager.discipline_policy.meaning} {riskManager.result_boundary}</p>
          </article>
        </section>
      )}

      {state === "ready" && account && current && !riskManager && view === "manager" && (
        <div className="manual-settings-state error">
          {riskManagerError || "仓位与风险服务暂不可用"}；账户概况与资金账本不受影响，请刷新后重试。
        </div>
      )}

      {state === "ready" && account && current && view === "risk" && (
        <section className="manual-risk-grid">
          <article className="settings-card">
            <div className="settings-section-label"><span>ADVISORY POLICY</span><strong>研究预警，不阻止人工决策</strong></div>
            <div className="manual-policy-list">
              <div><span>建议总仓位</span><strong>{Number(current.total_position_limit_rate) * 100}%</strong><em>超过后要求填写人工确认理由</em></div>
              <div><span>建议单券仓位</span><strong>{Number(current.single_position_limit_rate) * 100}%</strong><em>超过后要求填写人工确认理由</em></div>
              <div><span>建议持仓数量</span><strong>{current.maximum_holding_count}只</strong><em>超过后要求填写人工确认理由</em></div>
              <div><span>建议观察时段</span><strong>双窗口</strong><em>09:40–10:30 / 13:30–14:30</em></div>
            </div>
            <p className="manual-policy-note">本阶段阈值是版本化研究基线，只读展示；修改必须形成新版本，避免事后改规则污染绩效。</p>
          </article>
          <article className="settings-card">
            <div className="settings-section-label"><span>HARD INVARIANTS</span><strong>交易所与账户账务硬约束</strong></div>
            <div className="manual-hard-rule-list">
              {[
                "权威交易日历与账户启用日",
                "证券主数据存在且当日未停牌",
                "买入100股整数倍与成交价格边界",
                "可用现金、真实持仓与T+1可卖数量",
                "自动下单、杠杆与融券永久关闭",
              ].map((rule) => <span key={rule}>{rule}</span>)}
            </div>
          </article>
        </section>
      )}

      {state === "ready" && account && view === "strategies" && (
        <section className="settings-card manual-strategy-register">
          <div className="settings-section-label"><span>FROZEN STRATEGY BINDINGS</span><strong>多周期策略绑定</strong></div>
          <div className="manual-settings-table strategies">
            <div><b>策略</b><b>周期</b><b>版本</b><b>配置状态</b><b>账户分配</b></div>
            {account.strategies.map((strategy) => (
              <div key={strategy.strategy_code}>
                <span>{strategy.strategy_name}<small>{strategy.strategy_code}</small></span>
                <span>{strategy.horizon_profile}</span>
                <span>{strategy.version}</span>
                <span className={strategy.activation_status === "active_observation" ? "ready" : "muted"}>{strategy.activation_status === "active_observation" ? "启用观察" : "已初始化停用"}</span>
                <span>{(Number(strategy.allocation_limit_rate) * 100).toFixed(0)}%</span>
              </div>
            ))}
          </div>
          <p className="manual-policy-note">策略绑定只读并保留配置指纹；不得根据已发生盈亏临时切换解释口径。</p>
        </section>
      )}

      {state === "ready" && account && view === "audit" && (
        <section className="manual-settings-grid audit">
          <article className="settings-card">
            <div className="settings-section-label"><span>LEDGER SUMMARY</span><strong>追加式证据摘要</strong></div>
            <dl className="manual-account-definition">
              <div><dt>资金流水</dt><dd>{account.cash_flow_count}条</dd></div>
              <div><dt>成交回报</dt><dd>{account.fill_count}条</dd></div>
              <div><dt>闭合周期</dt><dd>{account.closed_episode_count}个</dd></div>
              <div><dt>完成复盘</dt><dd>{account.completed_review_count}次</dd></div>
              <div><dt>券商单据</dt><dd>{reconciliation?.statement_line_count ?? 0}条</dd></div>
              <div><dt>精确匹配</dt><dd>{reconciliation?.exact_match_count ?? 0}条</dd></div>
              <div><dt>差异/未匹配</dt><dd>{(reconciliation?.mismatch_count ?? 0) + (reconciliation?.unmatched_count ?? 0)}条</dd></div>
            </dl>
          </article>
          <article className="settings-card">
            <div className="settings-section-label"><span>RECENT CASH FLOW</span><strong>最近资金流水</strong></div>
            {account.recent_cash_flows.length ? (
              <div className="manual-flow-list">
                {account.recent_cash_flows.map((flow) => (
                  <div key={flow.id}>
                    <i data-type={flow.flow_type} />
                    <span><strong>{flow.flow_type === "DEPOSIT" ? "充值" : "取现"}</strong><small>{dateTime(flow.occurred_at)}</small></span>
                    <b>{flow.flow_type === "DEPOSIT" ? "+" : "-"}{money(flow.amount_cny)}</b>
                    <em>余额 {money(flow.cash_balance_after_cny)}</em>
                  </div>
                ))}
              </div>
            ) : <p className="manual-empty-state">尚无充值或取现记录。</p>}
          </article>
          <article className="settings-card">
            <div className="settings-section-label"><span>BROKER RECONCILIATION</span><strong>券商逐笔成交核对</strong></div>
            {reconciliationError && <p className="manual-settings-state error">{reconciliationError}；不影响主账本读取。</p>}
            {reconciliation?.items.length ? (
              <div className="manual-flow-list">
                {reconciliation.items.slice(0, 6).map((item) => (
                  <div key={item.id}>
                    <i data-type={item.side === "BUY" ? "DEPOSIT" : "WITHDRAWAL"} />
                    <span><strong>{item.name}</strong><small>{item.ts_code} · {item.trade_date}</small></span>
                    <b>{item.side === "BUY" ? "买入" : "卖出"}</b>
                    <em>{item.reconciliation_status === "exact_match" ? "精确匹配" : item.reconciliation_status === "mismatch" ? "存在差异" : "未匹配成交"}</em>
                  </div>
                ))}
              </div>
            ) : <p className="manual-empty-state">尚无真实成交，不创建演练对账记录；首笔券商成交后逐笔登记。</p>}
            <p className="manual-policy-note">{reconciliation?.result_boundary ?? "只核对真实券商成交单，不连接券商或自动交易。"}</p>
          </article>
          <p className="manual-settings-message">{message}。完整的平台级事件仍可在“安全审计”TAB中按资源和操作人追溯。</p>
        </section>
      )}
    </div>
  );
}
