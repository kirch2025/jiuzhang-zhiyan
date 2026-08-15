from __future__ import annotations

import json
import time
from decimal import Decimal

from .backtest_center_service import BacktestCenterService
from .config_store import EncryptedBootstrapStore
from .database import close_database_pools, open_database
from .migrations import apply_migrations
from .read_model_service import (
    BACKTEST_READINESS_MODEL,
    DATA_OVERVIEW_MODEL,
    TECHNICAL_BREADTH_MODEL,
    OperationalReadModelService,
    ReadModelRepository,
)
from .schemas import BacktestCenterReadinessState


def main() -> int:
    """Refresh bounded cockpit read models after migrations or a bulk load."""
    store = EncryptedBootstrapStore()
    refreshed: list[dict[str, object]] = []
    try:
        with open_database(store) as connection:
            apply_migrations(connection)
            service = OperationalReadModelService(connection)

            started = time.perf_counter()
            overview = service.data_overview(force=True)
            refreshed.append(
                {
                    "model_code": DATA_OVERVIEW_MODEL,
                    "data_as_of": overview.get("latest_trade_date"),
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                }
            )

            started = time.perf_counter()
            breadth = service.technical_breadth(force=True)
            refreshed.append(
                {
                    "model_code": TECHNICAL_BREADTH_MODEL,
                    "data_as_of": breadth.trade_date,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                }
            )

        started = time.perf_counter()
        readiness = BacktestCenterReadinessState.model_validate(
            BacktestCenterService(store).readiness()
        )
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        with open_database(store) as connection:
            ReadModelRepository(connection).save(
                BACKTEST_READINESS_MODEL,
                readiness.model_dump(mode="json"),
                data_as_of=None,
                refresh_duration_ms=Decimal(str(duration_ms)),
            )
        refreshed.append(
            {
                "model_code": BACKTEST_READINESS_MODEL,
                "data_as_of": None,
                "duration_ms": duration_ms,
            }
        )
    finally:
        close_database_pools()

    print(json.dumps({"status": "ok", "refreshed": refreshed}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
