"use client";

import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

type Category = "configuration" | "data" | "research" | "gate" | "ai" | "security";
type Outcome = "succeeded" | "failed" | "denied";

type AuditEvent = {
  id: number;
  event_id: string;
  occurred_at: string;
  username: string | null;
  role_code: string | null;
  category: Category;
  action: string;
  outcome: Outcome;
  severity: "info" | "warning" | "critical";
  method: string;
  path: string;
  status_code: number;
  duration_ms: string;
  client_host: string | null;
  target_type: string | null;
  target_id: string | null;
  data_cutoff: string | null;
  run_id: string | null;
  model_version: string | null;
  detail: Record<string, unknown>;
  previous_hash: string | null;
  event_hash: string;
};

type Overview = {
  total_events: number;
  events_24h: number;
  failed_24h: number;
  denied_24h: number;
  critical_open: number;
  latest_at: string | null;
  categories: Array<{ category: Category; total: number; failed: number; denied: number; latest_at: string | null }>;
};

type Integrity = {
  checked_events: number;
  valid: boolean;
  first_invalid_id: number | null;
  latest_hash: string | null;
  checked_at: string;
};

const categoryLabels: Record<Category, string> = {
  configuration: "配置变更",
  data: "数据任务",
  research: "量化研究",
  gate: "门禁结论",
  ai: "AI研究",
  security: "安全权限",
};

const emptyOverview: Overview = {
  total_events: 0,
  events_24h: 0,
  failed_24h: 0,
  denied_24h: 0,
  critical_open: 0,
  latest_at: null,
  categories: [],
};

function localTime(value: string | null): string {
  return value ? new Date(value).toLocaleString("zh-CN", { hour12: false }) : "—";
}

function shortHash(value: string | null): string {
  return value ? `${value.slice(0, 10)}…${value.slice(-8)}` : "GENESIS";
}

function download(filename: string, mimeType: string, content: string): void {
  const url = URL.createObjectURL(new Blob([content], { type: `${mimeType};charset=utf-8` }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function AuditTrailSettings() {
  const [overview, setOverview] = useState<Overview>(emptyOverview);
  const [integrity, setIntegrity] = useState<Integrity | null>(null);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [category, setCategory] = useState<Category | "">("");
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [search, setSearch] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [message, setMessage] = useState("正在校验统一审计账本…");
  const [expanded, setExpanded] = useState<number | null>(null);

  const load = useCallback(async () => {
    setState("loading");
    const parameters = new URLSearchParams({ limit: "100", offset: "0" });
    if (category) parameters.set("category", category);
    if (outcome) parameters.set("outcome", outcome);
    if (appliedSearch) parameters.set("search", appliedSearch);
    try {
      const [overviewResponse, integrityResponse, eventsResponse] = await Promise.all([
        fetch("/api/v1/audit/overview", { cache: "no-store" }),
        fetch("/api/v1/audit/integrity", { cache: "no-store" }),
        fetch(`/api/v1/audit/events?${parameters}`, { cache: "no-store" }),
      ]);
      if ([overviewResponse, integrityResponse, eventsResponse].some((response) => response.status === 403)) {
        throw new Error("当前账号没有全局审计查看权限");
      }
      if (![overviewResponse, integrityResponse, eventsResponse].every((response) => response.ok)) {
        throw new Error("统一审计服务暂不可用");
      }
      const nextOverview = (await overviewResponse.json()) as Overview;
      const nextIntegrity = (await integrityResponse.json()) as Integrity;
      const nextEvents = (await eventsResponse.json()) as { items: AuditEvent[]; total: number };
      setOverview(nextOverview);
      setIntegrity(nextIntegrity);
      setEvents(nextEvents.items);
      setTotal(nextEvents.total);
      setState("ready");
      setMessage(nextIntegrity.valid ? "审计哈希链完整，事件只追加保存" : `完整性异常：事件#${nextIntegrity.first_invalid_id}`);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "统一审计读取失败");
    }
  }, [appliedSearch, category, outcome]);

  useEffect(() => {
    const timeout = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timeout);
  }, [load]);

  const filteredCategoryCount = useMemo(
    () => overview.categories.find((item) => item.category === category)?.total ?? overview.total_events,
    [category, overview],
  );

  const applyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setAppliedSearch(search.trim());
  };

  const exportJson = () => {
    download(
      `jiuzhang-audit-${new Date().toISOString().slice(0, 10)}.json`,
      "application/json",
      JSON.stringify({ exported_at: new Date().toISOString(), integrity, filters: { category, outcome, search: appliedSearch }, events }, null, 2),
    );
  };

  const exportCsv = () => {
    const quote = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;
    const headers = ["occurred_at", "username", "category", "action", "outcome", "status_code", "target_id", "data_cutoff", "run_id", "model_version", "event_hash"];
    const rows = events.map((item) => headers.map((field) => quote(item[field as keyof AuditEvent])).join(","));
    download(`jiuzhang-audit-${new Date().toISOString().slice(0, 10)}.csv`, "text/csv", `\uFEFF${headers.join(",")}\n${rows.join("\n")}`);
  };

  return (
    <div className="audit-console">
      <div className="settings-content-header">
        <div><span className="settings-kicker">APPEND-ONLY AUDIT LEDGER</span><h2>安全与审计</h2><p>统一追踪配置、数据、研究、门禁、AI与权限事件；不采集请求正文或敏感凭据。</p></div>
        <span className={`config-badge ${integrity?.valid ? "ready" : ""}`}>{state === "loading" ? "核验中" : integrity?.valid ? "哈希链完整" : "需要检查"}</span>
      </div>

      <section className="audit-metric-grid">
        <article><span>全部事件</span><strong>{overview.total_events.toLocaleString("zh-CN")}</strong><small>PostgreSQL追加式账本</small></article>
        <article><span>最近24小时</span><strong>{overview.events_24h.toLocaleString("zh-CN")}</strong><small>最近 {localTime(overview.latest_at)}</small></article>
        <article className={overview.failed_24h ? "warning" : ""}><span>失败 / 拒绝</span><strong>{overview.failed_24h} / {overview.denied_24h}</strong><small>最近24小时</small></article>
        <article className={integrity?.valid ? "healthy" : "critical"}><span>账本完整性</span><strong>{integrity?.valid ? "通过" : integrity ? "异常" : "—"}</strong><small>核验 {integrity?.checked_events ?? 0} 条</small></article>
      </section>

      <section className="audit-integrity-strip">
        <div><span className={`audit-integrity-dot ${integrity?.valid ? "valid" : "invalid"}`} /><strong>{message}</strong><small>检查于 {localTime(integrity?.checked_at ?? null)}</small></div>
        <code>{shortHash(integrity?.latest_hash ?? null)}</code>
      </section>

      <div className="audit-category-grid">
        {(Object.keys(categoryLabels) as Category[]).map((item) => {
          const summary = overview.categories.find((entry) => entry.category === item);
          return <button type="button" key={item} className={category === item ? "active" : ""} onClick={() => setCategory(category === item ? "" : item)}><span>{categoryLabels[item]}</span><strong>{summary?.total ?? 0}</strong><small>失败 {summary?.failed ?? 0} · 拒绝 {summary?.denied ?? 0}</small></button>;
        })}
      </div>

      <form className="audit-filter-bar" onSubmit={applyFilters}>
        <select aria-label="审计结果" value={outcome} onChange={(event) => setOutcome(event.target.value as Outcome | "")}><option value="">全部结果</option><option value="succeeded">成功</option><option value="failed">失败</option><option value="denied">拒绝</option></select>
        <input aria-label="审计搜索" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="操作、运行ID、模型版本" maxLength={100} />
        <button type="submit">应用筛选</button>
        <button type="button" onClick={() => { setCategory(""); setOutcome(""); setSearch(""); setAppliedSearch(""); }}>重置</button>
        <span>{total.toLocaleString("zh-CN")} 条匹配 · 当前类别基线 {filteredCategoryCount.toLocaleString("zh-CN")}</span>
        <button type="button" onClick={exportCsv} disabled={!events.length}>导出CSV</button>
        <button type="button" onClick={exportJson} disabled={!events.length}>导出JSON证据</button>
      </form>

      <section className="audit-event-list">
        <header><span>时间 / 操作人</span><span>领域 / 操作</span><span>对象与证据</span><span>结果</span></header>
        {events.map((item) => (
          <article key={item.id} className={`${item.outcome} ${item.severity}`}>
            <button type="button" onClick={() => setExpanded(expanded === item.id ? null : item.id)}>
              <span><time>{localTime(item.occurred_at)}</time><small>{item.username ?? "系统"} · {item.role_code ?? "—"}</small></span>
              <span><b>{categoryLabels[item.category]}</b><small>{item.action}</small></span>
              <span><b>{item.target_id ?? item.target_type ?? "—"}</b><small>{item.run_id ? `RUN ${item.run_id.slice(0, 8)}` : item.data_cutoff ? `截止 ${item.data_cutoff}` : item.model_version ?? "无扩展证据键"}</small></span>
              <span><b>{item.outcome}</b><small>HTTP {item.status_code} · {item.duration_ms}ms</small></span>
            </button>
            {expanded === item.id && <div className="audit-event-detail"><dl><div><dt>请求路径</dt><dd>{item.method} {item.path}</dd></div><div><dt>客户端</dt><dd>{item.client_host ?? "—"}</dd></div><div><dt>事件哈希</dt><dd><code>{item.event_hash}</code></dd></div><div><dt>前序哈希</dt><dd><code>{item.previous_hash ?? "GENESIS"}</code></dd></div></dl><pre>{JSON.stringify(item.detail, null, 2)}</pre></div>}
          </article>
        ))}
        {!events.length && <div className="audit-empty"><strong>{state === "loading" ? "正在读取审计事件" : "当前筛选条件下没有事件"}</strong><p>空白不代表系统未运行，仅表示没有匹配的追加式审计记录。</p></div>}
      </section>
    </div>
  );
}

