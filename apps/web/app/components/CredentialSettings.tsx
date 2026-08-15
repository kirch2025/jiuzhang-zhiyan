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

type AiProviderPreset = {
  id: string;
  name: string;
  base_url: string;
  default_model: string;
  model_examples: string[];
  protocol: "openai_compatible";
  note: string;
  custom_endpoint: boolean;
};

const fallbackAiProviders: AiProviderPreset[] = [
  {
    id: "mimo",
    name: "Xiaomi MiMo",
    base_url: "https://token-plan-cn.xiaomimimo.com/v1",
    default_model: "mimo-v2.5-pro",
    model_examples: ["mimo-v2.5-pro", "mimo-v2.5"],
    protocol: "openai_compatible",
    note: "MiMo OpenAI兼容端点",
    custom_endpoint: false,
  },
  {
    id: "custom",
    name: "自定义兼容服务",
    base_url: "http://127.0.0.1:11434/v1",
    default_model: "",
    model_examples: [],
    protocol: "openai_compatible",
    note: "任意OpenAI Chat Completions兼容端点",
    custom_endpoint: true,
  },
];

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
  const [providers, setProviders] = useState<AiProviderPreset[]>(fallbackAiProviders);
  const [provider, setProvider] = useState("mimo");
  const [providerName, setProviderName] = useState("Xiaomi MiMo");
  const [baseUrl, setBaseUrl] = useState("https://token-plan-cn.xiaomimimo.com/v1");
  const [model, setModel] = useState("mimo-v2.5-pro");
  const [apiKey, setApiKey] = useState("");
  const [configured, setConfigured] = useState(false);
  const [apiKeyConfigured, setApiKeyConfigured] = useState(false);
  const [savedIdentity, setSavedIdentity] = useState({ provider: "", baseUrl: "" });
  const [state, setState] = useState<AsyncState>("loading");
  const [message, setMessage] = useState("读取AI模型配置中…");

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      fetch(`${API_BASE}/ai-model/providers`, { signal: controller.signal }).then(async (response) => {
        if (!response.ok) throw new Error("读取AI供应商目录失败");
        return (await response.json()) as AiProviderPreset[];
      }),
      fetch(`${API_BASE}/ai-model`, { signal: controller.signal }).then(async (response) => {
        if (!response.ok) throw new Error("读取AI模型配置失败");
        return (await response.json()) as {
          configured: boolean;
          provider?: string;
          provider_name?: string;
          base_url?: string;
          model?: string;
          api_key_configured?: boolean;
        };
      }),
    ])
      .then(([providerCatalog, result]) => {
        const nextProviders = providerCatalog.length ? providerCatalog : fallbackAiProviders;
        const selectedProvider = result.provider ?? "mimo";
        const preset = nextProviders.find((item) => item.id === selectedProvider) ?? nextProviders[0];
        const nextBaseUrl = result.base_url ?? preset.base_url;
        setProviders(nextProviders);
        setProvider(selectedProvider);
        setProviderName(result.provider_name ?? preset.name);
        setConfigured(result.configured);
        setApiKeyConfigured(Boolean(result.api_key_configured));
        setSavedIdentity({ provider: selectedProvider, baseUrl: nextBaseUrl });
        onConfiguredChange?.(result.configured ? "ready" : "pending");
        setBaseUrl(nextBaseUrl);
        setModel(result.model ?? preset.default_model);
        setState("idle");
        setMessage(result.configured ? `${result.provider_name ?? preset.name}凭据已加密保存` : "尚未保存AI模型凭据");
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

  const selectedPreset = providers.find((item) => item.id === provider) ?? providers[0];
  const normalizedBaseUrl = baseUrl.trim().replace(/\/$/, "");
  const credentialReusable = apiKeyConfigured
    && savedIdentity.provider === provider
    && savedIdentity.baseUrl.replace(/\/$/, "") === normalizedBaseUrl;
  const loopbackHttp = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/i.test(normalizedBaseUrl);
  const endpointValid = normalizedBaseUrl.startsWith("https://") || loopbackHttp;
  const payload = {
    provider,
    provider_name: providerName.trim(),
    protocol: "openai_compatible",
    base_url: normalizedBaseUrl,
    model: model.trim(),
    ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
  };
  const readyToSubmit = Boolean(endpointValid && model.trim() && providerName.trim()
    && (apiKey.trim() || credentialReusable || loopbackHttp));

  const selectProvider = (providerId: string) => {
    const preset = providers.find((item) => item.id === providerId);
    if (!preset) return;
    setProvider(providerId);
    setProviderName(preset.name);
    setBaseUrl(preset.base_url);
    setModel(preset.default_model);
    setApiKey("");
    setState("idle");
    setMessage(`${preset.name}预设已加载，请核对端点、模型ID和凭据。`);
  };

  const testModel = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setState("testing");
    setMessage("正在验证供应商、凭据与模型；必要时执行一次最小推理…");
    try {
      const response = await authFetch(`${API_BASE}/ai-model/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = (await response.json()) as { ok?: boolean; message?: string; detail?: string };
      if (!response.ok || !result.ok) throw new Error(result.detail ?? result.message ?? "AI模型验证失败");
      setState("success");
      setMessage(result.message ?? "AI模型验证通过");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "AI模型验证失败");
    }
  };

  const saveModel = async () => {
    setState("saving");
    setMessage("正在加密保存AI模型配置…");
    try {
      const response = await authFetch(`${API_BASE}/ai-model`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = (await response.json()) as {
        configured?: boolean;
        provider?: string;
        provider_name?: string;
        base_url?: string;
        api_key_configured?: boolean;
        detail?: string;
      };
      if (!response.ok || !result.configured) throw new Error(result.detail ?? "保存失败");
      setConfigured(true);
      setApiKeyConfigured(Boolean(result.api_key_configured));
      setSavedIdentity({ provider: result.provider ?? provider, baseUrl: result.base_url ?? normalizedBaseUrl });
      onConfiguredChange?.("ready");
      setApiKey("");
      setState("success");
      setMessage(`${result.provider_name ?? providerName}配置已加密保存，API Key不会在页面或接口回显。`);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <>
      <div className="settings-content-header">
        <div>
          <h2>多供应商AI模型</h2>
          <p>统一接入主流OpenAI兼容模型，供应商、端点和模型ID均可配置；原有MiMo配置自动兼容。</p>
        </div>
        <span className={`config-badge ${configured ? "ready" : ""}`}>
          {configured ? `${providerName}已启用` : "未配置"}
        </span>
      </div>
      <form className="settings-card ai-config-card" onSubmit={testModel}>
        <div className="ai-provider-banner">
          <span>JIUZHANG AI PROVIDER</span>
          <strong>{providerName}</strong>
          <em>OPENAI CHAT COMPLETIONS · {model || "待填写模型ID"}</em>
        </div>
        <div className="ai-provider-switcher" aria-label="AI供应商预设">
          {providers.map((item) => (
            <button
              type="button"
              key={item.id}
              className={item.id === provider ? "active" : ""}
              aria-pressed={item.id === provider}
              onClick={() => selectProvider(item.id)}
            >
              <strong>{item.name}</strong>
              <span>{item.custom_endpoint ? "自定义" : "预设"}</span>
            </button>
          ))}
        </div>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="ai-provider">供应商身份</label>
            <select id="ai-provider" value={provider} onChange={(event) => selectProvider(event.target.value)}>
              {providers.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="ai-provider-name">显示名称</label>
            <input id="ai-provider-name" value={providerName} onChange={(event) => setProviderName(event.target.value)} required />
          </div>
          <div className="field full">
            <label htmlFor="ai-base-url">Base URL</label>
            <input
              id="ai-base-url"
              name="base_url"
              type="url"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="ai-model-id">主模型ID</label>
            <input
              id="ai-model-id"
              name="model"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              list="ai-model-examples"
              placeholder="输入账户实际可用的模型ID"
              required
            />
            <datalist id="ai-model-examples">
              {selectedPreset?.model_examples.map((item) => <option key={item} value={item} />)}
            </datalist>
          </div>
          <div className="field">
            <label htmlFor="ai-api-key">API Key</label>
            <input
              id="ai-api-key"
              name="api_key"
              type="password"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              placeholder={credentialReusable ? "留空沿用已加密凭据；输入新Key可覆盖" : loopbackHttp ? "本机服务可留空" : "请输入该供应商API Key"}
              autoComplete="new-password"
            />
          </div>
        </div>
        <div className="ai-provider-note">
          <strong>{selectedPreset?.note}</strong>
          <span>Claude、Gemini等原生协议当前需经OpenAI兼容网关接入；系统不会把未经适配的原生端点标为可用。</span>
        </div>
        <div className="security-callout">
          <strong>模型数值边界</strong>
          <span>任一供应商只负责受控推理和撰写；行情、因子、回测和风险数字仍只能来自授权量化工具，切换模型不改变人工决策边界。</span>
        </div>
        <div className="form-actions">
          <button className="secondary-button" type="submit" disabled={!readyToSubmit || state === "testing"}>
            {state === "testing" ? "验证中…" : "验证当前模型"}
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
