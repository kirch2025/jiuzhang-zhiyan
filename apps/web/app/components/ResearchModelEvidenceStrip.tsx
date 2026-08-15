"use client";

import { useEffect, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";

type EvidenceState = {
  evidence_cutoff: string | null;
  factor_trade_date: string | null;
  execution_status: "ready" | "running" | "failed" | "unavailable";
  data_evidence_status: "ready" | "blocked" | "unknown";
  statistical_evidence_status: "promising" | "mixed" | "weak" | "unknown";
  economic_evidence_status: "positive" | "not_proven" | "unknown";
  release_status: "released" | "not_released";
  confidence: "high" | "medium" | "low";
  summary: string;
  primary_model: {
    algorithm_name: string;
    registry_role: "champion" | "challenger";
    model_version: string | null;
    artifact_status: string | null;
    active_for_ranking: boolean;
  };
  promotion_gate: {
    status: "eligible" | "observing" | "not_eligible";
    eligible_for_manual_release: boolean;
    window_count: number;
    succeeded_window_count: number;
    current_model_run_matched: boolean;
    criteria: Array<{
      key: string;
      label: string;
      status: "passed" | "failed" | "insufficient";
      observed: string | number | boolean | null;
      threshold: string;
      detail: string;
    }>;
    next_action: string;
  };
  automatic_model_replacement_allowed: false;
  automatic_execution_allowed: false;
  usage_boundary: string;
};

const labels = {
  ready: "工程链路就绪",
  running: "研究任务运行中",
  failed: "研究执行异常",
  unavailable: "研究状态不可用",
  blocked: "完整性硬阻断",
  unknown: "证据待形成",
  promising: "统计排序较好",
  mixed: "统计证据混合",
  weak: "统计证据偏弱",
  positive: "成本后比较为正",
  not_proven: "经济效果未证明",
  released: "主排序已发布",
  not_released: "主排序未发布",
  eligible: "可进入人工发布复核",
  observing: "晋级证据积累中",
  not_eligible: "暂未达到晋级条件",
};

export function ResearchModelEvidenceStrip() {
  const [evidence, setEvidence] = useState<EvidenceState>();
  const [message, setMessage] = useState("正在核对三模型统一证据");

  useEffect(() => {
    let cancelled = false;
    authFetch("/api/v1/research/model-evidence")
      .then(async (response) => {
        if (!response.ok) throw new Error("三模型统一证据暂不可用");
        return response.json() as Promise<EvidenceState>;
      })
      .then((next) => {
        if (!cancelled) setEvidence(next);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setMessage(error instanceof Error ? error.message : "三模型统一证据暂不可用");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!evidence) {
    return (
      <section className="research-model-evidence-strip is-loading" aria-label="三模型统一研究证据">
        <span>MODEL EVIDENCE CONTRACT</span>
        <strong>{message}</strong>
      </section>
    );
  }

  if (!evidence.promotion_gate || !Array.isArray(evidence.promotion_gate.criteria)) {
    return (
      <section className="research-model-evidence-strip is-loading" aria-label="三模型统一研究证据">
        <span>MODEL EVIDENCE CONTRACT</span>
        <strong>统一证据缺少晋级门禁，已禁止渲染推断性状态</strong>
      </section>
    );
  }

  const gateDetail = evidence.promotion_gate.criteria
    .map((item) => `${item.label}：${item.status === "passed" ? "通过" : item.status === "failed" ? "未通过" : "证据不足"}（${item.threshold}）`)
    .join("\n");

  return (
    <section className="research-model-evidence-strip" aria-label="三模型统一研究证据">
      <div className="research-model-evidence-summary">
        <span>MODEL EVIDENCE CONTRACT</span>
        <strong>{evidence.summary}</strong>
        <small>截止 {evidence.evidence_cutoff ?? "—"} · 因子日 {evidence.factor_trade_date ?? "—"}</small>
      </div>
      <div data-state={evidence.execution_status}>
        <span>工程 / 数据</span>
        <strong>{labels[evidence.execution_status]}</strong>
        <small>{labels[evidence.data_evidence_status]}</small>
      </div>
      <div data-state={evidence.statistical_evidence_status}>
        <span>统计 / 经济</span>
        <strong>{labels[evidence.statistical_evidence_status]}</strong>
        <small>{labels[evidence.economic_evidence_status]}</small>
      </div>
      <div data-state={evidence.promotion_gate.status} title={`${gateDetail}\n${evidence.promotion_gate.next_action}`}>
        <span>LightGBM目标主模型</span>
        <strong>{labels[evidence.release_status]}</strong>
        <small>{labels[evidence.promotion_gate.status]} · {evidence.promotion_gate.succeeded_window_count}/{Math.max(evidence.promotion_gate.window_count, 3)}窗口</small>
      </div>
      <div data-state="manual-only">
        <span>使用权限</span>
        <strong>仅研究与人工决策</strong>
        <small>自动替换关闭 · 自动交易关闭</small>
      </div>
    </section>
  );
}
