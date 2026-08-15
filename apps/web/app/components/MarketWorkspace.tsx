"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";
import {
  CompanyGeographyMap,
  type CompanyGeographyState,
} from "./CompanyGeographyMap";
import { CrossAssetMacroPanel } from "./CrossAssetMacroPanel";
import { MarketDragonTigerPanel } from "./MarketDragonTigerPanel";
import { ResearchPageHeader } from "./ResearchPageHeader";
import type {
  MarketHeatmapState,
  MarketHeatmapStock,
} from "./MarketTreemap";
import {
  SecurityCandleChart,
  SecurityResearchDrawer,
  type DailyBar,
  type SecurityProfile,
  type SecuritySelection,
} from "./SecurityResearchDrawer";

const API_BASE = "/api/v1";
const PAGE_SIZE = 60;

type UniverseStock = MarketHeatmapStock & { industry: string };
type SortMode = "amount" | "circulating_market_value" | "pct_change";

type MarketFactorStyleState = {
  trade_date: string | null;
  source: string;
  status: "available" | "unavailable";
  boundary: string;
  items: Array<{
    factor_code: string;
    label: string;
    low_label: string;
    high_label: string;
    low_return: string | null;
    high_return: string | null;
    spread: string | null;
    low_sample_count: number;
    high_sample_count: number;
  }>;
};

function exchangeOf(tsCode: string): "SSE" | "SZSE" | "BSE" | "OTHER" {
  if (tsCode.endsWith(".SH")) return "SSE";
  if (tsCode.endsWith(".SZ")) return "SZSE";
  if (tsCode.endsWith(".BJ")) return "BSE";
  return "OTHER";
}

function exchangeText(tsCode: string): string {
  const values = { SSE: "上交所", SZSE: "深交所", BSE: "北交所", OTHER: "其他" };
  return values[exchangeOf(tsCode)];
}

function numberText(value: string | number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function moneyText(value: string | number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const amount = Number(value);
  if (amount >= 1e12) return `${(amount / 1e12).toFixed(2)}万亿`;
  if (amount >= 1e8) return `${(amount / 1e8).toFixed(2)}亿`;
  if (amount >= 1e4) return `${(amount / 1e4).toFixed(2)}万`;
  return numberText(amount, 0);
}

function percentText(value: string | number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
  const parsed = Number(value);
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

function moveClass(value: string | number | null | undefined): string {
  const parsed = Number(value);
  return parsed > 0 ? "up" : parsed < 0 ? "down" : "flat";
}

function gateText(value: boolean | null | undefined, ready: string, blocked: string) {
  if (value === null || value === undefined) return "未知";
  return value ? ready : blocked;
}

export function MarketWorkspace() {
  const [heatmap, setHeatmap] = useState<MarketHeatmapState>();
  const [factorStyle, setFactorStyle] = useState<MarketFactorStyleState>();
  const [geography, setGeography] = useState<CompanyGeographyState>();
  const [geographyUnavailable, setGeographyUnavailable] = useState(false);
  const [message, setMessage] = useState("正在聚合市场权威横截面");
  const [keyword, setKeyword] = useState("");
  const [exchange, setExchange] = useState("");
  const [industry, setIndustry] = useState("");
  const [region, setRegion] = useState("");
  const [city, setCity] = useState("");
  const [sortMode, setSortMode] = useState<SortMode>("circulating_market_value");
  const [page, setPage] = useState(1);
  const [selectedCode, setSelectedCode] = useState<string>();
  const [profile, setProfile] = useState<SecurityProfile>();
  const [bars, setBars] = useState<DailyBar[]>([]);
  const [selectedLoading, setSelectedLoading] = useState(false);
  const [drawerSelection, setDrawerSelection] = useState<SecuritySelection>();

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const requestedCode = new URLSearchParams(window.location.search)
        .get("symbol")
        ?.trim()
        .toUpperCase();
      if (!requestedCode) return;
      setKeyword(requestedCode);
      setSelectedCode(requestedCode);
      setExchange("");
      setIndustry("");
      setRegion("");
      setCity("");
      setPage(1);
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      try {
        const [response, styleResponse, geographyResponse] = await Promise.all([
          fetch(`${API_BASE}/market/heatmap`, { signal: controller.signal }),
          fetch(`${API_BASE}/market/factor-style`, { signal: controller.signal }),
          fetch(`${API_BASE}/market/company-geography`, { signal: controller.signal }),
        ]);
        if (!response.ok) throw new Error("market snapshot unavailable");
        const snapshot = (await response.json()) as MarketHeatmapState;
        setHeatmap(snapshot);
        if (styleResponse.ok) {
          setFactorStyle((await styleResponse.json()) as MarketFactorStyleState);
        }
        if (geographyResponse.ok) {
          setGeography((await geographyResponse.json()) as CompanyGeographyState);
          setGeographyUnavailable(false);
        } else {
          setGeographyUnavailable(true);
        }
        setMessage(
          snapshot.latest_inputs_aligned
            ? `${snapshot.trade_date} · 日线与每日指标已对齐 · ${snapshot.industry_count}个行业 · ${snapshot.stock_count}只证券`
            : `共同截止 ${snapshot.trade_date} · 日线 ${snapshot.latest_price_date} · 每日指标 ${snapshot.latest_size_date}`,
        );
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setMessage("市场权威横截面暂不可用，等待自动重试");
        }
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  const universe = useMemo<UniverseStock[]>(
    () =>
      heatmap?.industries.flatMap((item) =>
        item.stocks.map((stock) => ({ ...stock, industry: item.name })),
      ) ?? [],
    [heatmap],
  );

  const industries = useMemo(
    () => heatmap?.industries.map((item) => item.name).sort((a, b) => a.localeCompare(b, "zh-CN")) ?? [],
    [heatmap],
  );

  const selectedRegion = useMemo(
    () => geography?.regions.find((item) => item.name === region),
    [geography, region],
  );
  const geographySecurityCodes = useMemo(() => {
    if (!selectedRegion) return undefined;
    const cities = city
      ? selectedRegion.cities.filter((item) => item.name === city)
      : selectedRegion.cities;
    return new Set(cities.flatMap((item) => item.security_codes));
  }, [city, selectedRegion]);

  const filtered = useMemo(() => {
    const normalized = keyword.trim().toLocaleLowerCase("zh-CN");
    return universe
      .filter((stock) => {
        if (exchange && exchangeOf(stock.ts_code) !== exchange) return false;
        if (industry && stock.industry !== industry) return false;
        if (geographySecurityCodes && !geographySecurityCodes.has(stock.ts_code)) return false;
        if (!normalized) return true;
        return `${stock.ts_code} ${stock.name} ${stock.industry}`
          .toLocaleLowerCase("zh-CN")
          .includes(normalized);
      })
      .sort((left, right) => {
        const difference = Number(right[sortMode]) - Number(left[sortMode]);
        return difference || left.ts_code.localeCompare(right.ts_code);
      });
  }, [exchange, geographySecurityCodes, industry, keyword, sortMode, universe]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const visibleStocks = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  useEffect(() => {
    if (filtered.length === 0) return;
    const currentExists = selectedCode && filtered.some((stock) => stock.ts_code === selectedCode);
    if (!currentExists) {
      // Keep the detail view aligned with the visible filtered universe.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSelectedCode(filtered[0].ts_code);
    }
  }, [filtered, selectedCode]);

  const selectedStock = universe.find((stock) => stock.ts_code === selectedCode);

  useEffect(() => {
    if (!selectedCode) return;
    const controller = new AbortController();
    const loadSelected = async () => {
      setSelectedLoading(true);
      try {
        const encoded = encodeURIComponent(selectedCode);
        const profileResponse = await fetch(
          `${API_BASE}/market/securities/${encoded}/research-profile`,
          { signal: controller.signal },
        );
        if (!profileResponse.ok) {
          throw new Error("security evidence unavailable");
        }
        const nextProfile = (await profileResponse.json()) as SecurityProfile;
        const cutoff = nextProfile.trade_date
          ? `&end_date=${encodeURIComponent(nextProfile.trade_date)}`
          : "";
        const dailyResponse = await fetch(
          `${API_BASE}/market/securities/${encoded}/daily?limit=240${cutoff}`,
          { signal: controller.signal },
        );
        if (!dailyResponse.ok) throw new Error("security daily series unavailable");
        const daily = (await dailyResponse.json()) as { items: DailyBar[] };
        setProfile(nextProfile);
        setBars(daily.items);
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setProfile(undefined);
          setBars([]);
        }
      } finally {
        setSelectedLoading(false);
      }
    };
    void loadSelected();
    return () => controller.abort();
  }, [selectedCode]);

  const marketPulse = useMemo(() => {
    const advances = universe.filter((stock) => Number(stock.pct_change) > 0).length;
    const declines = universe.filter((stock) => Number(stock.pct_change) < 0).length;
    const flats = universe.length - advances - declines;
    const amount = universe.reduce((sum, stock) => sum + Number(stock.amount), 0);
    const marketValue = universe.reduce(
      (sum, stock) => sum + Number(stock.circulating_market_value),
      0,
    );
    const weightedMove = amount
      ? universe.reduce(
          (sum, stock) => sum + Number(stock.pct_change) * Number(stock.amount),
          0,
        ) / amount
      : null;
    return { advances, declines, flats, amount, marketValue, weightedMove };
  }, [universe]);

  const industryRanking = useMemo(() => {
    const items = (heatmap?.industries ?? []).map((item) => {
      const amount = Number(item.amount);
      const advances = item.stocks.filter((stock) => Number(stock.pct_change) > 0).length;
      const declines = item.stocks.filter((stock) => Number(stock.pct_change) < 0).length;
      const weightedMove = amount
        ? item.stocks.reduce(
            (sum, stock) => sum + Number(stock.pct_change) * Number(stock.amount),
            0,
          ) / amount
        : 0;
      return { name: item.name, amount, advances, declines, weightedMove };
    });
    return items.sort((left, right) => right.amount - left.amount).slice(0, 12);
  }, [heatmap]);

  const maxIndustryAmount = Math.max(1, ...industryRanking.map((item) => item.amount));
  const breadthShare = universe.length > 0
    ? marketPulse.advances / universe.length * 100
    : undefined;
  const selectedEvidenceAligned = Boolean(
    profile
      && profile.trade_date === profile.factor_trade_date
      && profile.trade_date === profile.tradeability_trade_date,
  );

  const selectedSelection = selectedStock
    ? {
        ts_code: selectedStock.ts_code,
        name: selectedStock.name,
        industry: selectedStock.industry,
      }
    : undefined;

  function submitFilters(event: FormEvent) {
    event.preventDefault();
    setPage(1);
  }

  function resetFilters() {
    setKeyword("");
    setExchange("");
    setIndustry("");
    setRegion("");
    setCity("");
    setSortMode("circulating_market_value");
    setPage(1);
  }

  const cards = [
    ["数据时钟", heatmap?.trade_date ?? "—", heatmap?.latest_inputs_aligned ? "价格与每日指标已对齐" : "等待共同截止日"],
    ["研究覆盖", numberText(heatmap?.stock_count, 0), `${numberText(heatmap?.industry_count, 0)} 个行业 · 共同数据日`],
    ["横截面成交额", moneyText(marketPulse.amount), `非官方市场指数 · 成交额加权涨跌 ${percentText(marketPulse.weightedMove)}`],
    ["流通市值", moneyText(marketPulse.marketValue), "同日每日指标汇总"],
    ["市场广度", `${marketPulse.advances} / ${marketPulse.declines}`, breadthShare === undefined ? "等待横截面" : `上涨占比 ${breadthShare.toFixed(1)}% · 平盘 ${marketPulse.flats}`],
  ];

  const factorItems = [
    ["20日动量", profile?.momentum_20_exposure],
    ["5日反转", profile?.reversal_5_exposure],
    ["20日波动", profile?.volatility_20_exposure],
    ["20日流动性", profile?.liquidity_20_exposure],
    ["规模", profile?.size_log_mv_exposure],
  ] as const;

  const evidenceDatesLag = Boolean(
    profile
      && (
        profile.factor_trade_date !== profile.trade_date
        || profile.tradeability_trade_date !== profile.trade_date
      ),
  );

  return (
    <AppShell active="行情中心" showMarketStrip>
      <main className="content market-workspace market-research-terminal institutional-workspace">
        <ResearchPageHeader
          code="MARKET INTELLIGENCE TERMINAL"
          title="行情中心"
          description="从全市场态势到证券发现、个股诊断和关联证据的统一可信行情研究终端"
          status={message}
          detail={
            <>
              {heatmap?.latest_inputs_aligned
                ? "价格、市值与估值使用同一交易日"
                : "输入未对齐时统一回退，不混用跨日数值"}
              {" · "}当前行业非历史时点分类
            </>
          }
        />

        <nav className="market-research-nav workspace-local-nav" aria-label="行情中心工作区导航">
          <a href="#market-pulse"><span>01 · MARKET</span><strong>市场态势</strong></a>
          <a href="#company-geography"><span>02 · DISCOVERY</span><strong>证券发现</strong></a>
          <a href="#security-chart"><span>03 · SECURITY</span><strong>个股诊断</strong></a>
          <a href="#industry-activity"><span>04 · INDUSTRY</span><strong>行业联动</strong></a>
          <a href="#dragon-tiger-radar"><span>05 · EVENT</span><strong>龙虎榜</strong></a>
          <a href="#cross-asset-macro"><span>06 · MACRO</span><strong>跨资产</strong></a>
        </nav>

        <div className="market-zone-heading" id="market-pulse">
          <div><span>01 · MARKET SITUATION</span><h2>全市场态势</h2></div>
          <p>同一交易日汇总价格、估值、成交与风格证据，不把页面派生值冒充官方指数。</p>
        </div>
        <section className="market-command-grid" aria-label="全市场态势控制面">
          <div className="market-pulse-grid" aria-label="市场横截面概览">
            {cards.map(([label, value, detail]) => (
              <article key={label}>
                <span>{label}</span>
                <strong>{value}</strong>
                <em>{detail}</em>
              </article>
            ))}
          </div>

          <section className="market-breadth-panel" aria-label="市场涨跌家数结构">
            <div>
              <span>MARKET BREADTH</span>
              <strong>全市场涨跌结构</strong>
              <em>{heatmap?.trade_date ?? "等待共同数据日"}</em>
            </div>
            <div className="market-breadth-hero">
              <strong>{breadthShare === undefined ? "—" : `${breadthShare.toFixed(1)}%`}</strong>
              <span>上涨证券占比</span>
            </div>
            <div className="market-breadth-track">
              <i className="advance" style={{ width: `${universe.length ? marketPulse.advances / universe.length * 100 : 0}%` }} />
              <i className="flat" style={{ width: `${universe.length ? marketPulse.flats / universe.length * 100 : 0}%` }} />
              <i className="decline" style={{ width: `${universe.length ? marketPulse.declines / universe.length * 100 : 0}%` }} />
            </div>
            <div className="market-breadth-labels">
              <span className="up">上涨 {marketPulse.advances}</span>
              <span>平盘 {marketPulse.flats}</span>
              <span className="down">下跌 {marketPulse.declines}</span>
            </div>
          </section>
        </section>

        <section className="market-style-panel" aria-label="全市场因子风格矩阵">
          <div className="market-style-heading">
            <div><span>FACTOR STYLE MATRIX</span><strong>全市场当日风格</strong></div>
            <em>{factorStyle?.trade_date ?? "等待因子与日线共同数据日"}</em>
          </div>
          <div className="market-style-grid">
            {factorStyle?.items.map((item) => {
              const spread = Number(item.spread);
              return <article key={item.factor_code}>
                <div><span>{item.label}</span><strong className={moveClass(spread)}>{percentText(item.spread)}</strong></div>
                <div className="market-style-compare">
                  <div><em>{item.low_label}</em><strong className={moveClass(item.low_return)}>{percentText(item.low_return)}</strong><small>n={item.low_sample_count}</small></div>
                  <i><b data-sign={spread < 0 ? "negative" : "positive"} style={{ width: `${Math.min(100, Math.abs(spread) * 28)}%` }} /></i>
                  <div><em>{item.high_label}</em><strong className={moveClass(item.high_return)}>{percentText(item.high_return)}</strong><small>n={item.high_sample_count}</small></div>
                </div>
              </article>;
            })}
            {!factorStyle?.items.length && <div className="market-style-empty">因子风格证据暂不可用，不显示推算值</div>}
          </div>
          <p>{factorStyle?.boundary ?? "仅在因子与有效日线完成同日对齐后展示。"}</p>
        </section>

        <div className="market-zone-heading market-discovery-heading">
          <div><span>02 · SECURITY DISCOVERY</span><h2>证券发现与个股诊断</h2></div>
          <p>{selectedStock ? `当前焦点 ${selectedStock.name} · ${selectedStock.ts_code} · ${selectedStock.industry}` : "先筛选证券，再沿同一截止日查看量价、因子和交易门禁。"}</p>
        </div>
        <CompanyGeographyMap
          data={geography}
          unavailable={geographyUnavailable}
          selectedRegion={region}
          selectedCity={city}
          onSelectRegion={(value) => { setRegion(value); setCity(""); setPage(1); }}
          onSelectCity={(value) => { setCity(value); setPage(1); }}
        />
        <form className="market-research-query" onSubmit={submitFilters}>
          <label className="query-keyword"><span>证券检索</span><input value={keyword} onChange={(event) => { setKeyword(event.target.value); setPage(1); }} placeholder="证券代码、名称或行业" /></label>
          <label><span>交易所</span><select value={exchange} onChange={(event) => { setExchange(event.target.value); setPage(1); }}><option value="">全部交易所</option><option value="SSE">上交所</option><option value="SZSE">深交所</option><option value="BSE">北交所</option></select></label>
          <label><span>行业</span><select value={industry} onChange={(event) => { setIndustry(event.target.value); setPage(1); }}><option value="">全部行业</option>{industries.map((item) => <option value={item} key={item}>{item}</option>)}</select></label>
          <label><span>省级地区</span><select value={region} onChange={(event) => { setRegion(event.target.value); setCity(""); setPage(1); }}><option value="">全部地区</option>{geography?.regions.filter((item) => item.company_count > 0).map((item) => <option value={item.name} key={item.code}>{item.name}</option>)}</select></label>
          <label><span>城市</span><select value={city} disabled={!selectedRegion} onChange={(event) => { setCity(event.target.value); setPage(1); }}><option value="">全部城市</option>{selectedRegion?.cities.map((item) => <option value={item.name} key={item.name}>{item.name}</option>)}</select></label>
          <label><span>排序口径</span><select value={sortMode} onChange={(event) => { setSortMode(event.target.value as SortMode); setPage(1); }}><option value="amount">成交额</option><option value="circulating_market_value">流通市值</option><option value="pct_change">涨跌幅</option></select></label>
          <button className="terminal-button" type="submit">应用筛选</button>
          <button className="terminal-button secondary" type="button" onClick={resetFilters}>重置</button>
        </form>

        <section className="market-research-grid" id="security-universe">
          <article className="terminal-panel market-universe-panel">
            <div className="terminal-panel-header cockpit-panel-header">
              <div><span>VERIFIED UNIVERSE</span><h2>证券横截面</h2></div>
              <div className="panel-meta">筛选 {filtered.length}只 · 第 {page}/{totalPages} 页</div>
            </div>
            <div className="market-universe-table-wrap">
              <table className="market-universe-table">
                <thead><tr><th>证券</th><th>行业</th><th>收盘</th><th>涨跌幅</th><th>成交额</th><th>流通市值</th></tr></thead>
                <tbody>
                  {visibleStocks.map((stock) => (
                    <tr className={stock.ts_code === selectedCode ? "selected" : ""} key={stock.ts_code} onClick={() => setSelectedCode(stock.ts_code)}>
                      <td><button type="button" onClick={() => setSelectedCode(stock.ts_code)}><strong>{stock.name}</strong><span>{stock.ts_code} · {exchangeText(stock.ts_code)}</span></button></td>
                      <td>{stock.industry}</td>
                      <td>{numberText(stock.close)}</td>
                      <td className={moveClass(stock.pct_change)}>{percentText(stock.pct_change)}</td>
                      <td>{moneyText(stock.amount)}</td>
                      <td>{moneyText(stock.circulating_market_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {visibleStocks.length === 0 && <div className="market-research-empty">当前筛选条件下没有共同数据日完整的证券</div>}
            </div>
            <div className="market-pagination">
              <button type="button" disabled={page <= 1} onClick={() => setPage((current) => Math.max(1, current - 1))}>上一页</button>
              <span>{(page - 1) * PAGE_SIZE + (visibleStocks.length ? 1 : 0)}–{(page - 1) * PAGE_SIZE + visibleStocks.length} / {filtered.length}</span>
              <button type="button" disabled={page >= totalPages} onClick={() => setPage((current) => Math.min(totalPages, current + 1))}>下一页</button>
            </div>
          </article>

          <aside className="terminal-panel market-security-panel">
            <div className="market-security-title">
              <div><span>SELECTED SECURITY</span><h2>{selectedStock?.name ?? "选择证券"}</h2><p>{selectedStock ? `${selectedStock.ts_code} · ${selectedStock.industry}` : "等待证券横截面"}</p></div>
              <em>{selectedLoading ? "读取中" : profile?.market_source ?? "等待来源"}</em>
            </div>
            <div className="market-security-lineage" aria-label="当前证券证据状态">
              <div><span>权威数据日</span><strong>{profile?.trade_date ?? "—"}</strong></div>
              <div data-state={selectedEvidenceAligned ? "ready" : "warning"}><span>证据对齐</span><strong>{profile ? selectedEvidenceAligned ? "同日完整" : "存在滞后" : "等待证据"}</strong></div>
              <div data-state={profile?.eligible_for_research ? "ready" : "warning"}><span>研究资格</span><strong>{gateText(profile?.eligible_for_research, "通过", "受限")}</strong></div>
            </div>
            <div className="market-security-quote">
              <div><span>收盘</span><strong>{numberText(profile?.close)}</strong></div>
              <div><span>涨跌幅</span><strong className={moveClass(profile?.pct_change)}>{percentText(profile?.pct_change)}</strong></div>
              <div><span>数据日</span><strong>{profile?.trade_date ?? "—"}</strong></div>
            </div>
            <div className="market-security-metrics">
              <div><span>成交额</span><strong>{moneyText(profile?.amount)}</strong></div>
              <div><span>流通市值</span><strong>{moneyText(profile?.circulating_market_value)}</strong></div>
              <div><span>换手率</span><strong>{percentText(profile?.turnover_rate)}</strong></div>
              <div><span>量比</span><strong>{numberText(profile?.volume_ratio)}</strong></div>
              <div><span>PE TTM</span><strong>{numberText(profile?.pe_ttm)}</strong></div>
              <div><span>PB</span><strong>{numberText(profile?.pb)}</strong></div>
            </div>
            <div className="market-factor-snapshot">
              <div className="market-subsection-heading"><span>FACTOR EXPOSURE</span><strong>横截面因子暴露</strong><em>{profile?.factor_trade_date ?? "—"}</em></div>
              {factorItems.map(([label, value]) => (
                <div className="market-factor-row" key={label}><span>{label}</span><i><b data-sign={Number(value) < 0 ? "negative" : "positive"} style={{ width: `${value === null || value === undefined ? 0 : Math.min(100, Math.abs(Number(value)) / 3 * 100)}%` }} /></i><strong className={moveClass(value)}>{numberText(value, 3)}</strong></div>
              ))}
            </div>
            <div className="market-subsection-heading market-gate-heading"><span>TRADEABILITY GATES</span><strong>时点化交易门禁</strong><em>{profile?.tradeability_trade_date ?? "—"}</em></div>
            <div className="market-gate-snapshot">
              <div><span>ST状态</span><strong>{profile?.st_status_known ? gateText(profile.is_st, "ST", "非ST") : "未知"}</strong></div>
              <div><span>涨跌停</span><strong>{profile?.price_limit_known ? profile.close_at_up_limit ? "涨停收盘" : profile.close_at_down_limit ? "跌停收盘" : "非涨跌停" : "未知"}</strong></div>
              <div><span>研究资格</span><strong>{gateText(profile?.eligible_for_research, "通过", "受限")}</strong></div>
            </div>
            <button className="market-evidence-button" type="button" disabled={!selectedSelection} onClick={() => setDrawerSelection(selectedSelection)}>打开完整证据与受控AI解读</button>
            {evidenceDatesLag && (
              <p className="market-evidence-lag">
                市场截面 {profile?.trade_date ?? "—"}；因子 {profile?.factor_trade_date ?? "缺失"}；交易门禁 {profile?.tradeability_trade_date ?? "缺失"}。滞后证据单独标注，不作为当日状态。
              </p>
            )}
            <p className="market-security-boundary">因子暴露是历史横截面研究变量，不代表方向预测、评级或交易信号。</p>
          </aside>

          <article className="terminal-panel market-kline-panel" id="security-chart">
            <div className="terminal-panel-header cockpit-panel-header">
              <div><span>PRICE · VOLUME · LINEAGE</span><h2>{selectedStock ? `${selectedStock.name} · 日K线与成交额` : "选择证券查看量价"}</h2></div>
              <div className="panel-meta">{bars[0] ? `截止 ${bars[0].trade_date} · ${bars.length}个交易日 · ${bars[0].source} · ${bars[0].quality_status}` : "等待已验收序列"}</div>
            </div>
            <SecurityCandleChart bars={bars} />
          </article>

          <article className="terminal-panel market-industry-panel" id="industry-activity">
            <div className="terminal-panel-header cockpit-panel-header">
              <div><span>INDUSTRY ACTIVITY</span><h2>行业成交活跃度</h2></div>
              <div className="panel-meta">成交额前12 · 当前行业快照</div>
            </div>
            <div className="market-industry-ranking">
              {industryRanking.map((item, index) => (
                <button type="button" key={item.name} onClick={() => { setIndustry(item.name); setPage(1); document.getElementById("security-universe")?.scrollIntoView({ behavior: "smooth" }); }}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <div><strong>{item.name}</strong><i><b style={{ width: `${item.amount / maxIndustryAmount * 100}%` }} /></i><em>上涨 {item.advances} · 下跌 {item.declines}</em></div>
                  <strong>{moneyText(item.amount)}</strong>
                  <em className={moveClass(item.weightedMove)}>{percentText(item.weightedMove)}</em>
                </button>
              ))}
            </div>
            <p className="market-industry-boundary">行业涨跌为按个股成交额加权的观察值，不替代正式行业指数；点击行业可回填证券筛选条件。</p>
          </article>
        </section>
        <div className="market-zone-heading market-association-heading">
          <div><span>03 · ASSOCIATED EVIDENCE</span><h2>关联资产与事件证据</h2></div>
          <p>龙虎榜、券商金股和跨资产宏观只作可追溯研究证据，不自动转化为评级或交易指令。</p>
        </div>
        <MarketDragonTigerPanel onOpenSecurity={setDrawerSelection} />
        <CrossAssetMacroPanel onOpenSecurity={setDrawerSelection} />
      </main>
      <SecurityResearchDrawer selection={drawerSelection} onClose={() => setDrawerSelection(undefined)} />
    </AppShell>
  );
}
