"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { ResearchDecisionBar } from "./ResearchDecisionBar";
import { authFetch } from "./ApplicationAuthGate";

type Scope = "overview" | "execution" | "forward" | "risk" | "stability" | "audit";
type ViewMode = "strict" | "exploratory";

type Insight = {
  text: string;
  evidence_keys: string[];
};

type AnalysisState = {
  id: string;
  scope: Scope;
  status: "succeeded";
  evidence_hash: string;
  provider: string;
  model_id: string;
  prompt_version: string;
  data_cutoff: string | null;
  generated_at: string;
  stale: boolean;
  analysis: {
    summary: string;
    facts: Insight[];
    anomalies: Insight[];
    hypotheses: Insight[];
    risks: Insight[];
    recommendations: Insight[];
    limitations: Insight[];
  };
  references: Array<{
    key: string;
    source: string;
    run_id: string | null;
    data_cutoff: string | null;
  }>;
  result_boundary: string;
};

type InsightSectionKey = Exclude<keyof AnalysisState["analysis"], "summary">;

type ModelState = {
  configured: boolean;
  provider: string | null;
  provider_name: string | null;
  model: string | null;
  api_key_configured: boolean;
  updated_at: string | null;
};

type DatabaseState = {
  configured: boolean;
};

type ResearchSnapshot = {
  snapshot_id: string;
  contract_version: "research-snapshot.v1";
  as_of_date: string | null;
  freshness_status: "current" | "lagging" | "stale" | "blocked" | "advancing";
  lag_trade_days: number | null;
};

const scopeDefinitions: Array<{
  scope: Scope;
  code: string;
  title: string;
  prompt: string;
  description: string;
}> = [
  { scope: "overview", code: "01", title: "研究总览", prompt: "解读最新研究水位、治理结论与关键异常", description: "统一行情、因子、模型和门禁证据" },
  { scope: "execution", code: "02", title: "执行与账本", prompt: "检查拒单、持仓、费用和账本完整性", description: "逐订单与会计恒等式证据" },
  { scope: "forward", code: "03", title: "前瞻推进", prompt: "诊断前瞻推进进度和输入血缘缺口", description: "冻结参数与连续交易日门禁" },
  { scope: "risk", code: "04", title: "组合风险", prompt: "解析组合风险、集中度和最新告警", description: "滚动风险、因子暴露与告警" },
  { scope: "stability", code: "05", title: "稳定性", prompt: "分析漂移观察项和稳定性晋级边界", description: "五日、二十日与最低六十日窗口" },
  { scope: "audit", code: "06", title: "审计证据", prompt: "核对运行版本、数据截止与治理边界", description: "结果血缘、参数指纹和违规计数" },
];

const sectionDefinitions: Array<{
  key: InsightSectionKey;
  label: string;
  eyebrow: string;
  strict: boolean;
}> = [
  { key: "facts", label: "证据事实", eyebrow: "VERIFIED FACTS", strict: true },
  { key: "anomalies", label: "异常与门禁", eyebrow: "ANOMALIES & GATES", strict: true },
  { key: "hypotheses", label: "研究假设", eyebrow: "RESEARCH HYPOTHESES", strict: false },
  { key: "risks", label: "风险提示", eyebrow: "RISK DISCLOSURE", strict: true },
  { key: "recommendations", label: "后续研究", eyebrow: "NEXT RESEARCH", strict: false },
  { key: "limitations", label: "数据限制", eyebrow: "LIMITATIONS", strict: true },
];

function dateTime(value: string | null | undefined) {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function compactId(value: string | null | undefined) {
  return value ? `${value.slice(0, 8)}…${value.slice(-4)}` : "—";
}

function scopeDefinition(scope: Scope) {
  return scopeDefinitions.find((item) => item.scope === scope) ?? scopeDefinitions[0];
}

export function JiuzhangAiWorkspace() {
  const [model, setModel] = useState<ModelState>();
  const [database, setDatabase] = useState<DatabaseState>();
  const [snapshot, setSnapshot] = useState<ResearchSnapshot>();
  const [sessions, setSessions] = useState<Partial<Record<Scope, AnalysisState>>>({});
  const [activeScope, setActiveScope] = useState<Scope>("overview");
  const [viewMode, setViewMode] = useState<ViewMode>("strict");
  const [humanReview, setHumanReview] = useState(true);
  const [selectedEvidence, setSelectedEvidence] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("正在核验AI模型与研究证据");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [modelResponse, databaseResponse, snapshotResponse] = await Promise.all([
        fetch("/api/v1/system/ai-model"),
        fetch("/api/v1/system/database"),
        fetch("/api/v1/research/snapshot/current"),
      ]);
      if (![modelResponse, databaseResponse, snapshotResponse].every((response) => response.ok)) {
        throw new Error("九章AI初始化状态不完整");
      }
      const nextModel = (await modelResponse.json()) as ModelState;
      const nextDatabase = (await databaseResponse.json()) as DatabaseState;
      const nextSnapshot = (await snapshotResponse.json()) as ResearchSnapshot;
      setModel(nextModel);
      setDatabase(nextDatabase);
      setSnapshot(nextSnapshot);

      const latest = await Promise.all(scopeDefinitions.map(async ({ scope }) => {
        const response = await fetch(`/api/v1/ai/strategy-analysis/latest?scope=${scope}`);
        if (response.status === 404) return [scope, undefined] as const;
        if (!response.ok) throw new Error(`${scopeDefinition(scope).title}会话读取失败`);
        return [scope, (await response.json()) as AnalysisState] as const;
      }));
      const nextSessions: Partial<Record<Scope, AnalysisState>> = {};
      latest.forEach(([scope, result]) => {
        if (result) nextSessions[scope] = result;
      });
      setSessions(nextSessions);
      const staleCount = Object.values(nextSessions).filter((item) => item?.stale).length;
      setMessage(
        !nextModel.configured
          ? "AI模型尚未配置"
          : staleCount
            ? `${staleCount}个研究会话需要按最新证据更新`
            : "AI模型与研究证据已就绪",
      );
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "九章AI初始化失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // External requests establish model, database, snapshot and archived analysis state.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const active = sessions[activeScope];
  const requiredReview = activeScope === "risk" || activeScope === "audit";
  const effectiveReview = requiredReview || humanReview;
  const configuredSteps = [database?.configured, Boolean(snapshot?.as_of_date), model?.configured && model.api_key_configured];
  const configuredCount = configuredSteps.filter(Boolean).length;
  const sessionCount = Object.values(sessions).filter(Boolean).length;
  const staleSessionCount = Object.values(sessions).filter((item) => item?.stale).length;

  const visibleSections = useMemo(
    () => sectionDefinitions.filter((section) => viewMode === "exploratory" || section.strict),
    [viewMode],
  );

  const visibleReferences = useMemo(() => {
    if (!active) return [];
    if (!selectedEvidence.length) return active.references;
    return active.references.filter((reference) => selectedEvidence.includes(reference.key));
  }, [active, selectedEvidence]);

  async function generate(scope: Scope) {
    setLoading(true);
    setMessage(`${model?.provider_name ?? "AI模型"}正在核对${scopeDefinition(scope).title}结构化证据`);
    try {
      const response = await authFetch("/api/v1/ai/strategy-analysis", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scope, regenerate: Boolean(sessions[scope]) }),
      });
      const body = (await response.json()) as AnalysisState & { detail?: string };
      if (!response.ok) throw new Error(body.detail ?? "AI研究任务失败");
      setSessions((current) => ({ ...current, [scope]: body }));
      setActiveScope(scope);
      setSelectedEvidence([]);
      setMessage(`${scopeDefinition(scope).title}解读已归档并绑定当前证据`);
    } catch (error: unknown) {
      setMessage(error instanceof Error ? error.message : "AI研究任务失败");
    } finally {
      setLoading(false);
    }
  }

  async function refreshStaleSessions() {
    const staleScopes = scopeDefinitions
      .map((item) => item.scope)
      .filter((scope) => sessions[scope]?.stale);
    if (!staleScopes.length || loading) return;
    if (!window.confirm(`将顺序调用当前AI模型刷新${staleScopes.length}个过期会话；任一失败即停止。是否继续？`)) return;
    setLoading(true);
    let refreshed = 0;
    try {
      for (const scope of staleScopes) {
        setMessage(`正在刷新 ${refreshed + 1}/${staleScopes.length} · ${scopeDefinition(scope).title}`);
        const response = await authFetch("/api/v1/ai/strategy-analysis", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ scope, regenerate: true }),
        });
        const body = (await response.json().catch(() => ({}))) as Partial<AnalysisState> & { detail?: string };
        if (!response.ok || !body.id) throw new Error(body.detail ?? `${scopeDefinition(scope).title}刷新失败`);
        setSessions((current) => ({ ...current, [scope]: body as AnalysisState }));
        refreshed += 1;
      }
      setMessage(`已按最新证据顺序刷新${refreshed}个会话`);
    } catch (error: unknown) {
      setMessage(`已刷新${refreshed}个后停止：${error instanceof Error ? error.message : "AI会话刷新失败"}`);
    } finally {
      setLoading(false);
    }
  }

  function selectScope(scope: Scope) {
    setActiveScope(scope);
    setSelectedEvidence([]);
  }

  function selectInsight(keys: string[]) {
    setSelectedEvidence((current) => current.length === keys.length && current.every((key) => keys.includes(key)) ? [] : keys);
  }

  return (
    <AppShell active="九章AI">
      <main className="jiuzhang-ai-workspace institutional-workspace">
        <ResearchPageHeader
          showModelEvidence
          code={`JIUZHANG AI · ${model?.model ?? "MODEL PENDING"}`}
          title="九章AI"
          description="让当前AI模型在结构化量化工具、历史时点证据和人工审核边界内完成研究解读、风险诊断与报告协作"
          status={message}
          detail={snapshot?.as_of_date ? `权威研究水位 ${snapshot.as_of_date}` : "等待研究快照"}
          action={<button className="header-inline-refresh" type="button" onClick={() => void load()} disabled={loading}>{loading ? "核验中" : "核对会话"}</button>}
        />

        <ResearchDecisionBar
          ariaLabel="九章AI决策摘要"
          code="AI RESEARCH DECISION PATH"
          title="工具取证、受控解读、人工审核"
          description="AI模型只接收结构化工具证据与绑定截止日；模型输出必须保留引用、限制与审核状态，不能替代量化计算或交易决策。"
          steps={["工具取证", "AI分析", "人工审核", "结果归档"]}
          items={[
            {
              label: "模型状态",
              value: model?.configured && model.api_key_configured ? "AI模型已就绪" : "AI模型未就绪",
              detail: model?.model ?? "等待模型配置",
              tone: model?.configured && model.api_key_configured ? "ready" : "blocked",
            },
            {
              label: "证据快照",
              value: snapshot?.as_of_date ?? "—",
              detail: snapshot?.freshness_status === "current" ? "与当前研究水位一致" : "需要核对新鲜度",
              tone: snapshot?.freshness_status === "current" ? "ready" : "watch",
            },
            {
              label: "受控会话",
              value: `${sessionCount}/6`,
              detail: `${staleSessionCount}个会话待更新`,
              tone: staleSessionCount ? "watch" : sessionCount ? "ready" : "neutral",
            },
            {
              label: "当前模式",
              value: viewMode === "strict" ? "严谨模式" : "启发模式",
              detail: effectiveReview ? "必须人工审核" : "日常研究标记",
              tone: "accent",
            },
            {
              label: "能力边界",
              value: "不执行交易",
              detail: "不直连数据库、不运行未验收代码",
              tone: "manual",
            },
          ]}
        />

        <nav className="ai-local-nav workspace-local-nav" aria-label="九章AI工作区导航">
          <a href="#ai-sessions"><span>01</span><strong>研究会话</strong></a>
          <a href="#ai-workbench"><span>02</span><strong>研究助手</strong></a>
          <a href="#ai-lineage"><span>03</span><strong>证据血缘</strong></a>
          <a href="#ai-boundaries"><span>04</span><strong>能力边界</strong></a>
        </nav>

        <section className="ai-readiness-strip">
          <div><span>INITIALIZATION</span><strong>{configuredCount}/3</strong><em>初始化进度</em></div>
          <article className={database?.configured ? "is-ready" : "is-blocked"}><i /><span>PostgreSQL</span><strong>{database?.configured ? "已配置" : "未配置"}</strong></article>
          <article className={snapshot?.freshness_status === "current" ? "is-ready" : "is-warning"}><i /><span>研究快照</span><strong>{snapshot?.as_of_date ?? "不可用"}</strong></article>
          <article className={model?.configured && model.api_key_configured ? "is-ready" : "is-blocked"}><i /><span>{model?.provider_name ?? "AI模型"}</span><strong>{model?.configured ? model.model : "未配置"}</strong></article>
          <Link href="/settings">打开配置向导</Link>
        </section>

        <section className="ai-command-grid" id="ai-sessions">
          <aside className="ai-session-panel">
            <div className="ai-panel-title"><div><span>RESEARCH SESSIONS</span><h2>受控研究会话</h2></div><em>{sessionCount}/6 已生成</em></div>
            <div className="ai-session-list">
              {scopeDefinitions.map((definition) => {
                const session = sessions[definition.scope];
                return <button type="button" key={definition.scope} className={activeScope === definition.scope ? "is-active" : ""} onClick={() => selectScope(definition.scope)}><span>{definition.code}</span><div><strong>{definition.title}</strong><small>{session ? `${session.data_cutoff ?? "未知截止"} · ${session.stale ? "已过期" : "已对齐"}` : "尚无会话"}</small></div><i className={session ? session.stale ? "is-warning" : "is-ready" : "is-empty"} /></button>;
              })}
            </div>
            {staleSessionCount > 0 ? <button className="ai-stale-refresh" type="button" disabled={loading || !model?.configured} onClick={() => void refreshStaleSessions()}>顺序刷新 {staleSessionCount} 个过期会话</button> : null}
            <div className="ai-session-summary"><span>当前会话</span><strong>{scopeDefinition(activeScope).title}</strong><p>{scopeDefinition(activeScope).description}</p></div>
          </aside>

          <section className="ai-conversation-panel">
            <div className="ai-panel-title"><div><span>EVIDENCE-GROUNDED ANALYSIS</span><h2>{scopeDefinition(activeScope).prompt}</h2></div><em>{active ? dateTime(active.generated_at) : "等待生成"}</em></div>

            {active ? <div className="ai-analysis-content">
              <div className={`ai-analysis-status ${active.stale ? "is-stale" : "is-current"}`}><span>{active.stale ? "证据已更新" : "证据已对齐"}</span><strong>{active.stale ? `会话截止${active.data_cutoff ?? "未知"}，当前水位${snapshot?.as_of_date ?? "未知"}` : `${active.model_id} · ${active.prompt_version}`}</strong></div>
              <section className="ai-executive-summary"><span>EXECUTIVE SUMMARY</span><p>{active.analysis.summary}</p></section>
              {visibleSections.map((section) => {
                const items = active.analysis[section.key];
                if (!items.length) return null;
                return <section className="ai-insight-section" key={section.key}><div><span>{section.eyebrow}</span><h3>{section.label}</h3>{!section.strict && <em>推测性内容 · 必须人工复核</em>}</div><ol>{items.map((item, index) => {
                  const selected = item.evidence_keys.length > 0 && selectedEvidence.length === item.evidence_keys.length && selectedEvidence.every((key) => item.evidence_keys.includes(key));
                  return <li key={`${section.key}-${index}`} className={selected ? "is-selected" : ""}><button type="button" onClick={() => selectInsight(item.evidence_keys)}><p>{item.text}</p><div>{item.evidence_keys.map((key) => <code key={key}>{key}</code>)}{!item.evidence_keys.length && <span>无证据键 · 不进入事实层</span>}</div></button></li>;
                })}</ol></section>;
              })}
            </div> : <div className="ai-guided-empty">
              <span>READY FOR CONTROLLED RESEARCH</span>
              <h2>从一个可验证任务开始</h2>
              <p>系统只把当前工作区的结构化证据提交给已配置模型，不把开放式问题转换成未经授权的数据检索。</p>
              <div>{scopeDefinitions.slice(0, 3).map((definition) => <button type="button" key={definition.scope} onClick={() => selectScope(definition.scope)}><span>{definition.code}</span><strong>{definition.prompt}</strong><small>{definition.description}</small></button>)}</div>
            </div>}

            <div className="ai-task-composer">
              <div><span>受控任务</span><strong>{scopeDefinition(activeScope).prompt}</strong><small>数据截止由工具自动绑定，不能在提示词中绕过。</small></div>
              <button type="button" disabled={loading || !model?.configured || !database?.configured || !snapshot?.as_of_date} onClick={() => void generate(activeScope)}>{loading ? "AI模型处理中" : active ? "按最新证据重新生成" : "启动受控研究"}</button>
            </div>
          </section>

          <aside className="ai-control-panel">
            <div className="ai-panel-title"><div><span>BEHAVIOR CONTROL</span><h2>研究行为控制</h2></div><em>不改写模型参数</em></div>
            <div className="ai-control-block"><strong>解读模式</strong><div className="ai-segmented"><button className={viewMode === "strict" ? "is-active" : ""} type="button" onClick={() => setViewMode("strict")}>严谨模式</button><button className={viewMode === "exploratory" ? "is-active" : ""} type="button" onClick={() => setViewMode("exploratory")}>启发模式</button></div><p>{viewMode === "strict" ? "只展示事实、异常、风险和限制。" : "增加研究假设与后续建议，并保持推测标签。"}</p></div>
            <div className="ai-control-block"><strong>数据边界</strong><select defaultValue="current"><option value="current">当前权威快照 · {snapshot?.as_of_date ?? "—"}</option><option disabled>最近3年 · 工具尚未参数化</option><option disabled>最近1年 · 工具尚未参数化</option></select><p>时间窗口必须由量化工具裁剪，不能只靠提示词声明。</p></div>
            <div className="ai-control-block"><strong>人工审核</strong><button type="button" className={`ai-review-toggle ${effectiveReview ? "is-on" : ""}`} disabled={requiredReview} onClick={() => setHumanReview((value) => !value)}><i /><span>{effectiveReview ? "必须审核" : "日常研究"}</span></button><p>{requiredReview ? "风险与审计任务强制人工审核。" : "关闭只影响会话标记，不放宽证据门禁。"}</p></div>
            <div className="ai-control-block"><strong>能力边界</strong><div className="ai-capability-ledger"><p><i className="is-ready" /><span>结构化研究解读</span><em>可用</em></p><p><i className="is-ready" /><span>策略与风险助手</span><em>可用</em></p><p><i className="is-warning" /><span>报告版本对比</span><em>待契约</em></p><p><i className="is-locked" /><span>Python代码沙箱</span><em>锁定</em></p></div></div>
          </aside>
        </section>

        <section className="ai-workbench-grid" id="ai-workbench">
          <article><span>01 · RESEARCH QA</span><h3>研究问答</h3><p>通过六类结构化任务保留上下文、数据截止和证据引用。</p><button type="button" onClick={() => selectScope("overview")}>进入研究总览</button></article>
          <article><span>02 · STRATEGY ASSISTANT</span><h3>策略助手</h3><p>解释执行、前瞻、风险和稳定性，不自动调参或创建订单。</p><button type="button" onClick={() => selectScope("forward")}>诊断前瞻推进</button></article>
          <article className="is-partial"><span>03 · REPORT COLLABORATION</span><h3>报告协作</h3><p>当前结构化摘要可作为受控草稿；AI与人工版本差异尚未建立持久化契约。</p><button type="button" disabled>版本对比 · 待接入</button></article>
          <article className="is-locked"><span>04 · CODE INTERPRETER</span><h3>代码解释器</h3><p>尚未部署隔离的Python执行沙箱、资源配额和产物审计，不执行模型生成代码。</p><button type="button" disabled>沙箱未验收</button></article>
        </section>

        <section className="ai-lineage-panel" id="ai-lineage">
          <div className="ai-panel-title"><div><span>INTERACTIVE LINEAGE</span><h2>{selectedEvidence.length ? "所选结论的证据路径" : "当前会话完整证据血缘"}</h2></div><em>{visibleReferences.length}个证据节点</em></div>
          {active ? <div className="ai-lineage-grid">{visibleReferences.map((reference) => {
            const freshness = !reference.data_cutoff ? "unknown" : reference.data_cutoff === snapshot?.as_of_date ? "current" : "aged";
            return <article key={reference.key} className={selectedEvidence.includes(reference.key) ? "is-highlighted" : ""}><i className={`is-${freshness}`} /><span>{reference.key}</span><strong>{reference.source}</strong><p><code>{compactId(reference.run_id)}</code><em>{reference.data_cutoff ?? "无截止日"}</em></p><small>{freshness === "current" ? "与当前研究水位一致" : freshness === "aged" ? "早于当前研究水位，需检查时效" : "缺少可比较截止日"}</small></article>;
          })}</div> : <div className="ai-lineage-empty">生成或选择一个研究会话后，可点击任意结论查看支撑它的数据表、运行编号与截止日期。</div>}
          <footer><span>引用完整性替代虚构置信度</span><strong>系统不生成未经校准的“AI置信度百分比”；以证据键覆盖、新鲜度和运行血缘作为可信依据。</strong></footer>
        </section>

        <section className="ai-locked-prompts" id="ai-boundaries">
          <div><span>LOCKED PROMPT LIBRARY</span><h2>等待数据工具后解锁的场景</h2></div>
          <article><strong>新能源板块资金流向</strong><p>缺少已验收的大单、主力和北向资金工具，不允许AI模型根据涨跌幅代替。</p><em>资金数据契约待接入</em></article>
          <article><strong>茅台与五粮液财报估值对比</strong><p>需绑定财务披露日、估值截面和证券证据，不能用模型记忆回答。</p><em>财务时点工具待接入</em></article>
          <article><strong>半导体行业月度研报</strong><p>需先完成行业、事件、引用和草稿版本管理，再开放报告协作。</p><em>报告工作流待接入</em></article>
        </section>
      </main>
    </AppShell>
  );
}
