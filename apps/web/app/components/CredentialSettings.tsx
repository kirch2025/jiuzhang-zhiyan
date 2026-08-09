"use client";

import { type FormEvent, useEffect, useMemo, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";

const API_BASE = "/api/v1/system";

type AsyncState = "idle" | "loading" | "testing" | "saving" | "success" | "error";
type SourceId = "tdx" | "tushare" | "akshare";

const sourceNames: Record<SourceId, string> = {
  tdx: "通达信",
  tushare: "Tushare Pro",
  akshare: "AKShare",
};

type ConfigurationHealth = "ready" | "pending" | "unavailable";

export function DataSourcesSettings({
  onConfiguredChange,
}: {
  onConfiguredChange?: (state: ConfigurationHealth) => void;
}) {
  const [tushareToken, setTushareToken] = useState("");
  const [tdxAccessKey, setTdxAccessKey] = useState("");
  const [akshareEnabled, setAkshareEnabled] = useState(true);
  const [priority, setPriority] = useState<SourceId[]>(["tdx", "tushare", "akshare"]);
  const [configured, setConfigured] = useState(false);
  const [state, setState] = useState<AsyncState>("loading");
  const [message, setMessage] = useState("读取数据源配置中…");

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE}/data-sources`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("读取数据源配置失败");
        return (await response.json()) as {
          configured: boolean;
          akshare_enabled?: boolean;
          priority?: SourceId[];
        };
      })
      .then((result) => {
        setConfigured(result.configured);
        onConfiguredChange?.(result.configured ? "ready" : "pending");
        setAkshareEnabled(result.akshare_enabled ?? true);
        setPriority(result.priority ?? ["tdx", "tushare", "akshare"]);
        setState("idle");
        setMessage(result.configured ? "数据源凭据已加密保存" : "尚未保存数据源凭据");
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          onConfiguredChange?.("unavailable");
          setState("error");
          setMessage("无法连接后端配置服务");
        }
      });
    return () => controller.abort();
  }, [onConfiguredChange]);

  const payload = useMemo(
    () => ({
      tushare_token: tushareToken,
      tdx_access_key: tdxAccessKey,
      akshare_enabled: akshareEnabled,
      priority,
    }),
    [akshareEnabled, priority, tdxAccessKey, tushareToken],
  );

  const testCredentials = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setState("testing");
    setMessage("正在验证数据源凭据…");
    try {
      const response = await authFetch(`${API_BASE}/data-sources/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const results = (await response.json()) as Array<{ ok?: boolean; message?: string }>;
      if (!response.ok || !Array.isArray(results)) throw new Error("数据源验证失败");
      const failed = results.find((result) => !result.ok);
      if (failed) throw new Error(failed.message ?? "数据源验证失败");
      setState("success");
      setMessage(results.map((result) => result.message).filter(Boolean).join("；"));
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "数据源验证失败");
    }
  };

  const saveCredentials = async () => {
    setState("saving");
    setMessage("正在加密保存数据源凭据…");
    try {
      const response = await authFetch(`${API_BASE}/data-sources`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = (await response.json()) as { configured?: boolean; detail?: string };
      if (!response.ok || !result.configured) throw new Error(result.detail ?? "保存失败");
      setConfigured(true);
      onConfiguredChange?.("ready");
      setTushareToken("");
      setTdxAccessKey("");
      setState("success");
      setMessage("数据源凭据已加密保存，不会在页面回显");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  const moveSource = (index: number, direction: -1 | 1) => {
    const target = index + direction;
    if (target < 0 || target >= priority.length) return;
    setPriority((current) => {
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const readyToSubmit = tushareToken.length >= 16 && tdxAccessKey.length >= 16;

  return (
    <>
      <div className="settings-content-header">
        <div>
          <h2>数据源</h2>
          <p>默认通达信 → Tushare → AKShare；失败自动切换并记录批次审计。</p>
        </div>
        <span className={`config-badge ${configured ? "ready" : ""}`}>
          {configured ? "凭据已保存" : "未配置"}
        </span>
      </div>
      <form className="credential-layout" onSubmit={testCredentials}>
        <section className="settings-card credential-card">
          <div className="credential-card-heading">
            <div>
              <span>SECONDARY SOURCE</span>
              <h3>Tushare Pro</h3>
            </div>
            <em>{configured ? "已保存 · 不回显" : "等待Token"}</em>
          </div>
          <div className="field">
            <label htmlFor="tushare-token">API Token</label>
            <input
              id="tushare-token"
              name="tushare_token"
              type="password"
              value={tushareToken}
              onChange={(event) => setTushareToken(event.target.value)}
              placeholder={configured ? "输入新Token以覆盖现有配置" : "输入Tushare Pro Token"}
              autoComplete="new-password"
              required
            />
          </div>
          <p className="credential-note">通达信不可用或不支持目标数据集时自动接管。</p>
        </section>

        <section className="settings-card credential-card">
          <div className="credential-card-heading">
            <div>
              <span>PRIMARY SOURCE · LOCAL COLLECTOR</span>
              <h3>通达信</h3>
            </div>
            <em>{configured ? "已保存 · 待采集器联调" : "等待凭据"}</em>
          </div>
          <div className="field">
            <label htmlFor="tdx-access-key">访问凭据</label>
            <input
              id="tdx-access-key"
              name="tdx_access_key"
              type="password"
              value={tdxAccessKey}
              onChange={(event) => setTdxAccessKey(event.target.value)}
              placeholder={configured ? "输入新凭据以覆盖现有配置" : "输入通达信访问凭据"}
              autoComplete="new-password"
              required
            />
          </div>
          <p className="credential-note">日线与实时行情首选；调用失败立即切换并触发本任务熔断。</p>
        </section>

        <section className="settings-card credential-card">
          <div className="credential-card-heading">
            <div>
              <span>FALLBACK SOURCE</span>
              <h3>AKShare</h3>
            </div>
            <em>无需API Key</em>
          </div>
          <label className="toggle-setting">
            <input
              type="checkbox"
              checked={akshareEnabled}
              onChange={(event) => setAkshareEnabled(event.target.checked)}
            />
            <span>
              <strong>启用备用数据源</strong>
              <small>仅对具备等价数据能力的接口兜底，仍须通过质量门禁</small>
            </span>
          </label>
        </section>

        <section className="settings-card priority-card">
          <div className="credential-card-heading">
            <div>
              <span>PRIORITY</span>
              <h3>默认数据源顺序</h3>
            </div>
            <em>自动故障切换 · 由上至下</em>
          </div>
          <div className="source-priority-list">
            {priority.map((source, index) => (
              <div key={source}>
                <span>0{index + 1}</span>
                <strong>{sourceNames[source]}</strong>
                <div>
                  <button
                    type="button"
                    onClick={() => moveSource(index, -1)}
                    disabled={index === 0}
                    aria-label={`上移${sourceNames[source]}`}
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    onClick={() => moveSource(index, 1)}
                    disabled={index === priority.length - 1}
                    aria-label={`下移${sourceNames[source]}`}
                  >
                    ↓
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>

        <div className="form-actions credential-actions">
          <button className="secondary-button" type="submit" disabled={!readyToSubmit || state === "testing"}>
            {state === "testing" ? "验证中…" : "验证凭据"}
          </button>
          <button
            className="primary-button"
            type="button"
            disabled={!readyToSubmit || state === "saving"}
            onClick={saveCredentials}
          >
            {state === "saving" ? "保存中…" : "加密保存"}
          </button>
          <span className={`connection-result ${state}`}>{message}</span>
        </div>
      </form>
    </>
  );
}

export function AiModelSettings({
  onConfiguredChange,
}: {
  onConfiguredChange?: (state: ConfigurationHealth) => void;
}) {
  const [baseUrl, setBaseUrl] = useState("https://token-plan-cn.xiaomimimo.com/v1");
  const [model, setModel] = useState("mimo-v2.5-pro");
  const [apiKey, setApiKey] = useState("");
  const [configured, setConfigured] = useState(false);
  const [state, setState] = useState<AsyncState>("loading");
  const [message, setMessage] = useState("读取MiMo配置中…");

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE}/ai-model`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("读取MiMo配置失败");
        return (await response.json()) as {
          configured: boolean;
          base_url?: string;
          model?: string;
        };
      })
      .then((result) => {
        setConfigured(result.configured);
        onConfiguredChange?.(result.configured ? "ready" : "pending");
        setBaseUrl(result.base_url ?? "https://token-plan-cn.xiaomimimo.com/v1");
        setModel(result.model ?? "mimo-v2.5-pro");
        setState("idle");
        setMessage(result.configured ? "MiMo凭据已加密保存" : "尚未保存MiMo凭据");
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          onConfiguredChange?.("unavailable");
          setState("error");
          setMessage("无法连接后端配置服务");
        }
      });
    return () => controller.abort();
  }, [onConfiguredChange]);

  const payload = { provider: "mimo", base_url: baseUrl.trim(), model: model.trim(), api_key: apiKey };
  const readyToSubmit = baseUrl.startsWith("https://") && model.trim() && apiKey.length >= 16;

  const testModel = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setState("testing");
    setMessage("正在验证MiMo Token Plan连接…");
    try {
      const response = await authFetch(`${API_BASE}/ai-model/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = (await response.json()) as { ok?: boolean; message?: string; detail?: string };
      if (!response.ok || !result.ok) throw new Error(result.detail ?? result.message ?? "MiMo验证失败");
      setState("success");
      setMessage(result.message ?? "MiMo验证通过");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "MiMo验证失败");
    }
  };

  const saveModel = async () => {
    setState("saving");
    setMessage("正在加密保存MiMo配置…");
    try {
      const response = await authFetch(`${API_BASE}/ai-model`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = (await response.json()) as { configured?: boolean; detail?: string };
      if (!response.ok || !result.configured) throw new Error(result.detail ?? "保存失败");
      setConfigured(true);
      onConfiguredChange?.("ready");
      setApiKey("");
      setState("success");
      setMessage("MiMo API Key已加密保存，不会在页面回显");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <>
      <div className="settings-content-header">
        <div>
          <h2>小米MiMo模型</h2>
          <p>使用OpenAI兼容协议接入Token Plan，API Key加密保存且不会回显。</p>
        </div>
        <span className={`config-badge ${configured ? "ready" : ""}`}>
          {configured ? "凭据已保存" : "未配置"}
        </span>
      </div>
      <form className="settings-card ai-config-card" onSubmit={testModel}>
        <div className="ai-provider-banner">
          <span>JIUZHANG AI PROVIDER</span>
          <strong>Xiaomi MiMo</strong>
          <em>OpenAI-compatible · Token Plan</em>
        </div>
        <div className="form-grid">
          <div className="field full">
            <label htmlFor="mimo-base-url">Base URL</label>
            <input
              id="mimo-base-url"
              name="base_url"
              type="url"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="mimo-model">主模型</label>
            <input
              id="mimo-model"
              name="model"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="mimo-api-key">API Key</label>
            <input
              id="mimo-api-key"
              name="api_key"
              type="password"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              placeholder={configured ? "输入新Key以覆盖现有配置" : "输入Token Plan API Key"}
              autoComplete="new-password"
              required
            />
          </div>
        </div>
        <div className="security-callout">
          <strong>模型数值边界</strong>
          <span>MiMo负责推理和撰写；行情、因子、回测和风险数字只能来自授权量化工具。</span>
        </div>
        <div className="form-actions">
          <button className="secondary-button" type="submit" disabled={!readyToSubmit || state === "testing"}>
            {state === "testing" ? "验证中…" : "验证MiMo"}
          </button>
          <button
            className="primary-button"
            type="button"
            disabled={!readyToSubmit || state === "saving"}
            onClick={saveModel}
          >
            {state === "saving" ? "保存中…" : "加密保存"}
          </button>
          <span className={`connection-result ${state}`}>{message}</span>
        </div>
      </form>
    </>
  );
}
