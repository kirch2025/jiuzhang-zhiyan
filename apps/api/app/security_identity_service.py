from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .data_quality import TS_CODE_PATTERN, normalize_security
from .data_repository import DataRepository
from .data_sources.tushare import TushareAdapter
from .data_sync import FoundationSyncService
from .database import open_database
from .migrations import apply_migrations


class SecurityIdentitySyncError(RuntimeError):
    """Raised when authoritative security identity evidence cannot be persisted."""


class SecurityIdentitySyncService:
    """Synchronize provider-backed security masters and code aliases only."""

    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        tushare: TushareAdapter | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.tushare = tushare

    def sync_bse_mapping(self) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            job_id = repository.create_job(
                "security_identity",
                {
                    "provider_api": "bse_mapping",
                    "mode": "authoritative_code_mapping",
                    "identity_bounds": "unspecified_by_provider",
                },
            )
            repository.mark_job_running(job_id)

        batch_id = None
        try:
            tushare = self.tushare or self._tushare_client()
            mappings = tushare.fetch_bse_code_mapping()
            if not mappings:
                raise SecurityIdentitySyncError("Tushare bse_mapping returned no rows")
            current_codes = {
                str(row.get("n_code") or "").strip()
                for row in mappings
                if row.get("n_code")
            }
            master_rows = [
                row
                for row in tushare.fetch_security_master()
                if str(row.get("ts_code") or "").strip() in current_codes
            ]

            with open_database(self.store) as connection:
                repository = DataRepository(connection)
                batch_id = repository.create_batch(
                    job_id=job_id,
                    source="tushare",
                    dataset="security_identity",
                    mode="authoritative_code_mapping",
                )
                repository.store_raw_rows(
                    batch_id,
                    "tushare",
                    "bse_code_mapping",
                    mappings,
                    ("o_code", "n_code"),
                )
                repository.store_raw_rows(
                    batch_id,
                    "tushare",
                    "security_master_mapping_scope",
                    master_rows,
                    ("ts_code",),
                )

                normalized_rows: list[dict[str, Any]] = []
                for row in master_rows:
                    normalized = normalize_security(row)
                    repository.store_quality_issues(
                        batch_id,
                        "security_master_mapping_scope",
                        str(row.get("ts_code") or ""),
                        normalized.issues,
                    )
                    if normalized.row is not None:
                        normalized_rows.append(normalized.row)
                repository.upsert_securities(normalized_rows, "tushare", batch_id)

                persisted_codes = repository.existing_security_codes(
                    sorted(current_codes)
                )
                valid_mappings = [
                    row
                    for row in mappings
                    if self._valid_mapping(row, persisted_codes)
                ]
                with connection.cursor() as cursor:
                    cursor.executemany(
                        """
                        insert into security_code_alias(
                            alias_code, canonical_ts_code, valid_from, valid_to,
                            source, source_batch_id, metadata
                        ) values (
                            %(alias_code)s, %(canonical_ts_code)s, null, null,
                            'tushare', %(source_batch_id)s, %(metadata)s
                        )
                        on conflict (alias_code, canonical_ts_code) do update set
                            source=excluded.source,
                            source_batch_id=excluded.source_batch_id,
                            metadata=excluded.metadata
                        """,
                        [
                            {
                                "alias_code": str(row["o_code"]).strip(),
                                "canonical_ts_code": str(row["n_code"]).strip(),
                                "source_batch_id": batch_id,
                                "metadata": Jsonb(
                                    {
                                        "mapping_kind": "bse_code_change",
                                        "provider_api": "bse_mapping",
                                        "provider_list_date": row.get("list_date"),
                                        "validity_note": (
                                            "Provider does not publish identity validity "
                                            "bounds; alias is used for issuer identity only."
                                        ),
                                    }
                                ),
                            }
                            for row in valid_mappings
                        ],
                    )

                rejected_count = len(mappings) - len(valid_mappings)
                status = "partial" if rejected_count else "succeeded"
                result = {
                    "mapping_row_count": len(mappings),
                    "canonical_master_row_count": len(normalized_rows),
                    "alias_upsert_count": len(valid_mappings),
                    "rejected_mapping_count": rejected_count,
                    "validity_bounds": "unspecified_by_provider",
                }
                repository.complete_batch(
                    batch_id,
                    status=status,
                    row_count=len(mappings) + len(master_rows),
                    accepted_count=len(valid_mappings),
                    rejected_count=rejected_count,
                    metadata=result,
                )
                repository.complete_job(job_id, status, result)
            return {"status": status, "job_id": job_id, "batch_id": batch_id, **result}
        except Exception as exc:
            with open_database(self.store) as connection:
                repository = DataRepository(connection)
                if batch_id is not None:
                    repository.complete_batch(
                        batch_id,
                        status="failed",
                        row_count=0,
                        accepted_count=0,
                        rejected_count=0,
                        error_message=str(exc)[:1000],
                    )
                repository.complete_job(
                    job_id,
                    "failed",
                    error_message=str(exc)[:1000],
                )
            raise

    @staticmethod
    def _valid_mapping(row: dict[str, Any], persisted_codes: set[str]) -> bool:
        old_code = str(row.get("o_code") or "").strip()
        new_code = str(row.get("n_code") or "").strip()
        return bool(
            TS_CODE_PATTERN.fullmatch(old_code)
            and TS_CODE_PATTERN.fullmatch(new_code)
            and new_code in persisted_codes
        )

    def _tushare_client(self) -> TushareAdapter:
        config = self.store.raw_data_sources()
        if config is None or not config.get("tushare_token"):
            raise SecurityIdentitySyncError("Tushare credential is not configured")
        _, _, tushare, _ = FoundationSyncService._source_clients(
            config,
            tushare_interval=0.16,
        )
        return tushare
