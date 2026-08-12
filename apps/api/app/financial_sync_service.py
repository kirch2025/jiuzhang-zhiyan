from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .data_sources.base import DataSourceError, RawRow
from .data_sources.tushare import TushareAdapter
from .data_sync import FoundationSyncService
from .database import open_database
from .migrations import apply_migrations

SOURCE_VERSION = "tushare-pro-financial-v1.3-balance-sheet"
HISTORICAL_SOURCE_VERSION = "tushare-pro-financial-pit-v1.0"
COMPLETION_SOURCE_VERSION = "tushare-pro-financial-v1.2-announcement-partition"
DATASET = "financial_report_metric"


class FinancialSyncError(RuntimeError):
    """Raised when a bounded financial-report sync cannot produce evidence."""


class FinancialReportSyncService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        tushare: TushareAdapter | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.tushare = tushare

    def sync_market_reports(
        self,
        run_id: UUID | None = None,
        *,
        quarter_limit: int = 8,
        annual_years: int = 5,
    ) -> dict[str, Any]:
        if not 1 <= quarter_limit <= 20:
            raise FinancialSyncError("季度报告期数量必须在1至20之间")
        if not 1 <= annual_years <= 10:
            raise FinancialSyncError("年报覆盖年数必须在1至10之间")
        job_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = self._resolve_run(connection, run_id)
            known_securities = {
                str(row["ts_code"])
                for row in connection.execute(
                    "select ts_code from security_master"
                ).fetchall()
            }
            security_aliases = {
                str(row["alias_code"]): str(row["canonical_ts_code"])
                for row in connection.execute(
                    """
                    select alias_code, canonical_ts_code
                    from security_code_alias
                    where (valid_from is null or valid_from <= %s)
                      and (valid_to is null or valid_to >= %s)
                    """,
                    (run["as_of_date"], run["as_of_date"]),
                ).fetchall()
            }
            if not known_securities:
                raise FinancialSyncError("证券主数据为空，不能同步全市场财报")
            periods = self._target_periods(
                run["as_of_date"],
                quarter_limit=quarter_limit,
                annual_years=annual_years,
            )
            parameters = {
                "screener_run_id": str(run["id"]),
                "as_of_date": run["as_of_date"].isoformat(),
                "quarter_limit": quarter_limit,
                "annual_years": annual_years,
                "periods": [period.isoformat() for period in periods],
                "request_limit": len(periods) * 4,
                "mode": "market_period_vip",
            }
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters, started_at)
                values (%s, 'financial_reports', 'running', %s, now())
                """,
                (job_id, Jsonb(parameters)),
            )
            connection.commit()

        as_of_date = run["as_of_date"]
        tushare = self.tushare or self._tushare_client()
        period_results: list[dict[str, Any]] = []
        total_raw_rows = 0
        total_metric_rows = 0
        failed_periods = 0
        partial_periods = 0
        active_batch_id: UUID | None = None
        try:
            for period in periods:
                batch_id = uuid4()
                active_batch_id = batch_id
                self._start_period_batch(job_id, batch_id, period, as_of_date)
                endpoint_errors: list[dict[str, str]] = []
                endpoint_rows: dict[str, list[RawRow]] = {}
                calls = (
                    ("income", tushare.fetch_income_period),
                    ("balancesheet", tushare.fetch_balance_sheet_period),
                    ("cashflow", tushare.fetch_cashflow_period),
                    ("fina_indicator", tushare.fetch_financial_indicator_period),
                )
                for dataset, fetch in calls:
                    try:
                        endpoint_rows[dataset] = fetch(period)
                    except DataSourceError as exc:
                        endpoint_rows[dataset] = []
                        endpoint_errors.append(
                            {"dataset": dataset, "error": str(exc)}
                        )
                raw_records = [
                    (dataset, row)
                    for dataset, rows in endpoint_rows.items()
                    for row in rows
                ]
                metrics, unknown_security_count = self._merge_market_period(
                    period,
                    endpoint_rows.get("income", []),
                    endpoint_rows.get("cashflow", []),
                    endpoint_rows.get("fina_indicator", []),
                    endpoint_rows.get("balancesheet", []),
                    known_securities=known_securities,
                    as_of_date=as_of_date,
                    security_aliases=security_aliases,
                )
                if not raw_records:
                    failed_periods += 1
                    message = "四个VIP接口均未返回原始记录"
                    self._mark_batch_failed(batch_id, message, endpoint_errors)
                    period_results.append(
                        {
                            "period": period.isoformat(),
                            "status": "failed",
                            "raw_row_count": 0,
                            "metric_row_count": 0,
                            "errors": endpoint_errors,
                        }
                    )
                    active_batch_id = None
                    continue
                batch_status = (
                    "partial"
                    if endpoint_errors or unknown_security_count or not metrics
                    else "succeeded"
                )
                if batch_status == "partial":
                    partial_periods += 1
                self._persist_period_batch(
                    batch_id,
                    raw_records,
                    metrics,
                    endpoint_errors,
                    unknown_security_count=unknown_security_count,
                    status=batch_status,
                )
                total_raw_rows += len(raw_records)
                total_metric_rows += len(metrics)
                period_results.append(
                    {
                        "period": period.isoformat(),
                        "status": batch_status,
                        "raw_row_count": len(raw_records),
                        "metric_row_count": len(metrics),
                        "unknown_security_count": unknown_security_count,
                        "errors": endpoint_errors,
                    }
                )
                active_batch_id = None
            if total_metric_rows == 0:
                raise FinancialSyncError("全市场财报接口未形成可用历史时点记录")
        except Exception as exc:
            if active_batch_id is not None:
                try:
                    self._mark_batch_failed(active_batch_id, str(exc), [])
                except Exception:
                    pass
            self._mark_job_failed(job_id, str(exc))
            raise

        status = "partial" if failed_periods or partial_periods else "succeeded"
        result = {
            "screener_run_id": str(run["id"]),
            "as_of_date": as_of_date.isoformat(),
            "period_count": len(periods),
            "request_limit": len(periods) * 4,
            "failed_period_count": failed_periods,
            "partial_period_count": partial_periods,
            "raw_row_count": total_raw_rows,
            "metric_row_count": total_metric_rows,
            "periods": period_results,
        }
        self._complete_job(job_id, status, result)
        return {
            "status": status,
            "job_id": job_id,
            "screener_run_id": run["id"],
            "as_of_date": as_of_date,
            "period_count": len(periods),
            "request_limit": len(periods) * 4,
            "failed_period_count": failed_periods,
            "partial_period_count": partial_periods,
            "raw_row_count": total_raw_rows,
            "metric_row_count": total_metric_rows,
        }

    def complete_candidate_cashflows(
        self,
        run_id: UUID | None = None,
        *,
        max_announcement_dates: int = 20,
    ) -> dict[str, Any]:
        """Complete truncated cash-flow evidence using public announcement partitions."""
        if not 1 <= max_announcement_dates <= 60:
            raise FinancialSyncError("max_announcement_dates must be between 1 and 60")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = self._resolve_run(connection, run_id)
            partitions = self._candidate_cashflow_partitions(
                connection,
                run["id"],
                run["as_of_date"],
            )
            if len(partitions) > max_announcement_dates:
                raise FinancialSyncError(
                    "Candidate cash-flow completion exceeds the bounded request limit"
                )
            known_securities = {
                str(row["ts_code"])
                for row in connection.execute("select ts_code from security_master").fetchall()
            }
            security_aliases = {
                str(row["alias_code"]): str(row["canonical_ts_code"])
                for row in connection.execute(
                    """
                    select alias_code, canonical_ts_code
                    from security_code_alias
                    where (valid_from is null or valid_from <= %s)
                      and (valid_to is null or valid_to >= %s)
                    """,
                    (run["as_of_date"], run["as_of_date"]),
                ).fetchall()
            }
            if not partitions:
                return {
                    "status": "succeeded",
                    "screener_run_id": run["id"],
                    "request_count": 0,
                    "remaining_partial_count": 0,
                    "message": "No candidate cash-flow partitions require completion",
                }
            job_id = uuid4()
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters, started_at)
                values (%s, 'financial_reports_completion', 'running', %s, now())
                """,
                (
                    job_id,
                    Jsonb(
                        {
                            "screener_run_id": str(run["id"]),
                            "as_of_date": run["as_of_date"].isoformat(),
                            "mode": "announcement_partition_completion",
                            "request_limit": max_announcement_dates,
                            "partitions": [
                                {
                                    "period": period.isoformat(),
                                    "announcement_date": announcement.isoformat(),
                                }
                                for period, announcement in partitions
                            ],
                        }
                    ),
                ),
            )
            connection.commit()

        tushare = self.tushare or self._tushare_client()
        grouped_partitions: dict[date, list[date]] = defaultdict(list)
        for period, announcement_date in partitions:
            grouped_partitions[period].append(announcement_date)
        total_raw_rows = 0
        total_metric_rows = 0
        endpoint_errors: list[dict[str, str]] = []
        active_batch_id: UUID | None = None
        try:
            for period, announcement_dates in sorted(grouped_partitions.items(), reverse=True):
                batch_id = uuid4()
                active_batch_id = batch_id
                self._start_completion_batch(
                    job_id,
                    batch_id,
                    period,
                    run["as_of_date"],
                    announcement_dates,
                )
                completed_cashflow: list[RawRow] = []
                period_errors: list[dict[str, str]] = []
                for announcement_date in sorted(set(announcement_dates)):
                    try:
                        completed_cashflow.extend(
                            tushare.fetch_cashflow_period_by_announcement(
                                period,
                                announcement_date,
                            )
                        )
                    except DataSourceError as exc:
                        error = {
                            "period": period.isoformat(),
                            "announcement_date": announcement_date.isoformat(),
                            "error": str(exc),
                        }
                        endpoint_errors.append(error)
                        period_errors.append(error)
                with open_database(self.store) as connection:
                    base_rows = self._load_raw_period_rows(connection, period)
                cashflow_rows = base_rows["cashflow"] + completed_cashflow
                metrics, unknown_security_count = self._merge_market_period(
                    period,
                    base_rows["income"],
                    cashflow_rows,
                    base_rows["fina_indicator"],
                    base_rows["balancesheet"],
                    known_securities=known_securities,
                    as_of_date=run["as_of_date"],
                    security_aliases=security_aliases,
                )
                for metric in metrics:
                    metric["raw_evidence"].update(
                        {
                            "completion_mode": "announcement_partition",
                            "completion_announcement_dates": [
                                value.isoformat()
                                for value in sorted(set(announcement_dates))
                            ],
                            "base_source_version": SOURCE_VERSION,
                        }
                    )
                raw_records = [("cashflow", row) for row in completed_cashflow]
                if not raw_records or not metrics:
                    self._mark_batch_failed(
                        batch_id,
                        "Announcement partitions produced no mergeable evidence",
                        period_errors,
                    )
                    active_batch_id = None
                    continue
                batch_status = (
                    "partial" if period_errors or unknown_security_count else "succeeded"
                )
                self._persist_period_batch(
                    batch_id,
                    raw_records,
                    metrics,
                    period_errors,
                    unknown_security_count=unknown_security_count,
                    status=batch_status,
                    source_version=COMPLETION_SOURCE_VERSION,
                )
                total_raw_rows += len(raw_records)
                total_metric_rows += len(metrics)
                active_batch_id = None
        except Exception as exc:
            if active_batch_id is not None:
                try:
                    self._mark_batch_failed(active_batch_id, str(exc), [])
                except Exception:
                    pass
            self._mark_job_failed(job_id, str(exc))
            raise

        with open_database(self.store) as connection:
            remaining_partial_count = self._candidate_partial_count(
                connection,
                run["id"],
                run["as_of_date"],
            )
        status = (
            "succeeded"
            if remaining_partial_count == 0 and not endpoint_errors
            else "partial"
        )
        result = {
            "screener_run_id": str(run["id"]),
            "as_of_date": run["as_of_date"].isoformat(),
            "request_count": len(partitions),
            "raw_row_count": total_raw_rows,
            "metric_row_count": total_metric_rows,
            "remaining_partial_count": remaining_partial_count,
            "endpoint_errors": endpoint_errors,
        }
        self._complete_job(job_id, status, result)
        return {"status": status, "job_id": job_id, **result}

    def sync_historical_period_versions(
        self,
        start_period: date,
        end_period: date,
    ) -> dict[str, Any]:
        """Synchronize a bounded range while preserving every disclosed version."""
        periods = self._historical_periods(start_period, end_period)
        job_id = uuid4()
        observation_cutoff = date.today()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            known_securities = {
                str(row["ts_code"])
                for row in connection.execute(
                    "select ts_code from security_master"
                ).fetchall()
            }
            security_aliases = {
                str(row["alias_code"]): str(row["canonical_ts_code"])
                for row in connection.execute(
                    """
                    select alias_code, canonical_ts_code
                    from security_code_alias
                    """
                ).fetchall()
            }
            if not known_securities:
                raise FinancialSyncError("证券主数据为空，不能同步历史财报")
            parameters = {
                "start_period": start_period.isoformat(),
                "end_period": end_period.isoformat(),
                "observation_cutoff": observation_cutoff.isoformat(),
                "periods": [period.isoformat() for period in periods],
                "request_limit": len(periods) * 4,
                "mode": "historical_versioned_period_vip",
                "point_in_time_versions": True,
            }
            connection.execute(
                """
                insert into sync_job(id, job_type, status, parameters, started_at)
                values (%s, 'financial_reports_history', 'running', %s, now())
                """,
                (job_id, Jsonb(parameters)),
            )
            connection.commit()

        tushare = self.tushare or self._tushare_client()
        total_raw_rows = 0
        total_metric_rows = 0
        failed_periods = 0
        partial_periods = 0
        period_results: list[dict[str, Any]] = []
        active_batch_id: UUID | None = None
        try:
            for period in periods:
                batch_id = uuid4()
                active_batch_id = batch_id
                self._start_period_batch(
                    job_id,
                    batch_id,
                    period,
                    observation_cutoff,
                    mode="historical_versioned_period_vip",
                )
                endpoint_errors: list[dict[str, str]] = []
                endpoint_rows: dict[str, list[RawRow]] = {}
                calls = (
                    ("income", tushare.fetch_income_period),
                    ("balancesheet", tushare.fetch_balance_sheet_period),
                    ("cashflow", tushare.fetch_cashflow_period),
                    ("fina_indicator", tushare.fetch_financial_indicator_period),
                )
                for dataset, fetch in calls:
                    try:
                        rows = fetch(period)
                        endpoint_rows[dataset] = rows
                        if len(rows) >= 10_000:
                            endpoint_errors.append(
                                {
                                    "dataset": dataset,
                                    "error": "possible_supplier_result_cap_reached",
                                }
                            )
                    except DataSourceError as exc:
                        endpoint_rows[dataset] = []
                        endpoint_errors.append(
                            {"dataset": dataset, "error": str(exc)}
                        )
                raw_records = [
                    (dataset, row)
                    for dataset, rows in endpoint_rows.items()
                    for row in rows
                ]
                metrics, unknown_security_count = (
                    self._merge_market_period_versions(
                        period,
                        endpoint_rows.get("income", []),
                        endpoint_rows.get("cashflow", []),
                        endpoint_rows.get("fina_indicator", []),
                        endpoint_rows.get("balancesheet", []),
                        known_securities=known_securities,
                        observation_cutoff=observation_cutoff,
                        security_aliases=security_aliases,
                    )
                )
                if not raw_records:
                    failed_periods += 1
                    self._mark_batch_failed(
                        batch_id,
                        "四个VIP接口均未返回历史原始记录",
                        endpoint_errors,
                    )
                    period_results.append(
                        {
                            "period": period.isoformat(),
                            "status": "failed",
                            "raw_row_count": 0,
                            "metric_row_count": 0,
                            "errors": endpoint_errors,
                        }
                    )
                    active_batch_id = None
                    continue
                batch_status = (
                    "partial"
                    if endpoint_errors or unknown_security_count or not metrics
                    else "succeeded"
                )
                if batch_status == "partial":
                    partial_periods += 1
                self._persist_period_batch(
                    batch_id,
                    raw_records,
                    metrics,
                    endpoint_errors,
                    unknown_security_count=unknown_security_count,
                    status=batch_status,
                    source_version=HISTORICAL_SOURCE_VERSION,
                )
                total_raw_rows += len(raw_records)
                total_metric_rows += len(metrics)
                period_results.append(
                    {
                        "period": period.isoformat(),
                        "status": batch_status,
                        "raw_row_count": len(raw_records),
                        "metric_row_count": len(metrics),
                        "unknown_security_count": unknown_security_count,
                        "errors": endpoint_errors,
                    }
                )
                active_batch_id = None
            if total_metric_rows == 0:
                raise FinancialSyncError("历史财报接口未形成可用时点版本")
        except Exception as exc:
            if active_batch_id is not None:
                try:
                    self._mark_batch_failed(active_batch_id, str(exc), [])
                except Exception:
                    pass
            self._mark_job_failed(job_id, str(exc))
            raise

        status = "partial" if failed_periods or partial_periods else "succeeded"
        result = {
            "start_period": start_period.isoformat(),
            "end_period": end_period.isoformat(),
            "observation_cutoff": observation_cutoff.isoformat(),
            "period_count": len(periods),
            "request_limit": len(periods) * 4,
            "failed_period_count": failed_periods,
            "partial_period_count": partial_periods,
            "raw_row_count": total_raw_rows,
            "metric_row_count": total_metric_rows,
            "periods": period_results,
        }
        self._complete_job(job_id, status, result)
        return {"status": status, "job_id": job_id, **result}

    def _tushare_client(self) -> TushareAdapter:
        config = self.store.raw_data_sources()
        if config is None or not config.get("tushare_token"):
            raise FinancialSyncError("Tushare凭据尚未配置")
        _, _, tushare, _ = FoundationSyncService._source_clients(
            config,
            tushare_interval=0.16,
        )
        return tushare

    @staticmethod
    def _target_periods(
        as_of_date: date,
        *,
        quarter_limit: int,
        annual_years: int,
    ) -> list[date]:
        quarter_ends = ((3, 31), (6, 30), (9, 30), (12, 31))
        available = sorted(
            (
                date(year, month, day)
                for year in range(as_of_date.year - 10, as_of_date.year + 1)
                for month, day in quarter_ends
                if date(year, month, day) <= as_of_date
            ),
            reverse=True,
        )
        recent_quarters = available[:quarter_limit]
        recent_annuals = [
            period for period in available if period.month == 12
        ][:annual_years]
        return sorted(set(recent_quarters) | set(recent_annuals), reverse=True)

    @staticmethod
    def _historical_periods(start_period: date, end_period: date) -> list[date]:
        if start_period > end_period:
            raise FinancialSyncError("历史财报起始报告期不得晚于结束报告期")
        valid_ends = {(3, 31), (6, 30), (9, 30), (12, 31)}
        if (start_period.month, start_period.day) not in valid_ends:
            raise FinancialSyncError("历史财报起始日期必须是标准季度末")
        if (end_period.month, end_period.day) not in valid_ends:
            raise FinancialSyncError("历史财报结束日期必须是标准季度末")
        if end_period > date.today():
            raise FinancialSyncError("历史财报结束日期不得晚于当前日期")
        periods = [
            date(year, month, day)
            for year in range(start_period.year, end_period.year + 1)
            for month, day in ((3, 31), (6, 30), (9, 30), (12, 31))
            if start_period <= date(year, month, day) <= end_period
        ]
        if not periods or len(periods) > 12:
            raise FinancialSyncError("单次历史财报同步必须覆盖1至12个季度")
        return periods

    @staticmethod
    def _resolve_run(connection: Any, run_id: UUID | None) -> dict[str, Any]:
        if run_id is None:
            row = connection.execute(
                """
                select id, as_of_date, factor_trade_date
                from screener_evaluation_run
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
        else:
            row = connection.execute(
                """
                select id, as_of_date, factor_trade_date
                from screener_evaluation_run
                where id=%s and status='succeeded'
                """,
                (run_id,),
            ).fetchone()
        if row is None:
            raise FinancialSyncError("没有可同步的成功候选池运行")
        return dict(row)

    @classmethod
    def _candidate_cashflow_partitions(
        cls,
        connection: Any,
        run_id: UUID,
        as_of_date: date,
    ) -> list[tuple[date, date]]:
        rows = connection.execute(
            """
            select distinct report.report_period,
                   report.raw_evidence ->> 'income_ann_date' as income_ann_date
            from screener_evaluation_result result
            join lateral (
                select financial.*
                from financial_report_metric financial
                where financial.ts_code=result.ts_code
                  and financial.known_at<=%s
                  and financial.quality_status in ('valid', 'partial')
                order by financial.report_period desc,
                         financial.known_at desc,
                         financial.updated_at desc
                limit 1
            ) report on true
            where result.run_id=%s
              and report.operating_cash_flow is null
              and report.raw_evidence ->> 'income_ann_date' is not null
            order by report.report_period,
                     report.raw_evidence ->> 'income_ann_date'
            """,
            (as_of_date, run_id),
        ).fetchall()
        result: list[tuple[date, date]] = []
        for row in rows:
            period = row["report_period"]
            announcement_date = cls._parse_date(row["income_ann_date"])
            if period is not None and announcement_date is not None:
                result.append((period, announcement_date))
        return result

    @staticmethod
    def _load_raw_period_rows(
        connection: Any,
        period: date,
    ) -> dict[str, list[RawRow]]:
        rows = connection.execute(
            """
            select dataset, payload
            from raw_data_record
            where source='tushare'
              and dataset=any(%s)
              and payload ->> 'end_date'=%s
            """,
            (
                [
                    "financial_income",
                    "financial_cashflow",
                    "financial_fina_indicator",
                    "financial_balancesheet",
                ],
                period.strftime("%Y%m%d"),
            ),
        ).fetchall()
        result: dict[str, list[RawRow]] = {
            "income": [],
            "cashflow": [],
            "fina_indicator": [],
            "balancesheet": [],
        }
        for row in rows:
            dataset = str(row["dataset"])
            key = dataset.removeprefix("financial_")
            if key in result:
                result[key].append(dict(row["payload"]))
        return result

    @staticmethod
    def _candidate_partial_count(
        connection: Any,
        run_id: UUID,
        as_of_date: date,
    ) -> int:
        row = connection.execute(
            """
            select count(*) as partial_count
            from screener_evaluation_result result
            join lateral (
                select financial.*
                from financial_report_metric financial
                where financial.ts_code=result.ts_code
                  and financial.known_at<=%s
                  and financial.quality_status in ('valid', 'partial')
                order by financial.report_period desc,
                         financial.known_at desc,
                         financial.updated_at desc
                limit 1
            ) report on true
            where result.run_id=%s
              and (
                    report.quality_status='partial'
                    or report.revenue is null
                    or report.net_profit_parent is null
                    or report.operating_cash_flow is null
              )
            """,
            (as_of_date, run_id),
        ).fetchone()
        return int(row["partial_count"] if row else 0)

    @classmethod
    def _merge_market_period(
        cls,
        period: date,
        income_rows: list[RawRow],
        cashflow_rows: list[RawRow],
        indicator_rows: list[RawRow],
        balance_rows: list[RawRow] | None = None,
        *,
        known_securities: set[str],
        as_of_date: date,
        security_aliases: dict[str, str] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        grouped: dict[str, dict[str, list[RawRow]]] = defaultdict(
            lambda: {
                "income": [],
                "cashflow": [],
                "fina_indicator": [],
                "balancesheet": [],
            }
        )
        for dataset, source_rows in (
            ("income", income_rows),
            ("cashflow", cashflow_rows),
            ("fina_indicator", indicator_rows),
            ("balancesheet", balance_rows or []),
        ):
            for row in source_rows:
                source_ts_code = str(row.get("ts_code") or "").strip()
                ts_code = (security_aliases or {}).get(source_ts_code, source_ts_code)
                if ts_code:
                    grouped[ts_code][dataset].append(
                        dict(row) | {"_source_ts_code": source_ts_code}
                    )

        unknown_securities = set(grouped) - known_securities
        metrics: list[dict[str, Any]] = []
        for ts_code in sorted(set(grouped) & known_securities):
            security_rows = grouped[ts_code]
            merged = cls._merge_security_reports(
                ts_code,
                security_rows["income"],
                security_rows["cashflow"],
                security_rows["fina_indicator"],
                balance_rows=security_rows["balancesheet"],
                as_of_date=as_of_date,
                quarter_limit=1,
                annual_years=1,
            )
            metrics.extend(
                metric for metric in merged if metric["report_period"] == period
            )
        return metrics, len(unknown_securities)

    @classmethod
    def _merge_market_period_versions(
        cls,
        period: date,
        income_rows: list[RawRow],
        cashflow_rows: list[RawRow],
        indicator_rows: list[RawRow],
        balance_rows: list[RawRow] | None = None,
        *,
        known_securities: set[str],
        observation_cutoff: date,
        security_aliases: dict[str, str] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        grouped: dict[str, dict[str, list[RawRow]]] = defaultdict(
            lambda: {
                "income": [],
                "cashflow": [],
                "fina_indicator": [],
                "balancesheet": [],
            }
        )
        for dataset, source_rows in (
            ("income", income_rows),
            ("cashflow", cashflow_rows),
            ("fina_indicator", indicator_rows),
            ("balancesheet", balance_rows or []),
        ):
            for row in source_rows:
                source_ts_code = str(row.get("ts_code") or "").strip()
                ts_code = (security_aliases or {}).get(source_ts_code, source_ts_code)
                if ts_code:
                    grouped[ts_code][dataset].append(
                        dict(row) | {"_source_ts_code": source_ts_code}
                    )

        unknown_securities = set(grouped) - known_securities
        versioned: dict[tuple[str, date, date], dict[str, Any]] = {}
        for ts_code in sorted(set(grouped) & known_securities):
            security_rows = grouped[ts_code]
            known_dates = sorted(
                {
                    known_at
                    for rows in security_rows.values()
                    for row in rows
                    if (known_at := cls._known_date(row)) is not None
                    and known_at <= observation_cutoff
                }
            )
            for known_at in known_dates:
                merged = cls._merge_security_reports(
                    ts_code,
                    security_rows["income"],
                    security_rows["cashflow"],
                    security_rows["fina_indicator"],
                    balance_rows=security_rows["balancesheet"],
                    as_of_date=known_at,
                    quarter_limit=1,
                    annual_years=1,
                )
                for metric in merged:
                    if metric["report_period"] != period:
                        continue
                    metric["raw_evidence"].update(
                        {
                            "point_in_time_version": True,
                            "version_observation_cutoff": (
                                observation_cutoff.isoformat()
                            ),
                        }
                    )
                    key = (
                        str(metric["ts_code"]),
                        metric["report_period"],
                        metric["known_at"],
                    )
                    versioned[key] = metric
        return list(versioned.values()), len(unknown_securities)

    @classmethod
    def _merge_security_reports(
        cls,
        ts_code: str,
        income_rows: list[RawRow],
        cashflow_rows: list[RawRow],
        indicator_rows: list[RawRow],
        *,
        balance_rows: list[RawRow] | None = None,
        as_of_date: date,
        quarter_limit: int,
        annual_years: int,
    ) -> list[dict[str, Any]]:
        income = cls._latest_by_period(income_rows, as_of_date)
        cashflow = cls._latest_by_period(cashflow_rows, as_of_date)
        indicators = cls._latest_by_period(indicator_rows, as_of_date)
        balances = cls._latest_by_period(balance_rows or [], as_of_date)
        periods = sorted(
            set(income) | set(cashflow) | set(indicators) | set(balances),
            reverse=True,
        )
        annual_start_year = as_of_date.year - annual_years
        selected = set(periods[:quarter_limit])
        selected.update(
            period
            for period in periods
            if period.month == 12
            and period.day == 31
            and period.year >= annual_start_year
        )
        result: list[dict[str, Any]] = []
        for period in sorted(selected, reverse=True):
            income_row = income.get(period, {})
            cashflow_row = cashflow.get(period, {})
            indicator_row = indicators.get(period, {})
            balance_row = balances.get(period, {})
            known_dates = [
                value
                for value in (
                    cls._known_date(income_row),
                    cls._known_date(cashflow_row),
                    cls._known_date(indicator_row),
                    cls._known_date(balance_row),
                )
                if value is not None
            ]
            if not known_dates:
                continue
            known_at = max(known_dates)
            revenue = cls._decimal(income_row.get("total_revenue"))
            net_profit = cls._decimal(income_row.get("n_income_attr_p"))
            operating_cash_flow = cls._decimal(cashflow_row.get("n_cashflow_act"))
            cash_conversion = None
            if (
                net_profit is not None
                and net_profit != Decimal("0")
                and operating_cash_flow is not None
            ):
                cash_conversion = operating_cash_flow / net_profit
            required = (revenue, net_profit, operating_cash_flow)
            result.append(
                {
                    "ts_code": ts_code,
                    "report_period": period,
                    "announcement_date": known_at,
                    "known_at": known_at,
                    "report_type": cls._report_type(period),
                    "is_restated": any(
                        str(row.get("report_type") or "").strip() == "4"
                        for row in (income_row, cashflow_row)
                    ),
                    "revenue": revenue,
                    "revenue_yoy": cls._decimal(indicator_row.get("tr_yoy")),
                    "net_profit_parent": net_profit,
                    "net_profit_parent_yoy": cls._decimal(
                        indicator_row.get("netprofit_yoy")
                    ),
                    "deducted_net_profit": cls._decimal(
                        indicator_row.get("profit_dedt")
                    ),
                    "deducted_net_profit_yoy": cls._decimal(
                        indicator_row.get("dt_netprofit_yoy")
                    ),
                    "roe": cls._decimal(indicator_row.get("roe")),
                    "gross_margin": cls._decimal(
                        indicator_row.get("grossprofit_margin")
                    ),
                    "net_margin": cls._decimal(
                        indicator_row.get("netprofit_margin")
                    ),
                    "operating_cash_flow": operating_cash_flow,
                    "operating_cash_flow_to_net_profit": cash_conversion,
                    "debt_to_assets": cls._decimal(
                        indicator_row.get("debt_to_assets")
                    ),
                    "current_ratio": cls._decimal(indicator_row.get("current_ratio")),
                    "eps": cls._decimal(indicator_row.get("eps")),
                    "cash_and_equivalents": cls._decimal(balance_row.get("money_cap")),
                    "accounts_receivable": cls._decimal(
                        balance_row.get("accounts_receiv")
                    ),
                    "inventories": cls._decimal(balance_row.get("inventories")),
                    "goodwill": cls._decimal(balance_row.get("goodwill")),
                    "current_assets": cls._decimal(
                        balance_row.get("total_cur_assets")
                    ),
                    "total_assets": cls._decimal(balance_row.get("total_assets")),
                    "short_term_borrowings": cls._decimal(balance_row.get("st_borr")),
                    "long_term_borrowings": cls._decimal(balance_row.get("lt_borr")),
                    "bonds_payable": cls._decimal(balance_row.get("bond_payable")),
                    "current_liabilities": cls._decimal(
                        balance_row.get("total_cur_liab")
                    ),
                    "total_liabilities": cls._decimal(balance_row.get("total_liab")),
                    "quality_status": (
                        "valid" if all(value is not None for value in required) else "partial"
                    ),
                    "raw_evidence": {
                        "income_ann_date": cls._date_text(cls._known_date(income_row)),
                        "cashflow_ann_date": cls._date_text(
                            cls._known_date(cashflow_row)
                        ),
                        "indicator_ann_date": cls._date_text(
                            cls._known_date(indicator_row)
                        ),
                        "balancesheet_ann_date": cls._date_text(
                            cls._known_date(balance_row)
                        ),
                        "income_update_flag": income_row.get("update_flag"),
                        "cashflow_update_flag": cashflow_row.get("update_flag"),
                        "indicator_update_flag": indicator_row.get("update_flag"),
                        "balancesheet_update_flag": balance_row.get("update_flag"),
                        "income_supplier_report_type": income_row.get("report_type"),
                        "cashflow_supplier_report_type": cashflow_row.get("report_type"),
                        "income_source_ts_code": income_row.get("_source_ts_code"),
                        "cashflow_source_ts_code": cashflow_row.get("_source_ts_code"),
                        "indicator_source_ts_code": indicator_row.get("_source_ts_code"),
                        "balancesheet_source_ts_code": balance_row.get("_source_ts_code"),
                    },
                }
            )
        return result

    @classmethod
    def _latest_by_period(
        cls,
        rows: list[RawRow],
        as_of_date: date,
    ) -> dict[date, RawRow]:
        selected: dict[date, RawRow] = {}
        for row in rows:
            supplier_report_type = str(row.get("report_type") or "").strip()
            if supplier_report_type and supplier_report_type not in {"1", "4", "5"}:
                continue
            period = cls._parse_date(row.get("end_date"))
            known_at = cls._known_date(row)
            if period is None or known_at is None:
                continue
            if period > as_of_date or known_at > as_of_date:
                continue
            current = selected.get(period)
            current_known_at = cls._known_date(current or {})
            candidate_rank = cls._statement_version_rank(row, known_at)
            current_rank = (
                cls._statement_version_rank(current, current_known_at)
                if current is not None and current_known_at is not None
                else None
            )
            if current_rank is None or candidate_rank > current_rank:
                selected[period] = row
        return selected

    @staticmethod
    def _statement_version_rank(row: RawRow, known_at: date) -> tuple[date, int, int]:
        """Prefer the latest disclosure, then consolidated and revised statements."""
        update_rank = 1 if str(row.get("update_flag") or "").strip() == "1" else 0
        report_type = str(row.get("report_type") or "").strip()
        consolidated_rank = {"1": 3, "4": 2, "5": 1}.get(report_type, 0)
        return known_at, consolidated_rank, update_rank

    @classmethod
    def _known_date(cls, row: RawRow) -> date | None:
        return cls._parse_date(row.get("f_ann_date") or row.get("ann_date"))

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
    def _decimal(value: Any) -> Decimal | None:
        if value is None or value == "":
            return None
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
        return result if result.is_finite() else None

    @staticmethod
    def _report_type(period: date) -> str:
        if (period.month, period.day) == (12, 31):
            return "annual"
        if (period.month, period.day) == (6, 30):
            return "semiannual"
        if (period.month, period.day) in {(3, 31), (9, 30)}:
            return "quarterly"
        return "other"

    @staticmethod
    def _date_text(value: date | None) -> str | None:
        return value.isoformat() if value is not None else None

    def _start_period_batch(
        self,
        job_id: UUID,
        batch_id: UUID,
        period: date,
        as_of_date: date,
        *,
        mode: str = "market_period_vip",
    ) -> None:
        metadata = {
            "period": period.isoformat(),
            "as_of_date": as_of_date.isoformat(),
            "mode": mode,
            "request_limit": 4,
        }
        with open_database(self.store) as connection:
            connection.execute(
                """
                insert into data_batch(
                    id, job_id, source, dataset, mode, status,
                    requested_start, requested_end, metadata
                ) values (
                    %s, %s, 'tushare', %s, %s,
                    'running', %s, %s, %s
                )
                """,
                (
                    batch_id,
                    job_id,
                    DATASET,
                    mode,
                    period,
                    period,
                    Jsonb(metadata),
                ),
            )
            connection.commit()

    def _start_completion_batch(
        self,
        job_id: UUID,
        batch_id: UUID,
        period: date,
        as_of_date: date,
        announcement_dates: list[date],
    ) -> None:
        metadata = {
            "period": period.isoformat(),
            "as_of_date": as_of_date.isoformat(),
            "mode": "announcement_partition_completion",
            "announcement_dates": [
                value.isoformat() for value in sorted(set(announcement_dates))
            ],
            "request_limit": len(set(announcement_dates)),
        }
        with open_database(self.store) as connection:
            connection.execute(
                """
                insert into data_batch(
                    id, job_id, source, dataset, mode, status,
                    requested_start, requested_end, metadata
                ) values (
                    %s, %s, 'tushare', %s, 'announcement_partition_completion',
                    'running', %s, %s, %s
                )
                """,
                (batch_id, job_id, DATASET, period, period, Jsonb(metadata)),
            )
            connection.commit()

    def _persist_period_batch(
        self,
        batch_id: UUID,
        raw_records: list[tuple[str, RawRow]],
        metrics: list[dict[str, Any]],
        endpoint_errors: list[dict[str, str]],
        *,
        unknown_security_count: int,
        status: str,
        source_version: str = SOURCE_VERSION,
    ) -> None:
        with open_database(self.store) as connection:
            with connection.cursor() as cursor:
                for chunk in self._chunks(raw_records, 2000):
                    cursor.executemany(
                        """
                        insert into raw_data_record(
                            batch_id, source, dataset, natural_key, payload, checksum
                        ) values (%s, 'tushare', %s, %s, %s, %s)
                        """,
                        [
                            self._raw_record(batch_id, dataset, row)
                            for dataset, row in chunk
                        ],
                    )
                for chunk in self._chunks(metrics, 1000):
                    cursor.executemany(
                        """
                        insert into financial_report_metric(
                        ts_code, report_period, announcement_date, known_at,
                        report_type, statement_scope, revenue, revenue_yoy,
                        net_profit_parent, net_profit_parent_yoy,
                        deducted_net_profit, deducted_net_profit_yoy,
                        roe, gross_margin, net_margin, operating_cash_flow,
                        operating_cash_flow_to_net_profit, debt_to_assets,
                        current_ratio, eps, cash_and_equivalents,
                        accounts_receivable, inventories, goodwill,
                        current_assets, total_assets, short_term_borrowings,
                        long_term_borrowings, bonds_payable,
                        current_liabilities, total_liabilities,
                        source, source_batch_id,
                        source_version, is_restated, quality_status, raw_evidence
                        ) values (
                        %(ts_code)s, %(report_period)s, %(announcement_date)s,
                        %(known_at)s, %(report_type)s, 'consolidated',
                        %(revenue)s, %(revenue_yoy)s, %(net_profit_parent)s,
                        %(net_profit_parent_yoy)s, %(deducted_net_profit)s,
                        %(deducted_net_profit_yoy)s, %(roe)s, %(gross_margin)s,
                        %(net_margin)s, %(operating_cash_flow)s,
                        %(operating_cash_flow_to_net_profit)s,
                        %(debt_to_assets)s, %(current_ratio)s, %(eps)s,
                        %(cash_and_equivalents)s, %(accounts_receivable)s,
                        %(inventories)s, %(goodwill)s, %(current_assets)s,
                        %(total_assets)s, %(short_term_borrowings)s,
                        %(long_term_borrowings)s, %(bonds_payable)s,
                        %(current_liabilities)s, %(total_liabilities)s,
                        'tushare', %(source_batch_id)s, %(source_version)s,
                        %(is_restated)s, %(quality_status)s, %(raw_evidence)s
                        )
                        on conflict (ts_code, report_period, known_at, source, source_version)
                        do update set
                        announcement_date=excluded.announcement_date,
                        revenue=excluded.revenue,
                        revenue_yoy=excluded.revenue_yoy,
                        net_profit_parent=excluded.net_profit_parent,
                        net_profit_parent_yoy=excluded.net_profit_parent_yoy,
                        deducted_net_profit=excluded.deducted_net_profit,
                        deducted_net_profit_yoy=excluded.deducted_net_profit_yoy,
                        roe=excluded.roe,
                        gross_margin=excluded.gross_margin,
                        net_margin=excluded.net_margin,
                        operating_cash_flow=excluded.operating_cash_flow,
                        operating_cash_flow_to_net_profit=
                            excluded.operating_cash_flow_to_net_profit,
                        debt_to_assets=excluded.debt_to_assets,
                        current_ratio=excluded.current_ratio,
                        eps=excluded.eps,
                        cash_and_equivalents=excluded.cash_and_equivalents,
                        accounts_receivable=excluded.accounts_receivable,
                        inventories=excluded.inventories,
                        goodwill=excluded.goodwill,
                        current_assets=excluded.current_assets,
                        total_assets=excluded.total_assets,
                        short_term_borrowings=excluded.short_term_borrowings,
                        long_term_borrowings=excluded.long_term_borrowings,
                        bonds_payable=excluded.bonds_payable,
                        current_liabilities=excluded.current_liabilities,
                        total_liabilities=excluded.total_liabilities,
                        source_batch_id=excluded.source_batch_id,
                        is_restated=excluded.is_restated,
                        quality_status=excluded.quality_status,
                        raw_evidence=excluded.raw_evidence,
                        updated_at=now()
                        """,
                        [
                            {
                                **metric,
                                "source_batch_id": batch_id,
                                "source_version": source_version,
                                "raw_evidence": Jsonb(metric["raw_evidence"]),
                            }
                            for metric in chunk
                        ],
                    )
            result = {
                "raw_row_count": len(raw_records),
                "normalized_candidate_count": len(metrics) + unknown_security_count,
                "metric_row_count": len(metrics),
                "unknown_security_count": unknown_security_count,
                "endpoint_errors": endpoint_errors,
            }
            connection.execute(
                """
                update data_batch
                set status=%s, row_count=%s, accepted_count=%s,
                    rejected_count=%s, metadata=metadata || %s,
                    completed_at=now()
                where id=%s
                """,
                (
                    status,
                    len(raw_records),
                    len(metrics),
                    unknown_security_count,
                    Jsonb(result),
                    batch_id,
                ),
            )
            connection.commit()

    @staticmethod
    def _raw_record(
        batch_id: UUID,
        dataset: str,
        row: RawRow,
    ) -> tuple[Any, ...]:
        canonical = json.dumps(row, ensure_ascii=False, sort_keys=True, default=str)
        natural_key = ":".join(
            str(row.get(field) or "")
            for field in (
                "ts_code",
                "end_date",
                "f_ann_date",
                "ann_date",
                "report_type",
                "comp_type",
                "update_flag",
            )
        )
        return (
            batch_id,
            f"financial_{dataset}",
            natural_key,
            Jsonb(row),
            hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        )

    @staticmethod
    def _chunks(items: list[Any], size: int) -> list[list[Any]]:
        return [items[index : index + size] for index in range(0, len(items), size)]

    def _mark_batch_failed(
        self,
        batch_id: UUID,
        message: str,
        endpoint_errors: list[dict[str, str]],
    ) -> None:
        with open_database(self.store) as connection:
            connection.execute(
                """
                update data_batch set
                    status='failed', error_message=%s,
                    metadata=metadata || %s, completed_at=now()
                where id=%s
                """,
                (message[:1000], Jsonb({"endpoint_errors": endpoint_errors}), batch_id),
            )
            connection.commit()

    def _complete_job(
        self,
        job_id: UUID,
        status: str,
        result: dict[str, Any],
    ) -> None:
        with open_database(self.store) as connection:
            connection.execute(
                """
                update sync_job
                set status=%s, result=%s, completed_at=now()
                where id=%s
                """,
                (status, Jsonb(result), job_id),
            )
            connection.commit()

    def _mark_job_failed(self, job_id: UUID, message: str) -> None:
        with open_database(self.store) as connection:
            connection.execute(
                """
                update sync_job
                set status='failed', error_message=%s, completed_at=now()
                where id=%s
                """,
                (message[:1000], job_id),
            )
            connection.commit()
