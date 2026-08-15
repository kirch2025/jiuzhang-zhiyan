import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from .system_settings_schemas import (
    AccessPolicyState as AccessPolicyState,
)
from .system_settings_schemas import (
    AiModelInput as AiModelInput,
)
from .system_settings_schemas import (
    AiModelState as AiModelState,
)
from .system_settings_schemas import (
    AutomationScheduleInput as AutomationScheduleInput,
)
from .system_settings_schemas import (
    AutomationScheduleState as AutomationScheduleState,
)
from .system_settings_schemas import (
    ConnectionTestResult as ConnectionTestResult,
)
from .system_settings_schemas import (
    CredentialTestResult as CredentialTestResult,
)
from .system_settings_schemas import (
    DatabaseConnectionInput as DatabaseConnectionInput,
)
from .system_settings_schemas import (
    DatabaseConnectionState as DatabaseConnectionState,
)
from .system_settings_schemas import (
    DataSourceName as DataSourceName,
)
from .system_settings_schemas import (
    DataSourcesInput as DataSourcesInput,
)
from .system_settings_schemas import (
    DataSourcesState as DataSourcesState,
)
from .system_settings_schemas import (
    HealthResult as HealthResult,
)
from .system_settings_schemas import (
    ReadinessResult as ReadinessResult,
)
from .system_settings_schemas import (
    SslMode as SslMode,
)
from .system_settings_schemas import (
    TdxConnectivityState as TdxConnectivityState,
)
from .system_settings_schemas import (
    default_data_source_priority as default_data_source_priority,
)


class TaskRunnerState(BaseModel):
    status: Literal["healthy", "stale", "offline"]
    state: str
    pid: int | None = None
    job_id: UUID | None = None
    heartbeat_at: datetime | None = None
    queued_jobs: int = 0
    running_jobs: int = 0


class TaskControlSummary(BaseModel):
    scheduler_count: int = 0
    enabled_scheduler_count: int = 0
    queued_jobs: int = 0
    running_jobs: int = 0
    today_succeeded: int = 0
    today_attention: int = 0
    recent_24h: int = 0
    operational_usable: int = 0
    operational_degraded: int = 0
    operational_blocked: int = 0


class TaskControlSchedulerItem(BaseModel):
    code: str
    name: str
    schedule: str
    enabled: bool
    running: bool
    state: Literal["active", "waiting", "disabled", "error"]
    last_check_at: datetime | None = None
    next_check_at: datetime | None = None
    last_decision: str | None = None
    last_error: str | None = None


class TaskControlCatalogItem(BaseModel):
    code: str
    name: str
    category: str
    trigger_modes: str
    execution_plane: str
    migration_state: str


class TaskControlRunItem(BaseModel):
    id: UUID
    job_type: str
    name: str
    status: Literal["queued", "running", "succeeded", "partial", "failed"]
    trigger_type: str
    scope: str
    schedule_attempt: int | None = None
    requested_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_seconds: int = 0
    batch_count: int = 0
    row_count: int = 0
    accepted_count: int = 0
    rejected_count: int = 0
    error_summary: str | None = None
    operational_status: Literal[
        "in_progress", "usable", "usable_with_gaps", "blocked", "superseded"
    ]
    operational_label: str
    business_usable: bool = False
    latest_for_scope: bool = False


class TaskControlRefreshPolicyItem(BaseModel):
    code: str
    name: str
    source: str
    source_refresh_seconds: int | None = None
    client_poll_seconds: int | None = None
    stale_after_seconds: int | None = None
    active_window: str
    usage_boundary: str
    state: Literal["active", "close_only", "locked"]


class TaskControlReadinessItem(BaseModel):
    code: str
    name: str
    status: Literal["passed", "waiting", "blocked"]
    evidence: str


class TaskControlReadiness(BaseModel):
    ready: bool = False
    passed_count: int = 0
    total_count: int = 0
    observation_days: int = 0
    required_observation_days: int = 3
    items: list[TaskControlReadinessItem] = Field(default_factory=list)
    conclusion: str


class TaskControlManualAction(BaseModel):
    code: str
    name: str
    description: str
    target_date: date | None = None
    datasets: list[str] = Field(default_factory=list)
    state: Literal["ready", "running", "up_to_date", "unavailable"]
    enabled: bool = False
    evidence: str
    availability_boundary: str


class TaskControlWorkflowItem(BaseModel):
    code: Literal["midday_snapshot", "post_close_closeout"]
    name: str
    description: str
    target_date: date | None = None
    status: Literal[
        "ready",
        "queued",
        "running",
        "waiting_source",
        "succeeded",
        "partial",
        "failed",
        "unavailable",
    ]
    progress_percent: int = Field(default=0, ge=0, le=100)
    stage: str
    message: str
    enabled: bool = False
    job_id: UUID | None = None
    trigger_type: str | None = None
    next_action_at: datetime | None = None
    updated_at: datetime | None = None
    checkpoints: list[dict[str, Any]] = Field(default_factory=list)
    availability_boundary: str


class TaskControlState(BaseModel):
    generated_at: datetime
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    read_only: bool = False
    worker: TaskRunnerState
    summary: TaskControlSummary
    schedulers: list[TaskControlSchedulerItem] = Field(default_factory=list)
    catalog: list[TaskControlCatalogItem] = Field(default_factory=list)
    refresh_policies: list[TaskControlRefreshPolicyItem] = Field(default_factory=list)
    recent_runs: list[TaskControlRunItem] = Field(default_factory=list)
    daily_workflows: list[TaskControlWorkflowItem] = Field(default_factory=list)
    manual_actions: list[TaskControlManualAction] = Field(default_factory=list)
    phase2_readiness: TaskControlReadiness
    evidence_boundary: str


def current_year_start() -> date:
    return date(date.today().year, 1, 1)


def current_date() -> date:
    return date.today()


def future_calendar_end() -> date:
    return date.today() + timedelta(days=31)


def recent_month_start() -> date:
    return date.today() - timedelta(days=31)


FoundationDataset = Literal[
    "security_master",
    "security_company_profile_snapshot",
    "trade_calendar_sse",
    "trade_calendar_szse",
    "daily_bar",
    "daily_basic",
    "adjustment_factor",
    "trading_halt",
    "price_limit",
    "st_status",
]


class FoundationSyncRequest(BaseModel):
    calendar_start: date = Field(default_factory=current_year_start)
    calendar_end: date = Field(default_factory=future_calendar_end)
    daily_trade_date: date | None = None
    advance_research: bool = True
    trigger: Literal["manual", "automatic"] = "manual"
    schedule_attempt: int | None = Field(default=None, ge=1, le=2)
    retry_datasets: list[FoundationDataset] | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> "FoundationSyncRequest":
        if self.calendar_start > self.calendar_end:
            raise ValueError("交易日历开始日期不能晚于结束日期")
        if self.daily_trade_date and self.daily_trade_date > self.calendar_end:
            raise ValueError("日线日期不能晚于交易日历结束日期")
        if self.trigger == "automatic" and self.schedule_attempt is None:
            raise ValueError("自动同步必须记录调度尝试序号")
        if self.trigger == "manual" and self.schedule_attempt is not None:
            raise ValueError("手动同步不得携带调度尝试序号")
        if self.retry_datasets is not None and not self.retry_datasets:
            raise ValueError("断点补齐数据集不能为空")
        if self.retry_datasets is not None and len(set(self.retry_datasets)) != len(
            self.retry_datasets
        ):
            raise ValueError("断点补齐数据集不得重复")
        return self


class SyncJobCreated(BaseModel):
    job_id: UUID
    status: Literal["queued"]


class SyncJobState(BaseModel):
    id: UUID
    job_type: str
    status: Literal["queued", "running", "succeeded", "partial", "failed"]
    parameters: dict[str, Any]
    result: dict[str, Any] | None = None
    error_message: str | None = None
    requested_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class DailyWorkflowRequest(BaseModel):
    workflow_type: Literal["midday_snapshot", "post_close_closeout"]
    target_trade_date: date = Field(default_factory=current_date)
    trigger: Literal["manual", "automatic"] = "manual"
    schedule_attempt: int | None = Field(default=None, ge=1, le=2)
    advance_research: bool = True
    force: bool = False

    @model_validator(mode="after")
    def validate_workflow(self) -> "DailyWorkflowRequest":
        if self.target_trade_date > current_date():
            raise ValueError("工作流目标交易日不能晚于当前日期")
        if self.trigger == "automatic" and self.schedule_attempt is None:
            raise ValueError("自动工作流必须记录调度尝试序号")
        if self.trigger == "manual" and self.schedule_attempt is not None:
            raise ValueError("手动工作流不得携带调度尝试序号")
        if self.workflow_type == "midday_snapshot" and self.schedule_attempt not in {
            None,
            1,
        }:
            raise ValueError("午间快照自动任务仅允许一次尝试")
        return self


class DailyWorkflowCreated(BaseModel):
    job_id: UUID
    status: Literal["queued", "running", "succeeded", "partial", "failed"]
    reused: bool = False


class DataOverviewState(BaseModel):
    schema_ready: bool
    security_count: int = 0
    calendar_count: int = 0
    daily_bar_count: int = 0
    daily_trade_date_count: int = 0
    security_version_count: int = 0
    adjustment_factor_count: int = 0
    adjustment_trade_date_count: int = 0
    dividend_event_count: int = 0
    dividend_security_count: int = 0
    dividend_scanned_security_count: int = 0
    trading_halt_event_count: int = 0
    trading_halt_trade_date_count: int = 0
    daily_basic_count: int = 0
    daily_basic_trade_date_count: int = 0
    latest_trade_date: date | None = None
    latest_expected_stock_count: int = 0
    latest_daily_stock_count: int = 0
    latest_traded_stock_count: int = 0
    latest_suspended_stock_count: int = 0
    latest_unclassified_nontrading_stock_count: int = 0
    latest_daily_sources: list[str] = Field(default_factory=list)
    open_quality_issues: int = 0
    open_quality_error_count: int = 0
    open_quality_warning_count: int = 0
    action_required_quality_issue_count: int = 0
    review_required_quality_issue_count: int = 0
    acknowledged_review_required_quality_issue_count: int = 0
    out_of_scope_quality_issue_count: int = 0
    open_quality_audit_count: int = 0
    quality_impacted_security_count: int = 0
    action_required_impacted_security_count: int = 0
    review_required_impacted_security_count: int = 0
    acknowledged_review_impacted_security_count: int = 0
    last_sync_at: datetime | None = None
    database_size_bytes: int = 0


class MarketIndexTickerItem(BaseModel):
    code: str
    name: str
    price: Decimal
    change: Decimal
    change_pct: Decimal
    trade_date: date
    history: list["MarketIndexHistoryPoint"]


class MarketIndexHistoryPoint(BaseModel):
    trade_date: date
    close: Decimal


class MarketIndexTickerState(BaseModel):
    source: Literal["tdx"] = "tdx"
    status: Literal["ok", "partial"]
    snapshot_type: Literal["intraday", "close"]
    as_of: datetime
    data_date: date
    refresh_after_seconds: int = 60
    requested_count: int
    received_count: int
    items: list[MarketIndexTickerItem]


class IntradayRetentionPolicyState(BaseModel):
    dataset: str
    retain_interval: str
    downsample_target: str | None = None
    enabled: bool
    policy_version: str


class IntradayIngestRunSummary(BaseModel):
    id: UUID
    source: str
    dataset: str
    trade_date: date
    status: Literal["queued", "running", "succeeded", "partial", "failed"]
    requested_security_count: int
    received_record_count: int
    written_record_count: int
    rejected_record_count: int
    max_latency_ms: int | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class IntradaySubscriptionScopeState(BaseModel):
    scope: Literal["index", "position", "watchlist", "screener_top", "strategy_pool"]
    subscription_count: int
    security_count: int


class IntradayTimeSeriesReadinessState(BaseModel):
    status: Literal["contract_ready", "collecting", "degraded"]
    phase: Literal["postgresql_bounded_poc"] = "postgresql_bounded_poc"
    engine: Literal["postgresql_partitioned"] = "postgresql_partitioned"
    ingestion_enabled: bool = False
    manual_poc_available: bool = True
    tick_enabled: bool = False
    scope_limit: int = 500
    active_subscription_count: int
    subscription_breakdown: list[IntradaySubscriptionScopeState] = Field(default_factory=list)
    estimated_minute_rows: int
    storage_bytes: int
    latest_minute_at: datetime | None = None
    latest_trade_date: date | None = None
    partition_count: int
    partitions: list[str]
    timescale_installed: bool
    timescale_decision: Literal["keep_postgresql", "start_timescale_poc", "timescale_active"]
    upgrade_row_threshold: int = 100_000_000
    upgrade_storage_threshold_bytes: int = 107_374_182_400
    upgrade_reasons: list[str] = Field(default_factory=list)
    retention_policies: list[IntradayRetentionPolicyState]
    latest_run: IntradayIngestRunSummary | None = None
    evidence_boundary: str


class BacktestHorizonProfileState(BaseModel):
    id: UUID
    strategy_code: str
    strategy_name: str
    version: str
    horizon_profile: Literal["short", "medium", "long"]
    lifecycle_status: Literal["draft", "frozen", "retired"]
    configuration: dict[str, Any]
    configuration_fingerprint: str
    readiness: Literal["contract_ready", "evidence_ready", "blocked"]
    blockers: list[str] = Field(default_factory=list)


class BacktestReleasePlaneState(BaseModel):
    code: Literal["engineering", "data", "research", "simulation", "production"]
    label: str
    status: Literal["ready", "degraded", "blocked", "not_authorized"]
    enabled: bool
    detail: str


class ModelResearchTrackState(BaseModel):
    algorithm_code: str
    algorithm_name: str
    role: Literal["champion", "challenger"]
    decision_role: Literal["primary", "auxiliary"]
    selection_ranking_enabled: bool
    selection_priority: int
    research_status: Literal["active_baseline", "research_ready", "paused"]
    training_allowed: bool
    backtest_allowed: bool
    may_replace_champion: bool
    automatic_execution_allowed: bool
    required_evidence: list[str] = Field(default_factory=list)
    runtime_available: bool
    runtime_detail: str


class ModelResearchControlUpdate(BaseModel):
    trigger_mode: Literal["manual", "automatic"]


class ModelResearchControlState(BaseModel):
    trigger_mode: Literal["manual", "automatic"] = "manual"
    schedule_frequency: Literal["weekly", "monthly"] = "monthly"
    weekly_day: int = Field(default=5, ge=0, le=6)
    scheduled_time: time = time(9, 30)
    algorithms: list[str] = Field(default_factory=list)
    max_rows: int = Field(default=420000, ge=20000, le=500000)
    max_trade_days: int = Field(default=1400, ge=220, le=1500)
    per_day_cap: int = Field(default=300, ge=100, le=1000)
    hard_timeout_seconds: int = Field(default=3600, ge=120, le=3600)
    daily_inference_enabled: bool = True
    daily_inference_time: time = time(18, 10)
    automatic_execution_allowed: bool = False
    quarterly_manual_review_required: bool = True
    updated_at: datetime | None = None


class ModelResearchRunState(BaseModel):
    id: UUID
    job_id: UUID
    trigger_mode: Literal["manual", "automatic"]
    status: Literal["queued", "running", "succeeded", "failed"]
    queue_status: Literal["queued", "running", "succeeded", "partial", "failed"]
    stage: str
    progress_percent: int
    data_cutoff: date
    train_start: date | None = None
    train_end: date | None = None
    validation_start: date | None = None
    validation_end: date | None = None
    test_start: date | None = None
    test_end: date | None = None
    purge_trade_days: int
    sample_row_count: int
    train_row_count: int
    validation_row_count: int
    test_row_count: int
    model_result_count: int
    assessment: Literal["promising", "mixed", "weak"] | None = None
    parameters: dict[str, Any]
    requested_by: str
    error_message: str | None = None
    live_trade_authorized: bool = False
    automatic_execution_allowed: bool = False
    requested_at: datetime
    started_at: datetime | None = None
    heartbeat_at: datetime | None = None
    completed_at: datetime | None = None


class ModelResearchResultState(BaseModel):
    algorithm_code: str
    model_version: str
    status: Literal["succeeded", "failed"]
    verdict: Literal["promising", "mixed", "weak"] | None = None
    metrics: dict[str, Any]
    performance_scorecard: dict[str, Any]
    feature_importance: list[dict[str, Any]]
    artifact_checksum: str | None = None
    error_message: str | None = None
    calculated_at: datetime


class ModelResearchInferenceState(BaseModel):
    id: UUID
    job_id: UUID
    model_run_id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    queue_status: Literal["queued", "running", "succeeded", "partial", "failed"]
    stage: str
    progress_percent: int
    factor_trade_date: date
    signal_available_date: date
    requested_by: str
    requested_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    algorithm_count: int = 0
    security_count: int = 0
    score_row_count: int = 0
    coverage_ratio: Decimal = Decimal("0")
    input_fingerprint: str | None = None
    error_message: str | None = None
    automatic_execution_allowed: bool = False


class ModelResearchScoreSummary(BaseModel):
    algorithm_code: str
    model_version: str
    factor_trade_date: date
    signal_available_date: date
    security_count: int
    minimum_percentile: Decimal
    maximum_percentile: Decimal
    calculated_at: datetime


class ModelResearchOperationsState(BaseModel):
    control: ModelResearchControlState
    latest_run: ModelResearchRunState | None = None
    latest_results: list[ModelResearchResultState] = Field(default_factory=list)
    latest_inference: ModelResearchInferenceState | None = None
    latest_score_summaries: list[ModelResearchScoreSummary] = Field(default_factory=list)
    latest_mature_data_cutoff: date | None = None
    new_research_available: bool = False
    repeat_run_block_reason: str | None = None
    boundary: str


class ModelHorizonStabilityState(BaseModel):
    id: UUID
    source_model_run_id: UUID
    stability_version: str
    status: Literal["running", "succeeded", "failed"]
    window_trade_days: int
    window_count: int
    summary: dict[str, Any] = Field(default_factory=dict)
    evidence_fingerprint: str | None = None
    error_message: str | None = None
    requested_by: str
    started_at: datetime
    completed_at: datetime | None = None
    automatic_execution_allowed: bool = False
    model_promotion_authorized: bool = False
    windows: list[dict[str, Any]] = Field(default_factory=list)


class IndustryLeaderObservationState(BaseModel):
    id: UUID
    observation_version: str
    as_of_date: date
    signal_available_date: date
    status: Literal["running", "succeeded", "failed"]
    universe_count: int
    scored_count: int
    industry_count: int
    coverage_ratio: Decimal
    readiness_status: Literal["not_ready", "research_only"]
    summary: dict[str, Any] = Field(default_factory=dict)
    evidence_fingerprint: str | None = None
    error_message: str | None = None
    requested_by: str
    started_at: datetime
    completed_at: datetime | None = None
    automatic_execution_allowed: bool = False
    ranking_affected: bool = False
    lifecycle_status: Literal["draft", "active", "superseded"] = "draft"
    effective_week_start: date | None = None
    activated_by: str | None = None
    activated_at: datetime | None = None
    activation_reason: str | None = None
    superseded_by: UUID | None = None
    leaders: list[dict[str, Any]] = Field(default_factory=list)
    weekly_comparison: dict[str, Any] = Field(default_factory=dict)
    manual_performance: dict[str, Any] = Field(default_factory=dict)


class IndustryLeaderActivationRequest(BaseModel):
    reason: str = Field(min_length=4, max_length=240)


class ModelResearchRunCreated(BaseModel):
    run_id: UUID
    status: Literal["queued"] = "queued"
    message: str = "模型研究任务已进入有界持久化队列"


class BacktestCenterReadinessState(BaseModel):
    status: Literal["contract_ready", "blocked"]
    engine_version: str
    generic_execution_enabled: bool
    live_trading_enabled: bool
    input_ready: bool
    profiles: list[BacktestHorizonProfileState]
    release_planes: list[BacktestReleasePlaneState]
    model_research_tracks: list[ModelResearchTrackState]
    production_shadow_required_days: int = 60
    evidence: dict[str, Any]
    next_gate: str
    result_boundary: str


class IntradayMarketAttemptState(BaseModel):
    id: UUID
    status: Literal["running", "succeeded", "rejected", "failed"]
    trade_date: date
    capture_started_at: datetime
    capture_completed_at: datetime | None = None
    coverage_ratio: Decimal
    error_summary: str | None = None


class IntradayMarketSnapshotMeta(BaseModel):
    run_id: UUID
    trade_date: date
    authority_date: date
    captured_at: datetime
    capture_started_at: datetime
    capture_completed_at: datetime
    expected_security_count: int
    received_security_count: int
    valid_security_count: int
    coverage_ratio: Decimal
    minimum_industry_coverage: Decimal
    capture_skew_ms: int
    duration_ms: int
    batch_count: int
    source_event_time_count: int = 0
    realtime_evidence_count: int = 0
    timestamp_verification_ratio: Decimal = Decimal("0")
    timestamp_evidence_status: Literal["verified", "partial", "unverified"] = (
        "unverified"
    )
    source: Literal["tdx"] = "tdx"
    timestamp_semantics: Literal["collector_batch_time"] = "collector_batch_time"


class IntradayMarketHistoryItem(BaseModel):
    captured_at: datetime
    temperature_score: Decimal | None = None
    advancers: int
    decliners: int
    flat: int
    median_pct_change: Decimal
    total_amount: Decimal
    score_coverage: Decimal


class IntradayMarketRegimeState(BaseModel):
    score_version: Literal["market-temperature-intraday-v1.0"] = "market-temperature-intraday-v1.0"
    calculation_status: Literal["partial", "ready"]
    temperature_score: Decimal | None = None
    temperature_label: str
    score_coverage: Decimal
    stock_count: int
    advancers: int
    decliners: int
    flat: int
    median_pct_change: Decimal
    total_amount: Decimal
    top10_amount_share: Decimal
    amount_hhi: Decimal
    downside_ratio: Decimal
    components: list["MarketRegimeComponentItem"]
    history: list[IntradayMarketHistoryItem]


class IntradayMarketSchedulerState(BaseModel):
    scheduler_running: bool
    refresh_seconds: int
    failure_cooldown_seconds: int
    market_session: Literal["preopen", "open", "lunch", "closed"]
    last_check_at: datetime | None = None
    last_success_at: datetime | None = None
    last_run_id: UUID | None = None
    last_decision: str
    last_error: str | None = None


class IntradayMarketStabilityState(BaseModel):
    sample_size: int
    succeeded_count: int
    failed_count: int
    consecutive_failure_count: int
    success_ratio: Decimal
    minimum_sample_size: int
    minimum_success_ratio: Decimal
    operational_ready: bool


class IntradayMarketState(BaseModel):
    status: Literal["ready", "stale", "unavailable"]
    mode: Literal["intraday_shadow"] = "intraday_shadow"
    snapshot: IntradayMarketSnapshotMeta | None = None
    heatmap: "MarketHeatmapState | None" = None
    regime: IntradayMarketRegimeState | None = None
    latest_attempt: IntradayMarketAttemptState | None = None
    stability: IntradayMarketStabilityState | None = None
    scheduler: IntradayMarketSchedulerState
    evidence_boundary: str


class IntradaySecuritySnapshot(BaseModel):
    status: Literal["ready", "stale", "unavailable"]
    session: Literal["preopen", "open", "lunch", "closed"]
    trade_date: date | None = None
    authority_date: date | None = None
    captured_at: datetime | None = None
    source_event_time: datetime | None = None
    received_at: datetime | None = None
    freshness_status: Literal[
        "realtime",
        "delayed",
        "preopen",
        "frozen",
        "closed",
        "stale",
        "unverified",
    ] = "unverified"
    transport_latency_ms: int | None = None
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    price: Decimal | None = None
    previous_close: Decimal | None = None
    pct_change: Decimal | None = None
    volume: Decimal | None = None
    amount: Decimal | None = None
    vwap: Decimal | None = None
    up_limit: Decimal | None = None
    down_limit: Decimal | None = None
    limit_source: str | None = None
    ohlc_complete: bool = False
    source: str | None = None
    quality_status: str | None = None
    coverage_ratio: Decimal | None = None
    capture_skew_ms: int | None = None
    duration_ms: int | None = None
    age_seconds: int | None = None
    refresh_seconds: int
    evidence_boundary: str
    manual_verification_status: Literal["not_applicable", "pending", "confirmed"]
    manual_verified_at: datetime | None = None
    manual_verified_by: str | None = None


class TargetQuoteRequest(BaseModel):
    ts_codes: list[str] = Field(min_length=1, max_length=100)
    include_trading_activity: bool = False


class TargetQuoteTradingActivity(BaseModel):
    status: Literal["ready", "partial", "unavailable"]
    phase: Literal["intraday_estimate", "post_close_estimate", "authority"]
    as_of: date | None = None
    authority_trade_date: date | None = None
    share_basis_date: date | None = None
    turnover_rate: Decimal | None = None
    turnover_rate_free: Decimal | None = None
    volume_ratio: Decimal | None = None
    authority_turnover_rate: Decimal | None = None
    authority_turnover_rate_free: Decimal | None = None
    authority_volume_ratio: Decimal | None = None
    turnover_percentile_252: Decimal | None = None
    industry_turnover_percentile: Decimal | None = None
    history_sample_count: int
    industry_sample_count: int
    average_volume_5d: Decimal | None = None
    session_progress: Decimal | None = None
    volume_label: str
    turnover_label: str
    price_volume_direction: Literal["bullish", "bearish", "neutral", "unknown"]
    diagnosis: str
    methodology_version: str
    evidence_boundary: str


class TargetQuoteItem(BaseModel):
    ts_code: str
    status: Literal["ready", "stale"]
    trade_date: date
    captured_at: datetime
    source_event_time: datetime | None = None
    received_at: datetime
    price: Decimal
    previous_close: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    pct_change: Decimal
    volume: Decimal
    amount: Decimal
    vwap: Decimal | None = None
    up_limit: Decimal | None = None
    down_limit: Decimal | None = None
    limit_source: str | None = None
    source: str
    source_priority: int
    fallback: bool
    quality_status: str
    freshness_status: Literal[
        "realtime",
        "delayed",
        "preopen",
        "frozen",
        "closed",
        "stale",
        "unverified",
    ]
    age_seconds: int | None = None
    transport_latency_ms: int | None = None
    trading_activity: TargetQuoteTradingActivity | None = None


class TargetQuoteBatchState(BaseModel):
    status: Literal["ready", "partial", "unavailable"]
    session: Literal["preopen", "open", "lunch", "closed"]
    captured_at: datetime | None = None
    requested_count: int
    received_count: int
    cache_hit_count: int
    latency_ms: int
    realtime_count: int
    delayed_count: int
    unverified_count: int
    stale_count: int
    source_priority: list[str]
    source_error: str | None = None
    refresh_after_seconds: int
    items: list[TargetQuoteItem]
    evidence_boundary: str


class IntradayBatchVerificationState(BaseModel):
    status: Literal["unavailable", "pending", "partial", "confirmed"]
    session: Literal["preopen", "open", "lunch", "closed"]
    trade_date: date | None = None
    snapshot_run_id: UUID | None = None
    captured_at: datetime | None = None
    eligible_count: int = 0
    passed_count: int = 0
    failed_count: int = 0
    confirmed_count: int = 0
    newly_confirmed_count: int = 0
    verified_at: datetime | None = None
    verified_by: str | None = None
    validation_version: str = "intraday-close-batch-v1.0"
    evidence_boundary: str


class MarketHeatmapStockItem(BaseModel):
    ts_code: str
    name: str
    close: Decimal
    pct_change: Decimal
    amount: Decimal
    circulating_market_value: Decimal


class MarketHeatmapIndustryItem(BaseModel):
    name: str
    stock_count: int
    amount: Decimal
    circulating_market_value: Decimal
    stocks: list[MarketHeatmapStockItem]


class MarketHeatmapState(BaseModel):
    status: Literal["ok"] = "ok"
    trade_date: date
    latest_price_date: date
    latest_size_date: date
    latest_inputs_aligned: bool
    classification: Literal["security_master.current_industry"] = "security_master.current_industry"
    stock_count: int
    industry_count: int
    unclassified_stock_count: int
    price_sources: list[str]
    size_sources: list[str]
    industries: list[MarketHeatmapIndustryItem]


class CompanyGeographyCityItem(BaseModel):
    name: str
    company_count: int
    security_codes: list[str]


class CompanyGeographyRegionItem(BaseModel):
    code: str
    name: str
    full_name: str
    company_count: int
    city_count: int
    cities: list[CompanyGeographyCityItem]


class CompanyGeographyOtherLocationItem(BaseModel):
    name: str
    company_count: int


class CompanyGeographyState(BaseModel):
    status: Literal["ok"] = "ok"
    calculation_version: Literal["company-geography-v1.0"] = "company-geography-v1.0"
    universe: Literal["currently_listed_a_share"] = "currently_listed_a_share"
    classification: Literal["security_company_profile_snapshot.latest_valid"] = (
        "security_company_profile_snapshot.latest_valid"
    )
    availability_scope: Literal["current_reference_snapshot"] = (
        "current_reference_snapshot"
    )
    observed_on: date | None = None
    oldest_observed_on: date | None = None
    universe_count: int
    classified_count: int
    mapped_count: int
    unclassified_count: int
    coverage_ratio: Decimal
    mapped_coverage_ratio: Decimal
    region_count: int
    city_count: int
    sources: list[str]
    regions: list[CompanyGeographyRegionItem]
    other_locations: list[CompanyGeographyOtherLocationItem]
    evidence_boundary: str = (
        "当前上市状态与最新有效公司资料快照的地域截面，不回填为历史时点分布。"
    )


class MarketRegimeComponentItem(BaseModel):
    key: Literal["breadth", "median_return", "limit_balance", "activity", "downside"]
    label: str
    score: Decimal | None = None
    weight: Decimal
    available: bool
    evidence: str


class MarketRegimeHistoryItem(BaseModel):
    trade_date: date
    temperature_score: Decimal | None = None
    comparable_score: Decimal
    breadth_score: Decimal
    activity_score: Decimal | None = None
    median_pct_change: Decimal
    total_amount: Decimal
    advancers: int
    decliners: int
    flat: int


class MarketRegimeState(BaseModel):
    status: Literal["ok"] = "ok"
    trade_date: date
    score_version: Literal["market-temperature-v1.0"] = "market-temperature-v1.0"
    calculation_status: Literal["ready", "partial", "unavailable"]
    temperature_score: Decimal | None = None
    temperature_label: str
    universe: Literal["point_in_time_listed_stock"] = "point_in_time_listed_stock"
    stock_count: int
    scored_stock_count: int
    score_coverage: Decimal
    total_amount: Decimal
    amount_change_pct: Decimal | None = None
    amount_percentile: Decimal | None = None
    advancers: int
    decliners: int
    flat: int
    advance_decline_ratio: Decimal | None = None
    breadth_balance: Decimal
    median_pct_change: Decimal
    limit_up_count: int | None = None
    limit_down_count: int | None = None
    limit_data_coverage: Decimal
    top10_amount_share: Decimal
    amount_hhi: Decimal
    downside_ratio: Decimal
    price_sources: list[str]
    limit_sources: list[str]
    components: list[MarketRegimeComponentItem]
    history: list[MarketRegimeHistoryItem]


class MarketCapitalFlowItem(BaseModel):
    code: str
    name: str
    pct_change: Decimal | None = None
    net_inflow_yuan: Decimal | None = None
    lead_stock_name: str | None = None
    company_count: int | None = None
    source: str
    availability_scope: Literal["post_close"]


class MarketCapitalFlowState(BaseModel):
    trade_date: date | None = None
    industries: list[MarketCapitalFlowItem] = Field(default_factory=list)
    concepts: list[MarketCapitalFlowItem] = Field(default_factory=list)
    evidence_boundary: str = (
        "行业与概念资金流向为供应商盘后证据，不表示盘中资金，也不生成交易指令。"
    )


IntradayMarketRegimeState.model_rebuild()
IntradayMarketState.model_rebuild()


class MarketKdjDistributionBin(BaseModel):
    lower: int
    upper: int
    label: str
    stock_count: int
    share: Decimal


class MarketKdjBreadthState(BaseModel):
    calculation_status: Literal["ready", "partial", "unavailable"]
    indicator_version: Literal["kdj-9-3-3-v1"] = "kdj-9-3-3-v1"
    value_axis: Literal["K"] = "K"
    minimum_observations: int = 60
    eligible_stock_count: int
    calculated_stock_count: int
    coverage: Decimal
    median_k: Decimal | None = None
    oversold_count: int
    oversold_share: Decimal
    overbought_count: int
    overbought_share: Decimal
    bins: list[MarketKdjDistributionBin]


class MarketBollingerIndustryItem(BaseModel):
    name: str
    eligible_stock_count: int
    calculated_stock_count: int
    coverage: Decimal
    available: bool
    median_bandwidth: Decimal | None = None
    median_bandwidth_percentile: Decimal | None = None
    compression_share: Decimal | None = None
    expansion_share: Decimal | None = None
    median_bandwidth_change_5d: Decimal | None = None


class MarketTechnicalBreadthState(BaseModel):
    status: Literal["ok"] = "ok"
    trade_date: date
    calculation_version: Literal["market-technical-breadth-v1.0"] = "market-technical-breadth-v1.0"
    universe: Literal["listed_stock_with_valid_close"] = "listed_stock_with_valid_close"
    classification: Literal["security_master.current_industry"] = "security_master.current_industry"
    price_sources: list[str]
    kdj: MarketKdjBreadthState
    bollinger_calculation_status: Literal["ready", "partial", "unavailable"]
    bollinger_indicator_version: Literal["bollinger-20-2-252pct-v1"] = "bollinger-20-2-252pct-v1"
    bollinger_minimum_history: int = 120
    industries: list[MarketBollingerIndustryItem]


class DailyBackfillRequest(BaseModel):
    start_date: date = Field(default_factory=recent_month_start)
    end_date: date = Field(default_factory=current_date)
    max_trade_days: int = Field(default=20, ge=1, le=250)
    force: bool = False

    @model_validator(mode="after")
    def validate_range(self) -> "DailyBackfillRequest":
        if self.start_date > self.end_date:
            raise ValueError("回补开始日期不能晚于结束日期")
        if self.end_date > current_date():
            raise ValueError("回补结束日期不能晚于当前日期")
        return self


def default_reference_datasets() -> list[
    Literal[
        "adjustment_factor",
        "trading_halt",
        "daily_basic",
        "price_limit",
        "st_status",
    ]
]:
    return [
        "adjustment_factor",
        "trading_halt",
        "daily_basic",
        "price_limit",
        "st_status",
    ]


class ReferenceBackfillRequest(BaseModel):
    start_date: date = Field(default_factory=recent_month_start)
    end_date: date = Field(default_factory=current_date)
    max_trade_days: int = Field(default=20, ge=1, le=250)
    datasets: list[
        Literal[
            "adjustment_factor",
            "trading_halt",
            "daily_basic",
            "price_limit",
            "st_status",
        ]
    ] = Field(
        default_factory=default_reference_datasets,
        min_length=1,
        max_length=5,
    )
    force: bool = False

    @model_validator(mode="after")
    def validate_range_and_datasets(self) -> "ReferenceBackfillRequest":
        if self.start_date > self.end_date:
            raise ValueError("回补开始日期不能晚于结束日期")
        if self.end_date > current_date():
            raise ValueError("回补结束日期不能晚于当前日期")
        if len(set(self.datasets)) != len(self.datasets):
            raise ValueError("参考数据集不能重复")
        return self


class DividendBackfillRequest(BaseModel):
    start_date: date = Field(default_factory=recent_month_start)
    end_date: date = Field(default_factory=current_date)
    max_securities: int = Field(default=100, ge=1, le=500)
    force: bool = False

    @model_validator(mode="after")
    def validate_range(self) -> "DividendBackfillRequest":
        if self.start_date > self.end_date:
            raise ValueError("回补开始日期不能晚于结束日期")
        if self.end_date > current_date():
            raise ValueError("回补结束日期不能晚于当前日期")
        return self


MarketEvidenceDataset = Literal[
    "moneyflow",
    "industry_moneyflow",
    "concept_moneyflow",
    "concept_membership",
    "margin_detail",
    "index_weight",
    "disclosure_schedule",
    "share_float",
    "dragon_tiger",
    "corporate_events",
    "pledge_snapshot",
    "shareholder_structure",
    "cross_asset_phase1",
    "cross_asset_phase2",
]


def default_market_evidence_datasets() -> list[MarketEvidenceDataset]:
    return [
        "moneyflow",
        "industry_moneyflow",
        "concept_moneyflow",
        "concept_membership",
        "margin_detail",
        "index_weight",
        "disclosure_schedule",
        "share_float",
        "dragon_tiger",
        "corporate_events",
        "pledge_snapshot",
        "shareholder_structure",
    ]


class MarketEvidenceSyncRequest(BaseModel):
    start_date: date = Field(default_factory=recent_month_start)
    end_date: date = Field(default_factory=current_date)
    max_trade_days: int = Field(default=20, ge=1, le=60)
    datasets: list[MarketEvidenceDataset] = Field(
        default_factory=default_market_evidence_datasets,
        min_length=1,
        max_length=14,
    )
    index_codes: list[str] = Field(
        default_factory=lambda: ["000300.SH", "000905.SH", "000852.SH", "000688.SH"],
        min_length=1,
        max_length=12,
    )
    max_securities: int = Field(default=100, ge=1, le=500)
    force: bool = False
    trigger: Literal["manual", "automatic"] = "manual"
    schedule_attempt: int | None = Field(default=None, ge=1, le=2)

    @model_validator(mode="after")
    def validate_market_evidence(self) -> "MarketEvidenceSyncRequest":
        if self.start_date > self.end_date:
            raise ValueError("同步开始日期不能晚于结束日期")
        if self.end_date > current_date():
            raise ValueError("同步结束日期不能晚于当前日期")
        if "shareholder_structure" in self.datasets and (self.end_date - self.start_date).days > 60:
            raise ValueError("股东结构公告日增量同步范围最多60个自然日")
        if "cross_asset_phase1" in self.datasets and (self.end_date - self.start_date).days > 800:
            raise ValueError("跨资产一期同步范围最多800个自然日")
        if "cross_asset_phase2" in self.datasets and (self.end_date - self.start_date).days > 31:
            raise ValueError("跨资产二期资产母表同步范围最多31个自然日")
        if len(set(self.datasets)) != len(self.datasets):
            raise ValueError("市场证据数据集不能重复")
        if self.trigger == "automatic" and self.schedule_attempt is None:
            raise ValueError("自动市场证据同步必须记录调度尝试序号")
        if self.trigger == "manual" and self.schedule_attempt is not None:
            raise ValueError("手动市场证据同步不得携带调度尝试序号")
        normalized = [item.strip().upper() for item in self.index_codes]
        if any(not item.endswith((".SH", ".SZ")) for item in normalized):
            raise ValueError("指数代码必须使用带交易所后缀的标准代码")
        self.index_codes = normalized
        return self


class DataBatchState(BaseModel):
    id: UUID
    job_id: UUID | None
    source: str
    dataset: str
    mode: str
    status: Literal["running", "succeeded", "partial", "failed"]
    requested_start: date | None = None
    requested_end: date | None = None
    row_count: int
    accepted_count: int
    rejected_count: int
    metadata: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class DataQualityIssueState(BaseModel):
    id: int
    batch_id: UUID
    dataset: str
    natural_key: str
    rule_code: str
    severity: Literal["warning", "error"]
    details: dict[str, Any]
    status: Literal["open", "acknowledged", "resolved"]
    disposition: Literal["action_required", "review_required", "out_of_scope"]
    disposition_reason: str | None = None
    disposition_at: datetime | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    review_note: str | None = None
    created_at: datetime


class DataQualityIssueSummaryItem(BaseModel):
    dataset: str
    rule_code: str
    severity: Literal["warning", "error"]
    status: Literal["open", "acknowledged", "resolved"]
    disposition: Literal["action_required", "review_required", "out_of_scope"]
    issue_count: int


class DataCoverageAudit(BaseModel):
    start_date: date
    end_date: date
    expected_trade_days: int
    daily_trade_days: int
    adjustment_trade_days: int
    daily_basic_trade_days: int
    trading_halt_batch_days: int
    dividend_scanned_securities: int
    missing_adjustment_dates: list[date]
    missing_daily_basic_dates: list[date]


class SecurityListItem(BaseModel):
    ts_code: str
    symbol: str
    name: str
    industry: str | None = None
    market: str | None = None
    exchange: str
    list_status: str
    list_date: date | None = None
    source: str
    trade_date: date | None = None
    close: Decimal | None = None
    pct_change: Decimal | None = None
    quality_status: str | None = None


class SecurityListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[SecurityListItem]


class DailyBarItem(BaseModel):
    ts_code: str
    trade_date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    pre_close: Decimal | None = None
    price_change: Decimal | None = None
    pct_change: Decimal | None = None
    volume: Decimal
    amount: Decimal
    source: str
    source_batch_id: UUID
    quality_status: str


class DailySeriesResponse(BaseModel):
    ts_code: str
    items: list[DailyBarItem]


class SecurityResearchProfile(BaseModel):
    ts_code: str
    symbol: str
    name: str
    industry: str | None = None
    market: str | None = None
    exchange: str
    list_status: str
    list_date: date | None = None
    area: str | None = None
    company_name: str | None = None
    legal_representative: str | None = None
    general_manager: str | None = None
    registered_capital_wan: Decimal | None = None
    setup_date: date | None = None
    company_province: str | None = None
    company_city: str | None = None
    website: str | None = None
    employees: int | None = None
    main_business: str | None = None
    company_observed_on: date | None = None
    company_source: str | None = None
    company_quality_status: str | None = None
    trade_date: date | None = None
    close: Decimal | None = None
    pct_change: Decimal | None = None
    amount: Decimal | None = None
    turnover_rate: Decimal | None = None
    volume_ratio: Decimal | None = None
    pe_ttm: Decimal | None = None
    pb: Decimal | None = None
    ps_ttm: Decimal | None = None
    dividend_yield_ttm: Decimal | None = None
    total_market_value: Decimal | None = None
    circulating_market_value: Decimal | None = None
    market_source: str | None = None
    factor_trade_date: date | None = None
    signal_available_date: date | None = None
    momentum_20: Decimal | None = None
    reversal_5: Decimal | None = None
    volatility_20: Decimal | None = None
    liquidity_20: Decimal | None = None
    size_log_mv: Decimal | None = None
    momentum_20_exposure: float | None = None
    reversal_5_exposure: float | None = None
    volatility_20_exposure: float | None = None
    liquidity_20_exposure: float | None = None
    size_log_mv_exposure: float | None = None
    observed_tradeable: bool | None = None
    factor_version: str | None = None
    preprocessing_version: str | None = None
    factor_quality_status: str | None = None
    tradeability_trade_date: date | None = None
    st_status_known: bool | None = None
    is_st: bool | None = None
    price_limit_known: bool | None = None
    close_at_up_limit: bool | None = None
    close_at_down_limit: bool | None = None
    eligible_for_research: bool | None = None
    restriction_reasons: list[str] = Field(default_factory=list)


class SecurityFinancialReportItem(BaseModel):
    report_period: date
    announcement_date: date
    known_at: date
    report_type: Literal["annual", "semiannual", "quarterly", "other"]
    statement_scope: Literal["consolidated", "parent"]
    revenue: Decimal | None = None
    revenue_yoy: Decimal | None = None
    net_profit_parent: Decimal | None = None
    net_profit_parent_yoy: Decimal | None = None
    deducted_net_profit: Decimal | None = None
    deducted_net_profit_yoy: Decimal | None = None
    roe: Decimal | None = None
    gross_margin: Decimal | None = None
    net_margin: Decimal | None = None
    operating_cash_flow: Decimal | None = None
    operating_cash_flow_to_net_profit: Decimal | None = None
    debt_to_assets: Decimal | None = None
    current_ratio: Decimal | None = None
    eps: Decimal | None = None
    cash_and_equivalents: Decimal | None = None
    accounts_receivable: Decimal | None = None
    inventories: Decimal | None = None
    goodwill: Decimal | None = None
    current_assets: Decimal | None = None
    total_assets: Decimal | None = None
    short_term_borrowings: Decimal | None = None
    long_term_borrowings: Decimal | None = None
    bonds_payable: Decimal | None = None
    current_liabilities: Decimal | None = None
    total_liabilities: Decimal | None = None
    source: str
    source_batch_id: UUID
    source_version: str
    is_restated: bool
    quality_status: Literal["valid", "partial"]


class SecurityValuationSnapshot(BaseModel):
    trade_date: date
    pe_ttm: Decimal | None = None
    pb: Decimal | None = None
    ps_ttm: Decimal | None = None
    dividend_yield_ttm: Decimal | None = None
    history_sample_count: int
    pe_percentile_252: Decimal | None = None
    pb_percentile_252: Decimal | None = None
    dividend_yield_percentile_252: Decimal | None = None
    source: str
    source_batch_id: UUID
    quality_status: str


class SecurityShareholderNumberItem(BaseModel):
    announcement_date: date
    report_period: date
    holder_count: int
    source: str
    source_batch_id: UUID


class SecurityTopHolderItem(BaseModel):
    holder_scope: Literal["total", "float"]
    announcement_date: date
    report_period: date
    holder_name: str
    hold_amount: Decimal | None = None
    hold_ratio: Decimal | None = None
    identifiable_institution: bool
    classification_rule: str
    source: str
    source_batch_id: UUID


class SecurityShareholderStructureState(BaseModel):
    ts_code: str
    as_of: date
    status: Literal["ready", "partial", "unavailable"]
    latest_known_at: date | None = None
    staleness_days: int | None = None
    holder_numbers: list[SecurityShareholderNumberItem]
    latest_float_report_period: date | None = None
    previous_float_report_period: date | None = None
    top_float_holders: list[SecurityTopHolderItem]
    top_total_holders: list[SecurityTopHolderItem]
    holder_count_change_ratio: Decimal | None = None
    identifiable_institution_holding_ratio: Decimal | None = None
    identifiable_institution_count: int
    institution_ratio_coverage_count: int
    institution_increase_count: int
    new_identifiable_institution_count: int
    first_shareholder_holding_ratio: Decimal | None = None
    first_shareholder_name: str | None = None
    controlling_shareholder_metric_status: Literal["locked"] = "locked"
    institution_classification_rule: str
    production_weight: Decimal
    research_weight_ceiling: Decimal
    source_batch_ids: list[UUID]
    evidence_boundary: str


class SecurityFinancialState(BaseModel):
    ts_code: str
    as_of: date
    status: Literal["ready", "partial", "unavailable"]
    industry_profile: Literal["general", "financial"]
    cumulative_interim_values: bool = True
    reports: list[SecurityFinancialReportItem]
    valuation: SecurityValuationSnapshot | None = None
    shareholder_structure: SecurityShareholderStructureState
    unavailable_capabilities: list[str] = Field(default_factory=list)
    evidence_boundary: str


class SecurityResearchRadarInput(BaseModel):
    code: str
    label: str
    value: Decimal | None = None
    score: Decimal | None = Field(default=None, ge=0, le=100)
    weight: Decimal = Field(ge=0, le=1)
    available: bool


class SecurityResearchRadarDimension(BaseModel):
    code: Literal["financial", "valuation", "technical", "capital", "shareholder"]
    label: str
    score: Decimal | None = Field(default=None, ge=0, le=100)
    evidence_completeness: Decimal = Field(ge=0, le=100)
    status: Literal["ready", "partial", "unavailable", "research_only"]
    as_of: date | None = None
    target_tab: Literal["financial", "technical", "capital"]
    inputs: list[SecurityResearchRadarInput] = Field(default_factory=list)
    evidence_summary: str
    limitations: list[str] = Field(default_factory=list)


class SecurityResearchRadarState(BaseModel):
    ts_code: str
    as_of: date
    status: Literal["ready", "partial", "unavailable"]
    score_version: str
    production_scoring_enabled: Literal[False] = False
    composite_score: None = None
    dimensions: list[SecurityResearchRadarDimension] = Field(default_factory=list)
    evidence_boundary: str


class ShareholderFactorReadinessItem(BaseModel):
    factor_code: str
    factor_name: str
    readiness_status: Literal["not_ready", "research_only"]
    reason: str


class ShareholderFactorReadinessState(BaseModel):
    status: Literal["not_ready", "research_only"]
    universe_count: int
    number_security_count: int
    float_holder_security_count: int
    coverage_ratio: Decimal
    latest_number_announcement: date | None = None
    latest_holder_announcement: date | None = None
    production_scoring_enabled: bool
    production_weight: Decimal
    research_weight_ceiling: Decimal
    institution_classification_rule: str
    factors: list[ShareholderFactorReadinessItem]
    locked_capabilities: list[str]


class SecurityPeerItem(BaseModel):
    ts_code: str
    name: str
    pct_change: Decimal
    amount: Decimal
    rank: int
    is_selected: bool = False


class SecurityIndustryLinkage(BaseModel):
    industry: str
    trade_date: date
    security_count: int
    advances: int
    declines: int
    flats: int
    equal_weight_return: Decimal | None = None
    amount_weight_return: Decimal | None = None
    selected_return: Decimal | None = None
    selected_excess_return: Decimal | None = None
    selected_rank: int | None = None
    peers: list[SecurityPeerItem]
    classification_boundary: str


class SecurityFactorPercentileItem(BaseModel):
    factor_code: str
    label: str
    exposure: float | None = None
    cross_section_percentile: float | None = None
    cross_section_sample_count: int
    history_percentile_252: float | None = None
    history_sample_count: int
    interpretation: str


class SecurityIndexCorrelationItem(BaseModel):
    code: str
    name: str
    correlation: float | None = None
    sample_count: int
    stock_data_date: date | None = None
    index_data_date: date | None = None
    source: str
    status: Literal["available", "insufficient_overlap"]


class SecurityVerifiedEventItem(BaseModel):
    event_key: str
    event_type: Literal["dividend"] = "dividend"
    title: str
    known_at: date
    event_date: date
    source: str
    quality_status: str
    detail: str


class SecurityMoneyflowItem(BaseModel):
    trade_date: date
    buy_sm_amount: Decimal | None = None
    sell_sm_amount: Decimal | None = None
    buy_md_amount: Decimal | None = None
    sell_md_amount: Decimal | None = None
    buy_lg_amount: Decimal | None = None
    sell_lg_amount: Decimal | None = None
    buy_elg_amount: Decimal | None = None
    sell_elg_amount: Decimal | None = None
    net_mf_amount: Decimal | None = None
    source: str
    source_batch_id: UUID
    quality_status: str
    availability_scope: Literal["post_close"]


class SecurityMarginItem(BaseModel):
    trade_date: date
    financing_balance: Decimal | None = None
    financing_buy: Decimal | None = None
    financing_repay: Decimal | None = None
    securities_lending_balance: Decimal | None = None
    securities_lending_balance_volume: Decimal | None = None
    securities_lending_sell_volume: Decimal | None = None
    securities_lending_repay_volume: Decimal | None = None
    margin_balance: Decimal | None = None
    source: str
    source_batch_id: UUID
    quality_status: str
    availability_scope: Literal["next_morning"]


class SecurityIndexWeightItem(BaseModel):
    index_code: str
    trade_date: date
    weight: Decimal
    source: str
    source_batch_id: UUID
    quality_status: str


class SecurityDisclosureItem(BaseModel):
    event_key: str
    announcement_date: date
    report_period: date
    planned_date: date | None = None
    actual_date: date | None = None
    previous_date: date | None = None
    source: str
    quality_status: str


class SecurityShareFloatItem(BaseModel):
    event_key: str
    announcement_date: date
    float_date: date
    float_share: Decimal | None = None
    float_ratio: Decimal | None = None
    holder_name: str | None = None
    share_type: str | None = None
    source: str
    quality_status: str


class SecurityDragonTigerItem(BaseModel):
    event_key: str
    trade_date: date
    close: Decimal | None = None
    pct_change: Decimal | None = None
    turnover_rate: Decimal | None = None
    amount: Decimal | None = None
    l_sell: Decimal | None = None
    l_buy: Decimal | None = None
    l_amount: Decimal | None = None
    net_amount: Decimal | None = None
    net_rate: Decimal | None = None
    amount_rate: Decimal | None = None
    reason: str
    source: str
    quality_status: str
    availability_scope: Literal["post_close"]


class SecurityDragonTigerSeatItem(BaseModel):
    event_key: str
    trade_date: date
    exalter: str
    side: Literal["buy", "sell"]
    buy_amount: Decimal | None = None
    buy_rate: Decimal | None = None
    sell_amount: Decimal | None = None
    sell_rate: Decimal | None = None
    net_buy: Decimal | None = None
    reason: str | None = None
    source: str
    quality_status: str
    availability_scope: Literal["post_close"]


class SecurityPledgeSnapshotItem(BaseModel):
    end_date: date
    observed_on: date
    pledge_count: int | None = None
    unrestricted_pledged_shares: Decimal | None = None
    restricted_pledged_shares: Decimal | None = None
    total_shares: Decimal | None = None
    pledge_ratio: Decimal | None = None
    source: str
    source_batch_id: UUID
    quality_status: str
    availability_scope: Literal["observation_snapshot"]


class SecurityRepurchaseItem(BaseModel):
    event_key: str
    announcement_date: date
    end_date: date | None = None
    process: str | None = None
    expiry_date: date | None = None
    volume: Decimal | None = None
    amount_yuan: Decimal | None = None
    high_limit: Decimal | None = None
    low_limit: Decimal | None = None
    source: str
    quality_status: str


class SecurityHolderTradeItem(BaseModel):
    event_key: str
    announcement_date: date
    holder_name: str
    holder_type: str | None = None
    direction: Literal["increase", "decrease"]
    change_volume: Decimal | None = None
    change_ratio: Decimal | None = None
    after_share: Decimal | None = None
    after_ratio: Decimal | None = None
    average_price: Decimal | None = None
    total_share: Decimal | None = None
    begin_date: date | None = None
    close_date: date | None = None
    source: str
    quality_status: str


class SecurityBrokerRecommendationItem(BaseModel):
    recommendation_month: date
    broker: str
    security_name: str
    first_observed_on: date
    source: str
    quality_status: str


class SecurityConceptMembershipItem(BaseModel):
    concept_code: str
    concept_name: str
    weight: Decimal | None = None
    in_date: date | None = None
    out_date: date | None = None
    is_current: bool | None = None
    source: str
    quality_status: str


class SecurityResearchCapability(BaseModel):
    code: Literal[
        "index_contribution",
        "etf_membership",
        "capital_flow",
        "order_book_snapshot",
        "industry_chain",
        "margin_trading",
        "dragon_tiger",
        "research_rating",
        "disclosure_calendar",
        "share_float",
        "announcements",
    ]
    status: Literal["pending_contract"] = "pending_contract"
    reason: str


class SecurityQuantRatingContribution(BaseModel):
    factor_code: str
    label: str
    contribution: Decimal
    evidence_date: date | None = None


class SecurityQuantResearchRating(BaseModel):
    status: Literal["unrated", "research_live", "rated"]
    rating: Literal["strong_buy", "buy", "neutral", "sell", "strong_sell"] | None = None
    display_label: str
    horizon_trading_days: int = 20
    score: Decimal | None = None
    universe_percentile: Decimal | None = None
    universe_count: int = 0
    confidence: Literal["unavailable", "low", "medium", "high"]
    input_coverage: Decimal
    factor_date: date | None = None
    signal_available_date: date | None = None
    model_version: str
    model_run_id: UUID | None = None
    calibration_state: Literal[
        "pending_historical_validation",
        "historically_validated",
        "validated",
    ]
    release_scope: Literal["research_only", "production"] = "research_only"
    execution_performance_passed: bool = False
    automatic_ordering_enabled: bool = False
    positive_contributors: list[SecurityQuantRatingContribution] = Field(default_factory=list)
    negative_contributors: list[SecurityQuantRatingContribution] = Field(default_factory=list)
    challenger_scores: dict[str, Any] = Field(default_factory=dict)
    blocking_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    methodology: str
    evidence_boundary: str


class SecurityResearchContext(BaseModel):
    ts_code: str
    as_of: date
    factor_trade_date: date | None = None
    industry_linkage: SecurityIndustryLinkage | None = None
    factor_percentiles: list[SecurityFactorPercentileItem]
    quant_research_rating: SecurityQuantResearchRating
    index_correlations: list[SecurityIndexCorrelationItem]
    index_correlation_status: Literal["available", "unavailable"]
    index_correlation_message: str
    verified_events: list[SecurityVerifiedEventItem]
    moneyflow: list[SecurityMoneyflowItem] = Field(default_factory=list)
    margin: list[SecurityMarginItem] = Field(default_factory=list)
    index_weights: list[SecurityIndexWeightItem] = Field(default_factory=list)
    disclosures: list[SecurityDisclosureItem] = Field(default_factory=list)
    share_float: list[SecurityShareFloatItem] = Field(default_factory=list)
    dragon_tiger: list[SecurityDragonTigerItem] = Field(default_factory=list)
    dragon_tiger_seats: list[SecurityDragonTigerSeatItem] = Field(default_factory=list)
    pledge: list[SecurityPledgeSnapshotItem] = Field(default_factory=list)
    repurchase: list[SecurityRepurchaseItem] = Field(default_factory=list)
    holder_trades: list[SecurityHolderTradeItem] = Field(default_factory=list)
    broker_recommendations: list[SecurityBrokerRecommendationItem] = Field(default_factory=list)
    concepts: list[SecurityConceptMembershipItem] = Field(default_factory=list)
    capabilities: list[SecurityResearchCapability]
    evidence_boundary: str


class CrossAssetFundCategory(BaseModel):
    name: str
    count: int


class CrossAssetMacroIndicator(BaseModel):
    series_code: str
    name: str
    observation_period: str
    observed_on: date
    available_on: date | None = None
    values: dict[str, str | None]
    availability_scope: str


class CrossAssetMacroEvent(BaseModel):
    publish_date: date
    title: str
    issuing_org: str
    data_api: str | None = None
    observed_on: date
    attention_level: Literal["high", "medium", "routine"] = "routine"
    calendar_status: Literal["scheduled"] = "scheduled"


class MacroCalendarCockpitState(BaseModel):
    as_of: date
    window_end: date | None = None
    window_status: Literal["ready", "calendar_unavailable"]
    priority_rule: str = "official-release-attention-v1"
    events: list[CrossAssetMacroEvent] = Field(default_factory=list)
    evidence_boundary: str


class CrossAssetBrokerConsensus(BaseModel):
    ts_code: str
    name: str
    recommendation_count: int
    brokers: list[str]


class BrokerRecommendationBoardItem(BaseModel):
    ts_code: str
    name: str
    industry: str
    recommendation_count: int
    brokers: list[str]
    first_observed_on: date
    sources: list[str]


class BrokerRecommendationBoardState(BaseModel):
    as_of: date
    selected_month: date | None = None
    available_months: list[date] = Field(default_factory=list)
    available_brokers: list[str] = Field(default_factory=list)
    available_industries: list[str] = Field(default_factory=list)
    total: int = 0
    limit: int = 24
    offset: int = 0
    items: list[BrokerRecommendationBoardItem] = Field(default_factory=list)
    evidence_boundary: str


class CrossAssetReferenceCategory(BaseModel):
    name: str
    count: int


class CrossAssetFuturesExpiry(BaseModel):
    ts_code: str
    name: str
    exchange: str
    delist_date: date | None = None
    last_delivery_date: date | None = None


class CrossAssetReferenceObservation(BaseModel):
    observed_on: date
    status: Literal["succeeded", "partial", "failed"]
    futures_active_count: int
    hk_listed_count: int
    fx_instrument_count: int
    rejected_count: int
    hard_violation_count: int
    futures_change_ratio: Decimal | None = None
    hk_change_ratio: Decimal | None = None
    fx_change_ratio: Decimal | None = None
    issue_codes: list[str] = Field(default_factory=list)


class CrossAssetReferenceStability(BaseModel):
    status: Literal["accumulating", "blocked", "ready_for_review"] = "accumulating"
    clean_observation_count: int = 0
    required_observation_count: int = 5
    observed_span_days: int = 0
    required_span_days: int = 28
    next_stage_locked: bool = True
    schedule: str = "每周最后一个开放交易日19:15，20:00最多补偿一次"
    latest_observation: CrossAssetReferenceObservation | None = None
    observations: list[CrossAssetReferenceObservation] = Field(default_factory=list)


class CrossAssetOverviewState(BaseModel):
    status: Literal["ready", "partial", "unavailable"]
    reference_phase2_status: Literal["ready", "partial", "unavailable"] = "unavailable"
    as_of: date
    fund_count: int = 0
    fund_observed_on: date | None = None
    fund_categories: list[CrossAssetFundCategory] = Field(default_factory=list)
    macro_indicators: list[CrossAssetMacroIndicator] = Field(default_factory=list)
    macro_events: list[CrossAssetMacroEvent] = Field(default_factory=list)
    macro_cockpit_window_end: date | None = None
    macro_calendar_window_status: Literal["ready", "calendar_unavailable"] = "calendar_unavailable"
    macro_priority_rule: str = "official-release-attention-v1"
    broker_month: date | None = None
    broker_count: int = 0
    broker_security_count: int = 0
    broker_consensus: list[CrossAssetBrokerConsensus] = Field(default_factory=list)
    futures_contract_count: int = 0
    futures_observed_on: date | None = None
    futures_exchanges: list[CrossAssetReferenceCategory] = Field(default_factory=list)
    futures_near_expiry: list[CrossAssetFuturesExpiry] = Field(default_factory=list)
    hk_security_count: int = 0
    hk_observed_on: date | None = None
    hk_markets: list[CrossAssetReferenceCategory] = Field(default_factory=list)
    fx_instrument_count: int = 0
    fx_observed_on: date | None = None
    fx_classes: list[CrossAssetReferenceCategory] = Field(default_factory=list)
    reference_stability: CrossAssetReferenceStability = Field(
        default_factory=CrossAssetReferenceStability
    )
    evidence_boundary: str


class SecurityBollingerHistoryPoint(BaseModel):
    trade_date: date
    bandwidth: Decimal


class SecurityTechnicalIndicatorPoint(BaseModel):
    trade_date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    amount: Decimal
    ma5: Decimal | None = None
    ma10: Decimal | None = None
    ma20: Decimal | None = None
    ma60: Decimal | None = None
    boll_upper: Decimal | None = None
    boll_middle: Decimal | None = None
    boll_lower: Decimal | None = None
    macd_dif: Decimal | None = None
    macd_dea: Decimal | None = None
    macd_histogram: Decimal | None = None
    kdj_k: Decimal | None = None
    kdj_d: Decimal | None = None
    kdj_j: Decimal | None = None
    rsi14: Decimal | None = None


class SecurityTechnicalResonanceItem(BaseModel):
    code: Literal["trend", "momentum", "short_position", "volatility", "volume_price"]
    label: str
    direction: Literal["bullish", "bearish", "neutral", "unknown"]
    state: str
    evidence: str


class SecurityTechnicalResonanceState(BaseModel):
    status: Literal["aligned", "conflicted", "neutral", "insufficient"]
    direction: Literal["bullish", "bearish", "mixed", "neutral", "unknown"]
    label: str
    bullish_count: int = 0
    bearish_count: int = 0
    neutral_count: int = 0
    items: list[SecurityTechnicalResonanceItem] = Field(default_factory=list)
    methodology: str
    evidence_boundary: str


class SecurityTechnicalPositionState(BaseModel):
    status: Literal["ready", "unavailable"]
    ts_code: str
    trade_date: date | None = None
    requested_cutoff: date
    inputs_aligned: bool
    indicator_version: Literal["bollinger-20-2-252pct-v1"] = "bollinger-20-2-252pct-v1"
    window: int = 20
    standard_deviation_multiplier: int = 2
    percentile_window: int = 252
    minimum_bandwidth_history: int = 120
    history_count: int
    price_source: str | None = None
    factor_version: str | None = None
    adjusted_close: Decimal | None = None
    upper_band: Decimal | None = None
    middle_band: Decimal | None = None
    lower_band: Decimal | None = None
    percent_b: Decimal | None = None
    position_state: str
    bandwidth: Decimal | None = None
    bandwidth_percentile_252: Decimal | None = None
    bandwidth_change_5d: Decimal | None = None
    bandwidth_change_rate_5d: Decimal | None = None
    bandwidth_change_percentile_252: Decimal | None = None
    bandwidth_state: str
    observed_tradeable: bool | None = None
    liquidity_20: Decimal | None = None
    liquidity_evidence_ready: bool
    squeeze_highlight_eligible: bool
    history: list[SecurityBollingerHistoryPoint]
    indicator_suite_version: Literal["security-technical-suite-v1.0.0"] = (
        "security-technical-suite-v1.0.0"
    )
    indicator_series: list[SecurityTechnicalIndicatorPoint] = Field(default_factory=list)
    resonance: SecurityTechnicalResonanceState | None = None
    unavailable_reason: str | None = None
    evidence_boundary: str


class SecurityChipDistributionPoint(BaseModel):
    price: Decimal
    percent: Decimal


class SecurityChipDistributionState(BaseModel):
    status: Literal["ready", "unavailable"]
    ts_code: str
    requested_cutoff: date
    trade_date: date | None = None
    source: Literal["tushare"] = "tushare"
    availability_scope: Literal["post_close"] = "post_close"
    model_estimate: Literal[True] = True
    algorithm_version: Literal["tushare-triangular-distribution"] = (
        "tushare-triangular-distribution"
    )
    historical_low: Decimal | None = None
    historical_high: Decimal | None = None
    cost_5pct: Decimal | None = None
    cost_15pct: Decimal | None = None
    cost_50pct: Decimal | None = None
    cost_85pct: Decimal | None = None
    cost_95pct: Decimal | None = None
    weighted_average: Decimal | None = None
    winner_rate: Decimal | None = None
    distribution: list[SecurityChipDistributionPoint] = Field(default_factory=list)
    unavailable_reason: str | None = None
    evidence_boundary: str


class SecurityChipHistoryState(BaseModel):
    status: Literal["ready", "partial", "unavailable"]
    ts_code: str
    requested_cutoff: date
    requested_window: int = Field(ge=1, le=20)
    available_count: int = Field(ge=0)
    missing_dates: list[date] = Field(default_factory=list)
    snapshots: list[SecurityChipDistributionState] = Field(default_factory=list)
    source: Literal["PostgreSQL · tushare"] = "PostgreSQL · tushare"
    model_estimate: Literal[True] = True
    evidence_boundary: str


class MarketFactorStyleItem(BaseModel):
    factor_code: str
    label: str
    low_label: str
    high_label: str
    low_return: Decimal | None = None
    high_return: Decimal | None = None
    spread: Decimal | None = None
    low_sample_count: int
    high_sample_count: int


class MarketFactorStyleState(BaseModel):
    trade_date: date | None = None
    source: str = "PostgreSQL · daily_factor_processed + daily_bar"
    status: Literal["available", "unavailable"]
    items: list[MarketFactorStyleItem]
    boundary: str


class MarketDragonTigerSummary(BaseModel):
    event_count: int
    security_count: int
    industry_count: int
    net_amount: Decimal
    institutional_net_amount: Decimal
    institutional_security_count: int
    industry_matched_count: int
    industry_unmatched_count: int


class MarketDragonTigerIndustryItem(BaseModel):
    industry_code: str | None = None
    industry_name: str
    event_count: int
    security_count: int
    net_amount: Decimal
    institutional_net_amount: Decimal
    net_buy_count: int
    net_sell_count: int
    latest_trade_date: date


class MarketDragonTigerEventItem(BaseModel):
    ts_code: str
    name: str
    trade_date: date
    industry_code: str | None = None
    industry_name: str
    close: Decimal | None = None
    pct_change: Decimal | None = None
    turnover_rate: Decimal | None = None
    amount: Decimal | None = None
    l_sell: Decimal | None = None
    l_buy: Decimal | None = None
    net_amount: Decimal | None = None
    net_rate: Decimal | None = None
    reasons: list[str]
    reason_count: int
    seat_count: int
    institutional_net_amount: Decimal
    daily_value_conflict: bool
    source: str
    source_batch_ids: list[UUID]


class MarketDragonTigerSeatItem(BaseModel):
    trade_date: date
    exalter: str
    side: Literal["buy", "sell"]
    buy_amount: Decimal | None = None
    buy_rate: Decimal | None = None
    sell_amount: Decimal | None = None
    sell_rate: Decimal | None = None
    net_buy: Decimal | None = None
    reason: str | None = None
    is_institutional: bool
    source: str
    source_batch_id: UUID


class MarketDragonTigerInstitutionAlignment(BaseModel):
    eligible_event_count: int
    aligned_event_count: int
    alignment_ratio: Decimal | None = None


class MarketDragonTigerOutcomeItem(BaseModel):
    horizon: Literal[1, 3, 5]
    eligible_event_count: int
    mature_sample_count: int
    unavailable_count: int
    positive_count: int
    average_return: Decimal | None = None
    median_return: Decimal | None = None
    positive_ratio: Decimal | None = None


class MarketDragonTigerRepeatSecurity(BaseModel):
    ts_code: str
    name: str
    industry_name: str
    event_day_count: int
    longest_streak: int
    latest_trade_date: date
    cumulative_net_amount: Decimal
    institutional_net_amount: Decimal
    mature_t5_count: int
    average_t5_return: Decimal | None = None


class MarketDragonTigerIndustryTrend(BaseModel):
    industry_name: str
    recent_event_count: int
    previous_event_count: int
    recent_net_amount: Decimal
    previous_net_amount: Decimal
    net_amount_change: Decimal
    direction: Literal["increase", "decrease", "unchanged"]


class MarketDragonTigerActiveSeat(BaseModel):
    exalter: str
    appearance_count: int
    security_day_count: int
    security_count: int
    buy_appearance_count: int
    sell_appearance_count: int


class MarketDragonTigerAnalytics(BaseModel):
    analysis_window: Literal[20] = 20
    trade_dates: list[date]
    market_data_as_of: date | None = None
    adjusted_price_coverage_ratio: Decimal
    institutional_alignment: MarketDragonTigerInstitutionAlignment
    outcomes: list[MarketDragonTigerOutcomeItem]
    repeated_securities: list[MarketDragonTigerRepeatSecurity]
    industry_trends: list[MarketDragonTigerIndustryTrend]
    active_seats: list[MarketDragonTigerActiveSeat]
    evidence_boundary: str


class MarketDragonTigerState(BaseModel):
    status: Literal["ok"] = "ok"
    as_of: date
    start_date: date
    window: Literal[1, 5, 20]
    trade_dates: list[date]
    availability_scope: Literal["post_close"] = "post_close"
    classification_source: Literal["SW2021"] = "SW2021"
    market_latest_trade_date: date | None = None
    freshness_status: Literal[
        "updated",
        "not_synced",
        "provider_pending",
        "syncing",
        "sync_failed",
    ] = "updated"
    freshness_message: str = "龙虎榜与行情日期已对齐"
    latest_batch_completed_at: datetime | None = None
    sources: list[str]
    source_batch_ids: list[UUID]
    industry_coverage_ratio: Decimal
    event_returned_count: int
    events_truncated: bool
    warnings: list[str]
    selected_industry: str | None = None
    selected_ts_code: str | None = None
    summary: MarketDragonTigerSummary
    industries: list[MarketDragonTigerIndustryItem]
    events: list[MarketDragonTigerEventItem]
    seats: list[MarketDragonTigerSeatItem]
    analytics: MarketDragonTigerAnalytics
    evidence_boundary: str


class AdjustmentFactorItem(BaseModel):
    ts_code: str
    trade_date: date
    adj_factor: Decimal
    source: str
    source_batch_id: UUID
    quality_status: str


class AdjustmentFactorSeriesResponse(BaseModel):
    ts_code: str
    items: list[AdjustmentFactorItem]


class DividendEventItem(BaseModel):
    event_key: str
    ts_code: str
    end_date: date
    ann_date: date | None = None
    known_at: date
    div_proc: str | None = None
    stk_div: Decimal | None = None
    stk_bo_rate: Decimal | None = None
    stk_co_rate: Decimal | None = None
    cash_div: Decimal | None = None
    cash_div_tax: Decimal | None = None
    record_date: date | None = None
    ex_date: date | None = None
    pay_date: date | None = None
    div_listdate: date | None = None
    imp_ann_date: date | None = None
    base_date: date | None = None
    base_share: Decimal | None = None
    source: str
    quality_status: str


class DividendEventSeriesResponse(BaseModel):
    ts_code: str
    as_of: date
    items: list[DividendEventItem]


class TradingHaltItem(BaseModel):
    event_key: str
    ts_code: str
    trade_date: date
    suspend_type: Literal["S", "R"]
    suspend_timing: str | None = None
    known_at: date
    source: str
    quality_status: str


class TradingHaltSeriesResponse(BaseModel):
    ts_code: str
    as_of: date
    items: list[TradingHaltItem]


class FactorCalculationRequest(BaseModel):
    start_date: date = date(2014, 1, 1)
    end_date: date = Field(default_factory=current_date)

    @model_validator(mode="after")
    def validate_range(self) -> "FactorCalculationRequest":
        if self.start_date > self.end_date:
            raise ValueError("因子计算开始日期不能晚于结束日期")
        if self.end_date > current_date():
            raise ValueError("因子计算结束日期不能晚于当前日期")
        return self


class FactorRunCreated(BaseModel):
    run_id: UUID
    status: Literal["running"]


class FactorRunState(BaseModel):
    id: UUID
    status: Literal["running", "succeeded", "failed"]
    requested_start: date
    requested_end: date
    factor_version: str
    row_count: int
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class FactorDefinitionItem(BaseModel):
    factor_code: str
    factor_name: str
    category: str
    formula: str
    lookback_trade_days: int
    direction: Literal["positive", "negative", "research"]
    version: str
    status: Literal["draft", "active", "retired"]
    updated_at: datetime


class FactorOverviewState(BaseModel):
    active_factor_count: int = 0
    snapshot_count: int = 0
    valid_snapshot_count: int = 0
    warmup_snapshot_count: int = 0
    input_mismatch_count: int = 0
    observed_tradeable_count: int = 0
    earliest_trade_date: date | None = None
    latest_trade_date: date | None = None
    covered_trade_days: int = 0
    covered_securities: int = 0
    last_calculated_at: datetime | None = None
    factor_version: str | None = None


class FactorSnapshotItem(BaseModel):
    ts_code: str
    trade_date: date
    signal_available_date: date | None = None
    raw_close: Decimal
    hfq_close: Decimal
    qfq_close: Decimal | None = None
    return_1d: Decimal | None = None
    momentum_20: Decimal | None = None
    reversal_5: Decimal | None = None
    volatility_20: Decimal | None = None
    liquidity_20: Decimal | None = None
    size_log_mv: Decimal | None = None
    is_suspended: bool
    has_positive_volume: bool
    observed_tradeable: bool
    factor_version: str
    quality_status: str
    calculated_at: datetime


class FactorSnapshotSeriesResponse(BaseModel):
    ts_code: str
    qfq_anchor_date: date
    items: list[FactorSnapshotItem]


class FactorResearchRequest(BaseModel):
    start_date: date = date(2014, 1, 1)
    end_date: date = Field(default_factory=current_date)

    @model_validator(mode="after")
    def validate_range(self) -> "FactorResearchRequest":
        if self.start_date > self.end_date:
            raise ValueError("因子研究开始日期不能晚于结束日期")
        if self.end_date > current_date():
            raise ValueError("因子研究结束日期不能晚于当前日期")
        return self


class FactorResearchRunState(BaseModel):
    id: UUID
    status: Literal["running", "succeeded", "failed"]
    stage: str
    progress_percent: int
    requested_start: date
    requested_end: date
    preprocessing_version: str
    processed_row_count: int
    evaluation_row_count: int
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class FactorResearchOverviewState(BaseModel):
    preprocessing_version: str | None = None
    processed_row_count: int = 0
    processed_trade_days: int = 0
    processed_securities: int = 0
    evaluation_row_count: int = 0
    earliest_trade_date: date | None = None
    latest_trade_date: date | None = None
    calculated_at: datetime | None = None
    calculation_run_id: UUID | None = None
    status: str | None = None
    completed_at: datetime | None = None
    latest_run_id: UUID | None = None
    latest_run_status: str | None = None
    latest_run_stage: str | None = None
    latest_run_progress_percent: int | None = None
    winsorization_method: str = "median_3_scaled_mad"
    missing_value_policy: str = "complete_case"
    standardization_method: str = "cross_sectional_zscore"
    size_neutralization_enabled: bool = True
    industry_neutralization_enabled: bool = False
    industry_neutralization_reason: str = (
        "SW2021历史成员已用于隔离基本面复核；生产基础因子行业中性化仍待独立验收"
    )
    label_definition: str = "信号可用日开盘至第5/10/20个交易日收盘的后复权毛收益"


class FundamentalFactorSummaryItem(BaseModel):
    factor_code: str
    factor_name: str
    observation_months: int
    eligible_months: int
    average_coverage: float | None = None
    mean_rank_ic: float | None = None
    rank_ic_stddev: float | None = None
    positive_rank_ic_ratio: float | None = None
    half_a: float | None = None
    half_b: float | None = None
    average_industry_coverage: float | None = None
    mean_industry_neutral_rank_ic: float | None = None
    industry_neutral_rank_ic_stddev: float | None = None
    industry_positive_rank_ic_ratio: float | None = None
    industry_half_a: float | None = None
    industry_half_b: float | None = None
    readiness_status: Literal["not_ready", "research_only", "candidate"]
    reasons: list[str]


class FundamentalFactorResearchState(BaseModel):
    run_id: UUID | None = None
    status: Literal["unavailable", "succeeded"]
    requested_start: date | None = None
    requested_end: date | None = None
    research_version: str | None = None
    completed_at: datetime | None = None
    production_scoring_changed: bool = False
    summaries: list[FundamentalFactorSummaryItem]


class FactorEvaluationSummaryItem(BaseModel):
    factor_code: str
    factor_name: str
    direction: Literal["positive", "negative", "research"]
    horizon_days: Literal[5, 10, 20]
    evaluated_trade_days: int
    earliest_trade_date: date
    latest_trade_date: date
    average_sample_count: float
    mean_ic: float | None = None
    ic_stddev: float | None = None
    icir: float | None = None
    mean_rank_ic: float | None = None
    rank_ic_stddev: float | None = None
    rank_icir: float | None = None
    positive_rank_ic_ratio: float
    mean_q1_return: float | None = None
    mean_q2_return: float | None = None
    mean_q3_return: float | None = None
    mean_q4_return: float | None = None
    mean_q5_return: float | None = None
    mean_long_short_return: float | None = None


class FactorEvaluationSeriesItem(BaseModel):
    trade_date: date
    evaluation_available_date: date
    sample_count: int
    ic: float | None = None
    rank_ic: float | None = None
    q1_return: float | None = None
    q2_return: float | None = None
    q3_return: float | None = None
    q4_return: float | None = None
    q5_return: float | None = None
    long_short_return: float | None = None
    rolling_60_ic: float | None = None
    rolling_60_rank_ic: float | None = None
    preprocessing_version: str


class FactorEvaluationSeriesResponse(BaseModel):
    factor_code: str
    horizon_days: Literal[5, 10, 20]
    as_of: date
    items: list[FactorEvaluationSeriesItem]


class FactorQuintileDiagnosticItem(BaseModel):
    quantile: Literal[1, 2, 3, 4, 5]
    mean_forward_return: float | None = None


class FactorPeriodDiagnosticItem(BaseModel):
    period: str
    period_start: date
    period_end: date
    observation_count: int
    mean_ic: float | None = None
    mean_rank_ic: float | None = None
    positive_rank_ic_ratio: float | None = None
    mean_long_short_return: float | None = None


class FactorIcDistributionBin(BaseModel):
    label: str
    lower_bound: float | None = None
    upper_bound: float | None = None
    observation_count: int
    share: float


class FactorCandidateEvidenceState(BaseModel):
    research_frequency: Literal["monthly"]
    lifecycle_status: str
    candidate_version: str
    preprocessing_version: str
    backtest_version: str | None = None
    standardized_snapshot_count: int
    observation_periods: int
    gross_compound_return: Decimal | None = None
    net_compound_return: Decimal | None = None
    maximum_drawdown: Decimal | None = None
    average_turnover: Decimal | None = None
    total_transaction_cost_cny: Decimal | None = None
    positive_net_period_ratio: Decimal | None = None
    point_in_time_violation_count: int
    lineage_gap_count: int
    evidence_status: Literal["not_ready", "evidence_ready"]
    reasons: list[str]
    production_weight: Decimal
    production_ranking_enabled: bool
    automatic_execution_allowed: bool


class FactorDiagnosticsState(BaseModel):
    factor_code: str
    factor_name: str
    prior_direction: Literal["positive", "negative", "research"]
    horizon_days: Literal[5, 10, 20]
    as_of: date
    calculation_version: Literal[
        "factor-diagnostics-v1.0",
        "pit-candidate-diagnostics-v1.0",
    ]
    diagnostic_mode: Literal["daily_factor", "pit_candidate"] = "daily_factor"
    observation_unit: Literal["trading_day", "month_end"] = "trading_day"
    supported_horizons: list[Literal[5, 10, 20]]
    factor_trade_date_start: date | None = None
    factor_trade_date_end: date | None = None
    evaluation_available_date_end: date | None = None
    observation_count: int
    quintiles: list[FactorQuintileDiagnosticItem]
    monotonicity_correlation: float | None = None
    monotonicity_state: Literal["increasing", "decreasing", "mixed", "unavailable"]
    yearly: list[FactorPeriodDiagnosticItem]
    quarterly: list[FactorPeriodDiagnosticItem]
    ic_distribution: list[FactorIcDistributionBin]
    candidate_evidence: FactorCandidateEvidenceState | None = None
    evidence_boundary: str


class LinearModelRequest(BaseModel):
    train_start: date = date(2014, 1, 30)
    train_end: date = date(2019, 12, 2)
    train_half_a_end: date = date(2016, 12, 30)
    validation_start: date = date(2020, 2, 3)
    validation_end: date = date(2022, 12, 1)
    test_start: date = date(2023, 2, 1)
    test_end: date = date(2026, 7, 1)
    minimum_signal_amount_cny: int = Field(default=20_000_000, gt=0)
    top_n: int = Field(default=100, ge=20, le=500)
    rebalance_interval_days: int = Field(default=5, ge=1, le=60)
    round_trip_cost_bps: float = Field(default=30.0, ge=0, le=500)

    @model_validator(mode="after")
    def validate_splits(self) -> "LinearModelRequest":
        ordered = (
            self.train_start
            <= self.train_half_a_end
            < self.train_end
            < self.validation_start
            <= self.validation_end
            < self.test_start
            <= self.test_end
        )
        if not ordered:
            raise ValueError("训练、验证和测试区间必须严格按时间顺序隔离")
        if self.test_end > current_date():
            raise ValueError("测试结束日期不能晚于当前日期")
        return self


class LinearModelRunState(BaseModel):
    id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "candidate", "rejected"]
    stage: str
    progress_percent: int
    preprocessing_version: str
    primary_horizon_days: Literal[20]
    train_start: date
    train_end: date
    train_half_a_end: date
    validation_start: date
    validation_end: date
    test_start: date
    test_end: date
    minimum_signal_amount_cny: Decimal
    top_n: int
    rebalance_interval_days: int
    round_trip_cost_bps: Decimal
    scored_row_count: int
    evaluation_row_count: int
    rebalance_row_count: int
    validation_gate_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class LinearModelOverviewState(BaseModel):
    run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    preprocessing_version: str | None = None
    primary_horizon_days: int = 20
    train_start: date | None = None
    train_end: date | None = None
    validation_start: date | None = None
    validation_end: date | None = None
    test_start: date | None = None
    test_end: date | None = None
    minimum_signal_amount_cny: Decimal | None = None
    top_n: int | None = None
    rebalance_interval_days: int | None = None
    round_trip_cost_bps: Decimal | None = None
    scored_row_count: int = 0
    evaluation_row_count: int = 0
    rebalance_row_count: int = 0
    validation_gate_passed: bool | None = None
    completed_at: datetime | None = None
    historical_st_filter_enabled: bool = False
    historical_price_limit_filter_enabled: bool = False
    result_boundary: str = "研究候选诊断；缺少历史ST与涨跌停状态，不属于完整交易回测"


class LinearModelWeightItem(BaseModel):
    factor_code: str
    factor_name: str
    train_half_a_days: int
    train_half_a_mean_rank_ic: float | None = None
    train_half_b_days: int
    train_half_b_mean_rank_ic: float | None = None
    included: bool
    learned_sign: int | None = None
    weight: float
    exclusion_reason: str | None = None


class LinearModelPeriodMetricItem(BaseModel):
    period: Literal["train", "validation", "test"]
    horizon_days: Literal[5, 10, 20]
    evaluated_trade_days: int
    average_sample_count: float
    mean_ic: float | None = None
    icir: float | None = None
    mean_rank_ic: float | None = None
    rank_icir: float | None = None
    positive_rank_ic_ratio: float
    mean_q1_return: float | None = None
    mean_q5_return: float | None = None
    mean_long_short_return: float | None = None
    earliest_trade_date: date
    latest_trade_date: date


class LinearModelPortfolioMetricItem(BaseModel):
    period: Literal["validation", "test"]
    rebalance_count: int
    average_selected_count: float
    average_one_way_turnover: float
    mean_gross_return: float | None = None
    mean_net_return: float | None = None
    cumulative_gross_return: float | None = None
    cumulative_net_return: float | None = None
    positive_net_return_ratio: float
    worst_net_return: float | None = None


class LinearModelRebalanceItem(BaseModel):
    period: Literal["validation", "test"]
    signal_trade_date: date
    entry_date: date
    exit_date: date
    evaluation_available_date: date
    selected_count: int
    overlap_count: int
    one_way_turnover: float
    gross_return: float | None = None
    friction_cost: float
    net_return: float | None = None


class LinearModelRebalanceResponse(BaseModel):
    as_of: date
    items: list[LinearModelRebalanceItem]


class LinearModelConstituentItem(BaseModel):
    period: Literal["validation", "test"]
    signal_trade_date: date
    ts_code: str
    name: str
    selection_rank: int
    model_score: float
    signal_amount_cny: Decimal
    entry_date: date
    exit_date: date
    evaluation_available_date: date
    forward_return_5: float


class LinearModelConstituentResponse(BaseModel):
    signal_trade_date: date
    as_of: date
    items: list[LinearModelConstituentItem]


class TurnoverControlRequest(BaseModel):
    evaluation_start: date = date(2020, 2, 3)
    evaluation_end: date = date(2026, 7, 1)
    target_size: int = Field(default=100, ge=20, le=500)
    retention_rank: int = Field(default=150, ge=20, le=1000)
    rebalance_interval_days: int = Field(default=10, ge=1, le=60)
    holding_horizon_days: Literal[10] = 10
    minimum_signal_amount_cny: int = Field(default=20_000_000, gt=0)
    round_trip_cost_bps: float = Field(default=30.0, ge=0, le=500)

    @model_validator(mode="after")
    def validate_turnover_control(self) -> "TurnoverControlRequest":
        if self.evaluation_start >= self.evaluation_end:
            raise ValueError("评估开始日期必须早于结束日期")
        if self.evaluation_end > current_date():
            raise ValueError("评估结束日期不能晚于当前日期")
        if self.retention_rank < self.target_size:
            raise ValueError("持仓保留排名不得小于目标持仓数")
        return self


class TurnoverControlRunState(BaseModel):
    id: UUID
    base_model_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "shadow", "rejected"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    target_size: int
    retention_rank: int
    rebalance_interval_days: int
    holding_horizon_days: Literal[10]
    minimum_signal_amount_cny: Decimal
    round_trip_cost_bps: Decimal
    rebalance_row_count: int
    constituent_row_count: int
    shadow_gate_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class TurnoverControlOverviewState(BaseModel):
    run_id: UUID | None = None
    base_model_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    target_size: int | None = None
    retention_rank: int | None = None
    rebalance_interval_days: int | None = None
    holding_horizon_days: int = 10
    minimum_signal_amount_cny: Decimal | None = None
    round_trip_cost_bps: Decimal | None = None
    rebalance_row_count: int = 0
    constituent_row_count: int = 0
    shadow_gate_passed: bool | None = None
    completed_at: datetime | None = None
    result_boundary: str = (
        "历史区间已被研究人员观察；结果仅用于影子研究，且缺少历史ST和涨跌停状态，"
        "不构成完整回测或实盘建议。"
    )


class TurnoverControlMetricItem(BaseModel):
    variant: Literal["control_top100", "buffered_top100_r150"]
    fold_label: str
    fold_start: date
    fold_end: date
    rebalance_count: int
    average_selected_count: float
    average_one_way_turnover: float
    mean_gross_return: float
    mean_net_return: float
    cumulative_gross_return: float
    cumulative_net_return: float
    positive_net_return_ratio: float
    worst_net_return: float


class TurnoverControlRebalanceItem(BaseModel):
    variant: Literal["control_top100", "buffered_top100_r150"]
    fold_year: int
    signal_trade_date: date
    entry_date: date
    exit_date: date
    evaluation_available_date: date
    selected_count: int
    overlap_count: int
    one_way_turnover: float
    gross_return: float
    friction_cost: float
    net_return: float


class TurnoverControlRebalanceResponse(BaseModel):
    as_of: date
    items: list[TurnoverControlRebalanceItem]


class TurnoverControlConstituentItem(BaseModel):
    variant: Literal["control_top100", "buffered_top100_r150"]
    fold_year: int
    signal_trade_date: date
    ts_code: str
    name: str
    candidate_rank: int
    selection_reason: Literal["top_rank", "retained", "buffer_fill"]
    model_score: float
    signal_amount_cny: Decimal
    entry_date: date
    exit_date: date
    evaluation_available_date: date
    forward_return_10: float


class TurnoverControlConstituentResponse(BaseModel):
    signal_trade_date: date
    variant: Literal["control_top100", "buffered_top100_r150"]
    as_of: date
    items: list[TurnoverControlConstituentItem]


ScoreStabilityVariant = Literal[
    "raw_top100",
    "smoothed_top100",
    "smoothed_turnover_cap20",
]


class ScoreStabilityRequest(BaseModel):
    evaluation_start: date = date(2020, 2, 3)
    evaluation_end: date = date(2026, 7, 1)
    smoothing_window_days: Literal[5] = 5
    target_size: int = Field(default=100, ge=20, le=500)
    max_replacements: int = Field(default=20, ge=1, le=500)
    rebalance_interval_days: int = Field(default=10, ge=1, le=60)
    holding_horizon_days: Literal[10] = 10
    minimum_signal_amount_cny: int = Field(default=20_000_000, gt=0)
    round_trip_cost_bps: float = Field(default=30.0, ge=0, le=500)

    @model_validator(mode="after")
    def validate_score_stability(self) -> "ScoreStabilityRequest":
        if self.evaluation_start >= self.evaluation_end:
            raise ValueError("评估开始日期必须早于结束日期")
        if self.evaluation_end > current_date():
            raise ValueError("评估结束日期不能晚于当前日期")
        if self.max_replacements > self.target_size:
            raise ValueError("每期最大替换数不得大于目标持仓数")
        return self


class ScoreStabilityRunState(BaseModel):
    id: UUID
    base_model_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "shadow", "rejected"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    smoothing_window_days: Literal[5]
    target_size: int
    max_replacements: int
    rebalance_interval_days: int
    holding_horizon_days: Literal[10]
    minimum_signal_amount_cny: Decimal
    round_trip_cost_bps: Decimal
    rebalance_row_count: int
    constituent_row_count: int
    shadow_gate_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class ScoreStabilityOverviewState(BaseModel):
    run_id: UUID | None = None
    base_model_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    smoothing_window_days: int = 5
    target_size: int | None = None
    max_replacements: int | None = None
    rebalance_interval_days: int | None = None
    holding_horizon_days: int = 10
    minimum_signal_amount_cny: Decimal | None = None
    round_trip_cost_bps: Decimal | None = None
    rebalance_row_count: int = 0
    constituent_row_count: int = 0
    shadow_gate_passed: bool | None = None
    completed_at: datetime | None = None
    result_boundary: str = (
        "历史区间已被观察；结果仅用于影子研究。缺少完整历史ST和涨跌停状态，"
        "不构成完整回测或实盘建议。"
    )


class ScoreStabilityMetricItem(BaseModel):
    variant: ScoreStabilityVariant
    fold_label: str
    fold_start: date
    fold_end: date
    rebalance_count: int
    average_selected_count: float
    average_one_way_turnover: float
    mean_gross_return: float
    mean_net_return: float
    cumulative_gross_return: float
    cumulative_net_return: float
    positive_net_return_ratio: float
    worst_net_return: float


class ScoreStabilityRebalanceItem(BaseModel):
    variant: ScoreStabilityVariant
    fold_year: int
    signal_trade_date: date
    entry_date: date
    exit_date: date
    evaluation_available_date: date
    selected_count: int
    overlap_count: int
    forced_exit_count: int
    one_way_turnover: float
    gross_return: float
    friction_cost: float
    net_return: float


class ScoreStabilityRebalanceResponse(BaseModel):
    as_of: date
    items: list[ScoreStabilityRebalanceItem]


class ScoreStabilityConstituentItem(BaseModel):
    variant: ScoreStabilityVariant
    fold_year: int
    signal_trade_date: date
    ts_code: str
    name: str
    raw_rank: int
    smoothed_rank: int
    selection_reason: Literal[
        "raw_rank",
        "smoothed_rank",
        "initial",
        "retained",
        "cap_replacement",
    ]
    raw_score: float
    smoothed_score: float
    smoothing_observations: Literal[5]
    signal_amount_cny: Decimal
    entry_date: date
    exit_date: date
    evaluation_available_date: date
    forward_return_10: float


class ScoreStabilityConstituentResponse(BaseModel):
    signal_trade_date: date
    variant: ScoreStabilityVariant
    as_of: date
    items: list[ScoreStabilityConstituentItem]


class ExecutablePortfolioRequest(BaseModel):
    evaluation_start: date = date(2020, 2, 3)
    evaluation_end: date = date(2026, 7, 1)
    smoothing_window_days: Literal[5] = 5
    target_size: int = Field(default=100, ge=20, le=500)
    max_active_replacements: int = Field(default=20, ge=1, le=500)
    rebalance_interval_days: int = Field(default=10, ge=1, le=60)
    holding_horizon_days: Literal[10] = 10
    minimum_signal_amount_cny: int = Field(default=20_000_000, gt=0)
    round_trip_cost_bps: float = Field(default=30.0, ge=0, le=500)

    @model_validator(mode="after")
    def validate_executable_portfolio(self) -> "ExecutablePortfolioRequest":
        if self.evaluation_start >= self.evaluation_end:
            raise ValueError("评估开始日期必须早于结束日期")
        if self.evaluation_end > current_date():
            raise ValueError("评估结束日期不能晚于当前日期")
        if self.max_active_replacements > self.target_size:
            raise ValueError("主动替换数不得大于目标持仓数")
        return self


class ExecutablePortfolioRunState(BaseModel):
    id: UUID
    base_model_run_id: UUID
    base_score_stability_run_id: UUID
    tradeability_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "shadow", "rejected"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    smoothing_window_days: Literal[5]
    target_size: int
    max_active_replacements: int
    rebalance_interval_days: int
    holding_horizon_days: Literal[10]
    minimum_signal_amount_cny: Decimal
    round_trip_cost_bps: Decimal
    rebalance_row_count: int
    constituent_row_count: int
    order_audit_row_count: int
    blocked_buy_row_count: int
    blocked_sell_row_count: int
    missing_snapshot_row_count: int
    illegal_execution_row_count: int
    unevaluable_rebalance_count: int
    shadow_gate_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class ExecutablePortfolioOverviewState(BaseModel):
    run_id: UUID | None = None
    base_model_run_id: UUID | None = None
    base_score_stability_run_id: UUID | None = None
    tradeability_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    smoothing_window_days: int = 5
    target_size: int | None = None
    max_active_replacements: int | None = None
    rebalance_interval_days: int | None = None
    holding_horizon_days: int = 10
    minimum_signal_amount_cny: Decimal | None = None
    round_trip_cost_bps: Decimal | None = None
    rebalance_row_count: int = 0
    constituent_row_count: int = 0
    order_audit_row_count: int = 0
    blocked_buy_row_count: int = 0
    blocked_sell_row_count: int = 0
    missing_snapshot_row_count: int = 0
    illegal_execution_row_count: int = 0
    unevaluable_rebalance_count: int = 0
    shadow_gate_passed: bool | None = None
    completed_at: datetime | None = None
    result_boundary: str = (
        "历史区间已经被观察，结果仅用于影子研究。"
        "方向可交易不等同于真实成交，诊断不构成收益预测或实盘建议。"
    )


class ExecutablePortfolioMetricItem(BaseModel):
    fold_label: str
    fold_start: date
    fold_end: date
    rebalance_count: int
    evaluable_rebalance_count: int
    average_selected_count: float
    average_one_way_turnover: float
    mean_gross_return: float | None = None
    mean_net_return: float | None = None
    cumulative_gross_return: float | None = None
    cumulative_net_return: float | None = None
    positive_net_return_ratio: float | None = None
    worst_net_return: float | None = None
    blocked_buy_count: int
    blocked_sell_count: int


class ExecutablePortfolioRebalanceItem(BaseModel):
    fold_year: int
    signal_trade_date: date
    execution_trade_date: date
    exit_date: date
    evaluation_available_date: date
    selected_count: int
    retained_count: int
    requested_active_exit_count: int
    forced_exit_count: int
    executed_sell_count: int
    blocked_sell_count: int
    executed_buy_count: int
    blocked_buy_count: int
    missing_snapshot_count: int
    missing_return_count: int
    one_way_turnover: float
    gross_return: float | None = None
    friction_cost: float
    net_return: float | None = None
    evaluable: bool


class ExecutablePortfolioRebalanceResponse(BaseModel):
    as_of: date
    items: list[ExecutablePortfolioRebalanceItem]


class ExecutablePortfolioConstituentItem(BaseModel):
    fold_year: int
    signal_trade_date: date
    execution_trade_date: date
    ts_code: str
    name: str
    smoothed_rank: int | None = None
    selection_reason: Literal[
        "initial_buy",
        "retained",
        "active_replacement",
        "forced_replacement",
        "active_exit_blocked",
        "forced_exit_blocked",
    ]
    acquired_trade_date: date
    signal_eligible: bool
    can_buy_at_open: bool
    can_sell_at_open: bool
    restriction_reasons: list[str]
    smoothed_score: float | None = None
    signal_amount_cny: Decimal | None = None
    exit_date: date | None = None
    evaluation_available_date: date | None = None
    forward_return_10: float | None = None


class ExecutablePortfolioConstituentResponse(BaseModel):
    signal_trade_date: date
    as_of: date
    items: list[ExecutablePortfolioConstituentItem]


class ExecutablePortfolioOrderItem(BaseModel):
    signal_trade_date: date
    execution_trade_date: date
    sequence_number: int
    ts_code: str
    name: str
    side: Literal["BUY", "SELL"]
    intent_reason: Literal[
        "initial_entry",
        "active_replacement",
        "forced_exit",
        "active_exit",
        "forced_replacement",
    ]
    acquired_trade_date: date | None = None
    snapshot_found: bool
    direction_allowed: bool
    executed: bool
    restriction_reasons: list[str]


class ExecutablePortfolioOrderResponse(BaseModel):
    signal_trade_date: date
    as_of: date
    items: list[ExecutablePortfolioOrderItem]


class TerminalPositionRequest(BaseModel):
    require_complete_snapshots: Literal[True] = True
    zero_recovery_return: Decimal = Field(default=Decimal("-1"))

    @model_validator(mode="after")
    def validate_terminal_position(self) -> "TerminalPositionRequest":
        if self.zero_recovery_return != Decimal("-1"):
            raise ValueError("V1.4零回收压力情景固定为-100%")
        return self


class TerminalPositionRunState(BaseModel):
    id: UUID
    base_executable_run_id: UUID
    tradeability_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "ready", "incomplete"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    episode_count: int
    retry_row_count: int
    resolved_market_exit_count: int
    delisted_unresolved_count: int
    right_censored_count: int
    data_incomplete_count: int
    missing_snapshot_count: int
    illegal_execution_count: int
    readiness_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class TerminalPositionOverviewState(BaseModel):
    run_id: UUID | None = None
    base_executable_run_id: UUID | None = None
    tradeability_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    episode_count: int = 0
    retry_row_count: int = 0
    resolved_market_exit_count: int = 0
    delisted_unresolved_count: int = 0
    right_censored_count: int = 0
    data_incomplete_count: int = 0
    missing_snapshot_count: int = 0
    illegal_execution_count: int = 0
    readiness_passed: bool | None = None
    completed_at: datetime | None = None
    result_boundary: str = (
        "已恢复交易事件使用首个可卖开盘价；未解决事件只展示零回收压力和最后可观察市值，"
        "不生成虚假的实际收益，也不改变V1.3拒绝结论。"
    )


class TerminalPositionEpisodeItem(BaseModel):
    ts_code: str
    name: str
    acquired_trade_date: date
    first_blocked_trade_date: date
    first_blocked_reasons: list[str]
    source_order_count: int
    delist_date: date | None = None
    retry_end_date: date
    resolution_status: Literal[
        "resolved_market_exit",
        "delisted_unresolved",
        "right_censored",
        "data_incomplete",
    ]
    resolution_trade_date: date | None = None
    resolution_reasons: list[str]
    acquisition_hfq_open: Decimal | None = None
    resolution_hfq_open: Decimal | None = None
    last_observable_trade_date: date | None = None
    last_observable_hfq_close: Decimal | None = None
    realized_return: Decimal | None = None
    zero_recovery_return: Decimal | None = None
    last_observable_mark_return: Decimal | None = None
    evaluation_available_date: date


class TerminalPositionEpisodeResponse(BaseModel):
    as_of: date
    items: list[TerminalPositionEpisodeItem]


class TerminalPositionRetryItem(BaseModel):
    ts_code: str
    acquired_trade_date: date
    retry_trade_date: date
    sequence_number: int
    snapshot_found: bool
    can_sell_at_open: bool
    t_plus_one_satisfied: bool
    direction_allowed: bool
    executed: bool
    restriction_reasons: list[str]
    raw_open: Decimal | None = None
    adjustment_factor: Decimal | None = None
    hfq_open: Decimal | None = None


class TerminalPositionRetryResponse(BaseModel):
    ts_code: str
    acquired_trade_date: date
    as_of: date
    items: list[TerminalPositionRetryItem]


class PortfolioNavRequest(BaseModel):
    initial_unit_nav: Decimal = Field(default=Decimal("1"))
    side_cost_bps: Decimal = Field(default=Decimal("15"))

    @model_validator(mode="after")
    def validate_portfolio_nav(self) -> "PortfolioNavRequest":
        if self.initial_unit_nav != Decimal("1"):
            raise ValueError("V1.5初始单位净值固定为1.0")
        if self.side_cost_bps != Decimal("15"):
            raise ValueError("V1.5买卖单侧成本固定为15bp")
        return self


class PortfolioNavRunState(BaseModel):
    id: UUID
    base_executable_run_id: UUID
    terminal_position_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "scenario_ready", "incomplete"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    initial_unit_nav: Decimal
    target_size: int
    side_cost_bps: Decimal
    daily_row_count: int
    position_row_count: int
    trade_audit_row_count: int
    executed_trade_count: int
    blocked_order_count: int
    expected_duplicate_skip_count: int
    unexpected_skip_count: int
    corporate_action_audit_count: int
    stale_mark_day_count: int
    terminal_unresolved_day_count: int
    missing_execution_price_count: int
    negative_cash_day_count: int
    accounting_identity_break_count: int
    governed_nav_complete: bool | None = None
    readiness_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class PortfolioNavOverviewState(BaseModel):
    run_id: UUID | None = None
    base_executable_run_id: UUID | None = None
    terminal_position_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    initial_unit_nav: Decimal | None = None
    target_size: int | None = None
    side_cost_bps: Decimal | None = None
    daily_row_count: int = 0
    position_row_count: int = 0
    trade_audit_row_count: int = 0
    executed_trade_count: int = 0
    blocked_order_count: int = 0
    expected_duplicate_skip_count: int = 0
    unexpected_skip_count: int = 0
    corporate_action_audit_count: int = 0
    stale_mark_day_count: int = 0
    terminal_unresolved_day_count: int = 0
    missing_execution_price_count: int = 0
    negative_cash_day_count: int = 0
    accounting_identity_break_count: int = 0
    governed_nav_complete: bool | None = None
    readiness_passed: bool | None = None
    first_trade_date: date | None = None
    latest_trade_date: date | None = None
    latest_observable_nav: Decimal | None = None
    latest_zero_recovery_stress_nav: Decimal | None = None
    latest_governed_nav: Decimal | None = None
    latest_valuation_status: str | None = None
    completed_at: datetime | None = None
    result_boundary: str = (
        "单位化总账使用后复权总收益口径；最后可观察净值不是可成交净值，"
        "零回收净值只是压力情景。终端回收未知期间不得生成正式治理净值，"
        "也不改变V1.3拒绝结论。"
    )


class PortfolioNavDailyItem(BaseModel):
    trade_date: date
    opening_cash: Decimal
    buy_gross_notional: Decimal
    sell_gross_notional: Decimal
    transaction_cost: Decimal
    closing_cash: Decimal
    observable_position_value: Decimal
    stress_position_value: Decimal
    observable_nav: Decimal
    zero_recovery_stress_nav: Decimal
    governed_nav: Decimal | None = None
    observable_daily_return: Decimal | None = None
    stress_daily_return: Decimal | None = None
    governed_daily_return: Decimal | None = None
    position_count: int
    observed_mark_count: int
    stale_mark_count: int
    terminal_unresolved_count: int
    executed_trade_count: int
    blocked_order_count: int
    skipped_trade_count: int
    corporate_action_event_count: int
    valuation_status: Literal["complete", "stale_mark", "terminal_unresolved"]


class PortfolioNavDailyResponse(BaseModel):
    items: list[PortfolioNavDailyItem]


class PortfolioNavPositionItem(BaseModel):
    ts_code: str
    name: str
    acquired_trade_date: date
    economic_units: Decimal
    mark_status: Literal["observed", "stale_carried", "terminal_unresolved"]
    last_observed_trade_date: date
    hfq_close_used: Decimal
    observable_market_value: Decimal
    stress_market_value: Decimal
    observable_weight: Decimal | None = None


class PortfolioNavPositionResponse(BaseModel):
    trade_date: date
    items: list[PortfolioNavPositionItem]


class PortfolioNavTradeItem(BaseModel):
    ledger_sequence: int
    source_type: Literal["v13_order", "v14_standing_exit"]
    source_signal_trade_date: date | None = None
    source_sequence_number: int | None = None
    source_acquired_trade_date: date | None = None
    ts_code: str
    name: str
    side: Literal["BUY", "SELL"]
    source_executed: bool
    ledger_status: str
    economic_units: Decimal | None = None
    hfq_open: Decimal | None = None
    gross_notional: Decimal
    transaction_cost: Decimal
    cash_delta: Decimal
    restriction_reasons: list[str]


class PortfolioNavTradeResponse(BaseModel):
    trade_date: date
    items: list[PortfolioNavTradeItem]


class PortfolioNavCorporateActionItem(BaseModel):
    trade_date: date
    event_key: str
    ts_code: str
    name: str
    acquired_trade_date: date
    end_date: date
    known_at: date
    ex_date: date
    cash_div: Decimal | None = None
    cash_div_tax: Decimal | None = None
    stock_distribution_rate: Decimal | None = None
    economic_units: Decimal
    accounting_treatment: Literal["embedded_in_hfq_no_cash_posting"]


class PortfolioNavCorporateActionResponse(BaseModel):
    items: list[PortfolioNavCorporateActionItem]


class BrokerExecutionRequest(BaseModel):
    initial_capital_cny: Decimal = Field(default=Decimal("10000000"))
    board_lot_size: int = Field(default=100)
    commission_rate: Decimal = Field(default=Decimal("0.00025"))
    minimum_commission_cny: Decimal = Field(default=Decimal("5"))
    slippage_bps: Decimal = Field(default=Decimal("5"))
    max_participation_rate: Decimal = Field(default=Decimal("0.05"))

    @model_validator(mode="after")
    def validate_broker_execution(self) -> "BrokerExecutionRequest":
        expected = (
            self.initial_capital_cny == Decimal("10000000")
            and self.board_lot_size == 100
            and self.commission_rate == Decimal("0.00025")
            and self.minimum_commission_cny == Decimal("5")
            and self.slippage_bps == Decimal("5")
            and self.max_participation_rate == Decimal("0.05")
        )
        if not expected:
            raise ValueError("V1.6只允许使用预注册的账户执行参数")
        return self


class BrokerExecutionRunState(BaseModel):
    id: UUID
    base_nav_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "scenario_ready", "incomplete"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    initial_capital_cny: Decimal
    target_size: int
    board_lot_size: int
    commission_rate: Decimal
    minimum_commission_cny: Decimal
    slippage_bps: Decimal
    max_participation_rate: Decimal
    daily_row_count: int
    position_row_count: int
    source_audit_row_count: int
    executed_order_count: int
    blocked_source_count: int
    source_skip_count: int
    board_lot_rejection_count: int
    capacity_limited_buy_count: int
    cash_limited_buy_count: int
    capacity_rejection_count: int
    cash_rejection_count: int
    path_skip_count: int
    corporate_action_count: int
    missing_market_data_count: int
    negative_cash_day_count: int
    lot_violation_count: int
    participation_violation_count: int
    stamp_duty_violation_count: int
    accounting_identity_break_count: int
    terminal_unresolved_day_count: int
    governed_nav_complete: bool | None = None
    readiness_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class BrokerExecutionOverviewState(BaseModel):
    run_id: UUID | None = None
    base_nav_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    initial_capital_cny: Decimal | None = None
    target_size: int | None = None
    board_lot_size: int | None = None
    commission_rate: Decimal | None = None
    minimum_commission_cny: Decimal | None = None
    slippage_bps: Decimal | None = None
    max_participation_rate: Decimal | None = None
    daily_row_count: int = 0
    position_row_count: int = 0
    source_audit_row_count: int = 0
    executed_order_count: int = 0
    blocked_source_count: int = 0
    source_skip_count: int = 0
    board_lot_rejection_count: int = 0
    capacity_limited_buy_count: int = 0
    cash_limited_buy_count: int = 0
    capacity_rejection_count: int = 0
    cash_rejection_count: int = 0
    path_skip_count: int = 0
    corporate_action_count: int = 0
    missing_market_data_count: int = 0
    negative_cash_day_count: int = 0
    lot_violation_count: int = 0
    participation_violation_count: int = 0
    stamp_duty_violation_count: int = 0
    accounting_identity_break_count: int = 0
    terminal_unresolved_day_count: int = 0
    governed_nav_complete: bool | None = None
    readiness_passed: bool | None = None
    first_trade_date: date | None = None
    latest_trade_date: date | None = None
    latest_observable_nav: Decimal | None = None
    latest_zero_recovery_stress_nav: Decimal | None = None
    latest_governed_nav: Decimal | None = None
    latest_closing_cash: Decimal | None = None
    latest_valuation_status: str | None = None
    total_commission_amount: Decimal = Decimal("0")
    total_stamp_duty_amount: Decimal = Decimal("0")
    total_slippage_cost: Decimal = Decimal("0")
    completed_at: datetime | None = None
    result_boundary: str = (
        "本结果是固定一千万元参考账户的研究级执行模拟，不是券商成交单或实盘业绩。"
        "终端回收未知时仅展示最后可观察与零回收压力情景，正式治理净值保持为空。"
    )


class BrokerExecutionDailyItem(BaseModel):
    trade_date: date
    opening_cash: Decimal
    dividend_cash_received: Decimal
    buy_gross_amount: Decimal
    sell_gross_amount: Decimal
    commission_amount: Decimal
    stamp_duty_amount: Decimal
    slippage_cost: Decimal
    closing_cash: Decimal
    cash_dividend_receivable: Decimal
    share_receivable_value: Decimal
    observable_position_value: Decimal
    stress_position_value: Decimal
    observable_nav: Decimal
    zero_recovery_stress_nav: Decimal
    governed_nav: Decimal | None = None
    observable_daily_return: Decimal | None = None
    stress_daily_return: Decimal | None = None
    governed_daily_return: Decimal | None = None
    position_count: int
    stale_mark_count: int
    terminal_unresolved_count: int
    pending_cash_event_count: int
    pending_share_event_count: int
    executed_order_count: int
    rejected_order_count: int
    valuation_status: Literal["complete", "stale_mark", "terminal_unresolved"]


class BrokerExecutionDailyResponse(BaseModel):
    items: list[BrokerExecutionDailyItem]


class BrokerExecutionPositionItem(BaseModel):
    ts_code: str
    name: str
    acquired_trade_date: date
    share_quantity: Decimal
    pending_share_quantity: Decimal
    mark_status: Literal["observed", "stale_carried", "terminal_unresolved"]
    last_observed_trade_date: date
    raw_close_used: Decimal
    observable_market_value: Decimal
    stress_market_value: Decimal
    observable_weight: Decimal | None = None


class BrokerExecutionPositionResponse(BaseModel):
    trade_date: date
    items: list[BrokerExecutionPositionItem]


class BrokerExecutionOrderItem(BaseModel):
    ledger_sequence: int
    source_type: str
    source_ledger_status: str
    ts_code: str
    name: str
    side: Literal["BUY", "SELL"]
    requested_share_quantity: Decimal | None = None
    executed_share_quantity: Decimal | None = None
    raw_open: Decimal | None = None
    execution_price: Decimal | None = None
    daily_amount_cny: Decimal | None = None
    gross_amount: Decimal
    participation_rate: Decimal | None = None
    commission_amount: Decimal
    stamp_duty_rate: Decimal
    stamp_duty_amount: Decimal
    slippage_cost: Decimal
    cash_delta: Decimal
    execution_status: str
    audit_reasons: list[str]


class BrokerExecutionOrderResponse(BaseModel):
    trade_date: date
    items: list[BrokerExecutionOrderItem]


class BrokerExecutionCorporateActionItem(BaseModel):
    event_key: str
    ts_code: str
    name: str
    acquired_trade_date: date
    ex_date: date
    cash_settlement_date: date | None = None
    share_settlement_date: date | None = None
    entitled_share_quantity: Decimal
    cash_dividend_per_share: Decimal
    cash_receivable_amount: Decimal
    stock_distribution_rate: Decimal
    pending_share_quantity: Decimal
    discarded_fractional_share: Decimal
    accounting_status: str


class BrokerExecutionCorporateActionResponse(BaseModel):
    items: list[BrokerExecutionCorporateActionItem]


class ManualStrategyState(BaseModel):
    binding_id: UUID
    activation_status: Literal["active_observation", "initialized_disabled"]
    allocation_limit_rate: Decimal
    strategy_code: str
    strategy_name: str
    version: str
    horizon_profile: Literal["short", "medium", "long"]
    lifecycle_status: Literal["draft", "frozen", "retired"]
    configuration: dict[str, Any]


class ManualPositionState(BaseModel):
    ts_code: str
    name: str
    shares: Decimal
    acquired_trade_date: date
    remaining_cost: Decimal
    mark_trade_date: date | None = None
    mark_price: Decimal | None = None
    market_value: Decimal | None = None
    average_cost: Decimal | None = None
    unrealized_pnl: Decimal | None = None
    unrealized_return: Decimal | None = None
    observed_trade_days: int = 0
    maximum_favorable_excursion: Decimal | None = None
    maximum_adverse_excursion: Decimal | None = None


class ManualResearchActionItem(BaseModel):
    action_code: Literal["BUY_REVIEW", "SELL_REVIEW"]
    priority: int
    ts_code: str
    name: str
    rating: Literal["strong_buy", "buy", "sell", "strong_sell"]
    rating_label: str
    rating_score: Decimal
    screener_rank: int | None = None
    factor_date: date
    signal_available_date: date
    current_position: bool
    reason: str
    automatic_order: Literal[False] = False


class ManualPositionEventItem(BaseModel):
    event_key: str
    ts_code: str
    name: str
    event_type: Literal[
        "disclosure",
        "share_float",
        "holder_trade",
        "dividend_ex_date",
        "dividend_pay_date",
    ]
    event_date: date
    observed_on: date
    title: str
    detail: str
    severity: Literal["info", "watch", "attention"]
    source: str


class ManualPositionEventState(BaseModel):
    status: Literal["ready", "no_positions", "unavailable"]
    as_of: date | None = None
    window_end: date | None = None
    held_security_count: int = 0
    covered_security_count: int = 0
    event_count: int = 0
    evidence_boundary: str


class ManualOperationalReadinessItem(BaseModel):
    code: str
    name: str
    status: Literal["passed", "waiting", "blocked"]
    evidence: str
    blocking: bool = False


class ManualOperationalReadiness(BaseModel):
    ready_for_manual_pilot: bool = False
    authority_trade_date: date | None = None
    factor_trade_date: date | None = None
    score_trade_date: date | None = None
    score_signal_available_date: date | None = None
    tradeability_trade_date: date | None = None
    next_open_trade_date: date | None = None
    passed_count: int = 0
    total_count: int = 0
    items: list[ManualOperationalReadinessItem] = Field(default_factory=list)
    conclusion: str


class ManualDailyCashConfirmationRequest(BaseModel):
    trade_date: date
    broker_cash_balance_cny: Decimal = Field(ge=0)
    broker_account_reference: str = Field(min_length=1, max_length=128)
    note: str | None = Field(default=None, max_length=500)


class ManualDailyCashConfirmationState(BaseModel):
    confirmation_id: UUID
    trade_date: date
    broker_cash_balance_cny: Decimal
    ledger_cash_balance_cny: Decimal
    difference_cny: Decimal
    confirmation_status: Literal["matched", "mismatch"]
    broker_account_reference: str
    confirmed_by: str
    confirmed_at: datetime
    valid_for_pretrade: bool
    result_boundary: str


class ManualDailyCandidateFreezeRequest(BaseModel):
    trade_date: date
    screener_run_id: UUID | None = None


class ManualDailyCandidateFreezeState(BaseModel):
    freeze_id: UUID
    trade_date: date
    screener_run_id: UUID
    result_digest: str
    candidate_count: int
    factor_trade_date: date
    signal_available_date: date
    ranking_model: str
    ranking_policy_version: str
    frozen_by: str
    frozen_at: datetime
    result_boundary: str


class ManualAccountDetail(BaseModel):
    id: UUID
    account_code: str
    account_name: str
    lifecycle_status: Literal["initialized", "active", "suspended", "closed"]
    start_trade_date: date
    currency: Literal["CNY"]
    initial_capital_cny: Decimal
    cash_balance_cny: Decimal
    total_position_limit_rate: Decimal
    single_position_limit_rate: Decimal
    maximum_holding_count: int
    board_lot_size: int
    order_mode: Literal["manual_limit_only"]
    automatic_order_allowed: Literal[False]
    leverage_allowed: Literal[False]
    shorting_allowed: Literal[False]
    post_exit_review_mode: Literal["automatic_on_full_exit"]
    risk_controls_mode: Literal["advisory"]
    performance_primary: Literal[True]
    configuration: dict[str, Any]
    configuration_fingerprint: str
    created_by: str
    created_at: datetime
    updated_at: datetime


class ManualAccountOverviewState(BaseModel):
    initialized: bool
    account: ManualAccountDetail | None = None
    strategies: list[ManualStrategyState] = Field(default_factory=list)
    positions: list[ManualPositionState] = Field(default_factory=list)
    position_count: int = 0
    equity_market_value_cny: Decimal = Decimal("0")
    observable_nav_cny: Decimal = Decimal("0")
    net_external_cash_flow_cny: Decimal = Decimal("0")
    deposit_cny: Decimal = Decimal("0")
    withdrawal_cny: Decimal = Decimal("0")
    account_pnl_cny: Decimal = Decimal("0")
    realized_pnl_cny: Decimal = Decimal("0")
    unrealized_pnl_cny: Decimal = Decimal("0")
    capital_based_return: Decimal = Decimal("0")
    current_position_budget_cny: Decimal = Decimal("0")
    current_single_position_budget_cny: Decimal = Decimal("0")
    initial_position_budget_cny: Decimal = Decimal("0")
    single_position_budget_cny: Decimal = Decimal("0")
    fill_count: int = 0
    closed_episode_count: int = 0
    completed_review_count: int = 0
    cash_flow_count: int = 0
    recent_cash_flows: list[dict[str, Any]] = Field(default_factory=list)
    action_items: list[ManualResearchActionItem] = Field(default_factory=list)
    position_events: list[ManualPositionEventItem] = Field(default_factory=list)
    position_event_state: ManualPositionEventState | None = None
    operational_readiness: ManualOperationalReadiness | None = None
    daily_cash_confirmation: dict[str, Any] = Field(default_factory=dict)
    daily_candidate_freeze: dict[str, Any] = Field(default_factory=dict)
    performance_policy: dict[str, Any] = Field(default_factory=dict)
    result_boundary: str = "仅记录人工在外部券商完成的成交；系统不会创建、路由或提交订单。"


class ManualAccountInitializeRequest(BaseModel):
    initial_capital_cny: Decimal = Field(default=Decimal("200000.00"))
    start_trade_date: date = Field(default=date(2026, 8, 10))
    automatic_order_allowed: Literal[False] = False

    @model_validator(mode="after")
    def validate_frozen_initialization(self) -> "ManualAccountInitializeRequest":
        if self.initial_capital_cny != Decimal("200000.00"):
            raise ValueError("本轮人工实操账户初始资金已冻结为20万元")
        if self.start_trade_date != date(2026, 8, 10):
            raise ValueError("本轮人工实操账户启用日已冻结为2026-08-10")
        return self


class ManualPretradeCheckRequest(BaseModel):
    ts_code: str = Field(pattern=r"^\d{6}\.(SH|SZ)$")
    side: Literal["BUY", "SELL"]
    trade_date: date
    share_quantity: int = Field(gt=0)
    reference_price: Decimal = Field(gt=0)
    research_template_code: str | None = Field(default=None, max_length=64)
    research_observation_run_id: UUID | None = None
    model_trial_plan_id: UUID | None = None


class ManualTradeDecisionSheet(BaseModel):
    status: Literal["ready", "limited_evidence"]
    side: Literal["BUY", "SELL"]
    risk_budget_rate: Decimal
    risk_budget_cny: Decimal
    risk_reference_price: Decimal
    risk_reference_source: str
    risk_per_share_cny: Decimal
    suggested_share_quantity: int | None = None
    requested_share_quantity: int
    requested_exceeds_suggestion: bool
    current_position_rate: Decimal
    post_trade_position_rate: Decimal
    post_trade_security_rate: Decimal
    industry_l1_code: str
    industry_l1_name: str
    post_trade_industry_rate: Decimal
    suggested_position_min_rate: Decimal
    suggested_position_max_rate: Decimal
    constraint_share_allowances: dict[str, int] = Field(default_factory=dict)
    evidence_trade_date: date | None = None
    automatic_order_allowed: Literal[False]
    conclusion: str


class ManualPretradeCheckState(BaseModel):
    id: UUID
    allowed: bool
    reasons: list[str]
    warnings: list[str] = Field(default_factory=list)
    hard_block_reasons: list[str] = Field(default_factory=list)
    acknowledgement_required: bool = False
    expires_at: datetime
    quote_source: str | None = None
    quote_captured_at: datetime | None = None
    tradeability_date: date | None = None
    quant_rating_label: str | None = None
    quant_rating_score: Decimal | None = None
    quant_rating_signal_available_date: date | None = None
    market_regime: dict[str, Any] = Field(default_factory=dict)
    decision_sheet: ManualTradeDecisionSheet
    research_template_code: str | None = None
    research_observation_run_id: UUID | None = None
    model_trial_plan_id: UUID | None = None
    research_signal_snapshot: dict[str, Any] = Field(default_factory=dict)
    result_boundary: str


class ManualPositionRiskManagerState(BaseModel):
    as_of: date | None = None
    observable_nav_cny: Decimal
    equity_market_value_cny: Decimal
    cash_cny: Decimal
    current_position_rate: Decimal
    suggested_position_min_rate: Decimal
    suggested_position_max_rate: Decimal
    total_position_limit_rate: Decimal
    single_position_limit_rate: Decimal
    industry_position_limit_rate: Decimal
    per_trade_risk_budget_rate: Decimal
    per_trade_risk_budget_cny: Decimal
    market_regime: dict[str, Any] = Field(default_factory=dict)
    concentrations: dict[str, Any] = Field(default_factory=dict)
    positions: list[dict[str, Any]] = Field(default_factory=list)
    performance_periods: list[dict[str, Any]] = Field(default_factory=list)
    discipline_policy: dict[str, Any] = Field(default_factory=dict)
    automatic_order_allowed: Literal[False]
    result_boundary: str


class ManualTradeFeeQuoteRequest(BaseModel):
    pretrade_check_id: UUID
    execution_price: Decimal = Field(gt=0)


class ManualTradeFeeQuoteState(BaseModel):
    side: Literal["BUY", "SELL"]
    share_quantity: int
    execution_price: Decimal
    gross_amount_cny: Decimal
    commission_cny: Decimal
    stamp_duty_cny: Decimal
    transfer_fee_cny: Decimal
    total_fee_cny: Decimal
    cash_delta_cny: Decimal
    policy_snapshot: dict[str, Any]
    quote_fingerprint: str
    fee_source: Literal["system_standard_estimate"]
    requires_user_confirmation: Literal[True]
    result_boundary: str


class ManualTradeFillRequest(BaseModel):
    pretrade_check_id: UUID
    executed_at: datetime
    execution_price: Decimal = Field(gt=0)
    fee_quote_fingerprint: str = Field(min_length=64, max_length=64)
    fee_quote_confirmed: Literal[True]
    broker_reference: str = Field(min_length=1, max_length=128)
    gate_exception_reason: str | None = Field(default=None, max_length=500)


class ManualTradeFillState(BaseModel):
    fill_id: UUID
    side: Literal["BUY", "SELL"]
    ts_code: str
    share_quantity: int
    execution_price: Decimal
    gross_amount_cny: Decimal
    commission_cny: Decimal
    stamp_duty_cny: Decimal
    transfer_fee_cny: Decimal
    total_fee_cny: Decimal
    fee_source: Literal["system_standard_estimate_confirmed"]
    fee_policy_version: str
    cash_delta_cny: Decimal
    cash_balance_cny: Decimal
    closed_episode_id: UUID | None = None
    post_exit_review_id: UUID | None = None
    gate_exception: bool = False
    research_template_code: str | None = None
    research_observation_run_id: UUID | None = None
    model_trial_plan_id: UUID | None = None
    automatic_order: Literal[False]
    result_boundary: str


class ManualTradeFillListState(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class ManualBrokerStatementLineRequest(BaseModel):
    broker_reference: str = Field(min_length=1, max_length=128)
    ts_code: str = Field(pattern=r"^\d{6}\.(SH|SZ)$")
    side: Literal["BUY", "SELL"]
    executed_at: datetime
    share_quantity: int = Field(gt=0)
    execution_price: Decimal = Field(gt=0)
    commission_cny: Decimal = Field(default=Decimal("0"), ge=0)
    stamp_duty_cny: Decimal = Field(default=Decimal("0"), ge=0)
    other_fee_cny: Decimal = Field(default=Decimal("0"), ge=0)


class ManualBrokerReconciliationState(BaseModel):
    reconciliation_id: UUID
    statement_line_id: UUID
    fill_id: UUID | None = None
    broker_reference: str
    reconciliation_status: Literal["exact_match", "mismatch", "unmatched"]
    differences: dict[str, Any]
    automatic_order: Literal[False]
    result_boundary: str


class ManualBrokerReconciliationOverviewState(BaseModel):
    statement_line_count: int = 0
    exact_match_count: int = 0
    mismatch_count: int = 0
    unmatched_count: int = 0
    items: list[dict[str, Any]] = Field(default_factory=list)
    result_boundary: str


class ManualCashFlowRequest(BaseModel):
    flow_type: Literal["DEPOSIT", "WITHDRAWAL"]
    occurred_at: datetime
    amount_cny: Decimal = Field(gt=0)
    external_reference: str = Field(min_length=1, max_length=128)
    note: str | None = Field(default=None, max_length=500)


class ManualCashFlowState(BaseModel):
    flow_id: UUID
    flow_type: Literal["DEPOSIT", "WITHDRAWAL"]
    occurred_at: datetime
    amount_cny: Decimal
    cash_balance_before_cny: Decimal
    cash_balance_after_cny: Decimal
    performance_treatment: Literal["external_cash_flow_excluded_from_pnl"]


class ManualPostExitReviewListState(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class RiskMonitorRequest(BaseModel):
    volatility_20_threshold: Decimal = Field(default=Decimal("0.30"))
    tracking_error_60_threshold: Decimal = Field(default=Decimal("0.25"))
    beta_lower_threshold: Decimal = Field(default=Decimal("0.70"))
    beta_upper_threshold: Decimal = Field(default=Decimal("1.30"))
    drawdown_threshold: Decimal = Field(default=Decimal("-0.20"))
    maximum_security_weight_threshold: Decimal = Field(default=Decimal("0.05"))
    top10_weight_threshold: Decimal = Field(default=Decimal("0.20"))
    cash_weight_threshold: Decimal = Field(default=Decimal("0.25"))
    factor_coverage_threshold: Decimal = Field(default=Decimal("0.95"))
    absolute_factor_exposure_threshold: Decimal = Field(default=Decimal("0.50"))

    @model_validator(mode="after")
    def validate_risk_monitor(self) -> "RiskMonitorRequest":
        expected = (
            self.volatility_20_threshold == Decimal("0.30")
            and self.tracking_error_60_threshold == Decimal("0.25")
            and self.beta_lower_threshold == Decimal("0.70")
            and self.beta_upper_threshold == Decimal("1.30")
            and self.drawdown_threshold == Decimal("-0.20")
            and self.maximum_security_weight_threshold == Decimal("0.05")
            and self.top10_weight_threshold == Decimal("0.20")
            and self.cash_weight_threshold == Decimal("0.25")
            and self.factor_coverage_threshold == Decimal("0.95")
            and self.absolute_factor_exposure_threshold == Decimal("0.50")
        )
        if not expected:
            raise ValueError("V1.7只允许使用预注册的风险监控阈值")
        return self


class RiskMonitorRunState(BaseModel):
    id: UUID
    base_broker_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "baseline_ready", "forward_monitoring", "incomplete"]
    stage: str
    progress_percent: int
    evaluation_start: date
    evaluation_end: date
    forward_boundary_date: date
    market_data_latest_date: date | None = None
    historical_baseline_day_count: int
    forward_observation_day_count: int
    forward_lineage_gap_day_count: int
    daily_row_count: int
    alert_row_count: int
    critical_alert_row_count: int
    warning_alert_row_count: int
    factor_coverage_pass_day_count: int
    attribution_identity_break_count: int
    point_in_time_violation_count: int
    industry_attribution_enabled: bool
    official_benchmark_enabled: bool
    readiness_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class RiskMonitorOverviewState(BaseModel):
    run_id: UUID | None = None
    base_broker_run_id: UUID | None = None
    model_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    forward_boundary_date: date | None = None
    market_data_latest_date: date | None = None
    historical_baseline_day_count: int = 0
    forward_observation_day_count: int = 0
    forward_lineage_gap_day_count: int = 0
    daily_row_count: int = 0
    alert_row_count: int = 0
    critical_alert_row_count: int = 0
    warning_alert_row_count: int = 0
    factor_coverage_pass_day_count: int = 0
    attribution_identity_break_count: int = 0
    point_in_time_violation_count: int = 0
    industry_attribution_enabled: bool = False
    official_benchmark_enabled: bool = False
    readiness_passed: bool | None = None
    latest_trade_date: date | None = None
    latest_available_date: date | None = None
    latest_observable_nav: Decimal | None = None
    latest_observable_return: Decimal | None = None
    latest_universe_equal_weight_return: Decimal | None = None
    latest_active_return: Decimal | None = None
    latest_volatility_20_annualized: Decimal | None = None
    latest_volatility_60_annualized: Decimal | None = None
    latest_tracking_error_60_annualized: Decimal | None = None
    latest_beta_60: Decimal | None = None
    latest_drawdown: Decimal | None = None
    latest_cash_weight: Decimal | None = None
    latest_maximum_security_weight: Decimal | None = None
    latest_top10_weight: Decimal | None = None
    latest_factor_coverage_weight: Decimal | None = None
    latest_alert_count: int = 0
    latest_zero_recovery_stress_nav: Decimal | None = None
    latest_governed_nav: Decimal | None = None
    latest_valuation_status: Literal[
        "complete", "stale_mark", "terminal_unresolved"
    ] | None = None
    latest_terminal_unresolved_count: int = 0
    total_reference_market_pnl: Decimal = Decimal("0")
    total_active_timing_residual_pnl: Decimal = Decimal("0")
    total_dividend_pnl: Decimal = Decimal("0")
    total_commission_drag: Decimal = Decimal("0")
    total_stamp_duty_drag: Decimal = Decimal("0")
    total_slippage_drag: Decimal = Decimal("0")
    total_net_pnl: Decimal = Decimal("0")
    completed_at: datetime | None = None
    result_boundary: str = (
        "当前结果属于研究参考组合，不是人工实操账户。市场数据晚于账户订单血缘的日期只记录"
        "为前瞻血缘缺口，不得冒充前瞻策略业绩；存在终端未知回收时，最后可观察标记和零回收"
        "压力必须并列展示，均不得冒充正式治理净值。"
    )


class RiskMonitorDailyItem(BaseModel):
    trade_date: date
    available_date: date
    observation_regime: Literal["historical_baseline", "forward_observation"]
    observable_nav: Decimal
    observable_return: Decimal | None = None
    universe_equal_weight_return: Decimal | None = None
    universe_sample_count: int
    active_return: Decimal | None = None
    net_pnl: Decimal | None = None
    reference_market_pnl: Decimal | None = None
    active_timing_residual_pnl: Decimal | None = None
    dividend_pnl: Decimal
    commission_drag: Decimal
    stamp_duty_drag: Decimal
    slippage_drag: Decimal
    volatility_20_annualized: Decimal | None = None
    volatility_60_annualized: Decimal | None = None
    tracking_error_60_annualized: Decimal | None = None
    beta_60: Decimal | None = None
    drawdown: Decimal
    one_way_turnover: Decimal
    cash_weight: Decimal
    maximum_security_weight: Decimal
    top10_weight: Decimal
    concentration_hhi: Decimal
    factor_coverage_weight: Decimal
    momentum_20_exposure: Decimal | None = None
    reversal_5_exposure: Decimal | None = None
    volatility_20_exposure: Decimal | None = None
    liquidity_20_exposure: Decimal | None = None
    size_log_mv_exposure: Decimal | None = None
    terminal_unresolved_count: int
    alert_count: int


class RiskMonitorDailyResponse(BaseModel):
    items: list[RiskMonitorDailyItem]


class RiskMonitorAlertItem(BaseModel):
    trade_date: date
    alert_code: str
    severity: Literal["warning", "critical"]
    metric_name: str
    actual_value: Decimal
    threshold_description: str
    observation_regime: Literal["historical_baseline", "forward_observation"]


class RiskMonitorAlertResponse(BaseModel):
    items: list[RiskMonitorAlertItem]


class RiskMonitorAlertSummaryItem(BaseModel):
    alert_code: str
    severity: Literal["warning", "critical"]
    alert_count: int
    first_trade_date: date
    latest_trade_date: date


class RiskMonitorAlertSummaryResponse(BaseModel):
    items: list[RiskMonitorAlertSummaryItem]


class RiskMonitorTerminalPositionEvidenceItem(BaseModel):
    trade_date: date
    ts_code: str
    name: str
    acquired_trade_date: date
    share_quantity: Decimal
    pending_share_quantity: Decimal
    mark_status: Literal["terminal_unresolved"]
    last_observed_trade_date: date
    raw_close_used: Decimal
    observable_market_value: Decimal
    stress_market_value: Decimal
    observable_weight: Decimal | None = None
    successor_market: str | None = None
    successor_code: str | None = None
    successor_name: str | None = None
    successor_first_trade_date: date | None = None
    mapping_status: Literal["identified", "verified", "rejected"] | None = None
    share_conversion_status: Literal["pending", "verified", "not_applicable"] | None = None
    price_evidence_status: Literal["pending", "available", "unavailable"] | None = None
    valuation_policy: Literal["not_applied", "observable_mark", "resolved_exit"] | None = None
    automatic_valuation_allowed: bool = False
    evidence_available_date: date | None = None
    official_evidence: list[dict[str, Any]] = Field(default_factory=list)
    evidence_note: str | None = None


class RiskMonitorTerminalPositionEvidenceResponse(BaseModel):
    trade_date: date | None = None
    items: list[RiskMonitorTerminalPositionEvidenceItem]
    result_boundary: str = (
        "后续证券身份不等于股份、价格或回款证据；三项证据未全部核验前，不自动估值、"
        "不生成退出收益，也不解除终端回收未知告警。"
    )


class ForwardAdvancementRunState(BaseModel):
    id: UUID
    base_broker_run_id: UUID
    base_executable_run_id: UUID
    base_linear_model_run_id: UUID
    tradeability_run_id: UUID | None = None
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "input_ready", "incomplete"]
    stage: str
    progress_percent: int
    forward_boundary_date: date
    requested_start: date
    requested_end: date
    actual_ready_end: date | None = None
    open_trade_day_count: int
    ready_trade_day_count: int
    blocked_trade_day_count: int
    rebalance_signal_count: int
    ready_rebalance_signal_count: int
    order_generation_enabled: bool
    account_advancement_enabled: bool
    readiness_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class ForwardAdvancementSignalItem(BaseModel):
    trade_date: date
    execution_trade_date: date | None = None
    full_input_ready: bool
    signal_security_count: int
    blocking_reasons: list[str]


class ForwardShadowSummary(BaseModel):
    id: UUID
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "shadow_ready", "incomplete"]
    signal_count: int
    constituent_row_count: int
    order_row_count: int
    executed_buy_count: int
    executed_sell_count: int
    blocked_buy_count: int
    blocked_sell_count: int
    missing_snapshot_count: int
    illegal_execution_count: int
    readiness_passed: bool | None = None


class ForwardAccountSummary(BaseModel):
    id: UUID
    parent_broker_run_id: UUID
    forward_shadow_run_id: UUID
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "scenario_ready", "incomplete"]
    evaluation_start: date
    evaluation_end: date
    daily_row_count: int
    source_audit_row_count: int
    executed_order_count: int
    blocked_source_count: int
    corporate_action_count: int
    missing_market_data_count: int
    negative_cash_day_count: int
    lot_violation_count: int
    participation_violation_count: int
    stamp_duty_violation_count: int
    accounting_identity_break_count: int
    terminal_unresolved_day_count: int
    governed_nav_complete: bool | None = None
    readiness_passed: bool | None = None
    closing_cash: Decimal | None = None
    observable_nav: Decimal | None = None
    zero_recovery_stress_nav: Decimal | None = None
    governed_nav: Decimal | None = None
    position_count: int | None = None


class ForwardAdvancementOverviewState(ForwardAdvancementRunState):
    daily_bar_ready_days: int = 0
    factor_ready_days: int = 0
    frozen_score_ready_days: int = 0
    price_limit_ready_days: int = 0
    st_status_ready_days: int = 0
    tradeability_ready_days: int = 0
    rebalance_signals: list[ForwardAdvancementSignalItem] = Field(default_factory=list)
    shadow: ForwardShadowSummary | None = None
    account: ForwardAccountSummary | None = None


class ForwardAdvancementDailyItem(BaseModel):
    trade_date: date
    daily_bar_ready: bool
    factor_ready: bool
    frozen_score_ready: bool
    price_limit_ready: bool
    st_status_ready: bool
    tradeability_snapshot_ready: bool
    tradeability_ready: bool
    full_input_ready: bool
    is_rebalance_signal: bool
    execution_trade_date: date | None = None
    signal_security_count: int
    blocking_reasons: list[str]


class ForwardAdvancementDailyResponse(BaseModel):
    items: list[ForwardAdvancementDailyItem]


class ForwardStabilityRunState(BaseModel):
    id: UUID
    base_risk_run_id: UUID
    model_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal[
        "draft",
        "accumulating",
        "stable_observation",
        "review_required",
        "incomplete",
    ]
    stage: str
    progress_percent: int
    forward_start: date
    forward_end: date
    forward_observation_day_count: int
    minimum_gate_day_count: int
    promotion_review_day_count: int
    complete_weekly_period_count: int
    complete_monthly_period_count: int
    partial_period_count: int
    drift_metric_count: int
    drift_breach_count: int
    critical_alert_count: int
    warning_alert_count: int
    hard_integrity_violation_count: int
    evidence_ready: bool | None = None
    stability_gate_eligible: bool
    stability_gate_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class ForwardStabilityPeriodItem(BaseModel):
    frequency: Literal["weekly_5d", "monthly_20d"]
    period_index: int
    period_start: date
    period_end: date
    observation_day_count: int
    expected_day_count: int
    complete: bool
    account_compounded_return: Decimal | None = None
    benchmark_compounded_return: Decimal | None = None
    observed_return_spread: Decimal | None = None
    average_one_way_turnover: Decimal
    worst_drawdown: Decimal
    average_cash_weight: Decimal
    maximum_security_weight: Decimal
    maximum_top10_weight: Decimal
    minimum_factor_coverage: Decimal
    critical_alert_count: int
    warning_alert_count: int
    terminal_unresolved_day_count: int


class ForwardStabilityPeriodResponse(BaseModel):
    items: list[ForwardStabilityPeriodItem]


class ForwardStabilityDriftItem(BaseModel):
    metric_code: str
    baseline_observation_count: int
    forward_observation_count: int
    baseline_mean: Decimal | None = None
    baseline_sample_std: Decimal | None = None
    forward_mean: Decimal | None = None
    normalized_shift: Decimal | None = None
    absolute_shift_threshold: Decimal
    insufficient_reference: bool
    breach: bool


class ForwardStabilityDriftResponse(BaseModel):
    items: list[ForwardStabilityDriftItem]


StrategyAnalysisScope = Literal[
    "overview",
    "execution",
    "forward",
    "risk",
    "stability",
    "audit",
]


class StrategyAnalysisRequest(BaseModel):
    scope: StrategyAnalysisScope
    regenerate: bool = False


class StrategyAnalysisInsight(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    evidence_keys: list[str] = Field(default_factory=list, max_length=12)


class StrategyAnalysisPayload(BaseModel):
    summary: str = Field(min_length=1, max_length=2000)
    facts: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=12)
    anomalies: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=12)
    hypotheses: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=12)
    risks: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=12)
    recommendations: list[StrategyAnalysisInsight] = Field(
        default_factory=list,
        max_length=12,
    )
    limitations: list[StrategyAnalysisInsight] = Field(
        default_factory=list,
        max_length=12,
    )


class StrategyEvidenceReference(BaseModel):
    key: str
    source: str
    run_id: str | None = None
    data_cutoff: str | None = None


class StrategyAnalysisState(BaseModel):
    id: UUID
    scope: StrategyAnalysisScope
    status: Literal["succeeded"]
    evidence_hash: str
    provider: str
    model_id: str
    prompt_version: str
    data_cutoff: str | None = None
    generated_at: datetime
    stale: bool
    analysis: StrategyAnalysisPayload
    references: list[StrategyEvidenceReference]
    result_boundary: str = (
        "AI解读基于冻结证据快照生成，只用于研究辅助。"
        "它不修改治理结论、不自动调参、不升级模型，也不创建交易指令。"
    )


class SecurityAnalysisRequest(BaseModel):
    ts_code: str = Field(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")
    analysis_mode: Literal["standard", "deep"] = "standard"
    regenerate: bool = False


class SecurityEvidenceCoverageItem(BaseModel):
    key: str
    label: str
    status: Literal["available", "partial", "unavailable"]
    data_cutoff: str | None = None
    detail: str


class SecurityDeepDimension(BaseModel):
    key: str
    label: str
    state: str = Field(min_length=1, max_length=80)
    strength: Literal["strong", "moderate", "weak", "unknown"]
    role: Literal["support", "conflict", "neutral", "unknown"]
    freshness: Literal["current", "lagged", "unavailable"]
    summary: str = Field(min_length=1, max_length=240)
    evidence_keys: list[str] = Field(min_length=1, max_length=4)


class SecurityDeepScenario(BaseModel):
    name: Literal["偏强情景", "中性情景", "偏弱情景"]
    trigger: str = Field(min_length=1, max_length=240)
    confirmation: str = Field(min_length=1, max_length=240)
    invalidation: str = Field(min_length=1, max_length=240)
    evidence_keys: list[str] = Field(min_length=1, max_length=6)


class SecurityResearchReportSection(BaseModel):
    key: Literal["core_evidence", "market_context", "deep_reasoning"]
    title: str = Field(min_length=1, max_length=40)
    summary: str = Field(min_length=1, max_length=600)
    evidence_keys: list[str] = Field(min_length=1, max_length=6)


class SecurityQuantitativeRating(BaseModel):
    status: Literal["rated", "insufficient"]
    stars: int | None = Field(default=None, ge=1, le=5)
    label: str = Field(min_length=1, max_length=40)
    base_label: str = Field(min_length=1, max_length=40)
    confidence: Literal["high", "medium", "low", "unavailable"]
    data_completeness_pct: int = Field(ge=0, le=100)
    tradeability_status: Literal["research_only", "blocked", "unknown"]
    effective_date: str | None = None
    cap_reasons: list[str] = Field(default_factory=list, max_length=5)
    methodology: str = Field(min_length=1, max_length=500)
    boundary: str = Field(min_length=1, max_length=500)


class SecurityDeepAnalysisPayload(BaseModel):
    mode: Literal["deep"] = "deep"
    summary: str = Field(min_length=1, max_length=300)
    overall_state: str = Field(min_length=1, max_length=80)
    confidence: Literal["high", "medium", "low"]
    consensus_label: str = Field(min_length=1, max_length=80)
    key_conflict: str = Field(min_length=1, max_length=240)
    invalidation_condition: str = Field(min_length=1, max_length=240)
    dimensions: list[SecurityDeepDimension] = Field(min_length=6, max_length=6)
    logic_chain: list[StrategyAnalysisInsight] = Field(min_length=2, max_length=6)
    conflicts: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=5)
    scenarios: list[SecurityDeepScenario] = Field(min_length=3, max_length=3)
    risks: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=5)
    next_checks: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=5)
    limitations: list[StrategyAnalysisInsight] = Field(default_factory=list, max_length=5)
    report_sections: list[SecurityResearchReportSection] = Field(min_length=3, max_length=3)
    quantitative_rating: SecurityQuantitativeRating | None = None


class SecurityAnalysisState(BaseModel):
    id: UUID
    ts_code: str
    status: Literal["succeeded"]
    evidence_hash: str
    provider: str
    analysis_mode: Literal["standard", "deep"] = "standard"
    model_id: str
    prompt_version: str
    data_cutoff: str | None = None
    generated_at: datetime
    stale: bool
    analysis: SecurityDeepAnalysisPayload | StrategyAnalysisPayload
    references: list[StrategyEvidenceReference]
    evidence_coverage: list[SecurityEvidenceCoverageItem] = Field(default_factory=list)
    result_boundary: str = (
        "个股解读基于冻结的行情、估值、因子和交易门禁证据生成，"
        "只用于研究辅助，不构成投资建议、目标价、仓位或交易指令。"
    )


class TradeabilityCalculationRequest(BaseModel):
    requested_start: date = date(2020, 2, 3)
    requested_end: date = date(2026, 7, 1)
    minimum_listing_trade_days: int = Field(default=20, ge=1, le=250)

    @model_validator(mode="after")
    def validate_tradeability_range(self) -> "TradeabilityCalculationRequest":
        if self.requested_start >= self.requested_end:
            raise ValueError("开始日期必须早于结束日期")
        if self.requested_start < date(2016, 1, 1):
            raise ValueError("逐日ST权威数据从2016-01-01开始")
        if self.requested_end > current_date():
            raise ValueError("结束日期不能晚于当前日期")
        return self


class TradeabilityRunState(BaseModel):
    id: UUID
    engine_version: str
    status: Literal["running", "succeeded", "failed"]
    governance_status: Literal["draft", "incomplete", "ready"]
    stage: str
    progress_percent: int
    requested_start: date
    requested_end: date
    minimum_listing_trade_days: int
    snapshot_row_count: int
    st_known_row_count: int
    price_limit_known_row_count: int
    eligible_research_row_count: int
    buy_open_blocked_row_count: int
    sell_open_blocked_row_count: int
    readiness_passed: bool | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class TradeabilityOverviewState(BaseModel):
    run_id: UUID | None = None
    engine_version: str | None = None
    status: str | None = None
    governance_status: str | None = None
    stage: str | None = None
    progress_percent: int = 0
    requested_start: date | None = None
    requested_end: date | None = None
    minimum_listing_trade_days: int = 20
    snapshot_row_count: int = 0
    st_known_row_count: int = 0
    price_limit_known_row_count: int = 0
    eligible_research_row_count: int = 0
    buy_open_blocked_row_count: int = 0
    sell_open_blocked_row_count: int = 0
    readiness_passed: bool | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)
    completed_at: datetime | None = None
    result_boundary: str = (
        "可交易性快照是历史日级研究约束，不等同于真实成交。"
        "T+1卖出资格必须结合账户持仓批次与取得日期判断。"
    )


class TradeabilitySnapshotItem(BaseModel):
    ts_code: str
    current_name: str
    trade_date: date
    exchange: str
    market: str | None = None
    list_date: date
    delist_date: date | None = None
    listing_trade_day_number: int | None = None
    listing_age_known: bool
    listing_stage: Literal["first_5", "first_20", "seasoned"]
    is_listed: bool
    daily_bar_known: bool
    st_status_known: bool
    is_st: bool | None = None
    st_type: str | None = None
    is_suspended: bool
    has_positive_volume: bool
    price_limit_known: bool
    up_limit: Decimal | None = None
    down_limit: Decimal | None = None
    open_at_up_limit: bool | None = None
    open_at_down_limit: bool | None = None
    close_at_up_limit: bool | None = None
    close_at_down_limit: bool | None = None
    can_buy_at_open: bool
    can_sell_at_open: bool
    t_plus_one_required: bool
    eligible_for_research: bool
    restriction_reasons: list[str]


class TradeabilitySnapshotResponse(BaseModel):
    as_of: date
    total: int
    limit: int
    offset: int
    items: list[TradeabilitySnapshotItem]


class TradeabilityDefenseCapability(BaseModel):
    capability_code: str
    name: str
    status: Literal["available", "locked"]
    evidence: str
    boundary: str


class TradeabilityDefenseReason(BaseModel):
    code: str
    label: str
    layer: Literal["market", "research", "liquidity", "execution", "data"]
    blocking: bool
    evidence: str


class TradeabilityDefenseTrendItem(BaseModel):
    trade_date: date
    total_count: int
    research_eligible_count: int
    buy_open_allowed_count: int
    sell_open_allowed_count: int
    coverage_ratio: float
    abrupt_drop: bool


class TradeabilityDefenseItem(BaseModel):
    ts_code: str
    current_name: str
    industry: str | None = None
    exchange: str
    trade_date: date
    listing_stage: Literal["first_5", "first_20", "seasoned"]
    can_buy_at_open: bool
    can_sell_at_open: bool
    eligible_for_research: bool
    defense_buy_allowed: bool
    liquidity_observations: int
    average_amount_cny: Decimal | None = None
    average_turnover_rate: Decimal | None = None
    liquidity_passed: bool
    one_word_up_limit: bool
    one_word_down_limit: bool
    severity: Literal["critical", "warning", "clear"]
    reason_chain: list[TradeabilityDefenseReason]


class TradeabilityDefenseState(BaseModel):
    calculation_run_id: UUID
    engine_version: str
    policy_version: str
    trade_date: date
    liquidity_start_date: date
    liquidity_end_date: date
    lookback_days: int
    required_observations: int
    minimum_average_amount_cny: Decimal
    minimum_average_turnover_rate: Decimal | None = None
    total_count: int
    research_eligible_count: int
    defense_eligible_count: int
    liquidity_known_count: int
    liquidity_pass_count: int
    one_word_up_limit_count: int
    one_word_down_limit_count: int
    new_listing_stage_count: int
    trend: list[TradeabilityDefenseTrendItem]
    capabilities: list[TradeabilityDefenseCapability]
    items: list[TradeabilityDefenseItem]
    blocked_only: bool
    result_boundary: str


class TradeabilityOrderCheckRequest(BaseModel):
    ts_code: str = Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")
    trade_date: date
    side: Literal["BUY", "SELL"]
    acquired_trade_date: date | None = None

    @model_validator(mode="after")
    def validate_order_state(self) -> "TradeabilityOrderCheckRequest":
        if self.trade_date > current_date():
            raise ValueError("交易日期不能晚于当前日期")
        if self.side == "SELL" and self.acquired_trade_date is None:
            raise ValueError("卖出校验必须提供持仓取得日期")
        if self.acquired_trade_date is not None and self.acquired_trade_date > self.trade_date:
            raise ValueError("持仓取得日期不能晚于交易日期")
        return self


class TradeabilityOrderCheckResult(BaseModel):
    ts_code: str
    trade_date: date
    side: Literal["BUY", "SELL"]
    acquired_trade_date: date | None = None
    allowed: bool
    reasons: list[str]
    calculation_run_id: UUID
    engine_version: str
    result_boundary: str = "仅执行规则校验，不创建、提交或撮合订单。"


class ResearchFreshnessState(BaseModel):
    price_date: date | None = None
    metric_date: date | None = None
    adjustment_date: date | None = None
    halt_batch_date: date | None = None
    price_limit_batch_date: date | None = None
    st_batch_date: date | None = None
    latest_input_date: date | None = None
    factor_date: date | None = None
    processed_date: date | None = None
    score_date: date | None = None
    tradeability_date: date | None = None
    advancement_date: date | None = None
    risk_date: date | None = None
    strategy_date: date | None = None
    base_linear_model_run_id: UUID | None = None
    frozen_weight_fingerprint: str | None = None
    advancement_status: str | None = None
    advancement_stage: str | None = None
    advancement_progress_percent: int | None = None
    last_advanced_at: datetime | None = None
    lag_trade_days: int | None = None
    inputs_ready: bool
    strategy_current: bool
    freshness_status: Literal["current", "lagging", "stale", "blocked", "advancing"]


class ResearchSnapshotState(BaseModel):
    snapshot_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    contract_version: Literal["research-snapshot.v1"]
    generated_at: datetime
    as_of_date: date | None = None
    strategy_date: date | None = None
    dates: dict[str, date | None]
    lineage: dict[str, str | UUID | None]
    inputs_ready: bool
    strategy_current: bool
    freshness_status: Literal["current", "lagging", "stale", "blocked", "advancing"]
    lag_trade_days: int | None = None


ScreenerFactorCode = Literal[
    "momentum_20",
    "reversal_5",
    "volatility_20",
    "liquidity_20",
    "size_log_mv",
]
ScreenerExchange = Literal["SH", "SZ", "BJ"]


def default_screener_exchanges() -> list[ScreenerExchange]:
    return ["SH", "SZ"]


class ScreenerFactorWeight(BaseModel):
    factor_code: ScreenerFactorCode
    weight: Decimal = Field(gt=0, le=100)
    orientation: Literal["high", "low"]


class ScreenerFilters(BaseModel):
    minimum_listing_trade_days: int = Field(default=60, ge=20, le=1000)
    exchanges: list[ScreenerExchange] = Field(default_factory=default_screener_exchanges)
    minimum_market_value_yi: Decimal | None = Field(default=None, ge=0)
    maximum_market_value_yi: Decimal | None = Field(default=None, gt=0)
    maximum_pe_ttm: Decimal | None = Field(default=None, gt=0)
    minimum_dividend_yield_ttm: Decimal | None = Field(default=None, ge=0)
    minimum_amount_yi: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_ranges(self) -> "ScreenerFilters":
        if not self.exchanges:
            raise ValueError("至少选择一个交易所")
        if len(set(self.exchanges)) != len(self.exchanges):
            raise ValueError("交易所不能重复")
        if (
            self.minimum_market_value_yi is not None
            and self.maximum_market_value_yi is not None
            and self.minimum_market_value_yi > self.maximum_market_value_yi
        ):
            raise ValueError("最小市值不能大于最大市值")
        return self


class ScreenerEvaluationRequest(BaseModel):
    as_of_date: date | None = None
    template_code: (
        Literal[
            "reversal_low_vol",
            "small_low_vol",
            "low_vol_dividend_watch",
            "growth_breakout",
            "trend_momentum",
            "earnings_improvement",
        ]
        | None
    ) = None
    use_size_neutralized: bool = True
    factors: list[ScreenerFactorWeight] = Field(min_length=1, max_length=5)
    filters: ScreenerFilters = Field(default_factory=ScreenerFilters)
    result_limit: int = Field(default=50, ge=10, le=200)

    @model_validator(mode="after")
    def validate_factor_weights(self) -> "ScreenerEvaluationRequest":
        codes = [item.factor_code for item in self.factors]
        if len(set(codes)) != len(codes):
            raise ValueError("同一因子不能重复配置")
        if sum((item.weight for item in self.factors), Decimal("0")) <= 0:
            raise ValueError("因子权重合计必须大于0")
        return self


class ScreenerFactorDefinition(BaseModel):
    factor_code: ScreenerFactorCode
    factor_name: str
    category: str
    formula: str
    version: str
    research_direction: Literal["positive", "negative", "research"]
    governance_note: str


class ScreenerTemplateState(BaseModel):
    template_code: str
    name: str
    description: str
    style: Literal["offensive", "balanced", "defensive", "core"]
    holding_period: str
    core_evidence: list[str]
    gate_summary: str
    availability: Literal["available", "research_only", "blocked"]
    operational_stage: Literal[
        "manual_ready", "refresh_required", "live_observation", "evidence_accumulated"
    ]
    release_sequence: int = Field(default=99, ge=1, le=99)
    release_plan: Literal["released", "next", "queued", "final"] = "queued"
    factors: list[ScreenerFactorWeight]
    filters: ScreenerFilters
    boundary: str


class ScreenerPrimaryModelState(BaseModel):
    algorithm_code: Literal["lightgbm_lambdarank"] = "lightgbm_lambdarank"
    designated_role: Literal["primary_ranking"] = "primary_ranking"
    registry_role: Literal["champion", "challenger"] | None = None
    research_status: Literal["active_baseline", "research_ready", "paused"] | None = None
    candidate_model_run_id: UUID | None = None
    candidate_model_version: str | None = None
    candidate_artifact_status: Literal["research_candidate", "released", "retired"] | None = None
    release_status: Literal["released", "not_released"]
    active_for_ranking: bool
    release_version: str | None = None
    released_model_run_id: UUID | None = None
    released_artifact_checksum: str | None = None
    effective_from: datetime | None = None
    usage_scope: Literal["research_candidate_ranking"] = "research_candidate_ranking"
    automatic_execution_allowed: Literal[False] = False


class ScreenerConfigurationState(BaseModel):
    snapshot_id: str
    as_of_date: date
    factor_version: str
    preprocessing_version: str
    factors: list[ScreenerFactorDefinition]
    templates: list[ScreenerTemplateState]
    mandatory_gates: list[str]
    scoring_boundary: str
    primary_model: str
    primary_model_state: ScreenerPrimaryModelState
    auxiliary_models: list[str]
    ranking_policy_version: str


class ScreenerFunnelStage(BaseModel):
    stage: str
    label: str
    count: int
    removed_count: int


class ScreenerResultItem(BaseModel):
    rank: int
    ts_code: str
    name: str
    industry: str | None = None
    exchange: str
    close: Decimal
    pct_change: Decimal | None = None
    amount_yi: Decimal
    total_market_value_yi: Decimal | None = None
    pe_ttm: Decimal | None = None
    pb: Decimal | None = None
    dividend_yield_ttm: Decimal | None = None
    listing_trade_day_number: int
    composite_score: float
    primary_model_score: float | None = None
    auxiliary_factor_score: float = 0.0
    factor_values: dict[str, float]
    factor_contributions: dict[str, float]
    challenger_scores: dict[str, Any] = Field(default_factory=dict)
    dragon_tiger_status: Literal["listed", "not_listed", "uncovered"] = "uncovered"
    dragon_tiger_days_20: int | None = None
    dragon_tiger_latest_date: date | None = None
    broker_recommendation_status: Literal["recommended", "not_recommended", "uncovered"] = (
        "uncovered"
    )
    broker_recommendation_month: date | None = None
    broker_recommendation_count: int | None = None
    broker_recommendation_brokers: list[str] = Field(default_factory=list)
    shareholder_count_status: Literal["available", "insufficient", "uncovered"] = "uncovered"
    shareholder_count_latest: int | None = None
    shareholder_count_previous: int | None = None
    shareholder_count_change_ratio: Decimal | None = None
    shareholder_count_announcement_date: date | None = None
    shareholder_count_report_period: date | None = None
    observation_signals: list[str] = Field(default_factory=list)
    restriction_reasons: list[str]


class ScreenerVennSegment(BaseModel):
    membership: str
    count: int


class ScreenerAttributionItem(BaseModel):
    factor_code: ScreenerFactorCode
    factor_name: str
    observation_count: int
    mean_rank_ic: float | None = None
    mean_long_short_return: float | None = None
    weighted_rank_ic_proxy: float | None = None


class ScreenerPoolProfile(BaseModel):
    selected_count: int
    industry_count: int
    top_industry: str | None = None
    top_industry_share: float | None = None
    median_market_value_yi: Decimal | None = None
    median_pe_ttm: Decimal | None = None
    average_pct_change: Decimal | None = None
    average_factor_exposures: dict[str, float]
    style_labels: list[str]


class ScreenerEvaluationState(BaseModel):
    run_id: UUID
    snapshot_id: str
    as_of_date: date
    factor_trade_date: date
    signal_available_date: date | None = None
    preprocessing_version: str
    factor_version: str
    scoring_method: str
    ranking_model: str
    ranking_policy_version: str
    ranking_mode: Literal["lightgbm_primary", "explicit_factor_fallback"]
    primary_model_coverage: Decimal
    ranking_fallback_reason: str | None = None
    template_code: str | None = None
    operational_stage: Literal["manual_ready", "live_observation", "evidence_accumulated"]
    market_regime: dict[str, Any] = Field(default_factory=dict)
    live_observation_policy: dict[str, Any] = Field(default_factory=dict)
    funnel: list[ScreenerFunnelStage]
    items: list[ScreenerResultItem]
    venn_factors: list[ScreenerFactorCode]
    venn_segments: list[ScreenerVennSegment]
    profile: ScreenerPoolProfile
    attribution: list[ScreenerAttributionItem]
    result_boundary: str


class ScreenerFinancialQualityItem(BaseModel):
    rank: int
    ts_code: str
    name: str
    industry: str | None = None
    report_period: date | None = None
    announcement_date: date | None = None
    known_at: date | None = None
    source: str | None = None
    source_version: str | None = None
    report_type: Literal["annual", "semiannual", "quarterly", "other"] | None = None
    data_status: Literal["verified", "partial", "stale", "unavailable"]
    revenue: Decimal | None = None
    revenue_yoy: Decimal | None = None
    net_profit_parent: Decimal | None = None
    net_profit_parent_yoy: Decimal | None = None
    deducted_net_profit: Decimal | None = None
    deducted_net_profit_yoy: Decimal | None = None
    roe: Decimal | None = None
    gross_margin: Decimal | None = None
    net_margin: Decimal | None = None
    operating_cash_flow: Decimal | None = None
    operating_cash_flow_to_net_profit: Decimal | None = None
    debt_to_assets: Decimal | None = None
    current_ratio: Decimal | None = None
    eps: Decimal | None = None
    pe_ttm: Decimal | None = None
    pb: Decimal | None = None
    dividend_yield_ttm: Decimal | None = None
    risk_flags: list[str]


class ScreenerFinancialQualityState(BaseModel):
    run_id: UUID
    as_of_date: date
    factor_trade_date: date
    total_count: int
    accounting_coverage_count: int
    valuation_coverage_count: int
    items: list[ScreenerFinancialQualityItem]
    evidence_boundary: str


ScreenerAiReviewDecision = Literal["retain", "watch", "drop", "insufficient"]
ScreenerAiReviewConfidence = Literal["high", "medium", "low"]
ScreenerAiPolicyEvidenceStatus = Literal["unavailable", "partial", "available"]


class ScreenerAiReviewRequest(BaseModel):
    target_count: int = Field(default=8, ge=5, le=10)
    regenerate: bool = False


class ScreenerAiReviewModelItem(BaseModel):
    ts_code: str = Field(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")
    decision: ScreenerAiReviewDecision
    confidence: ScreenerAiReviewConfidence
    positive_evidence: list[str] = Field(default_factory=list, max_length=6)
    negative_evidence: list[str] = Field(default_factory=list, max_length=6)
    conflicts: list[str] = Field(default_factory=list, max_length=5)
    missing_evidence: list[str] = Field(default_factory=list, max_length=6)
    rationale: str = Field(min_length=1, max_length=600)
    evidence_keys: list[str] = Field(min_length=1, max_length=12)

    @field_validator(
        "positive_evidence",
        "negative_evidence",
        "conflicts",
        "missing_evidence",
        mode="before",
    )
    @classmethod
    def normalize_text_lists(cls, value: Any) -> Any:
        if value is None:
            return []
        if isinstance(value, str):
            normalized = value.strip()
            return [normalized] if normalized else []
        return value


class ScreenerAiReviewModelPayload(BaseModel):
    summary: str = Field(min_length=1, max_length=1000)
    retain_order: list[str] = Field(default_factory=list, max_length=20)
    items: list[ScreenerAiReviewModelItem] = Field(min_length=1, max_length=20)

    @field_validator("summary", mode="before")
    @classmethod
    def normalize_summary(cls, value: Any) -> Any:
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return value


class ScreenerAiReviewItem(BaseModel):
    original_rank: int = Field(ge=1, le=20)
    review_rank: int | None = Field(default=None, ge=1, le=10)
    ts_code: str
    name: str
    industry: str | None = None
    decision: ScreenerAiReviewDecision
    confidence: ScreenerAiReviewConfidence
    positive_evidence: list[str] = Field(default_factory=list)
    negative_evidence: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    rationale: str
    evidence_references: list[str] = Field(default_factory=list)
    policy_evidence_status: ScreenerAiPolicyEvidenceStatus = "unavailable"


class ScreenerAiReviewReliabilityState(BaseModel):
    status: Literal["stable", "observing", "degraded"]
    sample_size: int = Field(ge=0, le=20)
    succeeded_count: int = Field(ge=0, le=20)
    failed_count: int = Field(ge=0, le=20)
    consecutive_failure_count: int = Field(ge=0, le=20)
    success_ratio: Decimal = Field(ge=0, le=1)
    target_success_ratio: Decimal = Field(ge=0, le=1)
    minimum_sample_size: int = Field(ge=1, le=20)
    last_attempt_status: Literal["succeeded", "failed"] | None = None
    last_attempt_at: datetime | None = None
    last_error: str | None = None
    gate_passed: bool = False
    version_scope: str


class ScreenerAiReviewAttemptState(BaseModel):
    screener_run_id: UUID
    status: Literal["not_started", "running", "succeeded", "failed"]
    attempt_id: UUID | None = None
    review_id: UUID | None = None
    target_count: int | None = Field(default=None, ge=5, le=10)
    model_id: str | None = None
    prompt_version: str
    candidate_fingerprint: str | None = None
    requested_at: datetime | None = None
    completed_at: datetime | None = None
    elapsed_seconds: int = Field(default=0, ge=0)
    error_message: str | None = None
    retryable: bool = False
    reused: bool = False
    reused_from_review_id: UUID | None = None
    reliability: ScreenerAiReviewReliabilityState


class ScreenerAiReviewState(BaseModel):
    id: UUID
    screener_run_id: UUID
    status: Literal["succeeded"] = "succeeded"
    source_candidate_count: int = Field(ge=1, le=20)
    target_count: int = Field(ge=5, le=10)
    retained_count: int = Field(ge=0, le=10)
    as_of_date: date
    factor_trade_date: date
    ranking_model: str
    ranking_policy_version: str
    provider: str = "mimo"
    model_id: str
    prompt_version: str
    evidence_hash: str
    candidate_fingerprint: str | None = None
    output_hash: str
    summary: str
    policy_evidence_status: ScreenerAiPolicyEvidenceStatus = "unavailable"
    requested_at: datetime
    completed_at: datetime
    reused_from_review_id: UUID | None = None
    items: list[ScreenerAiReviewItem]
    reliability: ScreenerAiReviewReliabilityState
    manual_only: Literal[True] = True
    automatic_execution_allowed: Literal[False] = False
    result_boundary: str = (
        "AI仅复核冻结候选证据，不改变原始模型排名，不构成买卖、仓位或收益建议。"
    )


class ResearchAdvancementRunState(BaseModel):
    id: UUID
    status: Literal["running", "succeeded", "failed", "noop"]
    stage: str
    progress_percent: int
    target_trade_date: date
    prior_strategy_date: date | None = None
    factor_start: date | None = None
    base_linear_model_run_id: UUID
    frozen_weight_fingerprint: str
    factor_row_count: int
    processed_row_count: int
    score_row_count: int
    tradeability_run_id: UUID | None = None
    forward_advancement_run_id: UUID | None = None
    forward_shadow_run_id: UUID | None = None
    forward_account_run_id: UUID | None = None
    risk_monitor_run_id: UUID | None = None
    stability_run_id: UUID | None = None
    configuration: dict[str, Any]
    error_message: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
