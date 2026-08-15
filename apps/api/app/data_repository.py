import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .data_quality import QualityIssue
from .persistence import governed_json_value as _json_safe
from .sync_job_repository import SyncJobRepository

QUARANTINED_SUPPLIER_REASONS = frozenset(
    {
        "SUPPLIER_IDENTIFIER_ANOMALY_QUARANTINED",
        "SUPPLIER_MEMBERSHIP_ANOMALY_QUARANTINED",
        "SUPPLIER_SHAREHOLDER_COUNT_MISSING",
    }
)


def quality_issue_disposition(
    dataset: str,
    natural_key: str,
    issue: QualityIssue,
) -> tuple[str, str | None]:
    ts_code = str(issue.details.get("ts_code") or natural_key.split("|", 1)[0])
    if ts_code.endswith(".BJ"):
        return "out_of_scope", "PHASE1_EXCLUDES_BSE_NEEQ"
    if issue.rule_code == "SECURITY_NOT_FOUND" and (
        ts_code.startswith("900")
        and ts_code.endswith(".SH")
        or ts_code.startswith("200")
        and ts_code.endswith(".SZ")
    ):
        return "out_of_scope", "PHASE1_EXCLUDES_B_SHARE"
    if issue.severity == "warning":
        return "review_required", "SOURCE_SEMANTICS_REVIEW_REQUIRED"
    if dataset == "security_margin_daily" and issue.rule_code == "NEGATIVE_MARGIN_VALUE":
        return "review_required", "SOURCE_NEGATIVE_MARGIN_SEMANTICS_REVIEW"
    missing_fields = issue.details.get("missing_fields")
    if (
        dataset == "security_shareholder_number"
        and issue.rule_code == "REQUIRED_FIELD_MISSING"
        and issue.details.get("field") == "end_date_or_holder_num"
        and (missing_fields is None or missing_fields == ["holder_num"])
    ):
        return "review_required", "SUPPLIER_SHAREHOLDER_COUNT_MISSING"
    if dataset == "market_concept_membership" and issue.rule_code == "INVALID_CONCEPT_MEMBERSHIP":
        return "review_required", "SUPPLIER_MEMBERSHIP_ANOMALY_QUARANTINED"
    if (
        dataset == "security_master"
        and issue.rule_code == "INVALID_TS_CODE"
        and ts_code.startswith("T")
    ):
        return "review_required", "SUPPLIER_IDENTIFIER_ANOMALY_QUARANTINED"
    return "action_required", None


def quality_issues_are_quarantined(
    dataset: str,
    natural_key: str,
    issues: Sequence[QualityIssue],
) -> bool:
    """Only a fully explained supplier anomaly may be non-blocking."""
    return bool(issues) and all(
        quality_issue_disposition(dataset, natural_key, issue)[1]
        in QUARANTINED_SUPPLIER_REASONS
        for issue in issues
    )


def _canonical_json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class DataRepository(SyncJobRepository):
    def intraday_timeseries_readiness(self) -> dict[str, Any]:
        summary = self.connection.execute(
            """
            with partition_stats as (
                select
                    count(*) filter (where tree.isleaf) as partition_count,
                    coalesce(sum(greatest(child.reltuples, 0)) filter (
                        where tree.isleaf
                    ), 0)::bigint as estimated_minute_rows,
                    coalesce(sum(pg_total_relation_size(tree.relid)) filter (
                        where tree.isleaf
                    ), 0)::bigint as storage_bytes,
                    coalesce(array_agg(tree.relid::regclass::text order by
                        tree.relid::regclass::text) filter (
                        where tree.isleaf
                    ), array[]::text[]) as partitions
                from pg_partition_tree('intraday_minute_bar'::regclass) tree
                join pg_class child on child.oid=tree.relid
            )
            select
                exists (
                    select 1 from pg_extension where extname='timescaledb'
                ) as timescale_installed,
                (select count(distinct ts_code)::integer
                 from intraday_subscription
                 where active_from<=now()
                   and (active_until is null or active_until>now())
                ) as active_subscription_count,
                (select max(bucket_start) from intraday_minute_bar
                 where quality_status in ('valid', 'partial')
                ) as latest_minute_at,
                (select max(trade_date) from intraday_minute_bar
                 where quality_status in ('valid', 'partial')
                ) as latest_trade_date,
                partition_stats.*
            from partition_stats
            """
        ).fetchone()
        retention = self.connection.execute(
            """
            select dataset, retain_interval::text as retain_interval,
                   downsample_target, enabled, policy_version
            from intraday_retention_policy
            order by dataset
            """
        ).fetchall()
        latest_run = self.connection.execute(
            """
            select id, source, dataset, trade_date, status,
                   requested_security_count, received_record_count,
                   written_record_count, rejected_record_count,
                   max_latency_ms, started_at, completed_at
            from intraday_ingest_run
            order by created_at desc
            limit 1
            """
        ).fetchone()
        subscription_breakdown = self.connection.execute(
            """
            select scope, count(*)::integer as subscription_count,
                   count(distinct ts_code)::integer as security_count
            from intraday_subscription
            where active_from<=now()
              and (active_until is null or active_until>now())
            group by scope
            order by min(priority), scope
            """
        ).fetchall()
        return {
            **(summary or {}),
            "subscription_breakdown": list(subscription_breakdown),
            "retention_policies": list(retention),
            "latest_run": latest_run,
        }

    def security_recent_trade_dates(self, ts_code: str, cutoff: date, limit: int) -> list[date]:
        rows = self.connection.execute(
            """
            select trade_date
            from daily_bar
            where ts_code = %s
              and trade_date <= %s
              and quality_status = 'valid'
            order by trade_date desc
            limit %s
            """,
            (ts_code, cutoff, limit),
        ).fetchall()
        return [row["trade_date"] for row in rows]

    def security_chip_cached_dates(self, ts_code: str, trade_dates: list[date]) -> set[date]:
        if not trade_dates:
            return set()
        rows = self.connection.execute(
            """
            select trade_date
            from security_chip_snapshot
            where ts_code = %s
              and trade_date = any(%s::date[])
              and (
                    status = 'ready'
                    or (status = 'unavailable' and retry_after > now())
                  )
            """,
            (ts_code, trade_dates),
        ).fetchall()
        return {row["trade_date"] for row in rows}

    def upsert_security_chip_state(
        self,
        state: Any,
        source_batch_id: UUID,
        *,
        retry_after: datetime | None = None,
    ) -> None:
        trade_date = state.trade_date or state.requested_cutoff
        self.connection.execute(
            """
            insert into security_chip_snapshot(
                ts_code, trade_date, status, requested_cutoff, source,
                availability_scope, model_estimate, algorithm_version,
                historical_low, historical_high, cost_5pct, cost_15pct,
                cost_50pct, cost_85pct, cost_95pct, weighted_average,
                winner_rate, unavailable_reason, evidence_boundary,
                source_batch_id, checked_at, retry_after
            ) values (
                %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, now(), %s
            )
            on conflict (ts_code, trade_date) do update set
                status = excluded.status,
                requested_cutoff = excluded.requested_cutoff,
                source = excluded.source,
                availability_scope = excluded.availability_scope,
                model_estimate = excluded.model_estimate,
                algorithm_version = excluded.algorithm_version,
                historical_low = excluded.historical_low,
                historical_high = excluded.historical_high,
                cost_5pct = excluded.cost_5pct,
                cost_15pct = excluded.cost_15pct,
                cost_50pct = excluded.cost_50pct,
                cost_85pct = excluded.cost_85pct,
                cost_95pct = excluded.cost_95pct,
                weighted_average = excluded.weighted_average,
                winner_rate = excluded.winner_rate,
                unavailable_reason = excluded.unavailable_reason,
                evidence_boundary = excluded.evidence_boundary,
                source_batch_id = excluded.source_batch_id,
                checked_at = now(),
                retry_after = excluded.retry_after
            """,
            (
                state.ts_code,
                trade_date,
                state.status,
                state.requested_cutoff,
                state.source,
                state.availability_scope,
                state.model_estimate,
                state.algorithm_version,
                state.historical_low,
                state.historical_high,
                state.cost_5pct,
                state.cost_15pct,
                state.cost_50pct,
                state.cost_85pct,
                state.cost_95pct,
                state.weighted_average,
                state.winner_rate,
                state.unavailable_reason,
                state.evidence_boundary,
                source_batch_id,
                retry_after,
            ),
        )
        self.connection.execute(
            "delete from security_chip_distribution_point where ts_code = %s and trade_date = %s",
            (state.ts_code, trade_date),
        )
        for point in state.distribution:
            self.connection.execute(
                """
                insert into security_chip_distribution_point(
                    ts_code, trade_date, price, percent, source_batch_id
                ) values (%s, %s, %s, %s, %s)
                """,
                (state.ts_code, trade_date, point.price, point.percent, source_batch_id),
            )

    def security_chip_history_rows(
        self,
        ts_code: str,
        trade_dates: list[date],
    ) -> list[dict[str, Any]]:
        if not trade_dates:
            return []
        summaries = self.connection.execute(
            """
            select *
            from security_chip_snapshot
            where ts_code = %s and trade_date = any(%s::date[])
            order by trade_date
            """,
            (ts_code, trade_dates),
        ).fetchall()
        points = self.connection.execute(
            """
            select ts_code, trade_date, price, percent
            from security_chip_distribution_point
            where ts_code = %s and trade_date = any(%s::date[])
            order by trade_date, price desc
            """,
            (ts_code, trade_dates),
        ).fetchall()
        by_date: dict[date, list[dict[str, Any]]] = {}
        for point in points:
            by_date.setdefault(point["trade_date"], []).append(point)
        return [
            {**summary, "distribution": by_date.get(summary["trade_date"], [])}
            for summary in summaries
        ]

    def foundation_sync_automation_state(
        self,
        trade_date: date,
    ) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                count(*) filter (
                    where status in ('queued', 'running')
                ) as active_count,
                coalesce(bool_or(
                    status = 'succeeded'
                    and coalesce(
                        result->>'daily_trade_date',
                        parameters->>'daily_trade_date'
                    ) = %s
                ), false) as target_succeeded,
                count(*) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->>'daily_trade_date' = %s
                ) as automatic_attempt_count,
                max(completed_at) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->>'daily_trade_date' = %s
                ) as last_automatic_completed_at
            from sync_job
            where job_type = 'foundation_sync'
            """,
            (
                trade_date.isoformat(),
                trade_date.isoformat(),
                trade_date.isoformat(),
            ),
        ).fetchone()
        return row or {
            "active_count": 0,
            "target_succeeded": False,
            "automatic_attempt_count": 0,
            "last_automatic_completed_at": None,
        }

    def dragon_tiger_automation_state(
        self,
        trade_date: date,
    ) -> dict[str, Any]:
        trade_date_text = trade_date.isoformat()
        row = self.connection.execute(
            """
            select
                count(*) filter (
                    where status in ('queued', 'running')
                      and parameters->'datasets' ? 'dragon_tiger'
                      and parameters->>'end_date' = %s
                ) as active_count,
                count(*) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->'datasets' ? 'dragon_tiger'
                      and parameters->>'end_date' = %s
                ) as automatic_attempt_count,
                max(completed_at) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->'datasets' ? 'dragon_tiger'
                      and parameters->>'end_date' = %s
                ) as last_automatic_completed_at
            from sync_job
            where job_type = 'market_evidence_sync'
            """,
            (trade_date_text, trade_date_text, trade_date_text),
        ).fetchone() or {}
        coverage = self.connection.execute(
            """
            select
                exists(
                    select 1 from security_dragon_tiger_daily
                    where trade_date=%s and quality_status='valid'
                ) as daily_ready,
                exists(
                    select 1 from security_dragon_tiger_seat
                    where trade_date=%s and quality_status='valid'
                ) as seat_ready
            """,
            (trade_date, trade_date),
        ).fetchone() or {}
        return {
            "active_count": int(row.get("active_count") or 0),
            "target_succeeded": bool(
                coverage.get("daily_ready") and coverage.get("seat_ready")
            ),
            "automatic_attempt_count": int(
                row.get("automatic_attempt_count") or 0
            ),
            "last_automatic_completed_at": row.get(
                "last_automatic_completed_at"
            ),
        }

    def cross_asset_reference_automation_state(
        self,
        observed_on: date,
    ) -> dict[str, Any]:
        observed_on_text = observed_on.isoformat()
        row = self.connection.execute(
            """
            select
                count(*) filter (
                    where status in ('queued', 'running')
                      and parameters->'datasets' ? 'cross_asset_phase2'
                      and parameters->>'end_date' = %s
                ) as active_count,
                count(*) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->'datasets' ? 'cross_asset_phase2'
                      and parameters->>'end_date' = %s
                ) as automatic_attempt_count,
                max(completed_at) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->'datasets' ? 'cross_asset_phase2'
                      and parameters->>'end_date' = %s
                ) as last_automatic_completed_at
            from sync_job
            where job_type='market_evidence_sync'
            """,
            (observed_on_text, observed_on_text, observed_on_text),
        ).fetchone() or {}
        observation = self.connection.execute(
            """
            select status, hard_violation_count
            from cross_asset_reference_observation
            where observed_on=%s
            """,
            (observed_on,),
        ).fetchone() or {}
        return {
            "active_count": int(row.get("active_count") or 0),
            "target_succeeded": bool(
                observation.get("status") == "succeeded"
                and int(observation.get("hard_violation_count") or 0) == 0
            ),
            "automatic_attempt_count": int(
                row.get("automatic_attempt_count") or 0
            ),
            "last_automatic_completed_at": row.get(
                "last_automatic_completed_at"
            ),
        }

    def market_evidence_automation_state(
        self,
        target_date: date,
        datasets: Sequence[str],
    ) -> dict[str, Any]:
        """Return bounded scheduler evidence for one exact dataset bundle/date."""
        target_text = target_date.isoformat()
        dataset_filter = Jsonb(datasets)
        row = self.connection.execute(
            """
            select
                count(*) filter (
                    where status in ('queued', 'running')
                      and parameters->'datasets' @> %s::jsonb
                      and parameters->>'end_date' = %s
                ) as active_count,
                coalesce(bool_or(
                    status = 'succeeded'
                    and parameters->'datasets' @> %s::jsonb
                    and parameters->>'end_date' = %s
                ), false) as target_succeeded,
                count(*) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->'datasets' @> %s::jsonb
                      and parameters->>'end_date' = %s
                ) as automatic_attempt_count,
                max(completed_at) filter (
                    where parameters->>'trigger' = 'automatic'
                      and parameters->'datasets' @> %s::jsonb
                      and parameters->>'end_date' = %s
                ) as last_automatic_completed_at
            from sync_job
            where job_type='market_evidence_sync'
            """,
            (
                dataset_filter,
                target_text,
                dataset_filter,
                target_text,
                dataset_filter,
                target_text,
                dataset_filter,
                target_text,
            ),
        ).fetchone() or {}
        job_succeeded = bool(row.get("target_succeeded"))
        rows_ready = self.market_evidence_rows_ready(target_date, datasets)
        return {
            "active_count": int(row.get("active_count") or 0),
            # A green job is not enough: the exact target-day rows must exist.
            # This prevents the scheduler from treating an empty supplier response
            # as completed and skipping the bounded retry window.
            "target_succeeded": job_succeeded and rows_ready,
            "automatic_attempt_count": int(
                row.get("automatic_attempt_count") or 0
            ),
            "last_automatic_completed_at": row.get(
                "last_automatic_completed_at"
            ),
        }

    def market_evidence_rows_ready(
        self,
        target_date: date,
        datasets: Sequence[str],
    ) -> bool:
        """Verify row-level completion for exact-date evidence datasets.

        Dataset bundles without an exact daily-table contract continue to rely on
        their job result.  The daily post-close datasets below must have at least
        one valid target-day row before automation can report completion.
        """

        required = set(datasets).intersection(
            {
                "moneyflow",
                "industry_moneyflow",
                "concept_moneyflow",
                "margin_detail",
                "dragon_tiger",
            }
        )
        if not required:
            return True
        coverage = self.connection.execute(
            """
            select
                exists(
                    select 1 from security_moneyflow_daily
                    where trade_date=%s and quality_status='valid'
                ) as moneyflow_ready,
                exists(
                    select 1 from market_industry_moneyflow_daily
                    where trade_date=%s and quality_status='valid'
                ) as industry_moneyflow_ready,
                exists(
                    select 1 from market_concept_moneyflow_daily
                    where trade_date=%s and quality_status='valid'
                ) as concept_moneyflow_ready,
                exists(
                    select 1 from security_margin_daily
                    where trade_date=%s and quality_status='valid'
                ) as margin_detail_ready,
                exists(
                    select 1 from security_dragon_tiger_daily
                    where trade_date=%s and quality_status='valid'
                ) and exists(
                    select 1 from security_dragon_tiger_seat
                    where trade_date=%s and quality_status='valid'
                ) as dragon_tiger_ready
            """,
            (
                target_date,
                target_date,
                target_date,
                target_date,
                target_date,
                target_date,
            ),
        ).fetchone() or {}
        return all(bool(coverage.get(f"{dataset}_ready")) for dataset in required)

    def latest_daily_trade_date(self) -> date | None:
        """Return the newest authoritative daily-bar date available to dependants."""
        row = self.connection.execute(
            "select max(trade_date) as trade_date from daily_bar"
        ).fetchone() or {}
        value = row.get("trade_date")
        return value if isinstance(value, date) else None

    def record_cross_asset_reference_observation(
        self,
        *,
        observed_on: date,
        job_id: UUID,
        summaries: list[dict[str, Any]],
    ) -> None:
        expected = {
            "futures_contract_profile",
            "hk_security_profile",
            "fx_instrument_profile",
        }
        phase2 = {
            str(item.get("dataset")): item
            for item in summaries
            if str(item.get("dataset")) in expected
        }
        if not phase2:
            return

        futures = self.connection.execute(
            """
            select count(*)::integer as history_count,
                   count(*) filter (
                       where (list_date is null or list_date<=%s)
                         and (delist_date is null or delist_date>=%s)
                   )::integer as active_count,
                   md5(coalesce(string_agg(ts_code, ',' order by ts_code), '')) as hash
            from futures_contract_profile
            where observed_on=%s and quality_status='valid'
            """,
            (observed_on, observed_on, observed_on),
        ).fetchone() or {}
        hk = self.connection.execute(
            """
            select count(*)::integer as listed_count,
                   md5(coalesce(string_agg(ts_code, ',' order by ts_code), '')) as hash
            from hk_security_profile
            where observed_on=%s and quality_status='valid' and list_status='L'
            """,
            (observed_on,),
        ).fetchone() or {}
        fx = self.connection.execute(
            """
            select count(*)::integer as instrument_count,
                   md5(coalesce(string_agg(ts_code, ',' order by ts_code), '')) as hash
            from fx_instrument_profile
            where observed_on=%s and quality_status='valid'
            """,
            (observed_on,),
        ).fetchone() or {}

        def categories(table: str, field: str, extra: str = "") -> dict[str, int]:
            rows = self.connection.execute(
                f"""
                select {field} as name, count(*)::integer as count
                from {table}
                where observed_on=%s and quality_status='valid' {extra}
                group by {field} order by {field}
                """,  # noqa: S608 - identifiers are fixed internal literals
                (observed_on,),
            ).fetchall()
            return {str(row["name"] or "未分类"): int(row["count"]) for row in rows}

        futures_exchanges = categories("futures_contract_profile", "exchange")
        hk_markets = categories(
            "hk_security_profile", "market", "and list_status='L'"
        )
        fx_classes = categories("fx_instrument_profile", "classification")
        current_counts = {
            "futures": int(futures.get("active_count") or 0),
            "hk": int(hk.get("listed_count") or 0),
            "fx": int(fx.get("instrument_count") or 0),
        }
        previous = self.connection.execute(
            """
            select futures_active_count, hk_listed_count, fx_instrument_count
            from cross_asset_reference_observation
            where observed_on<%s order by observed_on desc limit 1
            """,
            (observed_on,),
        ).fetchone()

        def change_ratio(current: int, prior: Any) -> Decimal | None:
            if prior is None:
                return None
            prior_count = int(prior)
            return Decimal(abs(current - prior_count)) / Decimal(max(1, prior_count))

        changes = {
            "futures": change_ratio(
                current_counts["futures"],
                previous.get("futures_active_count") if previous else None,
            ),
            "hk": change_ratio(
                current_counts["hk"],
                previous.get("hk_listed_count") if previous else None,
            ),
            "fx": change_ratio(
                current_counts["fx"],
                previous.get("fx_instrument_count") if previous else None,
            ),
        }
        rejected_count = sum(int(item.get("rejected_count") or 0) for item in phase2.values())
        issue_codes: list[str] = []
        if set(phase2) != expected or any(
            item.get("status") != "succeeded" for item in phase2.values()
        ):
            issue_codes.append("DATASET_NOT_SUCCEEDED")
        if rejected_count:
            issue_codes.append("REJECTED_RECORDS_PRESENT")
        if len(futures_exchanges) != 6:
            issue_codes.append("FUTURES_EXCHANGE_COVERAGE_INCOMPLETE")
        if any(value <= 0 for value in current_counts.values()):
            issue_codes.append("REFERENCE_UNIVERSE_EMPTY")
        if changes["futures"] is not None and changes["futures"] > Decimal("0.35"):
            issue_codes.append("FUTURES_ACTIVE_COUNT_ABRUPT_CHANGE")
        if changes["hk"] is not None and changes["hk"] > Decimal("0.05"):
            issue_codes.append("HK_LISTED_COUNT_ABRUPT_CHANGE")
        if changes["fx"] is not None and changes["fx"] > Decimal("0.20"):
            issue_codes.append("FX_INSTRUMENT_COUNT_ABRUPT_CHANGE")
        status = (
            "failed"
            if "DATASET_NOT_SUCCEEDED" in issue_codes
            else "partial"
            if issue_codes
            else "succeeded"
        )
        self.connection.execute(
            """
            insert into cross_asset_reference_observation(
                observed_on, job_id, status, futures_history_count,
                futures_active_count, hk_listed_count, fx_instrument_count,
                rejected_count, hard_violation_count, futures_change_ratio,
                hk_change_ratio, fx_change_ratio, futures_exchanges, hk_markets,
                fx_classes, snapshot_hashes, issue_codes
            ) values (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            ) on conflict (observed_on) do update set
                job_id=excluded.job_id, status=excluded.status,
                futures_history_count=excluded.futures_history_count,
                futures_active_count=excluded.futures_active_count,
                hk_listed_count=excluded.hk_listed_count,
                fx_instrument_count=excluded.fx_instrument_count,
                rejected_count=excluded.rejected_count,
                hard_violation_count=excluded.hard_violation_count,
                futures_change_ratio=excluded.futures_change_ratio,
                hk_change_ratio=excluded.hk_change_ratio,
                fx_change_ratio=excluded.fx_change_ratio,
                futures_exchanges=excluded.futures_exchanges,
                hk_markets=excluded.hk_markets, fx_classes=excluded.fx_classes,
                snapshot_hashes=excluded.snapshot_hashes,
                issue_codes=excluded.issue_codes, updated_at=now()
            """,
            (
                observed_on,
                job_id,
                status,
                int(futures.get("history_count") or 0),
                current_counts["futures"],
                current_counts["hk"],
                current_counts["fx"],
                rejected_count,
                len(issue_codes),
                changes["futures"],
                changes["hk"],
                changes["fx"],
                Jsonb(futures_exchanges),
                Jsonb(hk_markets),
                Jsonb(fx_classes),
                Jsonb(
                    {
                        "futures": futures.get("hash"),
                        "hk": hk.get("hash"),
                        "fx": fx.get("hash"),
                    }
                ),
                Jsonb(issue_codes),
            ),
        )
        self.connection.commit()

    def create_batch(
        self,
        *,
        job_id: UUID,
        source: str,
        dataset: str,
        mode: str,
        requested_start: date | None = None,
        requested_end: date | None = None,
    ) -> UUID:
        batch_id = uuid4()
        self.connection.execute(
            """
            insert into data_batch(
                id, job_id, source, dataset, mode, status,
                requested_start, requested_end
            )
            values (%s, %s, %s, %s, %s, 'running', %s, %s)
            """,
            (
                batch_id,
                job_id,
                source,
                dataset,
                mode,
                requested_start,
                requested_end,
            ),
        )
        self.connection.commit()
        return batch_id

    def complete_batch(
        self,
        batch_id: UUID,
        *,
        status: str,
        row_count: int,
        accepted_count: int,
        rejected_count: int,
        metadata: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        self.connection.execute(
            """
            update data_batch
            set status = %s,
                row_count = %s,
                accepted_count = %s,
                rejected_count = %s,
                metadata = %s,
                error_message = %s,
                completed_at = now()
            where id = %s
            """,
            (
                status,
                row_count,
                accepted_count,
                rejected_count,
                Jsonb(_json_safe(metadata or {})),
                error_message,
                batch_id,
            ),
        )
        self.connection.commit()

    def update_batch_source(self, batch_id: UUID, source: str) -> None:
        self.connection.execute(
            "update data_batch set source = %s where id = %s",
            (source, batch_id),
        )
        self.connection.commit()

    def store_raw_rows(
        self,
        batch_id: UUID,
        source: str,
        dataset: str,
        rows: list[dict[str, Any]],
        key_fields: tuple[str, ...],
    ) -> None:
        values: list[tuple[Any, ...]] = []
        for row in rows:
            payload = _canonical_json(row)
            natural_key = "|".join(str(row.get(field) or "") for field in key_fields)
            values.append(
                (
                    batch_id,
                    source,
                    dataset,
                    natural_key,
                    Jsonb(_json_safe(row)),
                    hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                )
            )
        if values:
            with self.connection.cursor() as cursor:
                cursor.executemany(
                    """
                    insert into raw_data_record(
                        batch_id, source, dataset, natural_key, payload, checksum
                    )
                    values (%s, %s, %s, %s, %s, %s)
                    """,
                    values,
                )

    def store_quality_issues(
        self,
        batch_id: UUID,
        dataset: str,
        natural_key: str,
        issues: list[QualityIssue],
    ) -> None:
        if not issues:
            return
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into data_quality_issue(
                    batch_id, dataset, natural_key, rule_code, severity, details,
                    disposition, disposition_reason, disposition_at
                )
                values (%s, %s, %s, %s, %s, %s, %s, %s,
                        case when %s::text is null then null else clock_timestamp() end)
                on conflict (dataset, natural_key, rule_code)
                    where status = 'open'
                do update set
                    batch_id = excluded.batch_id,
                    severity = excluded.severity,
                    details = excluded.details,
                    disposition = excluded.disposition,
                    disposition_reason = excluded.disposition_reason,
                    disposition_at = excluded.disposition_at,
                    created_at = now()
                """,
                [
                    (
                        batch_id,
                        dataset,
                        natural_key,
                        issue.rule_code,
                        issue.severity,
                        Jsonb(_json_safe(issue.details)),
                        disposition,
                        reason,
                        reason,
                    )
                    for issue in issues
                    for disposition, reason in [
                        quality_issue_disposition(dataset, natural_key, issue)
                    ]
                ],
            )

    def upsert_securities(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._version_securities(rows, source, batch_id)
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_master(
                    ts_code, symbol, name, area, industry, market, exchange,
                    list_status, list_date, delist_date, asset_class,
                    source, source_batch_id
                )
                values (
                    %(ts_code)s, %(symbol)s, %(name)s, %(area)s, %(industry)s,
                    %(market)s, %(exchange)s, %(list_status)s, %(list_date)s,
                    %(delist_date)s, %(asset_class)s, %(source)s, %(batch_id)s
                )
                on conflict (ts_code) do update set
                    symbol = excluded.symbol,
                    name = excluded.name,
                    area = excluded.area,
                    industry = excluded.industry,
                    market = excluded.market,
                    exchange = excluded.exchange,
                    list_status = excluded.list_status,
                    list_date = excluded.list_date,
                    delist_date = excluded.delist_date,
                    asset_class = excluded.asset_class,
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )
        self.connection.execute(
            """
            update data_quality_issue
            set status = 'resolved'
            where status = 'open'
              and rule_code = 'SECURITY_NOT_FOUND'
              and details ->> 'ts_code' = any(%s)
            """,
            ([str(row["ts_code"]) for row in rows],),
        )

    def upsert_company_profiles(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_company_profile_snapshot(
                    ts_code, observed_on, company_name, legal_representative,
                    general_manager, registered_capital_wan, setup_date,
                    province, city, website, employees, main_business,
                    source, source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(observed_on)s, %(company_name)s,
                    %(legal_representative)s, %(general_manager)s,
                    %(registered_capital_wan)s, %(setup_date)s, %(province)s,
                    %(city)s, %(website)s, %(employees)s, %(main_business)s,
                    %(source)s, %(batch_id)s, 'valid'
                )
                on conflict (ts_code, observed_on) do update set
                    company_name=excluded.company_name,
                    legal_representative=excluded.legal_representative,
                    general_manager=excluded.general_manager,
                    registered_capital_wan=excluded.registered_capital_wan,
                    setup_date=excluded.setup_date,
                    province=excluded.province,
                    city=excluded.city,
                    website=excluded.website,
                    employees=excluded.employees,
                    main_business=excluded.main_business,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def _version_securities(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        ts_codes = [str(row["ts_code"]) for row in rows]
        current_rows = self.connection.execute(
            """
            select ts_code, row_hash
            from security_master_history
            where valid_to is null and ts_code = any(%s)
            """,
            (ts_codes,),
        ).fetchall()
        current_hashes = {
            str(current["ts_code"]): str(current["row_hash"]) for current in current_rows
        }
        observed_at = datetime.now(UTC)
        changed: list[dict[str, Any]] = []
        for row in rows:
            versioned_fields = {
                key: row.get(key)
                for key in (
                    "ts_code",
                    "symbol",
                    "name",
                    "area",
                    "industry",
                    "market",
                    "exchange",
                    "list_status",
                    "list_date",
                    "delist_date",
                    "asset_class",
                )
            }
            row_hash = hashlib.sha256(_canonical_json(versioned_fields).encode("utf-8")).hexdigest()
            if current_hashes.get(str(row["ts_code"])) == row_hash:
                continue
            changed.append(
                row
                | {
                    "row_hash": row_hash,
                    "source": source,
                    "batch_id": batch_id,
                    "valid_from": observed_at,
                }
            )
        if not changed:
            return
        changed_codes = [str(row["ts_code"]) for row in changed]
        self.connection.execute(
            """
            update security_master_history
            set valid_to = %s
            where valid_to is null and ts_code = any(%s)
            """,
            (observed_at, changed_codes),
        )
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_master_history(
                    ts_code, symbol, name, area, industry, market, exchange,
                    list_status, list_date, delist_date, asset_class, row_hash,
                    valid_from, source, source_batch_id
                )
                values (
                    %(ts_code)s, %(symbol)s, %(name)s, %(area)s, %(industry)s,
                    %(market)s, %(exchange)s, %(list_status)s, %(list_date)s,
                    %(delist_date)s, %(asset_class)s, %(row_hash)s,
                    %(valid_from)s, %(source)s, %(batch_id)s
                )
                """,
                changed,
            )

    def upsert_trade_calendar(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into trade_calendar(
                    exchange, cal_date, is_open, pretrade_date, source, source_batch_id
                )
                values (
                    %(exchange)s, %(cal_date)s, %(is_open)s, %(pretrade_date)s,
                    %(source)s, %(batch_id)s
                )
                on conflict (exchange, cal_date) do update set
                    is_open = excluded.is_open,
                    pretrade_date = excluded.pretrade_date,
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_daily_bars(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into daily_bar(
                    ts_code, trade_date, open, high, low, close, pre_close,
                    price_change, pct_change, volume, amount, source,
                    source_batch_id, quality_status
                )
                values (
                    %(ts_code)s, %(trade_date)s, %(open)s, %(high)s, %(low)s,
                    %(close)s, %(pre_close)s, %(price_change)s, %(pct_change)s,
                    %(volume)s, %(amount)s, %(source)s, %(batch_id)s,
                    %(quality_status)s
                )
                on conflict (ts_code, trade_date) do update set
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    pre_close = excluded.pre_close,
                    price_change = excluded.price_change,
                    pct_change = excluded.pct_change,
                    volume = excluded.volume,
                    amount = excluded.amount,
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    quality_status = excluded.quality_status,
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_adjustment_factors(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into adjustment_factor(
                    ts_code, trade_date, adj_factor, source,
                    source_batch_id, quality_status
                )
                values (
                    %(ts_code)s, %(trade_date)s, %(adj_factor)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                )
                on conflict (ts_code, trade_date) do update set
                    adj_factor = excluded.adj_factor,
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    quality_status = excluded.quality_status,
                    observed_at = now(),
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_daily_basic_metrics(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into daily_basic_metric(
                    ts_code, trade_date, close, turnover_rate,
                    turnover_rate_free, volume_ratio, pe_ttm, pb, ps_ttm,
                    dividend_yield_ttm, total_share, float_share, free_share,
                    total_market_value, circulating_market_value, source,
                    source_batch_id, quality_status
                )
                values (
                    %(ts_code)s, %(trade_date)s, %(close)s,
                    %(turnover_rate)s, %(turnover_rate_free)s,
                    %(volume_ratio)s, %(pe_ttm)s, %(pb)s, %(ps_ttm)s,
                    %(dividend_yield_ttm)s, %(total_share)s,
                    %(float_share)s, %(free_share)s, %(total_market_value)s,
                    %(circulating_market_value)s, %(source)s, %(batch_id)s,
                    %(quality_status)s
                )
                on conflict (ts_code, trade_date) do update set
                    close = excluded.close,
                    turnover_rate = excluded.turnover_rate,
                    turnover_rate_free = excluded.turnover_rate_free,
                    volume_ratio = excluded.volume_ratio,
                    pe_ttm = excluded.pe_ttm,
                    pb = excluded.pb,
                    ps_ttm = excluded.ps_ttm,
                    dividend_yield_ttm = excluded.dividend_yield_ttm,
                    total_share = excluded.total_share,
                    float_share = excluded.float_share,
                    free_share = excluded.free_share,
                    total_market_value = excluded.total_market_value,
                    circulating_market_value = excluded.circulating_market_value,
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    quality_status = excluded.quality_status,
                    observed_at = now(),
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_dividend_events(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into dividend_event(
                    event_key, ts_code, end_date, ann_date, known_at, div_proc,
                    stk_div, stk_bo_rate, stk_co_rate, cash_div, cash_div_tax,
                    record_date, ex_date, pay_date, div_listdate, imp_ann_date,
                    base_date, base_share, source, source_batch_id, quality_status
                )
                values (
                    %(event_key)s, %(ts_code)s, %(end_date)s, %(ann_date)s,
                    %(known_at)s, %(div_proc)s, %(stk_div)s, %(stk_bo_rate)s,
                    %(stk_co_rate)s, %(cash_div)s, %(cash_div_tax)s,
                    %(record_date)s, %(ex_date)s, %(pay_date)s,
                    %(div_listdate)s, %(imp_ann_date)s, %(base_date)s,
                    %(base_share)s, %(source)s, %(batch_id)s, %(quality_status)s
                )
                on conflict (event_key) do update set
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    quality_status = excluded.quality_status,
                    observed_at = now(),
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_security_moneyflows(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_moneyflow_daily(
                    ts_code, trade_date, buy_sm_amount, sell_sm_amount,
                    buy_md_amount, sell_md_amount, buy_lg_amount, sell_lg_amount,
                    buy_elg_amount, sell_elg_amount, net_mf_amount, source,
                    source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(trade_date)s, %(buy_sm_amount)s,
                    %(sell_sm_amount)s, %(buy_md_amount)s, %(sell_md_amount)s,
                    %(buy_lg_amount)s, %(sell_lg_amount)s, %(buy_elg_amount)s,
                    %(sell_elg_amount)s, %(net_mf_amount)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                ) on conflict (ts_code, trade_date) do update set
                    buy_sm_amount=excluded.buy_sm_amount,
                    sell_sm_amount=excluded.sell_sm_amount,
                    buy_md_amount=excluded.buy_md_amount,
                    sell_md_amount=excluded.sell_md_amount,
                    buy_lg_amount=excluded.buy_lg_amount,
                    sell_lg_amount=excluded.sell_lg_amount,
                    buy_elg_amount=excluded.buy_elg_amount,
                    sell_elg_amount=excluded.sell_elg_amount,
                    net_mf_amount=excluded.net_mf_amount,
                    source=excluded.source, source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_industry_moneyflows(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_daily_group_moneyflows(
            "market_industry_moneyflow_daily",
            "industry_code",
            "industry_name",
            rows,
            source,
            batch_id,
        )

    def upsert_concept_moneyflows(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_daily_group_moneyflows(
            "market_concept_moneyflow_daily",
            "concept_code",
            "concept_name",
            rows,
            source,
            batch_id,
        )

    def _upsert_daily_group_moneyflows(
        self,
        table: str,
        code_field: str,
        name_field: str,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        fields = (
            "trade_date",
            code_field,
            name_field,
            "lead_stock_name",
            "close",
            "pct_change",
            "company_count",
            "lead_stock_pct_change",
            "lead_stock_close",
            "gross_inflow_yuan",
            "gross_outflow_yuan",
            "net_inflow_yuan",
        )
        columns = ", ".join((*fields, "source", "source_batch_id", "quality_status"))
        values = ", ".join(
            f"%({field})s" for field in (*fields, "source", "batch_id", "quality_status")
        )
        updates = ", ".join(
            [
                f"{field}=excluded.{field}"
                for field in fields
                if field not in {"trade_date", code_field}
            ]
            + [
                "source=excluded.source",
                "source_batch_id=excluded.source_batch_id",
                "quality_status=excluded.quality_status",
                "observed_at=now()",
                "updated_at=now()",
            ]
        )
        with self.connection.cursor() as cursor:
            cursor.executemany(
                f"insert into {table}({columns}) values ({values}) "
                f"on conflict (trade_date, {code_field}) do update set {updates}",
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_concept_master(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into market_concept_master(
                    concept_code, concept_name, constituent_count, exchange_id,
                    list_date, concept_type, source, source_batch_id, quality_status
                ) values (
                    %(concept_code)s, %(concept_name)s, %(constituent_count)s,
                    %(exchange_id)s, %(list_date)s, %(concept_type)s,
                    %(source)s, %(batch_id)s, %(quality_status)s
                ) on conflict (concept_code) do update set
                    concept_name=excluded.concept_name,
                    constituent_count=excluded.constituent_count,
                    exchange_id=excluded.exchange_id,
                    list_date=excluded.list_date,
                    concept_type=excluded.concept_type,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_concept_memberships(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into market_concept_membership(
                    concept_code, ts_code, member_name, weight, in_date, out_date,
                    is_current, source, source_batch_id, quality_status
                ) values (
                    %(concept_code)s, %(ts_code)s, %(member_name)s, %(weight)s,
                    %(in_date)s, %(out_date)s, %(is_current)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                ) on conflict (concept_code, ts_code, source) do update set
                    member_name=excluded.member_name, weight=excluded.weight,
                    in_date=excluded.in_date, out_date=excluded.out_date,
                    is_current=excluded.is_current,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_pledge_snapshots(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_pledge_snapshot(
                    ts_code, end_date, observed_on, pledge_count,
                    unrestricted_pledged_shares, restricted_pledged_shares,
                    total_shares, pledge_ratio, source, source_batch_id,
                    quality_status
                ) values (
                    %(ts_code)s, %(end_date)s, %(observed_on)s, %(pledge_count)s,
                    %(unrestricted_pledged_shares)s, %(restricted_pledged_shares)s,
                    %(total_shares)s, %(pledge_ratio)s, %(source)s, %(batch_id)s,
                    %(quality_status)s
                ) on conflict (ts_code, end_date, observed_on) do update set
                    pledge_count=excluded.pledge_count,
                    unrestricted_pledged_shares=excluded.unrestricted_pledged_shares,
                    restricted_pledged_shares=excluded.restricted_pledged_shares,
                    total_shares=excluded.total_shares,
                    pledge_ratio=excluded.pledge_ratio,
                    source=excluded.source, source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_repurchase_events(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_event_rows(
            "security_repurchase_event",
            (
                "event_key", "ts_code", "announcement_date", "end_date",
                "process", "expiry_date", "volume", "amount_yuan",
                "high_limit", "low_limit",
            ),
            rows,
            source,
            batch_id,
        )

    def upsert_holder_trade_events(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_event_rows(
            "security_holder_trade_event",
            (
                "event_key", "ts_code", "announcement_date", "holder_name",
                "holder_type", "direction", "change_volume", "change_ratio",
                "after_share", "after_ratio", "average_price", "total_share",
                "begin_date", "close_date",
            ),
            rows,
            source,
            batch_id,
        )

    def upsert_fund_profiles(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into fund_profile(
                    ts_code, name, market, management, custodian, fund_type,
                    invest_type, list_date, delist_date, status, benchmark,
                    issue_amount, management_fee, custodian_fee, observed_on,
                    source, source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(name)s, %(market)s, %(management)s,
                    %(custodian)s, %(fund_type)s, %(invest_type)s,
                    %(list_date)s, %(delist_date)s, %(status)s, %(benchmark)s,
                    %(issue_amount)s, %(management_fee)s, %(custodian_fee)s,
                    %(observed_on)s, %(source)s, %(batch_id)s, %(quality_status)s
                ) on conflict (ts_code) do update set
                    name=excluded.name, market=excluded.market,
                    management=excluded.management, custodian=excluded.custodian,
                    fund_type=excluded.fund_type, invest_type=excluded.invest_type,
                    list_date=excluded.list_date, delist_date=excluded.delist_date,
                    status=excluded.status, benchmark=excluded.benchmark,
                    issue_amount=excluded.issue_amount,
                    management_fee=excluded.management_fee,
                    custodian_fee=excluded.custodian_fee,
                    observed_on=excluded.observed_on, source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_futures_contract_profiles(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into futures_contract_profile(
                    ts_code, symbol, exchange, name, futures_code, multiplier,
                    trade_unit, per_unit, quote_unit, quote_unit_description,
                    delivery_mode_description, list_date, delist_date,
                    delivery_month, last_delivery_date, trade_time_description,
                    observed_on, source, source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(symbol)s, %(exchange)s, %(name)s,
                    %(futures_code)s, %(multiplier)s, %(trade_unit)s,
                    %(per_unit)s, %(quote_unit)s, %(quote_unit_description)s,
                    %(delivery_mode_description)s, %(list_date)s,
                    %(delist_date)s, %(delivery_month)s, %(last_delivery_date)s,
                    %(trade_time_description)s, %(observed_on)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                ) on conflict (ts_code) do update set
                    symbol=excluded.symbol, exchange=excluded.exchange,
                    name=excluded.name, futures_code=excluded.futures_code,
                    multiplier=excluded.multiplier, trade_unit=excluded.trade_unit,
                    per_unit=excluded.per_unit, quote_unit=excluded.quote_unit,
                    quote_unit_description=excluded.quote_unit_description,
                    delivery_mode_description=excluded.delivery_mode_description,
                    list_date=excluded.list_date, delist_date=excluded.delist_date,
                    delivery_month=excluded.delivery_month,
                    last_delivery_date=excluded.last_delivery_date,
                    trade_time_description=excluded.trade_time_description,
                    observed_on=excluded.observed_on, source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_hk_security_profiles(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into hk_security_profile(
                    ts_code, name, full_name, english_name, chinese_spell,
                    market, list_status, list_date, delist_date, trade_unit,
                    isin, currency, observed_on, source, source_batch_id,
                    quality_status
                ) values (
                    %(ts_code)s, %(name)s, %(full_name)s, %(english_name)s,
                    %(chinese_spell)s, %(market)s, %(list_status)s,
                    %(list_date)s, %(delist_date)s, %(trade_unit)s, %(isin)s,
                    %(currency)s, %(observed_on)s, %(source)s, %(batch_id)s,
                    %(quality_status)s
                ) on conflict (ts_code) do update set
                    name=excluded.name, full_name=excluded.full_name,
                    english_name=excluded.english_name,
                    chinese_spell=excluded.chinese_spell,
                    market=excluded.market, list_status=excluded.list_status,
                    list_date=excluded.list_date, delist_date=excluded.delist_date,
                    trade_unit=excluded.trade_unit, isin=excluded.isin,
                    currency=excluded.currency, observed_on=excluded.observed_on,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_fx_instrument_profiles(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into fx_instrument_profile(
                    ts_code, name, classification, exchange, min_unit,
                    max_unit, pip, pip_cost, target_spread, min_stop_distance,
                    trading_hours, break_time, observed_on, source,
                    source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(name)s, %(classification)s, %(exchange)s,
                    %(min_unit)s, %(max_unit)s, %(pip)s, %(pip_cost)s,
                    %(target_spread)s, %(min_stop_distance)s,
                    %(trading_hours)s, %(break_time)s, %(observed_on)s,
                    %(source)s, %(batch_id)s, %(quality_status)s
                ) on conflict (ts_code) do update set
                    name=excluded.name, classification=excluded.classification,
                    exchange=excluded.exchange, min_unit=excluded.min_unit,
                    max_unit=excluded.max_unit, pip=excluded.pip,
                    pip_cost=excluded.pip_cost,
                    target_spread=excluded.target_spread,
                    min_stop_distance=excluded.min_stop_distance,
                    trading_hours=excluded.trading_hours,
                    break_time=excluded.break_time,
                    observed_on=excluded.observed_on, source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_macro_release_schedules(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into macro_release_schedule(
                    publish_date, title, issuing_org, release_month, data_api,
                    observed_on, source, source_batch_id, quality_status
                ) values (
                    %(publish_date)s, %(title)s, %(issuing_org)s,
                    %(release_month)s, %(data_api)s, %(observed_on)s,
                    %(source)s, %(batch_id)s, %(quality_status)s
                ) on conflict (publish_date, title, issuing_org, observed_on)
                do update set release_month=excluded.release_month,
                    data_api=excluded.data_api, source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_macro_observations(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        payloads = [
            row
            | {
                "source": source,
                "batch_id": batch_id,
                "metric_values_json": Jsonb(_json_safe(row["metric_values"])),
            }
            for row in rows
        ]
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into macro_observation_vintage(
                    series_code, series_name, observation_period, available_on,
                    observed_on, metric_values, source, source_batch_id,
                    quality_status, availability_scope
                ) values (
                    %(series_code)s, %(series_name)s, %(observation_period)s,
                    %(available_on)s, %(observed_on)s, %(metric_values_json)s,
                    %(source)s, %(batch_id)s, %(quality_status)s,
                    %(availability_scope)s
                ) on conflict (series_code, observation_period, observed_on)
                do update set series_name=excluded.series_name,
                    available_on=excluded.available_on,
                    metric_values=excluded.metric_values, source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    availability_scope=excluded.availability_scope,
                    observed_at=now(), updated_at=now()
                """,
                payloads,
            )

    def upsert_broker_recommendations(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into broker_monthly_recommendation(
                    recommendation_month, broker, ts_code, security_name,
                    first_observed_on, source, source_batch_id, quality_status
                ) values (
                    %(recommendation_month)s, %(broker)s, %(ts_code)s,
                    %(security_name)s, %(first_observed_on)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                ) on conflict (recommendation_month, broker, ts_code) do update set
                    security_name=excluded.security_name,
                    first_observed_on=least(
                        broker_monthly_recommendation.first_observed_on,
                        excluded.first_observed_on
                    ), source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_shareholder_numbers(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_shareholder_number(
                    ts_code, announcement_date, report_period, holder_count,
                    source, source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(announcement_date)s, %(report_period)s,
                    %(holder_count)s, %(source)s, %(batch_id)s,
                    %(quality_status)s
                ) on conflict (
                    ts_code, announcement_date, report_period
                ) do update set
                    holder_count=excluded.holder_count,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_top_holders(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_top_holder(
                    ts_code, holder_scope, announcement_date, report_period,
                    holder_name, hold_amount, hold_ratio, source,
                    source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(holder_scope)s, %(announcement_date)s,
                    %(report_period)s, %(holder_name)s, %(hold_amount)s,
                    %(hold_ratio)s, %(source)s, %(batch_id)s,
                    %(quality_status)s
                ) on conflict (
                    ts_code, holder_scope, announcement_date,
                    report_period, holder_name
                ) do update set
                    hold_amount=excluded.hold_amount,
                    hold_ratio=excluded.hold_ratio,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_security_margins(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into security_margin_daily(
                    ts_code, trade_date, exchange_id, financing_balance,
                    financing_buy, financing_repay, securities_lending_balance,
                    securities_lending_balance_volume,
                    securities_lending_sell_volume,
                    securities_lending_repay_volume, margin_balance, source,
                    source_batch_id, quality_status
                ) values (
                    %(ts_code)s, %(trade_date)s, %(exchange_id)s,
                    %(financing_balance)s::numeric, %(financing_buy)s::numeric,
                    %(financing_repay)s::numeric,
                    %(securities_lending_balance)s::numeric,
                    %(securities_lending_balance_volume)s::numeric,
                    %(securities_lending_sell_volume)s::numeric,
                    %(securities_lending_repay_volume)s::numeric,
                    %(margin_balance)s::numeric,
                    %(source)s, %(batch_id)s, %(quality_status)s
                ) on conflict (ts_code, trade_date) do update set
                    exchange_id=excluded.exchange_id,
                    financing_balance=excluded.financing_balance,
                    financing_buy=excluded.financing_buy,
                    financing_repay=excluded.financing_repay,
                    securities_lending_balance=excluded.securities_lending_balance,
                    securities_lending_balance_volume=excluded.securities_lending_balance_volume,
                    securities_lending_sell_volume=excluded.securities_lending_sell_volume,
                    securities_lending_repay_volume=excluded.securities_lending_repay_volume,
                    margin_balance=excluded.margin_balance,
                    source=excluded.source, source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_index_weights(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into index_constituent_weight(
                    index_code, con_code, trade_date, weight, source,
                    source_batch_id, quality_status
                ) values (
                    %(index_code)s, %(con_code)s, %(trade_date)s, %(weight)s,
                    %(source)s, %(batch_id)s, %(quality_status)s
                ) on conflict (index_code, con_code, trade_date) do update set
                    weight=excluded.weight, source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(), updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_disclosure_schedules(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_event_rows(
            "security_disclosure_schedule",
            (
                "event_key",
                "ts_code",
                "announcement_date",
                "report_period",
                "planned_date",
                "actual_date",
                "previous_date",
            ),
            rows,
            source,
            batch_id,
        )

    def upsert_share_float_events(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_event_rows(
            "security_share_float_event",
            (
                "event_key",
                "ts_code",
                "announcement_date",
                "float_date",
                "float_share",
                "float_ratio",
                "holder_name",
                "share_type",
            ),
            rows,
            source,
            batch_id,
        )

    def upsert_dragon_tiger_daily(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_event_rows(
            "security_dragon_tiger_daily",
            (
                "event_key",
                "ts_code",
                "trade_date",
                "name",
                "close",
                "pct_change",
                "turnover_rate",
                "amount",
                "l_sell",
                "l_buy",
                "l_amount",
                "net_amount",
                "net_rate",
                "amount_rate",
                "reason",
            ),
            rows,
            source,
            batch_id,
        )

    def upsert_dragon_tiger_seats(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        self._upsert_event_rows(
            "security_dragon_tiger_seat",
            (
                "event_key",
                "ts_code",
                "trade_date",
                "exalter",
                "side",
                "buy_amount",
                "buy_rate",
                "sell_amount",
                "sell_rate",
                "net_buy",
                "reason",
            ),
            rows,
            source,
            batch_id,
        )

    def _upsert_event_rows(
        self,
        table: str,
        fields: tuple[str, ...],
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        # Table and columns are internal constants supplied only by the methods above.
        columns = ", ".join((*fields, "source", "source_batch_id", "quality_status"))
        values = ", ".join(
            f"%({field})s" for field in (*fields, "source", "batch_id", "quality_status")
        )
        updates = ", ".join(
            [f"{field}=excluded.{field}" for field in fields if field != "event_key"]
            + [
                "source=excluded.source",
                "source_batch_id=excluded.source_batch_id",
                "quality_status=excluded.quality_status",
                "observed_at=now()",
                "updated_at=now()",
            ]
        )
        with self.connection.cursor() as cursor:
            cursor.executemany(
                f"insert into {table}({columns}) values ({values}) "
                f"on conflict (event_key) do update set {updates}",
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_trading_halts(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into trading_halt_event(
                    event_key, ts_code, trade_date, suspend_type,
                    suspend_timing, known_at, source, source_batch_id,
                    quality_status
                )
                values (
                    %(event_key)s, %(ts_code)s, %(trade_date)s,
                    %(suspend_type)s, %(suspend_timing)s, %(known_at)s,
                    %(source)s, %(batch_id)s, %(quality_status)s
                )
                on conflict (event_key) do update set
                    suspend_timing = excluded.suspend_timing,
                    source = excluded.source,
                    source_batch_id = excluded.source_batch_id,
                    quality_status = excluded.quality_status,
                    observed_at = now(),
                    updated_at = now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_price_limits(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into daily_price_limit(
                    ts_code, trade_date, pre_close, up_limit, down_limit,
                    source, source_batch_id, quality_status
                )
                values (
                    %(ts_code)s, %(trade_date)s, %(pre_close)s,
                    %(up_limit)s, %(down_limit)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                )
                on conflict (ts_code, trade_date) do update set
                    pre_close=excluded.pre_close,
                    up_limit=excluded.up_limit,
                    down_limit=excluded.down_limit,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(),
                    updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def upsert_st_statuses(
        self,
        rows: list[dict[str, Any]],
        source: str,
        batch_id: UUID,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into daily_st_status(
                    ts_code, trade_date, security_name, st_type,
                    st_type_name, source, source_batch_id, quality_status
                )
                values (
                    %(ts_code)s, %(trade_date)s, %(security_name)s,
                    %(st_type)s, %(st_type_name)s, %(source)s,
                    %(batch_id)s, %(quality_status)s
                )
                on conflict (ts_code, trade_date) do update set
                    security_name=excluded.security_name,
                    st_type=excluded.st_type,
                    st_type_name=excluded.st_type_name,
                    source=excluded.source,
                    source_batch_id=excluded.source_batch_id,
                    quality_status=excluded.quality_status,
                    observed_at=now(),
                    updated_at=now()
                """,
                [row | {"source": source, "batch_id": batch_id} for row in rows],
            )

    def latest_open_date(self, exchange: str, through_date: date) -> date | None:
        row = self.connection.execute(
            """
            select max(cal_date) as cal_date
            from trade_calendar
            where exchange = %s and is_open = true and cal_date <= %s
            """,
            (exchange, through_date),
        ).fetchone()
        return row["cal_date"] if row and row["cal_date"] else None

    def existing_security_codes(self, ts_codes: list[str]) -> set[str]:
        if not ts_codes:
            return set()
        rows = self.connection.execute(
            """
            select ts_code
            from security_master
            where ts_code = any(%s)
            """,
            (ts_codes,),
        ).fetchall()
        return {str(row["ts_code"]) for row in rows}

    def security_code_aliases(
        self,
        ts_codes: list[str],
        trade_date: date,
    ) -> dict[str, str]:
        if not ts_codes:
            return {}
        rows = self.connection.execute(
            """
            select alias_code, canonical_ts_code
            from security_code_alias
            where alias_code = any(%s)
              and (valid_from is null or valid_from <= %s)
              and (valid_to is null or valid_to >= %s)
            """,
            (ts_codes, trade_date, trade_date),
        ).fetchall()
        return {str(row["alias_code"]): str(row["canonical_ts_code"]) for row in rows}

    def resolve_quality_issues(
        self,
        *,
        dataset: str,
        rule_code: str,
        natural_keys: list[str],
    ) -> None:
        if not natural_keys:
            return
        self.connection.execute(
            """
            update data_quality_issue
            set status = 'resolved'
            where status = 'open'
              and dataset = %s
              and rule_code = %s
              and natural_key = any(%s)
            """,
            (dataset, rule_code, natural_keys),
        )

    def open_trade_dates(
        self,
        start_date: date,
        end_date: date,
        exchange: str = "SSE",
    ) -> list[date]:
        rows = self.connection.execute(
            """
            select cal_date
            from trade_calendar
            where exchange = %s
              and is_open = true
              and cal_date between %s and %s
            order by cal_date
            """,
            (exchange, start_date, end_date),
        ).fetchall()
        return [row["cal_date"] for row in rows]

    def has_completed_daily_batch(self, trade_date: date) -> bool:
        return self.has_completed_batch("daily_bar", trade_date, trade_date)

    def latest_company_profile_observed_on(self) -> date | None:
        row = self.connection.execute(
            """
            select max(observed_on) as observed_on
            from security_company_profile_snapshot
            where quality_status='valid'
            """
        ).fetchone() or {}
        value = row.get("observed_on")
        return value if isinstance(value, date) else None

    def has_completed_batch(
        self,
        dataset: str,
        requested_start: date,
        requested_end: date,
        *,
        metadata_ts_code: str | None = None,
    ) -> bool:
        row = self.connection.execute(
            """
            select 1
            from data_batch
            where dataset = %s
              and requested_start = %s
              and requested_end = %s
              and status in ('succeeded', 'partial')
              and (
                    %s::text is null
                    or metadata ->> 'ts_code' = %s
              )
            limit 1
            """,
            (
                dataset,
                requested_start,
                requested_end,
                metadata_ts_code,
                metadata_ts_code,
            ),
        ).fetchone()
        return row is not None

    def security_codes_for_range(
        self,
        start_date: date,
        end_date: date,
    ) -> list[str]:
        rows = self.connection.execute(
            """
            select ts_code
            from security_master
            where (list_date is null or list_date <= %s)
              and (delist_date is null or delist_date >= %s)
            order by ts_code
            """,
            (end_date, start_date),
        ).fetchall()
        return [str(row["ts_code"]) for row in rows]

    def update_job_progress(self, job_id: UUID, result: dict[str, Any]) -> None:
        self.connection.execute(
            """
            update sync_job
            set result = %s
            where id = %s and status = 'running'
            """,
            (Jsonb(_json_safe(result)), job_id),
        )
        self.connection.commit()

    def update_checkpoint(
        self,
        *,
        dataset: str,
        scope: str,
        status: str,
        job_id: UUID,
        attempt_date: date,
        batch_id: UUID | None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        success_date = attempt_date if status in {"succeeded", "partial"} else None
        self.connection.execute(
            """
            insert into sync_checkpoint(
                dataset, scope, last_attempt_date, last_success_date,
                last_status, job_id, batch_id, metadata
            )
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (dataset, scope) do update set
                last_attempt_date = excluded.last_attempt_date,
                last_success_date = coalesce(
                    excluded.last_success_date,
                    sync_checkpoint.last_success_date
                ),
                last_status = excluded.last_status,
                job_id = excluded.job_id,
                batch_id = excluded.batch_id,
                metadata = excluded.metadata,
                updated_at = now()
            """,
            (
                dataset,
                scope,
                attempt_date,
                success_date,
                status,
                job_id,
                batch_id,
                Jsonb(_json_safe(metadata or {})),
            ),
        )
        self.connection.commit()

    def list_sync_jobs(self, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select id, job_type, status, parameters, result, error_message,
                   requested_at, started_at, completed_at
            from sync_job
            order by requested_at desc
            limit %s
            """,
            (limit,),
        ).fetchall()

    def list_batches(self, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select id, job_id, source, dataset, mode, status,
                   requested_start, requested_end, row_count, accepted_count,
                   rejected_count, metadata, error_message, started_at, completed_at
            from data_batch
            order by started_at desc
            limit %s
            """,
            (limit,),
        ).fetchall()

    def list_quality_issues(
        self,
        limit: int,
        issue_status: str | None = None,
        dataset: str | None = None,
        include_out_of_scope: bool = False,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select id, batch_id, dataset, natural_key, rule_code, severity,
                   details, status, disposition, disposition_reason,
                   disposition_at, reviewed_at, reviewed_by, review_note,
                   created_at
            from data_quality_issue
            where (%s::text is null or status = %s)
              and (%s::text is null or dataset = %s)
              and (%s or disposition <> 'out_of_scope')
            order by created_at desc
            limit %s
            """,
            (
                issue_status,
                issue_status,
                dataset,
                dataset,
                include_out_of_scope,
                limit,
            ),
        ).fetchall()

    def quality_issue_summary(
        self,
        issue_status: str | None = "open",
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select dataset, rule_code, severity, status, disposition,
                   count(*) as issue_count
            from data_quality_issue
            where (%s::text is null or status = %s)
            group by dataset, rule_code, severity, status, disposition
            order by issue_count desc, dataset, rule_code
            """,
            (issue_status, issue_status),
        ).fetchall()

    def coverage_audit(
        self,
        start_date: date,
        end_date: date,
    ) -> dict[str, Any]:
        row = self.connection.execute(
            """
            with expected as (
                select cal_date
                from trade_calendar
                where exchange = 'SSE'
                  and is_open = true
                  and cal_date between %s and %s
            )
            select
                (select count(*) from expected) as expected_trade_days,
                (
                    select count(distinct trade_date)
                    from daily_bar
                    where trade_date between %s and %s
                ) as daily_trade_days,
                (
                    select count(distinct trade_date)
                    from adjustment_factor
                    where trade_date between %s and %s
                ) as adjustment_trade_days,
                (
                    select count(distinct trade_date)
                    from daily_basic_metric
                    where trade_date between %s and %s
                ) as daily_basic_trade_days,
                (
                    select count(distinct requested_start)
                    from data_batch
                    where dataset = 'trading_halt'
                      and requested_start = requested_end
                      and requested_start between %s and %s
                      and status in ('succeeded', 'partial')
                ) as trading_halt_batch_days,
                (
                    select count(distinct metadata ->> 'ts_code')
                    from data_batch
                    where dataset = 'dividend_event'
                      and requested_start = %s
                      and requested_end = %s
                      and status in ('succeeded', 'partial')
                ) as dividend_scanned_securities,
                array(
                    select expected.cal_date
                    from expected
                    where not exists (
                        select 1
                        from adjustment_factor factor
                        where factor.trade_date = expected.cal_date
                    )
                    order by expected.cal_date
                ) as missing_adjustment_dates
                ,
                array(
                    select expected.cal_date
                    from expected
                    where not exists (
                        select 1
                        from daily_basic_metric metric
                        where metric.trade_date = expected.cal_date
                    )
                    order by expected.cal_date
                ) as missing_daily_basic_dates
            """,
            (
                start_date,
                end_date,
                start_date,
                end_date,
                start_date,
                end_date,
                start_date,
                end_date,
                start_date,
                end_date,
                start_date,
                end_date,
            ),
        ).fetchone()
        return row or {}

    def list_securities(
        self,
        *,
        keyword: str | None,
        exchange: str | None,
        list_status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[int, list[dict[str, Any]]]:
        normalized = keyword.strip() if keyword and keyword.strip() else None
        search = f"%{normalized}%" if normalized else None
        prefix = f"{normalized}%" if normalized else None
        parameters = (
            search,
            search,
            search,
            search,
            exchange,
            exchange,
            list_status,
            list_status,
        )
        total_row = self.connection.execute(
            """
            select count(*) as total
            from security_master
            where (
                %s::text is null
                or ts_code ilike %s
                or symbol ilike %s
                or name ilike %s
            )
              and (%s::text is null or exchange = %s)
              and (%s::text is null or list_status = %s)
            """,
            (
                search,
                search,
                search,
                search,
                exchange,
                exchange,
                list_status,
                list_status,
            ),
        ).fetchone()
        rows = self.connection.execute(
            """
            select s.ts_code, s.symbol, s.name, s.industry, s.market,
                   s.exchange, s.list_status, s.list_date, s.source,
                   latest.trade_date, latest.close, latest.pct_change,
                   latest.quality_status
            from security_master s
            left join lateral (
                select trade_date, close, pct_change, quality_status
                from daily_bar
                where ts_code = s.ts_code
                order by trade_date desc
                limit 1
            ) latest on true
            where (
                %s::text is null
                or s.ts_code ilike %s
                or s.symbol ilike %s
                or s.name ilike %s
            )
              and (%s::text is null or s.exchange = %s)
              and (%s::text is null or s.list_status = %s)
            order by
                case
                    when lower(s.ts_code) = lower(%s)
                      or lower(s.symbol) = lower(%s) then 0
                    when lower(s.name) = lower(%s) then 1
                    when s.ts_code ilike %s or s.symbol ilike %s then 2
                    when s.name ilike %s then 3
                    else 4
                end,
                s.exchange,
                s.symbol
            limit %s offset %s
            """,
            parameters
            + (normalized, normalized, normalized, prefix, prefix, prefix, limit, offset),
        ).fetchall()
        return int(total_row["total"] if total_row else 0), rows

    def daily_series(
        self,
        ts_code: str,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select ts_code, trade_date, open, high, low, close, pre_close,
                   price_change, pct_change, volume, amount, source,
                   source_batch_id, quality_status
            from daily_bar
            where ts_code = %s
              and (%s::date is null or trade_date >= %s)
              and (%s::date is null or trade_date <= %s)
            order by trade_date desc
            limit %s
            """,
            (ts_code, start_date, start_date, end_date, end_date, limit),
        ).fetchall()

    def security_research_profile(self, ts_code: str) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select
                security.ts_code, security.symbol, security.name,
                security.industry, security.market, security.exchange,
                security.list_status, security.list_date, security.area,
                company.company_name, company.legal_representative,
                company.general_manager, company.registered_capital_wan,
                company.setup_date, company.province as company_province,
                company.city as company_city, company.website,
                company.employees, company.main_business,
                company.observed_on as company_observed_on,
                company.source as company_source,
                company.quality_status as company_quality_status,
                market.trade_date, market.close, market.pct_change,
                market.amount, market.turnover_rate, market.volume_ratio,
                market.pe_ttm, market.pb, market.ps_ttm,
                market.dividend_yield_ttm, market.total_market_value,
                market.circulating_market_value,
                market.market_source,
                factor.trade_date as factor_trade_date,
                factor.signal_available_date,
                factor.momentum_20, factor.reversal_5,
                factor.volatility_20, factor.liquidity_20,
                factor.size_log_mv,
                factor.momentum_20_exposure,
                factor.reversal_5_exposure,
                factor.volatility_20_exposure,
                factor.liquidity_20_exposure,
                factor.size_log_mv_exposure,
                factor.observed_tradeable, factor.factor_version,
                factor.preprocessing_version,
                factor.factor_quality_status,
                tradeability.trade_date as tradeability_trade_date,
                tradeability.st_status_known, tradeability.is_st,
                tradeability.price_limit_known,
                tradeability.close_at_up_limit,
                tradeability.close_at_down_limit,
                tradeability.eligible_for_research,
                coalesce(tradeability.restriction_reasons, '[]'::jsonb)
                    as restriction_reasons
            from security_master security
            left join lateral (
                select
                    profile.company_name, profile.legal_representative,
                    profile.general_manager, profile.registered_capital_wan,
                    profile.setup_date, profile.province, profile.city,
                    profile.website, profile.employees, profile.main_business,
                    profile.observed_on, profile.source, profile.quality_status
                from security_company_profile_snapshot profile
                where profile.ts_code=security.ts_code
                  and profile.quality_status='valid'
                order by profile.observed_on desc, profile.updated_at desc
                limit 1
            ) company on true
            left join lateral (
                select
                    bar.trade_date, bar.close, bar.pct_change, bar.amount,
                    metric.turnover_rate, metric.volume_ratio,
                    metric.pe_ttm, metric.pb, metric.ps_ttm,
                    metric.dividend_yield_ttm,
                    metric.total_market_value,
                    metric.circulating_market_value,
                    case
                        when bar.source=metric.source then bar.source
                        else concat(bar.source, ' + ', metric.source)
                    end as market_source
                from daily_bar bar
                join daily_basic_metric metric
                  on metric.ts_code=bar.ts_code
                 and metric.trade_date=bar.trade_date
                 and metric.quality_status='valid'
                where bar.ts_code=security.ts_code
                  and bar.quality_status='valid'
                order by bar.trade_date desc
                limit 1
            ) market on true
            left join lateral (
                select
                    snapshot.trade_date, snapshot.signal_available_date,
                    snapshot.momentum_20, snapshot.reversal_5,
                    snapshot.volatility_20, snapshot.liquidity_20,
                    snapshot.size_log_mv,
                    processed.momentum_20_neutralized
                        as momentum_20_exposure,
                    processed.reversal_5_neutralized
                        as reversal_5_exposure,
                    processed.volatility_20_neutralized
                        as volatility_20_exposure,
                    processed.liquidity_20_neutralized
                        as liquidity_20_exposure,
                    processed.size_log_mv_neutralized
                        as size_log_mv_exposure,
                    snapshot.observed_tradeable,
                    snapshot.factor_version,
                    processed.preprocessing_version,
                    snapshot.quality_status as factor_quality_status
                from daily_factor_snapshot snapshot
                left join daily_factor_processed processed
                  on processed.ts_code=snapshot.ts_code
                 and processed.trade_date=snapshot.trade_date
                where snapshot.ts_code=security.ts_code
                order by snapshot.trade_date desc
                limit 1
            ) factor on true
            left join lateral (
                select
                    snapshot.trade_date, snapshot.st_status_known,
                    snapshot.is_st, snapshot.price_limit_known,
                    snapshot.close_at_up_limit,
                    snapshot.close_at_down_limit,
                    snapshot.eligible_for_research,
                    snapshot.restriction_reasons
                from daily_tradeability_snapshot snapshot
                join tradeability_calculation_run run
                  on run.id=snapshot.calculation_run_id
                 and run.status='succeeded'
                where snapshot.ts_code=security.ts_code
                order by snapshot.trade_date desc, run.completed_at desc
                limit 1
            ) tradeability on true
            where security.ts_code=%s
            """,
            (ts_code,),
        ).fetchone()

    def security_financial_evidence(
        self,
        ts_code: str,
        as_of: date,
        limit: int,
    ) -> dict[str, Any]:
        reports = self.connection.execute(
            """
            select distinct on (report_period)
                   report_period, announcement_date, known_at, report_type,
                   statement_scope, revenue, revenue_yoy,
                   net_profit_parent, net_profit_parent_yoy,
                   deducted_net_profit, deducted_net_profit_yoy,
                   roe, gross_margin, net_margin,
                   operating_cash_flow, operating_cash_flow_to_net_profit,
                   debt_to_assets, current_ratio, eps,
                   cash_and_equivalents, accounts_receivable, inventories,
                   goodwill, current_assets, total_assets,
                   short_term_borrowings, long_term_borrowings, bonds_payable,
                   current_liabilities, total_liabilities,
                   source, source_batch_id, source_version,
                   is_restated, quality_status
            from financial_report_metric
            where ts_code=%s
              and report_period<=%s
              and known_at<=%s
              and quality_status in ('valid', 'partial')
            order by report_period desc, known_at desc, updated_at desc
            limit %s
            """,
            (ts_code, as_of, as_of, limit),
        ).fetchall()
        valuation = self.connection.execute(
            """
            with latest as (
                select trade_date, pe_ttm, pb, ps_ttm, dividend_yield_ttm,
                       source, source_batch_id, quality_status
                from daily_basic_metric
                where ts_code=%s
                  and trade_date<=%s
                  and quality_status='valid'
                order by trade_date desc
                limit 1
            ), history as (
                select metric.*
                from daily_basic_metric metric, latest
                where metric.ts_code=%s
                  and metric.trade_date<=latest.trade_date
                  and metric.quality_status='valid'
                order by metric.trade_date desc
                limit 252
            )
            select latest.trade_date, latest.pe_ttm, latest.pb,
                   latest.ps_ttm, latest.dividend_yield_ttm,
                   latest.source, latest.source_batch_id,
                   latest.quality_status,
                   count(*)::integer as history_sample_count,
                   case when latest.pe_ttm>0 then
                       count(*) filter (
                           where history.pe_ttm>0
                             and history.pe_ttm<=latest.pe_ttm
                       )::numeric/nullif(count(*) filter (
                           where history.pe_ttm>0
                       ), 0)
                   end as pe_percentile_252,
                   case when latest.pb>0 then
                       count(*) filter (
                           where history.pb>0 and history.pb<=latest.pb
                       )::numeric/nullif(count(*) filter (
                           where history.pb>0
                       ), 0)
                   end as pb_percentile_252,
                   case when latest.dividend_yield_ttm is not null then
                       count(*) filter (
                           where history.dividend_yield_ttm is not null
                             and history.dividend_yield_ttm<=
                                 latest.dividend_yield_ttm
                       )::numeric/nullif(count(*) filter (
                           where history.dividend_yield_ttm is not null
                       ), 0)
                   end as dividend_yield_percentile_252
            from latest
            join history on true
            group by latest.trade_date, latest.pe_ttm, latest.pb,
                     latest.ps_ttm, latest.dividend_yield_ttm,
                     latest.source, latest.source_batch_id,
                     latest.quality_status
            """,
            (ts_code, as_of, ts_code),
        ).fetchone()
        return {"reports": list(reports), "valuation": valuation}

    def security_industry_linkage(self, ts_code: str) -> dict[str, Any] | None:
        rows = self.connection.execute(
            """
            with target as (
                select security.ts_code, security.industry, market.trade_date
                from security_master security
                join lateral (
                    select bar.trade_date
                    from daily_bar bar
                    join daily_basic_metric metric
                      on metric.ts_code=bar.ts_code
                     and metric.trade_date=bar.trade_date
                     and metric.quality_status='valid'
                    where bar.ts_code=security.ts_code
                      and bar.quality_status='valid'
                    order by bar.trade_date desc
                    limit 1
                ) market on true
                where security.ts_code=%s
            ), universe as (
                select security.ts_code, security.name, bar.pct_change, bar.amount,
                       rank() over (
                           order by bar.pct_change desc nulls last, security.ts_code
                       ) as industry_rank
                from target
                join security_master security
                  on security.industry=target.industry
                 and security.list_status='L'
                join daily_bar bar
                  on bar.ts_code=security.ts_code
                 and bar.trade_date=target.trade_date
                 and bar.quality_status='valid'
            )
            select target.industry, target.trade_date, universe.*
            from target cross join universe
            order by universe.industry_rank
            """,
            (ts_code,),
        ).fetchall()
        if not rows:
            return None
        selected = next((row for row in rows if row["ts_code"] == ts_code), None)
        total_amount = sum((row["amount"] or 0 for row in rows), 0)
        weighted_numerator = sum(
            ((row["pct_change"] or 0) * (row["amount"] or 0) for row in rows),
            0,
        )
        equal_values = [row["pct_change"] for row in rows if row["pct_change"] is not None]
        peer_rows = [
            row
            for row in rows
            if row["industry_rank"] <= 5
            or row["industry_rank"] > len(rows) - 5
            or row["ts_code"] == ts_code
        ]
        selected_return = selected["pct_change"] if selected else None
        amount_weight_return = weighted_numerator / total_amount if total_amount else None
        return {
            "industry": rows[0]["industry"],
            "trade_date": rows[0]["trade_date"],
            "security_count": len(rows),
            "advances": sum(1 for row in rows if (row["pct_change"] or 0) > 0),
            "declines": sum(1 for row in rows if (row["pct_change"] or 0) < 0),
            "flats": sum(1 for row in rows if (row["pct_change"] or 0) == 0),
            "equal_weight_return": (
                sum(equal_values, 0) / len(equal_values) if equal_values else None
            ),
            "amount_weight_return": amount_weight_return,
            "selected_return": selected_return,
            "selected_excess_return": (
                selected_return - amount_weight_return
                if selected_return is not None and amount_weight_return is not None
                else None
            ),
            "selected_rank": selected["industry_rank"] if selected else None,
            "peers": [
                {
                    "ts_code": row["ts_code"],
                    "name": row["name"],
                    "pct_change": row["pct_change"],
                    "amount": row["amount"],
                    "rank": row["industry_rank"],
                    "is_selected": row["ts_code"] == ts_code,
                }
                for row in peer_rows
            ],
            "classification_boundary": (
                "行业来自当前security_master快照，不回写为历史时点行业分类；"
                "涨跌与成交额均使用同一交易日有效日线。"
            ),
        }

    def security_factor_percentiles(self, ts_code: str) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with current as (
                select *
                from daily_factor_processed
                where ts_code=%s
                order by trade_date desc
                limit 1
            ), current_values as (
                select current.trade_date, value.factor_code, value.exposure
                from current
                cross join lateral (values
                    ('momentum_20', current.momentum_20_neutralized),
                    ('reversal_5', current.reversal_5_neutralized),
                    ('volatility_20', current.volatility_20_neutralized),
                    ('liquidity_20', current.liquidity_20_neutralized),
                    ('size_log_mv', current.size_log_mv_neutralized)
                ) value(factor_code, exposure)
            ), cross_values as (
                select value.factor_code, value.exposure
                from current
                join daily_factor_processed processed
                  on processed.trade_date=current.trade_date
                cross join lateral (values
                    ('momentum_20', processed.momentum_20_neutralized),
                    ('reversal_5', processed.reversal_5_neutralized),
                    ('volatility_20', processed.volatility_20_neutralized),
                    ('liquidity_20', processed.liquidity_20_neutralized),
                    ('size_log_mv', processed.size_log_mv_neutralized)
                ) value(factor_code, exposure)
                where value.exposure is not null
            ), history_values as (
                select value.factor_code, value.exposure
                from (
                    select * from daily_factor_processed
                    where ts_code=%s
                      and trade_date <= (select trade_date from current)
                    order by trade_date desc
                    limit 252
                ) processed
                cross join lateral (values
                    ('momentum_20', processed.momentum_20_neutralized),
                    ('reversal_5', processed.reversal_5_neutralized),
                    ('volatility_20', processed.volatility_20_neutralized),
                    ('liquidity_20', processed.liquidity_20_neutralized),
                    ('size_log_mv', processed.size_log_mv_neutralized)
                ) value(factor_code, exposure)
                where value.exposure is not null
            ), cross_summary as (
                select current_values.factor_code,
                       count(cross_values.exposure)::int as sample_count,
                       case when count(cross_values.exposure)>0 then
                         100.0 * count(cross_values.exposure)
                           filter (where cross_values.exposure <= current_values.exposure)
                           / count(cross_values.exposure)
                       end as percentile
                from current_values
                left join cross_values using (factor_code)
                group by current_values.factor_code, current_values.exposure
            ), history_summary as (
                select current_values.factor_code,
                       count(history_values.exposure)::int as sample_count,
                       case when count(history_values.exposure)>0 then
                         100.0 * count(history_values.exposure)
                           filter (where history_values.exposure <= current_values.exposure)
                           / count(history_values.exposure)
                       end as percentile
                from current_values
                left join history_values using (factor_code)
                group by current_values.factor_code, current_values.exposure
            )
            select current_values.trade_date, current_values.factor_code,
                   current_values.exposure,
                   cross_summary.sample_count as cross_section_sample_count,
                   cross_summary.percentile as cross_section_percentile,
                   history_summary.sample_count as history_sample_count,
                   history_summary.percentile as history_percentile_252
            from current_values
            join cross_summary using (factor_code)
            join history_summary using (factor_code)
            order by array_position(
                array['momentum_20','reversal_5','volatility_20',
                      'liquidity_20','size_log_mv'],
                current_values.factor_code
            )
            """,
            (ts_code, ts_code),
        ).fetchall()

    def security_quant_rating_evidence(
        self,
        ts_code: str,
        factor_date: date | None,
    ) -> dict[str, Any] | None:
        if factor_date is None:
            return None
        score = self.connection.execute(
            """
            with selected as (
                select score.calculation_run_id, score.trade_date
                from daily_linear_factor_score score
                join linear_factor_model_run run
                  on run.id=score.calculation_run_id
                 and run.status='succeeded'
                where score.ts_code=%s and score.trade_date=%s
                order by run.completed_at desc nulls last
                limit 1
            ), ranked as (
                select score.ts_code, score.trade_date,
                       score.signal_available_date, score.model_score,
                       score.model_version, score.preprocessing_version,
                       score.calculation_run_id,
                       percent_rank() over (
                           order by score.model_score
                       ) * 100.0 as universe_percentile,
                       count(*) over () as universe_count
                from daily_linear_factor_score score
                join selected
                  on selected.calculation_run_id=score.calculation_run_id
                 and selected.trade_date=score.trade_date
            )
            select ranked.*, run.governance_status,
                   run.validation_gate_passed,
                   run.round_trip_cost_bps
            from ranked
            join linear_factor_model_run run
              on run.id=ranked.calculation_run_id
            where ranked.ts_code=%s
            """,
            (ts_code, factor_date, ts_code),
        ).fetchone()
        if score is None:
            return None
        metrics = self.connection.execute(
            """
            select metric.period, metric.evaluated_trade_days,
                   metric.mean_rank_ic, metric.positive_rank_ic_ratio,
                   metric.mean_long_short_return,
                   portfolio.mean_net_return,
                   portfolio.cumulative_net_return
            from linear_factor_model_period_metric metric
            left join linear_factor_model_portfolio_metric portfolio
              on portfolio.run_id=metric.run_id
             and portfolio.period=metric.period
            where metric.run_id=%s
              and metric.horizon_days=20
              and metric.period in ('validation', 'test')
            order by metric.period
            """,
            (score["calculation_run_id"],),
        ).fetchall()
        contributions = self.connection.execute(
            """
            select weight.factor_code, weight.weight,
                   case weight.factor_code
                     when 'momentum_20' then processed.momentum_20_neutralized
                     when 'reversal_5' then processed.reversal_5_neutralized
                     when 'volatility_20' then processed.volatility_20_neutralized
                     when 'liquidity_20' then processed.liquidity_20_neutralized
                     when 'size_log_mv' then processed.size_log_mv_neutralized
                   end as exposure
            from linear_factor_model_weight weight
            join daily_factor_processed processed
              on processed.ts_code=%s and processed.trade_date=%s
            where weight.run_id=%s and weight.included=true
            order by weight.factor_code
            """,
            (ts_code, factor_date, score["calculation_run_id"]),
        ).fetchall()
        challenger_rows = self.connection.execute(
            """
            with latest_inference as (
                select id, model_run_id, factor_trade_date, signal_available_date
                from model_research_inference_run
                where status='succeeded' and factor_trade_date=%s
                order by completed_at desc nulls last, requested_at desc
                limit 1
            )
            select latest_inference.id as inference_run_id,
                   latest_inference.model_run_id,
                   latest_inference.factor_trade_date,
                   latest_inference.signal_available_date,
                   challenger.algorithm_code, challenger.model_version,
                   challenger.universe_rank, challenger.universe_percentile,
                   challenger.universe_count, challenger.artifact_checksum
            from latest_inference
            join daily_challenger_model_score challenger
              on challenger.inference_run_id=latest_inference.id
             and challenger.ts_code=%s
            order by challenger.algorithm_code
            """,
            (factor_date, ts_code),
        ).fetchall()
        challenger_scores = {
            str(row["algorithm_code"]): {
                "model_version": row["model_version"],
                "universe_rank": int(row["universe_rank"]),
                "universe_percentile": row["universe_percentile"],
                "universe_count": int(row["universe_count"]),
                "artifact_checksum": row["artifact_checksum"],
            }
            for row in challenger_rows
        }
        return {
            **dict(score),
            "metrics": {str(row["period"]): dict(row) for row in metrics},
            "contributions": [dict(row) for row in contributions],
            "challenger_scores": {
                "inference_run_id": str(challenger_rows[0]["inference_run_id"]),
                "model_run_id": str(challenger_rows[0]["model_run_id"]),
                "factor_trade_date": challenger_rows[0]["factor_trade_date"],
                "signal_available_date": challenger_rows[0]["signal_available_date"],
                "algorithms": challenger_scores,
                "research_only": True,
                "affects_rating": False,
            }
            if challenger_rows
            else {},
        }

    def security_bollinger_rows(
        self,
        ts_code: str,
        end_date: date,
        limit: int = 280,
    ) -> list[dict[str, Any]]:
        return list(
            self.connection.execute(
                """
                select snapshot.ts_code,
                       snapshot.trade_date,
                       snapshot.hfq_close,
                       bar.open * factor.adj_factor as hfq_open,
                       bar.high * factor.adj_factor as hfq_high,
                       bar.low * factor.adj_factor as hfq_low,
                       bar.amount,
                       factor.adj_factor,
                       snapshot.liquidity_20,
                       snapshot.is_suspended,
                       snapshot.has_positive_volume,
                       snapshot.observed_tradeable,
                       snapshot.factor_version,
                       snapshot.quality_status,
                       bar.source as price_source
                from daily_factor_snapshot snapshot
                join daily_bar bar
                  on bar.ts_code = snapshot.ts_code
                 and bar.trade_date = snapshot.trade_date
                 and bar.quality_status = 'valid'
                join adjustment_factor factor
                  on factor.ts_code = snapshot.ts_code
                 and factor.trade_date = snapshot.trade_date
                 and factor.quality_status = 'valid'
                where snapshot.ts_code = %s
                  and snapshot.trade_date <= %s
                  and snapshot.quality_status = 'valid'
                  and snapshot.hfq_close > 0
                order by snapshot.trade_date desc
                limit %s
                """,
                (ts_code, end_date, limit),
            ).fetchall()
        )

    def market_factor_style(self) -> tuple[date | None, list[dict[str, Any]]]:
        rows = self.connection.execute(
            """
            with latest as (
                select least(
                    (
                        select max(processed.trade_date)
                        from daily_factor_processed processed
                    ),
                    (
                        select max(bar.trade_date)
                        from daily_bar bar
                        where bar.quality_status='valid'
                          and bar.pct_change is not null
                    )
                ) as trade_date
            ), factor_values as (
                select processed.ts_code, processed.trade_date, bar.pct_change,
                       value.factor_code, value.exposure
                from latest
                join daily_factor_processed processed
                  on processed.trade_date=latest.trade_date
                join daily_bar bar
                  on bar.ts_code=processed.ts_code
                 and bar.trade_date=processed.trade_date
                 and bar.quality_status='valid'
                cross join lateral (values
                    ('momentum_20', processed.momentum_20_neutralized),
                    ('reversal_5', processed.reversal_5_neutralized),
                    ('volatility_20', processed.volatility_20_neutralized),
                    ('liquidity_20', processed.liquidity_20_neutralized),
                    ('size_log_mv', processed.size_log_mv_neutralized)
                ) value(factor_code, exposure)
                where value.exposure is not null and bar.pct_change is not null
            ), ranked as (
                select *, ntile(5) over (
                    partition by factor_code order by exposure
                ) as bucket
                from factor_values
            )
            select trade_date, factor_code,
                   avg(pct_change) filter (where bucket=1) as low_return,
                   avg(pct_change) filter (where bucket=5) as high_return,
                   avg(pct_change) filter (where bucket=5)
                     - avg(pct_change) filter (where bucket=1) as spread,
                   count(*) filter (where bucket=1)::int as low_sample_count,
                   count(*) filter (where bucket=5)::int as high_sample_count
            from ranked
            group by trade_date, factor_code
            order by array_position(
                array['momentum_20','reversal_5','volatility_20',
                      'liquidity_20','size_log_mv'], factor_code
            )
            """
        ).fetchall()
        return (rows[0]["trade_date"] if rows else None, rows)

    def adjustment_factor_series(
        self,
        ts_code: str,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select ts_code, trade_date, adj_factor, source,
                   source_batch_id, quality_status
            from adjustment_factor
            where ts_code = %s
              and (%s::date is null or trade_date >= %s)
              and (%s::date is null or trade_date <= %s)
            order by trade_date desc
            limit %s
            """,
            (ts_code, start_date, start_date, end_date, end_date, limit),
        ).fetchall()

    def dividend_events(
        self,
        ts_code: str,
        as_of: date,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select event_key, ts_code, end_date, ann_date, known_at, div_proc,
                   stk_div, stk_bo_rate, stk_co_rate, cash_div, cash_div_tax,
                   record_date, ex_date, pay_date, div_listdate, imp_ann_date,
                   base_date, base_share, source, quality_status
            from dividend_event
            where ts_code = %s
              and known_at <= %s
            order by known_at desc, end_date desc
            limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()

    def security_market_evidence(
        self,
        ts_code: str,
        as_of: date,
        limit: int = 30,
    ) -> dict[str, list[dict[str, Any]]]:
        moneyflow = self.connection.execute(
            """
            select ts_code, trade_date, buy_sm_amount, sell_sm_amount,
                   buy_md_amount, sell_md_amount, buy_lg_amount, sell_lg_amount,
                   buy_elg_amount, sell_elg_amount, net_mf_amount,
                   source, source_batch_id, quality_status, availability_scope
            from security_moneyflow_daily
            where ts_code=%s and trade_date<=%s and quality_status='valid'
            order by trade_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        margin = self.connection.execute(
            """
            select ts_code, trade_date, exchange_id, financing_balance,
                   financing_buy, financing_repay,
                   securities_lending_balance,
                   securities_lending_balance_volume,
                   securities_lending_sell_volume,
                   securities_lending_repay_volume, margin_balance,
                   source, source_batch_id, quality_status, availability_scope
            from security_margin_daily
            where ts_code=%s and trade_date<=%s and quality_status='valid'
            order by trade_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        index_weights = self.connection.execute(
            """
            select distinct on (index_code) index_code, con_code, trade_date,
                   weight, source, source_batch_id, quality_status
            from index_constituent_weight
            where con_code=%s and trade_date<=%s and quality_status='valid'
            order by index_code, trade_date desc
            """,
            (ts_code, as_of),
        ).fetchall()
        disclosures = self.connection.execute(
            """
            select event_key, announcement_date, report_period, planned_date,
                   actual_date, previous_date, source, quality_status
            from security_disclosure_schedule
            where ts_code=%s and announcement_date<=%s and quality_status='valid'
            order by coalesce(actual_date, planned_date, report_period) desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        share_float = self.connection.execute(
            """
            select event_key, announcement_date, float_date, float_share,
                   float_ratio, holder_name, share_type, source, quality_status
            from security_share_float_event
            where ts_code=%s and announcement_date<=%s and quality_status='valid'
            order by float_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        dragon_daily = self.connection.execute(
            """
            select event_key, trade_date, close, pct_change, turnover_rate,
                   amount, l_sell, l_buy, l_amount, net_amount, net_rate,
                   amount_rate, reason, source, quality_status, availability_scope
            from security_dragon_tiger_daily
            where ts_code=%s and trade_date<=%s and quality_status='valid'
            order by trade_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        dragon_seats = self.connection.execute(
            """
            select event_key, trade_date, exalter, side, buy_amount, buy_rate,
                   sell_amount, sell_rate, net_buy, reason, source,
                   quality_status, availability_scope
            from security_dragon_tiger_seat
            where ts_code=%s and trade_date<=%s and quality_status='valid'
            order by trade_date desc, side, abs(net_buy) desc nulls last limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        pledge = self.connection.execute(
            """
            select ts_code, end_date, observed_on, pledge_count,
                   unrestricted_pledged_shares, restricted_pledged_shares,
                   total_shares, pledge_ratio, source, source_batch_id,
                   quality_status, availability_scope
            from security_pledge_snapshot
            where ts_code=%s and observed_on<=%s and quality_status='valid'
            order by observed_on desc, end_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        repurchase = self.connection.execute(
            """
            select event_key, announcement_date, end_date, process, expiry_date,
                   volume, amount_yuan, high_limit, low_limit,
                   source, quality_status
            from security_repurchase_event
            where ts_code=%s and announcement_date<=%s and quality_status='valid'
            order by announcement_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        holder_trades = self.connection.execute(
            """
            select event_key, announcement_date, holder_name, holder_type,
                   direction, change_volume, change_ratio, after_share,
                   after_ratio, average_price, total_share, begin_date,
                   close_date, source, quality_status
            from security_holder_trade_event
            where ts_code=%s and announcement_date<=%s and quality_status='valid'
            order by announcement_date desc limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        broker_recommendations = self.connection.execute(
            """
            select recommendation_month, broker, security_name,
                   first_observed_on, source, quality_status
            from broker_monthly_recommendation
            where ts_code=%s and first_observed_on<=%s
              and quality_status='valid'
            order by recommendation_month desc, broker limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()
        concepts = self.connection.execute(
            """
            select membership.concept_code, master.concept_name,
                   membership.weight, membership.in_date, membership.out_date,
                   membership.is_current, membership.source,
                   membership.quality_status
            from market_concept_membership membership
            join market_concept_master master
              on master.concept_code=membership.concept_code
            where membership.ts_code=%s
              and membership.quality_status='valid'
              and (membership.in_date is null or membership.in_date<=%s)
              and (membership.out_date is null or membership.out_date>=%s)
            order by membership.is_current desc, master.concept_name
            limit %s
            """,
            (ts_code, as_of, as_of, limit),
        ).fetchall()
        return {
            "moneyflow": list(moneyflow),
            "margin": list(margin),
            "index_weights": list(index_weights),
            "disclosures": list(disclosures),
            "share_float": list(share_float),
            "dragon_tiger": list(dragon_daily),
            "dragon_tiger_seats": list(dragon_seats),
            "pledge": list(pledge),
            "repurchase": list(repurchase),
            "holder_trades": list(holder_trades),
            "broker_recommendations": list(broker_recommendations),
            "concepts": list(concepts),
        }

    def market_capital_flow_overview(self) -> dict[str, Any]:
        latest = self.connection.execute(
            """
            select greatest(
                coalesce(
                    (select max(trade_date) from market_industry_moneyflow_daily),
                    date '1900-01-01'
                ),
                coalesce(
                    (select max(trade_date) from market_concept_moneyflow_daily),
                    date '1900-01-01'
                )
            ) as trade_date
            """
        ).fetchone()
        trade_date = latest["trade_date"] if latest else None
        if trade_date is None or str(trade_date) == "1900-01-01":
            return {"trade_date": None, "industries": [], "concepts": []}
        industries = self.connection.execute(
            """
            select industry_code as code, industry_name as name, pct_change,
                   net_inflow_yuan, lead_stock_name, company_count, source,
                   availability_scope
            from market_industry_moneyflow_daily
            where trade_date=%s and quality_status='valid'
            order by net_inflow_yuan desc nulls last
            limit 6
            """,
            (trade_date,),
        ).fetchall()
        concepts = self.connection.execute(
            """
            select concept_code as code, concept_name as name, pct_change,
                   net_inflow_yuan, lead_stock_name, company_count, source,
                   availability_scope
            from market_concept_moneyflow_daily
            where trade_date=%s and quality_status='valid'
            order by net_inflow_yuan desc nulls last
            limit 6
            """,
            (trade_date,),
        ).fetchall()
        return {
            "trade_date": trade_date,
            "industries": list(industries),
            "concepts": list(concepts),
        }

    def trading_halt_events(
        self,
        ts_code: str,
        as_of: date,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select event_key, ts_code, trade_date, suspend_type,
                   suspend_timing, known_at, source, quality_status
            from trading_halt_event
            where ts_code = %s
              and known_at <= %s
            order by trade_date desc, suspend_type
            limit %s
            """,
            (ts_code, as_of, limit),
        ).fetchall()

    def list_factor_definitions(self) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select factor_code, factor_name, category, formula,
                   lookback_trade_days, direction, version, status, updated_at
            from factor_definition
            order by category, factor_code
            """
        ).fetchall()

    def factor_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                (select count(*) from factor_definition where status = 'active')
                    as active_factor_count,
                summary.snapshot_count,
                summary.valid_snapshot_count,
                summary.warmup_snapshot_count,
                summary.input_mismatch_count,
                summary.observed_tradeable_count,
                summary.earliest_trade_date,
                summary.latest_trade_date,
                summary.covered_trade_days,
                summary.covered_securities,
                run.completed_at as last_calculated_at,
                summary.factor_version
            from factor_dataset_summary summary
            join factor_calculation_run run
              on run.id = summary.calculation_run_id
            order by summary.calculated_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def factor_snapshot_series(
        self,
        ts_code: str,
        start_date: date | None,
        end_date: date | None,
        qfq_anchor_date: date,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select snapshot.ts_code, snapshot.trade_date,
                   snapshot.signal_available_date, snapshot.raw_close,
                   snapshot.hfq_close,
                   case
                       when anchor.adj_factor > 0
                       then snapshot.hfq_close / anchor.adj_factor
                   end as qfq_close,
                   snapshot.return_1d, snapshot.momentum_20, snapshot.reversal_5,
                   volatility_20, liquidity_20, size_log_mv, is_suspended,
                   has_positive_volume, observed_tradeable, factor_version,
                   quality_status, calculated_at
            from daily_factor_snapshot snapshot
            left join lateral (
                select adj_factor
                from adjustment_factor
                where ts_code = snapshot.ts_code
                  and trade_date <= %s
                order by trade_date desc
                limit 1
            ) anchor on true
            where snapshot.ts_code = %s
              and (%s::date is null or snapshot.trade_date >= %s)
              and (%s::date is null or snapshot.trade_date <= %s)
            order by snapshot.trade_date desc
            limit %s
            """,
            (
                qfq_anchor_date,
                ts_code,
                start_date,
                start_date,
                end_date,
                end_date,
                limit,
            ),
        ).fetchall()

    def get_factor_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select id, status, requested_start, requested_end, factor_version,
                   row_count, error_message, started_at, completed_at
            from factor_calculation_run
            where id = %s
            """,
            (run_id,),
        ).fetchone()

    def get_factor_research_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select id, status, stage, progress_percent,
                   requested_start, requested_end, preprocessing_version,
                   processed_row_count, evaluation_row_count,
                   error_message, started_at, completed_at
            from factor_research_run
            where id = %s
            """,
            (run_id,),
        ).fetchone()

    def factor_research_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            with latest_run as (
                select id, status, stage, progress_percent
                from factor_research_run
                order by started_at desc
                limit 1
            )
            select
                summary.preprocessing_version,
                summary.processed_row_count,
                summary.processed_trade_days,
                summary.processed_securities,
                summary.evaluation_row_count,
                summary.earliest_trade_date,
                summary.latest_trade_date,
                summary.calculated_at,
                run.id as calculation_run_id,
                run.status,
                run.completed_at,
                latest_run.id as latest_run_id,
                latest_run.status as latest_run_status,
                latest_run.stage as latest_run_stage,
                latest_run.progress_percent as latest_run_progress_percent
            from factor_research_dataset_summary summary
            join factor_research_run run
              on run.id = summary.calculation_run_id
            left join latest_run on true
            order by summary.calculated_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def factor_evaluation_summary(
        self,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            select
                evaluation.factor_code,
                definition.factor_name,
                definition.direction,
                evaluation.horizon_days,
                count(*)::integer as evaluated_trade_days,
                min(evaluation.trade_date) as earliest_trade_date,
                max(evaluation.trade_date) as latest_trade_date,
                avg(evaluation.sample_count)::double precision
                    as average_sample_count,
                avg(evaluation.ic)::double precision as mean_ic,
                stddev_samp(evaluation.ic)::double precision as ic_stddev,
                case
                    when stddev_samp(evaluation.ic) > 0
                    then (
                        avg(evaluation.ic)
                        / stddev_samp(evaluation.ic)
                    )::double precision
                end as icir,
                avg(evaluation.rank_ic)::double precision as mean_rank_ic,
                stddev_samp(evaluation.rank_ic)::double precision
                    as rank_ic_stddev,
                case
                    when stddev_samp(evaluation.rank_ic) > 0
                    then (
                        avg(evaluation.rank_ic)
                        / stddev_samp(evaluation.rank_ic)
                    )::double precision
                end as rank_icir,
                avg(
                    case when evaluation.rank_ic > 0 then 1.0 else 0.0 end
                )::double precision as positive_rank_ic_ratio,
                avg(evaluation.q1_return)::double precision as mean_q1_return,
                avg(evaluation.q2_return)::double precision as mean_q2_return,
                avg(evaluation.q3_return)::double precision as mean_q3_return,
                avg(evaluation.q4_return)::double precision as mean_q4_return,
                avg(evaluation.q5_return)::double precision as mean_q5_return,
                avg(evaluation.long_short_return)::double precision
                    as mean_long_short_return
            from factor_daily_evaluation evaluation
            join factor_definition definition
              on definition.factor_code = evaluation.factor_code
            where evaluation.evaluation_available_date <= %s
            group by
                evaluation.factor_code,
                definition.factor_name,
                definition.direction,
                evaluation.horizon_days
            order by evaluation.factor_code, evaluation.horizon_days
            """,
            (as_of,),
        ).fetchall()

    def factor_evaluation_series(
        self,
        factor_code: str,
        horizon_days: int,
        as_of: date,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with available as (
                select
                    trade_date, evaluation_available_date,
                    sample_count, ic, rank_ic,
                    q1_return, q2_return, q3_return, q4_return, q5_return,
                    long_short_return, preprocessing_version,
                    avg(ic) over (
                        order by trade_date
                        rows between 59 preceding and current row
                    )::double precision as rolling_60_ic,
                    avg(rank_ic) over (
                        order by trade_date
                        rows between 59 preceding and current row
                    )::double precision as rolling_60_rank_ic,
                    count(ic) over (
                        order by trade_date
                        rows between 59 preceding and current row
                    ) as rolling_observations
                from factor_daily_evaluation
                where factor_code = %s
                  and horizon_days = %s
                  and evaluation_available_date <= %s
                  and (%s::date is null or trade_date >= %s)
                  and (%s::date is null or trade_date <= %s)
            )
            select
                trade_date, evaluation_available_date,
                sample_count, ic, rank_ic,
                q1_return, q2_return, q3_return, q4_return, q5_return,
                long_short_return,
                case when rolling_observations = 60 then rolling_60_ic end
                    as rolling_60_ic,
                case when rolling_observations = 60
                    then rolling_60_rank_ic
                end as rolling_60_rank_ic,
                preprocessing_version
            from available
            order by trade_date desc
            limit %s
            """,
            (
                factor_code,
                horizon_days,
                as_of,
                start_date,
                start_date,
                end_date,
                end_date,
                limit,
            ),
        ).fetchall()

    def factor_candidate_diagnostics(
        self,
        factor_code: str,
        as_of: date,
    ) -> dict[str, Any] | None:
        candidate = self.connection.execute(
            """
            select candidate.factor_code, candidate.source_research_run_id,
                   candidate.candidate_version,
                   candidate.preprocessing_contract,
                   candidate.lifecycle_status, candidate.production_weight,
                   candidate.production_ranking_enabled,
                   candidate.automatic_execution_allowed
            from fundamental_factor_candidate_definition candidate
            where candidate.factor_code = %s
            """,
            (factor_code,),
        ).fetchone()
        if candidate is None:
            return None

        result = dict(candidate)
        backtest = self.connection.execute(
            """
            select run.id as backtest_run_id, run.backtest_version,
                   run.evaluation_start, run.evaluation_end,
                   run.completed_at,
                   summary.observation_periods,
                   summary.gross_compound_return,
                   summary.net_compound_return,
                   summary.maximum_drawdown,
                   summary.average_turnover,
                   summary.total_transaction_cost_cny,
                   summary.positive_net_period_ratio,
                   summary.point_in_time_violation_count,
                   summary.lineage_gap_count,
                   summary.evidence_status, summary.reasons
            from fundamental_factor_cost_backtest_run run
            join fundamental_factor_cost_backtest_summary summary
              on summary.backtest_run_id = run.id
             and summary.factor_code = %s
            where run.status = 'succeeded'
              and run.source_research_run_id = %s
              and run.completed_at < (%s::date + interval '1 day')
            order by run.completed_at desc
            limit 1
            """,
            (
                factor_code,
                candidate["source_research_run_id"],
                as_of,
            ),
        ).fetchone()
        if backtest is None:
            return result

        result.update(dict(backtest))
        snapshot = self.connection.execute(
            """
            select count(*)::bigint as standardized_snapshot_count,
                   count(distinct snapshot_date)::integer as snapshot_periods,
                   min(snapshot_date) as factor_trade_date_start,
                   max(snapshot_date) as factor_trade_date_end
            from fundamental_factor_candidate_snapshot
            where research_run_id = %s
              and factor_code = %s
            """,
            (candidate["source_research_run_id"], factor_code),
        ).fetchone()
        period = self.connection.execute(
            """
            select count(*)::integer as available_periods,
                   max(evaluation_available_date)
                       as evaluation_available_date_end
            from fundamental_factor_cost_backtest_period
            where backtest_run_id = %s
              and factor_code = %s
              and evaluation_available_date <= %s
            """,
            (backtest["backtest_run_id"], factor_code, as_of),
        ).fetchone()
        if snapshot is not None:
            result.update(dict(snapshot))
        if period is not None:
            result.update(dict(period))
        return result

    def get_linear_model_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select
                id, model_version, status, governance_status,
                stage, progress_percent, preprocessing_version,
                primary_horizon_days,
                train_start, train_end, train_half_a_end,
                validation_start, validation_end,
                test_start, test_end,
                minimum_signal_amount_cny, top_n,
                rebalance_interval_days, round_trip_cost_bps,
                scored_row_count, evaluation_row_count,
                rebalance_row_count, validation_gate_passed,
                configuration, error_message, started_at, completed_at
            from linear_factor_model_run
            where id = %s
            """,
            (run_id,),
        ).fetchone()

    def linear_model_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                id as run_id,
                model_version,
                status,
                governance_status,
                stage,
                progress_percent,
                preprocessing_version,
                primary_horizon_days,
                train_start,
                train_end,
                validation_start,
                validation_end,
                test_start,
                test_end,
                minimum_signal_amount_cny,
                top_n,
                rebalance_interval_days,
                round_trip_cost_bps,
                scored_row_count,
                evaluation_row_count,
                rebalance_row_count,
                validation_gate_passed,
                completed_at
            from linear_factor_model_run
            order by started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def linear_model_weights(self) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from linear_factor_model_run
                order by started_at desc
                limit 1
            )
            select
                weight.factor_code,
                definition.factor_name,
                weight.train_half_a_days,
                weight.train_half_a_mean_rank_ic,
                weight.train_half_b_days,
                weight.train_half_b_mean_rank_ic,
                weight.included,
                weight.learned_sign,
                weight.weight,
                weight.exclusion_reason
            from linear_factor_model_weight weight
            join latest on latest.id = weight.run_id
            join factor_definition definition
              on definition.factor_code = weight.factor_code
            order by weight.factor_code
            """
        ).fetchall()

    def linear_model_period_metrics(self, as_of: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from linear_factor_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                evaluation.period,
                evaluation.horizon_days,
                count(*)::integer as evaluated_trade_days,
                avg(evaluation.sample_count)::double precision
                    as average_sample_count,
                avg(evaluation.ic)::double precision as mean_ic,
                (
                    avg(evaluation.ic)
                    / nullif(stddev_samp(evaluation.ic), 0)
                )::double precision as icir,
                avg(evaluation.rank_ic)::double precision as mean_rank_ic,
                (
                    avg(evaluation.rank_ic)
                    / nullif(stddev_samp(evaluation.rank_ic), 0)
                )::double precision as rank_icir,
                avg(
                    case when evaluation.rank_ic > 0 then 1.0 else 0.0 end
                )::double precision as positive_rank_ic_ratio,
                avg(evaluation.q1_return)::double precision
                    as mean_q1_return,
                avg(evaluation.q5_return)::double precision
                    as mean_q5_return,
                avg(evaluation.long_short_return)::double precision
                    as mean_long_short_return,
                min(evaluation.trade_date) as earliest_trade_date,
                max(evaluation.trade_date) as latest_trade_date
            from linear_factor_model_daily_evaluation evaluation
            join latest on latest.id = evaluation.run_id
            where evaluation.evaluation_available_date <= %s
            group by evaluation.period, evaluation.horizon_days
            order by
                case evaluation.period
                    when 'train' then 1
                    when 'validation' then 2
                    else 3
                end,
                evaluation.horizon_days
            """,
            (as_of,),
        ).fetchall()

    def linear_model_portfolio_metrics(self, as_of: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from linear_factor_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                evaluation.period,
                count(*)::integer as rebalance_count,
                avg(evaluation.selected_count)::double precision
                    as average_selected_count,
                avg(evaluation.one_way_turnover)::double precision
                    as average_one_way_turnover,
                avg(evaluation.gross_return)::double precision
                    as mean_gross_return,
                avg(evaluation.net_return)::double precision
                    as mean_net_return,
                (
                    exp(sum(ln(1 + evaluation.gross_return))) - 1
                )::double precision as cumulative_gross_return,
                (
                    exp(sum(ln(1 + evaluation.net_return))) - 1
                )::double precision as cumulative_net_return,
                avg(
                    case when evaluation.net_return > 0 then 1.0 else 0.0 end
                )::double precision as positive_net_return_ratio,
                min(evaluation.net_return)::double precision
                    as worst_net_return
            from linear_factor_model_rebalance_evaluation evaluation
            join latest on latest.id = evaluation.run_id
            where evaluation.evaluation_available_date <= %s
              and evaluation.gross_return > -1
              and evaluation.net_return > -1
            group by evaluation.period
            order by
                case evaluation.period
                    when 'validation' then 1
                    else 2
                end
            """,
            (as_of,),
        ).fetchall()

    def linear_model_rebalances(self, as_of: date, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from linear_factor_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                evaluation.period,
                evaluation.signal_trade_date,
                evaluation.entry_date,
                evaluation.exit_date,
                evaluation.evaluation_available_date,
                evaluation.selected_count,
                evaluation.overlap_count,
                evaluation.one_way_turnover,
                evaluation.gross_return,
                evaluation.friction_cost,
                evaluation.net_return
            from linear_factor_model_rebalance_evaluation evaluation
            join latest on latest.id = evaluation.run_id
            where evaluation.evaluation_available_date <= %s
            order by evaluation.signal_trade_date desc
            limit %s
            """,
            (as_of, limit),
        ).fetchall()

    def linear_model_rebalance_constituents(
        self, signal_trade_date: date, as_of: date
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from linear_factor_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                constituent.period,
                constituent.signal_trade_date,
                constituent.ts_code,
                master.name,
                constituent.selection_rank,
                constituent.model_score,
                constituent.signal_amount_cny,
                constituent.entry_date,
                constituent.exit_date,
                constituent.evaluation_available_date,
                constituent.forward_return_5
            from linear_factor_model_rebalance_constituent constituent
            join latest on latest.id = constituent.run_id
            join security_master master
              on master.ts_code = constituent.ts_code
            where constituent.signal_trade_date = %s
              and constituent.evaluation_available_date <= %s
            order by constituent.selection_rank
            """,
            (signal_trade_date, as_of),
        ).fetchall()

    def get_turnover_control_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select
                id, base_model_run_id, model_version,
                status, governance_status, stage, progress_percent,
                evaluation_start, evaluation_end,
                target_size, retention_rank,
                rebalance_interval_days, holding_horizon_days,
                minimum_signal_amount_cny, round_trip_cost_bps,
                rebalance_row_count, constituent_row_count,
                shadow_gate_passed, configuration, error_message,
                started_at, completed_at
            from turnover_control_model_run
            where id = %s
            """,
            (run_id,),
        ).fetchone()

    def turnover_control_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                id as run_id,
                base_model_run_id,
                model_version,
                status,
                governance_status,
                stage,
                progress_percent,
                evaluation_start,
                evaluation_end,
                target_size,
                retention_rank,
                rebalance_interval_days,
                holding_horizon_days,
                minimum_signal_amount_cny,
                round_trip_cost_bps,
                rebalance_row_count,
                constituent_row_count,
                shadow_gate_passed,
                completed_at
            from turnover_control_model_run
            order by started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def turnover_control_metrics(self, as_of: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from turnover_control_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                metric.variant,
                metric.fold_label,
                metric.fold_start,
                metric.fold_end,
                metric.rebalance_count,
                metric.average_selected_count,
                metric.average_one_way_turnover,
                metric.mean_gross_return,
                metric.mean_net_return,
                metric.cumulative_gross_return,
                metric.cumulative_net_return,
                metric.positive_net_return_ratio,
                metric.worst_net_return
            from turnover_control_period_metric metric
            join latest on latest.id = metric.run_id
            where metric.fold_end <= %s
            order by
                case when metric.fold_label = 'aggregate' then 0 else 1 end,
                metric.fold_start,
                metric.variant
            """,
            (as_of,),
        ).fetchall()

    def turnover_control_rebalances(self, as_of: date, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from turnover_control_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                evaluation.variant,
                evaluation.fold_year,
                evaluation.signal_trade_date,
                evaluation.entry_date,
                evaluation.exit_date,
                evaluation.evaluation_available_date,
                evaluation.selected_count,
                evaluation.overlap_count,
                evaluation.one_way_turnover,
                evaluation.gross_return,
                evaluation.friction_cost,
                evaluation.net_return
            from turnover_control_rebalance_evaluation evaluation
            join latest on latest.id = evaluation.run_id
            where evaluation.evaluation_available_date <= %s
            order by evaluation.signal_trade_date desc, evaluation.variant
            limit %s
            """,
            (as_of, limit),
        ).fetchall()

    def turnover_control_constituents(
        self,
        signal_trade_date: date,
        variant: str,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from turnover_control_model_run
                where status = 'succeeded'
                order by completed_at desc
                limit 1
            )
            select
                constituent.variant,
                constituent.fold_year,
                constituent.signal_trade_date,
                constituent.ts_code,
                master.name,
                constituent.candidate_rank,
                constituent.selection_reason,
                constituent.model_score,
                constituent.signal_amount_cny,
                constituent.entry_date,
                constituent.exit_date,
                constituent.evaluation_available_date,
                constituent.forward_return_10
            from turnover_control_rebalance_constituent constituent
            join latest on latest.id = constituent.run_id
            join security_master master
              on master.ts_code = constituent.ts_code
            where constituent.signal_trade_date = %s
              and constituent.variant = %s
              and constituent.evaluation_available_date <= %s
            order by constituent.candidate_rank
            """,
            (signal_trade_date, variant, as_of),
        ).fetchall()

    def get_score_stability_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select
                id, base_model_run_id, model_version,
                status, governance_status, stage, progress_percent,
                evaluation_start, evaluation_end,
                smoothing_window_days, target_size, max_replacements,
                rebalance_interval_days, holding_horizon_days,
                minimum_signal_amount_cny, round_trip_cost_bps,
                rebalance_row_count, constituent_row_count,
                shadow_gate_passed, configuration, error_message,
                started_at, completed_at
            from score_stability_model_run
            where id=%s
            """,
            (run_id,),
        ).fetchone()

    def score_stability_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                id as run_id,
                base_model_run_id,
                model_version,
                status,
                governance_status,
                stage,
                progress_percent,
                evaluation_start,
                evaluation_end,
                smoothing_window_days,
                target_size,
                max_replacements,
                rebalance_interval_days,
                holding_horizon_days,
                minimum_signal_amount_cny,
                round_trip_cost_bps,
                rebalance_row_count,
                constituent_row_count,
                shadow_gate_passed,
                completed_at
            from score_stability_model_run
            order by started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def score_stability_metrics(self, as_of: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from score_stability_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                metric.variant,
                metric.fold_label,
                metric.fold_start,
                metric.fold_end,
                metric.rebalance_count,
                metric.average_selected_count,
                metric.average_one_way_turnover,
                metric.mean_gross_return,
                metric.mean_net_return,
                metric.cumulative_gross_return,
                metric.cumulative_net_return,
                metric.positive_net_return_ratio,
                metric.worst_net_return
            from score_stability_period_metric metric
            join latest on latest.id=metric.run_id
            where metric.fold_end <= %s
            order by
                case when metric.fold_label='aggregate' then 0 else 1 end,
                metric.fold_start,
                metric.variant
            """,
            (as_of,),
        ).fetchall()

    def score_stability_rebalances(self, as_of: date, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from score_stability_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                evaluation.variant,
                evaluation.fold_year,
                evaluation.signal_trade_date,
                evaluation.entry_date,
                evaluation.exit_date,
                evaluation.evaluation_available_date,
                evaluation.selected_count,
                evaluation.overlap_count,
                evaluation.forced_exit_count,
                evaluation.one_way_turnover,
                evaluation.gross_return,
                evaluation.friction_cost,
                evaluation.net_return
            from score_stability_rebalance_evaluation evaluation
            join latest on latest.id=evaluation.run_id
            where evaluation.evaluation_available_date <= %s
            order by evaluation.signal_trade_date desc, evaluation.variant
            limit %s
            """,
            (as_of, limit),
        ).fetchall()

    def score_stability_constituents(
        self,
        signal_trade_date: date,
        variant: str,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from score_stability_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                constituent.variant,
                constituent.fold_year,
                constituent.signal_trade_date,
                constituent.ts_code,
                master.name,
                constituent.raw_rank,
                constituent.smoothed_rank,
                constituent.selection_reason,
                constituent.raw_score,
                constituent.smoothed_score,
                constituent.smoothing_observations,
                constituent.signal_amount_cny,
                constituent.entry_date,
                constituent.exit_date,
                constituent.evaluation_available_date,
                constituent.forward_return_10
            from score_stability_rebalance_constituent constituent
            join latest on latest.id=constituent.run_id
            join security_master master
              on master.ts_code=constituent.ts_code
            where constituent.signal_trade_date=%s
              and constituent.variant=%s
              and constituent.evaluation_available_date <= %s
            order by constituent.smoothed_rank
            """,
            (signal_trade_date, variant, as_of),
        ).fetchall()

    def get_executable_portfolio_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select *
            from executable_portfolio_model_run
            where id=%s
            """,
            (run_id,),
        ).fetchone()

    def executable_portfolio_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                id as run_id,
                base_model_run_id,
                base_score_stability_run_id,
                tradeability_run_id,
                model_version,
                status,
                governance_status,
                stage,
                progress_percent,
                evaluation_start,
                evaluation_end,
                smoothing_window_days,
                target_size,
                max_active_replacements,
                rebalance_interval_days,
                holding_horizon_days,
                minimum_signal_amount_cny,
                round_trip_cost_bps,
                rebalance_row_count,
                constituent_row_count,
                order_audit_row_count,
                blocked_buy_row_count,
                blocked_sell_row_count,
                missing_snapshot_row_count,
                illegal_execution_row_count,
                unevaluable_rebalance_count,
                shadow_gate_passed,
                completed_at
            from executable_portfolio_model_run
            order by started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def executable_portfolio_metrics(self, as_of: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from executable_portfolio_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                metric.fold_label,
                metric.fold_start,
                metric.fold_end,
                metric.rebalance_count,
                metric.evaluable_rebalance_count,
                metric.average_selected_count,
                metric.average_one_way_turnover,
                metric.mean_gross_return,
                metric.mean_net_return,
                metric.cumulative_gross_return,
                metric.cumulative_net_return,
                metric.positive_net_return_ratio,
                metric.worst_net_return,
                metric.blocked_buy_count,
                metric.blocked_sell_count
            from executable_portfolio_period_metric metric
            join latest on latest.id=metric.run_id
            where metric.fold_end <= %s
            order by
                case when metric.fold_label='aggregate' then 0 else 1 end,
                metric.fold_start
            """,
            (as_of,),
        ).fetchall()

    def executable_portfolio_rebalances(self, as_of: date, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from executable_portfolio_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                evaluation.fold_year,
                evaluation.signal_trade_date,
                evaluation.execution_trade_date,
                evaluation.exit_date,
                evaluation.evaluation_available_date,
                evaluation.selected_count,
                evaluation.retained_count,
                evaluation.requested_active_exit_count,
                evaluation.forced_exit_count,
                evaluation.executed_sell_count,
                evaluation.blocked_sell_count,
                evaluation.executed_buy_count,
                evaluation.blocked_buy_count,
                evaluation.missing_snapshot_count,
                evaluation.missing_return_count,
                evaluation.one_way_turnover,
                evaluation.gross_return,
                evaluation.friction_cost,
                evaluation.net_return,
                evaluation.evaluable
            from executable_portfolio_rebalance_evaluation evaluation
            join latest on latest.id=evaluation.run_id
            where evaluation.evaluation_available_date <= %s
            order by evaluation.signal_trade_date desc
            limit %s
            """,
            (as_of, limit),
        ).fetchall()

    def executable_portfolio_constituents(
        self,
        signal_trade_date: date,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from executable_portfolio_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                constituent.fold_year,
                constituent.signal_trade_date,
                constituent.execution_trade_date,
                constituent.ts_code,
                master.name,
                constituent.smoothed_rank,
                constituent.selection_reason,
                constituent.acquired_trade_date,
                constituent.signal_eligible,
                constituent.can_buy_at_open,
                constituent.can_sell_at_open,
                constituent.restriction_reasons,
                constituent.smoothed_score,
                constituent.signal_amount_cny,
                constituent.exit_date,
                constituent.evaluation_available_date,
                constituent.forward_return_10
            from executable_portfolio_constituent constituent
            join latest on latest.id=constituent.run_id
            join security_master master
              on master.ts_code=constituent.ts_code
            where constituent.signal_trade_date=%s
              and constituent.evaluation_available_date <= %s
            order by constituent.smoothed_rank nulls last, constituent.ts_code
            """,
            (signal_trade_date, as_of),
        ).fetchall()

    def executable_portfolio_orders(
        self,
        signal_trade_date: date,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from executable_portfolio_model_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                audit.signal_trade_date,
                audit.execution_trade_date,
                audit.sequence_number,
                audit.ts_code,
                master.name,
                audit.side,
                audit.intent_reason,
                audit.acquired_trade_date,
                audit.snapshot_found,
                audit.direction_allowed,
                audit.executed,
                audit.restriction_reasons
            from executable_portfolio_order_audit audit
            join latest on latest.id=audit.run_id
            join security_master master on master.ts_code=audit.ts_code
            where audit.signal_trade_date=%s
              and audit.execution_trade_date <= %s
            order by audit.sequence_number, audit.side, audit.ts_code
            """,
            (signal_trade_date, as_of),
        ).fetchall()

    def get_terminal_position_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select *
            from terminal_position_resolution_run
            where id=%s
            """,
            (run_id,),
        ).fetchone()

    def terminal_position_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                id as run_id,
                base_executable_run_id,
                tradeability_run_id,
                model_version,
                status,
                governance_status,
                stage,
                progress_percent,
                evaluation_start,
                evaluation_end,
                episode_count,
                retry_row_count,
                resolved_market_exit_count,
                delisted_unresolved_count,
                right_censored_count,
                data_incomplete_count,
                missing_snapshot_count,
                illegal_execution_count,
                readiness_passed,
                completed_at
            from terminal_position_resolution_run
            order by started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def terminal_position_episodes(
        self,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from terminal_position_resolution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                episode.ts_code,
                master.name,
                episode.acquired_trade_date,
                episode.first_blocked_trade_date,
                episode.first_blocked_reasons,
                episode.source_order_count,
                episode.delist_date,
                episode.retry_end_date,
                episode.resolution_status,
                episode.resolution_trade_date,
                episode.resolution_reasons,
                episode.acquisition_hfq_open,
                episode.resolution_hfq_open,
                episode.last_observable_trade_date,
                episode.last_observable_hfq_close,
                episode.realized_return,
                episode.zero_recovery_return,
                episode.last_observable_mark_return,
                episode.evaluation_available_date
            from terminal_position_episode episode
            join latest on latest.id=episode.run_id
            join security_master master on master.ts_code=episode.ts_code
            where episode.evaluation_available_date <= %s
            order by
                episode.first_blocked_trade_date,
                episode.ts_code,
                episode.acquired_trade_date
            """,
            (as_of,),
        ).fetchall()

    def terminal_position_retries(
        self,
        *,
        ts_code: str,
        acquired_trade_date: date,
        as_of: date,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from terminal_position_resolution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                retry.ts_code,
                retry.acquired_trade_date,
                retry.retry_trade_date,
                retry.sequence_number,
                retry.snapshot_found,
                retry.can_sell_at_open,
                retry.t_plus_one_satisfied,
                retry.direction_allowed,
                retry.executed,
                retry.restriction_reasons,
                retry.raw_open,
                retry.adjustment_factor,
                retry.hfq_open
            from terminal_position_daily_retry retry
            join latest on latest.id=retry.run_id
            where retry.ts_code=%s
              and retry.acquired_trade_date=%s
              and retry.retry_trade_date <= %s
            order by retry.retry_trade_date
            """,
            (ts_code, acquired_trade_date, as_of),
        ).fetchall()

    def get_portfolio_nav_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select *
            from portfolio_nav_run
            where id=%s
            """,
            (run_id,),
        ).fetchone()

    def portfolio_nav_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                run.id as run_id,
                run.base_executable_run_id,
                run.terminal_position_run_id,
                run.model_version,
                run.status,
                run.governance_status,
                run.stage,
                run.progress_percent,
                run.evaluation_start,
                run.evaluation_end,
                run.initial_unit_nav,
                run.target_size,
                run.side_cost_bps,
                run.daily_row_count,
                run.position_row_count,
                run.trade_audit_row_count,
                run.executed_trade_count,
                run.blocked_order_count,
                run.expected_duplicate_skip_count,
                run.unexpected_skip_count,
                run.corporate_action_audit_count,
                run.stale_mark_day_count,
                run.terminal_unresolved_day_count,
                run.missing_execution_price_count,
                run.negative_cash_day_count,
                run.accounting_identity_break_count,
                run.governed_nav_complete,
                run.readiness_passed,
                first_day.trade_date as first_trade_date,
                latest_day.trade_date as latest_trade_date,
                latest_day.observable_nav as latest_observable_nav,
                latest_day.zero_recovery_stress_nav as
                    latest_zero_recovery_stress_nav,
                latest_day.governed_nav as latest_governed_nav,
                latest_day.valuation_status as latest_valuation_status,
                run.completed_at
            from portfolio_nav_run run
            left join lateral (
                select daily.trade_date
                from portfolio_nav_daily daily
                where daily.run_id=run.id
                order by daily.trade_date
                limit 1
            ) first_day on true
            left join lateral (
                select
                    daily.trade_date,
                    daily.observable_nav,
                    daily.zero_recovery_stress_nav,
                    daily.governed_nav,
                    daily.valuation_status
                from portfolio_nav_daily daily
                where daily.run_id=run.id
                order by daily.trade_date desc
                limit 1
            ) latest_day on true
            order by run.started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def portfolio_nav_daily(
        self,
        *,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from portfolio_nav_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                daily.trade_date,
                daily.opening_cash,
                daily.buy_gross_notional,
                daily.sell_gross_notional,
                daily.transaction_cost,
                daily.closing_cash,
                daily.observable_position_value,
                daily.stress_position_value,
                daily.observable_nav,
                daily.zero_recovery_stress_nav,
                daily.governed_nav,
                daily.observable_daily_return,
                daily.stress_daily_return,
                daily.governed_daily_return,
                daily.position_count,
                daily.observed_mark_count,
                daily.stale_mark_count,
                daily.terminal_unresolved_count,
                daily.executed_trade_count,
                daily.blocked_order_count,
                daily.skipped_trade_count,
                daily.corporate_action_event_count,
                daily.valuation_status
            from portfolio_nav_daily daily
            join latest on latest.id=daily.run_id
            where (%s::date is null or daily.trade_date >= %s)
              and (%s::date is null or daily.trade_date <= %s)
            order by daily.trade_date
            limit %s
            """,
            (start_date, start_date, end_date, end_date, limit),
        ).fetchall()

    def portfolio_nav_positions(self, trade_date: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from portfolio_nav_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                position.ts_code,
                master.name,
                position.acquired_trade_date,
                position.economic_units,
                position.mark_status,
                position.last_observed_trade_date,
                position.hfq_close_used,
                position.observable_market_value,
                position.stress_market_value,
                position.observable_weight
            from portfolio_nav_position_daily position
            join latest on latest.id=position.run_id
            join security_master master on master.ts_code=position.ts_code
            where position.trade_date=%s
            order by position.observable_weight desc nulls last, position.ts_code
            """,
            (trade_date,),
        ).fetchall()

    def portfolio_nav_trades(self, trade_date: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from portfolio_nav_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                audit.ledger_sequence,
                audit.source_type,
                audit.source_signal_trade_date,
                audit.source_sequence_number,
                audit.source_acquired_trade_date,
                audit.ts_code,
                master.name,
                audit.side,
                audit.source_executed,
                audit.ledger_status,
                audit.economic_units,
                audit.hfq_open,
                audit.gross_notional,
                audit.transaction_cost,
                audit.cash_delta,
                audit.restriction_reasons
            from portfolio_nav_trade_audit audit
            join latest on latest.id=audit.run_id
            join security_master master on master.ts_code=audit.ts_code
            where audit.trade_date=%s
            order by audit.ledger_sequence
            """,
            (trade_date,),
        ).fetchall()

    def portfolio_nav_corporate_actions(self, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from portfolio_nav_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                audit.trade_date,
                audit.event_key,
                audit.ts_code,
                master.name,
                audit.acquired_trade_date,
                audit.end_date,
                audit.known_at,
                audit.ex_date,
                audit.cash_div,
                audit.cash_div_tax,
                audit.stock_distribution_rate,
                audit.economic_units,
                audit.accounting_treatment
            from portfolio_nav_corporate_action_audit audit
            join latest on latest.id=audit.run_id
            join security_master master on master.ts_code=audit.ts_code
            order by audit.trade_date desc, audit.ts_code
            limit %s
            """,
            (limit,),
        ).fetchall()

    def get_broker_execution_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            "select * from broker_execution_run where id=%s",
            (run_id,),
        ).fetchone()

    def broker_execution_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                run.id as run_id,
                run.base_nav_run_id,
                run.model_version,
                run.status,
                run.governance_status,
                run.stage,
                run.progress_percent,
                run.evaluation_start,
                run.evaluation_end,
                run.initial_capital_cny,
                run.target_size,
                run.board_lot_size,
                run.commission_rate,
                run.minimum_commission_cny,
                run.slippage_bps,
                run.max_participation_rate,
                run.daily_row_count,
                run.position_row_count,
                run.source_audit_row_count,
                run.executed_order_count,
                run.blocked_source_count,
                run.source_skip_count,
                run.board_lot_rejection_count,
                run.capacity_limited_buy_count,
                run.cash_limited_buy_count,
                run.capacity_rejection_count,
                run.cash_rejection_count,
                run.path_skip_count,
                run.corporate_action_count,
                run.missing_market_data_count,
                run.negative_cash_day_count,
                run.lot_violation_count,
                run.participation_violation_count,
                run.stamp_duty_violation_count,
                run.accounting_identity_break_count,
                run.terminal_unresolved_day_count,
                run.governed_nav_complete,
                run.readiness_passed,
                first_day.trade_date as first_trade_date,
                latest_day.trade_date as latest_trade_date,
                latest_day.observable_nav as latest_observable_nav,
                latest_day.zero_recovery_stress_nav as
                    latest_zero_recovery_stress_nav,
                latest_day.governed_nav as latest_governed_nav,
                latest_day.closing_cash as latest_closing_cash,
                latest_day.valuation_status as latest_valuation_status,
                totals.total_commission_amount,
                totals.total_stamp_duty_amount,
                totals.total_slippage_cost,
                run.completed_at
            from broker_execution_run run
            left join lateral (
                select daily.trade_date
                from broker_execution_daily daily
                where daily.run_id=run.id
                order by daily.trade_date
                limit 1
            ) first_day on true
            left join lateral (
                select
                    daily.trade_date,
                    daily.observable_nav,
                    daily.zero_recovery_stress_nav,
                    daily.governed_nav,
                    daily.closing_cash,
                    daily.valuation_status
                from broker_execution_daily daily
                where daily.run_id=run.id
                order by daily.trade_date desc
                limit 1
            ) latest_day on true
            left join lateral (
                select
                    coalesce(sum(daily.commission_amount), 0)
                        as total_commission_amount,
                    coalesce(sum(daily.stamp_duty_amount), 0)
                        as total_stamp_duty_amount,
                    coalesce(sum(daily.slippage_cost), 0)
                        as total_slippage_cost
                from broker_execution_daily daily
                where daily.run_id=run.id
            ) totals on true
            order by run.started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def broker_execution_daily(
        self,
        *,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from broker_execution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select daily.*
            from broker_execution_daily daily
            join latest on latest.id=daily.run_id
            where (%s::date is null or daily.trade_date >= %s)
              and (%s::date is null or daily.trade_date <= %s)
            order by daily.trade_date
            limit %s
            """,
            (start_date, start_date, end_date, end_date, limit),
        ).fetchall()

    def broker_execution_positions(self, trade_date: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from broker_execution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select position.*, master.name
            from broker_execution_position_daily position
            join latest on latest.id=position.run_id
            join security_master master on master.ts_code=position.ts_code
            where position.trade_date=%s
            order by
                position.observable_weight desc nulls last,
                position.ts_code
            """,
            (trade_date,),
        ).fetchall()

    def broker_execution_orders(self, trade_date: date) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from broker_execution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select audit.*, master.name
            from broker_execution_order_audit audit
            join latest on latest.id=audit.run_id
            join security_master master on master.ts_code=audit.ts_code
            where audit.trade_date=%s
            order by audit.ledger_sequence
            """,
            (trade_date,),
        ).fetchall()

    def broker_execution_corporate_actions(self, limit: int) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from broker_execution_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select action.*, master.name
            from broker_execution_corporate_action action
            join latest on latest.id=action.run_id
            join security_master master on master.ts_code=action.ts_code
            order by action.ex_date desc, action.ts_code
            limit %s
            """,
            (limit,),
        ).fetchall()

    def get_risk_monitor_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            "select * from risk_monitor_run where id=%s",
            (run_id,),
        ).fetchone()

    def risk_monitor_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                run.id as run_id,
                run.base_broker_run_id,
                run.model_version,
                run.status,
                run.governance_status,
                run.stage,
                run.progress_percent,
                run.evaluation_start,
                run.evaluation_end,
                run.forward_boundary_date,
                run.market_data_latest_date,
                run.historical_baseline_day_count,
                run.forward_observation_day_count,
                run.forward_lineage_gap_day_count,
                run.daily_row_count,
                run.alert_row_count,
                run.critical_alert_row_count,
                run.warning_alert_row_count,
                run.factor_coverage_pass_day_count,
                run.attribution_identity_break_count,
                run.point_in_time_violation_count,
                run.industry_attribution_enabled,
                run.official_benchmark_enabled,
                run.readiness_passed,
                latest.trade_date as latest_trade_date,
                latest.available_date as latest_available_date,
                latest.observable_nav as latest_observable_nav,
                latest.observable_return as latest_observable_return,
                latest.universe_equal_weight_return as
                    latest_universe_equal_weight_return,
                latest.active_return as latest_active_return,
                latest.volatility_20_annualized as
                    latest_volatility_20_annualized,
                latest.volatility_60_annualized as
                    latest_volatility_60_annualized,
                latest.tracking_error_60_annualized as
                    latest_tracking_error_60_annualized,
                latest.beta_60 as latest_beta_60,
                latest.drawdown as latest_drawdown,
                latest.cash_weight as latest_cash_weight,
                latest.maximum_security_weight as
                    latest_maximum_security_weight,
                latest.top10_weight as latest_top10_weight,
                latest.factor_coverage_weight as
                    latest_factor_coverage_weight,
                latest.alert_count as latest_alert_count,
                broker_latest.zero_recovery_stress_nav as
                    latest_zero_recovery_stress_nav,
                broker_latest.governed_nav as latest_governed_nav,
                broker_latest.valuation_status as latest_valuation_status,
                broker_latest.terminal_unresolved_count as
                    latest_terminal_unresolved_count,
                totals.total_reference_market_pnl,
                totals.total_active_timing_residual_pnl,
                totals.total_dividend_pnl,
                totals.total_commission_drag,
                totals.total_stamp_duty_drag,
                totals.total_slippage_drag,
                totals.total_net_pnl,
                run.completed_at
            from risk_monitor_run run
            left join lateral (
                select *
                from risk_monitor_daily daily
                where daily.run_id=run.id
                order by daily.trade_date desc
                limit 1
            ) latest on true
            left join lateral (
                select
                    daily.zero_recovery_stress_nav,
                    daily.governed_nav,
                    daily.valuation_status,
                    daily.terminal_unresolved_count
                from broker_execution_daily daily
                where daily.run_id=run.base_broker_run_id
                  and daily.trade_date=latest.trade_date
                limit 1
            ) broker_latest on true
            left join lateral (
                select
                    coalesce(sum(daily.reference_market_pnl), 0)
                        as total_reference_market_pnl,
                    coalesce(sum(daily.active_timing_residual_pnl), 0)
                        as total_active_timing_residual_pnl,
                    coalesce(sum(daily.dividend_pnl), 0)
                        as total_dividend_pnl,
                    coalesce(sum(daily.commission_drag), 0)
                        as total_commission_drag,
                    coalesce(sum(daily.stamp_duty_drag), 0)
                        as total_stamp_duty_drag,
                    coalesce(sum(daily.slippage_drag), 0)
                        as total_slippage_drag,
                    coalesce(sum(daily.net_pnl), 0)
                        as total_net_pnl
                from risk_monitor_daily daily
                where daily.run_id=run.id
            ) totals on true
            order by run.started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def risk_monitor_daily(
        self,
        *,
        start_date: date | None,
        end_date: date | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from risk_monitor_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select daily.*
            from risk_monitor_daily daily
            join latest on latest.id=daily.run_id
            where (%s::date is null or daily.trade_date >= %s)
              and (%s::date is null or daily.trade_date <= %s)
            order by daily.trade_date
            limit %s
            """,
            (start_date, start_date, end_date, end_date, limit),
        ).fetchall()

    def risk_monitor_alerts(
        self,
        *,
        severity: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from risk_monitor_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select alert.*
            from risk_monitor_alert alert
            join latest on latest.id=alert.run_id
            where (%s::text is null or alert.severity=%s)
            order by alert.trade_date desc, alert.severity, alert.alert_code
            limit %s
            """,
            (severity, severity, limit),
        ).fetchall()

    def risk_monitor_alert_summary(self) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest as (
                select id
                from risk_monitor_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                alert.alert_code,
                alert.severity,
                count(*) as alert_count,
                min(alert.trade_date) as first_trade_date,
                max(alert.trade_date) as latest_trade_date
            from risk_monitor_alert alert
            join latest on latest.id=alert.run_id
            group by alert.alert_code, alert.severity
            order by alert.severity, alert.alert_code
            """
        ).fetchall()

    def risk_monitor_terminal_position_evidence(self) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest_risk as (
                select id, base_broker_run_id
                from risk_monitor_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            ),
            latest_day as (
                select max(daily.trade_date) as trade_date
                from risk_monitor_daily daily
                join latest_risk risk on risk.id=daily.run_id
            )
            select
                position.trade_date,
                position.ts_code,
                master.name,
                position.acquired_trade_date,
                position.share_quantity,
                position.pending_share_quantity,
                position.mark_status,
                position.last_observed_trade_date,
                position.raw_close_used,
                position.observable_market_value,
                position.stress_market_value,
                position.observable_weight,
                mapping.successor_market,
                mapping.successor_code,
                mapping.successor_name,
                mapping.successor_first_trade_date,
                mapping.mapping_status,
                mapping.share_conversion_status,
                mapping.price_evidence_status,
                mapping.valuation_policy,
                coalesce(mapping.automatic_valuation_allowed, false)
                    as automatic_valuation_allowed,
                mapping.evidence_available_date,
                coalesce(mapping.official_evidence, '[]'::jsonb)
                    as official_evidence,
                mapping.evidence_note
            from broker_execution_position_daily position
            join latest_risk risk on risk.base_broker_run_id=position.run_id
            join latest_day on latest_day.trade_date=position.trade_date
            join security_master master on master.ts_code=position.ts_code
            left join terminal_security_successor_mapping mapping
              on mapping.source_ts_code=position.ts_code
            where position.mark_status='terminal_unresolved'
            order by position.observable_market_value desc, position.ts_code
            """
        ).fetchall()

    def get_tradeability_run(self, run_id: UUID) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            select *
            from tradeability_calculation_run
            where id=%s
            """,
            (run_id,),
        ).fetchone()

    def tradeability_overview(self) -> dict[str, Any]:
        row = self.connection.execute(
            """
            select
                id as run_id,
                engine_version,
                status,
                governance_status,
                stage,
                progress_percent,
                requested_start,
                requested_end,
                minimum_listing_trade_days,
                snapshot_row_count,
                st_known_row_count,
                price_limit_known_row_count,
                eligible_research_row_count,
                buy_open_blocked_row_count,
                sell_open_blocked_row_count,
                readiness_passed,
                configuration,
                completed_at
            from tradeability_calculation_run
            order by started_at desc
            limit 1
            """
        ).fetchone()
        return row or {}

    def tradeability_snapshots(
        self,
        *,
        as_of: date,
        trade_date: date | None,
        ts_code: str | None,
        eligible_only: bool,
        limit: int,
        offset: int,
    ) -> tuple[int, list[dict[str, Any]]]:
        effective_date = trade_date or as_of
        parameters = (
            effective_date,
            ts_code,
            ts_code,
            eligible_only,
            eligible_only,
        )
        total_row = self.connection.execute(
            """
            with latest as (
                select id
                from tradeability_calculation_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select count(*)::integer as total
            from daily_tradeability_snapshot snapshot
            join latest on latest.id=snapshot.calculation_run_id
            where snapshot.trade_date=%s
              and (%s::text is null or snapshot.ts_code=%s)
              and (%s::boolean=false or snapshot.eligible_for_research=%s)
            """,
            parameters,
        ).fetchone()
        items = self.connection.execute(
            """
            with latest as (
                select id
                from tradeability_calculation_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                snapshot.ts_code,
                master.name as current_name,
                snapshot.trade_date,
                snapshot.exchange,
                snapshot.market,
                snapshot.list_date,
                snapshot.delist_date,
                snapshot.listing_trade_day_number,
                snapshot.listing_age_known,
                snapshot.listing_stage,
                snapshot.is_listed,
                snapshot.daily_bar_known,
                snapshot.st_status_known,
                snapshot.is_st,
                snapshot.st_type,
                snapshot.is_suspended,
                snapshot.has_positive_volume,
                snapshot.price_limit_known,
                snapshot.up_limit,
                snapshot.down_limit,
                snapshot.open_at_up_limit,
                snapshot.open_at_down_limit,
                snapshot.close_at_up_limit,
                snapshot.close_at_down_limit,
                snapshot.can_buy_at_open,
                snapshot.can_sell_at_open,
                snapshot.t_plus_one_required,
                snapshot.eligible_for_research,
                snapshot.restriction_reasons
            from daily_tradeability_snapshot snapshot
            join latest on latest.id=snapshot.calculation_run_id
            join security_master master on master.ts_code=snapshot.ts_code
            where snapshot.trade_date=%s
              and (%s::text is null or snapshot.ts_code=%s)
              and (%s::boolean=false or snapshot.eligible_for_research=%s)
            order by snapshot.ts_code
            limit %s offset %s
            """,
            parameters + (limit, offset),
        ).fetchall()
        return int(total_row["total"] if total_row else 0), items

    def tradeability_snapshot_for_order(
        self,
        ts_code: str,
        trade_date: date,
    ) -> dict[str, Any] | None:
        return self.connection.execute(
            """
            with latest as (
                select id
                from tradeability_calculation_run
                where status='succeeded'
                order by completed_at desc
                limit 1
            )
            select
                snapshot.*,
                master.name
            from daily_tradeability_snapshot snapshot
            join latest on latest.id=snapshot.calculation_run_id
            join security_master master on master.ts_code=snapshot.ts_code
            where snapshot.ts_code=%s and snapshot.trade_date=%s
            """,
            (ts_code, trade_date),
        ).fetchone()

    def overview(self) -> dict[str, Any]:
        counts = self.connection.execute(
            """
            with latest_valid_stock_date as (
                select max(bar.trade_date) as trade_date
                from daily_bar bar
                where bar.quality_status = 'valid'
            ), latest_valid_stock_daily as (
                select bar.ts_code, bar.trade_date, bar.volume, bar.amount
                from daily_bar bar
                join latest_valid_stock_date latest
                  on latest.trade_date = bar.trade_date
                join security_master security
                  on security.ts_code = bar.ts_code
                 and security.asset_class = 'stock'
                where bar.quality_status = 'valid'
                  and (
                      security.list_date is null
                      or security.list_date <= bar.trade_date
                  )
                  and (
                      security.delist_date is null
                      or security.delist_date >= bar.trade_date
                  )
            )
            select
                (select count(*) from security_master) as security_count,
                (select count(*) from trade_calendar) as calendar_count,
                (select count(*) from daily_bar) as daily_bar_count,
                (
                    select count(distinct trade_date) from daily_bar
                ) as daily_trade_date_count,
                (
                    select count(*) from security_master_history
                ) as security_version_count,
                (
                    select count(*) from adjustment_factor
                ) as adjustment_factor_count,
                (
                    select count(distinct trade_date) from adjustment_factor
                ) as adjustment_trade_date_count,
                (
                    select count(*) from daily_basic_metric
                ) as daily_basic_count,
                (
                    select count(distinct trade_date) from daily_basic_metric
                ) as daily_basic_trade_date_count,
                (
                    select count(*) from dividend_event
                ) as dividend_event_count,
                (
                    select count(distinct ts_code) from dividend_event
                ) as dividend_security_count,
                (
                    select count(distinct metadata ->> 'ts_code')
                    from data_batch
                    where dataset = 'dividend_event'
                      and status in ('succeeded', 'partial')
                ) as dividend_scanned_security_count,
                (
                    select count(*) from trading_halt_event
                ) as trading_halt_event_count,
                (
                    select count(distinct trade_date) from trading_halt_event
                ) as trading_halt_trade_date_count,
                (
                    select trade_date from latest_valid_stock_date
                ) as latest_trade_date,
                (
                    select count(*)
                    from security_master security
                    cross join latest_valid_stock_date latest
                    where security.asset_class = 'stock'
                      and latest.trade_date is not null
                      and (
                          security.list_date is null
                          or security.list_date <= latest.trade_date
                      )
                      and (
                          security.delist_date is null
                          or security.delist_date >= latest.trade_date
                      )
                ) as latest_expected_stock_count,
                (
                    select count(*) from latest_valid_stock_daily
                ) as latest_daily_stock_count,
                (
                    select count(*)
                    from latest_valid_stock_daily daily
                    where daily.volume > 0 and daily.amount > 0
                ) as latest_traded_stock_count,
                (
                    select count(*)
                    from latest_valid_stock_daily daily
                    where not (
                        coalesce(daily.volume, 0) > 0
                        and coalesce(daily.amount, 0) > 0
                    )
                      and exists (
                          select 1
                          from trading_halt_event halt
                          where halt.ts_code = daily.ts_code
                            and halt.trade_date = daily.trade_date
                            and halt.suspend_type = 'S'
                            and halt.quality_status = 'valid'
                      )
                ) as latest_suspended_stock_count,
                (
                    select count(*)
                    from latest_valid_stock_daily daily
                    where not (
                        coalesce(daily.volume, 0) > 0
                        and coalesce(daily.amount, 0) > 0
                    )
                      and not exists (
                          select 1
                          from trading_halt_event halt
                          where halt.ts_code = daily.ts_code
                            and halt.trade_date = daily.trade_date
                            and halt.suspend_type = 'S'
                            and halt.quality_status = 'valid'
                      )
                ) as latest_unclassified_nontrading_stock_count,
                (
                    select coalesce(
                        array_agg(distinct bar.source order by bar.source)
                            filter (where bar.source is not null),
                        array[]::text[]
                    )
                    from daily_bar bar
                    join latest_valid_stock_date latest
                      on latest.trade_date = bar.trade_date
                    where bar.quality_status = 'valid'
                ) as latest_daily_sources,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                      and disposition <> 'out_of_scope'
                ) as open_quality_issues,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                      and disposition = 'action_required'
                      and severity = 'error'
                ) as open_quality_error_count,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                      and disposition <> 'out_of_scope'
                      and severity = 'warning'
                ) as open_quality_warning_count,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                      and disposition = 'action_required'
                ) as action_required_quality_issue_count,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                      and disposition = 'review_required'
                ) as review_required_quality_issue_count,
                (
                    select count(*) from data_quality_issue
                    where status = 'acknowledged'
                      and disposition = 'review_required'
                ) as acknowledged_review_required_quality_issue_count,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                      and disposition = 'out_of_scope'
                ) as out_of_scope_quality_issue_count,
                (
                    select count(*) from data_quality_issue
                    where status = 'open'
                ) as open_quality_audit_count,
                (
                    select count(distinct COALESCE(
                        details ->> 'ts_code',
                        split_part(natural_key, '|', 1)
                    ))
                    from data_quality_issue
                    where status = 'open'
                      and disposition <> 'out_of_scope'
                ) as quality_impacted_security_count,
                (
                    select count(distinct COALESCE(
                        details ->> 'ts_code',
                        split_part(natural_key, '|', 1)
                    ))
                    from data_quality_issue
                    where status = 'open'
                      and disposition = 'action_required'
                ) as action_required_impacted_security_count,
                (
                    select count(distinct COALESCE(
                        details ->> 'ts_code',
                        split_part(natural_key, '|', 1)
                    ))
                    from data_quality_issue
                    where status = 'open'
                      and disposition = 'review_required'
                ) as review_required_impacted_security_count,
                (
                    select count(distinct COALESCE(
                        details ->> 'ts_code',
                        split_part(natural_key, '|', 1)
                    ))
                    from data_quality_issue
                    where status = 'acknowledged'
                      and disposition = 'review_required'
                ) as acknowledged_review_impacted_security_count,
                (
                    select completed_at from sync_job
                    where status in ('succeeded', 'partial')
                    order by completed_at desc nulls last
                    limit 1
                ) as last_sync_at,
                pg_database_size(current_database()) as database_size_bytes
            """
        ).fetchone()
        return counts or {}

    def company_geography_rows(self) -> list[dict[str, Any]]:
        return self.connection.execute(
            """
            with latest_company_profile as (
                select distinct on (profile.ts_code)
                       profile.ts_code,
                       profile.province,
                       profile.city,
                       profile.observed_on,
                       profile.source
                from security_company_profile_snapshot profile
                where profile.quality_status = 'valid'
                order by profile.ts_code, profile.observed_on desc,
                         profile.updated_at desc
            )
            select profile.province,
                   profile.city,
                   profile.observed_on,
                   profile.source,
                   count(*) as company_count,
                   array_agg(security.ts_code order by security.ts_code)
                       as security_codes
            from security_master security
            left join latest_company_profile profile
              on profile.ts_code = security.ts_code
            where security.asset_class = 'stock'
              and security.list_status = 'L'
            group by profile.province, profile.city,
                     profile.observed_on, profile.source
            order by company_count desc, profile.province nulls last,
                     profile.city nulls last
            """
        ).fetchall()

    def market_heatmap_rows(self) -> list[dict[str, Any]]:
        return list(
            self.connection.execute(
                """
                with latest_dates as (
                    select
                        (
                            select max(trade_date)
                            from daily_bar
                            where quality_status = 'valid'
                        ) as latest_price_date,
                        (
                            select max(trade_date)
                            from daily_basic_metric
                            where quality_status = 'valid'
                        ) as latest_size_date
                ), latest_common_bound as (
                    select
                        least(latest_price_date, latest_size_date) as trade_date,
                        latest_price_date,
                        latest_size_date
                    from latest_dates
                ), price_candidates as (
                    select bar.trade_date
                    from daily_bar bar
                    cross join latest_common_bound latest
                    where bar.quality_status = 'valid'
                      and bar.trade_date <= latest.trade_date
                    group by bar.trade_date
                    order by bar.trade_date desc
                    limit 20
                ), size_candidates as (
                    select metric.trade_date
                    from daily_basic_metric metric
                    cross join latest_common_bound latest
                    where metric.quality_status = 'valid'
                      and metric.trade_date <= latest.trade_date
                    group by metric.trade_date
                    order by metric.trade_date desc
                    limit 20
                ), candidate_dates as (
                    select price.trade_date
                    from price_candidates price
                    join size_candidates size using (trade_date)
                ), usable_date as (
                    select candidate.trade_date
                    from candidate_dates candidate
                    join daily_bar bar
                      on bar.trade_date = candidate.trade_date
                     and bar.quality_status = 'valid'
                    join security_master security
                      on security.ts_code = bar.ts_code
                     and security.asset_class = 'stock'
                     and security.list_status = 'L'
                    left join daily_basic_metric metric
                      on metric.ts_code = bar.ts_code
                     and metric.trade_date = bar.trade_date
                     and metric.quality_status = 'valid'
                    group by candidate.trade_date
                    having count(*) filter (
                        where bar.pct_change is not null
                          and bar.volume > 0
                          and bar.amount > 0
                          and metric.circulating_market_value is not null
                          and metric.circulating_market_value > 0
                    ) >= greatest(1, ceil(count(*) * 0.95))
                    order by candidate.trade_date desc
                    limit 1
                ), selected_date as (
                    select usable.trade_date,
                           latest.latest_price_date,
                           latest.latest_size_date
                    from usable_date usable
                    cross join latest_dates latest
                )
                select bar.trade_date,
                       latest.latest_price_date,
                       latest.latest_size_date,
                       security.ts_code, security.name,
                       nullif(trim(security.industry), '') as industry,
                       bar.close, bar.pct_change, bar.amount,
                       metric.circulating_market_value,
                       bar.source as price_source,
                       metric.source as size_source
                from selected_date latest
                join daily_bar bar on bar.trade_date = latest.trade_date
                join daily_basic_metric metric
                  on metric.ts_code = bar.ts_code
                 and metric.trade_date = bar.trade_date
                join security_master security on security.ts_code = bar.ts_code
                where security.asset_class = 'stock'
                  and security.list_status = 'L'
                  and bar.quality_status = 'valid'
                  and metric.quality_status = 'valid'
                  and bar.pct_change is not null
                  and bar.volume > 0
                  and bar.amount > 0
                  and metric.circulating_market_value is not null
                  and metric.circulating_market_value > 0
                order by bar.amount desc, security.ts_code
                """
            ).fetchall()
        )

    def market_regime_rows(self, end_date: date) -> list[dict[str, Any]]:
        return list(
            self.connection.execute(
                """
                with candidate_dates as (
                    select bar.trade_date
                    from daily_bar bar
                    where bar.trade_date <= %s
                      and bar.quality_status = 'valid'
                    group by bar.trade_date
                    order by bar.trade_date desc
                    limit 80
                ), market_rows as (
                    select bar.trade_date,
                           bar.ts_code,
                           bar.pct_change,
                           bar.amount,
                           bar.close,
                           bar.source as price_source,
                           limits.source as limit_source,
                           (
                               limits.quality_status = 'valid'
                               and limits.up_limit is not null
                               and limits.down_limit is not null
                           ) as limit_known,
                           limits.up_limit,
                           limits.down_limit,
                           row_number() over (
                               partition by bar.trade_date
                               order by bar.amount desc, bar.ts_code
                           ) as amount_rank,
                           sum(bar.amount) over (
                               partition by bar.trade_date
                           ) as day_amount
                    from candidate_dates candidate
                    join daily_bar bar
                      on bar.trade_date = candidate.trade_date
                     and bar.quality_status = 'valid'
                    join security_master security
                      on security.ts_code = bar.ts_code
                     and security.asset_class = 'stock'
                     and (
                         security.list_date is null
                         or security.list_date <= bar.trade_date
                     )
                     and (
                         security.delist_date is null
                         or security.delist_date >= bar.trade_date
                     )
                    left join daily_price_limit limits
                      on limits.ts_code = bar.ts_code
                     and limits.trade_date = bar.trade_date
                    where bar.pct_change is not null
                      and bar.volume > 0
                      and bar.amount > 0
                )
                select trade_date,
                       count(*) as stock_count,
                       count(*) as scored_stock_count,
                       count(*) filter (where pct_change > 0.1) as advancers,
                       count(*) filter (where pct_change < -0.1) as decliners,
                       count(*) filter (
                           where pct_change between -0.1 and 0.1
                       ) as flat,
                       percentile_disc(0.5) within group (
                           order by pct_change
                       ) as median_pct_change,
                       sum(amount) as total_amount,
                       count(*) filter (where pct_change <= -5) as downside_count,
                       count(*) filter (where limit_known) as limit_known_count,
                       count(*) filter (
                           where limit_known and close >= up_limit
                       ) as limit_up_count,
                       count(*) filter (
                           where limit_known and close <= down_limit
                       ) as limit_down_count,
                       coalesce(
                           sum(amount) filter (where amount_rank <= 10)
                           / nullif(sum(amount), 0) * 100,
                           0
                       ) as top10_amount_share,
                       coalesce(
                           sum(power(amount / nullif(day_amount, 0), 2)) * 10000,
                           0
                       ) as amount_hhi,
                       array_agg(distinct price_source) filter (
                           where price_source is not null
                       ) as price_sources,
                       array_agg(distinct limit_source) filter (
                           where limit_source is not null
                       ) as limit_sources
                from market_rows
                group by trade_date
                order by trade_date
                """,
                (end_date,),
            ).fetchall()
        )

    def market_kdj_rows(self, end_date: date) -> list[dict[str, Any]]:
        return list(
            self.connection.execute(
                """
                with candidate_dates as (
                    select bar.trade_date
                    from daily_bar bar
                    where bar.trade_date <= %s
                      and bar.quality_status = 'valid'
                    group by bar.trade_date
                    order by bar.trade_date desc
                    limit 80
                ), eligible as (
                    select bar.ts_code,
                           count(*) over () as eligible_count
                    from daily_bar bar
                    join adjustment_factor factor
                      on factor.ts_code = bar.ts_code
                     and factor.trade_date = bar.trade_date
                     and factor.quality_status = 'valid'
                    join security_master security
                      on security.ts_code = bar.ts_code
                     and security.asset_class = 'stock'
                     and security.list_status = 'L'
                    where bar.trade_date = %s
                      and bar.quality_status = 'valid'
                      and bar.amount > 0
                      and bar.close > 0
                )
                select bar.ts_code,
                       bar.trade_date,
                       bar.high * factor.adj_factor as adjusted_high,
                       bar.low * factor.adj_factor as adjusted_low,
                       bar.close * factor.adj_factor as adjusted_close,
                       bar.source as price_source,
                       eligible.eligible_count
                from eligible
                join daily_bar bar on bar.ts_code = eligible.ts_code
                join candidate_dates candidate
                  on candidate.trade_date = bar.trade_date
                join adjustment_factor factor
                  on factor.ts_code = bar.ts_code
                 and factor.trade_date = bar.trade_date
                where bar.quality_status = 'valid'
                  and factor.quality_status = 'valid'
                  and bar.high > 0
                  and bar.low > 0
                  and bar.close > 0
                order by bar.ts_code, bar.trade_date
                """,
                (end_date, end_date),
            ).fetchall()
        )

    def market_bollinger_industry_rows(
        self,
        end_date: date,
    ) -> list[dict[str, Any]]:
        return list(
            self.connection.execute(
                """
                with candidate_dates as (
                    select snapshot.trade_date
                    from daily_factor_snapshot snapshot
                    where snapshot.trade_date <= %s
                      and snapshot.quality_status = 'valid'
                    group by snapshot.trade_date
                    order by snapshot.trade_date desc
                    limit 280
                ), eligible as (
                    select snapshot.ts_code,
                           coalesce(nullif(trim(security.industry), ''), '未分类')
                               as industry
                    from daily_factor_snapshot snapshot
                    join security_master security
                      on security.ts_code = snapshot.ts_code
                     and security.asset_class = 'stock'
                     and security.list_status = 'L'
                    where snapshot.trade_date = %s
                      and snapshot.quality_status = 'valid'
                      and snapshot.observed_tradeable
                      and snapshot.hfq_close > 0
                ), series as (
                    select snapshot.ts_code,
                           eligible.industry,
                           snapshot.trade_date,
                           snapshot.hfq_close,
                           count(*) over stock_window as observation_count,
                           avg(snapshot.hfq_close) over stock_window as middle_band,
                           stddev_samp(snapshot.hfq_close) over stock_window
                               as close_stddev
                    from eligible
                    join daily_factor_snapshot snapshot
                      on snapshot.ts_code = eligible.ts_code
                    join candidate_dates candidate
                      on candidate.trade_date = snapshot.trade_date
                    where snapshot.quality_status = 'valid'
                      and snapshot.hfq_close > 0
                    window stock_window as (
                        partition by snapshot.ts_code
                        order by snapshot.trade_date
                        rows between 19 preceding and current row
                    )
                ), bands as (
                    select ts_code,
                           industry,
                           trade_date,
                           (4 * close_stddev / nullif(middle_band, 0))
                               as bandwidth
                    from series
                    where observation_count = 20
                      and close_stddev is not null
                      and middle_band > 0
                ), band_history as (
                    select bands.*,
                           lag(bandwidth, 5) over (
                               partition by ts_code order by trade_date
                           ) as bandwidth_5d_ago
                    from bands
                ), ranked as (
                    select band_history.*,
                           cume_dist() over (
                               partition by ts_code order by bandwidth
                           ) as bandwidth_percentile,
                           count(*) over (partition by ts_code) as history_count
                    from band_history
                ), current_values as (
                    select *
                    from ranked
                    where trade_date = %s
                      and history_count >= 120
                ), industry_totals as (
                    select industry, count(*) as eligible_stock_count
                    from eligible
                    group by industry
                ), calculated as (
                    select industry,
                           count(*) as calculated_stock_count,
                           percentile_cont(0.5) within group (
                               order by bandwidth
                           ) as median_bandwidth,
                           percentile_cont(0.5) within group (
                               order by bandwidth_percentile
                           ) as median_bandwidth_percentile,
                           count(*) filter (where bandwidth_percentile <= 0.20)
                               / nullif(count(*), 0)::numeric
                               as compression_share,
                           count(*) filter (where bandwidth_percentile >= 0.80)
                               / nullif(count(*), 0)::numeric
                               as expansion_share,
                           percentile_cont(0.5) within group (
                               order by bandwidth - bandwidth_5d_ago
                           ) filter (where bandwidth_5d_ago is not null)
                               as median_bandwidth_change_5d
                    from current_values
                    group by industry
                )
                select totals.industry,
                       totals.eligible_stock_count,
                       coalesce(calculated.calculated_stock_count, 0)
                           as calculated_stock_count,
                       calculated.median_bandwidth,
                       calculated.median_bandwidth_percentile,
                       calculated.compression_share,
                       calculated.expansion_share,
                       calculated.median_bandwidth_change_5d
                from industry_totals totals
                left join calculated using (industry)
                order by calculated.median_bandwidth_percentile nulls last,
                         totals.industry
                """,
                (end_date, end_date, end_date),
            ).fetchall()
        )
