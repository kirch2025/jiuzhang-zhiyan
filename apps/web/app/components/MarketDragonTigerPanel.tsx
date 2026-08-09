"use client";

import { useEffect, useMemo, useState } from "react";
import type { SecuritySelection } from "./SecurityResearchDrawer";

const API_BASE = "/api/v1";

type DragonWindow = 1 | 5 | 20;

type DragonTigerIndustry = {
  industry_code: string | null;
  industry_name: string;
  event_count: number;
  security_count: number;
  net_amount: string;
  institutional_net_amount: string;
  net_buy_count: number;
  net_sell_count: number;
  latest_trade_date: string;
};

type DragonTigerEvent = {
  ts_code: string;
  name: string;
  trade_date: string;
  industry_name: string;
  close: string | null;
  pct_change: string | null;
  turnover_rate: string | null;
  amount: string | null;
  l_sell: string | null;
  l_buy: string | null;
  net_amount: string | null;
  net_rate: string | null;
  reasons: string[];
  reason_count: number;
  seat_count: number;
  institutional_net_amount: string;
  daily_value_conflict: boolean;
  source: string;
};

type DragonTigerSeat = {
  trade_date: string;
  exalter: string;
  side: "buy" | "sell";
  buy_amount: string | null;
  buy_rate: string | null;
  sell_amount: string | null;
  sell_rate: string | null;
  net_buy: string | null;
  reason: string | null;
  is_institutional: boolean;
  source: string;
};

type DragonTigerOutcome = {
  horizon: 1 | 3 | 5;
  eligible_event_count: number;
  mature_sample_count: number;
  unavailable_count: number;
  positive_count: number;
  average_return: string | null;
  median_return: string | null;
  positive_ratio: string | null;
};

type DragonTigerAnalytics = {
  analysis_window: 20;
  trade_dates: string[];
  market_data_as_of: string | null;
  adjusted_price_coverage_ratio: string;
  institutional_alignment: {
    eligible_event_count: number;
    aligned_event_count: number;
    alignment_ratio: string | null;
  };
  outcomes: DragonTigerOutcome[];
  repeated_securities: Array<{
    ts_code: string;
    name: string;
    industry_name: string;
    event_day_count: number;
    longest_streak: number;
    latest_trade_date: string;
    cumulative_net_amount: string;
    institutional_net_amount: string;
    mature_t5_count: number;
    average_t5_return: string | null;
  }>;
  industry_trends: Array<{
    industry_name: string;
    recent_event_count: number;
    previous_event_count: number;
    recent_net_amount: string;
    previous_net_amount: string;
    net_amount_change: string;
    direction: "increase" | "decrease" | "unchanged";
  }>;
  active_seats: Array<{
    exalter: string;
    appearance_count: number;
    security_day_count: number;
    security_count: number;
    buy_appearance_count: number;
    sell_appearance_count: number;
  }>;
  evidence_boundary: string;
};

type DragonTigerState = {
  as_of: string;
  start_date: string;
  window: DragonWindow;
  trade_dates: string[];
  availability_scope: "post_close";
  classification_source: "SW2021";
  market_latest_trade_date: string | null;
  freshness_status: "updated" | "not_synced" | "provider_pending" | "syncing" | "sync_failed";
  freshness_message: string;
  latest_batch_completed_at: string | null;
  sources: string[];
  source_batch_ids: string[];
  industry_coverage_ratio: string;
  event_returned_count: number;
  events_truncated: boolean;
  warnings: string[];
  selected_industry: string | null;
  selected_ts_code: string | null;
  summary: {
    event_count: number;
    security_count: number;
    industry_count: number;
    net_amount: string;
    institutional_net_amount: string;
    institutional_security_count: number;
    industry_matched_count: number;
    industry_unmatched_count: number;
  };
  industries: DragonTigerIndustry[];
  events: DragonTigerEvent[];
  seats: DragonTigerSeat[];
  analytics: DragonTigerAnalytics;
  evidence_boundary: string;
};

function money(value: string | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const parsed = Number(value);
  const absolute = Math.abs(parsed);
  if (absolute >= 1e8) return `${parsed < 0 ? "-" : ""}${(absolute / 1e8).toFixed(2)}亿`;
  if (absolute >= 1e4) return `${parsed < 0 ? "-" : ""}${(absolute / 1e4).toFixed(2)}万`;
  return parsed.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

function percent(value: string | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const parsed = Number(value);
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

function ratioPercent(value: string | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const parsed = Number(value) * 100;
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

function sharePercent(value: string | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function direction(value: string | null | undefined): string {
  const parsed = Number(value);
  return parsed > 0 ? "up" : parsed < 0 ? "down" : "flat";
}

function completedAt(value: string | null): string {
  if (!value) return "批次完成时间待核验";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}

export function MarketDragonTigerPanel({
  onOpenSecurity,
}: {
  onOpenSecurity: (selection: SecuritySelection) => void;
}) {
  const [windowSize, setWindowSize] = useState<DragonWindow>(1);
  const [industry, setIndustry] = useState("");
  const [selectedCode, setSelectedCode] = useState("");
  const [state, setState] = useState<DragonTigerState>();
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("正在读取收盘后龙虎榜证据");

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      setLoading(true);
      const params = new URLSearchParams({ window: String(windowSize) });
      if (industry) params.set("industry", industry);
      if (selectedCode) params.set("ts_code", selectedCode);
      try {
        const response = await fetch(`${API_BASE}/market/dragon-tiger?${params}`, {
          signal: controller.signal,
          cache: "no-store",
        });
        if (!response.ok) throw new Error("龙虎榜证据暂不可用");
        const next = (await response.json()) as DragonTigerState;
        setState(next);
        const selectedStillVisible = next.events.some((item) => item.ts_code === selectedCode);
        if (!selectedStillVisible && next.events[0]) setSelectedCode(next.events[0].ts_code);
        setMessage(
          next.freshness_status === "updated"
            ? (next.events.length ? "收盘后权威榜单已加载" : "当前筛选下没有龙虎榜记录")
            : next.freshness_message,
        );
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setMessage((error as Error).message);
        }
      } finally {
        setLoading(false);
      }
    };
    void load();
    return () => controller.abort();
  }, [industry, selectedCode, windowSize]);

  const maxIndustryNet = useMemo(
    () => Math.max(1, ...(state?.industries.map((item) => Math.abs(Number(item.net_amount))) ?? [1])),
    [state],
  );
  const selectedEvent = state?.events.find((item) => item.ts_code === selectedCode);
  const coverage = Number(state?.industry_coverage_ratio ?? 0) * 100;

  function chooseIndustry(next: string) {
    setIndustry(next);
    setSelectedCode("");
  }

  return (
    <article className="terminal-panel market-dragon-panel" id="dragon-tiger-radar">
      <div className="terminal-panel-header cockpit-panel-header market-dragon-header">
        <div>
          <span>DRAGON TIGER RADAR · POST-CLOSE</span>
          <h2>龙虎榜行业雷达</h2>
          <p>榜单金额按证券日去重，行业采用事件日有效的SW2021历史成员关系。</p>
        </div>
        <div className={`market-dragon-authority freshness-${state?.freshness_status ?? "not_synced"}`}>
          <span>收盘后证据</span>
          <strong>{state?.as_of ?? "等待数据日"}</strong>
          <em>{message}</em>
        </div>
      </div>

      <div className="market-dragon-toolbar">
        <div className="market-dragon-window" aria-label="龙虎榜观察窗口">
          {([1, 5, 20] as DragonWindow[]).map((item) => (
            <button
              className={windowSize === item ? "active" : ""}
              key={item}
              type="button"
              onClick={() => { setWindowSize(item); setSelectedCode(""); }}
            >
              {item === 1 ? "最新交易日" : `近${item}个交易日`}
            </button>
          ))}
        </div>
        <label>
          <span>行业筛选</span>
          <select value={industry} onChange={(event) => chooseIndustry(event.target.value)}>
            <option value="">全部行业</option>
            {state?.industries.map((item) => (
              <option key={item.industry_name} value={item.industry_name}>{item.industry_name}</option>
            ))}
          </select>
        </label>
        {industry && <button className="market-dragon-reset" type="button" onClick={() => chooseIndustry("")}>清除行业</button>}
      </div>

      <div className="market-dragon-kpis">
        <div><span>证券日 / 证券</span><strong>{state ? `${state.summary.event_count} / ${state.summary.security_count}` : "—"}</strong><em>多原因已合并</em></div>
        <div><span>榜单净额</span><strong className={direction(state?.summary.net_amount)}>{money(state?.summary.net_amount)}</strong><em>不与席位二次相加</em></div>
        <div><span>机构专用净额</span><strong className={direction(state?.summary.institutional_net_amount)}>{money(state?.summary.institutional_net_amount)}</strong><em>{state?.summary.institutional_security_count ?? 0}只证券出现机构专用席位</em></div>
        <div><span>行业时点覆盖</span><strong>{state ? `${coverage.toFixed(1)}%` : "—"}</strong><em>{state?.summary.industry_unmatched_count ?? 0}个证券日待核验</em></div>
      </div>

      <div className="market-dragon-body">
        <section className="market-dragon-industries" aria-label="龙虎榜行业排名">
          <div className="market-dragon-subhead"><span>INDUSTRY RANKING</span><strong>行业净额绝对值排序</strong></div>
          <button className={!industry ? "selected" : ""} type="button" onClick={() => chooseIndustry("")}>
            <span>ALL</span><div><strong>全部行业</strong><em>{state?.summary.event_count ?? 0}个证券日</em></div><b>{money(state?.summary.net_amount)}</b>
          </button>
          {state?.industries.slice(0, 14).map((item, index) => (
            <button className={industry === item.industry_name ? "selected" : ""} type="button" key={item.industry_name} onClick={() => chooseIndustry(item.industry_name)}>
              <span>{String(index + 1).padStart(2, "0")}</span>
              <div>
                <strong>{item.industry_name}</strong>
                <i><b className={direction(item.net_amount)} style={{ width: `${Math.max(3, Math.abs(Number(item.net_amount)) / maxIndustryNet * 100)}%` }} /></i>
                <em>{item.security_count}只 · 净买{item.net_buy_count} / 净卖{item.net_sell_count}</em>
              </div>
              <b className={direction(item.net_amount)}>{money(item.net_amount)}</b>
            </button>
          ))}
        </section>

        <section className="market-dragon-events" aria-label="龙虎榜证券列表">
          <div className="market-dragon-subhead"><span>SECURITY EVENTS</span><strong>{industry || "全部行业"}上榜证券</strong><em>{loading ? "读取中" : `显示${state?.event_returned_count ?? 0}/${state?.summary.event_count ?? 0}条`}</em></div>
          <div className="market-dragon-event-list">
            {state?.events.map((item) => (
              <div className={`${selectedCode === item.ts_code ? "selected" : ""} ${item.daily_value_conflict ? "conflict" : ""}`} key={`${item.trade_date}-${item.ts_code}`}>
                <span className="market-dragon-date">{item.trade_date.slice(5)}</span>
                <button className="market-dragon-stock" type="button" onClick={() => onOpenSecurity({ ts_code: item.ts_code, name: item.name, industry: item.industry_name })}>
                  <strong>{item.name}</strong><em>{item.ts_code} · {item.industry_name}</em>
                </button>
                <span className={direction(item.pct_change)}>{percent(item.pct_change)}</span>
                <span><em>榜单净额</em><strong className={direction(item.net_amount)}>{money(item.net_amount)}</strong></span>
                <span><em>机构专用</em><strong className={direction(item.institutional_net_amount)}>{money(item.institutional_net_amount)}</strong></span>
                <span className="market-dragon-reason" title={item.reasons.join("；")}>{item.reasons.join("；")}</span>
                <button className="market-dragon-seat-button" type="button" onClick={() => setSelectedCode(item.ts_code)}>席位 {item.seat_count}</button>
              </div>
            ))}
            {!state?.events.length && !loading && <p className="market-dragon-empty">当前窗口和行业下没有通过质量门禁的上榜记录。</p>}
          </div>
        </section>
      </div>

      <section className="market-dragon-analytics" id="dragon-tiger-analytics" aria-label="龙虎榜二阶段结构与后验分析">
        <div className="market-dragon-analysis-header">
          <div>
            <span>PHASE II · STRUCTURE &amp; POST-EVENT</span>
            <h3>结构共振与后验观察</h3>
            <p>固定近20个已发布榜单日；只陈述成熟样本和公开席位原文。</p>
          </div>
          <div>
            <span>复权价格覆盖</span>
            <strong>{state ? sharePercent(state.analytics.adjusted_price_coverage_ratio) : "—"}</strong>
            <em>行情截止 {state?.analytics.market_data_as_of ?? "待核验"}</em>
          </div>
        </div>

        <div className="market-dragon-outcomes">
          <article>
            <span>机构方向一致性</span>
            <strong>{sharePercent(state?.analytics.institutional_alignment.alignment_ratio)}</strong>
            <em>{state?.analytics.institutional_alignment.aligned_event_count ?? 0}/{state?.analytics.institutional_alignment.eligible_event_count ?? 0}个可比证券日</em>
          </article>
          {state?.analytics.outcomes.map((item) => (
            <article key={item.horizon}>
              <span>T+{item.horizon} 后验平均 / 中位</span>
              <strong className={direction(item.average_return)}>{ratioPercent(item.average_return)} <i>/ {ratioPercent(item.median_return)}</i></strong>
              <em>成熟{item.mature_sample_count} · 上涨{sharePercent(item.positive_ratio)}</em>
            </article>
          ))}
        </div>

        <div className="market-dragon-analysis-grid">
          <article className="market-dragon-trends">
            <div className="market-dragon-subhead"><span>INDUSTRY DELTA</span><strong>近5日对前5日净额变化</strong></div>
            {state?.analytics.industry_trends.slice(0, 9).map((item, index) => (
              <div key={item.industry_name}>
                <span>{String(index + 1).padStart(2, "0")}</span>
                <strong>{item.industry_name}</strong>
                <em>近5日{money(item.recent_net_amount)} · {item.recent_event_count}个证券日</em>
                <b className={direction(item.net_amount_change)}>{money(item.net_amount_change)}</b>
              </div>
            ))}
          </article>

          <article className="market-dragon-repeats">
            <div className="market-dragon-subhead"><span>REPEAT APPEARANCE</span><strong>重复上榜观察</strong></div>
            {state?.analytics.repeated_securities.slice(0, 9).map((item) => (
              <button type="button" key={item.ts_code} onClick={() => onOpenSecurity({ ts_code: item.ts_code, name: item.name, industry: item.industry_name })}>
                <span>{item.event_day_count}次</span>
                <div><strong>{item.name}</strong><em>{item.ts_code} · {item.industry_name}</em></div>
                <b className={direction(item.cumulative_net_amount)}>{money(item.cumulative_net_amount)}</b>
                <small>最长连续{item.longest_streak}日 · T+5 {item.mature_t5_count ? ratioPercent(item.average_t5_return) : "未成熟"}</small>
              </button>
            ))}
          </article>

          <article className="market-dragon-active-seats">
            <div className="market-dragon-subhead"><span>PUBLIC SEAT ACTIVITY</span><strong>公开席位活跃度</strong></div>
            {state?.analytics.active_seats.slice(0, 9).map((item, index) => (
              <div key={item.exalter}>
                <span>{String(index + 1).padStart(2, "0")}</span>
                <strong title={item.exalter}>{item.exalter}</strong>
                <em>{item.security_count}只 · {item.security_day_count}个证券日</em>
                <b>买{item.buy_appearance_count} / 卖{item.sell_appearance_count}</b>
              </div>
            ))}
          </article>
        </div>
        <p className="market-dragon-analysis-boundary">{state?.analytics.evidence_boundary ?? "等待二阶段成熟样本。"}</p>
      </section>

      <section className="market-dragon-seats" aria-label="龙虎榜席位钻取">
        <div className="market-dragon-subhead">
          <span>SEAT DRILLDOWN</span>
          <strong>{selectedEvent ? `${selectedEvent.name} · 席位明细` : "选择证券查看席位"}</strong>
          <em>机构专用精确识别；不推断游资身份</em>
        </div>
        <div className="market-dragon-seat-grid">
          {state?.seats.slice(0, 18).map((seat, index) => (
            <div key={`${seat.trade_date}-${seat.side}-${seat.exalter}-${index}`}>
              <span className={seat.side === "buy" ? "up" : "down"}>{seat.side === "buy" ? "买方" : "卖方"}</span>
              <strong>{seat.exalter}</strong>
              {seat.is_institutional && <em>机构专用</em>}
              <b className={direction(seat.net_buy)}>{money(seat.net_buy)}</b>
              <small>{seat.trade_date}</small>
            </div>
          ))}
          {selectedCode && !state?.seats.length && !loading && <p className="market-dragon-empty">该证券在所选窗口内没有通过质量门禁的席位明细。</p>}
        </div>
      </section>

      <footer className="market-dragon-lineage">
        <div><span>数据窗口</span><strong>{state ? `${state.start_date} → ${state.as_of} · ${state.trade_dates.length}个榜单日` : "—"}</strong></div>
        <div><span>来源与批次</span><strong>{state ? `${state.sources.join(" + ")} · ${state.source_batch_ids.length}个关联批次` : "—"}</strong></div>
        <div><span>最近完成</span><strong>{completedAt(state?.latest_batch_completed_at ?? null)}</strong></div>
        <p>{state?.evidence_boundary ?? "等待权威数据与血缘证据。"}</p>
        {state?.warnings.map((warning) => <p className="warning" key={warning}>{warning}</p>)}
        {state?.events_truncated && <p className="warning">明细区按日期与净额展示前300个证券日；选择行业可查看该行业完整范围。</p>}
      </footer>
    </article>
  );
}
