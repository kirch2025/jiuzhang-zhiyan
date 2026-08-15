"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";

const FORWARD_ADVANCEMENT_API =
  "/api/v1/models/forward-advancement/overview";
const RISK_API = "/api/v1/models/risk-monitor/overview";
const STABILITY_API =
  "/api/v1/models/forward-stability/overview";
const FRESHNESS_API =
  "/api/v1/models/research-freshness";
const RESEARCH_ADVANCEMENT_API =
  "/api/v1/models/research-advancement";
const AUTOMATION_API =
  "/api/v1/system/automation/daily-sync";

export type StrategyView =
  | "overview"
  | "execution"
  | "forward"
  | "risk"
  | "stability"
  | "audit";

type AdvancementOverview = {
  id: string;
  governance_status: string;
  requested_end: string | null;
  open_trade_day_count: number;
  st_status_ready_days: number;
  price_limit_ready_days: number;
};

type RiskOverview = {
  id: string;
  governance_status: string;
  evaluation_end: string | null;
  forward_observation_day_count: number;
  forward_lineage_gap_day_count: number;
};

type StabilityOverview = {
  id: string;
  governance_status: string;
  forward_end: string | null;
  forward_observation_day_count: number;
  minimum_gate_day_count: number;
  promotion_review_day_count: number;
  hard_integrity_violation_count: number;
  stability_gate_eligible: boolean;
};

type ResearchFreshness = {
  price_date: string | null;
  metric_date: string | null;
  adjustment_date: string | null;
  latest_input_date: string | null;
  factor_date: string | null;
  processed_date: string | null;
  score_date: string | null;
  tradeability_date: string | null;
  advancement_date: string | null;
  risk_date: string | null;
  strategy_date: string | null;
  frozen_weight_fingerprint: string | null;
  lag_trade_days: number | null;
  inputs_ready: boolean;
  strategy_current: boolean;
  freshness_status: "current" | "lagging" | "stale" | "blocked" | "advancing";
  advancement_status: string | null;
  advancement_stage: string | null;
  advancement_progress_percent: number | null;
};

type AdvancementRun = {
  id: string;
  status: "running" | "succeeded" | "failed" | "noop";
  stage: string;
  progress_percent: number;
  error_message: string | null;
};

type AutomationState = {
  enabled: boolean;
  scheduler_running: boolean;
  primary_time: string;
  retry_time: string;
};

type Props = {
  activeView: StrategyView;
  onViewChange: (view: StrategyView) => void;
  v13Governance?: string | null;
  v13RunId?: string | null;
  busy: boolean;
  onRefresh: () => Promise<void>;
  onOpenAi: () => void;
};

const views: Array<{
  id: StrategyView;
  label: string;
  eyebrow: string;
}> = [
  { id: "overview", label: "研究总览", eyebrow: "OVERVIEW" },
  { id: "execution", label: "执行与账本", eyebrow: "EXECUTION" },
  { id: "forward", label: "前瞻推进", eyebrow: "FORWARD" },
  { id: "risk", label: "风险监控", eyebrow: "RISK" },
  { id: "stability", label: "稳定性", eyebrow: "STABILITY" },
  { id: "audit", label: "审计证据", eyebrow: "AUDIT" },
];

function stateLabel(value: string | null | undefined) {
  const labels: Record<string, string> = {
    input_ready: "输入就绪",
    shadow_ready: "影子就绪",
    scenario_ready: "情景就绪",
    forward_monitoring: "前瞻监控中",
    accumulating: "样本累计中",
    stable_observation: "稳定观察",
    review_required: "需要复核",
    rejected: "历史候选未晋级",
    shadow: "影子观察",
  };
  return value ? (labels[value] ?? value) : "等待证据";
}

function semanticState(
  value: string | null | undefined,
): "ready" | "watch" | "blocked" | "unknown" {
  if (
    value === "input_ready" ||
    value === "shadow_ready" ||
    value === "scenario_ready" ||
    value === "forward_monitoring" ||
    value === "stable_observation" ||
    value === "shadow"
  ) {
    return "ready";
  }
  if (value === "accumulating" || value === "review_required" || value === "rejected") return "watch";
  return "unknown";
}

export function StrategyResearchHeader({
  activeView,
  onViewChange,
  v13Governance,
  v13RunId,
  busy,
  onRefresh,
  onOpenAi,
}: Props) {
  const [advancement, setAdvancement] = useState<AdvancementOverview>();
  const [risk, setRisk] = useState<RiskOverview>();
  const [stability, setStability] = useState<StabilityOverview>();
  const [freshness, setFreshness] = useState<ResearchFreshness>();
  const [statusMessage, setStatusMessage] = useState("正在核对研究链路");
  const [advancementRunId, setAdvancementRunId] = useState<string>();
  const [advanceBusy, setAdvanceBusy] = useState(false);
  const [automation, setAutomation] = useState<AutomationState>();

  const loadStatus = useCallback(async () => {
    try {
      const responses = await Promise.all([
        fetch(FORWARD_ADVANCEMENT_API),
        fetch(RISK_API),
        fetch(STABILITY_API),
        fetch(FRESHNESS_API),
        fetch(AUTOMATION_API),
      ]);
      if (responses.some((response) => !response.ok)) {
        throw new Error("status unavailable");
      }
      setAdvancement((await responses[0].json()) as AdvancementOverview);
      setRisk((await responses[1].json()) as RiskOverview);
      setStability((await responses[2].json()) as StabilityOverview);
      const nextFreshness = (await responses[3].json()) as ResearchFreshness;
      setAutomation((await responses[4].json()) as AutomationState);
      setFreshness(nextFreshness);
      setAdvanceBusy(nextFreshness.freshness_status === "advancing");
      setStatusMessage("PostgreSQL 研究链路已核对");
    } catch {
      setStatusMessage("部分研究状态暂不可用");
    }
  }, []);

  useEffect(() => {
    // State updates occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadStatus();
  }, [loadStatus]);

  const refreshAll = useCallback(async () => {
    await Promise.all([loadStatus(), onRefresh()]);
  }, [loadStatus, onRefresh]);

  const advanceToLatest = useCallback(async () => {
    setAdvanceBusy(true);
    setStatusMessage("正在创建受控研究推进任务");
    try {
      const response = await authFetch(`${RESEARCH_ADVANCEMENT_API}/calculate`, {
        method: "POST",
      });
      if (!response.ok) throw new Error("advancement unavailable");
      const created = (await response.json()) as { run_id: string };
      setAdvancementRunId(created.run_id);
      setStatusMessage("研究证据正在按冻结参数推进");
    } catch {
      setAdvanceBusy(false);
      setStatusMessage("无法启动推进，请检查输入水位或已有运行任务");
      await loadStatus();
    }
  }, [loadStatus]);

  useEffect(() => {
    if (!advancementRunId) return;
    let attempts = 0;
    const timer = window.setInterval(() => {
      attempts += 1;
      void fetch(`${RESEARCH_ADVANCEMENT_API}/runs/${advancementRunId}`)
        .then(async (response) => {
          if (!response.ok) throw new Error("run unavailable");
          return (await response.json()) as AdvancementRun;
        })
        .then(async (run) => {
          setStatusMessage(
            run.status === "running"
              ? `研究推进：${run.stage} · ${run.progress_percent}%`
              : run.status === "succeeded"
                ? "研究证据已推进至最新共同交易日"
                : `研究推进未完成：${run.error_message ?? run.stage}`,
          );
          if (run.status !== "running") {
            window.clearInterval(timer);
            setAdvancementRunId(undefined);
            setAdvanceBusy(false);
            await refreshAll();
          }
        })
        .catch(() => undefined);
      if (attempts >= 120) {
        window.clearInterval(timer);
        setAdvancementRunId(undefined);
        setStatusMessage("推进任务继续在后台运行，请稍后刷新证据");
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [advancementRunId, refreshAll]);

  const observedDays =
    stability?.forward_observation_day_count ??
    risk?.forward_observation_day_count ??
    0;
  const minimumDays = stability?.minimum_gate_day_count ?? 60;
  const remainingDays = Math.max(0, minimumDays - observedDays);
  const stReady =
    advancement &&
    advancement.open_trade_day_count > 0 &&
    advancement.st_status_ready_days === advancement.open_trade_day_count;
  const limitReady =
    advancement &&
    advancement.open_trade_day_count > 0 &&
    advancement.price_limit_ready_days === advancement.open_trade_day_count;
  const dataEnd = freshness?.strategy_date
    ?? stability?.forward_end
    ?? risk?.evaluation_end
    ?? advancement?.requested_end
    ?? "—";
  const freshnessState = freshness?.freshness_status ?? "blocked";

  const lineageItems = useMemo(
    () =>
      [
        ["V1.3 可执行组合", v13RunId],
        ["V1.8 前瞻输入", advancement?.id],
        ["V1.7 风险监控", risk?.id],
        ["V1.9 稳定性", stability?.id],
      ] as const,
    [advancement?.id, risk?.id, stability?.id, v13RunId],
  );

  return (
    <section className="strategy-command-center" aria-label="策略研究状态中枢">
      <div className="strategy-command-topline">
        <div>
          <span>RESEARCH CONTROL PLANE</span>
          <strong>{statusMessage}</strong>
          <em>
            策略截止 {dataEnd} · 输入目标 {freshness?.latest_input_date ?? "—"} ·
            滞后 {freshness?.lag_trade_days ?? "—"} 个交易日
          </em>
        </div>
        <div className="strategy-command-actions">
          <button type="button" className="ai" onClick={onOpenAi}>
            九章AI解读
          </button>
          <button
            type="button"
            className="advance"
            onClick={() => void advanceToLatest()}
            disabled={advanceBusy || !freshness?.inputs_ready || freshness.strategy_current}
          >
            {advanceBusy ? "推进中" : freshness?.strategy_current ? "证据已最新" : "推进至最新"}
          </button>
          <button type="button" onClick={() => void refreshAll()} disabled={busy}>
            {busy ? "刷新中" : "刷新全部证据"}
          </button>
        </div>
      </div>

      <details className="strategy-gate-details">
        <summary>
          <span>完整门禁与时效详情</span>
          <strong>{dataEnd}</strong>
          <em>ST {stReady ? "完整" : "待核验"} · 涨跌停 {limitReady ? "完整" : "待核验"} · 稳定性 {observedDays}/{minimumDays}</em>
        </summary>
        <div className="strategy-freshness-grid" data-state={freshnessState}>
          <article><span>行情 / 每日指标</span><strong>{freshness?.latest_input_date ?? "—"}</strong><em>{freshness?.price_date === freshness?.metric_date ? "同日对齐" : "输入未对齐"}</em></article>
          <article><span>因子预处理</span><strong>{freshness?.processed_date ?? "—"}</strong><em>基础因子 {freshness?.factor_date ?? "—"}</em></article>
          <article><span>冻结模型评分</span><strong>{freshness?.score_date ?? "—"}</strong><em>权重 {freshness?.frozen_weight_fingerprint?.slice(0, 8) ?? "—"}</em></article>
          <article><span>交易门禁</span><strong>{freshness?.tradeability_date ?? "—"}</strong><em>ST / 涨跌停 / 可交易性</em></article>
          <article><span>策略与风险</span><strong>{freshness?.strategy_date ?? "—"}</strong><em>风险 {freshness?.risk_date ?? "—"}</em></article>
          <article className="freshness-verdict"><span>时效结论</span><strong>{freshnessState === "current" ? "当前" : freshnessState === "advancing" ? "推进中" : freshnessState === "lagging" ? "滞后观察" : freshnessState === "stale" ? "已过期" : "输入阻断"}</strong><em>{freshness?.strategy_current ? "可作为最新研究证据" : "禁止宣称当日策略"}</em></article>
        </div>

        <div className="strategy-status-grid">
        <article data-state={stReady ? "ready" : "blocked"}>
          <span>ST 状态门禁</span>
          <strong>
            {advancement
              ? `${advancement.st_status_ready_days}/${advancement.open_trade_day_count}`
              : "—"}
          </strong>
          <em>{stReady ? "完整" : "阻断"}</em>
        </article>
        <article data-state={limitReady ? "ready" : "blocked"}>
          <span>涨跌停门禁</span>
          <strong>
            {advancement
              ? `${advancement.price_limit_ready_days}/${advancement.open_trade_day_count}`
              : "—"}
          </strong>
          <em>{limitReady ? "完整" : "阻断"}</em>
        </article>
        <article data-state={semanticState(v13Governance)}>
          <span>V1.3 历史候选结论</span>
          <strong>{stateLabel(v13Governance)}</strong>
          <em>冻结保留 · 不代表当前系统不可用</em>
        </article>
        <article data-state={semanticState(risk?.governance_status)}>
          <span>V1.7 风险链路</span>
          <strong>{stateLabel(risk?.governance_status)}</strong>
          <em>缺口 {risk?.forward_lineage_gap_day_count ?? "—"} 日</em>
        </article>
        <article data-state={semanticState(stability?.governance_status)}>
          <span>V1.9 样本进度</span>
          <strong>
            {observedDays}/{minimumDays}
          </strong>
          <em>{stateLabel(stability?.governance_status)}</em>
        </article>
        <article
          data-state={
            stability?.hard_integrity_violation_count === 0 ? "ready" : "blocked"
          }
        >
          <span>硬完整性违规</span>
          <strong>{stability?.hard_integrity_violation_count ?? "—"}</strong>
          <em>必须为 0</em>
        </article>
        <article data-state={remainingDays === 0 ? "ready" : "watch"}>
          <span>自动模型替换观察</span>
          <strong>{remainingDays === 0 ? "已达到" : `还需 ${remainingDays} 日`}</strong>
          <em>
            {stability?.stability_gate_eligible
              ? "可进入自动模型替换人工评审"
              : automation?.enabled && automation.scheduler_running
                ? `不阻断人工实操 · 自动 ${automation.primary_time.slice(0, 5)}`
                : "不阻断人工实操 · 手动同步"}
          </em>
        </article>
        </div>
      </details>

      <div className="strategy-tablist workspace-local-nav" role="tablist" aria-label="策略研究工作区">
        {views.map((view) => (
          <button
            key={view.id}
            type="button"
            role="tab"
            aria-selected={activeView === view.id}
            aria-controls={`strategy-view-${view.id}`}
            className={activeView === view.id ? "active" : ""}
            onClick={() => onViewChange(view.id)}
          >
            <span>{view.eyebrow}</span>
            <strong>{view.label}</strong>
          </button>
        ))}
      </div>

      <details className="strategy-lineage-details">
        <summary>查看完整运行血缘</summary>
        <div>
          {lineageItems.map(([label, value]) => (
            <p key={label}>
              <span>{label}</span>
              <code>{value ?? "尚无运行"}</code>
            </p>
          ))}
        </div>
      </details>
    </section>
  );
}
