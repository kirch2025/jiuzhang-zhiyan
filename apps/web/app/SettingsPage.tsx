"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AppShell, type ThemeMode } from "./components/AppShell";
import { AutomationSettings } from "./components/AutomationSettings";
import { AiModelSettings, DataSourcesSettings } from "./components/CredentialSettings";
import { ResearchPageHeader } from "./components/ResearchPageHeader";
import { authFetch } from "./components/ApplicationAuthGate";
import { UserAccessSettings } from "./components/UserAccessSettings";
import { AuditTrailSettings } from "./components/AuditTrailSettings";
import { ManualAccountSettings } from "./components/ManualAccountSettings";

type SettingsTab = "overview" | "appearance" | "database" | "data" | "automation" | "ai" | "manual" | "users" | "reports" | "security";
type ConnectionState = "idle" | "testing" | "saving" | "success" | "error";
type HealthState = "loading" | "ready" | "pending" | "unavailable";

type DatabaseForm = {
  host: string;
  port: string;
  username: string;
  password: string;
  database: string;
  sslmode: string;
};

type DatabasePayload = {
  host: string;
  port: number;
  username: string;
  password: string;
  database: string;
  sslmode: string;
};

const tabGroups: Array<{
  label: string;
  tabs: Array<{ id: SettingsTab; label: string; symbol: string; note: string }>;
}> = [
  {
    label: "控制台",
    tabs: [{ id: "overview", label: "配置总览", symbol: "⌂", note: "就绪度与配置边界" }],
  },
  {
    label: "基础环境",
    tabs: [
      { id: "appearance", label: "外观显示", symbol: "◐", note: "主题与设备偏好" },
      { id: "database", label: "数据库", symbol: "▤", note: "PostgreSQL权威库" },
    ],
  },
  {
    label: "数据与计算",
    tabs: [
      { id: "data", label: "数据源", symbol: "⌁", note: "优先级与故障切换" },
      { id: "automation", label: "任务调度", symbol: "◷", note: "统一任务与有界执行" },
      { id: "ai", label: "AI模型", symbol: "九", note: "多供应商受控推理" },
    ],
  },
  {
    label: "业务账户",
    tabs: [
      { id: "manual", label: "实操账户", symbol: "¥", note: "资金、策略、风险与审计" },
    ],
  },
  {
    label: "治理策略",
    tabs: [
      { id: "users", label: "用户与权限", symbol: "◉", note: "账号、角色、会话与审计" },
      { id: "reports", label: "报告通知", symbol: "▧", note: "规划中，暂不可配置" },
      { id: "security", label: "安全审计", symbol: "◇", note: "统一事件与哈希链" },
    ],
  },
];

const themeOptions: Array<{ value: ThemeMode; label: string; note: string }> = [
  { value: "dark", label: "深色", note: "低光专业工作台" },
  { value: "light", label: "浅色", note: "明亮阅读环境" },
  { value: "system", label: "跟随系统", note: "自动同步设备" },
];

const initialDatabase: DatabaseForm = {
  host: "127.0.0.1",
  port: "5432",
  username: "postgres",
  password: "",
  database: "jiu",
  sslmode: "prefer",
};

function readTheme(): ThemeMode {
  const saved = window.localStorage.getItem("jiuzhang-display-mode");
  return saved === "dark" || saved === "light" || saved === "system" ? saved : "system";
}

export function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>("overview");
  const [themeMode, setThemeMode] = useState<ThemeMode>("system");
  const [database, setDatabase] = useState<DatabaseForm>(initialDatabase);
  const [configured, setConfigured] = useState(false);
  const [connectionState, setConnectionState] = useState<ConnectionState>("idle");
  const [connectionMessage, setConnectionMessage] = useState("读取数据库配置中…");
  const [testedPayload, setTestedPayload] = useState<DatabasePayload | null>(null);
  const [health, setHealth] = useState<Record<"database" | "data" | "automation" | "ai", HealthState>>({
    database: "loading",
    data: "loading",
    automation: "loading",
    ai: "loading",
  });
  const [overviewDetail, setOverviewDetail] = useState({
    data: "读取数据源顺序中",
    automation: "读取调度状态中",
    ai: "读取模型状态中",
  });

  useEffect(() => {
    const timer = window.setTimeout(() => setThemeMode(readTheme()), 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const requested = new URLSearchParams(window.location.search).get("tab");
      if (requested && tabGroups.some((group) => group.tabs.some((tab) => tab.id === requested))) {
        setActiveTab(requested as SettingsTab);
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/v1/system/database", { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("读取配置失败");
        return (await response.json()) as {
          configured: boolean;
          host?: string;
          port?: number;
          username?: string;
          database?: string;
          sslmode?: string;
        };
      })
      .then((state) => {
        setConfigured(state.configured);
        setHealth((current) => ({ ...current, database: state.configured ? "ready" : "pending" }));
        setDatabase((current) => ({
          ...current,
          host: state.host ?? current.host,
          port: String(state.port ?? current.port),
          username: state.username ?? current.username,
          database: state.database ?? current.database,
          sslmode: state.sslmode ?? current.sslmode,
        }));
        setConnectionMessage(state.configured ? "数据库配置已安全保存" : "尚未保存数据库配置");
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          setHealth((current) => ({ ...current, database: "unavailable" }));
          setConnectionState("error");
          setConnectionMessage("无法连接后端配置服务");
        }
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const inspect = async <T,>(endpoint: string): Promise<T> => {
      const response = await fetch(endpoint, { signal: controller.signal });
      if (!response.ok) throw new Error("status unavailable");
      return (await response.json()) as T;
    };

    void inspect<{ configured: boolean; priority?: string[] }>("/api/v1/system/data-sources")
      .then((state) => {
        setHealth((current) => ({ ...current, data: state.configured ? "ready" : "pending" }));
        setOverviewDetail((current) => ({
          ...current,
          data: state.priority?.length ? state.priority.join(" → ") : "尚未配置数据源优先级",
        }));
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          setHealth((current) => ({ ...current, data: "unavailable" }));
          setOverviewDetail((current) => ({ ...current, data: "配置服务暂不可用" }));
        }
      });

    void inspect<{ configured: boolean; enabled: boolean; scheduler_running: boolean; next_check_at?: string | null }>(
      "/api/v1/system/automation/daily-sync",
    )
      .then((state) => {
        setHealth((current) => ({ ...current, automation: state.configured ? "ready" : "pending" }));
        setOverviewDetail((current) => ({
          ...current,
          automation: !state.configured
            ? "尚未保存自动任务"
            : state.enabled && state.scheduler_running
              ? "自动调度运行中"
              : state.enabled
                ? "已启用，等待调度服务"
                : "自动同步已关闭",
        }));
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          setHealth((current) => ({ ...current, automation: "unavailable" }));
          setOverviewDetail((current) => ({ ...current, automation: "调度状态暂不可用" }));
        }
      });

    void inspect<{ configured: boolean; provider_name?: string; model?: string }>("/api/v1/system/ai-model")
      .then((state) => {
        setHealth((current) => ({ ...current, ai: state.configured ? "ready" : "pending" }));
        setOverviewDetail((current) => ({
          ...current,
          ai: state.configured
            ? `${state.provider_name ?? "AI模型"} · ${state.model ?? "模型ID待核验"}`
            : "尚未配置AI供应商与API Key",
        }));
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          setHealth((current) => ({ ...current, ai: "unavailable" }));
          setOverviewDetail((current) => ({ ...current, ai: "模型配置服务暂不可用" }));
        }
      });

    return () => controller.abort();
  }, []);

  const readyCount = useMemo(
    () => Object.values(health).filter((state) => state === "ready").length,
    [health],
  );
  const activeTabMeta = useMemo(
    () => tabGroups
      .flatMap((group) => group.tabs.map((tab) => ({ ...tab, group: group.label })))
      .find((tab) => tab.id === activeTab)!,
    [activeTab],
  );
  const coreHealthByTab = useMemo<Partial<Record<SettingsTab, HealthState>>>(() => ({
    database: health.database,
    data: health.data,
    automation: health.automation,
    ai: health.ai,
  }), [health]);
  const loadingHealth = Object.values(health).some((state) => state === "loading");
  const updateDataHealth = useCallback((state: Exclude<HealthState, "loading">) => {
    setHealth((current) => ({ ...current, data: state }));
  }, []);
  const updateAutomationHealth = useCallback((state: Exclude<HealthState, "loading">) => {
    setHealth((current) => ({ ...current, automation: state }));
  }, []);
  const updateAiHealth = useCallback((state: Exclude<HealthState, "loading">) => {
    setHealth((current) => ({ ...current, ai: state }));
  }, []);

  const selectTheme = (mode: ThemeMode) => {
    setThemeMode(mode);
    window.localStorage.setItem("jiuzhang-display-mode", mode);
    window.dispatchEvent(new CustomEvent<ThemeMode>("jiuzhang-theme-change", { detail: mode }));
  };

  const selectSettingsTab = (tab: SettingsTab) => {
    setActiveTab(tab);
    const url = new URL(window.location.href);
    if (tab === "overview") url.searchParams.delete("tab");
    else url.searchParams.set("tab", tab);
    window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
  };

  const updateDatabase = (field: keyof DatabaseForm, value: string) => {
    setDatabase((current) => ({ ...current, [field]: value }));
    setTestedPayload(null);
    if (connectionState !== "idle") {
      setConnectionState("idle");
      setConnectionMessage("配置已修改，请重新测试连接");
    }
  };

  const payload = (): DatabasePayload => ({
    host: database.host.trim(),
    port: Number(database.port),
    username: database.username.trim(),
    password: database.password,
    database: database.database.trim(),
    sslmode: database.sslmode,
  });

  const testConnection = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const nextPayload = payload();
    setConnectionState("testing");
    setConnectionMessage("正在验证PostgreSQL连接与权限…");
    try {
      const response = await authFetch("/api/v1/system/database/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(nextPayload),
      });
      const result = (await response.json()) as { ok?: boolean; message?: string; detail?: string };
      if (!response.ok || !result.ok) {
        throw new Error(result.detail ?? result.message ?? "连接失败");
      }
      setTestedPayload(nextPayload);
      setConnectionState("success");
      setConnectionMessage("连接测试通过，可以保存");
    } catch (error) {
      setTestedPayload(null);
      setConnectionState("error");
      setConnectionMessage(error instanceof Error ? error.message : "连接失败");
    }
  };

  const saveConnection = async () => {
    if (!testedPayload) return;
    setConnectionState("saving");
    setConnectionMessage("正在加密保存数据库配置…");
    try {
      const response = await authFetch("/api/v1/system/database", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(testedPayload),
      });
      const result = (await response.json()) as { configured?: boolean; detail?: string };
      if (!response.ok || !result.configured) {
        throw new Error(result.detail ?? "保存失败");
      }
      setConfigured(true);
      setHealth((current) => ({ ...current, database: "ready" }));
      setDatabase((current) => ({ ...current, password: "" }));
      setTestedPayload(null);
      setConnectionState("success");
      setConnectionMessage("数据库配置已加密保存");
    } catch (error) {
      setConnectionState("error");
      setConnectionMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <AppShell active="系统设置">
      <main className="content settings-page settings-control-center institutional-workspace">
        <ResearchPageHeader
          code="SYSTEM CONTROL PLANE · CONFIGURATION"
          title="系统设置"
          description="统一管理运行环境、权威数据连接、自动调度、受控模型与治理策略"
          authorityLabel="CONFIGURATION READINESS"
          status={loadingHealth ? "正在核验核心配置" : `${readyCount}/4 项核心配置就绪`}
          detail="敏感凭据只以密文落盘，页面与接口不回传明文"
          action={<Link href="/">返回市场驾驶舱</Link>}
        />

        <div className="settings-layout">
          <aside className="settings-sidebar">
            <div className="settings-sidebar-heading">
              <span>CONFIGURATION MAP</span>
              <strong>设置导航</strong>
              <p>按环境、计算、账户与治理分区，核心状态来自真实接口。</p>
            </div>
            <nav className="settings-tabs" aria-label="设置分类" role="tablist">
              {tabGroups.map((group) => (
                <section className="settings-tab-group" key={group.label}>
                  <strong>{group.label}</strong>
                  {group.tabs.map((tab) => {
                    const tabHealth = coreHealthByTab[tab.id];
                    return (
                      <button
                        className={`settings-tab ${activeTab === tab.id ? "active" : ""}`}
                        data-health={tabHealth ?? undefined}
                        type="button"
                        role="tab"
                        id={`settings-tab-${tab.id}`}
                        key={tab.id}
                        onClick={() => selectSettingsTab(tab.id)}
                        aria-controls={`settings-panel-${tab.id}`}
                        aria-selected={activeTab === tab.id}
                        tabIndex={activeTab === tab.id ? 0 : -1}
                      >
                        <span className="settings-tab-symbol" aria-hidden="true">{tab.symbol}</span>
                        <span className="settings-tab-copy"><b>{tab.label}</b><small>{tab.note}</small></span>
                        {tabHealth ? <i className="settings-tab-health" aria-label={healthText[tabHealth]} /> : null}
                      </button>
                    );
                  })}
                </section>
              ))}
            </nav>
            <div className="settings-sidebar-summary">
              <div><span>核心配置</span><strong>{loadingHealth ? "核验中" : `${readyCount}/4`}</strong></div>
              <div className="settings-sidebar-progress" aria-label={`核心配置就绪 ${readyCount}/4`}>
                <i style={{ width: `${readyCount * 25}%` }} />
              </div>
              <p>敏感凭据只允许覆盖写入，任何页面均不回显明文。</p>
            </div>
          </aside>

          <section
            className="settings-content"
            id={`settings-panel-${activeTab}`}
            role="tabpanel"
            aria-labelledby={`settings-tab-${activeTab}`}
          >
            <div className="settings-context-bar">
              <span>{activeTabMeta.group}</span>
              <strong>{activeTabMeta.label}</strong>
              <em>{activeTabMeta.note}</em>
            </div>
            {activeTab === "overview" && (
              <SettingsOverview
                health={health}
                database={database}
                dataDetail={overviewDetail.data}
                automationDetail={overviewDetail.automation}
                aiDetail={overviewDetail.ai}
                onOpen={selectSettingsTab}
              />
            )}
            {activeTab === "appearance" && (
              <>
                <div className="settings-content-header">
                  <div>
                    <h2>外观显示</h2>
                    <p>设置工作台主题。更改立即生效，并保存在当前设备。</p>
                  </div>
                </div>
                <div className="settings-appearance-layout">
                  <section className="settings-card">
                    <div className="settings-section-label"><span>DISPLAY MODE</span><strong>工作台主题</strong></div>
                    <div className="theme-options">
                      {themeOptions.map((option) => (
                        <button
                          className="theme-option"
                          data-testid={`theme-${option.value}`}
                          type="button"
                          key={option.value}
                          aria-pressed={themeMode === option.value}
                          onClick={() => selectTheme(option.value)}
                        >
                          <div className={`theme-preview ${option.value}`} aria-hidden="true">
                            <i className="theme-preview-rail" />
                            <div className="theme-preview-canvas">
                              <i className="theme-preview-toolbar" />
                              <div className="theme-preview-panels"><i /><i /><i /></div>
                            </div>
                          </div>
                          <div className="theme-option-copy">
                            <strong>{option.label}</strong>
                            <span>{option.note}</span>
                          </div>
                          <em>{themeMode === option.value ? "当前使用" : "选择主题"}</em>
                        </button>
                      ))}
                    </div>
                  </section>
                  <aside className="settings-card settings-display-preview">
                    <div className="settings-section-label"><span>LIVE PREVIEW</span><strong>当前设备效果</strong></div>
                    <div className={`display-preview-window ${themeMode}`} aria-hidden="true">
                      <div className="display-preview-toolbar"><b>九</b><i /><i /></div>
                      <div className="display-preview-body">
                        <span />
                        <div className="display-preview-content">
                          <strong>九章智研</strong>
                          <i />
                          <div><b /><b /><b /></div>
                        </div>
                      </div>
                    </div>
                    <dl>
                      <div><dt>当前模式</dt><dd>{themeOptions.find((option) => option.value === themeMode)?.label}</dd></div>
                      <div><dt>保存范围</dt><dd>当前设备</dd></div>
                      <div><dt>切换方式</dt><dd>立即生效</dd></div>
                    </dl>
                    <p>字号、间距和信息密度遵循系统统一规范，不在单个页面创建独立视觉口径。</p>
                  </aside>
                </div>
              </>
            )}

            {activeTab === "database" && (
              <>
                <div className="settings-content-header">
                  <div>
                    <h2>PostgreSQL数据库</h2>
                    <p>配置九章智研权威业务数据库，密码加密保存且不会回显。</p>
                  </div>
                  <span className={`config-badge ${configured ? "ready" : ""}`}>
                    {configured ? "已配置" : "未配置"}
                  </span>
                </div>
                <div className="database-settings-grid">
                <form className="settings-card database-connection-card" onSubmit={testConnection}>
                  <div className="settings-section-label"><span>CONNECTION PROFILE</span><strong>连接目标与身份验证</strong></div>
                  <div className="form-grid database-form-grid">
                    <div className="field">
                      <label htmlFor="host">连接地址</label>
                      <input
                        id="host"
                        name="host"
                        value={database.host}
                        onChange={(event) => updateDatabase("host", event.target.value)}
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="port">端口</label>
                      <input
                        id="port"
                        name="port"
                        type="number"
                        min="1"
                        max="65535"
                        value={database.port}
                        onChange={(event) => updateDatabase("port", event.target.value)}
                        required
                      />
                    </div>
                    <div className="field full">
                      <label htmlFor="username">用户名</label>
                      <input
                        id="username"
                        name="username"
                        value={database.username}
                        onChange={(event) => updateDatabase("username", event.target.value)}
                        autoComplete="username"
                        required
                      />
                    </div>
                    <div className="field full">
                      <label htmlFor="password">密码</label>
                      <input
                        id="password"
                        name="password"
                        type="password"
                        value={database.password}
                        onChange={(event) => updateDatabase("password", event.target.value)}
                        placeholder={configured ? "重新输入密码以修改配置" : "输入数据库密码"}
                        autoComplete="current-password"
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="database">默认数据库</label>
                      <input
                        id="database"
                        name="database"
                        value={database.database}
                        onChange={(event) => updateDatabase("database", event.target.value)}
                        required
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="sslmode">SSL模式</label>
                      <select
                        id="sslmode"
                        name="sslmode"
                        value={database.sslmode}
                        onChange={(event) => updateDatabase("sslmode", event.target.value)}
                      >
                        <option value="disable">关闭</option>
                        <option value="prefer">优先</option>
                        <option value="require">必须</option>
                        <option value="verify-full">完整验证</option>
                      </select>
                    </div>
                  </div>
                  <div className="security-callout">
                    <strong>凭据保护</strong>
                    <span>密码只用于本次连接验证与加密保存；已保存密码不会从API或页面回显。</span>
                  </div>
                  <div className="form-actions">
                    <button
                      className="secondary-button"
                      type="submit"
                      disabled={connectionState === "testing" || connectionState === "saving"}
                    >
                      {connectionState === "testing" ? "测试中…" : "测试连接"}
                    </button>
                    <button
                      className="primary-button"
                      type="button"
                      disabled={!testedPayload || connectionState === "saving"}
                      onClick={saveConnection}
                    >
                      {connectionState === "saving" ? "保存中…" : "验证后保存"}
                    </button>
                    <span className={`connection-result ${connectionState}`}>
                      {connectionMessage}
                    </span>
                  </div>
                </form>
                <aside className="settings-card connection-workflow-card">
                  <div className="settings-section-label"><span>CONTROL FLOW</span><strong>验证后保存</strong></div>
                  <ol>
                    <li className={connectionState === "testing" ? "active" : ""}><span>01</span><div><strong>填写连接参数</strong><small>地址、端口、用户名、密码、数据库与SSL模式</small></div></li>
                    <li className={testedPayload ? "complete" : connectionState === "testing" ? "active" : ""}><span>02</span><div><strong>连接与权限验证</strong><small>必须真实连通PostgreSQL后才能进入保存阶段</small></div></li>
                    <li className={configured ? "complete" : connectionState === "saving" ? "active" : ""}><span>03</span><div><strong>密文落盘</strong><small>主密钥由后端安全提供器维护，前端不读取密钥内容</small></div></li>
                  </ol>
                  <div className={`workflow-result ${connectionState}`}><span>当前状态</span><strong>{connectionMessage}</strong></div>
                </aside>
                </div>
              </>
            )}

            {activeTab === "data" && (
              <DataSourcesSettings onConfiguredChange={updateDataHealth} />
            )}
            {activeTab === "automation" && (
              <AutomationSettings onConfiguredChange={updateAutomationHealth} />
            )}
            {activeTab === "ai" && (
              <AiModelSettings onConfiguredChange={updateAiHealth} />
            )}
            {activeTab === "manual" && (
              <ManualAccountSettings />
            )}
            {activeTab === "users" && (
              <UserAccessSettings />
            )}
            {activeTab === "reports" && (
              <PlaceholderSettings
                title="报告与通知"
                description="管理日报至年报的生成方式、审核策略和站内通知。"
                items={["报告计划", "人工与自动触发", "发布前审核", "站内通知"]}
              />
            )}
            {activeTab === "security" && (
              <AuditTrailSettings />
            )}
          </section>
        </div>
      </main>
    </AppShell>
  );
}

const healthText: Record<HealthState, string> = {
  loading: "核验中",
  ready: "已就绪",
  pending: "待配置",
  unavailable: "状态不可用",
};

function SettingsOverview({
  health,
  database,
  dataDetail,
  automationDetail,
  aiDetail,
  onOpen,
}: {
  health: Record<"database" | "data" | "automation" | "ai", HealthState>;
  database: DatabaseForm;
  dataDetail: string;
  automationDetail: string;
  aiDetail: string;
  onOpen: (tab: SettingsTab) => void;
}) {
  const cards: Array<{ id: "database" | "data" | "automation" | "ai"; tab: SettingsTab; code: string; title: string; detail: string }> = [
    {
      id: "database",
      tab: "database",
      code: "AUTHORITY",
      title: "PostgreSQL权威库",
      detail: health.database === "ready"
        ? `${database.host}:${database.port} · ${database.database}`
        : health.database === "unavailable"
          ? "配置服务暂不可用"
          : health.database === "pending"
            ? "尚未保存PostgreSQL连接"
            : "读取数据库配置中",
    },
    { id: "data", tab: "data", code: "MARKET DATA", title: "多数据源", detail: dataDetail },
    { id: "automation", tab: "automation", code: "SCHEDULER", title: "任务调度中心", detail: automationDetail },
    { id: "ai", tab: "ai", code: "CONTROLLED AI", title: "多供应商模型", detail: aiDetail },
  ];
  return (
    <>
      <div className="settings-content-header settings-overview-heading">
        <div><span className="settings-kicker">PLATFORM READINESS</span><h2>配置总览</h2><p>只展示后端返回的真实配置状态；状态不可用不等同于未配置。</p></div>
        <span className="config-badge ready">敏感值不回显</span>
      </div>
      <div className="settings-readiness-grid">
        {cards.map((card, index) => (
          <button type="button" className={`settings-readiness-card ${health[card.id]}`} key={card.id} onClick={() => onOpen(card.tab)}>
            <span className="readiness-index">0{index + 1}</span>
            <div><small>{card.code}</small><h3>{card.title}</h3><p>{card.detail}</p></div>
            <strong>{healthText[health[card.id]]}</strong>
          </button>
        ))}
      </div>
      <div className="settings-governance-grid">
        <article className="settings-governance-card">
          <span>01 · SECRETS</span><h3>敏感配置边界</h3><p>数据库密码、数据源Token与AI供应商API Key只接受覆盖写入，不提供明文读取、复制或下载。</p>
        </article>
        <article className="settings-governance-card">
          <span>02 · VALIDATION</span><h3>先验证，后保存</h3><p>数据库与外部凭据必须通过对应连接测试，失败信息明确返回，但不会泄露已保存凭据。</p>
        </article>
        <article className="settings-governance-card">
          <span>03 · AUTOMATION</span><h3>有界自动化</h3><p>自动同步限定交易日、固定时间与最多尝试次数，不允许无限轮询或失败后持续重试。</p>
        </article>
      </div>
      <div className="settings-planned-strip"><div><span>GOVERNANCE CAPABILITIES</span><strong>安全审计已启用 · 报告通知待接入</strong></div><p>配置、数据、研究、门禁、AI与权限事件进入追加式审计账本；报告通知仍等待后端契约。</p></div>
    </>
  );
}

function PlaceholderSettings({
  title,
  description,
  items,
}: {
  title: string;
  description: string;
  items: string[];
}) {
  return (
    <>
      <div className="settings-content-header">
        <div>
          <h2>{title}</h2>
          <p>{description}</p>
        </div>
        <span className="config-badge">规划中 · 暂不可配置</span>
      </div>
      <div className="settings-planning-notice"><strong>功能边界</strong><span>当前仅展示规划结构，不提供无效表单、假状态或不可追溯的保存操作。</span></div>
      <div className="settings-placeholder-grid">
        {items.map((item, index) => (
          <article className="settings-placeholder-card" key={item}>
            <span>0{index + 1}</span>
            <h3>{item}</h3>
            <p>界面位置已预留；后端数据契约、权限与审计链路验收后启用。</p>
          </article>
        ))}
      </div>
    </>
  );
}
