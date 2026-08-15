from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from .runtime_policy import RUNTIME_REFRESH_POLICIES

TASK_CATALOG: tuple[dict[str, str], ...] = (
    {
        "code": "workflow.midday-snapshot",
        "name": "午间轻量快照",
        "category": "日内工作流",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化父任务",
        "migration_state": "已统一",
    },
    {
        "code": "workflow.post-close-closeout",
        "name": "盘后完整收口",
        "category": "盘后工作流",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化父任务",
        "migration_state": "已统一",
    },
    {
        "code": "data.foundation.daily-close",
        "name": "交易日盘后基础同步",
        "category": "数据采集",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.market-evidence.dragon-tiger",
        "name": "龙虎榜盘后同步",
        "category": "市场证据",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.market-evidence.capital-close",
        "name": "盘后资金证据同步",
        "category": "市场证据",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.market-evidence.margin-next-morning",
        "name": "次晨两融证据同步",
        "category": "市场证据",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.market-evidence.linkage-reference",
        "name": "指数与概念关联参考刷新",
        "category": "关联参考",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.cross-asset.reference-weekly",
        "name": "跨市场目录周度观察",
        "category": "跨资产证据",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "market.intraday-shadow",
        "name": "盘中市场参考采集",
        "category": "盘中观察",
        "trigger_modes": "自动",
        "execution_plane": "API进程内调度",
        "migration_state": "仅纳入观察",
    },
    {
        "code": "data.daily-backfill",
        "name": "历史日线回补",
        "category": "数据修复",
        "trigger_modes": "手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.reference-backfill",
        "name": "参考数据回补",
        "category": "数据修复",
        "trigger_modes": "手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "data.dividend-backfill",
        "name": "分红与公司行动回补",
        "category": "事件证据",
        "trigger_modes": "手动",
        "execution_plane": "PostgreSQL持久化队列",
        "migration_state": "已统一",
    },
    {
        "code": "research.factor-model-chain",
        "name": "挑战模型训练与绩效评估",
        "category": "研究计算",
        "trigger_modes": "自动 / 手动",
        "execution_plane": "PostgreSQL持久化队列 + 独立工作进程",
        "migration_state": "已统一",
    },
)


def _schedule_state(*, enabled: bool, running: bool, error: Any) -> str:
    if error:
        return "error"
    if not enabled:
        return "disabled"
    return "active" if running else "waiting"


def _run_name(job_type: str, parameters: dict[str, Any]) -> str:
    datasets = {str(item) for item in parameters.get("datasets") or []}
    if job_type == "daily_workflow":
        return (
            "午间轻量快照"
            if parameters.get("workflow_type") == "midday_snapshot"
            else "盘后完整收口"
        )
    if job_type == "foundation_sync":
        return "基础数据同步与研究推进"
    if job_type == "model_research_challenge":
        return "LightGBM / XGBoost挑战与绩效评估"
    if job_type == "model_research_inference":
        return "LightGBM / XGBoost最新因子日推理"
    if job_type == "model_friday_ai_review":
        return "周五三模型共识池AI二次复核"
    if job_type == "daily_backfill":
        return "历史日线回补"
    if job_type == "reference_backfill":
        return "参考数据回补"
    if job_type == "dividend_backfill":
        return "分红与公司行动回补"
    if "dragon_tiger" in datasets:
        return "龙虎榜与席位同步"
    if {"moneyflow", "industry_moneyflow", "concept_moneyflow"}.issubset(datasets):
        return "盘后资金证据同步"
    if datasets == {"margin_detail"}:
        return "次晨两融证据同步"
    if {"index_weight", "concept_membership"}.issubset(datasets):
        return "指数与概念关联参考刷新"
    if "cross_asset_phase2" in datasets:
        return "跨市场目录稳定性观察"
    if "cross_asset_phase1" in datasets:
        return "场内基金与宏观证据同步"
    if job_type == "market_evidence_sync":
        return "市场证据同步"
    return job_type


def _run_scope(parameters: dict[str, Any]) -> str:
    start = parameters.get("start_date")
    end = parameters.get("end_date")
    trade_date = parameters.get("daily_trade_date") or parameters.get("target_trade_date")
    date_scope = str(trade_date or end or start or "未声明日期")
    if start and end and start != end:
        date_scope = f"{start} — {end}"
    datasets = [str(item) for item in parameters.get("datasets") or []]
    if datasets:
        return f"{date_scope} · {' / '.join(datasets[:3])}"
    return date_scope


def _run_operational_key(
    job_type: str, parameters: dict[str, Any]
) -> tuple[str, str, str, str]:
    datasets = ",".join(sorted(str(item) for item in parameters.get("datasets") or []))
    workflow_date = parameters.get("target_trade_date")
    start = str(
        parameters.get("start_date")
        or parameters.get("daily_trade_date")
        or workflow_date
        or ""
    )
    end = str(
        parameters.get("end_date")
        or parameters.get("daily_trade_date")
        or workflow_date
        or ""
    )
    return job_type, datasets, start, end


def _classify_run(
    *,
    status: str,
    accepted_count: int,
    latest_for_scope: bool,
    latest_scope_status: str,
    latest_scope_accepted_count: int,
) -> tuple[str, str, bool]:
    if status in {"queued", "running"}:
        return "in_progress", "执行中", False
    latest_scope_usable = latest_scope_status == "succeeded" or (
        latest_scope_status == "partial" and latest_scope_accepted_count > 0
    )
    if not latest_for_scope and latest_scope_usable and status in {"partial", "failed"}:
        return "superseded", "已被后续可用结果覆盖", False
    if status == "succeeded":
        return "usable", "最终可用", True
    if status == "partial" and accepted_count > 0:
        return "usable_with_gaps", "可用但有缺口", True
    return "blocked", "当前阻断", False


def load_task_control_state(
    connection: psycopg.Connection[dict[str, Any]],
    *,
    worker: dict[str, Any],
    automation: dict[str, Any],
    intraday: dict[str, Any],
) -> dict[str, Any]:
    counts = connection.execute(
        """
        select count(*) filter (where status='queued')::integer as queued,
               count(*) filter (where status='running')::integer as running,
               count(*) filter (
                   where status='succeeded'
                     and (completed_at at time zone 'Asia/Shanghai')::date =
                         (clock_timestamp() at time zone 'Asia/Shanghai')::date
               )::integer as today_succeeded,
               count(*) filter (
                   where status in ('failed', 'partial')
                     and (completed_at at time zone 'Asia/Shanghai')::date =
                         (clock_timestamp() at time zone 'Asia/Shanghai')::date
               )::integer as today_attention,
               count(*) filter (
                   where requested_at >= clock_timestamp() - interval '24 hours'
               )::integer as recent_24h
        from sync_job
        """
    ).fetchone() or {}
    rows = connection.execute(
        """
        select job.id, job.job_type, job.status, job.parameters, job.result,
               job.error_message, job.requested_at, job.started_at,
               job.completed_at,
               extract(epoch from (
                   coalesce(job.completed_at, clock_timestamp()) -
                   coalesce(job.started_at, job.requested_at)
               ))::integer as duration_seconds,
               coalesce(batch.batch_count, 0)::integer as batch_count,
               coalesce(batch.row_count, 0)::bigint as row_count,
               coalesce(batch.accepted_count, 0)::bigint as accepted_count,
               coalesce(batch.rejected_count, 0)::bigint as rejected_count
        from sync_job job
        left join lateral (
            select count(*) as batch_count,
                   sum(row_count) as row_count,
                   sum(accepted_count) as accepted_count,
                   sum(rejected_count) as rejected_count
            from data_batch where job_id=job.id
        ) batch on true
        order by job.requested_at desc, job.id desc
        limit 16
        """
    ).fetchall()
    stability = connection.execute(
        """
        with latest as (
            select distinct on (job_type) job_type, status
            from sync_job
            where status in ('succeeded', 'partial', 'failed')
              and requested_at >= clock_timestamp() - interval '24 hours'
            order by job_type, requested_at desc, id desc
        )
        select (
                   select count(*)::integer
                   from sync_job
                   where status='running'
                     and coalesce(started_at, requested_at) <
                         clock_timestamp() - interval '1 hour'
               ) as stale_running,
               count(*) filter (where status='failed')::integer
                   as unresolved_latest_failures,
               coalesce(
                   array_agg(job_type order by job_type)
                       filter (where status='failed'),
                   array[]::text[]
               ) as unresolved_latest_types
        from latest
        """
    ).fetchone() or {}
    automatic_days = connection.execute(
        """
        select observed.trade_date, observed.status, observed.completed_at
        from (
            select distinct on (parameters->>'daily_trade_date')
                   parameters->>'daily_trade_date' as trade_date,
                   status,
                   completed_at,
                   requested_at,
                   id
            from sync_job
            where job_type='foundation_sync'
              and parameters->>'trigger'='automatic'
              and parameters->>'daily_trade_date' is not null
              and status in ('succeeded', 'partial', 'failed')
            order by parameters->>'daily_trade_date' desc,
                     requested_at desc,
                     id desc
        ) observed
        order by observed.trade_date desc
        limit 3
        """
    ).fetchall()
    evidence_freshness = connection.execute(
        """
        select
            (select max(trade_date) from daily_bar) as authority_date,
            (select max(cal_date) from trade_calendar
             where is_open
               and cal_date < (clock_timestamp() at time zone 'Asia/Shanghai')::date)
                as previous_open_date,
            exists(select 1 from trade_calendar
                   where cal_date=(clock_timestamp() at time zone 'Asia/Shanghai')::date
                     and is_open) as today_is_open,
            (select max(cal_date) from trade_calendar
             where is_open
               and cal_date <= (clock_timestamp() at time zone 'Asia/Shanghai')::date)
                as latest_open_date,
            (select max(trade_date) from security_moneyflow_daily) as moneyflow_date,
            (select max(trade_date) from market_industry_moneyflow_daily)
                as industry_moneyflow_date,
            (select max(trade_date) from market_concept_moneyflow_daily)
                as concept_moneyflow_date,
            (select max(trade_date) from security_margin_daily) as margin_date,
            (select max(requested_end) from data_batch
             where dataset='index_constituent_weight' and status='succeeded')
                as index_reference_date,
            (select max(requested_end) from data_batch
             where dataset='market_concept_membership' and status='succeeded')
                as concept_reference_date,
            exists(
                select 1 from sync_job
                where job_type='market_evidence_sync'
                  and status in ('queued', 'running')
                  and parameters->'datasets' ? 'moneyflow'
            ) as capital_running,
            exists(
                select 1 from sync_job
                where job_type='market_evidence_sync'
                  and status in ('queued', 'running')
                  and parameters->'datasets' ? 'margin_detail'
            ) as margin_running,
            exists(
                select 1 from sync_job
                where job_type='market_evidence_sync'
                  and status in ('queued', 'running')
                  and parameters->'datasets' ? 'index_weight'
                  and parameters->'datasets' ? 'concept_membership'
            ) as linkage_running
        """
    ).fetchone() or {}
    workflow_rows = connection.execute(
        """
        select distinct on (parameters->>'workflow_type')
               id, status, parameters, result, error_message,
               requested_at, started_at, completed_at
        from sync_job
        where job_type='daily_workflow'
          and requested_at >= clock_timestamp() - interval '14 days'
        order by parameters->>'workflow_type', requested_at desc, id desc
        """
    ).fetchall()
    latest_by_scope: dict[tuple[str, str, str, str], tuple[str, int]] = {}
    for row in rows:
        parameters = dict(row.get("parameters") or {})
        key = _run_operational_key(str(row["job_type"]), parameters)
        latest_by_scope.setdefault(
            key, (str(row["status"]), int(row["accepted_count"] or 0))
        )

    seen_scopes: set[tuple[str, str, str, str]] = set()
    recent_runs: list[dict[str, Any]] = []
    for row in rows:
        parameters = dict(row.get("parameters") or {})
        key = _run_operational_key(str(row["job_type"]), parameters)
        latest_for_scope = key not in seen_scopes
        seen_scopes.add(key)
        accepted_count = int(row["accepted_count"] or 0)
        latest_scope_status, latest_scope_accepted_count = latest_by_scope[key]
        operational_status, operational_label, business_usable = _classify_run(
            status=str(row["status"]),
            accepted_count=accepted_count,
            latest_for_scope=latest_for_scope,
            latest_scope_status=latest_scope_status,
            latest_scope_accepted_count=latest_scope_accepted_count,
        )
        workflow_state = str((row.get("result") or {}).get("workflow_state") or "")
        if str(row["job_type"]) == "daily_workflow" and workflow_state == "waiting_source":
            operational_status = "in_progress"
            operational_label = "等待供应商"
            business_usable = False
        recent_runs.append(
            {
                "id": row["id"],
                "job_type": row["job_type"],
                "name": _run_name(str(row["job_type"]), parameters),
                "status": row["status"],
                "trigger_type": str(parameters.get("trigger") or "manual"),
                "scope": _run_scope(parameters),
                "schedule_attempt": parameters.get("schedule_attempt"),
                "requested_at": row["requested_at"],
                "started_at": row["started_at"],
                "completed_at": row["completed_at"],
                "duration_seconds": max(0, int(row["duration_seconds"] or 0)),
                "batch_count": int(row["batch_count"] or 0),
                "row_count": int(row["row_count"] or 0),
                "accepted_count": accepted_count,
                "rejected_count": int(row["rejected_count"] or 0),
                "error_summary": (
                    str(row["error_message"])[:240]
                    if row.get("error_message")
                    else None
                ),
                "operational_status": operational_status,
                "operational_label": operational_label,
                "business_usable": business_usable,
                "latest_for_scope": latest_for_scope,
            }
        )

    latest_operational = [item for item in recent_runs if item["latest_for_scope"]]
    operational_usable = sum(
        1 for item in latest_operational if item["operational_status"] == "usable"
    )
    operational_degraded = sum(
        1
        for item in latest_operational
        if item["operational_status"] == "usable_with_gaps"
    )
    operational_blocked = sum(
        1 for item in latest_operational if item["operational_status"] == "blocked"
    )

    automation_enabled = bool(automation.get("enabled"))
    scheduler_running = bool(automation.get("scheduler_running"))
    scheduler_items = [
        {
            "code": "midday-snapshot",
            "name": "午间轻量快照",
            "schedule": (
                f"开放交易日 {automation.get('midday_time', '11:35')}；"
                "仅一次，不做午间重试"
            ),
            "enabled": automation_enabled and bool(automation.get("midday_enabled", True)),
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled and bool(automation.get("midday_enabled", True)),
                running=scheduler_running,
                error=automation.get("midday_last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("midday_next_check_at"),
            "last_decision": automation.get("midday_last_decision"),
            "last_error": automation.get("midday_last_error"),
        },
        {
            "code": "daily-close",
            "name": "交易日盘后完整收口",
            "schedule": (
                f"交易日 {automation.get('primary_time', '15:30')}；"
                f"{automation.get('retry_time', '17:30')} 有界补偿"
            ),
            "enabled": automation_enabled,
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled,
                running=scheduler_running,
                error=automation.get("last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("next_check_at"),
            "last_decision": automation.get("last_decision"),
            "last_error": automation.get("last_error"),
        },
        {
            "code": "dragon-tiger",
            "name": "龙虎榜盘后同步",
            "schedule": "开放交易日 18:00；19:00最多补偿一次",
            "enabled": automation_enabled,
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled,
                running=scheduler_running,
                error=automation.get("evidence_last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("evidence_next_check_at"),
            "last_decision": automation.get("evidence_last_decision"),
            "last_error": automation.get("evidence_last_error"),
        },
        {
            "code": "capital-close",
            "name": "盘后资金证据同步",
            "schedule": "开放交易日 18:15；19:15最多补偿一次",
            "enabled": automation_enabled,
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled,
                running=scheduler_running,
                error=automation.get("capital_last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("capital_next_check_at"),
            "last_decision": automation.get("capital_last_decision"),
            "last_error": automation.get("capital_last_error"),
        },
        {
            "code": "margin-next-morning",
            "name": "次晨两融证据同步",
            "schedule": "下一开放交易日 08:45；09:20最多补偿一次",
            "enabled": automation_enabled,
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled,
                running=scheduler_running,
                error=automation.get("margin_last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("margin_next_check_at"),
            "last_decision": automation.get("margin_last_decision"),
            "last_error": automation.get("margin_last_error"),
        },
        {
            "code": "linkage-reference",
            "name": "指数权重与概念成分刷新",
            "schedule": "每周最后开放交易日 19:30；20:15有界补偿",
            "enabled": automation_enabled,
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled,
                running=scheduler_running,
                error=automation.get("linkage_last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("linkage_next_check_at"),
            "last_decision": automation.get("linkage_last_decision"),
            "last_error": automation.get("linkage_last_error"),
        },
        {
            "code": "cross-asset-reference",
            "name": "跨市场目录周度观察",
            "schedule": "每周最后开放交易日 19:15；20:00最多补偿一次",
            "enabled": automation_enabled,
            "running": scheduler_running,
            "state": _schedule_state(
                enabled=automation_enabled,
                running=scheduler_running,
                error=automation.get("reference_last_error"),
            ),
            "last_check_at": automation.get("last_check_at"),
            "next_check_at": automation.get("reference_next_check_at"),
            "last_decision": automation.get("reference_last_decision"),
            "last_error": automation.get("reference_last_error"),
        },
        {
            "code": "intraday-shadow",
            "name": "盘中市场参考采集",
            "schedule": "开放交易日 09:30–11:30 / 13:00–15:00；60秒观察",
            "enabled": True,
            "running": bool(intraday.get("scheduler_running")),
            "state": _schedule_state(
                enabled=True,
                running=bool(intraday.get("scheduler_running")),
                error=intraday.get("last_error"),
            ),
            "last_check_at": intraday.get("last_check_at"),
            "next_check_at": None,
            "last_decision": intraday.get("last_decision"),
            "last_error": intraday.get("last_error"),
        },
    ]
    worker_state = {
        **worker,
        "queued_jobs": int(counts.get("queued") or 0),
        "running_jobs": int(counts.get("running") or 0),
    }
    observation_days = len(automatic_days)
    automatic_success_days = sum(
        1 for item in automatic_days if item.get("status") == "succeeded"
    )
    if observation_days < 3:
        automatic_status = "waiting"
        automatic_evidence = (
            f"已观察 {observation_days}/3 个交易日；"
            f"其中权威成功 {automatic_success_days} 日"
        )
    elif automatic_success_days == 3:
        automatic_status = "passed"
        automatic_evidence = "最近3个交易日自动盘后主链均权威成功"
    else:
        automatic_status = "blocked"
        automatic_evidence = (
            f"最近3个观察日仅 {automatic_success_days} 日权威成功，"
            "存在部分完成或失败"
        )
    stale_running = int(stability.get("stale_running") or 0)
    unresolved_failures = int(stability.get("unresolved_latest_failures") or 0)
    unresolved_types = [
        str(item) for item in (stability.get("unresolved_latest_types") or [])
    ]
    readiness_items = [
        {
            "code": "worker-heartbeat",
            "name": "Worker心跳",
            "status": "passed" if worker.get("status") == "healthy" else "blocked",
            "evidence": (
                "心跳健康，领取器可用"
                if worker.get("status") == "healthy"
                else f"当前状态 {worker.get('status', 'unknown')}"
            ),
        },
        {
            "code": "stale-running",
            "name": "超时运行任务",
            "status": "passed" if stale_running == 0 else "blocked",
            "evidence": (
                "未发现运行超过1小时的任务"
                if stale_running == 0
                else f"发现 {stale_running} 个运行超过1小时的任务"
            ),
        },
        {
            "code": "latest-terminal",
            "name": "最近终态恢复",
            "status": "passed" if unresolved_failures == 0 else "blocked",
            "evidence": (
                "近24小时各任务类型最新终态无失败"
                if unresolved_failures == 0
                else (
                    f"仍有 {unresolved_failures} 类任务最新终态为失败："
                    f"{'、'.join(unresolved_types[:3])}"
                )
            ),
        },
        {
            "code": "automatic-observation",
            "name": "自动主链观察期",
            "status": automatic_status,
            "evidence": automatic_evidence,
        },
    ]
    passed_readiness = sum(
        1 for item in readiness_items if item["status"] == "passed"
    )
    phase2_ready = passed_readiness == len(readiness_items)
    authority_date = evidence_freshness.get("authority_date")
    previous_open_date = evidence_freshness.get("previous_open_date")
    capital_dates = [
        evidence_freshness.get("moneyflow_date"),
        evidence_freshness.get("industry_moneyflow_date"),
        evidence_freshness.get("concept_moneyflow_date"),
    ]
    capital_running = bool(evidence_freshness.get("capital_running"))
    capital_current = bool(
        authority_date and all(item == authority_date for item in capital_dates)
    )
    margin_running = bool(evidence_freshness.get("margin_running"))
    margin_date = evidence_freshness.get("margin_date")
    margin_current = bool(previous_open_date and margin_date == previous_open_date)
    linkage_running = bool(evidence_freshness.get("linkage_running"))
    linkage_dates = [
        evidence_freshness.get("index_reference_date"),
        evidence_freshness.get("concept_reference_date"),
    ]
    linkage_current = bool(
        authority_date
        and all(
            item is not None and (authority_date - item).days <= 10
            for item in linkage_dates
        )
    )

    shanghai_now = datetime.now(ZoneInfo("Asia/Shanghai"))
    today = shanghai_now.date()
    local_time = shanghai_now.timetz().replace(tzinfo=None)
    today_is_open = bool(evidence_freshness.get("today_is_open"))
    latest_open_date = evidence_freshness.get("latest_open_date")
    workflow_by_type = {
        str((row.get("parameters") or {}).get("workflow_type")): row
        for row in workflow_rows
    }

    def workflow_item(
        workflow_type: str,
        *,
        name: str,
        description: str,
        target_date: date | None,
        available: bool,
        availability_boundary: str,
    ) -> dict[str, Any]:
        row = workflow_by_type.get(workflow_type)
        row_target = str((row.get("parameters") or {}).get("target_trade_date")) if row else ""
        if row is None or row_target != str(target_date):
            return {
                "code": workflow_type,
                "name": name,
                "description": description,
                "target_date": target_date,
                "status": "ready" if available else "unavailable",
                "progress_percent": 0,
                "stage": "ready" if available else "outside_window",
                "message": "可以创建受控工作流" if available else availability_boundary,
                "enabled": available,
                "job_id": None,
                "trigger_type": None,
                "next_action_at": None,
                "updated_at": None,
                "checkpoints": [],
                "availability_boundary": availability_boundary,
            }
        result = dict(row.get("result") or {})
        raw_status = str(row["status"])
        workflow_state = str(result.get("workflow_state") or raw_status)
        status_map = {
            "queued": "queued",
            "running": "running",
            "waiting_source": "waiting_source",
            "succeeded": "succeeded",
            "partial": "partial",
            "failed": "failed",
        }
        state = status_map.get(workflow_state, status_map.get(raw_status, "failed"))
        next_action_raw = result.get("next_action_at")
        next_action_at = (
            datetime.fromisoformat(str(next_action_raw)) if next_action_raw else None
        )
        can_resume = bool(
            available
            and state in {"partial", "failed", "waiting_source"}
            and (
                state != "waiting_source"
                or next_action_at is None
                or shanghai_now >= next_action_at.astimezone(ZoneInfo("Asia/Shanghai"))
            )
        )
        return {
            "code": workflow_type,
            "name": name,
            "description": description,
            "target_date": target_date,
            "status": state,
            "progress_percent": int(result.get("progress_percent") or 0),
            "stage": str(result.get("stage") or raw_status),
            "message": str(result.get("message") or row.get("error_message") or "等待Worker执行"),
            "enabled": can_resume,
            "job_id": row["id"],
            "trigger_type": str((row.get("parameters") or {}).get("trigger") or "manual"),
            "next_action_at": next_action_at,
            "updated_at": (
                result.get("updated_at")
                or row.get("completed_at")
                or row.get("requested_at")
            ),
            "checkpoints": list(result.get("checkpoints") or []),
            "availability_boundary": availability_boundary,
        }

    midday_target = today if today_is_open else None
    midday_available = bool(
        midday_target is not None and time(11, 30) <= local_time < time(13, 0)
    )
    close_target = latest_open_date
    close_available = bool(
        close_target is not None
        and (close_target < today or (close_target == today and local_time >= time(15, 30)))
    )
    daily_workflows = [
        workflow_item(
            "midday_snapshot",
            name="午间轻量快照",
            description="冻结午间最后一笔合格全市场快照，更新驾驶舱、持仓与候选叠加观察。",
            target_date=midday_target,
            available=midday_available,
            availability_boundary="仅开放交易日11:30–13:00；不写权威日线、不训练模型、不改候选排名。",
        ),
        workflow_item(
            "post_close_closeout",
            name="盘后完整收口",
            description="同步权威日线与研究输入，并按供应商窗口对齐龙虎榜和资金证据。",
            target_date=close_target,
            available=close_available,
            availability_boundary="当日15:30后可启动基础收口；17:30只补核心缺口，18:00/18:15独立补齐龙虎榜与资金，次晨补两融。",
        ),
    ]

    def action_state(*, running: bool, current: bool, available: bool) -> str:
        if running:
            return "running"
        if current:
            return "up_to_date"
        return "ready" if available else "unavailable"

    manual_actions = [
        {
            "code": "capital-close",
            "name": "补齐盘后资金",
            "description": "个股、行业与概念资金流进入同一证据批次。",
            "target_date": authority_date,
            "datasets": ["moneyflow", "industry_moneyflow", "concept_moneyflow"],
            "state": action_state(
                running=capital_running,
                current=capital_current,
                available=authority_date is not None,
            ),
            "enabled": (
                authority_date is not None
                and not capital_running
                and not capital_current
            ),
            "evidence": (
                f"权威日线 {authority_date or '—'} · 资金层 "
                f"{min((item for item in capital_dates if item), default=None) or '—'}"
            ),
            "availability_boundary": "仅盘后证据；不冒充盘中主力资金。",
        },
        {
            "code": "margin-next-morning",
            "name": "补齐次晨两融",
            "description": "补齐上一开放交易日融资融券明细。",
            "target_date": previous_open_date,
            "datasets": ["margin_detail"],
            "state": action_state(
                running=margin_running,
                current=margin_current,
                available=previous_open_date is not None,
            ),
            "enabled": (
                previous_open_date is not None
                and not margin_running
                and not margin_current
            ),
            "evidence": f"目标 {previous_open_date or '—'} · 已有 {margin_date or '—'}",
            "availability_boundary": "供应商次晨可用；当日晚间缺失不判失败。",
        },
        {
            "code": "linkage-reference",
            "name": "刷新关联参考",
            "description": "刷新指数成分权重与同花顺概念成员关系。",
            "target_date": authority_date,
            "datasets": ["index_weight", "concept_membership"],
            "state": action_state(
                running=linkage_running,
                current=linkage_current,
                available=authority_date is not None,
            ),
            "enabled": (
                authority_date is not None
                and not linkage_running
                and not linkage_current
            ),
            "evidence": (
                f"指数 {linkage_dates[0] or '—'} · 概念 {linkage_dates[1] or '—'}"
            ),
            "availability_boundary": "同业行情按日线即时派生；低频成员关系按周刷新。",
        },
    ]
    return {
        "generated_at": datetime.now(UTC),
        "timezone": "Asia/Shanghai",
        "read_only": False,
        "worker": worker_state,
        "summary": {
            "scheduler_count": len(scheduler_items),
            "enabled_scheduler_count": sum(
                1 for item in scheduler_items if item["enabled"]
            ),
            "queued_jobs": int(counts.get("queued") or 0),
            "running_jobs": int(counts.get("running") or 0),
            "today_succeeded": int(counts.get("today_succeeded") or 0),
            "today_attention": int(counts.get("today_attention") or 0),
            "recent_24h": int(counts.get("recent_24h") or 0),
            "operational_usable": operational_usable,
            "operational_degraded": operational_degraded,
            "operational_blocked": operational_blocked,
        },
        "schedulers": scheduler_items,
        "catalog": list(TASK_CATALOG),
        "refresh_policies": [dict(item) for item in RUNTIME_REFRESH_POLICIES],
        "recent_runs": recent_runs,
        "daily_workflows": daily_workflows,
        "manual_actions": manual_actions,
        "phase2_readiness": {
            "ready": phase2_ready,
            "passed_count": passed_readiness,
            "total_count": len(readiness_items),
            "observation_days": observation_days,
            "required_observation_days": 3,
            "items": readiness_items,
            "conclusion": (
                "稳定性证据已满足二期设计评审条件；仍需独立完成权限、审计和幂等验收。"
                if phase2_ready
                else "继续只读观察；门禁未全部通过前不开放重跑、暂停或取消。"
            ),
        },
        "evidence_boundary": (
            "二期开放受控的幂等补齐入口；不开放强制重跑、运行中取消或伪造盘口。"
            "HARNESS继续独立管理服务生命周期。"
        ),
    }
