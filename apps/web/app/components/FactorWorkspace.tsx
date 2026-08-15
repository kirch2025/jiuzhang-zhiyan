"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "./AppShell";
import {
  FactorIcDistributionChart,
  FactorQuintileChart,
  FactorRollingIcChart,
} from "./FactorResearchCharts";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { ResearchDecisionBar } from "./ResearchDecisionBar";

const API_BASE = "/api/v1";

type FactorOverview = {
  active_factor_count: number;
  snapshot_count: number;
  valid_snapshot_count: number;
  warmup_snapshot_count: number;
  input_mismatch_count: number;
  observed_tradeable_count: number;
  earliest_trade_date: string | null;
  latest_trade_date: string | null;
  covered_trade_days: number;
  covered_securities: number;
  last_calculated_at: string | null;
  factor_version: string | null;
};

type FactorDefinition = {
  factor_code: string;
  factor_name: string;
  category: string;
  formula: string;
  lookback_trade_days: number;
  direction: string;
  version: string;
  status: string;
};

type FactorSnapshot = {
  ts_code: string;
  trade_date: string;
  signal_available_date: string | null;
  raw_close: string;
  hfq_close: string;
  qfq_close: string | null;
  return_1d: string | null;
  momentum_20: string | null;
  reversal_5: string | null;
  volatility_20: string | null;
  liquidity_20: string | null;
  size_log_mv: string | null;
  is_suspended: boolean;
  has_positive_volume: boolean;
  observed_tradeable: boolean;
  factor_version: string;
  quality_status: string;
};

type ResearchOverview = {
  preprocessing_version: string | null;
  processed_row_count: number;
  processed_trade_days: number;
  processed_securities: number;
  evaluation_row_count: number;
  earliest_trade_date: string | null;
  latest_trade_date: string | null;
  calculated_at: string | null;
  latest_run_status: string | null;
  latest_run_stage: string | null;
  latest_run_progress_percent: number | null;
  winsorization_method: string;
  missing_value_policy: string;
  standardization_method: string;
  size_neutralization_enabled: boolean;
  industry_neutralization_enabled: boolean;
  industry_neutralization_reason: string;
  label_definition: string;
};

type FundamentalFactorSummary = {
  factor_code: string;
  factor_name: string;
  observation_months: number;
  eligible_months: number;
  average_coverage: number | null;
  mean_rank_ic: number | null;
  rank_ic_stddev: number | null;
  positive_rank_ic_ratio: number | null;
  half_a: number | null;
  half_b: number | null;
  average_industry_coverage: number | null;
  mean_industry_neutral_rank_ic: number | null;
  industry_neutral_rank_ic_stddev: number | null;
  industry_positive_rank_ic_ratio: number | null;
  industry_half_a: number | null;
  industry_half_b: number | null;
  readiness_status: "not_ready" | "research_only" | "candidate";
  reasons: string[];
};

type FundamentalFactorResearch = {
  run_id: string | null;
  status: "unavailable" | "succeeded";
  requested_start: string | null;
  requested_end: string | null;
  research_version: string | null;
  completed_at: string | null;
  production_scoring_changed: boolean;
  summaries: FundamentalFactorSummary[];
};

type ShareholderFactorReadiness = {
  status: "not_ready" | "research_only";
  universe_count: number;
  number_security_count: number;
  float_holder_security_count: number;
  coverage_ratio: number;
  latest_number_announcement: string | null;
  latest_holder_announcement: string | null;
  production_scoring_enabled: boolean;
  production_weight: number;
  research_weight_ceiling: number;
  institution_classification_rule: string;
  factors: Array<{
    factor_code: string;
    factor_name: string;
    readiness_status: "not_ready" | "research_only";
    reason: string;
  }>;
  locked_capabilities: string[];
};

type EvaluationSummary = {
  factor_code: string;
  factor_name: string;
  direction: string;
  horizon_days: 5 | 10 | 20;
  evaluated_trade_days: number;
  earliest_trade_date: string;
  latest_trade_date: string;
  average_sample_count: number;
  mean_ic: number | null;
  icir: number | null;
  mean_rank_ic: number | null;
  rank_icir: number | null;
  positive_rank_ic_ratio: number;
  mean_q1_return: number | null;
  mean_q2_return: number | null;
  mean_q3_return: number | null;
  mean_q4_return: number | null;
  mean_q5_return: number | null;
  mean_long_short_return: number | null;
};

type EvaluationSeriesItem = {
  trade_date: string;
  evaluation_available_date: string;
  sample_count: number;
  ic: number | null;
  rank_ic: number | null;
  long_short_return: number | null;
  rolling_60_ic: number | null;
  rolling_60_rank_ic: number | null;
};

type FactorPeriodDiagnostic = {
  period: string;
  period_start: string;
  period_end: string;
  observation_count: number;
  mean_ic: number | null;
  mean_rank_ic: number | null;
  positive_rank_ic_ratio: number | null;
  mean_long_short_return: number | null;
};

type FactorDiagnostics = {
  factor_code: string;
  factor_name: string;
  prior_direction: "positive" | "negative" | "research";
  horizon_days: 5 | 10 | 20;
  as_of: string;
  calculation_version:
    | "factor-diagnostics-v1.0"
    | "pit-candidate-diagnostics-v1.0";
  diagnostic_mode: "daily_factor" | "pit_candidate";
  observation_unit: "trading_day" | "month_end";
  supported_horizons: Array<5 | 10 | 20>;
  factor_trade_date_start: string | null;
  factor_trade_date_end: string | null;
  evaluation_available_date_end: string | null;
  observation_count: number;
  quintiles: Array<{
    quantile: 1 | 2 | 3 | 4 | 5;
    mean_forward_return: number | null;
  }>;
  monotonicity_correlation: number | null;
  monotonicity_state: "increasing" | "decreasing" | "mixed" | "unavailable";
  yearly: FactorPeriodDiagnostic[];
  quarterly: FactorPeriodDiagnostic[];
  ic_distribution: Array<{
    label: string;
    lower_bound: number | null;
    upper_bound: number | null;
    observation_count: number;
    share: number;
  }>;
  candidate_evidence: {
    research_frequency: "monthly";
    lifecycle_status: string;
    candidate_version: string;
    preprocessing_version: string;
    backtest_version: string | null;
    standardized_snapshot_count: number;
    observation_periods: number;
    gross_compound_return: string | number | null;
    net_compound_return: string | number | null;
    maximum_drawdown: string | number | null;
    average_turnover: string | number | null;
    total_transaction_cost_cny: string | number | null;
    positive_net_period_ratio: string | number | null;
    point_in_time_violation_count: number;
    lineage_gap_count: number;
    evidence_status: "not_ready" | "evidence_ready";
    reasons: string[];
    production_weight: string | number;
    production_ranking_enabled: boolean;
    automatic_execution_allowed: boolean;
  } | null;
  evidence_boundary: string;
};

function valueText(value: number | undefined): string {
  return value === undefined ? "—" : value.toLocaleString("zh-CN");
}

function decimalText(value: string | null, digits = 4): string {
  if (value === null) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : "—";
}

function metricText(value: number | null, digits = 4): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(digits)}`;
}

function percentText(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return "—";
  const percent = value * 100;
  return `${percent >= 0 ? "+" : ""}${percent.toFixed(digits)}%`;
}

function ratioText(value: number | null, digits = 1): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

function evidencePercentText(
  value: string | number | null | undefined,
  digits = 2,
): string {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? percentText(parsed, digits) : "—";
}

function evidenceMoneyText(
  value: string | number | null | undefined,
): string {
  if (value === null || value === undefined) return "—";
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? `${parsed.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}元`
    : "—";
}

function isPitCandidateDefinition(
  definition: FactorDefinition | undefined,
): boolean {
  return Boolean(
    definition
    && definition.status === "draft"
    && definition.factor_code.endsWith("_pit")
    && definition.version.includes("candidate"),
  );
}

function fundamentalReasonText(reason: string): string {
  return {
    "data:observation_months_below_24": "观察月份不足24个月",
    "data:eligible_months_below_18": "有效月份不足18个月",
    "data:average_coverage_below_70pct": "平均覆盖率低于70%",
    "data:industry_coverage_below_85pct": "历史行业匹配覆盖率低于85%",
    "stability:mean_rank_ic_below_0_01": "平均RankIC绝对值低于0.01",
    "stability:train_halves_not_same_sign": "前后半期RankIC方向不稳定",
    "stability:industry_neutral_rank_ic_below_0_01": "行业内RankIC绝对值低于0.01",
    "stability:industry_neutral_halves_not_same_sign": "行业内RankIC前后半期方向不稳定",
  }[reason] ?? reason;
}

export function FactorWorkspace() {
  const [overview, setOverview] = useState<FactorOverview>();
  const [definitions, setDefinitions] = useState<FactorDefinition[]>([]);
  const [snapshots, setSnapshots] = useState<FactorSnapshot[]>([]);
  const [tsCode, setTsCode] = useState("000001.SZ");
  const [message, setMessage] = useState("正在读取因子权威层");
  const [research, setResearch] = useState<ResearchOverview>();
  const [fundamentalResearch, setFundamentalResearch] =
    useState<FundamentalFactorResearch>();
  const [shareholderResearch, setShareholderResearch] =
    useState<ShareholderFactorReadiness>();
  const [evaluations, setEvaluations] = useState<EvaluationSummary[]>([]);
  const [evaluationSeries, setEvaluationSeries] = useState<EvaluationSeriesItem[]>([]);
  const [diagnostics, setDiagnostics] = useState<FactorDiagnostics>();
  const [selectedFactor, setSelectedFactor] = useState("momentum_20");
  const [selectedHorizon, setSelectedHorizon] = useState<5 | 10 | 20>(20);
  const [periodMode, setPeriodMode] = useState<"year" | "quarter">("year");
  const [activeView, setActiveView] = useState<
    "laboratory" | "universe" | "method" | "evidence"
  >("laboratory");
  const [researchMessage, setResearchMessage] = useState("正在读取横截面研究结果");
  const [busy, setBusy] = useState(false);
  const diagnosticsRequestSerial = useRef(0);
  const evaluationRequestSerial = useRef(0);

  const loadOverview = useCallback(async () => {
    const [overviewResponse, definitionsResponse] = await Promise.all([
      fetch(`${API_BASE}/factors/overview`),
      fetch(`${API_BASE}/factors/definitions`),
    ]);
    if (!overviewResponse.ok || !definitionsResponse.ok) {
      throw new Error("factor overview unavailable");
    }
    setOverview((await overviewResponse.json()) as FactorOverview);
    setDefinitions((await definitionsResponse.json()) as FactorDefinition[]);
    setMessage("因子定义与覆盖状态已从 PostgreSQL 更新");
  }, []);

  const loadSecurity = useCallback(async (code: string) => {
    const normalized = code.trim().toUpperCase();
    if (!normalized) return;
    const response = await fetch(
      `${API_BASE}/factors/securities/${encodeURIComponent(normalized)}?limit=100`,
    );
    if (!response.ok) throw new Error("factor series unavailable");
    const payload = (await response.json()) as { items: FactorSnapshot[] };
    setSnapshots(payload.items);
  }, []);

  const loadEvaluationSeries = useCallback(
    async (factorCode: string, horizon: 5 | 10 | 20) => {
      const requestSerial = ++evaluationRequestSerial.current;
      const response = await fetch(
        `${API_BASE}/factors/research/evaluations/${encodeURIComponent(
          factorCode,
        )}?horizon_days=${horizon}&limit=5000`,
      );
      if (!response.ok) throw new Error("factor evaluation series unavailable");
      const payload = (await response.json()) as { items: EvaluationSeriesItem[] };
      if (requestSerial === evaluationRequestSerial.current) {
        setEvaluationSeries(payload.items);
      }
    },
    [],
  );

  const loadDiagnostics = useCallback(
    async (factorCode: string, horizon: 5 | 10 | 20) => {
      const requestSerial = ++diagnosticsRequestSerial.current;
      const response = await fetch(
        `${API_BASE}/factors/research/diagnostics/${encodeURIComponent(
          factorCode,
        )}?horizon_days=${horizon}`,
      );
      if (!response.ok) throw new Error("factor diagnostics unavailable");
      const payload = (await response.json()) as FactorDiagnostics;
      if (requestSerial === diagnosticsRequestSerial.current) {
        setDiagnostics(payload);
      }
    },
    [],
  );

  const loadResearch = useCallback(async () => {
    const [
      overviewResponse,
      evaluationsResponse,
      fundamentalResponse,
      shareholderResponse,
    ] = await Promise.all([
      fetch(`${API_BASE}/factors/research/overview`),
      fetch(`${API_BASE}/factors/research/evaluations`),
      fetch(`${API_BASE}/factors/research/fundamentals`),
      fetch(`${API_BASE}/factors/research/shareholders`),
    ]);
    if (
      !overviewResponse.ok
      || !evaluationsResponse.ok
      || !fundamentalResponse.ok
      || !shareholderResponse.ok
    ) {
      throw new Error("factor research unavailable");
    }
    const researchOverview = (await overviewResponse.json()) as ResearchOverview;
    setResearch(researchOverview);
    setEvaluations((await evaluationsResponse.json()) as EvaluationSummary[]);
    setFundamentalResearch(
      (await fundamentalResponse.json()) as FundamentalFactorResearch,
    );
    setShareholderResearch(
      (await shareholderResponse.json()) as ShareholderFactorReadiness,
    );
    if (researchOverview.latest_run_status === "running") {
      setResearchMessage(
        `全量研究计算进行中：${researchOverview.latest_run_stage ?? "prepared"} · ${
          researchOverview.latest_run_progress_percent ?? 0
        }%`,
      );
    } else {
      setResearchMessage("预处理、标签与有效性检验已从 PostgreSQL 更新");
    }
  }, []);

  useEffect(() => {
    // State changes occur only after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void Promise.all([loadOverview(), loadSecurity("000001.SZ")]).catch(() => {
      setMessage("因子数据接口暂不可用");
    });
    void loadResearch().catch(() => {
      setResearchMessage("横截面研究结果尚未完成或接口暂不可用");
    });
    void Promise.all([
      loadEvaluationSeries("momentum_20", 20),
      loadDiagnostics("momentum_20", 20),
    ]).catch(() => {
      setResearchMessage("横截面研究结果尚未完成或接口暂不可用");
    });
  }, [loadDiagnostics, loadEvaluationSeries, loadOverview, loadResearch, loadSecurity]);

  async function querySecurity(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await loadSecurity(tsCode);
      setMessage(`已读取 ${tsCode.trim().toUpperCase()} 的最近因子快照`);
    } catch {
      setMessage("无法读取该证券的因子快照");
    } finally {
      setBusy(false);
    }
  }

  const filteredEvaluations = evaluations.filter(
    (item) => item.horizon_days === selectedHorizon,
  );

  async function changeEvaluationSelection(
    factorCode: string,
    horizon: 5 | 10 | 20,
  ) {
    const definition = definitions.find((item) => item.factor_code === factorCode);
    const effectiveHorizon = isPitCandidateDefinition(definition) ? 20 : horizon;
    setSelectedFactor(factorCode);
    setSelectedHorizon(effectiveHorizon);
    try {
      if (isPitCandidateDefinition(definition)) {
        evaluationRequestSerial.current += 1;
        setEvaluationSeries([]);
        await loadDiagnostics(factorCode, effectiveHorizon);
      } else {
        await Promise.all([
          loadEvaluationSeries(factorCode, effectiveHorizon),
          loadDiagnostics(factorCode, effectiveHorizon),
        ]);
      }
    } catch {
      setResearchMessage("无法读取所选因子的稳定性序列");
    }
  }

  const periodItems = periodMode === "year" ? diagnostics?.yearly : diagnostics?.quarterly;
  const periodScale = Math.max(
    0.0001,
    ...(periodItems ?? []).map((item) => Math.abs(item.mean_long_short_return ?? 0)),
  );
  const monotonicityLabel = {
    increasing: "递增",
    decreasing: "递减",
    mixed: "非单调",
    unavailable: "证据不足",
  }[diagnostics?.monotonicity_state ?? "unavailable"];
  const selectedEvaluation = evaluations.find(
    (item) =>
      item.factor_code === selectedFactor && item.horizon_days === selectedHorizon,
  );
  const selectedDefinition = definitions.find(
    (item) => item.factor_code === selectedFactor,
  );
  const selectedIsPitCandidate = isPitCandidateDefinition(selectedDefinition);
  const diagnosticsMatchesSelection = Boolean(
    diagnostics
    && diagnostics.factor_code === selectedFactor
    && diagnostics.horizon_days === selectedHorizon,
  );
  const candidateEvidence = diagnosticsMatchesSelection
    ? diagnostics?.candidate_evidence
    : undefined;
  const candidateEvidenceLoading = selectedIsPitCandidate && !diagnosticsMatchesSelection;
  const latestEvaluation = evaluationSeries[0];
  const empiricalDirection =
    selectedEvaluation?.mean_rank_ic === null || selectedEvaluation?.mean_rank_ic === undefined
      ? "证据不足"
      : selectedEvaluation.mean_rank_ic > 0
        ? "样本正向"
        : selectedEvaluation.mean_rank_ic < 0
          ? "样本负向"
          : "样本中性";

  return (
    <AppShell active="因子研究">
      <main className="content governance-workspace factor-workspace market-research-terminal institutional-workspace">
        <ResearchPageHeader
          showModelEvidence
          code="FACTOR RESEARCH LAB · EVIDENCE V2"
          title="因子研究"
          description="从因子定义走向分层、周期、稳定性与分布诊断的统一研究实验室"
          status={message}
          detail={
            <>
              截止 {research?.latest_trade_date ?? "—"}
              {" · "}{research?.preprocessing_version ?? "等待计算"}
              {" · "}{valueText(research?.evaluation_row_count)}条日度评估
            </>
          }
        />

        <ResearchDecisionBar
          ariaLabel="因子研究决策摘要"
          code="FACTOR DECISION PATH"
          title="从统计证据到可复核因子"
          description="先确认历史时点、覆盖率和方向稳定性，再决定是否进入组合研究；单因子结果不直接生成买卖结论。"
          steps={["定义与预处理", "分层与稳定性", "横向比较", "组合与回测"]}
          items={[
            {
              label: "当前研究因子",
              value: selectedDefinition?.factor_name ?? selectedFactor,
              detail: `${selectedHorizon}日未来收益标签`,
              tone: "accent",
            },
            {
              label: "权威研究截止",
              value: research?.latest_trade_date ?? "—",
              detail: research?.preprocessing_version ?? "等待预处理",
              tone: research?.latest_trade_date ? "ready" : "blocked",
            },
            {
              label: "样本覆盖",
              value: `${valueText(research?.processed_securities)}只`,
              detail: `${valueText(research?.processed_trade_days)}个交易日`,
              tone: research?.processed_row_count ? "ready" : "watch",
            },
            {
              label: "RankIC方向",
              value: empiricalDirection,
              detail: `均值 ${percentText(selectedEvaluation?.mean_rank_ic ?? null)}`,
              tone: selectedEvaluation?.mean_rank_ic === null || selectedEvaluation?.mean_rank_ic === undefined ? "watch" : "accent",
            },
            {
              label: "执行边界",
              value: "研究证据",
              detail: "不自动入池、不自动交易",
              tone: "manual",
            },
          ]}
        />

        <nav className="factor-local-nav workspace-local-nav" aria-label="因子研究工作区">
          {[
            ["laboratory", "研究诊断", "单因子深度证据"],
            ["universe", "因子全景", "横向有效性比较"],
            ["method", "方法治理", "口径、版本与定义"],
            ["evidence", "证据追溯", "日度记录与证券快照"],
          ].map(([view, label, description], index) => (
            <button
              type="button"
              key={view}
              className={activeView === view ? "active" : ""}
              onClick={() =>
                setActiveView(
                  view as "laboratory" | "universe" | "method" | "evidence",
                )
              }
            >
              <span>0{index + 1}</span>
              <strong>{label}</strong>
              <em>{description}</em>
            </button>
          ))}
        </nav>

        {activeView === "universe" && <>
          <section className="factor-universe-summary" aria-label="因子资产覆盖摘要">
            {[
              ["有效因子", overview?.active_factor_count],
              ["基础快照", overview?.snapshot_count],
              ["预处理样本", research?.processed_row_count],
              ["研究交易日", research?.processed_trade_days],
              ["研究证券", research?.processed_securities],
              ["日度评估", research?.evaluation_row_count],
            ].map(([label, value]) => (
              <article key={label as string}>
                <span>{label}</span>
                <strong>{valueText(value as number | undefined)}</strong>
              </article>
            ))}
          </section>
          <div className="data-boundary-notice factor-universe-boundary" role="status">
            <strong>横向比较边界</strong>
            <span>
              {researchMessage}。所有因子使用同一历史时点与标签口径；点击表中因子可下钻研究诊断。IC、RankIC与分组收益不是回测或未来收益承诺。
            </span>
          </div>
        </>}

        {activeView === "laboratory" && <section className="factor-lab-toolbar" aria-label="单因子实验室控制栏">
          <div className="factor-selector">
            <span>研究因子</span>
            <div>
              {definitions.map((factor) => (
                <button
                  type="button"
                  key={factor.factor_code}
                  className={selectedFactor === factor.factor_code ? "active" : ""}
                  onClick={() =>
                    void changeEvaluationSelection(
                      factor.factor_code,
                      isPitCandidateDefinition(factor) ? 20 : selectedHorizon,
                    )
                  }
                >
                  {factor.factor_name}
                </button>
              ))}
            </div>
          </div>
          <div className="factor-horizon-switch" aria-label="标签周期">
            <span>未来收益标签</span>
            {[5, 10, 20].map((horizon) => (
              <button
                type="button"
                key={horizon}
                className={selectedHorizon === horizon ? "active" : ""}
                disabled={selectedIsPitCandidate && horizon !== 20}
                title={
                  selectedIsPitCandidate && horizon !== 20
                    ? "PIT候选当前仅完成20日月末横截面研究"
                    : undefined
                }
                onClick={() =>
                  void changeEvaluationSelection(
                    selectedFactor,
                    horizon as 5 | 10 | 20,
                  )
                }
              >
                {horizon}日
              </button>
            ))}
          </div>
        </section>}

        {activeView === "universe" && <section className="terminal-panel governance-batches" aria-label="基本面候选因子研究">
          <div className="module-panel-header">
            <div>
              <span>FUNDAMENTAL CANDIDATES · RESEARCH ONLY</span>
              <h2>基本面候选因子就绪审计</h2>
            </div>
            <div className="panel-meta">
              {fundamentalResearch?.requested_start ?? "—"} 至 {fundamentalResearch?.requested_end ?? "—"}
              {" · "}未进入选股评分
            </div>
          </div>
          <div className="data-boundary-notice" role="status">
            <strong>隔离研究层</strong>
            <span>
              月末截面仅使用当日已公开的最新报表，并按申万2021历史成员区间计算行业内RankIC；行业缺失或区间重叠不回填。候选状态不等于生产放行，当前智能选股因子、权重和排名未改变。
            </span>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead>
                <tr>
                  <th>候选因子</th>
                  <th>观察/月</th>
                  <th>平均覆盖率</th>
                  <th>行业匹配</th>
                  <th>原始RankIC</th>
                  <th>行业内RankIC</th>
                  <th>行业内&gt;0</th>
                  <th>行业内前/后半期</th>
                  <th>结论</th>
                  <th>未通过原因</th>
                </tr>
              </thead>
              <tbody>
                {(fundamentalResearch?.summaries ?? []).map((item) => (
                  <tr key={item.factor_code}>
                    <td>{item.factor_name}</td>
                    <td>{item.eligible_months}/{item.observation_months}</td>
                    <td>{ratioText(item.average_coverage, 1)}</td>
                    <td>{ratioText(item.average_industry_coverage, 1)}</td>
                    <td>{metricText(item.mean_rank_ic)}</td>
                    <td>{metricText(item.mean_industry_neutral_rank_ic)}</td>
                    <td>{ratioText(item.industry_positive_rank_ic_ratio, 1)}</td>
                    <td>{metricText(item.industry_half_a)} / {metricText(item.industry_half_b)}</td>
                    <td>{{
                      not_ready: "数据未就绪",
                      research_only: "继续观察",
                      candidate: "研究候选",
                    }[item.readiness_status]}</td>
                    <td>{item.reasons.map(fundamentalReasonText).join("；") || "门禁通过，仍需独立样本外复核"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {(fundamentalResearch?.summaries.length ?? 0) === 0 && (
              <p className="table-empty">尚无基本面候选因子的真实时点研究结果</p>
            )}
          </div>
        </section>}

        {activeView === "universe" && <section className="terminal-panel governance-batches" aria-label="股东结构候选因子研究">
          <div className="module-panel-header">
            <div>
              <span>SHAREHOLDER STRUCTURE · RESEARCH GATE</span>
              <h2>股权结构与筹码候选因子</h2>
            </div>
            <div className="panel-meta">
              覆盖 {ratioText(shareholderResearch?.coverage_ratio ?? null, 1)}
              {" · "}生产权重 {ratioText(shareholderResearch?.production_weight ?? null, 0)}
              {" · "}研究上限 {ratioText(shareholderResearch?.research_weight_ceiling ?? null, 0)}
            </div>
          </div>
          <div className="data-boundary-notice" role="status">
            <strong>{shareholderResearch?.status === "research_only" ? "隔离研究中" : "数据尚未就绪"}</strong>
            <span>
              机构身份只按版本化名称规则识别；第一大股东不等于控股股东。完成全市场覆盖、IC、分层收益和样本外稳定性验证前，不进入智能选股生产评分。
            </span>
          </div>
          <div className="real-table-wrap">
            <table className="real-data-table">
              <thead><tr><th>候选因子</th><th>股东户数覆盖</th><th>流通股东覆盖</th><th>最新户数公告</th><th>最新持股公告</th><th>状态</th><th>边界</th></tr></thead>
              <tbody>
                {(shareholderResearch?.factors ?? []).map((item) => (
                  <tr key={item.factor_code}>
                    <td>{item.factor_name}</td>
                    <td>{shareholderResearch?.number_security_count ?? 0}/{shareholderResearch?.universe_count ?? 0}</td>
                    <td>{shareholderResearch?.float_holder_security_count ?? 0}/{shareholderResearch?.universe_count ?? 0}</td>
                    <td>{shareholderResearch?.latest_number_announcement ?? "—"}</td>
                    <td>{shareholderResearch?.latest_holder_announcement ?? "—"}</td>
                    <td>{item.readiness_status === "research_only" ? "继续研究" : "未就绪"}</td>
                    <td>{item.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>}

        {activeView === "laboratory" && <section className="factor-date-ledger" aria-label="因子证据日期账本">
          <article>
            <span>{selectedIsPitCandidate ? "PIT候选起始截面" : "基础因子数据截止"}</span>
            <strong>
              {selectedIsPitCandidate
                ? diagnostics?.factor_trade_date_start ?? "—"
                : research?.latest_trade_date ?? "—"}
            </strong>
            <em>{selectedIsPitCandidate ? "月末历史时点" : "预处理输入"}</em>
          </article>
          <article>
            <span>{selectedIsPitCandidate ? "PIT候选截面截止" : "标签对应因子日截止"}</span>
            <strong>{diagnostics?.factor_trade_date_end ?? "—"}</strong>
            <em>{selectedIsPitCandidate ? "标准化月末截面" : `${selectedHorizon}日标签自然滞后`}</em>
          </article>
          <article>
            <span>标签可评估截止</span>
            <strong>{diagnostics?.evaluation_available_date_end ?? "—"}</strong>
            <em>已通过历史时点门禁</em>
          </article>
          <article>
            <span>{selectedIsPitCandidate ? "有效月末观察" : "有效日度观察"}</span>
            <strong>{valueText(diagnostics?.observation_count)}</strong>
            <em>{diagnostics?.calculation_version ?? "等待诊断"}</em>
          </article>
        </section>}

        {activeView === "laboratory" && selectedIsPitCandidate && <section className="factor-decision-strip factor-candidate-decision" aria-label="PIT候选研究摘要">
          <article>
            <span>当前研究对象</span>
            <strong>{diagnostics?.factor_name ?? selectedFactor}</strong>
            <em>月末横截面 · 20日收益标签</em>
          </article>
          <article>
            <span>候选证据状态</span>
            <strong>
              {candidateEvidenceLoading
                ? "正在读取研究证据"
                : candidateEvidence?.evidence_status === "evidence_ready"
                ? "研究证据已就绪"
                : "研究证据未就绪"}
            </strong>
            <em>
              {candidateEvidenceLoading
                ? "正在对齐当前因子与20日月末证据"
                : candidateEvidence?.lifecycle_status ?? "等待候选计算"}
            </em>
          </article>
          <article>
            <span>成本前复合收益</span>
            <strong>{evidencePercentText(candidateEvidence?.gross_compound_return)}</strong>
            <em>Top50等权研究代理</em>
          </article>
          <article>
            <span>成本后复合收益</span>
            <strong>{evidencePercentText(candidateEvidence?.net_compound_return)}</strong>
            <em>含30bp往返成本代理</em>
          </article>
          <article>
            <span>历史最大回撤</span>
            <strong>{evidencePercentText(candidateEvidence?.maximum_drawdown)}</strong>
            <em>不代表未来风险上限</em>
          </article>
        </section>}

        {activeView === "laboratory" && !selectedIsPitCandidate && <section className="factor-decision-strip" aria-label="所选因子研究摘要">
          <article>
            <span>当前研究对象</span>
            <strong>{diagnostics?.factor_name ?? selectedFactor}</strong>
            <em>{selectedHorizon}日未来收益标签</em>
          </article>
          <article>
            <span>定义先验 / 实证</span>
            <strong>{diagnostics?.prior_direction ?? "—"} / {empiricalDirection}</strong>
            <em>两者独立记录，不追溯改写</em>
          </article>
          <article>
            <span>全样本RankIC</span>
            <strong>{metricText(selectedEvaluation?.mean_rank_ic ?? null)}</strong>
            <em>正值占比 {percentText(selectedEvaluation?.positive_rank_ic_ratio ?? null, 1)}</em>
          </article>
          <article>
            <span>Q5-Q1诊断</span>
            <strong>{percentText(selectedEvaluation?.mean_long_short_return ?? null)}</strong>
            <em>毛收益标签，非组合净值</em>
          </article>
          <article>
            <span>最新60日RankIC</span>
            <strong>{metricText(latestEvaluation?.rolling_60_rank_ic ?? null)}</strong>
            <em>因子日 {latestEvaluation?.trade_date ?? "—"}</em>
          </article>
        </section>}

        {activeView === "laboratory" && selectedIsPitCandidate && <section className="factor-candidate-grid" aria-label="PIT候选独立成本回测证据">
          <article className="terminal-panel factor-candidate-panel factor-candidate-panel-primary">
            <div className="module-panel-header">
              <div>
                <span>PIT CANDIDATE · MONTH-END EVIDENCE</span>
                <h2>月末候选与成本回测</h2>
              </div>
              <strong className={candidateEvidence?.evidence_status === "evidence_ready" ? "is-ready" : "is-watch"}>
                {candidateEvidence?.evidence_status === "evidence_ready" ? "证据已就绪" : "等待证据"}
              </strong>
            </div>
            <div className="factor-candidate-metrics">
              <div><span>标准化快照</span><strong>{valueText(candidateEvidence?.standardized_snapshot_count)}</strong><em>MAD · Z-Score · SW2021</em></div>
              <div><span>有效月末期数</span><strong>{valueText(candidateEvidence?.observation_periods)}</strong><em>仅20日标签</em></div>
              <div><span>成本前复合收益</span><strong>{evidencePercentText(candidateEvidence?.gross_compound_return)}</strong><em>研究代理</em></div>
              <div><span>成本后复合收益</span><strong>{evidencePercentText(candidateEvidence?.net_compound_return)}</strong><em>扣除交易成本</em></div>
              <div><span>平均单边换手</span><strong>{evidencePercentText(candidateEvidence?.average_turnover)}</strong><em>月末Top50</em></div>
              <div><span>正收益期占比</span><strong>{evidencePercentText(candidateEvidence?.positive_net_period_ratio, 1)}</strong><em>不等同胜率承诺</em></div>
            </div>
          </article>

          <article className="terminal-panel factor-candidate-panel">
            <div className="module-panel-header">
              <div>
                <span>LINEAGE &amp; COST CONTROL</span>
                <h2>时点、血缘与成本核验</h2>
              </div>
            </div>
            <div className="factor-candidate-audit">
              <div><span>PIT违规</span><strong>{candidateEvidence?.point_in_time_violation_count ?? 0}</strong><em>必须为0</em></div>
              <div><span>血缘缺口</span><strong>{candidateEvidence?.lineage_gap_count ?? 0}</strong><em>必须为0</em></div>
              <div><span>累计成本代理</span><strong>{evidenceMoneyText(candidateEvidence?.total_transaction_cost_cny)}</strong><em>100万元参考名义本金</em></div>
              <div><span>历史最大回撤</span><strong>{evidencePercentText(candidateEvidence?.maximum_drawdown)}</strong><em>历史研究结果</em></div>
            </div>
          </article>

          <article className="terminal-panel factor-candidate-panel">
            <div className="module-panel-header">
              <div>
                <span>RESEARCH BOUNDARY</span>
                <h2>版本与执行隔离</h2>
              </div>
            </div>
            <dl className="factor-candidate-versions">
              <div><dt>候选版本</dt><dd>{candidateEvidence?.candidate_version || "—"}</dd></div>
              <div><dt>预处理版本</dt><dd>{candidateEvidence?.preprocessing_version || "—"}</dd></div>
              <div><dt>回测版本</dt><dd>{candidateEvidence?.backtest_version || "—"}</dd></div>
              <div><dt>生产权重</dt><dd>{evidencePercentText(candidateEvidence?.production_weight)}</dd></div>
              <div><dt>生产排序</dt><dd>{candidateEvidence?.production_ranking_enabled ? "已启用" : "未启用"}</dd></div>
              <div><dt>自动交易</dt><dd>{candidateEvidence?.automatic_execution_allowed ? "已允许" : "永久关闭"}</dd></div>
            </dl>
          </article>
        </section>}

        {activeView === "laboratory" && !selectedIsPitCandidate && <section className="factor-lab-grid">
          <article className="terminal-panel factor-lab-panel">
            <div className="module-panel-header">
              <div>
                <span>QUINTILE MONOTONICITY</span>
                <h2>五分组单调性</h2>
              </div>
              <div className={`factor-monotonicity ${diagnostics?.monotonicity_state ?? "unavailable"}`}>
                <span>{monotonicityLabel}</span>
                <strong>{metricText(diagnostics?.monotonicity_correlation ?? null, 3)}</strong>
              </div>
            </div>
            <FactorQuintileChart items={diagnostics?.quintiles ?? []} />
            <p className="factor-panel-caption">
              Q1至Q5为因子暴露从低到高；柱值是各交易日未来收益的算术均值，不是累计净值。
            </p>
          </article>

          <article className="terminal-panel factor-lab-panel">
            <div className="module-panel-header">
              <div>
                <span>REGIME CONSISTENCY</span>
                <h2>年度 / 季度收益诊断</h2>
              </div>
              <div className="factor-period-switch">
                <button
                  type="button"
                  className={periodMode === "year" ? "active" : ""}
                  onClick={() => setPeriodMode("year")}
                >
                  年度
                </button>
                <button
                  type="button"
                  className={periodMode === "quarter" ? "active" : ""}
                  onClick={() => setPeriodMode("quarter")}
                >
                  季度
                </button>
              </div>
            </div>
            <div className="factor-period-grid">
              {(periodItems ?? []).map((item) => {
                const value = item.mean_long_short_return;
                const intensity = Math.min(Math.abs(value ?? 0) / periodScale, 1);
                const color =
                  value === null
                    ? "rgba(73, 91, 111, .28)"
                    : value >= 0
                      ? `rgba(225, 78, 91, ${0.16 + intensity * 0.62})`
                      : `rgba(29, 169, 123, ${0.16 + intensity * 0.62})`;
                return (
                  <article
                    key={item.period}
                    style={{ backgroundColor: color }}
                    title={`${item.period_start} 至 ${item.period_end}；RankIC ${metricText(item.mean_rank_ic)}`}
                  >
                    <span>{item.period}</span>
                    <strong>{percentText(value)}</strong>
                    <em>{item.observation_count}个观察日</em>
                  </article>
                );
              })}
            </div>
            <p className="factor-panel-caption">
              颜色映射期间Q5-Q1平均未来收益；红为正、绿为负，用于识别周期一致性而非交易盈亏。
            </p>
          </article>

          <article className="terminal-panel factor-lab-panel factor-lab-panel-wide">
            <div className="module-panel-header">
              <div>
                <span>ROLLING RANK IC · 20 / 60 OBSERVATIONS</span>
                <h2>滚动RankIC与20日均线</h2>
              </div>
              <div className="factor-chart-legend">
                <span className="daily">日度</span>
                <span className="ma20">20日均线</span>
                <span className="ma60">60日滚动</span>
              </div>
            </div>
            <FactorRollingIcChart items={evaluationSeries} />
          </article>

          <article className="terminal-panel factor-lab-panel">
            <div className="module-panel-header">
              <div>
                <span>RANK IC DISTRIBUTION</span>
                <h2>IC分布与胜率形态</h2>
              </div>
            </div>
            <FactorIcDistributionChart items={diagnostics?.ic_distribution ?? []} />
            <p className="factor-panel-caption">
              分布越集中且偏离零轴越稳定；均值为正但分布过宽，仍意味着短期不确定性较高。
            </p>
          </article>
        </section>}

        {activeView === "laboratory" && <div className="data-boundary-notice factor-evidence-boundary" role="status">
          <strong>诊断证据边界</strong>
          <span>
            {diagnostics?.evidence_boundary ??
              "只展示已通过结果可用日门禁的历史诊断；重叠标签不得复合为组合净值。"}
            定义先验方向为 {diagnostics?.prior_direction ?? "—"}，与样本实证方向分开记录。
          </span>
        </div>}

        <section className="governance-grid">
          {activeView === "method" && <article className="terminal-panel governance-batches factor-method-panel">
            <div className="module-panel-header">
              <div>
                <span>PREPROCESSING GOVERNANCE</span>
                <h2>横截面处理与标签口径</h2>
              </div>
              <div className="panel-meta">
                {research?.preprocessing_version ?? "等待全量研究计算"}
              </div>
            </div>
            <div className="settings-summary-grid">
              <div>
                <span>去极值</span>
                <strong>中位数 ± 3倍缩放MAD</strong>
              </div>
              <div>
                <span>缺失策略</span>
                <strong>完整样本，不插补</strong>
              </div>
              <div>
                <span>标准化</span>
                <strong>逐交易日横截面Z分数</strong>
              </div>
              <div>
                <span>风险暴露</span>
                <strong>市值中性化已启用</strong>
              </div>
              <div>
                <span>行业中性化</span>
                <strong>生产未启用：隔离研究已具备历史行业</strong>
              </div>
              <div>
                <span>收益标签</span>
                <strong>次日开盘至5/10/20日收盘</strong>
              </div>
            </div>
            <p className="table-empty">
              {research?.industry_neutralization_reason ??
                "SW2021历史成员已用于隔离基本面复核；生产基础因子行业中性化仍待独立验收。"}
            </p>
          </article>}

          {activeView === "universe" && <article className="terminal-panel governance-batches factor-universe-panel">
            <div className="module-panel-header">
              <div>
                <span>IC · RANK IC · QUINTILE</span>
                <h2>因子有效性总览</h2>
              </div>
              <label className="compact-select">
                <span>预测周期</span>
                <select
                  value={selectedHorizon}
                  onChange={(event) =>
                    void changeEvaluationSelection(
                      selectedFactor,
                      Number(event.target.value) as 5 | 10 | 20,
                    )
                  }
                >
                  <option value={5}>5日</option>
                  <option value={10}>10日</option>
                  <option value={20}>20日</option>
                </select>
              </label>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>因子</th>
                    <th>预期方向</th>
                    <th>样本日</th>
                    <th>平均样本</th>
                    <th>IC</th>
                    <th>ICIR</th>
                    <th>RankIC</th>
                    <th>RankICIR</th>
                    <th>RankIC&gt;0</th>
                    <th>Q1</th>
                    <th>Q5</th>
                    <th>Q5-Q1</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredEvaluations.map((item) => (
                    <tr
                      key={`${item.factor_code}-${item.horizon_days}`}
                      className={
                        selectedFactor === item.factor_code ? "selected-row" : ""
                      }
                      onClick={() =>
                        {
                          setActiveView("laboratory");
                          void changeEvaluationSelection(
                            item.factor_code,
                            item.horizon_days,
                          );
                        }
                      }
                    >
                      <td>{item.factor_name}</td>
                      <td>{item.direction}</td>
                      <td>{valueText(item.evaluated_trade_days)}</td>
                      <td>{Math.round(item.average_sample_count).toLocaleString("zh-CN")}</td>
                      <td>{metricText(item.mean_ic)}</td>
                      <td>{metricText(item.icir)}</td>
                      <td>{metricText(item.mean_rank_ic)}</td>
                      <td>{metricText(item.rank_icir)}</td>
                      <td>{percentText(item.positive_rank_ic_ratio, 1)}</td>
                      <td>{percentText(item.mean_q1_return)}</td>
                      <td>{percentText(item.mean_q5_return)}</td>
                      <td>{percentText(item.mean_long_short_return)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {filteredEvaluations.length === 0 && (
                <p className="table-empty">尚无满足时点门禁的真实评估结果</p>
              )}
            </div>
          </article>}

          {activeView === "evidence" && <article className="terminal-panel governance-batches factor-evidence-panel">
            <div className="module-panel-header">
              <div>
                <span>ROLLING STABILITY · 60 OBSERVATIONS</span>
                <h2>滚动稳定性</h2>
              </div>
              <div className="factor-evidence-controls">
                <label>
                  <span>因子</span>
                  <select
                    value={selectedFactor}
                    onChange={(event) =>
                      void changeEvaluationSelection(
                        event.target.value,
                        selectedHorizon,
                      )
                    }
                  >
                    {definitions.map((factor) => (
                      <option key={factor.factor_code} value={factor.factor_code}>
                        {factor.factor_name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>周期</span>
                  <select
                    value={selectedHorizon}
                    onChange={(event) =>
                      void changeEvaluationSelection(
                        selectedFactor,
                        Number(event.target.value) as 5 | 10 | 20,
                      )
                    }
                  >
                    <option value={5}>5日</option>
                    <option value={10}>10日</option>
                    <option value={20}>20日</option>
                  </select>
                </label>
              </div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>因子日</th>
                    <th>结果可用日</th>
                    <th>样本</th>
                    <th>IC</th>
                    <th>RankIC</th>
                    <th>60日IC</th>
                    <th>60日RankIC</th>
                    <th>Q5-Q1</th>
                  </tr>
                </thead>
                <tbody>
                  {evaluationSeries.slice(0, 20).map((item) => (
                    <tr key={item.trade_date}>
                      <td>{item.trade_date}</td>
                      <td>{item.evaluation_available_date}</td>
                      <td>{valueText(item.sample_count)}</td>
                      <td>{metricText(item.ic)}</td>
                      <td>{metricText(item.rank_ic)}</td>
                      <td>{metricText(item.rolling_60_ic)}</td>
                      <td>{metricText(item.rolling_60_rank_ic)}</td>
                      <td>{percentText(item.long_short_return)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {evaluationSeries.length === 0 && (
                <p className="table-empty">所选因子尚无可展示的滚动稳定性记录</p>
              )}
            </div>
          </article>}
        </section>

        <section className="governance-grid">
          {activeView === "method" && <article className="terminal-panel governance-batches factor-registry-panel">
            <div className="module-panel-header">
              <div>
                <span>FACTOR REGISTRY</span>
                <h2>基础因子定义</h2>
              </div>
              <div className="panel-meta">
                {overview?.earliest_trade_date ?? "—"} 至 {overview?.latest_trade_date ?? "—"}
              </div>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>因子</th>
                    <th>分类</th>
                    <th>公式</th>
                    <th>窗口</th>
                    <th>方向</th>
                    <th>版本</th>
                  </tr>
                </thead>
                <tbody>
                  {definitions.map((factor) => (
                    <tr key={factor.factor_code}>
                      <td>{factor.factor_name}</td>
                      <td>{factor.category}</td>
                      <td>{factor.formula}</td>
                      <td>{factor.lookback_trade_days}日</td>
                      <td>{factor.direction}</td>
                      <td>{factor.version}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>}

          {activeView === "evidence" && <article className="terminal-panel governance-batches factor-snapshot-panel">
            <div className="module-panel-header">
              <div>
                <span>SECURITY FACTOR SNAPSHOT</span>
                <h2>逐证券因子快照</h2>
              </div>
              <form className="module-filter-bar" onSubmit={querySecurity}>
                <label>
                  <span>证券代码</span>
                  <input
                    value={tsCode}
                    onChange={(event) => setTsCode(event.target.value)}
                    placeholder="000001.SZ"
                  />
                </label>
                <button type="submit" disabled={busy}>
                  {busy ? "查询中" : "查询"}
                </button>
              </form>
            </div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead>
                  <tr>
                    <th>交易日</th>
                    <th>最早可用</th>
                    <th>后复权收盘</th>
                    <th>前复权收盘</th>
                    <th>1日收益</th>
                    <th>20日动量</th>
                    <th>5日反转</th>
                    <th>20日波动</th>
                    <th>20日换手</th>
                    <th>对数市值</th>
                    <th>可交易观察</th>
                    <th>质量</th>
                  </tr>
                </thead>
                <tbody>
                  {snapshots.map((item) => (
                    <tr key={`${item.ts_code}-${item.trade_date}`}>
                      <td>{item.trade_date}</td>
                      <td>{item.signal_available_date ?? "—"}</td>
                      <td>{decimalText(item.hfq_close, 3)}</td>
                      <td>{decimalText(item.qfq_close, 3)}</td>
                      <td>{decimalText(item.return_1d, 6)}</td>
                      <td>{decimalText(item.momentum_20, 6)}</td>
                      <td>{decimalText(item.reversal_5, 6)}</td>
                      <td>{decimalText(item.volatility_20, 6)}</td>
                      <td>{decimalText(item.liquidity_20, 4)}</td>
                      <td>{decimalText(item.size_log_mv, 4)}</td>
                      <td>{item.observed_tradeable ? "是" : "否"}</td>
                      <td>{item.quality_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {snapshots.length === 0 && (
                <p className="table-empty">该证券尚无通过计算与质量门禁的因子快照</p>
              )}
            </div>
          </article>}
        </section>
      </main>
    </AppShell>
  );
}
