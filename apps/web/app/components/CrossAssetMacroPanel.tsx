"use client";

import { useEffect, useMemo, useState } from "react";
import type { SecuritySelection } from "./SecurityResearchDrawer";

type Overview = {
  status: "ready" | "partial" | "unavailable";
  reference_phase2_status: "ready" | "partial" | "unavailable";
  as_of: string;
  fund_count: number;
  fund_observed_on: string | null;
  fund_categories: Array<{ name: string; count: number }>;
  macro_indicators: Array<{
    series_code: string;
    name: string;
    observation_period: string;
    observed_on: string;
    available_on: string | null;
    values: Record<string, string | null>;
    availability_scope: string;
  }>;
  macro_events: Array<{
    publish_date: string;
    title: string;
    issuing_org: string;
    data_api: string | null;
    observed_on: string;
  }>;
  broker_month: string | null;
  broker_count: number;
  broker_security_count: number;
  broker_consensus: Array<{
    ts_code: string;
    name: string;
    recommendation_count: number;
    brokers: string[];
  }>;
  futures_contract_count: number;
  futures_observed_on: string | null;
  futures_exchanges: Array<{ name: string; count: number }>;
  futures_near_expiry: Array<{
    ts_code: string;
    name: string;
    exchange: string;
    delist_date: string | null;
    last_delivery_date: string | null;
  }>;
  hk_security_count: number;
  hk_observed_on: string | null;
  hk_markets: Array<{ name: string; count: number }>;
  fx_instrument_count: number;
  fx_observed_on: string | null;
  fx_classes: Array<{ name: string; count: number }>;
  reference_stability: {
    status: "accumulating" | "blocked" | "ready_for_review";
    clean_observation_count: number;
    required_observation_count: number;
    observed_span_days: number;
    required_span_days: number;
    next_stage_locked: boolean;
    schedule: string;
    latest_observation: {
      observed_on: string;
      status: "succeeded" | "partial" | "failed";
      futures_active_count: number;
      hk_listed_count: number;
      fx_instrument_count: number;
      rejected_count: number;
      hard_violation_count: number;
      futures_change_ratio: string | number | null;
      hk_change_ratio: string | number | null;
      fx_change_ratio: string | number | null;
      issue_codes: string[];
    } | null;
  };
  evidence_boundary: string;
};

type BrokerBoard = {
  as_of: string;
  selected_month: string | null;
  available_months: string[];
  available_brokers: string[];
  available_industries: string[];
  total: number;
  limit: number;
  offset: number;
  items: Array<{
    ts_code: string;
    name: string;
    industry: string;
    recommendation_count: number;
    brokers: string[];
    first_observed_on: string;
    sources: string[];
  }>;
  evidence_boundary: string;
};

const BROKER_PAGE_SIZE = 24;

function indicatorValue(item: Overview["macro_indicators"][number] | undefined): string {
  if (!item) return "—";
  if (item.series_code === "CN_GDP") {
    const value = item.values.gdp_yoy;
    return value === null || value === undefined ? "—" : `${Number(value).toFixed(2)}%`;
  }
  const value = item.values.on;
  return value === null || value === undefined ? "—" : `${Number(value).toFixed(3)}%`;
}

function changeValue(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "基线";
  return `${(Number(value) * 100).toFixed(2)}%`;
}

export function CrossAssetMacroPanel({
  onOpenSecurity,
}: {
  onOpenSecurity: (selection: SecuritySelection) => void;
}) {
  const [state, setState] = useState<Overview>();
  const [message, setMessage] = useState("正在读取受控证据");
  const [brokerBoard, setBrokerBoard] = useState<BrokerBoard>();
  const [brokerMonth, setBrokerMonth] = useState("");
  const [brokerFilter, setBrokerFilter] = useState("");
  const [industryFilter, setIndustryFilter] = useState("");
  const [securityQuery, setSecurityQuery] = useState("");
  const [brokerOffset, setBrokerOffset] = useState(0);
  const [brokerBoardMessage, setBrokerBoardMessage] = useState("正在读取完整名单");

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      try {
        const response = await fetch("/api/v1/market/cross-asset/overview", {
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("cross asset unavailable");
        setState((await response.json()) as Overview);
        setMessage("证据已对齐");
      } catch (error) {
        if ((error as Error).name !== "AbortError") setMessage("跨资产证据暂不可用");
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 300_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      limit: String(BROKER_PAGE_SIZE),
      offset: String(brokerOffset),
    });
    if (brokerMonth) params.set("month", brokerMonth);
    if (brokerFilter) params.set("broker", brokerFilter);
    if (industryFilter) params.set("industry", industryFilter);
    if (securityQuery.trim()) params.set("q", securityQuery.trim());
    const load = async () => {
      try {
        const response = await fetch(`/api/v1/market/broker-recommendations?${params}`, {
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("broker board unavailable");
        const payload = (await response.json()) as BrokerBoard;
        setBrokerBoard(payload);
        setBrokerBoardMessage(payload.total ? `已验证 ${payload.total} 只证券` : "当前筛选无可见记录");
      } catch (error) {
        if ((error as Error).name !== "AbortError") setBrokerBoardMessage("完整名单暂不可用");
      }
    };
    void load();
    return () => controller.abort();
  }, [brokerFilter, brokerMonth, brokerOffset, industryFilter, securityQuery]);

  const gdp = state?.macro_indicators.find((item) => item.series_code === "CN_GDP");
  const shibor = state?.macro_indicators.find((item) => item.series_code === "SHIBOR");
  const maxCategory = useMemo(
    () => Math.max(1, ...(state?.fund_categories.map((item) => item.count) ?? [1])),
    [state],
  );

  return (
    <section className="cross-asset-panel" id="cross-asset-macro">
      <header className="cross-asset-header">
        <div><span>CROSS ASSET · MACRO · VERIFIED</span><h2>跨资产与宏观证据</h2><p>场内基金、宏观发布、券商名单与跨市场资产目录的受控证据层</p></div>
        <div><strong>{message}</strong><em>研究截止 {state?.as_of ?? "—"}</em></div>
      </header>

      <div className="cross-asset-kpis">
        <article><span>场内基金基础</span><strong>{state?.fund_count.toLocaleString("zh-CN") ?? "—"}</strong><em>观测日 {state?.fund_observed_on ?? "—"}</em></article>
        <article><span>GDP同比</span><strong>{indicatorValue(gdp)}</strong><em>{gdp?.observation_period ?? "尚无可见期次"}</em></article>
        <article><span>SHIBOR隔夜</span><strong>{indicatorValue(shibor)}</strong><em>{shibor?.observation_period ?? "尚无可见日期"}</em></article>
        <article><span>券商月度金股</span><strong>{state?.broker_security_count ?? "—"}</strong><em>{state?.broker_count ?? 0} 家券商 · {state?.broker_month?.slice(0, 7) ?? "—"}</em></article>
      </div>

      <div className="cross-asset-command-grid">
        <section className="cross-asset-reference-zone">
          <div className="cross-asset-reference-head">
            <div><span>REFERENCE UNIVERSE · PHASE 2</span><strong>跨市场资产目录</strong></div>
            <p><b>{state?.reference_phase2_status === "ready" ? "三类底座就绪" : "底座待补齐"}</b> · 扩展能力保持锁定</p>
          </div>
          <div className="cross-asset-reference-grid">
            <article>
              <header><span>FUTURES CONTRACTS</span><strong>{state?.futures_contract_count.toLocaleString("zh-CN") ?? "—"}</strong><em>当前有效普通合约</em></header>
              <div className="cross-asset-reference-tags">
                {state?.futures_exchanges.map((item) => <span key={item.name}>{item.name}<b>{item.count}</b></span>)}
              </div>
              <div className="cross-asset-expiry">
                <b>未来90日到期观察</b>
                {state?.futures_near_expiry.slice(0, 2).map((item) => <div key={item.ts_code}><span>{item.name}</span><em>{item.exchange} · {item.delist_date ?? "日期未披露"}</em></div>)}
                {(state?.futures_near_expiry.length ?? 0) > 2 && <small>另有 {(state?.futures_near_expiry.length ?? 0) - 2} 项到期观察</small>}
                {!state?.futures_near_expiry.length && <p>研究截止日后90日暂无可见到期合约。</p>}
              </div>
              <footer>观测日 {state?.futures_observed_on ?? "—"}</footer>
            </article>

            <article>
              <header><span>HONG KONG LISTED</span><strong>{state?.hk_security_count.toLocaleString("zh-CN") ?? "—"}</strong><em>当前上市证券</em></header>
              <div className="cross-asset-reference-tags">
                {state?.hk_markets.map((item) => <span key={item.name}>{item.name}<b>{item.count}</b></span>)}
              </div>
              <div className="cross-asset-reference-lock"><b>能力边界</b><p>独立证券目录已就绪；行情、交易日历、复权和AH映射锁定。</p></div>
              <footer>观测日 {state?.hk_observed_on ?? "—"}</footer>
            </article>

            <article>
              <header><span>FXCM INSTRUMENTS</span><strong>{state?.fx_instrument_count.toLocaleString("zh-CN") ?? "—"}</strong><em>海外品种目录</em></header>
              <div className="cross-asset-reference-tags">
                {state?.fx_classes.map((item) => <span key={item.name}>{item.name}<b>{item.count}</b></span>)}
              </div>
              <div className="cross-asset-reference-lock"><b>能力边界</b><p>品种目录已就绪；实时汇率、人民币换算和交易资格锁定。</p></div>
              <footer>观测日 {state?.fx_observed_on ?? "—"}</footer>
            </article>
          </div>
        </section>

        <section className="cross-asset-stability">
          <header>
            <div><span>STABILITY GATE</span><strong>目录稳定性门禁</strong></div>
            <b className={`is-${state?.reference_stability.status ?? "accumulating"}`}>
              {state?.reference_stability.status === "ready_for_review" ? "可人工复核" : state?.reference_stability.status === "blocked" ? "存在阻断" : "样本累计中"}
            </b>
          </header>
          <div className="cross-asset-stability-progress">
            <div><span>连续干净观测</span><strong>{state?.reference_stability.clean_observation_count ?? 0}/{state?.reference_stability.required_observation_count ?? 5}</strong></div>
            <i><b style={{ width: `${Math.min(100, ((state?.reference_stability.clean_observation_count ?? 0) / (state?.reference_stability.required_observation_count ?? 5)) * 100)}%` }} /></i>
            <div><span>观察跨度</span><strong>{state?.reference_stability.observed_span_days ?? 0}/{state?.reference_stability.required_span_days ?? 28}日</strong></div>
          </div>
          <div className="cross-asset-stability-metrics">
            <div><span>期货有效数变化</span><strong>{changeValue(state?.reference_stability.latest_observation?.futures_change_ratio)}</strong></div>
            <div><span>港股上市数变化</span><strong>{changeValue(state?.reference_stability.latest_observation?.hk_change_ratio)}</strong></div>
            <div><span>海外目录变化</span><strong>{changeValue(state?.reference_stability.latest_observation?.fx_change_ratio)}</strong></div>
            <div><span>拒绝 / 硬违规</span><strong>{state?.reference_stability.latest_observation?.rejected_count ?? 0} / {state?.reference_stability.latest_observation?.hard_violation_count ?? 0}</strong></div>
          </div>
          <footer><span>{state?.reference_stability.schedule ?? "周度有界观察"}</span><b>达标后仍需人工批准</b></footer>
        </section>
      </div>

      <div className="cross-asset-evidence-head">
        <div><span>EVIDENCE DETAIL</span><strong>基金、宏观与券商证据</strong></div>
        <p>按研究截止日读取 · 缺失保持空状态</p>
      </div>

      <div className="cross-asset-grid">
        <article>
          <div className="cross-asset-subhead"><span>FUND UNIVERSE</span><strong>场内基金分类</strong></div>
          <div className="cross-asset-bars">
            {state?.fund_categories.map((item) => <div key={item.name}><span>{item.name}</span><i><b style={{ width: `${item.count / maxCategory * 100}%` }} /></i><strong>{item.count}</strong></div>)}
            {!state?.fund_categories.length && <p>尚无通过门禁的场内基金基础数据。</p>}
          </div>
        </article>

        <article>
          <div className="cross-asset-subhead"><span>MACRO CALENDAR</span><strong>未来14日发布日历</strong></div>
          <div className="cross-asset-events">
            {state?.macro_events.slice(0, 7).map((item) => <div key={`${item.publish_date}-${item.title}`}><time>{item.publish_date}</time><span>{item.title}</span><em>{item.issuing_org}</em></div>)}
            {!state?.macro_events.length && <p>当前研究截止日后14日暂无已观测日历；不以推测事件填充。</p>}
          </div>
        </article>

        <article>
          <div className="cross-asset-subhead"><span>BROKER CONSENSUS</span><strong>月度名单交集</strong></div>
          <div className="cross-asset-consensus">
            {state?.broker_consensus.slice(0, 8).map((item, index) => (
              <button key={item.ts_code} type="button" onClick={() => onOpenSecurity({ ts_code: item.ts_code, name: item.name, industry: "待个股证据关联" })}>
                <b>{String(index + 1).padStart(2, "0")}</b><span><strong>{item.name}</strong><em>{item.ts_code} · {item.brokers.slice(0, 3).join(" / ")}</em></span><i>{item.recommendation_count} 家</i>
              </button>
            ))}
            {!state?.broker_consensus.length && <p>当前研究截止日前尚无可见券商月度名单。</p>}
          </div>
        </article>
      </div>
      <section className="broker-board" id="broker-recommendation-board">
        <header className="broker-board-header">
          <div><span>BROKER GOLD LIST · POINT-IN-TIME</span><h3>券商金股完整榜单</h3><p>按首次观测日读取月度名单，支持月份、券商、当前行业与证券筛选</p></div>
          <div><strong>{brokerBoardMessage}</strong><em>研究截止 {brokerBoard?.as_of ?? state?.as_of ?? "—"}</em></div>
        </header>
        <div className="broker-board-filters" aria-label="券商金股筛选条件">
          <label><span>月份</span><select value={brokerMonth || brokerBoard?.selected_month || ""} onChange={(event) => { setBrokerMonth(event.target.value); setBrokerFilter(""); setIndustryFilter(""); setBrokerOffset(0); }}><option value="">最新可见月份</option>{brokerBoard?.available_months.map((month) => <option key={month} value={month}>{month.slice(0, 7)}</option>)}</select></label>
          <label><span>券商</span><select value={brokerFilter} onChange={(event) => { setBrokerFilter(event.target.value); setBrokerOffset(0); }}><option value="">全部券商</option>{brokerBoard?.available_brokers.map((broker) => <option key={broker} value={broker}>{broker}</option>)}</select></label>
          <label><span>当前行业</span><select value={industryFilter} onChange={(event) => { setIndustryFilter(event.target.value); setBrokerOffset(0); }}><option value="">全部行业</option>{brokerBoard?.available_industries.map((industry) => <option key={industry} value={industry}>{industry}</option>)}</select></label>
          <label className="broker-board-search"><span>证券</span><input value={securityQuery} onChange={(event) => { setSecurityQuery(event.target.value); setBrokerOffset(0); }} placeholder="代码 / 名称" /></label>
          <button type="button" onClick={() => { setBrokerMonth(""); setBrokerFilter(""); setIndustryFilter(""); setSecurityQuery(""); setBrokerOffset(0); }}>重置筛选</button>
        </div>
        <div className="broker-board-summary">
          <span>名单月份 <strong>{brokerBoard?.selected_month?.slice(0, 7) ?? "—"}</strong></span>
          <span>筛选结果 <strong>{brokerBoard?.total ?? 0}</strong></span>
          <span>口径 <strong>名单收录，不等于评级</strong></span>
        </div>
        <div className="broker-board-list">
          {brokerBoard?.items.map((item, index) => (
            <button key={item.ts_code} type="button" onClick={() => onOpenSecurity({ ts_code: item.ts_code, name: item.name, industry: item.industry })}>
              <b>{String(brokerOffset + index + 1).padStart(2, "0")}</b>
              <span className="broker-board-security"><strong>{item.name}</strong><em>{item.ts_code} · {item.industry}</em></span>
              <span className="broker-board-brokers"><strong>{item.brokers.slice(0, 4).join(" / ")}</strong><em>{item.brokers.length > 4 ? `另有 ${item.brokers.length - 4} 家` : `首次观测 ${item.first_observed_on}`}</em></span>
              <span className="broker-board-count"><strong>{item.recommendation_count}</strong><em>家券商</em></span>
              <i>查看证据</i>
            </button>
          ))}
          {!brokerBoard?.items.length && <div className="broker-board-empty"><strong>当前条件没有通过时点门禁的名单</strong><p>可调整月份或筛选条件；空状态不代表券商没有推荐。</p></div>}
        </div>
        <nav className="broker-board-pagination" aria-label="券商金股榜单分页">
          <button type="button" disabled={brokerOffset === 0} onClick={() => setBrokerOffset(Math.max(0, brokerOffset - BROKER_PAGE_SIZE))}>上一页</button>
          <span>第 {Math.floor(brokerOffset / BROKER_PAGE_SIZE) + 1} 页 · 共 {Math.max(1, Math.ceil((brokerBoard?.total ?? 0) / BROKER_PAGE_SIZE))} 页</span>
          <button type="button" disabled={brokerOffset + BROKER_PAGE_SIZE >= (brokerBoard?.total ?? 0)} onClick={() => setBrokerOffset(brokerOffset + BROKER_PAGE_SIZE)}>下一页</button>
        </nav>
        <footer>行业采用当前证券主表分类；金股只表示券商月度名单收录，不构成研究评级、目标价、买卖建议或收益预测。</footer>
      </section>
      <footer>{state?.evidence_boundary ?? "跨资产证据未就绪时保持空状态，不生成示例值。"}</footer>
    </section>
  );
}
