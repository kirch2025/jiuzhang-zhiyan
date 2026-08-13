from datetime import UTC, datetime, timedelta

from app.automation_scheduler import (
    capital_schedule_window,
    cross_asset_reference_schedule_decision,
    dragon_tiger_schedule_decision,
    evidence_schedule_decision,
    schedule_decision,
)
from app.schemas import AutomationScheduleInput


def config() -> AutomationScheduleInput:
    return AutomationScheduleInput(
        enabled=True,
        primary_time="15:30",
        retry_time="17:30",
        max_attempts=2,
        advance_research=True,
    )


def test_waits_until_post_close_window() -> None:
    action, reason, attempt, next_check = schedule_decision(
        now=datetime(2026, 8, 3, 15, 0, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )

    assert action == "wait"
    assert reason == "等待收盘后首次执行"
    assert attempt is None
    assert next_check is not None


def test_skips_closed_day_and_completed_target() -> None:
    closed = schedule_decision(
        now=datetime(2026, 8, 2, 18, 0, tzinfo=UTC),
        config=config(),
        today_is_open=False,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )
    complete = schedule_decision(
        now=datetime(2026, 8, 3, 18, 0, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=True,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )

    assert closed[:3] == ("skip", "今日不是开放交易日，自动任务跳过", None)
    assert complete[:3] == ("skip", "今日权威数据与研究证据已完成", None)


def test_runs_primary_once_and_waits_for_retry_window() -> None:
    primary = schedule_decision(
        now=datetime(2026, 8, 3, 18, 0, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )
    waiting = schedule_decision(
        now=datetime(2026, 8, 3, 18, 15, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=1,
        last_automatic_completed_at=datetime(2026, 8, 3, 18, 5, tzinfo=UTC),
    )

    assert primary[:3] == (
        "run",
        "创建收盘后权威数据同步与研究推进任务",
        1,
    )
    assert waiting[0] == "wait"
    assert waiting[2] is None


def test_tomorrow_post_close_windows_remain_bounded_and_reachable() -> None:
    """Regression guard for the 2026-08-13 production schedule."""

    foundation = schedule_decision(
        now=datetime(2026, 8, 13, 15, 30, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )
    capital = evidence_schedule_decision(
        now=datetime(2026, 8, 13, 18, 15, tzinfo=UTC),
        enabled=True,
        calendar_ready=True,
        dependency_ready=True,
        primary=datetime.strptime("18:15", "%H:%M").time(),
        retry=datetime.strptime("19:15", "%H:%M").time(),
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
        label="盘后资金证据同步",
        calendar_skip_reason="休市跳过",
        dependency_wait_reason="等待权威日线",
    )
    dragon = dragon_tiger_schedule_decision(
        now=datetime(2026, 8, 13, 18, 0, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )

    assert foundation[:3] == (
        "run",
        "创建收盘后权威数据同步与研究推进任务",
        1,
    )
    assert capital[0] == "run" and capital[2] == 1
    assert dragon[0] == "run" and dragon[2] == 1


def test_retry_is_bounded_and_has_cooldown() -> None:
    cooldown = schedule_decision(
        now=datetime(2026, 8, 3, 19, 5, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=1,
        last_automatic_completed_at=datetime(2026, 8, 3, 18, 50, tzinfo=UTC),
    )
    retry = schedule_decision(
        now=datetime(2026, 8, 3, 19, 25, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=1,
        last_automatic_completed_at=datetime(2026, 8, 3, 18, 50, tzinfo=UTC),
    )
    exhausted = schedule_decision(
        now=datetime(2026, 8, 3, 20, 0, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=2,
        last_automatic_completed_at=datetime.now(UTC) - timedelta(hours=1),
    )

    assert cooldown[0] == "wait"
    assert retry[:3] == (
        "run",
        "创建收盘后权威数据同步与研究推进任务",
        2,
    )
    assert exhausted[:3] == (
        "skip",
        "今日自动尝试已达硬上限，等待人工处置",
        None,
    )


def test_active_job_blocks_duplicate_creation() -> None:
    decision = schedule_decision(
        now=datetime(2026, 8, 3, 18, 0, tzinfo=UTC),
        config=config(),
        today_is_open=True,
        target_succeeded=False,
        active_count=1,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )

    assert decision[:3] == (
        "wait",
        "已有基础同步任务运行，禁止重复创建",
        None,
    )


def test_secondary_evidence_waits_for_dependency_and_is_bounded() -> None:
    waiting = evidence_schedule_decision(
        now=datetime(2026, 8, 3, 18, 15, tzinfo=UTC),
        enabled=True,
        calendar_ready=True,
        dependency_ready=False,
        primary=datetime.strptime("18:15", "%H:%M").time(),
        retry=datetime.strptime("19:15", "%H:%M").time(),
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
        label="盘后资金证据同步",
        calendar_skip_reason="休市跳过",
        dependency_wait_reason="等待权威日线",
    )
    exhausted = evidence_schedule_decision(
        now=datetime(2026, 8, 3, 20, 0, tzinfo=UTC),
        enabled=True,
        calendar_ready=True,
        dependency_ready=True,
        primary=datetime.strptime("18:15", "%H:%M").time(),
        retry=datetime.strptime("19:15", "%H:%M").time(),
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=2,
        last_automatic_completed_at=None,
        label="盘后资金证据同步",
        calendar_skip_reason="休市跳过",
        dependency_wait_reason="等待权威日线",
    )
    assert waiting[:3] == ("wait", "等待权威日线", None)
    assert exhausted[:3] == (
        "skip",
        "盘后资金证据同步自动尝试已达2次硬上限",
        None,
    )


def test_capital_schedule_uses_next_morning_window_for_missed_close() -> None:
    primary, retry, label = capital_schedule_window(
        now=datetime(2026, 8, 4, 10, 0, tzinfo=UTC),
        target_trade_date=datetime(2026, 8, 3, tzinfo=UTC).date(),
    )

    assert primary.strftime("%H:%M") == "08:45"
    assert retry.strftime("%H:%M") == "09:20"
    assert label == "盘后资金证据次晨追补"


def test_dragon_tiger_waits_for_1800_and_runs_once() -> None:
    waiting = dragon_tiger_schedule_decision(
        now=datetime(2026, 8, 3, 17, 45, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )
    primary = dragon_tiger_schedule_decision(
        now=datetime(2026, 8, 3, 18, 0, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )

    assert waiting[0] == "wait"
    assert waiting[3] is not None
    assert primary[:3] == (
        "run",
        "创建当日龙虎榜与席位盘后同步任务",
        1,
    )


def test_dragon_tiger_retry_is_bounded_at_two_attempts() -> None:
    retry = dragon_tiger_schedule_decision(
        now=datetime(2026, 8, 3, 19, 0, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=1,
        last_automatic_completed_at=datetime(2026, 8, 3, 18, 0, tzinfo=UTC),
    )
    exhausted = dragon_tiger_schedule_decision(
        now=datetime(2026, 8, 3, 20, 0, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=2,
        last_automatic_completed_at=datetime(2026, 8, 3, 19, 0, tzinfo=UTC),
    )

    assert retry[:3] == (
        "run",
        "创建当日龙虎榜与席位盘后同步任务",
        2,
    )
    assert exhausted[:3] == (
        "skip",
        "今日龙虎榜自动尝试已达2次硬上限",
        None,
    )


def test_cross_asset_reference_runs_only_at_week_close() -> None:
    ordinary_open_day = cross_asset_reference_schedule_decision(
        now=datetime(2026, 8, 6, 19, 30, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        is_week_close=False,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )
    week_close = cross_asset_reference_schedule_decision(
        now=datetime(2026, 8, 7, 19, 15, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        is_week_close=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=0,
        last_automatic_completed_at=None,
    )
    assert ordinary_open_day[:3] == (
        "skip",
        "今日不是本周最后一个开放交易日",
        None,
    )
    assert week_close[:3] == (
        "run",
        "创建跨市场目录周度稳定性观察任务",
        1,
    )


def test_cross_asset_reference_retry_is_bounded() -> None:
    retry = cross_asset_reference_schedule_decision(
        now=datetime(2026, 8, 7, 20, 0, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        is_week_close=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=1,
        last_automatic_completed_at=datetime(2026, 8, 7, 19, 15, tzinfo=UTC),
    )
    exhausted = cross_asset_reference_schedule_decision(
        now=datetime(2026, 8, 7, 20, 30, tzinfo=UTC),
        enabled=True,
        today_is_open=True,
        is_week_close=True,
        target_succeeded=False,
        active_count=0,
        automatic_attempt_count=2,
        last_automatic_completed_at=datetime(2026, 8, 7, 19, 15, tzinfo=UTC),
    )
    assert retry[:3] == (
        "run",
        "创建跨市场目录周度稳定性观察任务",
        2,
    )
    assert exhausted[:3] == (
        "skip",
        "本周目录观察自动尝试已达2次硬上限",
        None,
    )
