"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { AppShell } from "./AppShell";
import { ResearchPageHeader } from "./ResearchPageHeader";
import { authFetch } from "./ApplicationAuthGate";

const DATA_API = "/api/v1/data";
const SYSTEM_API = "/api/v1/system";

type Overview = {
  schema_ready: boolean;
  security_count: number;
  calendar_count: number;
  daily_bar_count: number;
  daily_trade_date_count: number;
  security_version_count: number;
  adjustment_factor_count: number;
  adjustment_trade_date_count: number;
  dividend_event_count: number;
  dividend_security_count: number;
  dividend_scanned_security_count: number;
  trading_halt_event_count: number;
  trading_halt_trade_date_count: number;
  daily_basic_count: number;
  daily_basic_trade_date_count: number;
  latest_trade_date: string | null;
  open_quality_issues: number;
  open_quality_error_count: number;
  open_quality_warning_count: number;
  action_required_quality_issue_count: number;
  review_required_quality_issue_count: number;
  acknowledged_review_required_quality_issue_count: number;
  out_of_scope_quality_issue_count: number;
  open_quality_audit_count: number;
  quality_impacted_security_count: number;
  action_required_impacted_security_count: number;
  review_required_impacted_security_count: number;
  acknowledged_review_impacted_security_count: number;
  last_sync_at: string | null;
  database_size_bytes: number;
};

type SyncJob = {
  id: string;
  job_type: string;
  status: string;
  result: Record<string, unknown> | null;
  error_message: string | null;
  requested_at: string;
  started_at: string | null;
  completed_at: string | null;
};

type Batch = {
  id: string;
  source: string;
  dataset: string;
  mode: string;
  status: string;
  requested_start: string | null;
  requested_end: string | null;
  row_count: number;
  accepted_count: number;
  rejected_count: number;
  started_at: string;
  completed_at: string | null;
  error_message: string | null;
  metadata: Record<string, unknown>;
};

type QualityIssue = {
  id: number;
  batch_id: string;
  dataset: string;
  natural_key: string;
  rule_code: string;
  severity: string;
  status: string;
  disposition: "action_required" | "review_required" | "out_of_scope";
  disposition_reason: string | null;
  created_at: string;
};

type QualitySummaryItem = {
  dataset: string;
  rule_code: string;
  severity: "warning" | "error";
  status: string;
  disposition: "action_required" | "review_required" | "out_of_scope";
  issue_count: number;
};

type DataSourceId = "tdx" | "tushare" | "akshare";

type DataSourcesState = {
  configured: boolean;
  tushare_token_configured: boolean;
  tdx_access_key_configured: boolean;
  akshare_enabled: boolean;
  priority: DataSourceId[];
  updated_at: string | null;
};

type TdxHealthState = {
  configured: boolean;
  status: "ok" | "error" | "unconfigured";
  message: string;
  checked_at: string;
  latency_ms: number | null;
};

type IssueSeverityFilter = "all" | "error" | "warning";
type IssueDispositionFilter = "all" | "action_required" | "review_required";

type BackfillType =
  | "daily-backfill"
  | "reference-backfill"
  | "dividend-backfill"
  | "market-evidence";

const DATASET_LABELS: Record<string, string> = {
  daily_bar: "标准日线",
  daily_basic: "每日指标",
  security_master: "证券主数据",
  trade_calendar_sse: "上交所日历",
  trade_calendar_szse: "深交所日历",
  adjustment_factor: "复权因子",
  dividend_event: "分红送转",
  trading_halt: "停复牌",
  st_status: "ST状态",
  price_limit: "涨跌停价格",
  security_moneyflow_daily: "资金分档",
  security_margin_daily: "融资融券",
  index_constituent_weight: "指数权重",
  security_disclosure_schedule: "披露计划",
  security_share_float_event: "限售解禁",
  security_dragon_tiger_daily: "龙虎榜",
  security_dragon_tiger_seat: "龙虎榜席位",
  security_shareholder_number: "股东户数",
  security_top_holder_total: "前十大股东",
  security_top_holder_float: "前十大流通股东",
  fund_profile: "场内基金基础",
  macro_cn_gdp: "国内生产总值",
  macro_shibor: "SHIBOR利率",
  macro_release_schedule: "宏观发布日历",
  broker_monthly_recommendation: "券商月度金股",
};

const JOB_LABELS: Record<string, string> = {
  foundation_sync: "基础同步",
  daily_backfill: "日线回补",
  reference_backfill: "参考数据回补",
  dividend_backfill: "分红回补",
  market_evidence_sync: "市场证据同步",
};

const STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  succeeded: "成功",
  partial: "部分完成",
  failed: "失败",
  cancelled: "已取消",
};

const ISSUE_GUIDANCE: Record<string, { priority: string; owner: string; sla: string; action: string }> = {
  SECURITY_NOT_FOUND: { priority: "P0", owner: "主数据治理", sla: "1交易日", action: "补齐权威主数据或有效代码映射后定向重验" },
  EVENT_DATE_BEFORE_ANNOUNCEMENT: { priority: "P1", owner: "公司行为治理", sla: "2交易日", action: "暂停事件策略使用，优先核对时点语义" },
  NEGATIVE_MARGIN_VALUE: { priority: "P1", owner: "市场证据治理", sla: "3交易日", action: "字段隔离；等待交易所或第二来源交叉验证" },
  ANNOUNCEMENT_DATE_FALLBACK: { priority: "P2", owner: "公司行为治理", sla: "10交易日", action: "降级可用；按样本核验替代公告日期" },
  INVALID_CONCEPT_MEMBERSHIP: { priority: "P2", owner: "行业分类治理", sla: "5交易日", action: "供应商成员异常；保持隔离并留痕" },
  INVALID_TS_CODE: { priority: "P2", owner: "主数据治理", sla: "5交易日", action: "非标准代码；没有权威映射时不得猜测修复" },
};

function isoDate(daysAgo: number): string {
  const value = new Date();
  value.setDate(value.getDate() - daysAgo);
  return value.toISOString().slice(0, 10);
}

function formatNumber(value: number | undefined): string {
  return value === undefined ? "—" : value.toLocaleString("zh-CN");
}

function formatBytes(value: number | undefined): string {
  if (value === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let scaled = value;
  let index = 0;
  while (scaled >= 1024 && index < units.length - 1) {
    scaled /= 1024;
    index += 1;
  }
  return `${scaled.toFixed(index >= 3 ? 1 : 0)} ${units[index]}`;
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function statusClass(status: string): string {
  if (status === "succeeded") return "is-success";
  if (["queued", "running"].includes(status)) return "is-running";
  if (status === "partial") return "is-warning";
  return "is-danger";
}

function datasetLabel(dataset: string): string {
  return DATASET_LABELS[dataset] ?? dataset;
}

function skippedCount(batch: Batch): number {
  const value = batch.metadata?.out_of_scope_skipped_count;
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function metadataCount(batch: Batch, key: string): number | null {
  const value = batch.metadata?.[key];
  return typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
}

function standardizedCandidateCount(batch: Batch): number {
  return metadataCount(batch, "normalized_candidate_count")
    ?? batch.accepted_count + batch.rejected_count;
}

export function DataGovernanceWorkspace() {
  const [overview, setOverview] = useState<Overview>();
  const [jobs, setJobs] = useState<SyncJob[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [issues, setIssues] = useState<QualityIssue[]>([]);
  const [qualitySummary, setQualitySummary] = useState<QualitySummaryItem[]>([]);
  const [dataSources, setDataSources] = useState<DataSourcesState>();
  const [tdxHealth, setTdxHealth] = useState<TdxHealthState>();
  const [issueSeverity, setIssueSeverity] = useState<IssueSeverityFilter>("all");
  const [issueDisposition, setIssueDisposition] = useState<IssueDispositionFilter>("all");
  const [issueDataset, setIssueDataset] = useState("all");
  const [startDate, setStartDate] = useState(() => isoDate(31));
  const [endDate, setEndDate] = useState(() => isoDate(0));
  const [segmentSize, setSegmentSize] = useState("20");
  const [backfillType, setBackfillType] = useState<BackfillType>("daily-backfill");
  const [message, setMessage] = useState("正在读取治理状态");
  const [lastRefresh, setLastRefresh] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadGovernance = useCallback(async (signal?: AbortSignal) => {
    const [overviewResponse, jobsResponse, batchesResponse, issuesResponse, summaryResponse] = await Promise.all([
      fetch(`${DATA_API}/overview`, { signal }),
      fetch(`${DATA_API}/sync/jobs?limit=20`, { signal }),
      fetch(`${DATA_API}/batches?limit=30`, { signal }),
      fetch(`${DATA_API}/quality/issues?limit=30&issue_status=open`, { signal }),
      fetch(`${DATA_API}/quality/summary?issue_status=open`, { signal }),
    ]);
    if (!overviewResponse.ok || !jobsResponse.ok || !batchesResponse.ok || !issuesResponse.ok || !summaryResponse.ok) {
      throw new Error("governance unavailable");
    }
    setOverview((await overviewResponse.json()) as Overview);
    setJobs((await jobsResponse.json()) as SyncJob[]);
    setBatches((await batchesResponse.json()) as Batch[]);
    setIssues((await issuesResponse.json()) as QualityIssue[]);
    setQualitySummary((await summaryResponse.json()) as QualitySummaryItem[]);
    const [sourcesResult, tdxResult] = await Promise.allSettled([
      fetch(`${SYSTEM_API}/data-sources`, { signal }),
      fetch(`${SYSTEM_API}/data-sources/tdx-health`, { signal }),
    ]);
    if (sourcesResult.status === "fulfilled" && sourcesResult.value.ok) {
      setDataSources((await sourcesResult.value.json()) as DataSourcesState);
    }
    if (tdxResult.status === "fulfilled" && tdxResult.value.ok) {
      setTdxHealth((await tdxResult.value.json()) as TdxHealthState);
    }
    setLastRefresh(new Date().toISOString());
    setMessage("PostgreSQL 权威层已连接");
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    // State changes occur after the external requests resolve.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void loadGovernance(controller.signal).catch((error: Error) => {
      if (error.name !== "AbortError") setMessage("数据治理接口暂不可用");
    });
    return () => controller.abort();
  }, [loadGovernance]);

  useEffect(() => {
    if (!jobs.some((job) => ["queued", "running"].includes(job.status))) return;
    const timer = window.setInterval(() => {
      void loadGovernance().catch(() => undefined);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [jobs, loadGovernance]);

  async function startBackfill(event: FormEvent) {
    event.preventDefault();
    const limit = Number(segmentSize);
    if (!startDate || !endDate || startDate > endDate || !Number.isInteger(limit) || limit < 1) {
      setMessage("请检查日期范围和分段上限");
      return;
    }
    setBusy(true);
    setMessage("正在创建历史数据回补任务");
    try {
      const segmentField = backfillType === "dividend-backfill"
        ? { max_securities: limit }
        : { max_trade_days: limit };
      const response = await authFetch(`${DATA_API}/sync/${backfillType}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          start_date: startDate,
          end_date: endDate,
          ...segmentField,
          force: false,
        }),
      });
      if (!response.ok) throw new Error("backfill unavailable");
      setMessage("回补任务已入队；已完成范围将自动跳过");
      await loadGovernance();
    } catch {
      setMessage("无法启动回补，请检查API、交易日历和数据源配置");
    } finally {
      setBusy(false);
    }
  }

  const batchSummary = useMemo(() => {
    const rows = batches.reduce((sum, batch) => sum + batch.row_count, 0);
    const accepted = batches.reduce((sum, batch) => sum + batch.accepted_count, 0);
    const rejected = batches.reduce((sum, batch) => sum + batch.rejected_count, 0);
    const skipped = batches.reduce((sum, batch) => sum + skippedCount(batch), 0);
    const candidates = batches.reduce((sum, batch) => sum + standardizedCandidateCount(batch), 0);
    return {
      rows,
      accepted,
      rejected,
      skipped,
      candidates,
      acceptanceRate: candidates > 0 ? (accepted / candidates) * 100 : null,
    };
  }, [batches]);

  const jobSummary = useMemo(() => {
    const sorted = [...jobs].sort((left, right) => (
      new Date(right.requested_at).getTime() - new Date(left.requested_at).getTime()
    ));
    const latestByType = new Map<string, SyncJob>();
    for (const job of sorted) {
      if (!latestByType.has(job.job_type)) latestByType.set(job.job_type, job);
    }
    const recoveredFailures = sorted.filter((job) => (
      job.status === "failed"
      && sorted.some((candidate) => (
        candidate.job_type === job.job_type
        && new Date(candidate.requested_at).getTime() > new Date(job.requested_at).getTime()
        && ["succeeded", "partial"].includes(candidate.status)
      ))
    )).length;
    return {
      running: jobs.filter((job) => ["queued", "running"].includes(job.status)).length,
      succeeded: jobs.filter((job) => job.status === "succeeded").length,
      partial: jobs.filter((job) => job.status === "partial").length,
      failed: jobs.filter((job) => job.status === "failed").length,
      currentFailed: [...latestByType.values()].filter((job) => job.status === "failed").length,
      recoveredFailures,
    };
  }, [jobs]);

  const currentQualitySummary = useMemo(
    () => qualitySummary.filter((item) => item.disposition !== "out_of_scope"),
    [qualitySummary],
  );

  const qualityDispositionSummary = useMemo(() => currentQualitySummary.reduce(
    (summary, item) => {
      if (item.disposition === "action_required") summary.actionRequired += item.issue_count;
      if (item.disposition === "review_required") summary.reviewRequired += item.issue_count;
      return summary;
    },
    { actionRequired: 0, reviewRequired: 0 },
  ), [currentQualitySummary]);

  const qualityByDataset = useMemo(() => {
    const grouped = new Map<string, { dataset: string; total: number; errors: number; warnings: number }>();
    for (const item of currentQualitySummary) {
      const current = grouped.get(item.dataset) ?? {
        dataset: item.dataset,
        total: 0,
        errors: 0,
        warnings: 0,
      };
      current.total += item.issue_count;
      if (item.severity === "error") current.errors += item.issue_count;
      else current.warnings += item.issue_count;
      grouped.set(item.dataset, current);
    }
    return [...grouped.values()].sort((left, right) => right.total - left.total);
  }, [currentQualitySummary]);

  const issueDatasets = useMemo(
    () => [...new Set(issues.map((issue) => issue.dataset))].sort(),
    [issues],
  );

  const visibleIssues = useMemo(
    () => issues.filter((issue) => (
      (issueSeverity === "all" || issue.severity === issueSeverity)
      && (issueDisposition === "all" || issue.disposition === issueDisposition)
      && (issueDataset === "all" || issue.dataset === issueDataset)
    )),
    [issueDataset, issueDisposition, issueSeverity, issues],
  );

  const maxQualityDatasetCount = Math.max(1, ...qualityByDataset.map((item) => item.total));
  const governanceState = !overview?.schema_ready
    ? { label: "权威层不可用", className: "is-danger" }
    : qualityDispositionSummary.actionRequired > 0
      ? { label: "存在局部阻断", className: "is-danger" }
      : qualityDispositionSummary.reviewRequired > 0
        ? { label: "存在待复核项", className: "is-warning" }
        : jobSummary.running > 0
          ? { label: "同步运行中", className: "is-running" }
          : { label: "治理稳定", className: "is-success" };

  const sourceRows = (dataSources?.priority ?? ["tdx", "tushare", "akshare"]).map((source, index) => {
    if (source === "tdx") {
      const detail = tdxHealth?.status === "ok"
        ? `通信正常${tdxHealth.latency_ms === null ? "" : ` · ${tdxHealth.latency_ms} ms`}`
        : tdxHealth?.status === "error"
          ? "通信异常 · 失败时自动切换"
          : dataSources?.tdx_access_key_configured
            ? "已配置 · 等待健康检测"
            : "未配置";
      return { source, index, label: "通达信", detail, state: tdxHealth?.status ?? "unconfigured" };
    }
    if (source === "tushare") {
      return {
        source,
        index,
        label: "Tushare Pro",
        detail: dataSources?.tushare_token_configured ? "凭据已配置 · 前序失败时接管" : "未配置",
        state: dataSources?.tushare_token_configured ? "configured" : "unconfigured",
      };
    }
    return {
      source,
      index,
      label: "AKShare",
      detail: dataSources?.akshare_enabled ? "已启用 · 末级兜底" : "未启用",
      state: dataSources?.akshare_enabled ? "configured" : "unconfigured",
    };
  });

  const recentBatchBars = batches.slice(0, 12).reverse();
  const maxBatchCandidates = Math.max(1, ...recentBatchBars.map(standardizedCandidateCount));

  const assetGroups = [
    {
      code: "MASTER",
      title: "主数据与交易日历",
      status: overview?.schema_ready ? "权威层就绪" : "等待权威层",
      items: [
        ["证券主数据", overview?.security_count, "只"],
        ["主数据版本", overview?.security_version_count, "版"],
        ["交易日历", overview?.calendar_count, "日"],
      ],
    },
    {
      code: "MARKET",
      title: "市场行情与估值",
      status: `截止 ${overview?.latest_trade_date ?? "—"}`,
      items: [
        ["标准日线", overview?.daily_bar_count, "条"],
        ["日线交易日", overview?.daily_trade_date_count, "日"],
        ["每日指标", overview?.daily_basic_count, "条"],
      ],
    },
    {
      code: "REFERENCE",
      title: "复权与公司行为",
      status: `${formatNumber(overview?.dividend_scanned_security_count)}只已扫描`,
      items: [
        ["复权因子", overview?.adjustment_factor_count, "条"],
        ["分红事件", overview?.dividend_event_count, "项"],
        ["分红覆盖证券", overview?.dividend_security_count, "只"],
      ],
    },
    {
      code: "TRADEABILITY",
      title: "可交易性证据",
      status: `${formatNumber(overview?.trading_halt_trade_date_count)}个交易日`,
      items: [
        ["停复牌事件", overview?.trading_halt_event_count, "项"],
        ["停复牌交易日", overview?.trading_halt_trade_date_count, "日"],
        ["每日指标交易日", overview?.daily_basic_trade_date_count, "日"],
      ],
    },
  ] as const;

  return (
    <AppShell active="数据治理">
      <main className="content governance-workspace dg-workspace market-research-terminal institutional-workspace">
        <ResearchPageHeader
          showModelEvidence
          code="DATA GOVERNANCE · AUTHORITATIVE EVIDENCE"
          title="数据治理"
          description="管理多源采集、质量门禁、标准权威层与研究证据血缘；任何异常、降级和范围外处置均保留审计轨迹。"
          status={message}
          detail={
            <>
              截止 {overview?.latest_trade_date ?? "—"} · 刷新 {formatTime(lastRefresh)}
            </>
          }
          action={
            <button
                className="header-inline-refresh"
                type="button"
                onClick={() => void loadGovernance()}
                disabled={busy}
              >
                刷新状态
              </button>
          }
        />

        <nav className="dg-local-nav workspace-local-nav" aria-label="数据治理工作区导航">
          <a href="#governance-overview"><span>01</span><strong>态势与阻断</strong></a>
          <a href="#sync-operations"><span>02</span><strong>任务与批次</strong></a>
          <a href="#quality-control"><span>03</span><strong>质量处置</strong></a>
          <a href="#historical-backfill"><span>04</span><strong>受控回补</strong></a>
          <a href="#data-assets"><span>05</span><strong>数据资产</strong></a>
        </nav>

        <section className="dg-command-grid" aria-label="数据治理一秒态势">
          <article className={`dg-command-primary ${governanceState.className}`}>
            <span>当前治理态势</span>
            <strong>{governanceState.label}</strong>
            <p>先判断是否存在当前阻断，再进入任务、批次和问题证据。</p>
          </article>
          <article>
            <span>权威数据截止日</span>
            <strong>{overview?.latest_trade_date ?? "—"}</strong>
            <p>最近同步 {formatTime(overview?.last_sync_at)}</p>
          </article>
          <article className={qualityDispositionSummary.actionRequired ? "needs-attention" : "is-clear"}>
            <span>局部阻断</span>
            <strong>{formatNumber(qualityDispositionSummary.actionRequired)}</strong>
            <p>影响 {formatNumber(overview?.action_required_impacted_security_count)} 只证券</p>
          </article>
          <article className={qualityDispositionSummary.reviewRequired ? "needs-review" : "is-clear"}>
            <span>待复核 / 已复核隔离</span>
            <strong>{formatNumber(qualityDispositionSummary.reviewRequired)} / {formatNumber(overview?.acknowledged_review_required_quality_issue_count)}</strong>
            <p>开放涉及 {formatNumber(overview?.review_required_impacted_security_count)} 只；已复核涉及 {formatNumber(overview?.acknowledged_review_impacted_security_count)} 只证券</p>
          </article>
          <article className={jobSummary.currentFailed ? "needs-attention" : jobSummary.running ? "is-running" : "is-clear"}>
            <span>运行任务 / 当前失败</span>
            <strong>{jobSummary.running} / {jobSummary.currentFailed}</strong>
            <p>{jobSummary.recoveredFailures ? `历史失败已被后续成功覆盖 ${jobSummary.recoveredFailures} 项` : "按任务类型判断当前最终状态"}</p>
          </article>
        </section>

        <div className="dg-zone-heading" id="governance-overview">
          <div><span>01 · GOVERNANCE POSTURE</span><h2>治理态势与多源链路</h2></div>
          <p>阻断优先、证据优先；历史失败不冒充当前失败，缓存不冒充实时成功。</p>
        </div>

        <section className="dg-control-deck">
          <article className="terminal-panel dg-posture-panel">
            <header>
              <div><span>ACTION BOUNDARY</span><h2>治理判断与处置边界</h2></div>
              <em className={governanceState.className}>{governanceState.label}</em>
            </header>
            <div className="dg-action-summary">
              <div><span>最近30批标准化验收率</span><strong>{batchSummary.acceptanceRate === null ? "—" : `${batchSummary.acceptanceRate.toFixed(2)}%`}</strong><small>{formatNumber(batchSummary.accepted)} / {formatNumber(batchSummary.candidates)} 标准化候选</small></div>
              <div><span>当前范围开放审计</span><strong>{formatNumber(overview?.open_quality_issues)}</strong><small>只统计当前研究范围，不把范围外记录混入分母</small></div>
              <div><span>权威库占用</span><strong>{formatBytes(overview?.database_size_bytes)}</strong><small>容量只描述规模，不代表数据质量</small></div>
              <div><span>已复核隔离</span><strong>{formatNumber(overview?.acknowledged_review_required_quality_issue_count)}</strong><small>保留原始记录、复核结论与隔离边界</small></div>
            </div>
            <div className="dg-posture-foot">
              <p>局部阻断必须修复并重验；待复核允许隔离或降级；范围外数据不进入一期验收分母。</p>
            </div>
          </article>

          <article className="terminal-panel dg-source-panel">
            <header>
              <div><span>SOURCE FAILOVER</span><h2>多源接入与自动切换</h2></div>
              <em>{dataSources?.configured ? "策略已配置" : "等待配置"}</em>
            </header>
            <div className="dg-source-list">
              {sourceRows.map((row) => (
                <div key={row.source}>
                  <span>{String(row.index + 1).padStart(2, "0")}</span>
                  <i className={`is-${row.state}`} />
                  <div><strong>{row.label}</strong><small>{row.detail}</small></div>
                  <em>{row.index === 0 ? "PRIMARY" : row.index === 1 ? "SECONDARY" : "FALLBACK"}</em>
                </div>
              ))}
            </div>
            <p>按配置顺序尝试；失败切换必须写入批次来源和错误证据，不以缓存值伪装成功。</p>
          </article>
        </section>

        <section className="dg-lineage" aria-label="数据治理链路">
          {[
            ["01", "SOURCE", "多源采集", "来源、请求范围、原始计数"],
            ["02", "QUALITY", "质量门禁", "校验、验收、拒绝与隔离"],
            ["03", "STANDARD", "标准权威层", "单位统一、版本化、可追溯"],
            ["04", "RESEARCH", "研究证据层", "历史时点、截止日与血缘"],
          ].map(([index, code, title, detail]) => (
            <article key={code}>
              <span>{index}</span>
              <div><small>{code}</small><strong>{title}</strong><p>{detail}</p></div>
            </article>
          ))}
        </section>

        <section className="dg-section" id="sync-operations">
          <div className="dg-section-heading">
            <div><span>02 · SYNC OPERATIONS</span><h2>同步运行与批次验收</h2></div>
            <p>任务负责调度，批次记录每个数据集的来源、范围和验收结果。</p>
          </div>
          <div className="dg-operations-grid">
            <article className="terminal-panel dg-jobs-panel">
              <div className="module-panel-header"><div><span>JOB CONTROL</span><h2>最近同步任务</h2></div><div className="panel-meta">最近 {jobs.length} 项</div></div>
              <div className="dg-job-list">
                {jobs.map((job) => (
                  <div key={job.id}>
                    <i className={statusClass(job.status)} />
                    <div><strong>{JOB_LABELS[job.job_type] ?? job.job_type}</strong><span>{job.id.slice(0, 8)} · {formatTime(job.requested_at)}</span></div>
                    <em className={statusClass(job.status)}>{STATUS_LABELS[job.status] ?? job.status}</em>
                    <small>{job.completed_at ? `完成 ${formatTime(job.completed_at)}` : job.started_at ? `启动 ${formatTime(job.started_at)}` : "等待调度"}</small>
                  </div>
                ))}
                {jobs.length === 0 && <p className="table-empty">尚无同步任务记录</p>}
              </div>
            </article>

            <article className="terminal-panel dg-batch-visual">
              <div className="module-panel-header"><div><span>ACCEPTANCE PROFILE</span><h2>最近批次标准化验收剖面</h2></div><div className="panel-meta">{batches.length} 个批次</div></div>
              <div className="dg-batch-summary">
                <div><span>原始</span><strong>{formatNumber(batchSummary.rows)}</strong></div>
                <div><span>标准化候选</span><strong>{formatNumber(batchSummary.candidates)}</strong></div>
                <div><span>验收</span><strong>{formatNumber(batchSummary.accepted)}</strong></div>
                <div><span>隔离</span><strong>{formatNumber(batchSummary.rejected)}</strong></div>
                <div><span>范围外跳过</span><strong>{formatNumber(batchSummary.skipped)}</strong></div>
              </div>
              <div className="dg-batch-bars" aria-label="最近12个批次标准化候选、验收与隔离计数图">
                {recentBatchBars.map((batch) => {
                  const candidates = standardizedCandidateCount(batch);
                  const totalHeight = Math.max(3, (candidates / maxBatchCandidates) * 100);
                  const acceptedHeight = candidates > 0 ? (batch.accepted_count / candidates) * totalHeight : 0;
                  const rejectedHeight = candidates > 0 ? (batch.rejected_count / candidates) * totalHeight : 0;
                  const skipped = skippedCount(batch);
                  return (
                    <div key={batch.id} title={`${datasetLabel(batch.dataset)}：原始 ${batch.row_count}，标准化候选 ${candidates}，验收 ${batch.accepted_count}，隔离 ${batch.rejected_count}，范围外 ${skipped}`}>
                      <i><b style={{ height: `${acceptedHeight}%` }} /><em style={{ height: `${rejectedHeight}%` }} /></i>
                      <span>{datasetLabel(batch.dataset).slice(0, 4)}</span>
                    </div>
                  );
                })}
              </div>
              <p className="dg-boundary">柱形按同口径的标准化候选绘制；原始输入、合并去重和范围外跳过分别留痕，不能相互充当验收分母。</p>
            </article>
          </div>

          <article className="terminal-panel dg-batch-table">
            <div className="module-panel-header"><div><span>BATCH LINEAGE</span><h2>批次血缘与验收明细</h2></div><div className="panel-meta">原始 → 验收 / 隔离</div></div>
            <div className="real-table-wrap">
              <table className="real-data-table">
                <thead><tr><th>批次</th><th>来源</th><th>数据集</th><th>请求范围</th><th>模式</th><th>原始</th><th>标准化候选</th><th>验收</th><th>隔离</th><th>范围外</th><th>验收率</th><th>状态</th></tr></thead>
                <tbody>
                  {batches.map((batch) => (
                    <tr key={batch.id}>
                      <td>{batch.id.slice(0, 8)}</td><td>{batch.source}</td><td>{datasetLabel(batch.dataset)}</td>
                      <td>{batch.requested_start ?? "—"}{batch.requested_end && batch.requested_end !== batch.requested_start ? ` → ${batch.requested_end}` : ""}</td>
                      <td>{batch.mode}</td><td>{formatNumber(batch.row_count)}</td><td>{formatNumber(standardizedCandidateCount(batch))}</td><td>{formatNumber(batch.accepted_count)}</td><td className={batch.rejected_count ? "cell-warning" : ""}>{formatNumber(batch.rejected_count)}</td><td>{formatNumber(skippedCount(batch))}</td><td>{standardizedCandidateCount(batch) > 0 ? `${((batch.accepted_count / standardizedCandidateCount(batch)) * 100).toFixed(2)}%` : "—"}</td>
                      <td><span className={`dg-table-status ${statusClass(batch.status)}`}>{STATUS_LABELS[batch.status] ?? batch.status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </article>
        </section>

        <section className="dg-section" id="quality-control">
          <div className="dg-section-heading">
            <div><span>03 · QUALITY DISPOSITION</span><h2>质量处置与审计队列</h2></div>
            <p>从集中度定位问题，从处置队列追溯规则、责任、SLA与修复动作。</p>
          </div>
          <div className="dg-quality-backfill-grid">
          <article className="terminal-panel dg-quality-panel">
            <div className="module-panel-header"><div><span>QUALITY CONTROL</span><h2>当前范围开放审计队列</h2></div><div className="panel-meta">开放 {formatNumber(overview?.open_quality_issues)}</div></div>
            <div className="dg-quality-summary">
              <div><span>ACTION REQUIRED</span><strong>{formatNumber(qualityDispositionSummary.actionRequired)}</strong></div>
              <div><span>REVIEW REQUIRED</span><strong>{formatNumber(qualityDispositionSummary.reviewRequired)}</strong></div>
              <div><span>OUT OF SCOPE</span><strong>{formatNumber(overview?.out_of_scope_quality_issue_count)}</strong></div>
              <p>已复核隔离 {formatNumber(overview?.acknowledged_review_required_quality_issue_count)} 条；原始证据仍可通过 acknowledged 状态查询，范围外审计继续单列。局部阻断必须修复重验，不能为清零删除或伪修复。</p>
            </div>
            <div className="dg-quality-body">
              <section className="dg-quality-ranking" aria-label="按数据集汇总的开放质量问题">
                <header><span>ISSUE CONCENTRATION</span><strong>问题集中度</strong></header>
                <div>
                  {qualityByDataset.slice(0, 6).map((item) => (
                    <button type="button" key={item.dataset} onClick={() => setIssueDataset(item.dataset)}>
                      <span>{datasetLabel(item.dataset)}</span><strong>{formatNumber(item.total)}</strong>
                      <i><b style={{ width: `${(item.errors / maxQualityDatasetCount) * 100}%` }} /><em style={{ width: `${(item.warnings / maxQualityDatasetCount) * 100}%` }} /></i>
                    </button>
                  ))}
                  {qualityByDataset.length === 0 && <p className="table-empty">当前范围无开放异常</p>}
                </div>
                <footer><span><i className="is-error" />错误</span><span><i className="is-warning" />警告</span><em>点击数据集过滤队列</em></footer>
              </section>
              <section className="dg-quality-queue">
                <div className="dg-quality-toolbar">
                  <div role="group" aria-label="质量问题严重度筛选">
                    {(["all", "error", "warning"] as const).map((severity) => (
                      <button type="button" key={severity} className={issueSeverity === severity ? "is-active" : ""} onClick={() => setIssueSeverity(severity)}>
                        {severity === "all" ? "全部" : severity === "error" ? "错误" : "警告"}
                      </button>
                    ))}
                  </div>
                  <div role="group" aria-label="质量问题处置类型筛选">
                    {(["all", "action_required", "review_required"] as const).map((disposition) => (
                      <button type="button" key={disposition} className={issueDisposition === disposition ? "is-active" : ""} onClick={() => setIssueDisposition(disposition)}>
                        {disposition === "all" ? "全部处置" : disposition === "action_required" ? "局部阻断" : "待复核"}
                      </button>
                    ))}
                  </div>
                  <select aria-label="质量问题数据集筛选" value={issueDataset} onChange={(event) => setIssueDataset(event.target.value)}>
                    <option value="all">全部数据集</option>
                    {issueDatasets.map((dataset) => <option key={dataset} value={dataset}>{datasetLabel(dataset)}</option>)}
                  </select>
                  <span>显示 {visibleIssues.length} / {issues.length}</span>
                </div>
                <div className="dg-issue-list">
                  {visibleIssues.map((issue) => (
                    <div key={issue.id}>
                      <span className={issue.disposition === "action_required" ? "is-danger" : "is-warning"}>{issue.disposition === "action_required" ? "局部阻断" : "待复核"}</span>
                      <div><strong>{issue.rule_code}</strong><p>{datasetLabel(issue.dataset)} · {issue.natural_key}</p><small>{ISSUE_GUIDANCE[issue.rule_code] ? `${ISSUE_GUIDANCE[issue.rule_code].priority} · ${ISSUE_GUIDANCE[issue.rule_code].owner} · SLA ${ISSUE_GUIDANCE[issue.rule_code].sla} · ${ISSUE_GUIDANCE[issue.rule_code].action}` : issue.disposition_reason ?? "按数据契约复核并保留处置证据"}</small></div>
                      <em>{formatTime(issue.created_at)}</em>
                    </div>
                  ))}
                  {visibleIssues.length === 0 && <p className="table-empty">当前筛选条件下没有开放质量问题</p>}
                </div>
              </section>
            </div>
          </article>

          <form className="terminal-panel dg-backfill-panel" id="historical-backfill" onSubmit={startBackfill}>
            <div className="module-panel-header"><div><span>04 · CONTROLLED BACKFILL</span><h2>历史数据分段回补</h2></div><div className="panel-meta">可恢复 · 可追溯</div></div>
            <p className="dg-form-intro">按受控分段创建后台任务，已完成范围自动跳过。强制覆盖和长时间任务不在页面默认启用。</p>
            <label><span>回补数据集</span><select value={backfillType} onChange={(event) => setBackfillType(event.target.value as BackfillType)}><option value="daily-backfill">历史日线</option><option value="reference-backfill">复权、停复牌与每日指标</option><option value="dividend-backfill">分红送转</option><option value="market-evidence">资金、两融、指数权重与事件证据</option></select></label>
            <div className="dg-form-row">
              <label><span>开始日期</span><input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
              <label><span>结束日期</span><input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>
            </div>
            <label><span>{backfillType === "dividend-backfill" ? "单次最多证券" : "单次最多交易日"}</span><input type="number" min="1" max={backfillType === "dividend-backfill" ? "500" : backfillType === "market-evidence" ? "60" : "250"} value={segmentSize} onChange={(event) => setSegmentSize(event.target.value)} /></label>
            <div className="dg-backfill-checks"><span>✓ 中断续传</span><span>✓ 批次隔离</span><span>✓ 已完成跳过</span><span>✓ 默认不强制覆盖</span></div>
            <button className="terminal-button" type="submit" disabled={busy}>{busy ? "任务创建中" : "创建受控回补任务"}</button>
            <small>任务创建后可在“同步运行”查看状态、批次及验收计数。</small>
          </form>
          </div>
        </section>

        <section className="dg-section" id="data-assets">
          <div className="dg-section-heading">
            <div><span>05 · DATA ASSET COVERAGE</span><h2>权威数据资产覆盖</h2></div>
            <p>资产规模用于确认研究底座边界；数量不等同于质量评分，也不替代完整性验收。</p>
          </div>
          <div className="dg-asset-grid">
            {assetGroups.map((group) => (
              <article className="terminal-panel dg-asset-card" key={group.code}>
                <header><div><span>{group.code}</span><h3>{group.title}</h3></div><em>{group.status}</em></header>
                <div>
                  {group.items.map(([label, value, unit]) => (
                    <div key={label}><span>{label}</span><strong>{formatNumber(value)}</strong><em>{unit}</em></div>
                  ))}
                </div>
              </article>
            ))}
          </div>
        </section>
      </main>
    </AppShell>
  );
}
