"use client";

import { type FormEvent, useEffect, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";

const API = "/api/v1/system/automation/daily-sync";
const TASK_CONTROL_API = "/api/v1/system/task-control";

type AutomationState = {
  configured: boolean;
  enabled: boolean;
  timezone: "Asia/Shanghai";
  midday_enabled: boolean;
  midday_time: string;
  primary_time: string;
  retry_time: string;
  max_attempts: number;
  advance_research: boolean;
  scheduler_running: boolean;
  last_check_at: string | null;
  last_decision: string;
  last_job_id: string | null;
  last_target_trade_date: string | null;
  next_check_at: string | null;
  last_error: string | null;
  midday_last_decision: string;
  midday_last_job_id: string | null;
  midday_last_target_trade_date: string | null;
  midday_next_check_at: string | null;
  midday_last_error: string | null;
  evidence_last_decision: string;
  evidence_last_job_id: string | null;
  evidence_last_target_trade_date: string | null;
  evidence_next_check_at: string | null;
  evidence_last_error: string | null;
};

type SaveState = "loading" | "idle" | "saving" | "success" | "error";

type TaskControlState = {
  generated_at: string;
  timezone: "Asia/Shanghai";
  read_only: boolean;
  worker: {
    status: "healthy" | "stale" | "offline";
    state: string;
    pid: number | null;
    job_id: string | null;
    heartbeat_at: string | null;
    queued_jobs: number;
    running_jobs: number;
  };
  summary: {
    scheduler_count: number;
    enabled_scheduler_count: number;
    queued_jobs: number;
    running_jobs: number;
    today_succeeded: number;
    today_attention: number;
    recent_24h: number;
    operational_usable: number;
    operational_degraded: number;
    operational_blocked: number;
  };
  schedulers: Array<{
    code: string;
    name: string;
    schedule: string;
    enabled: boolean;
    running: boolean;
    state: "active" | "waiting" | "disabled" | "error";
    last_check_at: string | null;
    next_check_at: string | null;
    last_decision: string | null;
    last_error: string | null;
  }>;
  catalog: Array<{
    code: string;
    name: string;
    category: string;
    trigger_modes: string;
    execution_plane: string;
    migration_state: string;
  }>;
  refresh_policies: Array<{
    code: string;
    name: string;
    source: string;
    source_refresh_seconds: number | null;
    client_poll_seconds: number | null;
    stale_after_seconds: number | null;
    active_window: string;
    usage_boundary: string;
    state: "active" | "close_only" | "locked";
  }>;
  recent_runs: Array<{
    id: string;
    job_type: string;
    name: string;
    status: "queued" | "running" | "succeeded" | "partial" | "failed";
    trigger_type: string;
    scope: string;
    schedule_attempt: number | null;
    requested_at: string;
    started_at: string | null;
    completed_at: string | null;
    duration_seconds: number;
    batch_count: number;
    row_count: number;
    accepted_count: number;
    rejected_count: number;
    error_summary: string | null;
    operational_status: "in_progress" | "usable" | "usable_with_gaps" | "blocked" | "superseded";
    operational_label: string;
    business_usable: boolean;
    latest_for_scope: boolean;
  }>;
  daily_workflows: Array<{
    code: "midday_snapshot" | "post_close_closeout";
    name: string;
    description: string;
    target_date: string | null;
    status: "ready" | "queued" | "running" | "waiting_source" | "succeeded" | "partial" | "failed" | "unavailable";
    progress_percent: number;
    stage: string;
    message: string;
    enabled: boolean;
    job_id: string | null;
    trigger_type: string | null;
    next_action_at: string | null;
    updated_at: string | null;
    checkpoints: Array<{
      code?: string;
      name?: string;
      status?: string;
      detail?: string;
      completion_percent?: number;
      failed_datasets?: string[];
      error_summary?: string | null;
    }>;
    availability_boundary: string;
  }>;
  manual_actions: Array<{
    code: string;
    name: string;
    description: string;
    target_date: string | null;
    datasets: string[];
    state: "ready" | "running" | "up_to_date" | "unavailable";
    enabled: boolean;
    evidence: string;
    availability_boundary: string;
  }>;
  phase2_readiness: {
    ready: boolean;
    passed_count: number;
    total_count: number;
    observation_days: number;
    required_observation_days: number;
    items: Array<{
      code: string;
      name: string;
      status: "passed" | "waiting" | "blocked";
      evidence: string;
    }>;
    conclusion: string;
  };
  evidence_boundary: string;
};

const defaults: AutomationState = {
  configured: false,
  enabled: true,
  timezone: "Asia/Shanghai",
  midday_enabled: true,
  midday_time: "11:35",
  primary_time: "15:30",
  retry_time: "17:30",
  max_attempts: 2,
  advance_research: true,
  scheduler_running: false,
  last_check_at: null,
  last_decision: "读取自动任务状态中",
  last_job_id: null,
  last_target_trade_date: null,
  next_check_at: null,
  last_error: null,
  midday_last_decision: "午间快照调度尚未启动",
  midday_last_job_id: null,
  midday_last_target_trade_date: null,
  midday_next_check_at: null,
  midday_last_error: null,
  evidence_last_decision: "龙虎榜盘后调度尚未启动",
  evidence_last_job_id: null,
  evidence_last_target_trade_date: null,
  evidence_next_check_at: null,
  evidence_last_error: null,
};

function timeText(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", {
    hour12: false,
    timeZone: "Asia/Shanghai",
  });
}

function durationText(seconds: number): string {
  if (seconds < 60) return `${seconds}秒`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}分${seconds % 60}秒`;
  return `${Math.floor(seconds / 3600)}时${Math.floor((seconds % 3600) / 60)}分`;
}

function cadenceText(seconds: number | null): string {
  if (seconds === null) return "盘后事件驱动";
  return seconds < 60 ? `${seconds}秒` : `${Math.floor(seconds / 60)}分钟`;
}

const schedulerStateText = {
  active: "运行中",
  waiting: "等待中",
  disabled: "已关闭",
  error: "异常",
} as const;

const runStateText = {
  queued: "排队中",
  running: "执行中",
  succeeded: "成功",
  partial: "部分完成",
  failed: "失败",
} as const;

const workflowStateText = {
  ready: "可以执行",
  queued: "已入队",
  running: "执行中",
  waiting_source: "等待供应商",
  succeeded: "已完成",
  partial: "存在缺口",
  failed: "执行失败",
  unavailable: "当前不可用",
} as const;

type ConfigurationHealth = "ready" | "pending" | "unavailable";

function TaskControlCenter({
  control,
  scheduleTimes,
  message,
  actionCode,
  actionMessage,
  workflowCode,
  workflowMessage,
  onRunAction,
  onRunWorkflow,
}: {
  control: TaskControlState | null;
  scheduleTimes: Pick<AutomationState, "midday_time" | "primary_time">;
  message: string;
  actionCode: string | null;
  actionMessage: string;
  workflowCode: string | null;
  workflowMessage: string;
  onRunAction: (action: TaskControlState["manual_actions"][number]) => void;
  onRunWorkflow: (workflow: TaskControlState["daily_workflows"][number]) => void;
}) {
  return (
    <section className="task-control-center" aria-label="统一任务控制中心">
      <header className="task-control-header">
        <div>
          <span>UNIFIED TASK CONTROL · CONTROLLED ACTIONS</span>
          <h3>统一任务控制中心</h3>
          <p>统一管理自动调度、持久化队列、Worker与受控人工补齐；所有操作进入审计链。</p>
        </div>
        <div className={`task-worker-state is-${control?.worker?.status ?? "loading"}`}>
          <span>SYNC WORKER</span>
          <strong>{control?.worker ? `${control.worker.status} · ${control.worker.state}` : message}</strong>
          <em>{control?.worker?.heartbeat_at ? `心跳 ${timeText(control.worker.heartbeat_at)}` : "等待真实心跳"}</em>
        </div>
      </header>

      <div className="task-control-summary">
        <div><span>已纳入调度</span><strong>{control?.summary ? `${control.summary.enabled_scheduler_count}/${control.summary.scheduler_count}` : "—"}</strong><em>启用 / 已识别</em></div>
        <div><span>正在运行</span><strong>{control?.summary?.running_jobs ?? "—"}</strong><em>持久化队列</em></div>
        <div><span>等待执行</span><strong>{control?.summary?.queued_jobs ?? "—"}</strong><em>按请求时间领取</em></div>
        <div><span>最终可用</span><strong>{control?.summary?.operational_usable ?? "—"}</strong><em>各范围最新终态</em></div>
        <div><span>可用有缺口</span><strong>{control?.summary?.operational_degraded ?? "—"}</strong><em>保留明确降级</em></div>
        <div><span>当前阻断</span><strong>{control?.summary?.operational_blocked ?? "—"}</strong><em>不含已恢复历史失败</em></div>
      </div>

      <div className="daily-workflow-section">
        <div className="task-control-section-head">
          <div><span>DAILY OPERATING WORKFLOWS</span><strong>午间与盘后数据收口</strong></div>
          <p>{workflowMessage || "真实阶段进度 · 可断点补齐 · 不触发自动交易"}</p>
        </div>
        <div className="daily-workflow-grid">
          {control?.daily_workflows?.map((workflow) => (
            <article key={workflow.code} data-state={workflow.status}>
              <header>
                <div>
                  <span>{workflow.code === "midday_snapshot" ? scheduleTimes.midday_time : scheduleTimes.primary_time}</span>
                  <strong>{workflow.name}</strong>
                </div>
                <b>{workflowStateText[workflow.status]}</b>
              </header>
              <p>{workflow.description}</p>
              <div className="daily-workflow-message">
                <strong>{workflow.message}</strong>
                <span>{workflow.target_date ?? "—"} · {workflow.stage}</span>
              </div>
              <div className="daily-workflow-progress" aria-label={`${workflow.name}进度 ${workflow.progress_percent}%`}>
                <i style={{ width: `${workflow.progress_percent}%` }} />
              </div>
              <div className="daily-workflow-progress-meta">
                <b>{workflow.progress_percent}%</b>
                <span>{workflow.next_action_at ? `下一节点 ${timeText(workflow.next_action_at)}` : `更新 ${timeText(workflow.updated_at)}`}</span>
              </div>
              {workflow.checkpoints.length > 0 && (
                <div className="daily-workflow-checkpoints">
                  {workflow.checkpoints.slice(-4).map((checkpoint, index) => (
                    <span
                      key={`${checkpoint.code ?? "stage"}-${index}`}
                      data-state={checkpoint.status}
                      title={checkpoint.detail}
                    >
                      <b>{checkpoint.name ?? checkpoint.code}</b>
                      {checkpoint.status === "failed" || checkpoint.status === "partial" ? (
                        <small>{checkpoint.detail}</small>
                      ) : null}
                    </span>
                  ))}
                </div>
              )}
              <footer>
                <small>{workflow.availability_boundary}</small>
                <button
                  type="button"
                  disabled={!workflow.enabled || workflowCode !== null}
                  onClick={() => onRunWorkflow(workflow)}
                >
                  {workflowCode === workflow.code
                    ? "正在创建…"
                    : workflow.status === "waiting_source" || workflow.status === "partial" || workflow.status === "failed"
                      ? "仅补齐未完成项"
                      : workflow.code === "midday_snapshot"
                        ? "更新午间快照"
                        : "一键完成盘后更新"}
                </button>
              </footer>
            </article>
          )) ?? <p className="task-control-empty">{message}</p>}
        </div>
      </div>

      <div className="task-refresh-section">
        <div className="task-control-section-head">
          <div><span>REALTIME DATA CONTRACT</span><strong>实时刷新与陈旧判定</strong></div>
          <p>页面检查频率与底层采集频率分别披露</p>
        </div>
        <div className="task-refresh-grid">
          {control?.refresh_policies?.map((item) => (
            <article key={item.code} data-state={item.state}>
              <header><strong>{item.name}</strong><b>{item.state === "active" ? "盘中启用" : item.state === "close_only" ? "盘后口径" : "锁定"}</b></header>
              <div><span>底层采集</span><em>{cadenceText(item.source_refresh_seconds)}</em></div>
              <div><span>页面检查</span><em>{cadenceText(item.client_poll_seconds)}</em></div>
              <p>{item.source} · {item.active_window}</p>
              <small>{item.usage_boundary}</small>
            </article>
          )) ?? <p className="task-control-empty">{message}</p>}
        </div>
      </div>

      <div className="task-action-section">
        <div className="task-control-section-head">
          <div><span>MANUAL EVIDENCE RECOVERY</span><strong>受控人工补齐</strong></div>
          <p>{actionMessage || "仅创建幂等任务，不强制覆盖已验收批次"}</p>
        </div>
        <div className="task-action-grid">
          {control?.manual_actions?.map((action) => (
            <article key={action.code} data-state={action.state}>
              <header><strong>{action.name}</strong><b>{action.state === "up_to_date" ? "已对齐" : action.state === "running" ? "执行中" : action.state === "ready" ? "待补齐" : "不可用"}</b></header>
              <p>{action.description}</p>
              <em>{action.evidence}</em>
              <small>{action.availability_boundary}</small>
              <button type="button" disabled={!action.enabled || actionCode !== null} onClick={() => onRunAction(action)}>
                {actionCode === action.code ? "正在创建任务…" : action.state === "up_to_date" ? "无需补齐" : action.state === "running" ? "任务执行中" : "手动补齐"}
              </button>
            </article>
          )) ?? <p className="task-control-empty">{message}</p>}
        </div>
      </div>

      <div className="task-readiness-section">
        <div className="task-control-section-head">
          <div><span>PHASE 2 RELEASE GATE</span><strong>二期控制能力放行门禁</strong></div>
          <p>{control?.phase2_readiness ? `${control.phase2_readiness.passed_count}/${control.phase2_readiness.total_count} 项通过` : "读取稳定性证据中"}</p>
        </div>
        <div className="task-readiness-grid">
          {control?.phase2_readiness?.items?.map((item) => (
            <article key={item.code} data-state={item.status}>
              <header><strong>{item.name}</strong><b>{item.status === "passed" ? "通过" : item.status === "waiting" ? "观察中" : "阻断"}</b></header>
              <p>{item.evidence}</p>
            </article>
          )) ?? <p className="task-control-empty">{message}</p>}
        </div>
        <footer data-state={control?.phase2_readiness?.ready ? "ready" : "waiting"}>
          <strong>{control?.phase2_readiness?.ready ? "强控制可进入评审" : "强控制继续锁定"}</strong>
          <span>{control?.phase2_readiness?.conclusion ?? message}</span>
        </footer>
      </div>

      <div className="task-scheduler-section">
        <div className="task-control-section-head">
          <div><span>TODAY TIMELINE</span><strong>现有自动调度</strong></div>
          <p>状态来自运行中调度器，不依据前端推测</p>
        </div>
        <div className="task-scheduler-grid">
          {control?.schedulers?.map((item, index) => (
            <article key={item.code} data-state={item.state}>
              <header><span>{String(index + 1).padStart(2, "0")}</span><b>{schedulerStateText[item.state]}</b></header>
              <strong>{item.name}</strong>
              <em>{item.schedule}</em>
              <p>{item.last_decision ?? "等待调度判断"}</p>
              <footer><span>最近检查 {timeText(item.last_check_at)}</span><span>下次节点 {timeText(item.next_check_at)}</span></footer>
            </article>
          )) ?? <p className="task-control-empty">{message}</p>}
        </div>
      </div>

      <div className="task-control-workspace">
        <article className="task-catalog-panel">
          <div className="task-control-section-head">
            <div><span>TASK CATALOG</span><strong>任务目录与执行平面</strong></div>
            <p>{control?.catalog?.length ?? 0} 项已识别</p>
          </div>
          <div className="task-catalog-list">
            {control?.catalog?.map((item) => (
              <div key={item.code}>
                <span>{item.category}</span>
                <div><strong>{item.name}</strong><em>{item.code}</em></div>
                <p>{item.trigger_modes}<small>{item.execution_plane}</small></p>
                <b data-state={item.migration_state === "已统一" ? "ready" : "observed"}>{item.migration_state}</b>
              </div>
            )) ?? <p className="task-control-empty">等待任务目录</p>}
          </div>
        </article>

        <article className="task-run-panel">
          <div className="task-control-section-head">
            <div><span>RECENT RUNS</span><strong>最近执行证据</strong></div>
            <p>最近16次持久化任务</p>
          </div>
          <div className="task-run-list">
            {control?.recent_runs?.map((run) => (
              <div key={run.id} data-state={run.operational_status}>
                <header><strong>{run.name}</strong><b>{run.operational_label}</b></header>
                <p>{run.scope}</p>
                <div><span>{run.trigger_type === "automatic" ? `自动${run.schedule_attempt ? ` · 第${run.schedule_attempt}次` : ""}` : "手动"}</span><span>{durationText(run.duration_seconds)}</span><span>{runStateText[run.status]}</span></div>
                <footer><span>验收 {run.accepted_count.toLocaleString("zh-CN")}</span><span>拒绝 {run.rejected_count.toLocaleString("zh-CN")}</span><time>{timeText(run.requested_at)}</time></footer>
                {run.error_summary && <em>{run.error_summary}</em>}
              </div>
            )) ?? <p className="task-control-empty">等待任务运行记录</p>}
            {control?.recent_runs?.length === 0 && <p className="task-control-empty">当前尚无持久化任务记录</p>}
          </div>
        </article>
      </div>

      <footer className="task-control-boundary">
        <strong>二期受控操作</strong>
        <span>{control?.evidence_boundary ?? message}</span>
        <em>刷新 {control?.generated_at ? timeText(control.generated_at) : "—"}</em>
      </footer>
    </section>
  );
}

export function AutomationSettings({
  onConfiguredChange,
}: {
  onConfiguredChange?: (state: ConfigurationHealth) => void;
}) {
  const [schedule, setSchedule] = useState<AutomationState>(defaults);
  const [state, setState] = useState<SaveState>("loading");
  const [message, setMessage] = useState("读取自动任务状态中…");
  const [taskControl, setTaskControl] = useState<TaskControlState | null>(null);
  const [taskControlMessage, setTaskControlMessage] = useState("读取统一任务状态中…");
  const [taskActionCode, setTaskActionCode] = useState<string | null>(null);
  const [taskActionMessage, setTaskActionMessage] = useState("");
  const [workflowCode, setWorkflowCode] = useState<string | null>(null);
  const [workflowMessage, setWorkflowMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetch(API, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("读取自动任务配置失败");
        return (await response.json()) as AutomationState;
      })
      .then((result) => {
        setSchedule(result);
        onConfiguredChange?.(result.configured ? "ready" : "pending");
        setState("idle");
        setMessage(result.configured ? "自动任务配置已加载" : "尚未保存自动任务配置");
      })
      .catch((error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          onConfiguredChange?.("unavailable");
          setState("error");
          setMessage(error instanceof Error ? error.message : "读取失败");
        }
      });
    return () => controller.abort();
  }, [onConfiguredChange]);

  useEffect(() => {
    const controller = new AbortController();
    const load = async () => {
      try {
        const response = await fetch(TASK_CONTROL_API, { signal: controller.signal });
        if (!response.ok) throw new Error("统一任务状态暂不可用");
        const result = (await response.json()) as TaskControlState;
        setTaskControl(result);
        setTaskControlMessage("任务状态已对齐");
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setTaskControlMessage(error instanceof Error ? error.message : "读取失败");
        }
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 15_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  const runTaskAction = async (action: TaskControlState["manual_actions"][number]) => {
    if (!action.target_date || !action.enabled) return;
    setTaskActionCode(action.code);
    setTaskActionMessage(`正在为 ${action.target_date} 创建“${action.name}”任务…`);
    try {
      const response = await authFetch("/api/v1/data/sync/market-evidence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          start_date: action.target_date,
          end_date: action.target_date,
          max_trade_days: 1,
          datasets: action.datasets,
          force: false,
          trigger: "manual",
        }),
      });
      const result = (await response.json()) as { job_id?: string; detail?: string };
      if (!response.ok || !result.job_id) throw new Error(result.detail ?? "任务创建失败");
      setTaskActionMessage(`任务 ${result.job_id.slice(0, 8)} 已入队，Worker将按顺序执行`);
      const refreshed = await fetch(TASK_CONTROL_API, { cache: "no-store" });
      if (refreshed.ok) setTaskControl((await refreshed.json()) as TaskControlState);
    } catch (error) {
      setTaskActionMessage(error instanceof Error ? error.message : "任务创建失败");
    } finally {
      setTaskActionCode(null);
    }
  };

  const runWorkflow = async (workflow: TaskControlState["daily_workflows"][number]) => {
    if (!workflow.target_date || !workflow.enabled) return;
    setWorkflowCode(workflow.code);
    setWorkflowMessage(`正在为 ${workflow.target_date} 创建“${workflow.name}”父任务…`);
    try {
      const response = await authFetch("/api/v1/system/automation/workflows", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          workflow_type: workflow.code,
          target_trade_date: workflow.target_date,
          trigger: "manual",
          advance_research: schedule.advance_research,
          force: workflow.status === "partial" || workflow.status === "failed",
        }),
      });
      const result = (await response.json()) as { job_id?: string; status?: string; reused?: boolean; detail?: string };
      if (!response.ok || !result.job_id) throw new Error(result.detail ?? "工作流创建失败");
      setWorkflowMessage(
        `父任务 ${result.job_id.slice(0, 8)} ${result.reused ? "已复用并继续" : "已进入持久队列"}；页面按真实阶段刷新`,
      );
      const refreshed = await fetch(TASK_CONTROL_API, { cache: "no-store" });
      if (refreshed.ok) setTaskControl((await refreshed.json()) as TaskControlState);
    } catch (error) {
      setWorkflowMessage(error instanceof Error ? error.message : "工作流创建失败");
    } finally {
      setWorkflowCode(null);
    }
  };

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setState("saving");
    setMessage("正在保存并重新加载自动调度…");
    try {
      const response = await authFetch(API, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          enabled: schedule.enabled,
          timezone: schedule.timezone,
          midday_enabled: schedule.midday_enabled,
          midday_time: schedule.midday_time.slice(0, 5),
          primary_time: schedule.primary_time.slice(0, 5),
          retry_time: schedule.retry_time.slice(0, 5),
          max_attempts: schedule.max_attempts,
          advance_research: schedule.advance_research,
        }),
      });
      const result = (await response.json()) as AutomationState & { detail?: string };
      if (!response.ok) throw new Error(result.detail ?? "保存失败");
      setSchedule(result);
      onConfiguredChange?.("ready");
      setState("success");
      setMessage("自动任务已保存，调度器已重新加载");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "保存失败");
    }
  };

  return (
    <>
      <div className="settings-content-header">
        <div>
          <h2>任务调度</h2>
          <p>统一观察自动调度、手动队列、执行进度与历史证据；现阶段仅保留盘后计划的配置入口。</p>
        </div>
        <span className={`config-badge ${schedule.enabled && schedule.scheduler_running ? "ready" : ""}`}>
          {schedule.enabled
            ? schedule.scheduler_running
              ? "自动调度运行中"
              : "等待调度服务"
            : "自动同步已关闭"}
        </span>
      </div>

      <TaskControlCenter
        control={taskControl}
        scheduleTimes={schedule}
        message={taskControlMessage}
        actionCode={taskActionCode}
        actionMessage={taskActionMessage}
        workflowCode={workflowCode}
        workflowMessage={workflowMessage}
        onRunAction={(action) => void runTaskAction(action)}
        onRunWorkflow={(workflow) => void runWorkflow(workflow)}
      />

      <form className="settings-card automation-form" onSubmit={save}>
        <div className="automation-boundary">
          <strong>自动化边界</strong>
          <span>休市日不运行 · 午间{schedule.midday_time}轻量快照仅一次 · 盘后{schedule.primary_time}启动主链且最多两次尝试 · 龙虎榜18:00 · 盘后资金18:15 · 次晨两融08:45 · 全面禁止自动交易</span>
        </div>
        <div className="form-grid">
          <label className="toggle-setting full">
            <input
              type="checkbox"
              checked={schedule.enabled}
              onChange={(event) => setSchedule((current) => ({ ...current, enabled: event.target.checked }))}
            />
            <span><strong>启用交易日自动同步</strong><small>仅在交易日收盘后进入同步判断</small></span>
          </label>
          <label className="toggle-setting">
            <input
              type="checkbox"
              checked={schedule.midday_enabled}
              onChange={(event) => setSchedule((current) => ({ ...current, midday_enabled: event.target.checked }))}
            />
            <span><strong>启用午间轻量快照</strong><small>只刷新盘中参考层；失败不自动重试</small></span>
          </label>
          <div className="field">
            <label htmlFor="automation-midday-time">午间快照时间</label>
            <input
              id="automation-midday-time"
              name="midday_time"
              type="time"
              value={schedule.midday_time.slice(0, 5)}
              min="11:30"
              max="12:59"
              onChange={(event) => setSchedule((current) => ({ ...current, midday_time: event.target.value }))}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="automation-primary-time">首次执行时间</label>
            <input
              id="automation-primary-time"
              name="primary_time"
              type="time"
              value={schedule.primary_time.slice(0, 5)}
              onChange={(event) => setSchedule((current) => ({ ...current, primary_time: event.target.value }))}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="automation-retry-time">重试时间</label>
            <input
              id="automation-retry-time"
              name="retry_time"
              type="time"
              value={schedule.retry_time.slice(0, 5)}
              onChange={(event) => setSchedule((current) => ({ ...current, retry_time: event.target.value }))}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="automation-attempts">每日最多尝试</label>
            <select
              id="automation-attempts"
              name="max_attempts"
              value={schedule.max_attempts}
              onChange={(event) => setSchedule((current) => ({ ...current, max_attempts: Number(event.target.value) }))}
            >
              <option value="1">1次，不自动重试</option>
              <option value="2">2次，失败后有界重试</option>
            </select>
          </div>
          <label className="toggle-setting">
            <input
              type="checkbox"
              checked={schedule.advance_research}
              onChange={(event) => setSchedule((current) => ({ ...current, advance_research: event.target.checked }))}
            />
            <span><strong>验收后推进研究证据</strong><small>不调参、不重训、不启用自动交易</small></span>
          </label>
        </div>
        <div className="form-actions">
          <button className="primary-button" type="submit" disabled={state === "saving"}>
            {state === "saving" ? "保存中…" : "保存自动任务"}
          </button>
          <span className={`connection-result ${state}`}>{message}</span>
        </div>
        {schedule.last_error && <p className="automation-error">最近错误：{schedule.last_error}</p>}
        {schedule.midday_last_error && <p className="automation-error">午间快照调度错误：{schedule.midday_last_error}</p>}
        {schedule.evidence_last_error && <p className="automation-error">龙虎榜调度错误：{schedule.evidence_last_error}</p>}
      </form>
    </>
  );
}
