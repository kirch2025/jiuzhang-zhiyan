from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.daily_workflow_service import DailyWorkflowService
from app.schemas import AutomationScheduleInput, DailyWorkflowRequest, FoundationSyncRequest

ROOT = Path(__file__).resolve().parents[1]


def test_daily_workflow_has_database_level_active_idempotency_guard() -> None:
    migration = (
        ROOT / "migrations" / "0109_daily_workflow_active_uniqueness.sql"
    ).read_text(encoding="utf-8")

    assert "sync_job_daily_workflow_active_unique_idx" in migration
    assert "parameters->>'workflow_type'" in migration
    assert "parameters->>'target_trade_date'" in migration
    assert "status IN ('queued', 'running')" in migration


def test_midday_schedule_is_bounded_to_lunch_window() -> None:
    assert AutomationScheduleInput(midday_time="11:35").midday_time == "11:35"
    with pytest.raises(ValidationError, match="11:30至13:00"):
        AutomationScheduleInput(midday_time="13:00")


def test_automatic_midday_workflow_allows_only_one_attempt() -> None:
    request = DailyWorkflowRequest(
        workflow_type="midday_snapshot",
        target_trade_date=date.today(),
        trigger="automatic",
        schedule_attempt=1,
    )
    assert request.advance_research is True
    with pytest.raises(ValidationError, match="仅允许一次尝试"):
        DailyWorkflowRequest(
            workflow_type="midday_snapshot",
            target_trade_date=date.today(),
            trigger="automatic",
            schedule_attempt=2,
        )


def test_manual_post_close_workflow_never_carries_schedule_attempt() -> None:
    request = DailyWorkflowRequest(
        workflow_type="post_close_closeout",
        target_trade_date=date.today(),
        trigger="manual",
        advance_research=False,
    )
    assert request.schedule_attempt is None
    assert request.advance_research is False


def test_foundation_retry_datasets_are_explicit_and_unique() -> None:
    request = FoundationSyncRequest(
        daily_trade_date=date.today(),
        retry_datasets=["daily_basic", "adjustment_factor"],
    )
    assert request.retry_datasets == ["daily_basic", "adjustment_factor"]
    with pytest.raises(ValidationError, match="不得重复"):
        FoundationSyncRequest(
            daily_trade_date=date.today(),
            retry_datasets=["daily_basic", "daily_basic"],
        )


def test_post_close_partial_progress_uses_real_dataset_completion() -> None:
    progress = DailyWorkflowService._workflow_progress(
        [
            {"code": "calendar", "status": "succeeded"},
            {
                "code": "foundation",
                "status": "partial",
                "completion_percent": 10,
            },
            {"code": "dragon_tiger", "status": "succeeded"},
            {"code": "capital", "status": "failed", "completion_percent": 0},
        ]
    )
    assert progress == 24


def test_post_close_missing_summary_counts_failed_datasets() -> None:
    message = DailyWorkflowService._workflow_missing_summary(
        [
            {"failed_datasets": ["daily_basic", "adjustment_factor"]},
            {
                "failed_datasets": [
                    "security_moneyflow_daily",
                    "market_industry_moneyflow_daily",
                    "market_concept_moneyflow_daily",
                ]
            },
        ]
    )
    assert message == "仍有5个数据集缺口"


def test_post_close_workflow_trusts_runtime_network_without_preflight() -> None:
    source = __import__("inspect").getsource(DailyWorkflowService._run_post_close)
    assert "运行时直连放行" in source
    assert "_external_http_preflight" not in source
    assert "external_http_blocked" not in source
    assert "external_http_preflight_failed" not in source
    assert source.index("运行时直连放行") < source.index("_ensure_foundation")


def test_post_close_builds_weekly_industry_leader_top10_draft() -> None:
    source = __import__("inspect").getsource(DailyWorkflowService._run_post_close)
    assert '"industry_leader_top10_weekly_draft"' in source
    assert "IndustryLeaderObservationService" in source
    assert "ensure_weekly_draft" in source
    assert "request.advance_research" in source
