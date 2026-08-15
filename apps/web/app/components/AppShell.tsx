"use client";

import { type ReactNode, useEffect, useState } from "react";
import Link from "next/link";
import { GlobalSecuritySearch } from "./GlobalSecuritySearch";
import { useAuth } from "./ApplicationAuthGate";

export type ThemeMode = "dark" | "light" | "system";
export type WorkspaceLabel =
  | "市场驾驶舱"
  | "行情中心"
  | "数据治理"
  | "智能选股"
  | "因子研究"
  | "策略实验室"
  | "回测中心"
  | "组合与风险"
  | "九章AI"
  | "系统设置";

type AppShellProps = {
  active: WorkspaceLabel;
  children: ReactNode;
  showMarketStrip?: boolean;
};

type DataOverview = {
  security_count: number;
  daily_bar_count: number;
  open_quality_issues: number;
  open_quality_error_count: number;
  open_quality_warning_count: number;
  action_required_quality_issue_count: number;
  review_required_impacted_security_count: number;
  out_of_scope_quality_issue_count: number;
  latest_trade_date: string | null;
  latest_expected_stock_count: number;
  latest_daily_stock_count: number;
  latest_traded_stock_count: number;
  latest_suspended_stock_count: number;
  latest_unclassified_nontrading_stock_count: number;
  latest_daily_sources: string[];
  last_sync_at: string | null;
};

type IntradayClockState = {
  status: "ready" | "stale" | "unavailable";
  snapshot: {
    trade_date: string;
    captured_at: string;
    coverage_ratio: string | number;
    source_event_time_count: number;
    valid_security_count: number;
    timestamp_evidence_status: "verified" | "partial" | "unverified";
  } | null;
};

type AiModelState = {
  configured: boolean;
  provider: string | null;
  provider_name: string | null;
  model: string | null;
  api_key_configured: boolean;
};

type TdxConnectivityState = {
  configured: boolean;
  status: "ok" | "error" | "unconfigured";
  message: string;
  checked_at: string;
  latency_ms: number | null;
};

type ResearchSnapshotState = {
  snapshot_id: string;
  contract_version: "research-snapshot.v1";
  as_of_date: string | null;
  strategy_date: string | null;
  dates: {
    price_date: string | null;
    metric_date: string | null;
    adjustment_date: string | null;
    factor_date: string | null;
  };
  freshness_status: "current" | "lagging" | "stale" | "blocked" | "advancing";
  lag_trade_days: number | null;
};

function compactDate(value: string | null | undefined): string {
  return value ? value.slice(5) : "—";
}

function compactCount(value: number | null | undefined): string {
  return typeof value === "number" ? value.toLocaleString("zh-CN") : "—";
}

function fullDate(value: string | null | undefined): string {
  return value ?? "—";
}

function shanghaiTime(value: string | null | undefined, includeSeconds = false): string {
  if (!value) return "—";
  return new Date(value).toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    ...(includeSeconds ? { second: "2-digit" } : {}),
    hour12: false,
    timeZone: "Asia/Shanghai",
  });
}

type TaskRunnerState = {
  status: "healthy" | "stale" | "offline";
  state: string;
  queued_jobs: number;
  running_jobs: number;
};

type SidebarIconName =
  | "dashboard"
  | "market"
  | "database"
  | "filter"
  | "factor"
  | "strategy"
  | "backtest"
  | "portfolio"
  | "ai"
  | "settings";

type SidebarNavItem = {
  icon: SidebarIconName;
  label: WorkspaceLabel;
  href: string;
  status?: "建设中" | "专项";
};

const navGroups: Array<{
  label: string;
  items: SidebarNavItem[];
}> = [
  {
    label: "市场与数据",
    items: [
      { icon: "dashboard", label: "市场驾驶舱", href: "/" },
      { icon: "market", label: "行情中心", href: "/market" },
      { icon: "database", label: "数据治理", href: "/data-governance" },
    ],
  },
  {
    label: "研究与策略",
    items: [
      { icon: "filter", label: "智能选股", href: "/screener" },
      { icon: "factor", label: "因子研究", href: "/factors" },
      { icon: "strategy", label: "策略实验室", href: "/strategies" },
      { icon: "backtest", label: "回测中心", href: "/backtests" },
    ],
  },
  {
    label: "组合与智能",
    items: [
      { icon: "portfolio", label: "组合与风险", href: "/portfolio" },
      { icon: "ai", label: "九章AI", href: "/ai" },
    ],
  },
];

function SidebarNavIcon({ name }: { name: SidebarIconName }) {
  const commonProps = {
    width: 18,
    height: 18,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.75,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };

  if (name === "dashboard") {
    return <svg {...commonProps}><path d="M4 13h6V4H4v9Zm10 7h6V11h-6v9ZM4 20h6v-3H4v3Zm10-13h6V4h-6v3Z" /></svg>;
  }
  if (name === "market") {
    return <svg {...commonProps}><path d="M4 18V9m5 9V5m6 13v-7m5 7V7" /><path d="m3 12 6-5 6 4 6-6" /></svg>;
  }
  if (name === "database") {
    return <svg {...commonProps}><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" /></svg>;
  }
  if (name === "filter") {
    return <svg {...commonProps}><path d="M4 5h16l-6.2 7.2V18l-3.6 2v-7.8L4 5Z" /><path d="M8 5h8" /></svg>;
  }
  if (name === "factor") {
    return <svg {...commonProps}><path d="M5 4h14v16H5zM5 9h14M10 4v16" /><path d="m13 13 3 3m0-3-3 3" /></svg>;
  }
  if (name === "strategy") {
    return <svg {...commonProps}><path d="M9 3h6M10 3v5l-5.5 9.1A2.5 2.5 0 0 0 6.7 21h10.6a2.5 2.5 0 0 0 2.2-3.9L14 8V3" /><path d="M7 16h10" /></svg>;
  }
  if (name === "backtest") {
    return <svg {...commonProps}><path d="M4 12a8 8 0 1 0 2.3-5.7L4 8.6" /><path d="M4 4v4.6h4.6M8 15l3-3 2 2 4-5" /></svg>;
  }
  if (name === "portfolio") {
    return <svg {...commonProps}><path d="M4 7h16v12H4zM9 7V4h6v3" /><path d="M4 12h16M10 12v2h4v-2" /></svg>;
  }
  if (name === "ai") {
    return <svg {...commonProps}><path d="M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1m0-12.8-2.1 2.1m-8.6 8.6-2.1 2.1" /><circle cx="12" cy="12" r="4" /><path d="M10.5 12h3M12 10.5v3" /></svg>;
  }
  return <svg {...commonProps}><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1a1.7 1.7 0 0 0 1.9.3A1.7 1.7 0 0 0 10 3V2.8h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z" /></svg>;
}

function resolvedTheme(mode: ThemeMode): "dark" | "light" {
  if (mode !== "system") return mode;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function isThemeMode(value: unknown): value is ThemeMode {
  return value === "dark" || value === "light" || value === "system";
}

export function AppShell({ active, children, showMarketStrip = false }: AppShellProps) {
  const { user, logout } = useAuth();
  const [themeMode, setThemeMode] = useState<ThemeMode>("system");
  const [themeReady, setThemeReady] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [databaseConfigured, setDatabaseConfigured] = useState<boolean | null>(null);
  const [dataOverview, setDataOverview] = useState<DataOverview | null>(null);
  const [aiModelState, setAiModelState] = useState<AiModelState | null>(null);
  const [tdxConnectivity, setTdxConnectivity] = useState<TdxConnectivityState | null>(null);
  const [tdxConnectivityUnavailable, setTdxConnectivityUnavailable] = useState(false);
  const [researchSnapshot, setResearchSnapshot] = useState<ResearchSnapshotState | null>(null);
  const [taskRunner, setTaskRunner] = useState<TaskRunnerState | null>(null);
  const [intradayClock, setIntradayClock] = useState<IntradayClockState | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const savedTheme = window.localStorage.getItem("jiuzhang-display-mode");
      const savedCollapsed = window.localStorage.getItem("jiuzhang-sidebar-collapsed");
      if (isThemeMode(savedTheme)) setThemeMode(savedTheme);
      setCollapsed(savedCollapsed === "true");
      setThemeReady(true);
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (!showMarketStrip) return;
    let active = true;
    const refresh = async () => {
      try {
        const response = await fetch("/api/v1/market/intraday/state", {
          cache: "no-store",
        });
        if (!response.ok) throw new Error("intraday clock unavailable");
        const state = (await response.json()) as IntradayClockState;
        if (active) setIntradayClock(state);
      } catch {
        if (active) setIntradayClock(null);
      }
    };
    void refresh();
    const timer = window.setInterval(refresh, 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [showMarketStrip]);

  useEffect(() => {
    if (!themeReady) return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      document.documentElement.dataset.theme = resolvedTheme(themeMode);
      document.documentElement.dataset.displayMode = themeMode;
    };
    const handleThemeChange = (event: Event) => {
      const nextMode = (event as CustomEvent<ThemeMode>).detail;
      if (isThemeMode(nextMode)) setThemeMode(nextMode);
    };
    apply();
    window.localStorage.setItem("jiuzhang-display-mode", themeMode);
    media.addEventListener("change", apply);
    window.addEventListener("jiuzhang-theme-change", handleThemeChange);
    return () => {
      media.removeEventListener("change", apply);
      window.removeEventListener("jiuzhang-theme-change", handleThemeChange);
    };
  }, [themeMode, themeReady]);

  useEffect(() => {
    const controller = new AbortController();
    const databaseRequest = fetch("/api/v1/system/database", {
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("database state unavailable");
      return (await response.json()) as { configured?: boolean };
    });
    const overviewRequest = fetch("/api/v1/data/overview", {
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("data overview unavailable");
      return (await response.json()) as DataOverview;
    });
    const aiModelRequest = fetch("/api/v1/system/ai-model", {
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("AI model state unavailable");
      return (await response.json()) as AiModelState;
    });
    const tdxConnectivityRequest = fetch(
      "/api/v1/system/data-sources/tdx-health",
      { signal: controller.signal },
    ).then(async (response) => {
      if (!response.ok) throw new Error("TDX connectivity state unavailable");
      return (await response.json()) as TdxConnectivityState;
    });
    const researchSnapshotRequest = fetch("/api/v1/research/snapshot/current", {
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("research snapshot unavailable");
      return (await response.json()) as ResearchSnapshotState;
    });
    const taskRunnerRequest = fetch("/api/v1/system/task-runner", {
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("task runner unavailable");
      return (await response.json()) as TaskRunnerState;
    });
    void databaseRequest
      .then((state) => setDatabaseConfigured(state.configured === true))
      .catch(() => setDatabaseConfigured(null));
    void overviewRequest
      .then((state) => setDataOverview(state))
      .catch(() => setDataOverview(null));
    void aiModelRequest
      .then((state) => setAiModelState(state))
      .catch(() => setAiModelState(null));
    void tdxConnectivityRequest
      .then((state) => {
        setTdxConnectivity(state);
        setTdxConnectivityUnavailable(false);
      })
      .catch(() => {
        setTdxConnectivity(null);
        setTdxConnectivityUnavailable(true);
      });
    void researchSnapshotRequest
      .then((state) => setResearchSnapshot(state))
      .catch(() => setResearchSnapshot(null));
    void taskRunnerRequest
      .then((state) => setTaskRunner(state))
      .catch(() => setTaskRunner(null));
    return () => controller.abort();
  }, []);

  const cycleTheme = () => {
    const order: ThemeMode[] = ["system", "dark", "light"];
    const next = order[(order.indexOf(themeMode) + 1) % order.length];
    setThemeMode(next);
  };

  const toggleSidebar = () => {
    setCollapsed((current) => {
      const next = !current;
      window.localStorage.setItem("jiuzhang-sidebar-collapsed", String(next));
      return next;
    });
  };

  const systemHasError =
    taskRunner?.status === "offline" || tdxConnectivity?.status === "error";
  const systemHasPendingState =
    !dataOverview?.security_count ||
    databaseConfigured !== true ||
    taskRunner?.status !== "healthy" ||
    tdxConnectivity?.status !== "ok" ||
    !aiModelState?.configured ||
    !aiModelState.api_key_configured;
  const systemHealthTone = systemHasError
    ? "error"
    : systemHasPendingState
      ? "pending"
      : "healthy";
  const systemHealthLabel = systemHasError
    ? "系统存在异常"
    : systemHasPendingState
      ? "系统状态待核验"
      : "系统运行正常";
  const intradayReferenceReady = Boolean(
    intradayClock?.status === "ready" && intradayClock.snapshot,
  );
  const expectedStockCount = dataOverview?.latest_expected_stock_count;
  const displayedCoverageCount = intradayReferenceReady
    ? intradayClock?.snapshot?.valid_security_count
    : dataOverview?.latest_daily_stock_count;
  const dailySourceLabel = dataOverview?.latest_daily_sources?.length
    ? dataOverview.latest_daily_sources.map((source) => source.toUpperCase()).join(" / ")
    : "待核验";
  const sourceTimeEvidence = intradayClock?.snapshot
    ? intradayClock.snapshot.timestamp_evidence_status === "verified"
      ? `已验证 ${intradayClock.snapshot.source_event_time_count}/${intradayClock.snapshot.valid_security_count}`
      : intradayClock.snapshot.timestamp_evidence_status === "partial"
        ? `部分验证 ${intradayClock.snapshot.source_event_time_count}/${intradayClock.snapshot.valid_security_count}`
        : "TDX未提供逐证券源时间"
    : "无盘中快照";
  const qualityGateBlocked = Boolean(
    dataOverview && dataOverview.action_required_quality_issue_count > 0,
  );

  return (
    <div className={`app-shell ${collapsed ? "sidebar-collapsed" : ""}`}>
      <aside className={`sidebar ${collapsed ? "collapsed" : ""} ${mobileMenuOpen ? "mobile-open" : ""}`}>
        <div className="brand-row">
          <Link className="brand" href="/" aria-label="九章智研首页">
            <span className="brand-mark" aria-hidden="true">
              <span className="brand-mark-glyph">九</span>
            </span>
            <span className="brand-copy">
              <span className="brand-name" aria-label="九章智研">
                <span aria-hidden="true">九</span>
                <span aria-hidden="true">章</span>
                <span aria-hidden="true">智</span>
                <span aria-hidden="true">研</span>
              </span>
              <span className="brand-subtitle" aria-label="Quant Intelligence">
                <span aria-hidden="true">QUANT INTELLIGENCE</span>
              </span>
            </span>
          </Link>
          <button
            className="collapse-button"
            type="button"
            onClick={toggleSidebar}
            aria-label={collapsed ? "展开菜单栏" : "收缩菜单栏"}
            title={collapsed ? "展开菜单栏" : "收缩菜单栏"}
          >
            {collapsed ? "›" : "‹"}
          </button>
        </div>

        <nav className="nav-list" aria-label="主导航">
          {navGroups.map((group) => (
            <div className="nav-group" key={group.label}>
              <div className="nav-group-label">{group.label}</div>
              <div className="nav-group-items">
                {group.items.map((item) => (
                  <Link
                    aria-current={active === item.label ? "page" : undefined}
                    className={`nav-item ${active === item.label ? "active" : ""}`}
                    href={item.href}
                    key={item.label}
                    onClick={() => setMobileMenuOpen(false)}
                    title={collapsed ? `${group.label} · ${item.label}` : undefined}
                  >
                    <span className="nav-symbol">
                      <SidebarNavIcon name={item.icon} />
                    </span>
                    <span className="nav-text">{item.label}</span>
                    {item.status ? (
                      <span className="nav-capability-status">{item.status}</span>
                    ) : null}
                  </Link>
                ))}
              </div>
            </div>
          ))}
        </nav>

        <div className="sidebar-footer">
          <details className={`system-health system-health-${systemHealthTone}`}>
            <summary
              aria-label={`${systemHealthLabel}，点击查看数据源与服务详情`}
              title={collapsed ? systemHealthLabel : undefined}
            >
              <span className={`dot ${systemHealthTone === "healthy" ? "" : systemHealthTone}`} />
              <span className="system-health-copy">
                <strong>{systemHealthLabel}</strong>
                <em>数据源与服务</em>
              </span>
              <span className="system-health-chevron" aria-hidden="true">⌃</span>
            </summary>
            <div className="system-health-panel" aria-label="系统健康状态详情">
              <div className="system-health-panel-heading">
                <span>SYSTEM STATUS</span>
                <strong>{systemHealthLabel}</strong>
              </div>
              <div className="health-row">
              <span>业务数据</span>
              <span
                className={`dot ${dataOverview?.security_count ? "" : "pending"}`}
                aria-label={dataOverview?.security_count ? "可信基础数据已接入" : "等待可信数据接入"}
              />
              </div>
              <div className="health-row">
              <span>PostgreSQL</span>
              <span
                className={`dot ${databaseConfigured === true ? "" : "pending"}`}
                aria-label={
                  databaseConfigured === true
                    ? "配置已保存"
                    : databaseConfigured === false
                      ? "尚未配置"
                      : "状态不可用"
                }
              />
              </div>
              <div className="health-row">
              <span>任务执行器</span>
              <span
                className="health-value"
                title={
                  taskRunner
                    ? `状态 ${taskRunner.state} · 运行 ${taskRunner.running_jobs} · 排队 ${taskRunner.queued_jobs}`
                    : "任务执行器状态不可用"
                }
              >
                <em>
                  {taskRunner?.status === "healthy"
                    ? taskRunner.running_jobs
                      ? `运行 ${taskRunner.running_jobs}`
                      : taskRunner.queued_jobs
                        ? `排队 ${taskRunner.queued_jobs}`
                        : "就绪"
                    : taskRunner?.status === "stale"
                      ? "心跳超时"
                      : "离线"}
                </em>
                <i
                  className={`dot ${
                    taskRunner?.status === "healthy"
                      ? ""
                      : taskRunner?.status === "stale"
                        ? "pending"
                        : "error"
                  }`}
                />
              </span>
              </div>
              <div className="health-row">
              <span>通达信</span>
              <span
                className="health-value"
                title={
                  tdxConnectivity
                    ? `${tdxConnectivity.message}${
                        tdxConnectivity.latency_ms === null
                          ? ""
                          : ` · ${tdxConnectivity.latency_ms} ms`
                      }`
                    : tdxConnectivityUnavailable
                      ? "通达信通信状态不可用"
                      : "正在检测通达信通信状态"
                }
              >
                <em>
                  {tdxConnectivity?.status === "ok"
                    ? "通信正常"
                    : tdxConnectivity?.status === "error"
                      ? "通信异常"
                      : tdxConnectivity?.status === "unconfigured"
                        ? "未配置"
                        : tdxConnectivityUnavailable
                          ? "状态不可用"
                          : "检测中"}
                </em>
                <i
                  className={`dot ${
                    tdxConnectivity?.status === "ok"
                      ? ""
                      : tdxConnectivity?.status === "error"
                        ? "error"
                        : "pending"
                  }`}
                  aria-label={
                    tdxConnectivity?.message ??
                    (tdxConnectivityUnavailable
                      ? "通达信通信状态不可用"
                      : "正在检测通达信通信状态")
                  }
                />
              </span>
              </div>
              <div className="health-row">
              <span>{aiModelState?.provider_name ?? "AI模型"}</span>
              <span
                className="health-value"
                title={aiModelState?.model ?? "AI模型状态"}
              >
                <em>
                  {aiModelState?.configured
                    ? aiModelState.model ?? "已配置"
                    : aiModelState === null
                      ? "状态不可用"
                      : "未配置"}
                </em>
                <i
                  className={`dot ${
                    aiModelState?.configured &&
                    aiModelState.api_key_configured
                      ? ""
                      : "pending"
                  }`}
                  aria-label={
                    aiModelState?.configured &&
                    aiModelState.api_key_configured
                      ? `${aiModelState.provider_name ?? "AI模型"}已配置，当前模型${aiModelState.model ?? "未知"}`
                      : aiModelState === null
                        ? "AI模型状态不可用"
                        : "AI模型尚未配置"
                  }
                />
              </span>
              </div>
            </div>
          </details>
          <Link
            aria-current={active === "系统设置" ? "page" : undefined}
            className={`nav-item sidebar-settings-link ${active === "系统设置" ? "active" : ""}`}
            href="/settings"
            onClick={() => setMobileMenuOpen(false)}
            title={collapsed ? "系统设置" : undefined}
          >
            <span className="nav-symbol">
              <SidebarNavIcon name="settings" />
            </span>
            <span className="nav-text">系统设置</span>
          </Link>
        </div>
      </aside>
      <button
        className={`sidebar-backdrop ${mobileMenuOpen ? "visible" : ""}`}
        type="button"
        aria-label="关闭主导航"
        onClick={() => setMobileMenuOpen(false)}
      />

      <div className="main-column">
        <header className="topbar">
          <button
            className="mobile-nav-button"
            type="button"
            aria-label="打开主导航"
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen(true)}
          >
            <span aria-hidden="true" />
            <span aria-hidden="true" />
            <span aria-hidden="true" />
          </button>
          {showMarketStrip ? (
            <div className="market-strip data-authority-strip" aria-label="数据权威状态">
              <div className="data-authority-item data-authority-basis">
                <span>{intradayReferenceReady ? "盘中参考" : "数据基准"}</span>
                <strong>
                  {intradayReferenceReady
                    ? `${fullDate(intradayClock?.snapshot?.trade_date)} ${shanghaiTime(intradayClock?.snapshot?.captured_at)}`
                    : `${fullDate(dataOverview?.latest_trade_date)} 收盘`}
                </strong>
              </div>
              <div className="data-authority-item data-authority-coverage">
                <span>证券覆盖</span>
                <strong>{`${compactCount(displayedCoverageCount)} / ${compactCount(expectedStockCount)}`}</strong>
              </div>
              <div
                className="data-authority-item data-authority-market-state"
                data-state={dataOverview?.latest_unclassified_nontrading_stock_count ? "warning" : "ready"}
              >
                <span>{intradayReferenceReady ? "源时间" : "交易状态"}</span>
                <strong>
                  {intradayReferenceReady
                    ? sourceTimeEvidence
                    : `成交 ${compactCount(dataOverview?.latest_traded_stock_count)} · 停牌 ${compactCount(dataOverview?.latest_suspended_stock_count)}${
                        dataOverview?.latest_unclassified_nontrading_stock_count
                          ? ` · 待核 ${compactCount(dataOverview.latest_unclassified_nontrading_stock_count)}`
                          : ""
                      }`}
                </strong>
              </div>
              <div
                className="data-authority-item data-authority-quality"
                data-state={qualityGateBlocked ? "blocked" : "ready"}
              >
                <span>质量门禁</span>
                <strong>
                  {dataOverview
                    ? `${qualityGateBlocked ? "阻断" : "可用"} · 阻断 ${dataOverview.action_required_quality_issue_count} · 待复核 ${dataOverview.review_required_impacted_security_count}`
                    : "正在核验"}
                </strong>
              </div>
              <details className="data-evidence-details">
                <summary>证据详情</summary>
                <div className="data-evidence-panel">
                  <header>
                    <span>DATA AUTHORITY</span>
                    <strong>数据证据与使用边界</strong>
                  </header>
                  <dl>
                    <div><dt>权威层</dt><dd>PostgreSQL有效日线</dd></div>
                    <div><dt>日线来源</dt><dd>{dailySourceLabel}</dd></div>
                    <div><dt>末次盘中采集</dt><dd>{intradayClock?.snapshot ? `${fullDate(intradayClock.snapshot.trade_date)} ${shanghaiTime(intradayClock.snapshot.captured_at, true)}` : "无"}</dd></div>
                    <div><dt>源时间证据</dt><dd>{sourceTimeEvidence}</dd></div>
                  </dl>
                  <p>盘中快照仅作人工参考，不参与收盘研究、因子计算或回测。</p>
                </div>
              </details>
            </div>
          ) : (
            <div className="topbar-context">
              <span className="eyebrow">SYSTEM CONTROL</span>
              <span>{active}</span>
            </div>
          )}
          <div className="top-actions">
            <div
              className={`snapshot-chip snapshot-${researchSnapshot?.freshness_status ?? "blocked"}`}
              title={
                researchSnapshot
                  ? `统一快照 ${researchSnapshot.snapshot_id}\n权威行情日 ${researchSnapshot.dates.price_date ?? "—"}\n研究输入截止 ${researchSnapshot.as_of_date ?? "—"}\n策略截止 ${researchSnapshot.strategy_date ?? "—"}`
                  : "统一研究快照暂不可用"
              }
              aria-label="统一研究快照"
            >
              <span>DATA / RESEARCH</span>
              <strong>
                {researchSnapshot
                  ? `行情 ${researchSnapshot.dates.price_date ?? "—"} · 研 ${compactDate(researchSnapshot.as_of_date)}`
                  : "未绑定"}
              </strong>
            </div>
            {active !== "系统设置" ? <GlobalSecuritySearch /> : null}
            <button
              className="icon-button"
              type="button"
              onClick={cycleTheme}
              aria-label={`当前显示模式：${themeMode}，点击切换`}
              title="切换显示模式"
            >
              {themeMode === "dark" ? "夜" : themeMode === "light" ? "昼" : "自"}
            </button>
            <Link className="icon-button icon-link" href="/settings" aria-label="打开系统设置">
              ⚙
            </Link>
            <div className="account-control">
              <button className="account-chip" type="button" title={`${user.display_name} · ${user.role_name}`}>
                <span>{user.display_name.slice(0, 1)}</span>
                <div><strong>{user.username}</strong><em>{user.role_name}</em></div>
              </button>
              <button className="account-logout" type="button" onClick={() => void logout()}>退出</button>
            </div>
          </div>
        </header>
        {children}
      </div>
    </div>
  );
}
