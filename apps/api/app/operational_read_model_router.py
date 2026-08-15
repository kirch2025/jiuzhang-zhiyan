from __future__ import annotations

from decimal import Decimal
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, status

from .backtest_center_service import BacktestCenterService
from .config_store import EncryptedBootstrapStore
from .database import DatabaseUnavailableError, open_database
from .dependencies import get_store
from .market_heatmap_service import MarketHeatmapError
from .market_technical_breadth_service import MarketTechnicalBreadthError
from .migrations import MigrationError, apply_migrations
from .read_model_service import (
    BACKTEST_READINESS_MAX_AGE_SECONDS,
    BACKTEST_READINESS_MODEL,
    OperationalReadModelService,
    ReadModelRepository,
)
from .schemas import (
    BacktestCenterReadinessState,
    DataOverviewState,
    MarketTechnicalBreadthState,
)

router = APIRouter()


@router.get("/api/v1/data/overview", response_model=DataOverviewState)
def data_overview(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> DataOverviewState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            overview = OperationalReadModelService(connection).data_overview()
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="数据治理概览暂不可用",
        ) from exc
    return DataOverviewState(schema_ready=True, **overview)


@router.get(
    "/api/v1/backtests/readiness",
    response_model=BacktestCenterReadinessState,
)
def backtest_center_readiness(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> BacktestCenterReadinessState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            cached = ReadModelRepository(connection).load(
                BACKTEST_READINESS_MODEL,
                max_age_seconds=BACKTEST_READINESS_MAX_AGE_SECONDS,
            )
        if cached is not None:
            return BacktestCenterReadinessState.model_validate(cached)

        result = BacktestCenterReadinessState.model_validate(
            BacktestCenterService(store).readiness()
        )
        with open_database(store) as connection:
            ReadModelRepository(connection).save(
                BACKTEST_READINESS_MODEL,
                result.model_dump(mode="json"),
                data_as_of=None,
                refresh_duration_ms=Decimal("0"),
            )
        return result
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="回测中心权威输入与策略契约暂不可用",
        ) from exc


@router.get(
    "/api/v1/market/technical-breadth",
    response_model=MarketTechnicalBreadthState,
)
def market_technical_breadth(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> MarketTechnicalBreadthState:
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            return OperationalReadModelService(connection).technical_breadth()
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
