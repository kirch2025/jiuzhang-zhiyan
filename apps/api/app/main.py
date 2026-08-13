import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal, cast
from uuid import UUID

import psycopg
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.middleware.cors import CORSMiddleware

from .access_control import AccessBoundaryMiddleware, access_policy_state
from .audit_middleware import AuditTrailMiddleware
from .audit_schemas import (
    AuditCategory,
    AuditOutcome,
    PlatformAuditEventListResponse,
    PlatformAuditIntegrityState,
    PlatformAuditOverviewState,
)
from .audit_service import AuditTrailError, PlatformAuditService
from .auth_middleware import (
    CSRF_COOKIE,
    AuthenticationMiddleware,
    current_principal,
)
from .auth_schemas import (
    AuditEventListResponse,
    AuthSessionState,
    ChangePasswordRequest,
    LoginRequest,
    MessageResponse,
    PasswordResetRequest,
    SessionListResponse,
    UserAdminItem,
    UserCreateRequest,
    UserListResponse,
    UserUpdateRequest,
)
from .auth_service import (
    SESSION_COOKIE,
    AuthenticationError,
    AuthPrincipal,
    AuthService,
    PasswordPolicyError,
    UserConflictError,
)
from .automation_scheduler import daily_sync_scheduler
from .backtest_center_service import BacktestCenterService
from .broker_execution_service import (
    BrokerExecutionConfig,
    BrokerExecutionError,
    BrokerExecutionService,
)
from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .credential_probe import probe_akshare, probe_mimo, probe_tdx, probe_tushare
from .cross_asset_service import (
    load_broker_recommendation_board,
    load_cross_asset_overview,
    load_macro_calendar_cockpit,
)
from .daily_workflow_service import DailyWorkflowError, DailyWorkflowService
from .data_repository import DataRepository
from .data_sources.base import DataSourceError
from .data_sync import DataSyncError, FoundationSyncService
from .database import DatabaseUnavailableError, open_database
from .database_probe import test_database_connection
from .executable_portfolio_service import (
    ExecutablePortfolioConfig,
    ExecutablePortfolioError,
    ExecutablePortfolioService,
)
from .factor_diagnostics_service import (
    build_candidate_factor_diagnostics,
    build_factor_diagnostics,
)
from .factor_research_service import FactorResearchService
from .factor_service import FactorCalculationService
from .forward_advancement_service import (
    ForwardAdvancementError,
    ForwardAdvancementService,
)
from .forward_stability_service import (
    ForwardStabilityConfig,
    ForwardStabilityError,
    ForwardStabilityService,
)
from .fundamental_factor_research_service import FundamentalFactorResearchService
from .industry_leader_observation_service import (
    IndustryLeaderObservationError,
    IndustryLeaderObservationService,
)
from .intraday_market_scheduler import intraday_market_scheduler
from .intraday_market_service import (
    IntradayMarketError,
    build_intraday_market_payload,
    build_intraday_security_payload,
    load_intraday_batch_verification,
    load_intraday_market_state,
    load_intraday_security_quote,
    verify_all_intraday_security_snapshots,
)
from .linear_model_service import (
    LinearFactorModelService,
    LinearModelConfig,
    LinearModelError,
)
from .manual_trading_service import ManualTradingError, ManualTradingService
from .market_dragon_tiger_service import (
    MarketDragonTigerError,
    load_market_dragon_tiger,
)
from .market_heatmap_service import MarketHeatmapError, MarketHeatmapService
from .market_index_service import MarketIndexService
from .market_regime_service import MarketRegimeError, MarketRegimeService
from .market_research_context import (
    build_quant_research_rating,
    enrich_factor_percentiles,
    enrich_market_style,
    index_correlations,
    verified_dividend_events,
)
from .market_technical_breadth_service import (
    MarketTechnicalBreadthError,
    MarketTechnicalBreadthService,
)
from .migrations import MigrationError, apply_migrations
from .model_horizon_stability_service import (
    ModelHorizonStabilityError,
    ModelHorizonStabilityService,
)
from .model_research_service import ModelResearchError, ModelResearchService
from .portfolio_nav_service import (
    PortfolioNavConfig,
    PortfolioNavError,
    PortfolioNavService,
)
from .research_freshness_service import (
    ResearchFreshnessError,
    ResearchFreshnessService,
)
from .research_snapshot_service import ResearchSnapshotService
from .risk_monitor_service import (
    RiskMonitorConfig,
    RiskMonitorError,
    RiskMonitorService,
)
from .schemas import (
    AccessPolicyState,
    AdjustmentFactorSeriesResponse,
    AiModelInput,
    AiModelState,
    AutomationScheduleInput,
    AutomationScheduleState,
    BacktestCenterReadinessState,
    BrokerExecutionCorporateActionItem,
    BrokerExecutionCorporateActionResponse,
    BrokerExecutionDailyItem,
    BrokerExecutionDailyResponse,
    BrokerExecutionOrderItem,
    BrokerExecutionOrderResponse,
    BrokerExecutionOverviewState,
    BrokerExecutionPositionItem,
    BrokerExecutionPositionResponse,
    BrokerExecutionRequest,
    BrokerExecutionRunState,
    BrokerRecommendationBoardState,
    ConnectionTestResult,
    CredentialTestResult,
    CrossAssetOverviewState,
    DailyBackfillRequest,
    DailySeriesResponse,
    DailyWorkflowCreated,
    DailyWorkflowRequest,
    DatabaseConnectionInput,
    DatabaseConnectionState,
    DataBatchState,
    DataCoverageAudit,
    DataOverviewState,
    DataQualityIssueState,
    DataQualityIssueSummaryItem,
    DataSourcesInput,
    DataSourcesState,
    DividendBackfillRequest,
    DividendEventSeriesResponse,
    ExecutablePortfolioConstituentItem,
    ExecutablePortfolioConstituentResponse,
    ExecutablePortfolioMetricItem,
    ExecutablePortfolioOrderItem,
    ExecutablePortfolioOrderResponse,
    ExecutablePortfolioOverviewState,
    ExecutablePortfolioRebalanceItem,
    ExecutablePortfolioRebalanceResponse,
    ExecutablePortfolioRequest,
    ExecutablePortfolioRunState,
    FactorCalculationRequest,
    FactorDefinitionItem,
    FactorDiagnosticsState,
    FactorEvaluationSeriesItem,
    FactorEvaluationSeriesResponse,
    FactorEvaluationSummaryItem,
    FactorOverviewState,
    FactorResearchOverviewState,
    FactorResearchRequest,
    FactorResearchRunState,
    FactorRunCreated,
    FactorRunState,
    FactorSnapshotSeriesResponse,
    ForwardAdvancementDailyItem,
    ForwardAdvancementDailyResponse,
    ForwardAdvancementOverviewState,
    ForwardAdvancementRunState,
    ForwardStabilityDriftItem,
    ForwardStabilityDriftResponse,
    ForwardStabilityPeriodItem,
    ForwardStabilityPeriodResponse,
    ForwardStabilityRunState,
    FoundationSyncRequest,
    FundamentalFactorResearchState,
    HealthResult,
    IndustryLeaderActivationRequest,
    IndustryLeaderObservationState,
    IntradayBatchVerificationState,
    IntradayMarketState,
    IntradaySecuritySnapshot,
    IntradayTimeSeriesReadinessState,
    LinearModelConstituentItem,
    LinearModelConstituentResponse,
    LinearModelOverviewState,
    LinearModelPeriodMetricItem,
    LinearModelPortfolioMetricItem,
    LinearModelRebalanceItem,
    LinearModelRebalanceResponse,
    LinearModelRequest,
    LinearModelRunState,
    LinearModelWeightItem,
    MacroCalendarCockpitState,
    ManualAccountInitializeRequest,
    ManualAccountOverviewState,
    ManualBrokerReconciliationOverviewState,
    ManualBrokerReconciliationState,
    ManualBrokerStatementLineRequest,
    ManualCashFlowRequest,
    ManualCashFlowState,
    ManualDailyCandidateFreezeRequest,
    ManualDailyCandidateFreezeState,
    ManualDailyCashConfirmationRequest,
    ManualDailyCashConfirmationState,
    ManualPositionRiskManagerState,
    ManualPostExitReviewListState,
    ManualPretradeCheckRequest,
    ManualPretradeCheckState,
    ManualTradeFeeQuoteRequest,
    ManualTradeFeeQuoteState,
    ManualTradeFillListState,
    ManualTradeFillRequest,
    ManualTradeFillState,
    MarketCapitalFlowState,
    MarketDragonTigerState,
    MarketEvidenceSyncRequest,
    MarketFactorStyleState,
    MarketHeatmapState,
    MarketIndexTickerState,
    MarketRegimeState,
    MarketTechnicalBreadthState,
    ModelHorizonStabilityState,
    ModelResearchControlUpdate,
    ModelResearchOperationsState,
    ModelResearchRunCreated,
    PortfolioNavCorporateActionItem,
    PortfolioNavCorporateActionResponse,
    PortfolioNavDailyItem,
    PortfolioNavDailyResponse,
    PortfolioNavOverviewState,
    PortfolioNavPositionItem,
    PortfolioNavPositionResponse,
    PortfolioNavRequest,
    PortfolioNavRunState,
    PortfolioNavTradeItem,
    PortfolioNavTradeResponse,
    ReadinessResult,
    ReferenceBackfillRequest,
    ResearchAdvancementRunState,
    ResearchFreshnessState,
    ResearchSnapshotState,
    RiskMonitorAlertItem,
    RiskMonitorAlertResponse,
    RiskMonitorAlertSummaryItem,
    RiskMonitorAlertSummaryResponse,
    RiskMonitorDailyItem,
    RiskMonitorDailyResponse,
    RiskMonitorOverviewState,
    RiskMonitorRequest,
    RiskMonitorRunState,
    ScoreStabilityConstituentItem,
    ScoreStabilityConstituentResponse,
    ScoreStabilityMetricItem,
    ScoreStabilityOverviewState,
    ScoreStabilityRebalanceItem,
    ScoreStabilityRebalanceResponse,
    ScoreStabilityRequest,
    ScoreStabilityRunState,
    ScreenerConfigurationState,
    ScreenerEvaluationRequest,
    ScreenerEvaluationState,
    ScreenerFinancialQualityState,
    SecurityAnalysisRequest,
    SecurityAnalysisState,
    SecurityChipDistributionState,
    SecurityChipHistoryState,
    SecurityFinancialState,
    SecurityListResponse,
    SecurityResearchContext,
    SecurityResearchProfile,
    SecurityResearchRadarState,
    SecurityTechnicalPositionState,
    ShareholderFactorReadinessState,
    StrategyAnalysisRequest,
    StrategyAnalysisScope,
    StrategyAnalysisState,
    SyncJobCreated,
    SyncJobState,
    TargetQuoteBatchState,
    TargetQuoteRequest,
    TaskControlState,
    TaskRunnerState,
    TdxConnectivityState,
    TerminalPositionEpisodeItem,
    TerminalPositionEpisodeResponse,
    TerminalPositionOverviewState,
    TerminalPositionRequest,
    TerminalPositionRetryItem,
    TerminalPositionRetryResponse,
    TerminalPositionRunState,
    TradeabilityCalculationRequest,
    TradeabilityDefenseState,
    TradeabilityOrderCheckRequest,
    TradeabilityOrderCheckResult,
    TradeabilityOverviewState,
    TradeabilityRunState,
    TradeabilitySnapshotItem,
    TradeabilitySnapshotResponse,
    TradingHaltSeriesResponse,
    TurnoverControlConstituentItem,
    TurnoverControlConstituentResponse,
    TurnoverControlMetricItem,
    TurnoverControlOverviewState,
    TurnoverControlRebalanceItem,
    TurnoverControlRebalanceResponse,
    TurnoverControlRequest,
    TurnoverControlRunState,
)
from .score_stability_service import (
    ScoreStabilityConfig,
    ScoreStabilityError,
    ScoreStabilityService,
)
from .screener_service import ScreenerError, ScreenerService
from .security_ai_service import SecurityAiService
from .security_chip_service import (
    SecurityChipError,
    fetch_security_chip_history,
    unavailable_chip_state,
)
from .security_radar_service import load_security_research_radar
from .security_technical_service import build_security_technical_position
from .shareholder_structure_service import (
    load_security_shareholder_structure,
    load_shareholder_factor_readiness,
)
from .strategy_ai_service import StrategyAiError, StrategyAiService
from .sync_worker import read_worker_heartbeat
from .target_quote_service import TargetQuoteError, target_quote_service
from .task_control_service import load_task_control_state
from .tdx_connectivity_service import TdxConnectivityService
from .terminal_position_service import (
    TerminalPositionConfig,
    TerminalPositionError,
    TerminalPositionService,
)
from .tradeability_defense_service import (
    TradeabilityDefenseError,
    TradeabilityDefenseService,
)
from .tradeability_rules import evaluate_order
from .tradeability_service import (
    TradeabilityConfig,
    TradeabilityError,
    TradeabilityService,
)
from .turnover_control_service import (
    TurnoverControlConfig,
    TurnoverControlError,
    TurnoverControlService,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    daily_sync_scheduler.start()
    intraday_market_scheduler.start()
    try:
        yield
    finally:
        intraday_market_scheduler.stop()
        daily_sync_scheduler.stop()


app = FastAPI(
    title="九章智研 API",
    version="0.1.0",
    description="九章智研一期工程底座接口",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type", "X-Jiuzhang-CSRF-Token"],
)
app.add_middleware(AccessBoundaryMiddleware)
app.add_middleware(AuditTrailMiddleware)
app.add_middleware(AuthenticationMiddleware)

tdx_connectivity_service = TdxConnectivityService()
market_index_service = MarketIndexService()
market_heatmap_service = MarketHeatmapService()
backtest_center_service = BacktestCenterService()
model_research_service = ModelResearchService()
model_horizon_stability_service = ModelHorizonStabilityService()
industry_leader_observation_service = IndustryLeaderObservationService()
market_regime_service = MarketRegimeService()
market_technical_breadth_service = MarketTechnicalBreadthService()


def get_store() -> EncryptedBootstrapStore:
    return EncryptedBootstrapStore()


def get_audit_service() -> PlatformAuditService:
    return PlatformAuditService()


def get_auth_service() -> AuthService:
    return AuthService()


def secure_cookies() -> bool:
    return os.getenv("JIUZHANG_SECURE_COOKIES", "false").lower() in {"1", "true", "yes"}


def require_admin(request: Request) -> AuthPrincipal:
    principal = current_principal(request)
    if not principal.permits("user.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要系统管理员权限")
    return principal


@app.get("/health", response_model=HealthResult)
def health() -> HealthResult:
    return HealthResult()


@app.post("/api/v1/auth/login", response_model=AuthSessionState)
def auth_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthSessionState:
    try:
        session, raw_token = service.login(
            payload.username,
            payload.password,
            client_host=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except (ConfigStoreError, DatabaseUnavailableError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="系统登录依赖的数据库设置未就绪，请先在系统设置完成 PostgreSQL 配置并验证后重试",
        ) from exc
    response.set_cookie(
        SESSION_COOKIE,
        raw_token,
        httponly=True,
        path="/",
        secure=secure_cookies(),
        samesite="lax",
        max_age=8 * 60 * 60,
    )
    response.set_cookie(
        CSRF_COOKIE,
        session.csrf_token,
        httponly=False,
        path="/",
        secure=secure_cookies(),
        samesite="lax",
        max_age=8 * 60 * 60,
    )
    response.headers["Cache-Control"] = "no-store"
    return session


@app.get("/api/v1/auth/me", response_model=AuthSessionState)
def auth_me(request: Request) -> AuthSessionState:
    principal = current_principal(request)
    csrf_token = request.cookies.get(CSRF_COOKIE)
    if not csrf_token or not AuthService().csrf_valid(principal.session_id, csrf_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录安全令牌无效")
    return AuthSessionState(
        user=principal.as_user_state(),
        csrf_token=csrf_token,
        expires_at=principal.expires_at,
    )


@app.post("/api/v1/auth/logout", response_model=MessageResponse)
def auth_logout(
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    principal = current_principal(request)
    service.logout(
        principal,
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return MessageResponse(message="已安全退出")


@app.post("/api/v1/auth/change-password", response_model=MessageResponse)
def auth_change_password(
    payload: ChangePasswordRequest,
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    principal = current_principal(request)
    try:
        service.change_password(
            principal,
            payload.current_password,
            payload.new_password,
            client_host=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return MessageResponse(message="密码已更新，其他登录会话已退出")


@app.get("/api/v1/auth/admin/users", response_model=UserListResponse)
def auth_users(
    _: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserListResponse:
    return UserListResponse(items=service.list_users())


@app.post("/api/v1/auth/admin/users", response_model=UserAdminItem)
def auth_create_user(
    payload: UserCreateRequest,
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserAdminItem:
    try:
        return service.create_user(actor, payload)
    except (PasswordPolicyError, UserConflictError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@app.put("/api/v1/auth/admin/users/{user_id}", response_model=UserAdminItem)
def auth_update_user(
    user_id: UUID,
    payload: UserUpdateRequest,
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> UserAdminItem:
    try:
        return service.update_user(actor, user_id, payload)
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except UserConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@app.post("/api/v1/auth/admin/users/{user_id}/reset-password", response_model=MessageResponse)
def auth_reset_password(
    user_id: UUID,
    payload: PasswordResetRequest,
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    try:
        service.reset_password(actor, user_id, payload.temporary_password)
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return MessageResponse(message="临时密码已重置，目标用户必须在下次登录时修改密码")


@app.get("/api/v1/auth/admin/sessions", response_model=SessionListResponse)
def auth_sessions(
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> SessionListResponse:
    return SessionListResponse(items=service.list_sessions(actor.session_id))


@app.post("/api/v1/auth/admin/sessions/{session_id}/revoke", response_model=MessageResponse)
def auth_revoke_session(
    session_id: UUID,
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> MessageResponse:
    service.revoke_session(actor, session_id)
    return MessageResponse(message="会话已撤销")


@app.get("/api/v1/auth/admin/audit", response_model=AuditEventListResponse)
def auth_audit(
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    service: Annotated[AuthService, Depends(get_auth_service)],
    limit: int = Query(default=100, ge=1, le=500),
) -> AuditEventListResponse:
    if not actor.permits("audit.read") and not actor.permits("user.manage"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要审计查看权限")
    return AuditEventListResponse(items=service.list_audit_events(limit))


@app.get("/api/v1/audit/overview", response_model=PlatformAuditOverviewState)
def platform_audit_overview(
    service: Annotated[PlatformAuditService, Depends(get_audit_service)],
) -> PlatformAuditOverviewState:
    try:
        return service.overview()
    except (AuditTrailError, ConfigStoreError, DatabaseUnavailableError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get("/api/v1/audit/events", response_model=PlatformAuditEventListResponse)
def platform_audit_events(
    service: Annotated[PlatformAuditService, Depends(get_audit_service)],
    category: Annotated[AuditCategory | None, Query()] = None,
    outcome: Annotated[AuditOutcome | None, Query()] = None,
    username: Annotated[str | None, Query(max_length=64)] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PlatformAuditEventListResponse:
    try:
        return service.list_events(
            category=category,
            outcome=outcome,
            username=username,
            search=search,
            limit=limit,
            offset=offset,
        )
    except (AuditTrailError, ConfigStoreError, DatabaseUnavailableError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get("/api/v1/audit/integrity", response_model=PlatformAuditIntegrityState)
def platform_audit_integrity(
    service: Annotated[PlatformAuditService, Depends(get_audit_service)],
) -> PlatformAuditIntegrityState:
    try:
        return service.verify_integrity()
    except (AuditTrailError, ConfigStoreError, DatabaseUnavailableError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get("/api/v1/system/access-policy", response_model=AccessPolicyState)
def system_access_policy() -> AccessPolicyState:
    return AccessPolicyState.model_validate(access_policy_state())


@app.get("/api/v1/system/task-runner", response_model=TaskRunnerState)
def system_task_runner(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TaskRunnerState:
    heartbeat = read_worker_heartbeat()
    try:
        with open_database(store) as connection:
            counts = connection.execute(
                """
                select count(*) filter (where status='queued')::integer as queued,
                       count(*) filter (where status='running')::integer as running
                from sync_job
                """
            ).fetchone()
    except DatabaseUnavailableError:
        counts = None
    heartbeat["queued_jobs"] = int(counts["queued"] or 0) if counts else 0
    heartbeat["running_jobs"] = int(counts["running"] or 0) if counts else 0
    return TaskRunnerState.model_validate(heartbeat)


@app.get("/api/v1/system/task-control", response_model=TaskControlState)
def system_task_control(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TaskControlState:
    try:
        automation = daily_sync_scheduler.snapshot(store).model_dump()
        intraday = intraday_market_scheduler.snapshot()
        worker = read_worker_heartbeat()
        with open_database(store) as connection:
            payload = load_task_control_state(
                connection,
                worker=worker,
                automation=automation,
                intraday=intraday,
            )
        return TaskControlState.model_validate(payload)
    except (ConfigStoreError, DatabaseUnavailableError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="统一任务控制状态暂不可用",
        ) from exc


@app.post(
    "/api/v1/system/automation/workflows",
    response_model=DailyWorkflowCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_daily_workflow(
    payload: DailyWorkflowRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DailyWorkflowCreated:
    try:
        job_id, job_status, reused = DailyWorkflowService(store).prepare_job(payload)
    except DailyWorkflowError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    request.state.audit_target_id = str(job_id)
    request.state.audit_data_cutoff = payload.target_trade_date
    request.state.audit_detail = {
        "workflow_type": payload.workflow_type,
        "target_trade_date": payload.target_trade_date.isoformat(),
        "trigger": payload.trigger,
        "force": payload.force,
        "reused": reused,
        "automatic_trading_allowed": False,
    }
    return DailyWorkflowCreated(
        job_id=job_id,
        status=job_status,
        reused=reused,
    )


@app.get("/ready", response_model=ReadinessResult)
def readiness(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ReadinessResult:
    try:
        database = store.state()
        data_sources = store.data_sources_state()
        ai_model = store.ai_model_state()
        checks: dict[str, Literal["ready", "unconfigured"]] = {
            "encrypted_settings": "ready",
            "postgresql": "unconfigured",
            "data_sources": ("ready" if data_sources.configured else "unconfigured"),
            "ai_model": "ready" if ai_model.configured else "unconfigured",
        }
        if database.configured:
            with open_database(store) as connection:
                connection.execute("select 1").fetchone()
            checks["postgresql"] = "ready"
        return ReadinessResult(checks=checks)
    except (
        ConfigStoreError,
        DatabaseUnavailableError,
        psycopg.Error,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="System settings or PostgreSQL readiness check failed",
        ) from exc


@app.get("/api/v1/system/database", response_model=DatabaseConnectionState)
def database_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DatabaseConnectionState:
    try:
        return store.state()
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.post("/api/v1/system/database/test", response_model=ConnectionTestResult)
def database_test(config: DatabaseConnectionInput) -> ConnectionTestResult:
    return test_database_connection(config)


@app.put("/api/v1/system/database", response_model=DatabaseConnectionState)
def database_save(
    config: DatabaseConnectionInput,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DatabaseConnectionState:
    probe = test_database_connection(config)
    if not probe.ok:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=probe.message,
        )
    try:
        previous = store.state()
        result = store.save_database(config)
        changed = [
            field
            for field in ("host", "port", "username", "database", "sslmode")
            if getattr(previous, field) != getattr(result, field)
        ]
        request.state.audit_detail = {
            "changed_fields": changed,
            "credential_replaced": True,
            "connection_verified": True,
        }
        request.state.audit_target_id = "postgresql"
        return result
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get("/api/v1/system/data-sources", response_model=DataSourcesState)
def data_sources_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DataSourcesState:
    try:
        return store.data_sources_state()
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/system/data-sources/tdx-health",
    response_model=TdxConnectivityState,
)
def tdx_connectivity_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TdxConnectivityState:
    try:
        return tdx_connectivity_service.check(store)
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="无法读取通达信数据源配置",
        ) from exc


@app.post(
    "/api/v1/system/data-sources/test",
    response_model=list[CredentialTestResult],
)
def data_sources_test(config: DataSourcesInput) -> list[CredentialTestResult]:
    return [probe_tdx(config), probe_tushare(config), probe_akshare()]


@app.put("/api/v1/system/data-sources", response_model=DataSourcesState)
def data_sources_save(
    config: DataSourcesInput,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DataSourcesState:
    try:
        previous = store.data_sources_state()
        result = store.save_data_sources(config)
        request.state.audit_detail = {
            "priority_before": list(previous.priority),
            "priority_after": list(result.priority),
            "akshare_enabled_before": previous.akshare_enabled,
            "akshare_enabled_after": result.akshare_enabled,
            "credentials_replaced": ["tushare", "tdx"],
        }
        request.state.audit_target_id = "market-data-providers"
        return result
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get("/api/v1/system/ai-model", response_model=AiModelState)
def ai_model_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> AiModelState:
    try:
        return store.ai_model_state()
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.post("/api/v1/system/ai-model/test", response_model=CredentialTestResult)
def ai_model_test(config: AiModelInput) -> CredentialTestResult:
    return probe_mimo(config)


@app.put("/api/v1/system/ai-model", response_model=AiModelState)
def ai_model_save(
    config: AiModelInput,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> AiModelState:
    try:
        previous = store.ai_model_state()
        result = store.save_ai_model(config)
        request.state.audit_detail = {
            "provider": result.provider,
            "model_before": previous.model,
            "model_after": result.model,
            "base_url_changed": previous.base_url != result.base_url,
            "credential_replaced": True,
        }
        request.state.audit_target_id = result.model or "mimo"
        return result
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/system/automation/daily-sync",
    response_model=AutomationScheduleState,
)
def automation_schedule_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> AutomationScheduleState:
    try:
        return daily_sync_scheduler.snapshot(store)
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.put(
    "/api/v1/system/automation/daily-sync",
    response_model=AutomationScheduleState,
)
def automation_schedule_save(
    config: AutomationScheduleInput,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> AutomationScheduleState:
    try:
        previous = daily_sync_scheduler.snapshot(store)
        store.save_automation_schedule(config)
        daily_sync_scheduler.wake()
        result = daily_sync_scheduler.snapshot(store)
        request.state.audit_detail = {
            "enabled_before": previous.enabled,
            "enabled_after": result.enabled,
            "midday_enabled_before": previous.midday_enabled,
            "midday_enabled_after": result.midday_enabled,
            "midday_time_before": previous.midday_time,
            "midday_time_after": result.midday_time,
            "primary_time_before": previous.primary_time,
            "primary_time_after": result.primary_time,
            "retry_time_before": previous.retry_time,
            "retry_time_after": result.retry_time,
            "advance_research_before": previous.advance_research,
            "advance_research_after": result.advance_research,
        }
        request.state.audit_target_id = "daily-close-sync"
        return result
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/ai/strategy-analysis/latest",
    response_model=StrategyAnalysisState,
)
def latest_strategy_analysis(
    scope: StrategyAnalysisScope,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> StrategyAnalysisState:
    try:
        result = StrategyAiService(store).latest(scope)
    except (
        ConfigStoreError,
        DatabaseUnavailableError,
        MigrationError,
        StrategyAiError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="当前工作区尚无九章AI研究解读",
        )
    return result


@app.post(
    "/api/v1/ai/strategy-analysis",
    response_model=StrategyAnalysisState,
)
def generate_strategy_analysis(
    payload: StrategyAnalysisRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> StrategyAnalysisState:
    try:
        result = StrategyAiService(store).generate(
            payload.scope,
            regenerate=payload.regenerate,
        )
        request.state.audit_target_id = str(result.id)
        request.state.audit_model_version = result.model_id
        request.state.audit_data_cutoff = (
            date.fromisoformat(result.data_cutoff) if result.data_cutoff else None
        )
        request.state.audit_detail = {
            "scope": result.scope,
            "prompt_version": result.prompt_version,
            "regenerated": payload.regenerate,
            "reference_count": len(result.references),
        }
        return result
    except (
        ConfigStoreError,
        DatabaseUnavailableError,
        MigrationError,
        StrategyAiError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/ai/security-analysis/latest",
    response_model=SecurityAnalysisState,
)
def latest_security_analysis(
    ts_code: Annotated[str, Query(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$")],
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    analysis_mode: Annotated[Literal["standard", "deep"], Query()] = "standard",
) -> SecurityAnalysisState:
    try:
        result = SecurityAiService(store).latest_security(ts_code, analysis_mode)
    except (
        ConfigStoreError,
        DatabaseUnavailableError,
        MigrationError,
        StrategyAiError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="当前证券尚无九章AI研究解读",
        )
    return result


@app.post(
    "/api/v1/ai/security-analysis",
    response_model=SecurityAnalysisState,
)
def generate_security_analysis(
    payload: SecurityAnalysisRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SecurityAnalysisState:
    try:
        result = SecurityAiService(store).generate_security(
            payload.ts_code,
            analysis_mode=payload.analysis_mode,
            regenerate=payload.regenerate,
        )
        request.state.audit_target_id = result.ts_code
        request.state.audit_model_version = result.model_id
        request.state.audit_data_cutoff = (
            date.fromisoformat(result.data_cutoff) if result.data_cutoff else None
        )
        request.state.audit_detail = {
            "analysis_id": str(result.id),
            "prompt_version": result.prompt_version,
            "analysis_mode": result.analysis_mode,
            "regenerated": payload.regenerate,
            "reference_count": len(result.references),
        }
        return result
    except (
        ConfigStoreError,
        DatabaseUnavailableError,
        MigrationError,
        StrategyAiError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.post(
    "/api/v1/data/sync/foundation",
    response_model=SyncJobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_foundation_sync(
    payload: FoundationSyncRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SyncJobCreated:
    service = FoundationSyncService(store=store)
    try:
        job_id = service.prepare_job(payload)
    except DataSyncError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    request.state.audit_target_id = str(job_id)
    request.state.audit_data_cutoff = payload.daily_trade_date
    request.state.audit_detail = {
        "trigger": payload.trigger,
        "calendar_start": payload.calendar_start.isoformat(),
        "calendar_end": payload.calendar_end.isoformat(),
        "daily_trade_date": (
            payload.daily_trade_date.isoformat() if payload.daily_trade_date else None
        ),
        "schedule_attempt": payload.schedule_attempt,
    }
    return SyncJobCreated(job_id=job_id, status="queued")


@app.get("/api/v1/data/sync/jobs/{job_id}", response_model=SyncJobState)
def sync_job_state(
    job_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SyncJobState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            job = DataRepository(connection).get_job(job_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="同步任务不存在",
        )
    return SyncJobState.model_validate(job)


@app.get("/api/v1/data/overview", response_model=DataOverviewState)
def data_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DataOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return DataOverviewState(schema_ready=True, **overview)


@app.get(
    "/api/v1/market/indices/realtime",
    response_model=MarketIndexTickerState,
)
def realtime_market_indices() -> MarketIndexTickerState:
    try:
        return market_index_service.snapshot()
    except DataSourceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="通达信重要指数行情暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/intraday/readiness",
    response_model=IntradayTimeSeriesReadinessState,
)
def intraday_timeseries_readiness(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> IntradayTimeSeriesReadinessState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            evidence = DataRepository(connection).intraday_timeseries_readiness()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    estimated_rows = int(evidence.get("estimated_minute_rows") or 0)
    storage_bytes = int(evidence.get("storage_bytes") or 0)
    timescale_installed = bool(evidence.get("timescale_installed"))
    latest_run = evidence.get("latest_run")
    upgrade_reasons: list[str] = []
    if estimated_rows >= 100_000_000:
        upgrade_reasons.append("分钟记录估算量达到1亿行PoC门槛")
    if storage_bytes >= 107_374_182_400:
        upgrade_reasons.append("分钟证据存储达到100GiB PoC门槛")
    decision = (
        "timescale_active"
        if timescale_installed
        else "start_timescale_poc"
        if upgrade_reasons
        else "keep_postgresql"
    )
    state = (
        "degraded"
        if latest_run and latest_run.get("status") == "failed"
        else "collecting"
        if estimated_rows > 0
        else "contract_ready"
    )
    return IntradayTimeSeriesReadinessState.model_validate(
        {
            "status": state,
            "active_subscription_count": int(evidence.get("active_subscription_count") or 0),
            "subscription_breakdown": evidence.get("subscription_breakdown") or [],
            "estimated_minute_rows": estimated_rows,
            "storage_bytes": storage_bytes,
            "latest_minute_at": evidence.get("latest_minute_at"),
            "latest_trade_date": evidence.get("latest_trade_date"),
            "partition_count": int(evidence.get("partition_count") or 0),
            "partitions": evidence.get("partitions") or [],
            "timescale_installed": timescale_installed,
            "timescale_decision": decision,
            "upgrade_reasons": upgrade_reasons,
            "retention_policies": evidence.get("retention_policies") or [],
            "latest_run": latest_run,
            "evidence_boundary": (
                "当前只开放最多500只证券的PostgreSQL一分钟手动PoC；"
                "全天自动采集、保留策略和Tick均未启用。达到行数或存储门槛仅触发"
                "TimescaleDB PoC建议，不自动安装、迁移或删除数据。"
            ),
        }
    )


@app.get(
    "/api/v1/backtests/readiness",
    response_model=BacktestCenterReadinessState,
)
def backtest_center_readiness() -> BacktestCenterReadinessState:
    try:
        return BacktestCenterReadinessState.model_validate(backtest_center_service.readiness())
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="回测中心权威输入与策略契约暂不可用",
        ) from exc


@app.get(
    "/api/v1/backtests/model-research",
    response_model=ModelResearchOperationsState,
)
def model_research_operations() -> ModelResearchOperationsState:
    try:
        return ModelResearchOperationsState.model_validate(model_research_service.state())
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="模型研究控制与绩效证据暂不可用",
        ) from exc


@app.put(
    "/api/v1/backtests/model-research/control",
    response_model=ModelResearchOperationsState,
)
def model_research_control_update(
    payload: ModelResearchControlUpdate,
) -> ModelResearchOperationsState:
    try:
        result = model_research_service.update_control(payload.trigger_mode)
        return ModelResearchOperationsState.model_validate(result)
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="模型研究运行模式保存失败",
        ) from exc


@app.post(
    "/api/v1/backtests/model-research/runs",
    response_model=ModelResearchRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def model_research_run_create(request: Request) -> ModelResearchRunCreated:
    principal = current_principal(request)
    try:
        run_id = model_research_service.prepare_job(
            trigger_mode="manual",
            requested_by=principal.username,
        )
        return ModelResearchRunCreated(run_id=run_id)
    except ModelResearchError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="模型研究任务无法进入持久化队列",
        ) from exc


@app.get(
    "/api/v1/backtests/model-horizon-stability",
    response_model=ModelHorizonStabilityState | None,
)
def model_horizon_stability_latest() -> ModelHorizonStabilityState | None:
    try:
        result = model_horizon_stability_service.latest()
        return ModelHorizonStabilityState.model_validate(result) if result else None
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="多周期冻结窗口复核证据暂不可用",
        ) from exc


@app.post(
    "/api/v1/backtests/model-horizon-stability",
    response_model=ModelHorizonStabilityState,
)
def model_horizon_stability_run(request: Request) -> ModelHorizonStabilityState:
    principal = current_principal(request)
    try:
        model_horizon_stability_service.run(requested_by=principal.username)
        result = model_horizon_stability_service.latest()
        return ModelHorizonStabilityState.model_validate(result)
    except ModelHorizonStabilityError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="多周期冻结窗口复核失败",
        ) from exc


@app.get(
    "/api/v1/screener/industry-leader-observation",
    response_model=IndustryLeaderObservationState | None,
)
def industry_leader_observation_latest() -> IndustryLeaderObservationState | None:
    try:
        result = industry_leader_observation_service.latest_current()
        return IndustryLeaderObservationState.model_validate(result) if result else None
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="行业龙头观察证据暂不可用",
        ) from exc


@app.post(
    "/api/v1/screener/industry-leader-observation",
    response_model=IndustryLeaderObservationState,
)
def industry_leader_observation_run(request: Request) -> IndustryLeaderObservationState:
    principal = current_principal(request)
    try:
        result = industry_leader_observation_service.ensure_weekly_draft(
            requested_by=principal.username
        )
        return IndustryLeaderObservationState.model_validate(result)
    except IndustryLeaderObservationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="行业龙头观察池计算失败",
        ) from exc


@app.get(
    "/api/v1/screener/industry-leader-observation/draft",
    response_model=IndustryLeaderObservationState | None,
)
def industry_leader_observation_draft() -> IndustryLeaderObservationState | None:
    try:
        result = industry_leader_observation_service.latest_draft_current_week()
        return IndustryLeaderObservationState.model_validate(result) if result else None
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="行业龙头周度草稿暂不可用",
        ) from exc


@app.post(
    "/api/v1/screener/industry-leader-observation/{run_id}/activate",
    response_model=IndustryLeaderObservationState,
)
def industry_leader_observation_activate(
    run_id: UUID,
    payload: IndustryLeaderActivationRequest,
    request: Request,
) -> IndustryLeaderObservationState:
    principal = current_principal(request)
    try:
        result = industry_leader_observation_service.activate(
            run_id,
            approved_by=principal.username,
            reason=payload.reason,
        )
        return IndustryLeaderObservationState.model_validate(result)
    except IndustryLeaderObservationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="行业龙头周度草稿启用失败",
        ) from exc


@app.get(
    "/api/v1/market/intraday/state",
    response_model=IntradayMarketState,
)
def intraday_market_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> IntradayMarketState:
    try:
        raw = load_intraday_market_state(store)
        payload = build_intraday_market_payload(
            raw,
            intraday_market_scheduler.snapshot(),
        )
        return IntradayMarketState.model_validate(payload)
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="盘中市场实时参考暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/intraday/manual-verification",
    response_model=IntradayBatchVerificationState,
)
def intraday_batch_verification_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> IntradayBatchVerificationState:
    try:
        return IntradayBatchVerificationState.model_validate(
            load_intraday_batch_verification(
                store,
                intraday_market_scheduler.snapshot(),
            )
        )
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="全市场收盘快照核验状态暂不可用",
        ) from exc


@app.post(
    "/api/v1/market/intraday/manual-verification",
    response_model=IntradayBatchVerificationState,
)
def verify_intraday_market_snapshot_batch(
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> IntradayBatchVerificationState:
    actor = current_principal(request)
    scheduler = intraday_market_scheduler.snapshot()
    if scheduler.get("market_session") != "closed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="仅收盘后允许执行全市场快照核验",
        )
    try:
        payload = verify_all_intraday_security_snapshots(
            store,
            scheduler,
            verifier_user_id=actor.id,
            verifier_username=actor.username,
        )
        result = IntradayBatchVerificationState.model_validate(payload)
        request.state.audit_target_id = str(result.snapshot_run_id or "intraday-close")
        request.state.audit_data_cutoff = result.trade_date
        request.state.audit_detail = {
            "eligible_count": result.eligible_count,
            "passed_count": result.passed_count,
            "failed_count": result.failed_count,
            "newly_confirmed_count": result.newly_confirmed_count,
            "validation_version": result.validation_version,
            "verification_scope": "all_closed_tdx_snapshots",
            "promotes_authority_daily": False,
        }
        return result
    except IntradayMarketError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="全市场收盘快照核验暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/securities/{ts_code}/intraday-snapshot",
    response_model=IntradaySecuritySnapshot,
)
def intraday_security_snapshot(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> IntradaySecuritySnapshot:
    try:
        raw = load_intraday_security_quote(store, ts_code)
        payload = build_intraday_security_payload(
            raw,
            intraday_market_scheduler.snapshot(),
        )
        return IntradaySecuritySnapshot.model_validate(payload)
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="证券盘中实时参考暂不可用",
        ) from exc


@app.post(
    "/api/v1/market/quotes/targets",
    response_model=TargetQuoteBatchState,
)
def target_security_quotes(
    payload: TargetQuoteRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TargetQuoteBatchState:
    try:
        return TargetQuoteBatchState.model_validate(
            target_quote_service.snapshot(
                store,
                payload.ts_codes,
                include_trading_activity=payload.include_trading_activity,
            )
        )
    except TargetQuoteError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="目标证券实时行情暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/heatmap",
    response_model=MarketHeatmapState,
)
def market_heatmap(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> MarketHeatmapState:
    try:

        def load_rows() -> list[dict[str, Any]]:
            with open_database(store) as connection:
                apply_migrations(connection)
                return DataRepository(connection).market_heatmap_rows()

        return market_heatmap_service.snapshot(load_rows)
    except (
        DatabaseUnavailableError,
        MarketHeatmapError,
        MigrationError,
        psycopg.Error,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="市场热力图权威数据暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/cross-asset/overview",
    response_model=CrossAssetOverviewState,
)
def market_cross_asset_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: Annotated[date | None, Query()] = None,
) -> CrossAssetOverviewState:
    cutoff = as_of or date.today()
    if cutoff > date.today():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="研究截止日不能晚于当前日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            payload = load_cross_asset_overview(connection, as_of=cutoff)
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="跨资产与宏观证据暂不可用",
        ) from exc
    return CrossAssetOverviewState.model_validate(payload)


@app.get(
    "/api/v1/market/broker-recommendations",
    response_model=BrokerRecommendationBoardState,
)
def market_broker_recommendations(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: Annotated[date | None, Query()] = None,
    month: Annotated[date | None, Query()] = None,
    broker: Annotated[str | None, Query(max_length=80)] = None,
    industry: Annotated[str | None, Query(max_length=80)] = None,
    q: Annotated[str | None, Query(max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BrokerRecommendationBoardState:
    cutoff = as_of or date.today()
    if cutoff > date.today():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="研究截止日不能晚于当前日期",
        )
    if month is not None and month.replace(day=1) > cutoff.replace(day=1):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="券商金股月份不能晚于研究截止月",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            payload = load_broker_recommendation_board(
                connection,
                as_of=cutoff,
                recommendation_month=month,
                broker=broker,
                industry=industry,
                query=q,
                limit=limit,
                offset=offset,
            )
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="券商金股榜单暂不可用",
        ) from exc
    return BrokerRecommendationBoardState.model_validate(payload)


@app.get(
    "/api/v1/market/macro-calendar/cockpit",
    response_model=MacroCalendarCockpitState,
)
def market_macro_calendar_cockpit(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: Annotated[date | None, Query()] = None,
) -> MacroCalendarCockpitState:
    cutoff = as_of or date.today()
    if cutoff > date.today():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="研究截止日不能晚于当前日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            payload = load_macro_calendar_cockpit(connection, as_of=cutoff)
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="宏观经济日历暂不可用",
        ) from exc
    return MacroCalendarCockpitState.model_validate(payload)


@app.get(
    "/api/v1/market/regime",
    response_model=MarketRegimeState,
)
def market_regime(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> MarketRegimeState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            heatmap = market_heatmap_service.snapshot(repository.market_heatmap_rows)
            return market_regime_service.snapshot(
                heatmap.trade_date,
                lambda: repository.market_regime_rows(heatmap.trade_date),
            )
    except (
        DatabaseUnavailableError,
        MarketHeatmapError,
        MarketRegimeError,
        MigrationError,
        psycopg.Error,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="市场状态诊断权威数据暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/capital-flow",
    response_model=MarketCapitalFlowState,
)
def market_capital_flow(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> MarketCapitalFlowState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            result = DataRepository(connection).market_capital_flow_overview()
        return MarketCapitalFlowState.model_validate(result)
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="行业与概念资金流向证据暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/technical-breadth",
    response_model=MarketTechnicalBreadthState,
)
def market_technical_breadth(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> MarketTechnicalBreadthState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            heatmap = market_heatmap_service.snapshot(repository.market_heatmap_rows)
            return market_technical_breadth_service.snapshot(
                heatmap.trade_date,
                lambda: repository.market_kdj_rows(heatmap.trade_date),
                lambda: repository.market_bollinger_industry_rows(heatmap.trade_date),
            )
    except (
        DatabaseUnavailableError,
        MarketHeatmapError,
        MarketTechnicalBreadthError,
        MigrationError,
        psycopg.Error,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="市场技术广度权威数据暂不可用",
        ) from exc


@app.get("/api/v1/data/coverage", response_model=DataCoverageAudit)
def data_coverage(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date,
    end_date: date,
) -> DataCoverageAudit:
    if start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            coverage = DataRepository(connection).coverage_audit(
                start_date,
                end_date,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return DataCoverageAudit(
        start_date=start_date,
        end_date=end_date,
        **coverage,
    )


@app.post(
    "/api/v1/data/sync/daily-backfill",
    response_model=SyncJobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_daily_backfill(
    request: DailyBackfillRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SyncJobCreated:
    service = FoundationSyncService(store=store)
    try:
        job_id = service.prepare_backfill_job(request)
    except DataSyncError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return SyncJobCreated(job_id=job_id, status="queued")


@app.post(
    "/api/v1/data/sync/reference-backfill",
    response_model=SyncJobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_reference_backfill(
    request: ReferenceBackfillRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SyncJobCreated:
    service = FoundationSyncService(store=store)
    try:
        job_id = service.prepare_reference_backfill_job(request)
    except DataSyncError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return SyncJobCreated(job_id=job_id, status="queued")


@app.post(
    "/api/v1/data/sync/dividend-backfill",
    response_model=SyncJobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_dividend_backfill(
    request: DividendBackfillRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SyncJobCreated:
    service = FoundationSyncService(store=store)
    try:
        job_id = service.prepare_dividend_backfill_job(request)
    except DataSyncError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return SyncJobCreated(job_id=job_id, status="queued")


@app.post(
    "/api/v1/data/sync/market-evidence",
    response_model=SyncJobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_market_evidence_sync(
    request: MarketEvidenceSyncRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SyncJobCreated:
    service = FoundationSyncService(store=store)
    try:
        job_id = service.prepare_market_evidence_job(request)
    except DataSyncError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return SyncJobCreated(job_id=job_id, status="queued")


@app.get("/api/v1/data/sync/jobs", response_model=list[SyncJobState])
def sync_jobs(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[SyncJobState]:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            jobs = DataRepository(connection).list_sync_jobs(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [SyncJobState.model_validate(job) for job in jobs]


@app.get("/api/v1/data/batches", response_model=list[DataBatchState])
def data_batches(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[DataBatchState]:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            batches = DataRepository(connection).list_batches(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [DataBatchState.model_validate(batch) for batch in batches]


@app.get(
    "/api/v1/data/quality/issues",
    response_model=list[DataQualityIssueState],
)
def data_quality_issues(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    issue_status: Literal["open", "acknowledged", "resolved"] | None = "open",
    dataset: Annotated[str | None, Query(max_length=64)] = None,
    include_out_of_scope: bool = False,
) -> list[DataQualityIssueState]:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            issues = DataRepository(connection).list_quality_issues(
                limit,
                issue_status,
                dataset,
                include_out_of_scope,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [DataQualityIssueState.model_validate(issue) for issue in issues]


@app.get(
    "/api/v1/data/quality/summary",
    response_model=list[DataQualityIssueSummaryItem],
)
def data_quality_summary(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    issue_status: Literal["open", "acknowledged", "resolved"] | None = "open",
) -> list[DataQualityIssueSummaryItem]:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            summary = DataRepository(connection).quality_issue_summary(issue_status)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [DataQualityIssueSummaryItem.model_validate(item) for item in summary]


@app.get("/api/v1/market/securities", response_model=SecurityListResponse)
def market_securities(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    keyword: Annotated[str | None, Query(max_length=64)] = None,
    exchange: Literal["SSE", "SZSE", "BSE"] | None = None,
    list_status: Annotated[str | None, Query(max_length=4)] = "L",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SecurityListResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            total, securities = DataRepository(connection).list_securities(
                keyword=keyword,
                exchange=exchange,
                list_status=list_status,
                limit=limit,
                offset=offset,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return SecurityListResponse.model_validate(
        {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": securities,
        }
    )


@app.get(
    "/api/v1/market/securities/{ts_code}/daily",
    response_model=DailySeriesResponse,
)
def market_daily_series(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> DailySeriesResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).daily_series(
                ts_code,
                start_date,
                end_date,
                limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return DailySeriesResponse.model_validate({"ts_code": ts_code, "items": items})


@app.get(
    "/api/v1/market/securities/{ts_code}/research-profile",
    response_model=SecurityResearchProfile,
)
def market_security_research_profile(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SecurityResearchProfile:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            profile = DataRepository(connection).security_research_profile(ts_code)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="证券主数据不存在",
        )
    return SecurityResearchProfile.model_validate(profile)


@app.get(
    "/api/v1/market/securities/{ts_code}/financials",
    response_model=SecurityFinancialState,
)
def market_security_financials(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 12,
) -> SecurityFinancialState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            profile = repository.security_research_profile(ts_code)
            if profile is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="证券主数据不存在",
                )
            latest_date = profile.get("trade_date")
            if latest_date is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="证券尚无有效研究截止日",
                )
            cutoff = min(as_of, latest_date) if as_of else latest_date
            evidence = repository.security_financial_evidence(
                ts_code,
                cutoff,
                limit,
            )
            shareholder_structure = load_security_shareholder_structure(
                connection,
                ts_code=ts_code,
                as_of=cutoff,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    reports = evidence["reports"]
    core_fields = ("revenue", "net_profit_parent", "operating_cash_flow")
    has_partial = any(
        report.get("quality_status") == "partial"
        or any(report.get(field) is None for field in core_fields)
        for report in reports
    )
    state = "unavailable" if not reports else "partial" if has_partial else "ready"
    industry = str(profile.get("industry") or "")
    financial_industry = any(name in industry for name in ("银行", "证券", "保险", "多元金融"))
    balance_sheet_ready = any(report.get("total_assets") is not None for report in reports)
    return SecurityFinancialState.model_validate(
        {
            "ts_code": ts_code,
            "as_of": cutoff,
            "status": state,
            "industry_profile": "financial" if financial_industry else "general",
            "reports": reports,
            "valuation": evidence["valuation"],
            "shareholder_structure": shareholder_structure,
            "unavailable_capabilities": [
                *([] if balance_sheet_ready else ["资产负债表核心科目"]),
                "严格单季度与TTM推导",
                "ROIC与自由现金流",
                *(["净息差、不良率、拨备覆盖率与核心一级资本充足率"] if financial_industry else []),
            ],
            "evidence_boundary": (
                "只返回研究截止日以前已经公开的最新报表版本；"
                "中报和季报金额为年内累计口径，不解释为单季度值。"
                "财务缺失不以零值、当前报表或模拟数据填充。"
            ),
        }
    )


@app.get(
    "/api/v1/factors/research/shareholders",
    response_model=ShareholderFactorReadinessState,
)
def shareholder_factor_readiness(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ShareholderFactorReadinessState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            payload = load_shareholder_factor_readiness(connection)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ShareholderFactorReadinessState.model_validate(payload)


@app.get(
    "/api/v1/market/securities/{ts_code}/research-radar",
    response_model=SecurityResearchRadarState,
)
def market_security_research_radar(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> SecurityResearchRadarState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            profile = DataRepository(connection).security_research_profile(ts_code)
            if profile is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="证券主数据不存在",
                )
            latest_date = profile.get("trade_date")
            if latest_date is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="证券尚无有效研究截止日",
                )
            cutoff = min(as_of, latest_date) if as_of else latest_date
            payload = load_security_research_radar(
                connection,
                ts_code=ts_code,
                cutoff=cutoff,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return SecurityResearchRadarState.model_validate(payload)


@app.get(
    "/api/v1/market/securities/{ts_code}/research-context",
    response_model=SecurityResearchContext,
)
def market_security_research_context(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> SecurityResearchContext:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            profile = repository.security_research_profile(ts_code)
            if profile is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="证券主数据不存在",
                )
            point_in_time = profile.get("trade_date") or date.today()
            linkage = repository.security_industry_linkage(ts_code)
            percentile_rows = repository.security_factor_percentiles(ts_code)
            rating_evidence = repository.security_quant_rating_evidence(
                ts_code,
                profile.get("factor_trade_date"),
            )
            dividend_rows = repository.dividend_events(ts_code, point_in_time, 12)
            market_evidence = repository.security_market_evidence(
                ts_code,
                point_in_time,
                30,
            )
            stock_rows = repository.daily_series(ts_code, None, point_in_time, 90)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    try:
        correlation_items = index_correlations(
            stock_rows,
            market_index_service.snapshot(),
        )
        correlation_status: Literal["available", "unavailable"] = "available"
        correlation_message = "个股与通达信指数日收益按共同交易日计算Pearson相关系数。"
    except DataSourceError:
        correlation_items = []
        correlation_status = "unavailable"
        correlation_message = "通达信指数序列当前不可用；系统未使用替代或缓存数值。"

    percentiles = enrich_factor_percentiles(percentile_rows)
    pending_capabilities = [
        {
            "code": "index_contribution",
            "reason": "成分权重已可归档；贡献度仍需与同日指数收益和自由流通调整口径联合验收。",
        },
        {
            "code": "etf_membership",
            "reason": "尚未建立ETF与指数的时点化映射契约。",
        },
        {
            "code": "order_book_snapshot",
            "reason": "当前接收器尚未归档收盘买卖五档与委托量快照。",
        },
        {
            "code": "industry_chain",
            "reason": "产业链关系需要版本化知识图谱，当前行业字段不能替代。",
        },
        {
            "code": "research_rating",
            "reason": "研报评级需要授权数据源和可追溯的评级变更口径。",
        },
        {
            "code": "announcements",
            "reason": "交易所公告正文、分类和版本指纹尚未完成持久化。",
        },
    ]
    if not market_evidence["moneyflow"]:
        pending_capabilities.append(
            {"code": "capital_flow", "reason": "Tushare资金分档尚无通过质量门禁的数据。"}
        )
    if not market_evidence["margin"]:
        pending_capabilities.append(
            {"code": "margin_trading", "reason": "两融明细尚无通过质量与历史时点门禁的数据。"}
        )
    if not market_evidence["dragon_tiger"]:
        pending_capabilities.append(
            {"code": "dragon_tiger", "reason": "龙虎榜及席位数据尚无通过质量门禁的数据。"}
        )
    if not market_evidence["disclosures"]:
        pending_capabilities.append(
            {"code": "disclosure_calendar", "reason": "披露计划尚无公告日在先的有效记录。"}
        )
    if not market_evidence["share_float"]:
        pending_capabilities.append(
            {"code": "share_float", "reason": "限售解禁尚无公告日在先的有效记录。"}
        )
    return SecurityResearchContext.model_validate(
        {
            "ts_code": ts_code,
            "as_of": point_in_time,
            "factor_trade_date": (percentile_rows[0]["trade_date"] if percentile_rows else None),
            "industry_linkage": linkage,
            "factor_percentiles": percentiles,
            "quant_research_rating": build_quant_research_rating(
                profile,
                percentiles,
                rating_evidence,
            ),
            "index_correlations": correlation_items,
            "index_correlation_status": correlation_status,
            "index_correlation_message": correlation_message,
            "verified_events": verified_dividend_events(dividend_rows),
            **market_evidence,
            "capabilities": pending_capabilities,
            "evidence_boundary": (
                "同业联动使用当前行业分类与同日收盘横截面；因子分位仅描述历史位置；"
                "指数相关性不等于指数贡献度、因果关系或交易信号。"
            ),
        }
    )


@app.get(
    "/api/v1/market/securities/{ts_code}/technical-position",
    response_model=SecurityTechnicalPositionState,
)
def market_security_technical_position(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    end_date: date | None = None,
) -> SecurityTechnicalPositionState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            profile = repository.security_research_profile(ts_code)
            if profile is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="证券主数据不存在",
                )
            latest_date = profile.get("trade_date")
            if latest_date is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="证券尚无有效研究档案截止日",
                )
            cutoff = min(end_date, latest_date) if end_date else latest_date
            rows = repository.security_bollinger_rows(ts_code, cutoff)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return build_security_technical_position(ts_code, cutoff, rows)


@app.get(
    "/api/v1/market/securities/{ts_code}/chip-distribution",
    response_model=SecurityChipDistributionState,
)
def market_security_chip_distribution(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    end_date: date | None = None,
) -> SecurityChipDistributionState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            profile = DataRepository(connection).security_research_profile(ts_code)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="证券主数据不存在",
        )
    authority_date = profile.get("trade_date")
    if authority_date is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="证券尚无有效研究档案截止日",
        )
    cutoff = min(end_date, authority_date) if end_date else authority_date
    try:
        history = fetch_security_chip_history(store, ts_code, cutoff, 1)
    except SecurityChipError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if history.snapshots:
        return history.snapshots[-1]
    return unavailable_chip_state(ts_code, cutoff, "供应商尚无该截止日筹码模型数据")


@app.get(
    "/api/v1/market/securities/{ts_code}/chip-history",
    response_model=SecurityChipHistoryState,
)
def market_security_chip_history(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    end_date: date | None = None,
    window: Annotated[int, Query(ge=1, le=20)] = 20,
) -> SecurityChipHistoryState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            profile = DataRepository(connection).security_research_profile(ts_code)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="证券主数据不存在")
    authority_date = profile.get("trade_date")
    if authority_date is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="证券尚无有效研究档案截止日",
        )
    cutoff = min(end_date, authority_date) if end_date else authority_date
    try:
        return fetch_security_chip_history(store, ts_code, cutoff, window)
    except SecurityChipError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc


@app.get(
    "/api/v1/market/factor-style",
    response_model=MarketFactorStyleState,
)
def market_factor_style(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> MarketFactorStyleState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            trade_date, rows = DataRepository(connection).market_factor_style()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return MarketFactorStyleState.model_validate(
        {
            "trade_date": trade_date,
            "status": "available" if rows else "unavailable",
            "items": enrich_market_style(rows),
            "boundary": (
                "每项比较当日因子暴露最高与最低五分位组合的等权涨跌幅；"
                "用于识别当日风格，不代表因子未来收益或调仓信号。"
            ),
        }
    )


@app.get(
    "/api/v1/market/dragon-tiger",
    response_model=MarketDragonTigerState,
)
def market_dragon_tiger(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    window: Annotated[int, Query()] = 1,
    as_of: date | None = None,
    industry: str | None = None,
    ts_code: str | None = None,
) -> MarketDragonTigerState:
    if window not in (1, 5, 20):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="龙虎榜窗口仅支持1、5或20个交易日",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            return load_market_dragon_tiger(
                connection,
                window=window,
                as_of=as_of,
                industry=industry,
                ts_code=ts_code,
            )
    except MarketDragonTigerError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="龙虎榜雷达暂不可用",
        ) from exc


@app.get(
    "/api/v1/market/securities/{ts_code}/adjustment-factors",
    response_model=AdjustmentFactorSeriesResponse,
)
def market_adjustment_factors(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
) -> AdjustmentFactorSeriesResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).adjustment_factor_series(
                ts_code,
                start_date,
                end_date,
                limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return AdjustmentFactorSeriesResponse.model_validate({"ts_code": ts_code, "items": items})


@app.get(
    "/api/v1/market/securities/{ts_code}/dividends",
    response_model=DividendEventSeriesResponse,
)
def market_dividend_events(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
) -> DividendEventSeriesResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).dividend_events(
                ts_code,
                point_in_time,
                limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return DividendEventSeriesResponse.model_validate(
        {"ts_code": ts_code, "as_of": point_in_time, "items": items}
    )


@app.get(
    "/api/v1/market/securities/{ts_code}/trading-halts",
    response_model=TradingHaltSeriesResponse,
)
def market_trading_halts(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
) -> TradingHaltSeriesResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).trading_halt_events(
                ts_code,
                point_in_time,
                limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TradingHaltSeriesResponse.model_validate(
        {"ts_code": ts_code, "as_of": point_in_time, "items": items}
    )


@app.post(
    "/api/v1/factors/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_factors(
    request: FactorCalculationRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = FactorCalculationService(store=store)
    try:
        run_id = service.prepare(request.start_date, request.end_date)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(
        service.run,
        run_id,
        request.start_date,
        request.end_date,
    )
    return FactorRunCreated(run_id=run_id, status="running")


@app.get("/api/v1/factors/runs/{run_id}", response_model=FactorRunState)
def factor_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_factor_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="因子计算任务不存在",
        )
    return FactorRunState.model_validate(run)


@app.get(
    "/api/v1/factors/definitions",
    response_model=list[FactorDefinitionItem],
)
def factor_definitions(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> list[FactorDefinitionItem]:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            definitions = DataRepository(connection).list_factor_definitions()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [FactorDefinitionItem.model_validate(item) for item in definitions]


@app.get(
    "/api/v1/screener/configuration",
    response_model=ScreenerConfigurationState,
)
def screener_configuration(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ScreenerConfigurationState:
    try:
        configuration = ScreenerService(store=store).configuration()
    except ScreenerError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ScreenerConfigurationState.model_validate(configuration)


@app.post(
    "/api/v1/screener/evaluate",
    response_model=ScreenerEvaluationState,
)
def evaluate_screener(
    request: ScreenerEvaluationRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ScreenerEvaluationState:
    try:
        result = ScreenerService(store=store).evaluate(request)
    except ScreenerError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ScreenerEvaluationState.model_validate(result)


@app.get(
    "/api/v1/screener/evaluations/{run_id}/financial-quality",
    response_model=ScreenerFinancialQualityState,
)
def screener_financial_quality(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ScreenerFinancialQualityState:
    try:
        result = ScreenerService(store=store).financial_quality(run_id)
    except ScreenerError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ScreenerFinancialQualityState.model_validate(result)


@app.get("/api/v1/factors/overview", response_model=FactorOverviewState)
def factor_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).factor_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return FactorOverviewState(**overview)


@app.get(
    "/api/v1/factors/securities/{ts_code}",
    response_model=FactorSnapshotSeriesResponse,
)
def factor_snapshot_series(
    ts_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date | None = None,
    end_date: date | None = None,
    qfq_anchor_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 500,
) -> FactorSnapshotSeriesResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    anchor_date = qfq_anchor_date or end_date or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).factor_snapshot_series(
                ts_code,
                start_date,
                end_date,
                anchor_date,
                limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return FactorSnapshotSeriesResponse.model_validate(
        {"ts_code": ts_code, "qfq_anchor_date": anchor_date, "items": items}
    )


@app.post(
    "/api/v1/factors/research/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_factor_research(
    request: FactorResearchRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = FactorResearchService(store=store)
    try:
        run_id = service.prepare(request.start_date, request.end_date)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(
        service.run,
        run_id,
        request.start_date,
        request.end_date,
    )
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/factors/research/runs/{run_id}",
    response_model=FactorResearchRunState,
)
def factor_research_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorResearchRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_factor_research_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="因子研究计算任务不存在",
        )
    return FactorResearchRunState.model_validate(run)


@app.get(
    "/api/v1/factors/research/overview",
    response_model=FactorResearchOverviewState,
)
def factor_research_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorResearchOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).factor_research_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return FactorResearchOverviewState(**overview)


@app.get(
    "/api/v1/factors/research/fundamentals",
    response_model=FundamentalFactorResearchState,
)
def fundamental_factor_research_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FundamentalFactorResearchState:
    try:
        state = FundamentalFactorResearchService(store=store).latest()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return FundamentalFactorResearchState.model_validate(state)


@app.get(
    "/api/v1/factors/research/evaluations",
    response_model=list[FactorEvaluationSummaryItem],
)
def factor_evaluation_summary(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> list[FactorEvaluationSummaryItem]:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).factor_evaluation_summary(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [FactorEvaluationSummaryItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/factors/research/evaluations/{factor_code}",
    response_model=FactorEvaluationSeriesResponse,
)
def factor_evaluation_series(
    factor_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    horizon_days: Annotated[int, Query()] = 20,
    as_of: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 5000,
) -> FactorEvaluationSeriesResponse:
    if horizon_days not in {5, 10, 20}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="预测周期只支持5、10或20个交易日",
        )
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).factor_evaluation_series(
                factor_code,
                horizon_days,
                point_in_time,
                start_date,
                end_date,
                limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return FactorEvaluationSeriesResponse(
        factor_code=factor_code,
        horizon_days=cast(Literal[5, 10, 20], horizon_days),
        as_of=point_in_time,
        items=[FactorEvaluationSeriesItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/factors/research/diagnostics/{factor_code}",
    response_model=FactorDiagnosticsState,
)
def factor_diagnostics(
    factor_code: str,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    horizon_days: Annotated[int, Query()] = 20,
    as_of: date | None = None,
) -> FactorDiagnosticsState:
    if horizon_days not in {5, 10, 20}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="预测周期只支持5、10或20个交易日",
        )
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            definition = next(
                (
                    item
                    for item in repository.list_factor_definitions()
                    if item["factor_code"] == factor_code
                ),
                None,
            )
            if definition is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="因子定义不存在",
                )
            candidate_evidence = repository.factor_candidate_diagnostics(
                factor_code,
                point_in_time,
            )
            if candidate_evidence is not None:
                if horizon_days != 20:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="PIT候选当前仅完成20日月末横截面研究",
                    )
                return FactorDiagnosticsState.model_validate(
                    build_candidate_factor_diagnostics(
                        factor_code=factor_code,
                        factor_name=definition["factor_name"],
                        prior_direction=definition["direction"],
                        as_of=point_in_time,
                        evidence=candidate_evidence,
                    )
                )
            items = repository.factor_evaluation_series(
                factor_code,
                horizon_days,
                point_in_time,
                None,
                None,
                5000,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return FactorDiagnosticsState.model_validate(
        build_factor_diagnostics(
            factor_code=factor_code,
            factor_name=definition["factor_name"],
            prior_direction=definition["direction"],
            horizon_days=horizon_days,
            as_of=point_in_time,
            rows=items,
        )
    )


def _linear_model_config(request: LinearModelRequest) -> LinearModelConfig:
    return LinearModelConfig(
        train_start=request.train_start,
        train_end=request.train_end,
        train_half_a_end=request.train_half_a_end,
        validation_start=request.validation_start,
        validation_end=request.validation_end,
        test_start=request.test_start,
        test_end=request.test_end,
        minimum_signal_amount_cny=request.minimum_signal_amount_cny,
        top_n=request.top_n,
        rebalance_interval_days=request.rebalance_interval_days,
        round_trip_cost_bps=request.round_trip_cost_bps,
    )


@app.post(
    "/api/v1/models/linear/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_linear_model(
    request: LinearModelRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = LinearFactorModelService(store=store)
    config = _linear_model_config(request)
    try:
        run_id = service.prepare(config)
    except (
        DatabaseUnavailableError,
        MigrationError,
        LinearModelError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/linear/runs/{run_id}",
    response_model=LinearModelRunState,
)
def linear_model_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> LinearModelRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_linear_model_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="线性因子模型运行不存在",
        )
    return LinearModelRunState.model_validate(run)


@app.get(
    "/api/v1/models/linear/overview",
    response_model=LinearModelOverviewState,
)
def linear_model_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> LinearModelOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).linear_model_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return LinearModelOverviewState(**overview)


@app.get(
    "/api/v1/models/linear/weights",
    response_model=list[LinearModelWeightItem],
)
def linear_model_weights(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> list[LinearModelWeightItem]:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).linear_model_weights()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [LinearModelWeightItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/models/linear/metrics",
    response_model=list[LinearModelPeriodMetricItem],
)
def linear_model_metrics(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> list[LinearModelPeriodMetricItem]:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).linear_model_period_metrics(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [LinearModelPeriodMetricItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/models/linear/portfolio",
    response_model=list[LinearModelPortfolioMetricItem],
)
def linear_model_portfolio(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> list[LinearModelPortfolioMetricItem]:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).linear_model_portfolio_metrics(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [LinearModelPortfolioMetricItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/models/linear/rebalances",
    response_model=LinearModelRebalanceResponse,
)
def linear_model_rebalances(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 120,
) -> LinearModelRebalanceResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).linear_model_rebalances(point_in_time, limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return LinearModelRebalanceResponse(
        as_of=point_in_time,
        items=[LinearModelRebalanceItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/linear/rebalances/{signal_trade_date}/constituents",
    response_model=LinearModelConstituentResponse,
)
def linear_model_rebalance_constituents(
    signal_trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> LinearModelConstituentResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).linear_model_rebalance_constituents(
                signal_trade_date, point_in_time
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return LinearModelConstituentResponse(
        signal_trade_date=signal_trade_date,
        as_of=point_in_time,
        items=[LinearModelConstituentItem.model_validate(item) for item in items],
    )


def _turnover_control_config(
    request: TurnoverControlRequest,
) -> TurnoverControlConfig:
    return TurnoverControlConfig(
        evaluation_start=request.evaluation_start,
        evaluation_end=request.evaluation_end,
        target_size=request.target_size,
        retention_rank=request.retention_rank,
        rebalance_interval_days=request.rebalance_interval_days,
        holding_horizon_days=request.holding_horizon_days,
        minimum_signal_amount_cny=request.minimum_signal_amount_cny,
        round_trip_cost_bps=request.round_trip_cost_bps,
    )


@app.post(
    "/api/v1/models/turnover-control/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_turnover_control(
    request: TurnoverControlRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = TurnoverControlService(store=store)
    config = _turnover_control_config(request)
    try:
        run_id = service.prepare(config)
    except (
        DatabaseUnavailableError,
        MigrationError,
        TurnoverControlError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/turnover-control/runs/{run_id}",
    response_model=TurnoverControlRunState,
)
def turnover_control_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TurnoverControlRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_turnover_control_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="换手约束模型运行不存在",
        )
    return TurnoverControlRunState.model_validate(run)


@app.get(
    "/api/v1/models/turnover-control/overview",
    response_model=TurnoverControlOverviewState,
)
def turnover_control_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TurnoverControlOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).turnover_control_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TurnoverControlOverviewState(**overview)


@app.get(
    "/api/v1/models/turnover-control/metrics",
    response_model=list[TurnoverControlMetricItem],
)
def turnover_control_metrics(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> list[TurnoverControlMetricItem]:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).turnover_control_metrics(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [TurnoverControlMetricItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/models/turnover-control/rebalances",
    response_model=TurnoverControlRebalanceResponse,
)
def turnover_control_rebalances(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 120,
) -> TurnoverControlRebalanceResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).turnover_control_rebalances(point_in_time, limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TurnoverControlRebalanceResponse(
        as_of=point_in_time,
        items=[TurnoverControlRebalanceItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/turnover-control/rebalances/{signal_trade_date}/constituents",
    response_model=TurnoverControlConstituentResponse,
)
def turnover_control_constituents(
    signal_trade_date: date,
    variant: Literal["control_top100", "buffered_top100_r150"],
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> TurnoverControlConstituentResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).turnover_control_constituents(
                signal_trade_date, variant, point_in_time
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TurnoverControlConstituentResponse(
        signal_trade_date=signal_trade_date,
        variant=variant,
        as_of=point_in_time,
        items=[TurnoverControlConstituentItem.model_validate(item) for item in items],
    )


def _score_stability_config(
    request: ScoreStabilityRequest,
) -> ScoreStabilityConfig:
    return ScoreStabilityConfig(
        evaluation_start=request.evaluation_start,
        evaluation_end=request.evaluation_end,
        smoothing_window_days=request.smoothing_window_days,
        target_size=request.target_size,
        max_replacements=request.max_replacements,
        rebalance_interval_days=request.rebalance_interval_days,
        holding_horizon_days=request.holding_horizon_days,
        minimum_signal_amount_cny=request.minimum_signal_amount_cny,
        round_trip_cost_bps=request.round_trip_cost_bps,
    )


@app.post(
    "/api/v1/models/score-stability/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_score_stability(
    request: ScoreStabilityRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = ScoreStabilityService(store=store)
    config = _score_stability_config(request)
    try:
        run_id = service.prepare(config)
    except (
        DatabaseUnavailableError,
        MigrationError,
        ScoreStabilityError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/score-stability/runs/{run_id}",
    response_model=ScoreStabilityRunState,
)
def score_stability_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ScoreStabilityRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_score_stability_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="分数稳定性模型运行不存在",
        )
    return ScoreStabilityRunState.model_validate(run)


@app.get(
    "/api/v1/models/score-stability/overview",
    response_model=ScoreStabilityOverviewState,
)
def score_stability_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ScoreStabilityOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).score_stability_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ScoreStabilityOverviewState(**overview)


@app.get(
    "/api/v1/models/score-stability/metrics",
    response_model=list[ScoreStabilityMetricItem],
)
def score_stability_metrics(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> list[ScoreStabilityMetricItem]:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).score_stability_metrics(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [ScoreStabilityMetricItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/models/score-stability/rebalances",
    response_model=ScoreStabilityRebalanceResponse,
)
def score_stability_rebalances(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 120,
) -> ScoreStabilityRebalanceResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).score_stability_rebalances(point_in_time, limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ScoreStabilityRebalanceResponse(
        as_of=point_in_time,
        items=[ScoreStabilityRebalanceItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/score-stability/rebalances/{signal_trade_date}/constituents",
    response_model=ScoreStabilityConstituentResponse,
)
def score_stability_constituents(
    signal_trade_date: date,
    variant: Literal[
        "raw_top100",
        "smoothed_top100",
        "smoothed_turnover_cap20",
    ],
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> ScoreStabilityConstituentResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).score_stability_constituents(
                signal_trade_date, variant, point_in_time
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ScoreStabilityConstituentResponse(
        signal_trade_date=signal_trade_date,
        variant=variant,
        as_of=point_in_time,
        items=[ScoreStabilityConstituentItem.model_validate(item) for item in items],
    )


def _executable_portfolio_config(
    request: ExecutablePortfolioRequest,
) -> ExecutablePortfolioConfig:
    return ExecutablePortfolioConfig(
        evaluation_start=request.evaluation_start,
        evaluation_end=request.evaluation_end,
        smoothing_window_days=request.smoothing_window_days,
        target_size=request.target_size,
        max_active_replacements=request.max_active_replacements,
        rebalance_interval_days=request.rebalance_interval_days,
        holding_horizon_days=request.holding_horizon_days,
        minimum_signal_amount_cny=request.minimum_signal_amount_cny,
        round_trip_cost_bps=request.round_trip_cost_bps,
    )


@app.post(
    "/api/v1/models/executable-portfolio/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_executable_portfolio(
    request: ExecutablePortfolioRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = ExecutablePortfolioService(store=store)
    config = _executable_portfolio_config(request)
    try:
        run_id = service.prepare(config)
    except (
        DatabaseUnavailableError,
        ExecutablePortfolioError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/executable-portfolio/runs/{run_id}",
    response_model=ExecutablePortfolioRunState,
)
def executable_portfolio_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ExecutablePortfolioRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_executable_portfolio_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="可执行组合运行不存在",
        )
    return ExecutablePortfolioRunState.model_validate(run)


@app.get(
    "/api/v1/models/executable-portfolio/overview",
    response_model=ExecutablePortfolioOverviewState,
)
def executable_portfolio_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ExecutablePortfolioOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).executable_portfolio_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ExecutablePortfolioOverviewState(**overview)


@app.get(
    "/api/v1/models/executable-portfolio/metrics",
    response_model=list[ExecutablePortfolioMetricItem],
)
def executable_portfolio_metrics(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> list[ExecutablePortfolioMetricItem]:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).executable_portfolio_metrics(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return [ExecutablePortfolioMetricItem.model_validate(item) for item in items]


@app.get(
    "/api/v1/models/executable-portfolio/rebalances",
    response_model=ExecutablePortfolioRebalanceResponse,
)
def executable_portfolio_rebalances(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> ExecutablePortfolioRebalanceResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).executable_portfolio_rebalances(point_in_time, limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ExecutablePortfolioRebalanceResponse(
        as_of=point_in_time,
        items=[ExecutablePortfolioRebalanceItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/executable-portfolio/rebalances/{signal_trade_date}/constituents",
    response_model=ExecutablePortfolioConstituentResponse,
)
def executable_portfolio_constituents(
    signal_trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> ExecutablePortfolioConstituentResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).executable_portfolio_constituents(
                signal_trade_date, point_in_time
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ExecutablePortfolioConstituentResponse(
        signal_trade_date=signal_trade_date,
        as_of=point_in_time,
        items=[ExecutablePortfolioConstituentItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/executable-portfolio/rebalances/{signal_trade_date}/orders",
    response_model=ExecutablePortfolioOrderResponse,
)
def executable_portfolio_orders(
    signal_trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> ExecutablePortfolioOrderResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).executable_portfolio_orders(
                signal_trade_date, point_in_time
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ExecutablePortfolioOrderResponse(
        signal_trade_date=signal_trade_date,
        as_of=point_in_time,
        items=[ExecutablePortfolioOrderItem.model_validate(item) for item in items],
    )


@app.post(
    "/api/v1/models/terminal-positions/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_terminal_positions(
    request: TerminalPositionRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = TerminalPositionService(store=store)
    config = TerminalPositionConfig(
        require_complete_snapshots=request.require_complete_snapshots,
        zero_recovery_return=request.zero_recovery_return,
    )
    try:
        run_id = service.prepare(config)
    except (
        DatabaseUnavailableError,
        MigrationError,
        TerminalPositionError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/terminal-positions/runs/{run_id}",
    response_model=TerminalPositionRunState,
)
def terminal_position_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TerminalPositionRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_terminal_position_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="终端持仓处置运行不存在",
        )
    return TerminalPositionRunState.model_validate(run)


@app.get(
    "/api/v1/models/terminal-positions/overview",
    response_model=TerminalPositionOverviewState,
)
def terminal_position_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TerminalPositionOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).terminal_position_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TerminalPositionOverviewState(**overview)


@app.get(
    "/api/v1/models/terminal-positions/episodes",
    response_model=TerminalPositionEpisodeResponse,
)
def terminal_position_episodes(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> TerminalPositionEpisodeResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).terminal_position_episodes(point_in_time)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TerminalPositionEpisodeResponse(
        as_of=point_in_time,
        items=[TerminalPositionEpisodeItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/terminal-positions/episodes/{ts_code}/{acquired_trade_date}/retries",
    response_model=TerminalPositionRetryResponse,
)
def terminal_position_retries(
    ts_code: str,
    acquired_trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
) -> TerminalPositionRetryResponse:
    point_in_time = as_of or date.today()
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).terminal_position_retries(
                ts_code=ts_code,
                acquired_trade_date=acquired_trade_date,
                as_of=point_in_time,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TerminalPositionRetryResponse(
        ts_code=ts_code,
        acquired_trade_date=acquired_trade_date,
        as_of=point_in_time,
        items=[TerminalPositionRetryItem.model_validate(item) for item in items],
    )


@app.post(
    "/api/v1/models/portfolio-nav/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_portfolio_nav(
    request: PortfolioNavRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = PortfolioNavService(store=store)
    config = PortfolioNavConfig(
        initial_unit_nav=request.initial_unit_nav,
        side_cost_bps=request.side_cost_bps,
    )
    try:
        run_id = service.prepare(config)
    except (
        DatabaseUnavailableError,
        MigrationError,
        PortfolioNavError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/portfolio-nav/runs/{run_id}",
    response_model=PortfolioNavRunState,
)
def portfolio_nav_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> PortfolioNavRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_portfolio_nav_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="逐日组合净值运行不存在",
        )
    return PortfolioNavRunState.model_validate(run)


@app.get(
    "/api/v1/models/portfolio-nav/overview",
    response_model=PortfolioNavOverviewState,
)
def portfolio_nav_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> PortfolioNavOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).portfolio_nav_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return PortfolioNavOverviewState(**overview)


@app.get(
    "/api/v1/models/portfolio-nav/daily",
    response_model=PortfolioNavDailyResponse,
)
def portfolio_nav_daily(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(default=2000, ge=1, le=2000),
) -> PortfolioNavDailyResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).portfolio_nav_daily(
                start_date=start_date,
                end_date=end_date,
                limit=limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return PortfolioNavDailyResponse(
        items=[PortfolioNavDailyItem.model_validate(item) for item in items]
    )


@app.get(
    "/api/v1/models/portfolio-nav/daily/{trade_date}/positions",
    response_model=PortfolioNavPositionResponse,
)
def portfolio_nav_positions(
    trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> PortfolioNavPositionResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).portfolio_nav_positions(trade_date)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return PortfolioNavPositionResponse(
        trade_date=trade_date,
        items=[PortfolioNavPositionItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/portfolio-nav/daily/{trade_date}/trades",
    response_model=PortfolioNavTradeResponse,
)
def portfolio_nav_trades(
    trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> PortfolioNavTradeResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).portfolio_nav_trades(trade_date)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return PortfolioNavTradeResponse(
        trade_date=trade_date,
        items=[PortfolioNavTradeItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/portfolio-nav/corporate-actions",
    response_model=PortfolioNavCorporateActionResponse,
)
def portfolio_nav_corporate_actions(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: int = Query(default=200, ge=1, le=1000),
) -> PortfolioNavCorporateActionResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).portfolio_nav_corporate_actions(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return PortfolioNavCorporateActionResponse(
        items=[PortfolioNavCorporateActionItem.model_validate(item) for item in items]
    )


@app.post(
    "/api/v1/models/broker-execution/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_broker_execution(
    request: BrokerExecutionRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = BrokerExecutionService(store=store)
    config = BrokerExecutionConfig(
        initial_capital_cny=request.initial_capital_cny,
        board_lot_size=request.board_lot_size,
        commission_rate=request.commission_rate,
        minimum_commission_cny=request.minimum_commission_cny,
        slippage_bps=request.slippage_bps,
        max_participation_rate=request.max_participation_rate,
    )
    try:
        run_id = service.prepare(config)
    except (
        BrokerExecutionError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/broker-execution/runs/{run_id}",
    response_model=BrokerExecutionRunState,
)
def broker_execution_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> BrokerExecutionRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_broker_execution_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="V1.6账户执行模拟运行不存在",
        )
    return BrokerExecutionRunState.model_validate(run)


@app.get(
    "/api/v1/models/broker-execution/overview",
    response_model=BrokerExecutionOverviewState,
)
def broker_execution_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> BrokerExecutionOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).broker_execution_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return BrokerExecutionOverviewState(**overview)


@app.get(
    "/api/v1/models/broker-execution/daily",
    response_model=BrokerExecutionDailyResponse,
)
def broker_execution_daily(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(default=2000, ge=1, le=2000),
) -> BrokerExecutionDailyResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).broker_execution_daily(
                start_date=start_date,
                end_date=end_date,
                limit=limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return BrokerExecutionDailyResponse(
        items=[BrokerExecutionDailyItem.model_validate(item) for item in items]
    )


@app.get(
    "/api/v1/models/broker-execution/daily/{trade_date}/positions",
    response_model=BrokerExecutionPositionResponse,
)
def broker_execution_positions(
    trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> BrokerExecutionPositionResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).broker_execution_positions(trade_date)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return BrokerExecutionPositionResponse(
        trade_date=trade_date,
        items=[BrokerExecutionPositionItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/broker-execution/daily/{trade_date}/orders",
    response_model=BrokerExecutionOrderResponse,
)
def broker_execution_orders(
    trade_date: date,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> BrokerExecutionOrderResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).broker_execution_orders(trade_date)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return BrokerExecutionOrderResponse(
        trade_date=trade_date,
        items=[BrokerExecutionOrderItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/models/broker-execution/corporate-actions",
    response_model=BrokerExecutionCorporateActionResponse,
)
def broker_execution_corporate_actions(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: int = Query(default=200, ge=1, le=1000),
) -> BrokerExecutionCorporateActionResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).broker_execution_corporate_actions(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return BrokerExecutionCorporateActionResponse(
        items=[BrokerExecutionCorporateActionItem.model_validate(item) for item in items]
    )


@app.post(
    "/api/v1/trading/manual-account/initialize",
    response_model=ManualAccountOverviewState,
)
def initialize_manual_trading_account(
    _: ManualAccountInitializeRequest,
    actor: Annotated[AuthPrincipal, Depends(require_admin)],
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualAccountOverviewState:
    try:
        result = ManualTradingService(store=store).initialize(actor.username)
    except (
        ManualTradingError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ManualAccountOverviewState.model_validate(result)


@app.get(
    "/api/v1/trading/manual-account/overview",
    response_model=ManualAccountOverviewState,
)
def manual_trading_account_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualAccountOverviewState:
    try:
        result = ManualTradingService(store=store).overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ManualAccountOverviewState.model_validate(result)


@app.post(
    "/api/v1/trading/manual-account/daily-cash-confirmation",
    response_model=ManualDailyCashConfirmationState,
)
def confirm_manual_account_daily_cash(
    payload: ManualDailyCashConfirmationRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualDailyCashConfirmationState:
    principal = current_principal(request)
    try:
        result = ManualTradingService(store=store).confirm_daily_cash(
            actor=principal.username,
            trade_date_value=payload.trade_date,
            broker_cash_balance_cny=payload.broker_cash_balance_cny,
            broker_account_reference=payload.broker_account_reference,
            note=payload.note,
        )
    except (ManualTradingError, DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ManualDailyCashConfirmationState.model_validate(result)


@app.post(
    "/api/v1/trading/manual-account/daily-candidate-freeze",
    response_model=ManualDailyCandidateFreezeState,
)
def freeze_manual_account_daily_candidates(
    payload: ManualDailyCandidateFreezeRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualDailyCandidateFreezeState:
    principal = current_principal(request)
    try:
        result = ManualTradingService(store=store).freeze_daily_candidates(
            actor=principal.username,
            trade_date_value=payload.trade_date,
            screener_run_id=payload.screener_run_id,
        )
    except (ManualTradingError, DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ManualDailyCandidateFreezeState.model_validate(result)


@app.get(
    "/api/v1/trading/manual-account/position-risk-manager",
    response_model=ManualPositionRiskManagerState,
)
def manual_position_risk_manager(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualPositionRiskManagerState:
    try:
        result = ManualTradingService(store=store).position_risk_manager()
    except (
        ManualTradingError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ManualPositionRiskManagerState.model_validate(result)


@app.post(
    "/api/v1/trading/manual-account/precheck",
    response_model=ManualPretradeCheckState,
)
def manual_trading_precheck(
    payload: ManualPretradeCheckRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualPretradeCheckState:
    principal = current_principal(request)
    try:
        quote_batch = target_quote_service.snapshot(store, [payload.ts_code])
        quote = (
            quote_batch["items"][0]
            if quote_batch.get("items")
            else {
                "status": "unavailable",
                "source": None,
                "source_error": quote_batch.get("source_error"),
            }
        )
        result = ManualTradingService(store=store).precheck(
            actor=principal.username,
            ts_code=payload.ts_code,
            side=payload.side,
            trade_date_value=payload.trade_date,
            shares=payload.share_quantity,
            reference_price=payload.reference_price,
            quote_snapshot=quote,
            research_template_code=payload.research_template_code,
            research_observation_run_id=payload.research_observation_run_id,
        )
    except (
        ManualTradingError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ManualPretradeCheckState.model_validate(result)


@app.post(
    "/api/v1/trading/manual-account/fee-quote",
    response_model=ManualTradeFeeQuoteState,
)
def quote_manual_broker_fill_fees(
    payload: ManualTradeFeeQuoteRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualTradeFeeQuoteState:
    try:
        result = ManualTradingService(store=store).fee_quote(
            pretrade_check_id=payload.pretrade_check_id,
            execution_price=payload.execution_price,
        )
    except (
        ManualTradingError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ManualTradeFeeQuoteState.model_validate(result)


@app.post(
    "/api/v1/trading/manual-account/fills",
    response_model=ManualTradeFillState,
)
def record_manual_broker_fill(
    payload: ManualTradeFillRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualTradeFillState:
    principal = current_principal(request)
    try:
        result = ManualTradingService(store=store).record_fill(
            actor=principal.username,
            pretrade_check_id=payload.pretrade_check_id,
            executed_at=payload.executed_at,
            execution_price=payload.execution_price,
            fee_quote_fingerprint=payload.fee_quote_fingerprint,
            fee_quote_confirmed=payload.fee_quote_confirmed,
            broker_reference=payload.broker_reference,
            gate_exception_reason=payload.gate_exception_reason,
        )
    except (
        ManualTradingError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ManualTradeFillState.model_validate(result)


@app.post(
    "/api/v1/trading/manual-account/cash-flows",
    response_model=ManualCashFlowState,
)
def record_manual_account_cash_flow(
    payload: ManualCashFlowRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualCashFlowState:
    principal = current_principal(request)
    try:
        result = ManualTradingService(store=store).record_cash_flow(
            actor=principal.username,
            flow_type=payload.flow_type,
            occurred_at=payload.occurred_at,
            amount_cny=payload.amount_cny,
            external_reference=payload.external_reference,
            note=payload.note,
        )
    except (
        ManualTradingError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ManualCashFlowState.model_validate(result)


@app.get(
    "/api/v1/trading/manual-account/fills",
    response_model=ManualTradeFillListState,
)
def manual_broker_fills(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: int = Query(default=100, ge=1, le=500),
) -> ManualTradeFillListState:
    try:
        items = ManualTradingService(store=store).fills(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ManualTradeFillListState(items=items)


@app.post(
    "/api/v1/trading/manual-account/broker-reconciliation",
    response_model=ManualBrokerReconciliationState,
)
def record_manual_broker_statement_line(
    payload: ManualBrokerStatementLineRequest,
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ManualBrokerReconciliationState:
    principal = current_principal(request)
    try:
        result = ManualTradingService(store=store).record_broker_statement_line(
            actor=principal.username,
            broker_reference=payload.broker_reference,
            ts_code=payload.ts_code,
            side=payload.side,
            executed_at=payload.executed_at,
            share_quantity=payload.share_quantity,
            execution_price=payload.execution_price,
            commission_cny=payload.commission_cny,
            stamp_duty_cny=payload.stamp_duty_cny,
            other_fee_cny=payload.other_fee_cny,
        )
    except (ManualTradingError, DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return ManualBrokerReconciliationState.model_validate(result)


@app.get(
    "/api/v1/trading/manual-account/broker-reconciliation",
    response_model=ManualBrokerReconciliationOverviewState,
)
def manual_broker_reconciliation_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: int = Query(default=100, ge=1, le=500),
) -> ManualBrokerReconciliationOverviewState:
    try:
        result = ManualTradingService(store=store).broker_reconciliation_overview(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ManualBrokerReconciliationOverviewState.model_validate(result)


@app.get(
    "/api/v1/trading/manual-account/reviews",
    response_model=ManualPostExitReviewListState,
)
def manual_post_exit_reviews(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: int = Query(default=100, ge=1, le=500),
) -> ManualPostExitReviewListState:
    try:
        items = ManualTradingService(store=store).reviews(limit)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ManualPostExitReviewListState(items=items)


@app.get(
    "/api/v1/research/snapshot/current",
    response_model=ResearchSnapshotState,
)
def current_research_snapshot(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ResearchSnapshotState:
    """Return the single point-in-time manifest all research views can bind to."""
    try:
        snapshot = ResearchSnapshotService(store=store).current()
    except (
        DatabaseUnavailableError,
        MigrationError,
        ResearchFreshnessError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ResearchSnapshotState.model_validate(snapshot)


@app.get(
    "/api/v1/models/research-freshness",
    response_model=ResearchFreshnessState,
)
def research_freshness(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ResearchFreshnessState:
    try:
        snapshot = ResearchFreshnessService(store=store).snapshot()
    except (
        DatabaseUnavailableError,
        MigrationError,
        ResearchFreshnessError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ResearchFreshnessState.model_validate(snapshot)


@app.post(
    "/api/v1/models/research-advancement/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_research_advancement(
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = ResearchFreshnessService(store=store)
    try:
        run_id = service.prepare_advancement()
    except (
        DatabaseUnavailableError,
        MigrationError,
        ResearchFreshnessError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run_advancement, run_id)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/research-advancement/runs/{run_id}",
    response_model=ResearchAdvancementRunState,
)
def research_advancement_run(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ResearchAdvancementRunState:
    try:
        run = ResearchFreshnessService(store=store).get_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(status_code=404, detail="研究时效推进任务不存在")
    return ResearchAdvancementRunState.model_validate(run)


@app.post(
    "/api/v1/models/forward-advancement/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_forward_advancement(
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = ForwardAdvancementService(store=store)
    try:
        run_id = service.prepare()
    except (
        ForwardAdvancementError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/forward-advancement/runs/{run_id}",
    response_model=ForwardAdvancementRunState,
)
def forward_advancement_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ForwardAdvancementRunState:
    try:
        run = ForwardAdvancementService(store=store).get_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="V1.8前瞻推进运行不存在",
        )
    return ForwardAdvancementRunState.model_validate(run)


@app.get(
    "/api/v1/models/forward-advancement/overview",
    response_model=ForwardAdvancementOverviewState,
)
def forward_advancement_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ForwardAdvancementOverviewState:
    try:
        overview = ForwardAdvancementService(store=store).latest_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if overview is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="尚无V1.8前瞻推进运行",
        )
    return ForwardAdvancementOverviewState.model_validate(overview)


@app.get(
    "/api/v1/models/forward-advancement/daily",
    response_model=ForwardAdvancementDailyResponse,
)
def forward_advancement_daily(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    limit: int = Query(default=60, ge=1, le=250),
) -> ForwardAdvancementDailyResponse:
    try:
        items = ForwardAdvancementService(store=store).daily_gates(
            run_id,
            limit,
        )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ForwardAdvancementDailyResponse(
        items=[ForwardAdvancementDailyItem.model_validate(item) for item in items]
    )


@app.post(
    "/api/v1/models/forward-stability/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_forward_stability(
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = ForwardStabilityService(store=store)
    config = ForwardStabilityConfig()
    try:
        run_id = service.prepare(config)
    except (
        ForwardStabilityError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/forward-stability/overview",
    response_model=ForwardStabilityRunState,
)
def forward_stability_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ForwardStabilityRunState:
    try:
        run = ForwardStabilityService(store=store).latest_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="尚无V1.9前瞻稳定性运行",
        )
    return ForwardStabilityRunState.model_validate(run)


@app.get(
    "/api/v1/models/forward-stability/runs/{run_id}",
    response_model=ForwardStabilityRunState,
)
def forward_stability_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ForwardStabilityRunState:
    try:
        run = ForwardStabilityService(store=store).get_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="V1.9前瞻稳定性运行不存在",
        )
    return ForwardStabilityRunState.model_validate(run)


@app.get(
    "/api/v1/models/forward-stability/periods",
    response_model=ForwardStabilityPeriodResponse,
)
def forward_stability_periods(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ForwardStabilityPeriodResponse:
    try:
        items = ForwardStabilityService(store=store).periods(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ForwardStabilityPeriodResponse(
        items=[ForwardStabilityPeriodItem.model_validate(item) for item in items]
    )


@app.get(
    "/api/v1/models/forward-stability/drifts",
    response_model=ForwardStabilityDriftResponse,
)
def forward_stability_drifts(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ForwardStabilityDriftResponse:
    try:
        items = ForwardStabilityService(store=store).drifts(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return ForwardStabilityDriftResponse(
        items=[ForwardStabilityDriftItem.model_validate(item) for item in items]
    )


@app.post(
    "/api/v1/models/risk-monitor/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_risk_monitor(
    request: RiskMonitorRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = RiskMonitorService(store=store)
    config = RiskMonitorConfig(
        volatility_20_threshold=request.volatility_20_threshold,
        tracking_error_60_threshold=request.tracking_error_60_threshold,
        beta_lower_threshold=request.beta_lower_threshold,
        beta_upper_threshold=request.beta_upper_threshold,
        drawdown_threshold=request.drawdown_threshold,
        maximum_security_weight_threshold=(request.maximum_security_weight_threshold),
        top10_weight_threshold=request.top10_weight_threshold,
        cash_weight_threshold=request.cash_weight_threshold,
        factor_coverage_threshold=request.factor_coverage_threshold,
        absolute_factor_exposure_threshold=(request.absolute_factor_exposure_threshold),
    )
    try:
        run_id = service.prepare(config)
    except (
        RiskMonitorError,
        DatabaseUnavailableError,
        MigrationError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/models/risk-monitor/runs/{run_id}",
    response_model=RiskMonitorRunState,
)
def risk_monitor_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> RiskMonitorRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_risk_monitor_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="V1.7风险监控运行不存在",
        )
    return RiskMonitorRunState.model_validate(run)


@app.get(
    "/api/v1/models/risk-monitor/overview",
    response_model=RiskMonitorOverviewState,
)
def risk_monitor_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> RiskMonitorOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).risk_monitor_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return RiskMonitorOverviewState(**overview)


@app.get(
    "/api/v1/models/risk-monitor/daily",
    response_model=RiskMonitorDailyResponse,
)
def risk_monitor_daily(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(default=2000, ge=1, le=2000),
) -> RiskMonitorDailyResponse:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="开始日期不能晚于结束日期",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).risk_monitor_daily(
                start_date=start_date,
                end_date=end_date,
                limit=limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return RiskMonitorDailyResponse(
        items=[RiskMonitorDailyItem.model_validate(item) for item in items]
    )


@app.get(
    "/api/v1/models/risk-monitor/alerts",
    response_model=RiskMonitorAlertResponse,
)
def risk_monitor_alerts(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    severity: Literal["warning", "critical"] | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
) -> RiskMonitorAlertResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).risk_monitor_alerts(
                severity=severity,
                limit=limit,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return RiskMonitorAlertResponse(
        items=[RiskMonitorAlertItem.model_validate(item) for item in items]
    )


@app.get(
    "/api/v1/models/risk-monitor/alert-summary",
    response_model=RiskMonitorAlertSummaryResponse,
)
def risk_monitor_alert_summary(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> RiskMonitorAlertSummaryResponse:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            items = DataRepository(connection).risk_monitor_alert_summary()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return RiskMonitorAlertSummaryResponse(
        items=[RiskMonitorAlertSummaryItem.model_validate(item) for item in items]
    )


@app.post(
    "/api/v1/data/tradeability/calculate",
    response_model=FactorRunCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def calculate_tradeability(
    request: TradeabilityCalculationRequest,
    background_tasks: BackgroundTasks,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> FactorRunCreated:
    service = TradeabilityService(store=store)
    config = TradeabilityConfig(
        requested_start=request.requested_start,
        requested_end=request.requested_end,
        minimum_listing_trade_days=request.minimum_listing_trade_days,
    )
    try:
        run_id = service.prepare(config)
    except (TradeabilityError, DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    background_tasks.add_task(service.run, run_id, config)
    return FactorRunCreated(run_id=run_id, status="running")


@app.get(
    "/api/v1/data/tradeability/runs/{run_id}",
    response_model=TradeabilityRunState,
)
def tradeability_run_state(
    run_id: UUID,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TradeabilityRunState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            run = DataRepository(connection).get_tradeability_run(run_id)
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="可交易性运行不存在",
        )
    return TradeabilityRunState.model_validate(run)


@app.get(
    "/api/v1/data/tradeability/overview",
    response_model=TradeabilityOverviewState,
)
def tradeability_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TradeabilityOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = DataRepository(connection).tradeability_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TradeabilityOverviewState(**overview)


@app.get(
    "/api/v1/data/tradeability/snapshots",
    response_model=TradeabilitySnapshotResponse,
)
def tradeability_snapshots(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    as_of: date | None = None,
    trade_date: date | None = None,
    ts_code: Annotated[str | None, Query(max_length=12)] = None,
    eligible_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TradeabilitySnapshotResponse:
    point_in_time = as_of or date.today()
    if trade_date is not None and trade_date > point_in_time:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="交易日期不能晚于查询截止日",
        )
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            total, items = DataRepository(connection).tradeability_snapshots(
                as_of=point_in_time,
                trade_date=trade_date,
                ts_code=ts_code,
                eligible_only=eligible_only,
                limit=limit,
                offset=offset,
            )
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TradeabilitySnapshotResponse(
        as_of=point_in_time,
        total=total,
        limit=limit,
        offset=offset,
        items=[TradeabilitySnapshotItem.model_validate(item) for item in items],
    )


@app.get(
    "/api/v1/data/tradeability/defense",
    response_model=TradeabilityDefenseState,
)
def tradeability_defense(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
    trade_date: date | None = None,
    lookback_days: Annotated[int, Query(ge=5, le=60)] = 20,
    minimum_average_amount_cny: Annotated[Decimal, Query(ge=0, le=10_000_000_000)] = Decimal(
        "10000000"
    ),
    minimum_average_turnover_rate: Annotated[Decimal | None, Query(ge=0, le=100)] = None,
    blocked_only: bool = True,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> TradeabilityDefenseState:
    try:
        result = TradeabilityDefenseService(store=store).snapshot(
            trade_date=trade_date,
            lookback_days=lookback_days,
            minimum_average_amount_cny=minimum_average_amount_cny,
            minimum_average_turnover_rate=minimum_average_turnover_rate,
            blocked_only=blocked_only,
            limit=limit,
        )
    except TradeabilityDefenseError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    return TradeabilityDefenseState.model_validate(result)


@app.post(
    "/api/v1/data/tradeability/orders/check",
    response_model=TradeabilityOrderCheckResult,
)
def tradeability_order_check(
    request: TradeabilityOrderCheckRequest,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> TradeabilityOrderCheckResult:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            snapshot = repository.tradeability_snapshot_for_order(
                request.ts_code,
                request.trade_date,
            )
            overview = repository.tradeability_overview()
    except (DatabaseUnavailableError, MigrationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="指定证券和交易日没有可交易性快照",
        )
    allowed, reasons = evaluate_order(
        snapshot,
        side=request.side,
        trade_date=request.trade_date,
        acquired_trade_date=request.acquired_trade_date,
    )
    return TradeabilityOrderCheckResult(
        ts_code=request.ts_code,
        trade_date=request.trade_date,
        side=request.side,
        acquired_trade_date=request.acquired_trade_date,
        allowed=allowed,
        reasons=reasons,
        calculation_run_id=snapshot["calculation_run_id"],
        engine_version=str(overview.get("engine_version") or "unknown"),
    )
