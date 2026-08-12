from datetime import UTC, date, datetime
from uuid import uuid4

from app.task_control_service import _classify_run, load_task_control_state


class _Result:
    def __init__(self, *, one=None, many=None):
        self._one = one
        self._many = many or []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many


class _Connection:
    def execute(self, sql, params=None):
        if "from sync_job job" in sql:
            return _Result(
                many=[
                    {
                        "id": uuid4(),
                        "job_type": "market_evidence_sync",
                        "status": "succeeded",
                        "parameters": {
                            "trigger": "automatic",
                            "schedule_attempt": 1,
                            "start_date": "2026-08-04",
                            "end_date": "2026-08-04",
                            "datasets": ["dragon_tiger"],
                        },
                        "error_message": None,
                        "requested_at": datetime(2026, 8, 4, 10, tzinfo=UTC),
                        "started_at": datetime(2026, 8, 4, 10, 1, tzinfo=UTC),
                        "completed_at": datetime(2026, 8, 4, 10, 2, tzinfo=UTC),
                        "duration_seconds": 60,
                        "batch_count": 2,
                        "row_count": 100,
                        "accepted_count": 98,
                        "rejected_count": 2,
                    }
                ]
            )
        if "with latest as" in sql:
            return _Result(
                one={
                    "stale_running": 0,
                    "unresolved_latest_failures": 0,
                    "unresolved_latest_types": [],
                }
            )
        if "as authority_date" in sql:
            return _Result(
                one={
                    "authority_date": date(2026, 8, 3),
                    "previous_open_date": date(2026, 8, 3),
                    "moneyflow_date": date(2026, 7, 31),
                    "industry_moneyflow_date": date(2026, 7, 31),
                    "concept_moneyflow_date": date(2026, 7, 31),
                    "margin_date": date(2026, 7, 30),
                    "index_reference_date": date(2026, 7, 25),
                    "concept_reference_date": date(2026, 7, 25),
                    "capital_running": False,
                    "margin_running": False,
                    "linkage_running": False,
                }
            )
        return _Result(
            one={
                "queued": 1,
                "running": 0,
                "today_succeeded": 3,
                "today_attention": 1,
                "recent_24h": 5,
            }
        )


def test_task_control_state_aggregates_existing_planes_without_mutation() -> None:
    state = load_task_control_state(
        _Connection(),
        worker={
            "status": "healthy",
            "state": "idle",
            "pid": 123,
            "job_id": None,
            "heartbeat_at": datetime(2026, 8, 4, 10, tzinfo=UTC),
        },
        automation={
            "enabled": True,
            "scheduler_running": True,
            "primary_time": "17:30",
            "retry_time": "19:00",
            "last_decision": "等待收盘后首次执行",
            "evidence_last_decision": "等待18:00龙虎榜盘后首次同步",
            "reference_last_decision": "今日不是本周最后一个开放交易日",
        },
        intraday={
            "scheduler_running": True,
            "last_decision": "非盘中采集时段，保留收盘权威层",
        },
    )
    assert state["read_only"] is False
    assert state["summary"]["queued_jobs"] == 1
    assert state["summary"]["operational_usable"] == 1
    assert state["summary"]["operational_degraded"] == 0
    assert state["summary"]["operational_blocked"] == 0
    assert len(state["schedulers"]) == 8
    assert len(state["catalog"]) == 13
    assert len(state["refresh_policies"]) == 6
    assert state["refresh_policies"][1]["source_refresh_seconds"] == 60
    assert state["recent_runs"][0]["name"] == "龙虎榜与席位同步"
    assert state["recent_runs"][0]["trigger_type"] == "automatic"
    assert state["recent_runs"][0]["accepted_count"] == 98
    assert state["recent_runs"][0]["operational_status"] == "usable"
    assert state["recent_runs"][0]["business_usable"] is True
    assert state["recent_runs"][0]["latest_for_scope"] is True
    assert state["phase2_readiness"]["ready"] is False
    assert state["phase2_readiness"]["passed_count"] == 3
    assert state["phase2_readiness"]["observation_days"] == 0
    assert state["phase2_readiness"]["items"][-1]["status"] == "waiting"
    assert len(state["manual_actions"]) == 3
    assert len(state["daily_workflows"]) == 2
    assert state["manual_actions"][0]["state"] == "ready"
    assert state["manual_actions"][1]["target_date"] == date(2026, 8, 3)
    assert "受控" in state["evidence_boundary"]


def test_task_control_business_status_separates_recovery_from_current_blocker() -> None:
    assert _classify_run(
        status="failed",
        accepted_count=0,
        latest_for_scope=False,
        latest_scope_status="succeeded",
        latest_scope_accepted_count=100,
    ) == ("superseded", "已被后续可用结果覆盖", False)
    assert _classify_run(
        status="partial",
        accepted_count=120,
        latest_for_scope=True,
        latest_scope_status="partial",
        latest_scope_accepted_count=120,
    ) == ("usable_with_gaps", "可用但有缺口", True)
    assert _classify_run(
        status="failed",
        accepted_count=0,
        latest_for_scope=True,
        latest_scope_status="failed",
        latest_scope_accepted_count=0,
    ) == ("blocked", "当前阻断", False)
