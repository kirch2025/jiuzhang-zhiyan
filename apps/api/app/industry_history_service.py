from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .data_sources.base import RawRow
from .data_sources.tushare import TushareAdapter
from .data_sync import FoundationSyncService
from .database import open_database
from .migrations import apply_migrations

CLASSIFICATION_SOURCE = "SW2021"
SOURCE = "tushare"
SOURCE_VERSION = "tushare-pro-sw2021-history-v1"
PROVIDER_ROW_LIMIT = 2000


class IndustryHistorySyncError(RuntimeError):
    """Raised when historical industry evidence is incomplete or invalid."""


class IndustryHistorySyncService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        tushare: TushareAdapter | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.tushare = tushare

    def sync(self) -> dict[str, Any]:
        job_id = uuid4()
        batch_id = uuid4()
        parameters = {
            "classification_source": CLASSIFICATION_SOURCE,
            "levels": ["L1"],
            "member_partitions": ["current", "historical"],
            "interval_semantics": "[valid_from, valid_to_exclusive)",
            "source_version": SOURCE_VERSION,
        }
        with open_database(self.store) as connection:
            apply_migrations(connection)
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters, started_at)
                values (%s, 'industry_history', 'running', %s, now())
                """,
                (job_id, Jsonb(parameters)),
            )
            connection.execute(
                """
                insert into data_batch(
                    id, job_id, source, dataset, mode, status
                ) values (
                    %s, %s, %s, 'security_industry_membership',
                    'full_history_partitioned_by_l1', 'running'
                )
                """,
                (batch_id, job_id, SOURCE),
            )
            connection.commit()

        client = self.tushare or self._tushare_client()
        try:
            classifications = client.fetch_sw_industry_classification(
                level="L1", classification_source=CLASSIFICATION_SOURCE
            )
            l1_codes = sorted(
                {
                    str(row.get("index_code") or "").strip()
                    for row in classifications
                    if row.get("index_code")
                }
            )
            if not l1_codes:
                raise IndustryHistorySyncError("SW2021 L1 classification is empty")

            members: list[RawRow] = []
            partition_counts: dict[str, int] = {}
            for l1_code in l1_codes:
                for is_new in ("Y", "N"):
                    rows = client.fetch_sw_industry_members(l1_code, is_new=is_new)
                    if len(rows) >= PROVIDER_ROW_LIMIT:
                        raise IndustryHistorySyncError(
                            f"Potential provider truncation: {l1_code}/{is_new} "
                            f"returned {len(rows)} rows"
                        )
                    partition_counts[f"{l1_code}:{is_new}"] = len(rows)
                    members.extend(rows)

            result = self._persist(
                job_id,
                batch_id,
                classifications,
                members,
                partition_counts,
            )
            return {"job_id": job_id, "batch_id": batch_id, **result}
        except Exception as exc:
            self._mark_failed(job_id, batch_id, exc)
            raise

    def latest(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select id, status, result, error_message, completed_at
                from sync_job
                where job_type='industry_history'
                order by requested_at desc
                limit 1
                """
            ).fetchone()
            if row is None:
                return {"status": "unavailable"}
            batch_row = connection.execute(
                """
                select id from data_batch
                where job_id=%s and dataset='security_industry_membership'
                order by started_at desc limit 1
                """,
                (row["id"],),
            ).fetchone()
            if batch_row is None:
                raise IndustryHistorySyncError("Industry history batch is missing")
            batch_id = batch_row["id"]
            unmapped = connection.execute(
                """
                select raw.payload->>'ts_code' as source_ts_code,
                       count(*)::integer as row_count
                from raw_data_record raw
                where raw.batch_id=%s
                  and raw.payload->>'record_type'='membership'
                  and not exists (
                      select 1 from security_master security
                      where security.ts_code=raw.payload->>'ts_code'
                  )
                  and not exists (
                      select 1 from security_code_alias alias
                      where alias.alias_code=raw.payload->>'ts_code'
                  )
                group by raw.payload->>'ts_code'
                order by row_count desc, source_ts_code
                limit 25
                """,
                (batch_id,),
            ).fetchall()
            overlaps = connection.execute(
                """
                select left_membership.ts_code,
                       left_membership.l1_code as left_l1_code,
                       left_membership.valid_from as left_valid_from,
                       left_membership.valid_to_exclusive as left_valid_to,
                       right_membership.l1_code as right_l1_code,
                       right_membership.valid_from as right_valid_from,
                       right_membership.valid_to_exclusive as right_valid_to
                from security_industry_membership left_membership
                join security_industry_membership right_membership
                  on right_membership.classification_source=
                     left_membership.classification_source
                 and right_membership.ts_code=left_membership.ts_code
                 and (right_membership.l1_code, right_membership.valid_from) >
                     (left_membership.l1_code, left_membership.valid_from)
                 and left_membership.valid_from <
                     coalesce(right_membership.valid_to_exclusive, 'infinity'::date)
                 and right_membership.valid_from <
                     coalesce(left_membership.valid_to_exclusive, 'infinity'::date)
                where left_membership.classification_source=%s
                order by left_membership.ts_code
                limit 25
                """,
                (CLASSIFICATION_SOURCE,),
            ).fetchall()
        return dict(row) | {
            "batch_id": batch_id,
            "unmapped_source_codes": [dict(item) for item in unmapped],
            "overlap_examples": [dict(item) for item in overlaps],
        }

    def _persist(
        self,
        job_id: UUID,
        batch_id: UUID,
        classifications: list[RawRow],
        source_members: list[RawRow],
        partition_counts: dict[str, int],
    ) -> dict[str, Any]:
        raw_rows = [
            {"record_type": "classification", **row} for row in classifications
        ] + [{"record_type": "membership", **row} for row in source_members]
        with open_database(self.store) as connection:
            known = {
                str(row["ts_code"])
                for row in connection.execute(
                    "select ts_code from security_master"
                ).fetchall()
            }
            aliases = {
                str(row["alias_code"]): str(row["canonical_ts_code"])
                for row in connection.execute(
                    """
                    select distinct on (alias_code) alias_code, canonical_ts_code
                    from security_code_alias
                    order by alias_code, valid_from desc nulls last
                    """
                ).fetchall()
            }
            normalized, rejected = self._normalize_members(
                source_members, known, aliases, batch_id
            )

            raw_values = []
            for row in raw_rows:
                payload = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)
                natural_key = "|".join(
                    str(row.get(key) or "")
                    for key in (
                        "record_type",
                        "index_code",
                        "l1_code",
                        "ts_code",
                        "in_date",
                        "out_date",
                        "is_new",
                    )
                )
                raw_values.append(
                    (
                        batch_id,
                        SOURCE,
                        "security_industry_membership",
                        natural_key,
                        Jsonb(row),
                        hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                    )
                )
            with connection.cursor() as cursor:
                cursor.executemany(
                    """
                    insert into raw_data_record(
                        batch_id, source, dataset, natural_key, payload, checksum
                    ) values (%s, %s, %s, %s, %s, %s)
                    """,
                    raw_values,
                )
                cursor.executemany(
                    """
                    insert into industry_classification(
                        classification_source, index_code, industry_name,
                        parent_code, level, industry_code, is_published,
                        source, source_batch_id
                    ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    on conflict (classification_source, index_code) do update set
                        industry_name=excluded.industry_name,
                        parent_code=excluded.parent_code,
                        level=excluded.level,
                        industry_code=excluded.industry_code,
                        is_published=excluded.is_published,
                        source=excluded.source,
                        source_batch_id=excluded.source_batch_id,
                        updated_at=now()
                    """,
                    [
                        (
                            CLASSIFICATION_SOURCE,
                            str(row.get("index_code") or "").strip(),
                            str(row.get("industry_name") or "").strip(),
                            self._optional_text(row.get("parent_code")),
                            str(row.get("level") or "L1").strip(),
                            self._optional_text(row.get("industry_code")),
                            str(row.get("is_pub") or "1") not in {"0", "N"},
                            SOURCE,
                            batch_id,
                        )
                        for row in classifications
                        if row.get("index_code") and row.get("industry_name")
                    ],
                )
                cursor.executemany(
                    """
                    insert into security_industry_membership(
                        classification_source, ts_code, l1_code, l1_name,
                        l2_code, l2_name, l3_code, l3_name,
                        valid_from, valid_to_exclusive, provider_is_new,
                        source, source_batch_id, metadata
                    ) values (
                        %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s
                    )
                    on conflict (
                        classification_source, ts_code, l1_code, valid_from
                    ) do update set
                        l1_name=excluded.l1_name,
                        l2_code=excluded.l2_code,
                        l2_name=excluded.l2_name,
                        l3_code=excluded.l3_code,
                        l3_name=excluded.l3_name,
                        valid_to_exclusive=excluded.valid_to_exclusive,
                        provider_is_new=excluded.provider_is_new,
                        source=excluded.source,
                        source_batch_id=excluded.source_batch_id,
                        metadata=excluded.metadata,
                        updated_at=now()
                    """,
                    normalized,
                )

            overlap_row = connection.execute(
                    """
                    select count(*) as count
                    from security_industry_membership left_membership
                    join security_industry_membership right_membership
                      on right_membership.classification_source=
                         left_membership.classification_source
                     and right_membership.ts_code=left_membership.ts_code
                     and (right_membership.l1_code, right_membership.valid_from) >
                         (left_membership.l1_code, left_membership.valid_from)
                     and left_membership.valid_from <
                         coalesce(right_membership.valid_to_exclusive, 'infinity'::date)
                     and right_membership.valid_from <
                         coalesce(left_membership.valid_to_exclusive, 'infinity'::date)
                    where left_membership.classification_source=%s
                    """,
                    (CLASSIFICATION_SOURCE,),
                ).fetchone()
            if overlap_row is None:
                raise IndustryHistorySyncError("Industry overlap audit returned no row")
            overlap_count = int(overlap_row["count"])
            status = "succeeded" if rejected == 0 and overlap_count == 0 else "partial"
            result = {
                "status": status,
                "classification_source": CLASSIFICATION_SOURCE,
                "request_count": 1 + len(partition_counts),
                "classification_count": len(classifications),
                "raw_membership_count": len(source_members),
                "accepted_membership_count": len(normalized),
                "rejected_membership_count": rejected,
                "overlap_count": overlap_count,
                "partition_counts": partition_counts,
                "interval_semantics": "[valid_from, valid_to_exclusive)",
            }
            connection.execute(
                """
                update data_batch
                set status=%s, row_count=%s, accepted_count=%s,
                    rejected_count=%s, metadata=%s, completed_at=now()
                where id=%s
                """,
                (
                    status,
                    len(raw_rows),
                    len(normalized),
                    rejected,
                    Jsonb(result),
                    batch_id,
                ),
            )
            connection.execute(
                """
                update sync_job
                set status=%s, result=%s, completed_at=now()
                where id=%s
                """,
                (status, Jsonb(result), job_id),
            )
            connection.commit()
        return result

    @classmethod
    def _normalize_members(
        cls,
        rows: list[RawRow],
        known: set[str],
        aliases: dict[str, str],
        batch_id: UUID,
    ) -> tuple[list[tuple[Any, ...]], int]:
        normalized: dict[tuple[str, str, date], tuple[Any, ...]] = {}
        rejected = 0
        for row in rows:
            source_code = str(row.get("ts_code") or "").strip()
            ts_code = aliases.get(source_code, source_code)
            l1_code = str(row.get("l1_code") or "").strip()
            l1_name = str(row.get("l1_name") or "").strip()
            valid_from = cls._parse_date(row.get("in_date"))
            valid_to = cls._parse_date(row.get("out_date"))
            if (
                ts_code not in known
                or not l1_code
                or not l1_name
                or valid_from is None
                or (valid_to is not None and valid_to <= valid_from)
            ):
                rejected += 1
                continue
            key = (ts_code, l1_code, valid_from)
            normalized[key] = (
                CLASSIFICATION_SOURCE,
                ts_code,
                l1_code,
                l1_name,
                cls._optional_text(row.get("l2_code")),
                cls._optional_text(row.get("l2_name")),
                cls._optional_text(row.get("l3_code")),
                cls._optional_text(row.get("l3_name")),
                valid_from,
                valid_to,
                str(row.get("is_new") or "N").upper() == "Y",
                SOURCE,
                batch_id,
                Jsonb({"source_ts_code": source_code, "source_version": SOURCE_VERSION}),
            )
        return list(normalized.values()), rejected

    @staticmethod
    def _parse_date(value: Any) -> date | None:
        text = str(value or "").strip().replace("-", "")
        if len(text) != 8 or not text.isdigit():
            return None
        try:
            return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
        except ValueError:
            return None

    @staticmethod
    def _optional_text(value: Any) -> str | None:
        text = str(value or "").strip()
        return text or None

    def _tushare_client(self) -> TushareAdapter:
        config = self.store.raw_data_sources()
        if config is None or not config.get("tushare_token"):
            raise IndustryHistorySyncError("Tushare credential is not configured")
        _, _, client, _ = FoundationSyncService._source_clients(
            config, tushare_interval=0.16
        )
        return client

    def _mark_failed(self, job_id: UUID, batch_id: UUID, exc: Exception) -> None:
        message = f"{type(exc).__name__}: {str(exc)[:800]}"
        with open_database(self.store) as connection:
            connection.execute(
                """
                update data_batch
                set status='failed', error_message=%s, completed_at=now()
                where id=%s and status='running'
                """,
                (message, batch_id),
            )
            connection.execute(
                """
                update sync_job
                set status='failed', error_message=%s, completed_at=now()
                where id=%s
                """,
                (message, job_id),
            )
            connection.commit()
