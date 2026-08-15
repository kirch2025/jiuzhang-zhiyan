from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, status

from .access_control import access_policy_state
from .ai_model_catalog import provider_presets
from .automation_scheduler import daily_sync_scheduler
from .config_store import ConfigStoreError, EncryptedBootstrapStore
from .credential_probe import probe_ai_model, probe_akshare, probe_tdx, probe_tushare
from .database import (
    DatabaseUnavailableError,
    close_database_pools,
    database_pool_snapshot,
    open_database,
)
from .database_probe import test_database_connection
from .dependencies import get_store
from .observability import runtime_metrics
from .security_policy import security_policy_state
from .system_settings_schemas import (
    AccessPolicyState,
    AiModelInput,
    AiModelProviderPreset,
    AiModelState,
    AutomationScheduleInput,
    AutomationScheduleState,
    ConnectionTestResult,
    CredentialTestResult,
    DatabaseConnectionInput,
    DatabaseConnectionState,
    DataSourcesInput,
    DataSourcesState,
    OperationsMetricsState,
    ReadinessResult,
    TdxConnectivityState,
)
from .tdx_connectivity_service import TdxConnectivityService

router = APIRouter()
tdx_connectivity_service = TdxConnectivityService()


@router.get("/api/v1/system/access-policy", response_model=AccessPolicyState)
def system_access_policy() -> AccessPolicyState:
    return AccessPolicyState.model_validate(access_policy_state())


@router.get("/ready", response_model=ReadinessResult)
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
            "data_sources": "ready" if data_sources.configured else "unconfigured",
            "ai_model": "ready" if ai_model.configured else "unconfigured",
            "security_policy": (
                "ready"
                if bool(security_policy_state()["current_mode_valid"])
                else "unconfigured"
            ),
        }
        if database.configured:
            with open_database(store) as connection:
                connection.execute("select 1").fetchone()
            checks["postgresql"] = "ready"
        return ReadinessResult(checks=checks)
    except (ConfigStoreError, DatabaseUnavailableError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="System settings or PostgreSQL readiness check failed",
        ) from exc


@router.get("/api/v1/system/metrics", response_model=OperationsMetricsState)
def operations_metrics(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> OperationsMetricsState:
    durable_queue = {"queued": 0, "running": 0, "failed_24h": 0}
    database_available = False
    try:
        if store.state().configured:
            with open_database(store) as connection:
                counts = connection.execute(
                    """
                    select count(*) filter (where status='queued')::integer as queued,
                           count(*) filter (where status='running')::integer as running,
                           count(*) filter (
                               where status='failed'
                                 and completed_at >= clock_timestamp() - interval '24 hours'
                           )::integer as failed_24h
                    from sync_job
                    """
                ).fetchone()
            if counts is not None:
                durable_queue = {
                    "queued": int(counts["queued"] or 0),
                    "running": int(counts["running"] or 0),
                    "failed_24h": int(counts["failed_24h"] or 0),
                }
            database_available = True
    except (ConfigStoreError, DatabaseUnavailableError, psycopg.Error):
        database_available = False
    return OperationsMetricsState(
        **runtime_metrics.snapshot(),
        database_pool=database_pool_snapshot(),
        durable_queue=durable_queue,
        database_available=database_available,
    )


@router.get("/api/v1/system/database", response_model=DatabaseConnectionState)
def database_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DatabaseConnectionState:
    try:
        return store.state()
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.post("/api/v1/system/database/test", response_model=ConnectionTestResult)
def database_test(config: DatabaseConnectionInput) -> ConnectionTestResult:
    return test_database_connection(config)


@router.put("/api/v1/system/database", response_model=DatabaseConnectionState)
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
        close_database_pools()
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
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get("/api/v1/system/data-sources", response_model=DataSourcesState)
def data_sources_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DataSourcesState:
    try:
        return store.data_sources_state()
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get("/api/v1/system/data-sources/tdx-health", response_model=TdxConnectivityState)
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


@router.post(
    "/api/v1/system/data-sources/test",
    response_model=list[CredentialTestResult],
)
def data_sources_test(config: DataSourcesInput) -> list[CredentialTestResult]:
    return [probe_tdx(config), probe_tushare(config), probe_akshare()]


@router.put("/api/v1/system/data-sources", response_model=DataSourcesState)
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
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get("/api/v1/system/ai-model", response_model=AiModelState)
def ai_model_state(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> AiModelState:
    try:
        return store.ai_model_state()
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get(
    "/api/v1/system/ai-model/providers",
    response_model=list[AiModelProviderPreset],
)
def ai_model_providers() -> list[AiModelProviderPreset]:
    return provider_presets()


@router.post("/api/v1/system/ai-model/test", response_model=CredentialTestResult)
def ai_model_test(
    config: AiModelInput,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> CredentialTestResult:
    try:
        return probe_ai_model(store.resolved_ai_model(config))
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.put("/api/v1/system/ai-model", response_model=AiModelState)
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
            "provider_name": result.provider_name,
            "protocol": result.protocol,
            "model_before": previous.model,
            "model_after": result.model,
            "base_url_changed": previous.base_url != result.base_url,
            "credential_replaced": True,
        }
        request.state.audit_target_id = result.model or result.provider or "ai-model"
        return result
    except ConfigStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.get(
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
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc


@router.put(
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
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
