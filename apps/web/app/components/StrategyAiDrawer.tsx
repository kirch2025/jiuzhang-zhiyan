"use client";

import { useCallback, useEffect, useState } from "react";
import type { StrategyView } from "./StrategyResearchHeader";
import { authFetch } from "./ApplicationAuthGate";

const API = "/api/v1/ai/strategy-analysis";

type Insight = {
  text: string;
  evidence_keys: string[];
};

type AnalysisState = {
  id: string;
  scope: StrategyView;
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

type Props = {
  open: boolean;
  scope: StrategyView;
  onClose: () => void;
};

type AiModelState = {
  configured: boolean;
  provider_name: string | null;
  model: string | null;
  api_key_configured: boolean;
};

const scopeNames: Record<StrategyView, string> = {
  overview: "研究总览",
  execution: "执行与账本",
  forward: "前瞻推进",
  risk: "风险监控",
  stability: "稳定性",
  audit: "审计证据",
};

const sectionDefinitions: Array<{
  key: keyof AnalysisState["analysis"];
  label: string;
  eyebrow: string;
}> = [
  { key: "facts", label: "证据事实", eyebrow: "VERIFIED FACTS" },
  { key: "anomalies", label: "异常与门禁", eyebrow: "ANOMALIES & GATES" },
  { key: "hypotheses", label: "研究假设", eyebrow: "RESEARCH HYPOTHESES" },
  { key: "risks", label: "风险提示", eyebrow: "RISK DISCLOSURE" },
  { key: "recommendations", label: "后续研究建议", eyebrow: "NEXT RESEARCH" },
  { key: "limitations", label: "数据限制", eyebrow: "LIMITATIONS" },
];

function compactId(value: string | null) {
  return value ? `${value.slice(0, 8)}…${value.slice(-4)}` : "—";
}

export function StrategyAiDrawer({ open, scope, onClose }: Props) {
  const [result, setResult] = useState<AnalysisState>();
  const [modelState, setModelState] = useState<AiModelState | null>(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("正在读取已有解读");

  const loadLatest = useCallback(async () => {
    setLoading(true);
    setResult(undefined);
    setMessage("正在读取已有解读");
    try {
      const modelResponse = await fetch(
        "/api/v1/system/ai-model",
      );
      if (modelResponse.ok) {
        setModelState((await modelResponse.json()) as AiModelState);
      } else {
        setModelState(null);
      }
      const response = await fetch(`${API}/latest?scope=${scope}`);
      if (response.status === 404) {
        setMessage("当前证据快照尚未生成九章AI解读");
        return;
      }
      if (!response.ok) throw new Error("AI解读接口不可用");
      const current = (await response.json()) as AnalysisState;
      setResult(current);
      setMessage(current.stale ? "数据已经更新，建议重新生成" : "证据快照与当前数据一致");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "读取AI解读失败");
    } finally {
      setLoading(false);
    }
  }, [scope]);

  useEffect(() => {
    if (!open) return;
    // State updates occur after the external request resolves.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadLatest();
  }, [loadLatest, open]);

  useEffect(() => {
    if (!open) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose, open]);

  async function generate() {
    setLoading(true);
    setMessage(`${modelState?.provider_name ?? "AI模型"}正在核对结构化证据，请稍候`);
    try {
      const response = await authFetch(API, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scope,
          regenerate: Boolean(result),
        }),
      });
      const body = (await response.json()) as AnalysisState & { detail?: string };
      if (!response.ok) throw new Error(body.detail ?? "AI研究解读生成失败");
      setResult(body);
      setMessage("解读已归档，证据快照与当前数据一致");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "AI研究解读生成失败");
    } finally {
      setLoading(false);
    }
  }

  if (!open) return null;

  return (
    <div className="strategy-ai-layer" role="presentation">
      <button
        type="button"
        className="strategy-ai-backdrop"
        aria-label="关闭九章AI研究解读"
        onClick={onClose}
      />
      <aside
        className="strategy-ai-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="strategy-ai-title"
      >
        <header>
          <div>
            <span>JIUZHANG AI · EVIDENCE-GROUNDED</span>
            <h2 id="strategy-ai-title">九章AI研究解读</h2>
            <p>
              {scopeNames[scope]} · 结构化证据驱动 ·{" "}
              {modelState?.configured
                ? `${modelState.provider_name ?? "AI模型"} · ${modelState.model ?? "模型ID未知"}`
                : "AI模型状态不可用"}
            </p>
          </div>
          <button type="button" aria-label="关闭" onClick={onClose}>
            ×
          </button>
        </header>

        <div className="strategy-ai-status" data-stale={result?.stale ? "true" : "false"}>
          <span>{result?.stale ? "解读已过期" : result ? "证据已对齐" : "尚无解读"}</span>
          <strong>{message}</strong>
        </div>

        <div className="strategy-ai-actions">
          <button type="button" disabled={loading} onClick={() => void generate()}>
            {loading ? "处理中…" : result ? "按当前证据重新生成" : "生成研究解读"}
          </button>
          <em>
            AI模型：{modelState?.provider_name ?? "状态不可用"} / {modelState?.model ?? "模型未知"} · 手动触发 ·
            不自动调参 · 不产生交易指令
          </em>
        </div>

        <div className="strategy-ai-content">
          {result ? (
            <>
              <section className="strategy-ai-summary">
                <span>EXECUTIVE SUMMARY</span>
                <p>{result.analysis.summary}</p>
              </section>

              {sectionDefinitions.map((section) => {
                const items = result.analysis[section.key];
                if (!Array.isArray(items) || items.length === 0) return null;
                return (
                  <section className="strategy-ai-section" key={section.key}>
                    <div>
                      <span>{section.eyebrow}</span>
                      <h3>{section.label}</h3>
                    </div>
                    <ol>
                      {items.map((item, index) => (
                        <li key={`${section.key}-${index}`}>
                          <p>{item.text}</p>
                          <div>
                            {item.evidence_keys.map((key) => (
                              <code key={key}>{key}</code>
                            ))}
                          </div>
                        </li>
                      ))}
                    </ol>
                  </section>
                );
              })}

              <details className="strategy-ai-references">
                <summary>查看证据来源与运行血缘</summary>
                <div>
                  {result.references.map((reference) => (
                    <p key={reference.key}>
                      <strong>{reference.key}</strong>
                      <span>{reference.source}</span>
                      <code>{compactId(reference.run_id)}</code>
                    </p>
                  ))}
                </div>
              </details>

              <footer>
                <span>
                  数据截止 {result.data_cutoff ?? "—"} · {result.model_id}
                </span>
                <span>
                  提示词 {result.prompt_version} · 生成于{" "}
                  {new Date(result.generated_at).toLocaleString("zh-CN")}
                </span>
                <p>{result.result_boundary}</p>
              </footer>
            </>
          ) : (
            <div className="strategy-ai-empty">
              <strong>等待生成受控研究解读</strong>
              <p>
                系统将把当前工作区的结构化指标、门禁、数据质量和运行血缘提交给已配置AI模型，
                不会只凭图形像素猜测结论。
              </p>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
