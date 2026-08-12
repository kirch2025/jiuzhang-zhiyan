from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Any

from .config_store import EncryptedBootstrapStore
from .research_freshness_service import ResearchFreshnessService

SNAPSHOT_CONTRACT_VERSION = "research-snapshot.v1"


def build_research_snapshot(
    freshness: dict[str, Any],
    *,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a deterministic research input manifest from authoritative watermarks.

    The identifier intentionally excludes runtime progress and generation time. Two
    callers observing the same point-in-time inputs therefore receive the same ID.
    """

    dates = {
        key: freshness.get(key)
        for key in (
            "price_date",
            "metric_date",
            "adjustment_date",
            "halt_batch_date",
            "price_limit_batch_date",
            "st_batch_date",
            "factor_date",
            "processed_date",
            "score_date",
            "tradeability_date",
            "advancement_date",
            "risk_date",
            "strategy_date",
        )
    }
    as_of_date = freshness.get("latest_input_date")

    # A source may already contain rows for the next trading day while the
    # governed research cutoff is still held back by another required source.
    # Those ahead-of-cutoff rows are not part of the point-in-time research
    # inputs and therefore must not invalidate artifacts bound to the current
    # cutoff. Keep the raw watermarks in the response for freshness display,
    # but hash only the effective watermarks visible at ``as_of_date``.
    effective_dates = {
        key: min(value, as_of_date)
        if value is not None and as_of_date is not None
        else value
        for key, value in dates.items()
    }
    lineage = {
        "base_linear_model_run_id": freshness.get("base_linear_model_run_id"),
        "frozen_weight_fingerprint": freshness.get("frozen_weight_fingerprint"),
    }
    identity_payload = {
        "contract_version": SNAPSHOT_CONTRACT_VERSION,
        "as_of_date": as_of_date,
        "dates": effective_dates,
        "lineage": lineage,
    }

    def serialize(value: object) -> str:
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return str(value)

    canonical = json.dumps(
        identity_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=serialize,
    )
    snapshot_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    created_at = generated_at or datetime.now(UTC)
    return {
        "snapshot_id": snapshot_id,
        "contract_version": SNAPSHOT_CONTRACT_VERSION,
        "generated_at": created_at,
        "as_of_date": as_of_date,
        "strategy_date": freshness.get("strategy_date"),
        "dates": dates,
        "lineage": lineage,
        "inputs_ready": bool(freshness.get("inputs_ready")),
        "strategy_current": bool(freshness.get("strategy_current")),
        "freshness_status": freshness.get("freshness_status", "blocked"),
        "lag_trade_days": freshness.get("lag_trade_days"),
    }


class ResearchSnapshotService:
    def __init__(self, *, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def current(self) -> dict[str, Any]:
        freshness = ResearchFreshnessService(store=self.store).snapshot()
        return build_research_snapshot(freshness)
