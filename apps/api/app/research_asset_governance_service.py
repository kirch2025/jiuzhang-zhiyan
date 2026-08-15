from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

FROZEN_LIFECYCLE_STATUSES = frozenset(
    {"mixed", "rejected", "superseded", "archived", "stale"}
)
ACTIVE_RESEARCH_STATUSES = frozenset({"draft", "pending_review", "observing"})


class ResearchAssetGovernanceError(RuntimeError):
    """Raised when research governance cannot preserve its lifecycle contract."""


def canonical_fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime, UUID)):
        return value.isoformat() if not isinstance(value, UUID) else str(value)
    raise TypeError(f"Unsupported fingerprint value: {type(value)!r}")


def build_research_triage(
    status_counts: dict[str, int],
    type_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    queue: list[dict[str, Any]] = [
        {
            "asset_type": str(row["asset_type"]),
            "total_count": int(row["asset_count"]),
            "pending_review_count": int(row["pending_review_count"]),
            "observing_count": int(row["observing_count"]),
            "frozen_count": int(row["frozen_count"]),
        }
        for row in type_rows
        if int(row["pending_review_count"]) > 0
    ]
    queue.sort(
        key=lambda item: (
            -int(item["pending_review_count"]),
            str(item["asset_type"]),
        )
    )
    return {
        "current_research_count": sum(
            status_counts.get(status, 0) for status in ACTIVE_RESEARCH_STATUSES
        ),
        "manual_review_queue_count": status_counts.get("pending_review", 0),
        "frozen_history_count": sum(
            status_counts.get(status, 0) for status in FROZEN_LIFECYCLE_STATUSES
        ),
        "released_count": status_counts.get("released", 0),
        "review_queue_by_type": queue,
        "automatic_lifecycle_change_allowed": False,
        "personal_research_boundary": (
            "按资产类型逐批人工复核；历史混合、拒绝和替代结论继续保留，"
            "不因积压自动删除、重跑或晋级。"
        ),
    }


class ResearchAssetGovernanceService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def overview(self, *, limit: int = 80) -> dict[str, Any]:
        bounded_limit = min(max(limit, 1), 200)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            status_rows = connection.execute(
                """
                select lifecycle_status, count(*)::integer as asset_count
                from research_asset
                group by lifecycle_status
                order by lifecycle_status
                """
            ).fetchall()
            type_rows = connection.execute(
                """
                select asset_type, count(*)::integer as asset_count,
                       count(*) filter (
                           where lifecycle_status='pending_review'
                       )::integer as pending_review_count,
                       count(*) filter (
                           where lifecycle_status='observing'
                       )::integer as observing_count,
                       count(*) filter (
                           where lifecycle_status in (
                               'mixed', 'rejected', 'superseded', 'archived', 'stale'
                           )
                       )::integer as frozen_count
                from research_asset
                group by asset_type
                order by asset_type
                """
            ).fetchall()
            assets = connection.execute(
                """
                select asset.id, asset.asset_key, asset.asset_type,
                       asset.asset_name, asset.asset_version,
                       asset.lifecycle_status, asset.conclusion_summary,
                       asset.data_cutoff, asset.evidence_fingerprint,
                       asset.production_impact,
                       asset.automatic_schedule_allowed,
                       asset.reevaluation_condition, asset.source_table,
                       asset.source_id, asset.metadata, asset.registered_at,
                       asset.updated_at,
                       coalesce(lineage.parent_count, 0)::integer as parent_count,
                       coalesce(lineage.child_count, 0)::integer as child_count
                from research_asset asset
                left join lateral (
                    select
                        count(*) filter (
                            where edge.child_asset_id=asset.id
                        ) as parent_count,
                        count(*) filter (
                            where edge.parent_asset_id=asset.id
                        ) as child_count
                    from research_asset_lineage edge
                    where edge.parent_asset_id=asset.id
                       or edge.child_asset_id=asset.id
                ) lineage on true
                order by
                    case asset.lifecycle_status
                        when 'pending_review' then 1
                        when 'mixed' then 2
                        when 'observing' then 3
                        when 'released' then 4
                        when 'rejected' then 5
                        when 'superseded' then 6
                        when 'stale' then 7
                        when 'archived' then 8
                        else 9
                    end,
                    asset.updated_at desc
                limit %s
                """,
                (bounded_limit,),
            ).fetchall()
            releases = connection.execute(
                """
                select release.release_slot, release.release_version,
                       release.effective_from, release.release_configuration,
                       release.approved_by, release.approval_reason,
                       release.automatic_promotion,
                       release.automatic_execution_allowed,
                       release.model_run_id, release.algorithm_code,
                       release.artifact_checksum,
                       asset.id as asset_id, asset.asset_name,
                       asset.asset_version, asset.lifecycle_status,
                       asset.evidence_fingerprint
                from production_release_pointer release
                join research_asset asset on asset.id=release.target_asset_id
                order by release.release_slot
                """
            ).fetchall()
            claim_rows = connection.execute(
                """
                select claim_status, count(*)::integer as claim_count
                from research_execution_claim
                group by claim_status
                order by claim_status
                """
            ).fetchall()
            lineage_count = connection.execute(
                """
                select count(*)::integer as edge_count
                from research_asset_lineage
                """
            ).fetchone()

        status_counts = {row["lifecycle_status"]: row["asset_count"] for row in status_rows}
        total_assets = sum(status_counts.values())
        frozen_count = sum(
            status_counts.get(status, 0) for status in FROZEN_LIFECYCLE_STATUSES
        )
        return {
            "status": "ready",
            "registry_version": "jz-research-asset-registry-v1.0",
            "summary": {
                "total_assets": total_assets,
                "pending_review_count": status_counts.get("pending_review", 0),
                "observing_count": status_counts.get("observing", 0),
                "mixed_count": status_counts.get("mixed", 0),
                "rejected_count": status_counts.get("rejected", 0),
                "released_count": status_counts.get("released", 0),
                "frozen_count": frozen_count,
                "production_pointer_count": len(releases),
                "lineage_edge_count": int(lineage_count["edge_count"] or 0)
                if lineage_count
                else 0,
            },
            "status_counts": status_counts,
            "type_counts": {row["asset_type"]: row["asset_count"] for row in type_rows},
            "triage": build_research_triage(
                {str(key): int(value) for key, value in status_counts.items()},
                [dict(row) for row in type_rows],
            ),
            "execution_claim_counts": {
                row["claim_status"]: row["claim_count"] for row in claim_rows
            },
            "production_releases": [dict(row) for row in releases],
            "assets": [dict(row) for row in assets],
            "governance": {
                "frozen_statuses": sorted(FROZEN_LIFECYCLE_STATUSES),
                "automatic_promotion_allowed": False,
                "automatic_execution_allowed": False,
                "cold_archive_started": False,
                "source_evidence_copied": False,
            },
        }

    def claim_execution(
        self,
        *,
        asset_key: str,
        execution_kind: str,
        evidence_payload: dict[str, Any],
        requested_by: str,
    ) -> dict[str, Any]:
        fingerprint = canonical_fingerprint(evidence_payload)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            asset = connection.execute(
                """
                select id, lifecycle_status, automatic_schedule_allowed
                from research_asset
                where asset_key=%s
                order by updated_at desc
                limit 1
                """,
                (asset_key,),
            ).fetchone()
            if asset is None:
                raise ResearchAssetGovernanceError("研究资产尚未登记")
            lifecycle_status = str(asset["lifecycle_status"])
            if lifecycle_status in FROZEN_LIFECYCLE_STATUSES:
                raise ResearchAssetGovernanceError(
                    f"研究资产处于{lifecycle_status}状态，自动调度已冻结"
                )
            existing = connection.execute(
                """
                select id, claim_status, source_execution_id,
                       claimed_at, completed_at
                from research_execution_claim
                where asset_id=%s and execution_kind=%s
                  and evidence_fingerprint=%s
                """,
                (asset["id"], execution_kind, fingerprint),
            ).fetchone()
            if existing:
                return {
                    "claimed": False,
                    "reused": True,
                    "claim_id": str(existing["id"]),
                    "claim_status": existing["claim_status"],
                    "evidence_fingerprint": fingerprint,
                    "reason": "identical_evidence_already_claimed",
                }
            claim_id = uuid4()
            connection.execute(
                """
                insert into research_execution_claim(
                    id, asset_id, execution_kind, evidence_fingerprint,
                    claim_status, requested_by
                ) values (%s, %s, %s, %s, 'claimed', %s)
                """,
                (
                    claim_id,
                    asset["id"],
                    execution_kind,
                    fingerprint,
                    requested_by,
                ),
            )
            connection.commit()
            return {
                "claimed": True,
                "reused": False,
                "claim_id": str(claim_id),
                "claim_status": "claimed",
                "evidence_fingerprint": fingerprint,
                "reason": "new_evidence_claim",
            }

    def complete_claim(
        self,
        *,
        claim_id: UUID,
        status: Literal["succeeded", "failed"],
        source_execution_id: str | None,
    ) -> None:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            updated = connection.execute(
                """
                update research_execution_claim
                set claim_status=%s, source_execution_id=%s,
                    completed_at=clock_timestamp()
                where id=%s and claim_status in ('claimed', 'queued', 'running')
                returning id
                """,
                (status, source_execution_id, claim_id),
            ).fetchone()
            if updated is None:
                raise ResearchAssetGovernanceError("执行声明不存在或已经结束")
            connection.commit()

    def automatic_program_allowed(self, asset_key: str) -> tuple[bool, str]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            asset = connection.execute(
                """
                select lifecycle_status, automatic_schedule_allowed
                from research_asset
                where asset_key=%s
                order by updated_at desc limit 1
                """,
                (asset_key,),
            ).fetchone()
        if asset is None:
            return False, "research_program_not_registered"
        lifecycle = str(asset["lifecycle_status"])
        if lifecycle in FROZEN_LIFECYCLE_STATUSES:
            return False, f"research_program_{lifecycle}"
        if not asset["automatic_schedule_allowed"]:
            return False, "automatic_schedule_disabled"
        return True, "automatic_schedule_allowed"
