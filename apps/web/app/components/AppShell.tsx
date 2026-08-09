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
  out_of_scope_quality_issue_count: number;
  last_sync_at: string | null;
};

type AiModelState = {
  configured: boolean;
  provider: "mimo" | null;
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
  freshness_status: "current" | "lagging" | "stale" | "blocked" | "advancing";
  lag_trade_days: number | null;
};

type TaskRunnerState = {
  status: "healthy" | "stale" | "offline";
  state: string;
  queued_jobs: number;
  running_jobs: number;
};

const navItems: Array<{
  symbol: string;
  label: WorkspaceLabel;
  href: string;
  status?: "建设中" | "专项";
}> = [
  { symbol: "⌂", label: "市场驾驶舱", href: "/" },
  { symbol: "⌁", label: "行情中心", href: "/market" },
  { symbol: "▤", label: "数据治理", href: "/data-governance" },
  { symbol: "◇", label: "智能选股", href: "/screener" },
  { symbol: "▦", label: "因子研究", href: "/factors" },
  { symbol: "△", label: "策略实验室", href: "/strategies" },
  { symbol: "◎", label: "回测中心", href: "/backtests" },
  { symbol: "◫", label: "组合与风险", href: "/portfolio" },
  { symbol: "九", label: "九章AI", href: "/ai" },
];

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
  const [databaseConfigured, setDatabaseConfigured] = useState<boolean | null>(null);
  const [dataOverview, setDataOverview] = useState<DataOverview | null>(null);
  const [aiModelState, setAiModelState] = useState<AiModelState | null>(null);
  const [tdxConnectivity, setTdxConnectivity] = useState<TdxConnectivityState | null>(null);
  const [tdxConnectivityUnavailable, setTdxConnectivityUnavailable] = useState(false);
  const [researchSnapshot, setResearchSnapshot] = useState<ResearchSnapshotState | null>(null);
  const [taskRunner, setTaskRunner] = useState<TaskRunnerState | null>(null);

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

  return (
    <div className={`app-shell ${collapsed ? "sidebar-collapsed" : ""}`}>
      <aside className={`sidebar ${collapsed ? "collapsed" : ""}`}>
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

        <div className="nav-label">研究工作区</div>
        <nav className="nav-list" aria-label="主导航">
          {navItems.map((item) => (
            <Link
              className={`nav-item ${active === item.label ? "active" : ""}`}
              href={item.href}
              key={item.label}
              title={collapsed ? item.label : undefined}
            >
              <span className="nav-symbol" aria-hidden="true">
                {item.symbol}
              </span>
              <span className="nav-text">{item.label}</span>
              {item.status ? (
                <span className="nav-capability-status">{item.status}</span>
              ) : null}
            </Link>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="system-health" aria-label="系统健康状态">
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
              <span>MiMo</span>
              <span
                className="health-value"
                title={aiModelState?.model ?? "小米MiMo状态"}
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
                      ? `MiMo已配置，当前模型${aiModelState.model ?? "未知"}`
                      : aiModelState === null
                        ? "MiMo状态不可用"
                        : "MiMo尚未配置"
                  }
                />
              </span>
            </div>
          </div>
          <Link
            className={`nav-item ${active === "系统设置" ? "active" : ""}`}
            href="/settings"
            title={collapsed ? "系统设置" : undefined}
          >
            <span className="nav-symbol" aria-hidden="true">
              ⚙
            </span>
            <span className="nav-text">系统设置</span>
          </Link>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          {showMarketStrip ? (
            <div className="market-strip verified-strip" aria-label="可信数据状态">
              <div className="ticker">
                <span className="ticker-name">最近同步</span>
                <span className="ticker-value">
                  {dataOverview?.last_sync_at
                    ? new Date(dataOverview.last_sync_at).toLocaleString("zh-CN")
                    : "—"}
                </span>
              </div>
              <div className="ticker">
                <span className="ticker-name">质量状态</span>
                <span className="ticker-value">
                  {dataOverview
                    ? dataOverview.open_quality_issues
                      ? `${dataOverview.open_quality_issues} 项当前范围待处理 · ${dataOverview.out_of_scope_quality_issue_count} 项范围外审计`
                      : "通过"
                    : "未校验"}
                </span>
              </div>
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
                  ? `研究快照 ${researchSnapshot.snapshot_id}\n输入截止 ${researchSnapshot.as_of_date ?? "—"}\n策略截止 ${researchSnapshot.strategy_date ?? "—"}`
                  : "统一研究快照暂不可用"
              }
              aria-label="统一研究快照"
            >
              <span>SNAPSHOT</span>
              <strong>
                {researchSnapshot
                  ? `${researchSnapshot.as_of_date ?? "—"} · ${researchSnapshot.snapshot_id.slice(0, 8)}`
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
