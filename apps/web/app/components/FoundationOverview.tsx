"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";
import {
  type MarketHeatmapState,
  type MarketTreemapSelection,
} from "./MarketTreemap";
import {
  MarketRegimeCenter,
  type MarketRegimeState,
} from "./MarketRegimeCenter";
import {
  MarketTechnicalBreadth,
  type MarketTechnicalBreadthState,
} from "./MarketTechnicalBreadth";
import { MarketOperationsPanel } from "./QuantCommandCenter";
import { VerifiedTimeSeriesChart, type VerifiedSeries } from "./QuantCharts";
import { SecurityResearchDrawer } from "./SecurityResearchDrawer";

const API_BASE = "/api/v1/data";
const INDEX_API = "/api/v1/market/indices/realtime";
const HEATMAP_API = "/api/v1/market/heatmap";
const REGIME_API = "/api/v1/market/regime";
const INTRADAY_MARKET_API = "/api/v1/market/intraday/state";
const INTRADAY_VERIFICATION_API = "/api/v1/market/intraday/manual-verification";
const TECHNICAL_BREADTH_API =
  "/api/v1/market/technical-breadth";
const ADVANCEMENT_API =
  "/api/v1/models/forward-advancement/overview";
const RISK_API = "/api/v1/models/risk-monitor/overview";
const STABILITY_API =
  "/api/v1/models/forward-stability/overview";

type Overview = {
  schema_ready: boolean;
  security_count: number;
  calendar_count: number;
  daily_bar_count: number;
  daily_trade_date_count: number;
  security_version_count: number;
  latest_trade_date: string | null;
  open_quality_issues: number;
  open_quality_error_count: number;
  open_quality_warning_count: number;
  out_of_scope_quality_issue_count: number;
  open_quality_audit_count: number;
  quality_impacted_security_count: number;
  last_sync_at: string | null;
  database_size_bytes: number;
};

type SyncJob = {
  id: string;
  status: "queued" | "running" | "succeeded" | "partial" | "failed";
};

type MarketIndexItem = {
  code: string;
  name: string;
  price: string;
  change: string;
  change_pct: string;
  trade_date: string;
  history: Array<{ trade_date: string; close: string }>;
};

type MarketIndexTicker = {
  source: "tdx";
  status: "ok" | "partial";
  snapshot_type: "intraday" | "close";
  as_of: string;
  data_date: string;
  refresh_after_seconds: number;
  requested_count: number;
  received_count: number;
  items: MarketIndexItem[];
};

type IntradayMarketState = {
  status: "ready" | "stale" | "unavailable";
  mode: "intraday_shadow";
  snapshot: {
    run_id: string;
    trade_date: string;
    authority_date: string;
    captured_at: string;
    capture_started_at: string;
    capture_completed_at: string;
    expected_security_count: number;
    received_security_count: number;
    valid_security_count: number;
    coverage_ratio: string;
    minimum_industry_coverage: string;
    capture_skew_ms: number;
    duration_ms: number;
    batch_count: number;
  } | null;
  heatmap: MarketHeatmapState | null;
  regime: {
    score_version: "market-temperature-intraday-v1.0";
    calculation_status: "partial" | "ready";
    temperature_score: string | null;
    temperature_label: string;
    score_coverage: string;
    stock_count: number;
    advancers: number;
    decliners: number;
    flat: number;
    median_pct_change: string;
    total_amount: string;
    top10_amount_share: string;
    amount_hhi: string;
    downside_ratio: string;
    components: MarketRegimeState["components"];
    history: Array<{
      captured_at: string;
      temperature_score: string | null;
      advancers: number;
      decliners: number;
      flat: number;
      median_pct_change: string;
      total_amount: string;
      score_coverage: string;
    }>;
  } | null;
  scheduler: {
    scheduler_running: boolean;
    market_session: "preopen" | "open" | "lunch" | "closed";
    last_decision: string;
  };
  evidence_boundary: string;
};

type IntradayBatchVerificationState = {
  status: "unavailable" | "pending" | "partial" | "confirmed";
  session: "preopen" | "open" | "lunch" | "closed";
  trade_date: string | null;
  snapshot_run_id: string | null;
  captured_at: string | null;
  eligible_count: number;
  passed_count: number;
  failed_count: number;
  confirmed_count: number;
  newly_confirmed_count: number;
  verified_at: string | null;
  verified_by: string | null;
  validation_version: string;
  evidence_boundary: string;
};

type AdvancementOverview = {
  governance_status: string;
  open_trade_day_count: number;
  st_status_ready_days: number;
  price_limit_ready_days: number;
};

type RiskOverview = {
  governance_status: string;
  forward_observation_day_count: number;
  forward_lineage_gap_day_count: number;
};

type StabilityOverview = {
  governance_status: string;
  forward_observation_day_count: number;
  minimum_gate_day_count: number;
  hard_integrity_violation_count: number;
  drift_breach_count: number;
  critical_alert_count: number;
  stability_gate_eligible: boolean;
};

type ResearchPulse = {
  advancement?: AdvancementOverview;
  risk?: RiskOverview;
  stability?: StabilityOverview;
};

function numberText(value: number | undefined): string {
  return value === undefined ? "—" : new Intl.NumberFormat("zh-CN").format(value);
}

function byteText(value: number | undefined): string {
  if (value === undefined) return "—";
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${(value / 1024 ** 3).toFixed(2)} GB`;
}

function indexPrice(value: string): string {
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(value));
}

function signedPercent(value: string): string {
  const parsed = Number(value);
  return `${parsed > 0 ? "+" : ""}${parsed.toFixed(2)}%`;
}

function ratioPercent(value: string | number | undefined): string {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${(parsed * 100).toFixed(1)}%` : "—";
}

function governanceLabel(value: string | undefined): string {
  const labels: Record<string, string> = {
    input_ready: "输入就绪",
    shadow_ready: "影子就绪",
    scenario_ready: "情景就绪",
    forward_monitoring: "前瞻监控中",
    accumulating: "样本累计中",
    stable_observation: "稳定观察",
    review_required: "需要复核",
    rejected: "拒绝晋级",
    shadow: "影子观察",
  };
  return value ? (labels[value] ?? value) : "等待证据";
}

function intradayRegimeView(
  state: IntradayMarketState | undefined,
): MarketRegimeState | undefined {
  if (!state?.snapshot || !state.regime) return undefined;
  const regime = state.regime;
  const total = regime.advancers + regime.decliners + regime.flat;
  const breadthBalance = total
    ? (regime.advancers - regime.decliners) / total
    : 0;
  const history = regime.history.map((item) => {
    const historyTotal = item.advancers + item.decliners + item.flat;
    const breadthScore = historyTotal
      ? 50 + (50 * (item.advancers - item.decliners)) / historyTotal
      : 50;
    return {
      trade_date: item.captured_at,
      temperature_score: item.temperature_score,
      comparable_score: item.temperature_score ?? "0",
      breadth_score: breadthScore.toFixed(1),
      activity_score: null,
      median_pct_change: item.median_pct_change,
      total_amount: item.total_amount,
      advancers: item.advancers,
      decliners: item.decliners,
      flat: item.flat,
    };
  });
  return {
    status: "ok",
    trade_date: state.snapshot.trade_date,
    score_version: regime.score_version,
    calculation_status: regime.calculation_status,
    temperature_score: regime.temperature_score,
    temperature_label: regime.temperature_label,
    universe: "authority_anchored_intraday_stock",
    stock_count: regime.stock_count,
    scored_stock_count: regime.stock_count,
    score_coverage: regime.score_coverage,
    total_amount: regime.total_amount,
    amount_change_pct: null,
    amount_percentile: null,
    advancers: regime.advancers,
    decliners: regime.decliners,
    flat: regime.flat,
    advance_decline_ratio:
      regime.decliners > 0
        ? (regime.advancers / regime.decliners).toFixed(4)
        : null,
    breadth_balance: breadthBalance.toFixed(4),
    median_pct_change: regime.median_pct_change,
    limit_up_count: null,
    limit_down_count: null,
    limit_data_coverage: "0",
    top10_amount_share: regime.top10_amount_share,
    amount_hhi: regime.amount_hhi,
    downside_ratio: regime.downside_ratio,
    price_sources: ["tdx-intraday-shadow"],
    limit_sources: [],
    components: regime.components,
    history,
  };
}

function PanelHeader({
  eyebrow,
  title,
  meta,
}: {
  eyebrow: string;
  title: string;
  meta: string;
}) {
  return (
    <div className="terminal-panel-header cockpit-panel-header">
      <div>
        <span>{eyebrow}</span>
        <h2>{title}</h2>
      </div>
      <div className="panel-meta">{meta}</div>
    </div>
  );
}

async function optionalJson<T>(url: string): Promise<T | undefined> {
  try {
    const response = await fetch(url);
    if (!response.ok) return undefined;
    return (await response.json()) as T;
  } catch {
    return undefined;
  }
}

export function FoundationOverview() {
  const [overview, setOverview] = useState<Overview>();
  const [job, setJob] = useState<SyncJob>();
  const [message, setMessage] = useState("正在读取权威数据层");
  const [busy, setBusy] = useState(false);
  const [marketIndices, setMarketIndices] = useState<MarketIndexTicker>();
  const [indicesUnavailable, setIndicesUnavailable] = useState(false);
  const [selectedIndexCode, setSelectedIndexCode] = useState("000001.SH");
  const [researchPulse, setResearchPulse] = useState<ResearchPulse>({});
  const [marketHeatmap, setMarketHeatmap] = useState<MarketHeatmapState>();
  const [heatmapUnavailable, setHeatmapUnavailable] = useState(false);
  const [marketRegime, setMarketRegime] = useState<MarketRegimeState>();
  const [regimeUnavailable, setRegimeUnavailable] = useState(false);
  const [intradayMarket, setIntradayMarket] = useState<IntradayMarketState>();
  const [batchVerification, setBatchVerification] =
    useState<IntradayBatchVerificationState>();
  const [verificationBusy, setVerificationBusy] = useState(false);
  const [technicalBreadth, setTechnicalBreadth] =
    useState<MarketTechnicalBreadthState>();
  const [technicalBreadthUnavailable, setTechnicalBreadthUnavailable] =
    useState(false);
  const [selectedSecurity, setSelectedSecurity] = useState<MarketTreemapSelection>();

  const loadOverview = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch(`${API_BASE}/overview`, { signal });
      if (!response.ok) throw new Error("overview unavailable");
      const next = (await response.json()) as Overview;
      setOverview(next);
      setMessage(
        next.last_sync_at
          ? `最近同步 ${new Date(next.last_sync_at).toLocaleString("zh-CN")}`
          : "数据库结构已就绪，等待首次同步",
      );
    } catch (error) {
      if ((error as Error).name !== "AbortError") setMessage("权威数据层暂不可用");
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    // State updates occur after the external request resolves.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadOverview(controller.signal);
    return () => controller.abort();
  }, [loadOverview]);

  useEffect(() => {
    const controller = new AbortController();
    const loadIndices = async () => {
      try {
        const response = await fetch(INDEX_API, { signal: controller.signal });
        if (!response.ok) throw new Error("market indices unavailable");
        setMarketIndices((await response.json()) as MarketIndexTicker);
        setIndicesUnavailable(false);
      } catch (error) {
        if ((error as Error).name !== "AbortError") setIndicesUnavailable(true);
      }
    };
    void loadIndices();
    const timer = window.setInterval(() => void loadIndices(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  const loadBatchVerification = useCallback(async () => {
    try {
      const response = await fetch(INTRADAY_VERIFICATION_API, {
        cache: "no-store",
      });
      if (!response.ok) throw new Error("verification unavailable");
      setBatchVerification(
        (await response.json()) as IntradayBatchVerificationState,
      );
    } catch {
      setBatchVerification((current) => current);
    }
  }, []);

  useEffect(() => {
    const initialTimer = window.setTimeout(() => void loadBatchVerification(), 0);
    const timer = window.setInterval(() => void loadBatchVerification(), 60_000);
    return () => {
      window.clearTimeout(initialTimer);
      window.clearInterval(timer);
    };
  }, [loadBatchVerification]);

  useEffect(() => {
    const controller = new AbortController();
    const loadIntradayMarket = async () => {
      try {
        const response = await fetch(INTRADAY_MARKET_API, {
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("intraday market unavailable");
        setIntradayMarket((await response.json()) as IntradayMarketState);
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          // Keep the last verified snapshot during a transient polling failure.
          // This preserves the post-close "pending verification" terminal point;
          // the captured time and stale/closed state remain explicitly disclosed.
          setIntradayMarket((current) => current);
        }
      }
    };
    void loadIntradayMarket();
    const timer = window.setInterval(() => void loadIntradayMarket(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const loadRegime = async () => {
      try {
        const response = await fetch(REGIME_API, { signal: controller.signal });
        if (!response.ok) throw new Error("market regime unavailable");
        setMarketRegime((await response.json()) as MarketRegimeState);
        setRegimeUnavailable(false);
      } catch (error) {
        if ((error as Error).name !== "AbortError") setRegimeUnavailable(true);
      }
    };
    void loadRegime();
    const timer = window.setInterval(() => void loadRegime(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const loadTechnicalBreadth = async () => {
      try {
        const response = await fetch(TECHNICAL_BREADTH_API, {
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("market technical breadth unavailable");
        setTechnicalBreadth(
          (await response.json()) as MarketTechnicalBreadthState,
        );
        setTechnicalBreadthUnavailable(false);
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setTechnicalBreadthUnavailable(true);
        }
      }
    };
    void loadTechnicalBreadth();
    const timer = window.setInterval(() => void loadTechnicalBreadth(), 300_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const loadResearch = async () => {
      const [advancement, risk, stability] = await Promise.all([
        optionalJson<AdvancementOverview>(ADVANCEMENT_API),
        optionalJson<RiskOverview>(RISK_API),
        optionalJson<StabilityOverview>(STABILITY_API),
      ]);
      setResearchPulse({ advancement, risk, stability });
    };
    void loadResearch();
    const timer = window.setInterval(() => void loadResearch(), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const loadHeatmap = async () => {
      try {
        const response = await fetch(HEATMAP_API, { signal: controller.signal });
        if (!response.ok) throw new Error("market heatmap unavailable");
        setMarketHeatmap((await response.json()) as MarketHeatmapState);
        setHeatmapUnavailable(false);
      } catch (error) {
        if ((error as Error).name !== "AbortError") setHeatmapUnavailable(true);
      }
    };
    void loadHeatmap();
    const timer = window.setInterval(() => void loadHeatmap(), 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!job || !["queued", "running"].includes(job.status)) return;
    const timer = window.setInterval(async () => {
      const response = await fetch(`${API_BASE}/sync/jobs/${job.id}`);
      if (!response.ok) return;
      const next = (await response.json()) as SyncJob;
      setJob(next);
      if (["succeeded", "partial", "failed"].includes(next.status)) {
        setBusy(false);
        setMessage(
          next.status === "failed"
            ? "同步失败，请检查数据源连通性与批次记录"
            : next.status === "partial"
              ? "同步部分完成，存在未通过质量门禁的批次"
              : "可信基础数据同步完成",
        );
        await loadOverview();
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [job, loadOverview]);

  async function startSync() {
    setBusy(true);
    setMessage("正在创建可信数据同步任务");
    try {
      const response = await authFetch(`${API_BASE}/sync/foundation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (!response.ok) throw new Error("sync unavailable");
      const created = (await response.json()) as { job_id: string; status: "queued" };
      setJob({ id: created.job_id, status: created.status });
      setMessage("同步任务已进入队列");
    } catch {
      setBusy(false);
      setMessage("无法启动同步，请检查 API、数据库和数据源配置");
    }
  }

  async function verifyAllClosedSnapshots() {
    if (!batchVerification || batchVerification.session !== "closed") return;
    const accepted = window.confirm(
      `确认核验 ${batchVerification.trade_date ?? "当日"} 全市场收盘快照？\n\n系统将逐只检查交易日、来源、OHLC关系、价格范围及成交量额；异常项不会确认。结果仅作人工执行参考，不升级为权威日线。`,
    );
    if (!accepted) return;
    setVerificationBusy(true);
    try {
      const response = await authFetch(INTRADAY_VERIFICATION_API, {
        method: "POST",
      });
      const body = (await response.json()) as IntradayBatchVerificationState & {
        detail?: string;
      };
      if (!response.ok) throw new Error(body.detail ?? "全市场收盘快照核验失败");
      setBatchVerification(body);
      setMessage(
        body.failed_count > 0
          ? `全量核验完成：通过 ${body.passed_count}，异常 ${body.failed_count}`
          : `全量核验完成：${body.confirmed_count}/${body.eligible_count} 已确认`,
      );
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "全市场收盘快照核验失败");
    } finally {
      setVerificationBusy(false);
    }
  }

  const cards = [
    ["证券主数据", numberText(overview?.security_count), "Tushare · 证券主键"],
    ["证券版本", numberText(overview?.security_version_count), "历史时点版本"],
    ["日线记录", numberText(overview?.daily_bar_count), "PostgreSQL 权威层"],
    ["交易日覆盖", numberText(overview?.daily_trade_date_count), "已验收日期"],
    [
      "当前范围质量问题",
      numberText(overview?.open_quality_issues),
      overview
        ? `错误 ${numberText(overview.open_quality_error_count)} · 警告 ${numberText(overview.open_quality_warning_count)}`
        : "批次级质量门禁",
    ],
    ["数据库规模", byteText(overview?.database_size_bytes), "当前权威库"],
  ];

  const tickerEntries = [
    {
      key: "sync",
      content: (
        <span className="market-ticker-sync">
          <span className={overview?.schema_ready ? "live-dot" : "live-dot pending"} />
          <strong>{message}</strong>
          {job && <em>任务 {job.id.slice(0, 8)} · {job.status}</em>}
        </span>
      ),
    },
    ...(marketIndices?.items.map((item) => {
      const change = Number(item.change_pct);
      return {
        key: item.code,
        content: (
          <span className="market-index-quote" title={`${item.code} · ${item.trade_date}`}>
            <strong>{item.name}</strong>
            <span className="market-index-price">{indexPrice(item.price)}</span>
            <em className={change > 0 ? "up" : change < 0 ? "down" : "flat"}>
              {signedPercent(item.change_pct)}
            </em>
          </span>
        ),
      };
    }) ?? []),
    {
      key: "source",
      content: (
        <span className={`market-ticker-source ${indicesUnavailable ? "warning" : ""}`}>
          {marketIndices
            ? `通达信 · ${marketIndices.snapshot_type === "intraday" ? "分钟级盘中快照" : "盘后快照"} · 数据日 ${marketIndices.data_date} · ${marketIndices.received_count}/${marketIndices.requested_count} 指数 · 60秒检查`
            : indicesUnavailable
              ? "通达信指数行情暂不可用，等待自动重试"
              : "正在获取通达信重要指数行情"}
        </span>
      ),
    },
  ];

  const selectedIndex =
    marketIndices?.items.find((item) => item.code === selectedIndexCode) ??
    marketIndices?.items[0];
  const chartSeries = useMemo<VerifiedSeries[]>(
    () =>
      selectedIndex
        ? [
            {
              name: selectedIndex.name,
              source: "通达信 TDX",
              version: `tdx-${selectedIndex.trade_date}`,
              points: selectedIndex.history.map((point) => ({
                timestamp: point.trade_date,
                value: Number(point.close),
              })),
            },
          ]
        : [],
    [selectedIndex],
  );
  const maxMove = Math.max(
    0.01,
    ...(marketIndices?.items.map((item) => Math.abs(Number(item.change_pct))) ?? []),
  );

  const advancement = researchPulse.advancement;
  const risk = researchPulse.risk;
  const stability = researchPulse.stability;
  const observedDays =
    stability?.forward_observation_day_count ?? risk?.forward_observation_day_count;
  const minimumDays = stability?.minimum_gate_day_count;
  const remainingStabilityDays =
    observedDays !== undefined && minimumDays !== undefined
      ? Math.max(0, minimumDays - observedDays)
      : undefined;
  const stReady =
    advancement !== undefined &&
    advancement.open_trade_day_count > 0 &&
    advancement.st_status_ready_days === advancement.open_trade_day_count;
  const limitReady =
    advancement !== undefined &&
    advancement.open_trade_day_count > 0 &&
    advancement.price_limit_ready_days === advancement.open_trade_day_count;
  const intradayAvailable = Boolean(
    intradayMarket?.status === "ready"
    && intradayMarket.snapshot
    && intradayMarket.heatmap
    && intradayMarket.regime,
  );
  const intradayRegime = intradayRegimeView(intradayMarket);
  const useIntradaySnapshot = Boolean(
    intradayAvailable
    && intradayRegime
    && ["open", "lunch"].includes(
      intradayMarket?.scheduler.market_session ?? "closed",
    ),
  );
  const displayedHeatmap = useIntradaySnapshot
    ? intradayMarket?.heatmap ?? undefined
    : marketHeatmap;
  const displayedRegime = useIntradaySnapshot ? intradayRegime : marketRegime;
  const situationRegime = displayedRegime ?? marketRegime;
  const marketBreadthTotal = situationRegime
    ? situationRegime.advancers + situationRegime.decliners + situationRegime.flat
    : 0;
  const advancerShare = marketBreadthTotal > 0 && situationRegime
    ? situationRegime.advancers / marketBreadthTotal * 100
    : undefined;
  const governanceBlockCount = [
    advancement && !stReady,
    advancement && !limitReady,
    stability && stability.hard_integrity_violation_count > 0,
  ].filter(Boolean).length;
  const marketAttentionState = !situationRegime
    ? "loading"
    : Number(situationRegime.temperature_score ?? 50) < 40
      || Number(situationRegime.downside_ratio) >= 0.35
      ? "warning"
      : "ready";
  const marketAttentionTitle = !situationRegime
    ? "等待市场决策证据"
    : marketAttentionState === "warning"
      ? `${situationRegime.temperature_label} · 下跌压力 ${ratioPercent(situationRegime.downside_ratio)}`
      : `${situationRegime.temperature_label} · 市场状态可继续观察`;
  const marketAttentionDetail = situationRegime
    ? `${useIntradaySnapshot ? "盘中参考" : "收盘权威"} · ${situationRegime.trade_date} · 上涨 ${situationRegime.advancers} / 下跌 ${situationRegime.decliners}`
    : "不生成占位判断；待市场横截面、温度和广度完成同口径聚合。";

  return (
    <>
      <div className="foundation-control">
        <div
          className="market-ticker-window"
          role="status"
          aria-label="基础数据与重要指数实时状态"
        >
          <div className="market-ticker-track">
            {[0, 1].map((copy) => (
              <div className="market-ticker-group" aria-hidden={copy === 1} key={copy}>
                {tickerEntries.map((entry) => (
                  <span className="market-ticker-entry" key={`${copy}-${entry.key}`}>
                    {entry.content}
                  </span>
                ))}
              </div>
            ))}
          </div>
        </div>
        <button className="terminal-button secondary" disabled={busy} onClick={startSync}>
          {busy ? "同步执行中" : "同步权威数据"}
        </button>
        <button
          className="terminal-button secondary batch-verification-button"
          type="button"
          disabled={
            verificationBusy
            || batchVerification?.session !== "closed"
            || !batchVerification.eligible_count
            || batchVerification.status === "confirmed"
          }
          title={batchVerification?.evidence_boundary ?? "等待收盘快照批次"}
          onClick={() => void verifyAllClosedSnapshots()}
        >
          {verificationBusy
            ? "正在全量核验"
            : batchVerification?.status === "confirmed"
              ? `全量已核验 ${batchVerification.confirmed_count}/${batchVerification.eligible_count}`
              : batchVerification?.status === "partial"
                ? `核验有缺口 ${batchVerification.failed_count}项`
                : batchVerification?.status === "pending"
                  ? `核验全部快照 ${batchVerification.eligible_count}`
                  : "全量核验待收盘"}
        </button>
      </div>

      <section className="cockpit-situation-ribbon" aria-label="市场一秒态势摘要">
        <article data-state={useIntradaySnapshot ? "live" : "authority"}>
          <span>DATA CLOCK</span>
          <strong>{marketIndices?.data_date ?? overview?.latest_trade_date ?? "—"}</strong>
          <em>{useIntradaySnapshot ? "分钟级盘中参考 · 60秒检查" : "收盘权威 · 研究口径"}</em>
        </article>
        <article data-state="market">
          <span>MARKET REGIME</span>
          <strong>
            {situationRegime?.temperature_score
              ? `${Number(situationRegime.temperature_score).toFixed(1)} · ${situationRegime.temperature_label}`
              : "等待市场截面"}
          </strong>
          <em>{situationRegime ? `评分覆盖 ${ratioPercent(situationRegime.score_coverage)}` : "不生成占位判断"}</em>
        </article>
        <article data-state={advancerShare !== undefined && advancerShare >= 50 ? "up" : "down"}>
          <span>MARKET BREADTH</span>
          <strong>
            {situationRegime
              ? `${situationRegime.advancers} 涨 / ${situationRegime.decliners} 跌`
              : "等待广度证据"}
          </strong>
          <em>{advancerShare === undefined ? "—" : `上涨占比 ${advancerShare.toFixed(1)}%`}</em>
        </article>
        <article data-state={governanceBlockCount > 0 || overview?.open_quality_issues ? "warning" : "ready"}>
          <span>GOVERNANCE</span>
          <strong>{governanceBlockCount > 0 ? `${governanceBlockCount} 项研究阻断` : "关键门禁无阻断"}</strong>
          <em>{overview ? `当前范围质量问题 ${numberText(overview.open_quality_issues)}` : "正在读取治理证据"}</em>
        </article>
      </section>

      <section className="cockpit-attention-bar" data-state={marketAttentionState} aria-label="当前市场关注事项">
        <div>
          <span>NOW · 当前关注</span>
          <strong>{marketAttentionTitle}</strong>
          <em>{marketAttentionDetail}</em>
        </div>
        <div className="cockpit-attention-actions">
          <a href="#strategy-risk-status">核验人工行动</a>
          <a href="#market-heatmap">查看市场全景</a>
          <a href="#research-gates">检查研究门禁</a>
        </div>
      </section>

      <MarketOperationsPanel
        regime={displayedRegime ?? marketRegime}
        mode={useIntradaySnapshot ? "intraday" : "close"}
        capturedAt={useIntradaySnapshot ? intradayMarket?.snapshot?.captured_at : undefined}
        fallback={Boolean(
          !useIntradaySnapshot
          && intradayMarket?.snapshot
          && ["open", "lunch"].includes(intradayMarket.scheduler.market_session),
        )}
        onSelectSecurity={setSelectedSecurity}
      />

      <section className="cockpit-primary-grid">
        <header className="cockpit-zone-heading cockpit-zone-grid-heading">
          <div><span>02 · MARKET PANORAMA</span><h2>市场全景与指数联动</h2></div>
          <p>先看方向与广度，再下钻行业和个股；盘中快照与收盘权威明确标识。</p>
        </header>
        <header className="cockpit-zone-heading cockpit-zone-grid-heading cockpit-index-zone-heading">
          <div><span>03 · INDEX LINKAGE</span><h2>核心指数趋势与强弱</h2></div>
          <p>在市场热力之后核验指数路径与横截面强弱，不把单日涨跌解释为交易指令。</p>
        </header>
        <article className="terminal-panel cockpit-index-panel" id="market-overview">
          <PanelHeader
            eyebrow="VERIFIED INDEX SERIES"
            title="核心指数趋势"
            meta={
              marketIndices
                ? `通达信 · ${marketIndices.data_date} · ${marketIndices.snapshot_type === "intraday" ? "盘中动态" : "盘后快照"}`
                : "等待可信行情"
            }
          />
          <div className="cockpit-index-tabs" role="tablist" aria-label="核心指数选择">
            {marketIndices?.items.map((item) => (
              <button
                type="button"
                role="tab"
                aria-selected={selectedIndex?.code === item.code}
                className={selectedIndex?.code === item.code ? "active" : ""}
                onClick={() => setSelectedIndexCode(item.code)}
                key={item.code}
              >
                <span>{item.code}</span>
                <strong>{item.name}</strong>
              </button>
            ))}
          </div>
          <div className="cockpit-chart-facts">
            <div>
              <span>最新点位</span>
              <strong>{selectedIndex ? indexPrice(selectedIndex.price) : "—"}</strong>
            </div>
            <div>
              <span>当日涨跌</span>
              <strong
                className={
                  selectedIndex && Number(selectedIndex.change_pct) > 0
                    ? "up"
                    : selectedIndex && Number(selectedIndex.change_pct) < 0
                      ? "down"
                      : ""
                }
              >
                {selectedIndex ? signedPercent(selectedIndex.change_pct) : "—"}
              </strong>
            </div>
            <div>
              <span>数据长度</span>
              <strong>{selectedIndex ? `${selectedIndex.history.length} 日` : "—"}</strong>
            </div>
            <div>
              <span>数据截止</span>
              <strong>{selectedIndex?.trade_date ?? "—"}</strong>
            </div>
          </div>
          <VerifiedTimeSeriesChart
            series={chartSeries}
            emptyTitle="等待通达信指数序列"
            emptyDescription="仅在通达信返回真实指数历史序列后绘制，不生成占位曲线。"
          />
        </article>

        <article className="terminal-panel cockpit-rank-panel" id="index-matrix">
          <PanelHeader
            eyebrow="CROSS-INDEX MOMENTUM"
            title="指数强弱矩阵"
            meta="相对前收 · A股配色"
          />
          <div className="cockpit-index-ranking">
            {marketIndices?.items.map((item, index) => {
              const move = Number(item.change_pct);
              return (
                <div className="index-rank-row" key={item.code}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <div>
                    <strong>{item.name}</strong>
                    <i>
                      <b
                        className={move > 0 ? "up" : move < 0 ? "down" : "flat"}
                        style={{ width: `${Math.max(4, Math.abs(move) / maxMove * 100)}%` }}
                      />
                    </i>
                  </div>
                  <em className={move > 0 ? "up" : move < 0 ? "down" : "flat"}>
                    {signedPercent(item.change_pct)}
                  </em>
                </div>
              );
            })}
            {!marketIndices && (
              <div className="cockpit-data-empty">等待通达信返回真实指数横截面</div>
            )}
          </div>
          <div className="rank-source-note">
            <span>SOURCE</span>
            <strong>TDX GET_MARKET_DATA</strong>
            <em>涨跌幅由最新两根真实日线计算</em>
          </div>
        </article>

        <article className="terminal-panel cockpit-heatmap-panel" id="market-heatmap">
          <PanelHeader
            eyebrow="MARKET REGIME & TREEMAP"
            title="市场热力与状态诊断中心"
            meta={
              displayedRegime
                ? `${useIntradaySnapshot ? "盘中横截面" : "收盘权威"} · ${displayedRegime.trade_date} · ${displayedRegime.temperature_label} · 评分覆盖 ${Number(displayedRegime.score_coverage) * 100}%`
                : regimeUnavailable || heatmapUnavailable
                  ? "权威数据暂不可用"
                  : "正在聚合市场截面与状态证据"
            }
          />
          <MarketRegimeCenter
            heatmap={displayedHeatmap}
            regime={displayedRegime}
            authorityRegime={marketRegime}
            shadow={
              useIntradaySnapshot && intradayMarket?.snapshot && intradayMarket.regime
                ? {
                    tradeDate: intradayMarket.snapshot.trade_date,
                    capturedAt: intradayMarket.snapshot.captured_at,
                    temperatureScore: intradayMarket.regime.temperature_score,
                    scoreCoverage: intradayMarket.regime.score_coverage,
                    status: intradayMarket.status,
                    session: intradayMarket.scheduler.market_session,
                  }
                : undefined
            }
            unavailable={heatmapUnavailable || regimeUnavailable}
            onSelectStock={setSelectedSecurity}
            mode={useIntradaySnapshot ? "intraday" : "close"}
            snapshotMeta={
              useIntradaySnapshot && intradayMarket?.snapshot
                ? {
                    capturedAt: intradayMarket.snapshot.captured_at,
                    authorityDate: intradayMarket.snapshot.authority_date,
                    coverage: intradayMarket.snapshot.coverage_ratio,
                    minimumIndustryCoverage:
                      intradayMarket.snapshot.minimum_industry_coverage,
                    skewMs: intradayMarket.snapshot.capture_skew_ms,
                    durationMs: intradayMarket.snapshot.duration_ms,
                    status: intradayMarket.status,
                    session: intradayMarket.scheduler.market_session,
                    decision: intradayMarket.scheduler.last_decision,
                  }
                : undefined
            }
          />
          <MarketTechnicalBreadth
            data={technicalBreadth}
            unavailable={technicalBreadthUnavailable}
          />
        </article>

        <header className="cockpit-zone-heading cockpit-zone-grid-heading cockpit-governance-heading">
          <div><span>04 · RESEARCH GOVERNANCE</span><h2>研究治理与数据权威</h2></div>
          <p>门禁失败保留真实阻断；数据缺失保持空白，不用推测值美化状态。</p>
        </header>

        <article className="terminal-panel cockpit-research-panel" id="research-gates">
          <PanelHeader
            eyebrow="RESEARCH CONTROL PLANE"
            title="量化研究门禁"
            meta="与策略实验室同源"
          />
          <div className="cockpit-research-grid">
            <article data-state={stReady ? "ready" : advancement ? "blocked" : "unknown"}>
              <span>ST 状态门禁</span>
              <strong>
                {advancement
                  ? `${advancement.st_status_ready_days}/${advancement.open_trade_day_count}`
                  : "—"}
              </strong>
              <em>{stReady ? "完整" : advancement ? "阻断" : "等待证据"}</em>
            </article>
            <article data-state={limitReady ? "ready" : advancement ? "blocked" : "unknown"}>
              <span>涨跌停门禁</span>
              <strong>
                {advancement
                  ? `${advancement.price_limit_ready_days}/${advancement.open_trade_day_count}`
                  : "—"}
              </strong>
              <em>{limitReady ? "完整" : advancement ? "阻断" : "等待证据"}</em>
            </article>
            <article data-state={observedDays !== undefined ? "watch" : "unknown"}>
              <span>前瞻样本进度</span>
              <strong>
                {observedDays !== undefined && minimumDays !== undefined
                  ? `${observedDays}/${minimumDays}`
                  : "—"}
              </strong>
              <em>{governanceLabel(stability?.governance_status)}</em>
            </article>
            <article
              title={
                stability
                  ? `漂移复核 ${stability.drift_breach_count} 项 · 关键风险告警 ${stability.critical_alert_count} 项`
                  : undefined
              }
              data-state={
                risk
                  ? risk.forward_lineage_gap_day_count === 0
                    ? "ready"
                    : "blocked"
                  : "unknown"
              }
            >
              <span>前瞻血缘缺口</span>
              <strong>{risk?.forward_lineage_gap_day_count ?? "—"}</strong>
              <em>{governanceLabel(risk?.governance_status)}</em>
            </article>
            <article
              data-state={
                stability
                  ? stability.hard_integrity_violation_count === 0
                    ? "ready"
                    : "blocked"
                  : "unknown"
              }
            >
              <span>硬完整性违规</span>
              <strong>{stability?.hard_integrity_violation_count ?? "—"}</strong>
              <em>必须为 0</em>
            </article>
            <article
              data-state={
                !stability
                  ? "unknown"
                  : stability.hard_integrity_violation_count > 0
                    ? "blocked"
                    : stability.stability_gate_eligible
                      ? "ready"
                      : "watch"
              }
            >
              <span>稳定性晋级</span>
              <strong>
                {stability
                  ? stability.stability_gate_eligible
                    ? "可人工复核"
                    : stability.hard_integrity_violation_count > 0
                      ? "完整性阻断"
                      : "样本尚不足"
                  : "—"}
              </strong>
              <em>
                {remainingStabilityDays !== undefined && remainingStabilityDays > 0
                  ? `${observedDays}/${minimumDays} · 还需 ${remainingStabilityDays} 日 · 漂移观察 ${stability?.drift_breach_count ?? "—"} 项`
                  : "满足样本门槛后仅允许人工决策"}
              </em>
            </article>
          </div>
        </article>

        <article className="terminal-panel cockpit-data-panel" id="data-authority">
          <PanelHeader
            eyebrow="DATA AUTHORITY"
            title="数据资产状态"
            meta={overview?.latest_trade_date ? `截止 ${overview.latest_trade_date}` : "等待数据"}
          />
          <div className="cockpit-data-status">
            <div data-state={overview?.schema_ready ? "ready" : "unknown"}>
              <span>PostgreSQL 权威层</span>
              <strong>{overview?.schema_ready ? "结构就绪" : "读取中"}</strong>
              <em>统一配置 · 加密凭据</em>
            </div>
            <div data-state={marketIndices?.status === "ok" ? "ready" : "watch"}>
              <span>通达信指数行情</span>
              <strong>
                {marketIndices
                  ? `${marketIndices.received_count}/${marketIndices.requested_count}`
                  : "—"}
              </strong>
              <em>{indicesUnavailable ? "等待重试" : "15 秒刷新"}</em>
            </div>
            <div data-state={overview?.open_quality_issues === 0 ? "ready" : "watch"}>
              <span>当前范围质量问题</span>
              <strong>{numberText(overview?.open_quality_issues)}</strong>
              <em>
                {overview
                  ? `范围外审计 ${numberText(overview.out_of_scope_quality_issue_count)} · 不静默填补`
                  : "不静默填补"}
              </em>
            </div>
            <div data-state={overview?.last_sync_at ? "ready" : "unknown"}>
              <span>最近权威同步</span>
              <strong>
                {overview?.last_sync_at
                  ? new Date(overview.last_sync_at).toLocaleDateString("zh-CN")
                  : "—"}
              </strong>
              <em>
                {overview?.last_sync_at
                  ? new Date(overview.last_sync_at).toLocaleTimeString("zh-CN")
                  : "等待批次"}
              </em>
            </div>
          </div>
          <div className="cockpit-trust-note">
            <span>可信展示原则</span>
            <p>每个数值必须携带真实来源与截止时间；缺失数据保持空白，不以样例或模型猜测补齐。</p>
          </div>
        </article>
      </section>

      <div className="cockpit-zone-heading cockpit-assets-heading">
        <div><span>05 · DATA FOUNDATION</span><h2>可信数据基础</h2></div>
        <p>基础设施状态下沉展示，为上方每个研究结论提供资产规模、时点与质量依据。</p>
      </div>
      <section className="overview-strip cockpit-overview" aria-label="可信基础数据状态">
        {cards.map(([label, value, detail]) => (
          <article className="overview-card" key={label}>
            <div className="overview-card-top">
              <span>{label}</span>
              <strong
                className={
                  label === "当前范围质量问题" && overview?.open_quality_issues
                    ? "data-warning"
                    : overview
                      ? "data-ready"
                      : "data-waiting"
                }
              >
                {overview ? (label === "当前范围质量问题" ? "待处置" : "已核验") : "读取中"}
              </strong>
            </div>
            <div className="overview-value">{value}</div>
            <div className="overview-bottom">
              <span>{detail}</span>
            </div>
          </article>
        ))}
      </section>
      <SecurityResearchDrawer
        selection={selectedSecurity}
        onClose={() => setSelectedSecurity(undefined)}
      />
    </>
  );
}
