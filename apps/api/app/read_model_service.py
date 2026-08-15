from __future__ import annotations

import hashlib
import json
import time
from datetime import date
from decimal import Decimal
from typing import Any, cast

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from .data_repository import DataRepository
from .market_heatmap_service import MarketHeatmapService
from .market_technical_breadth_service import build_market_technical_breadth
from .schemas import MarketTechnicalBreadthState

DATA_OVERVIEW_MODEL = "data-overview-v3"
TECHNICAL_BREADTH_MODEL = "market-technical-breadth-v1"
BACKTEST_READINESS_MODEL = "backtest-readiness-v1"
DATA_OVERVIEW_MAX_AGE_SECONDS = 15 * 60
TECHNICAL_BREADTH_MAX_AGE_SECONDS = 6 * 60 * 60
BACKTEST_READINESS_MAX_AGE_SECONDS = 10 * 60
_JSON_PAYLOAD = TypeAdapter(dict[str, Any])


def _json_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], _JSON_PAYLOAD.dump_python(payload, mode="json"))


def _fingerprint(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        _json_payload(payload),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ReadModelRepository:
    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def load(
        self,
        model_code: str,
        *,
        max_age_seconds: int,
    ) -> dict[str, Any] | None:
        row = self.connection.execute(
            """
            select payload
            from operational_read_model_snapshot
            where model_code=%s
              and refreshed_at >= clock_timestamp() - make_interval(secs => %s)
            """,
            (model_code, max_age_seconds),
        ).fetchone()
        return dict(row["payload"]) if row is not None else None

    def save(
        self,
        model_code: str,
        payload: dict[str, Any],
        *,
        data_as_of: date | None,
        refresh_duration_ms: Decimal,
    ) -> None:
        serializable = _json_payload(payload)
        self.connection.execute(
            """
            insert into operational_read_model_snapshot(
                model_code, data_as_of, payload, source_fingerprint,
                refreshed_at, refresh_duration_ms
            )
            values (%s, %s, %s, %s, clock_timestamp(), %s)
            on conflict (model_code) do update set
                data_as_of=excluded.data_as_of,
                payload=excluded.payload,
                source_fingerprint=excluded.source_fingerprint,
                refreshed_at=excluded.refreshed_at,
                refresh_duration_ms=excluded.refresh_duration_ms
            """,
            (
                model_code,
                data_as_of,
                Jsonb(serializable),
                _fingerprint(serializable),
                refresh_duration_ms,
            ),
        )


class OperationalReadModelService:
    """Build small cockpit responses from authoritative PostgreSQL tables."""

    def __init__(self, connection: Any) -> None:
        self.repository = DataRepository(connection)
        self.snapshots = ReadModelRepository(connection)

    def data_overview(self, *, force: bool = False) -> dict[str, Any]:
        if not force:
            cached = self.snapshots.load(
                DATA_OVERVIEW_MODEL,
                max_age_seconds=DATA_OVERVIEW_MAX_AGE_SECONDS,
            )
            if cached is not None:
                return cached
        started = time.perf_counter()
        payload = dict(self.repository.overview())
        self.snapshots.save(
            DATA_OVERVIEW_MODEL,
            payload,
            data_as_of=payload.get("latest_trade_date"),
            refresh_duration_ms=Decimal(
                str(round((time.perf_counter() - started) * 1000, 2))
            ),
        )
        return payload

    def technical_breadth(
        self,
        *,
        force: bool = False,
    ) -> MarketTechnicalBreadthState:
        if not force:
            cached = self.snapshots.load(
                TECHNICAL_BREADTH_MODEL,
                max_age_seconds=TECHNICAL_BREADTH_MAX_AGE_SECONDS,
            )
            if cached is not None:
                return MarketTechnicalBreadthState.model_validate(cached)
        started = time.perf_counter()
        heatmap = MarketHeatmapService().snapshot(self.repository.market_heatmap_rows)
        result = build_market_technical_breadth(
            heatmap.trade_date,
            self.repository.market_kdj_rows(heatmap.trade_date),
            self.repository.market_bollinger_industry_rows(heatmap.trade_date),
        )
        self.snapshots.save(
            TECHNICAL_BREADTH_MODEL,
            result.model_dump(mode="json"),
            data_as_of=result.trade_date,
            refresh_duration_ms=Decimal(
                str(round((time.perf_counter() - started) * 1000, 2))
            ),
        )
        return result
