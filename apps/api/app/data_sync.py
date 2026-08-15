import re
from collections.abc import Callable
from datetime import date, timedelta
from functools import partial
from typing import Any
from uuid import UUID

from .config_store import EncryptedBootstrapStore
from .data_quality import (
    NormalizedResult,
    QualityIssue,
    normalize_adjustment_factor,
    normalize_broker_recommendation,
    normalize_cn_gdp,
    normalize_company_profile,
    normalize_concept_master,
    normalize_concept_membership,
    normalize_concept_moneyflow,
    normalize_daily_bar,
    normalize_daily_basic_metric,
    normalize_disclosure_schedule,
    normalize_dividend_event,
    normalize_dragon_tiger_daily,
    normalize_dragon_tiger_seat,
    normalize_fund_profile,
    normalize_futures_contract_profile,
    normalize_fx_instrument_profile,
    normalize_hk_security_profile,
    normalize_holder_trade_event,
    normalize_index_weight,
    normalize_industry_moneyflow,
    normalize_macro_schedule,
    normalize_pledge_snapshot,
    normalize_price_limit,
    normalize_repurchase_event,
    normalize_security,
    normalize_security_margin,
    normalize_security_moneyflow,
    normalize_share_float_event,
    normalize_shareholder_number,
    normalize_shibor,
    normalize_st_status,
    normalize_top_holder,
    normalize_trade_calendar,
    normalize_trading_halt,
)
from .data_repository import DataRepository, quality_issues_are_quarantined
from .data_sources import (
    AkshareAdapter,
    DataSourceFailoverError,
    DataSourceRouter,
    RoutedRows,
    TdxAdapter,
    TushareAdapter,
)
from .data_sources.base import DataSourceError, RawRow
from .database import DatabaseUnavailableError, open_database
from .migrations import MigrationError, apply_migrations
from .research_freshness_service import ResearchFreshnessService
from .schemas import (
    DailyBackfillRequest,
    DividendBackfillRequest,
    FoundationSyncRequest,
    MarketEvidenceSyncRequest,
    ReferenceBackfillRequest,
)


class DataSyncError(RuntimeError):
    """Raised when a foundation sync cannot be prepared or executed."""


Normalizer = Callable[[dict[str, Any]], NormalizedResult]
Upserter = Callable[[list[dict[str, Any]], str, UUID], None]


def _month_keys(start_date: date, end_date: date, *, future_months: int = 0) -> list[str]:
    cursor = start_date.replace(day=1)
    target = end_date.replace(day=1)
    for _ in range(future_months):
        target = (target.replace(day=28) + timedelta(days=4)).replace(day=1)
    result: list[str] = []
    while cursor <= target:
        result.append(cursor.strftime("%Y%m"))
        cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    return result


class FoundationSyncService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
        source_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config
        self.source_config = source_config

    def _sources(self) -> dict[str, Any]:
        config = self.source_config or self.store.raw_data_sources()
        if config is None:
            raise DataSyncError("数据库未配置来源参数，请先在系统设置中配置后重试")
        return config

    @staticmethod
    def _source_clients(
        source_config: dict[str, Any],
        *,
        tushare_interval: float = 0.16,
    ) -> tuple[DataSourceRouter, TdxAdapter, TushareAdapter, AkshareAdapter]:
        priority = [str(item) for item in source_config.get("priority", [])]
        if set(priority) != {"tdx", "tushare", "akshare"}:
            priority = ["tdx", "tushare", "akshare"]
        router = DataSourceRouter(
            priority,
            enabled={
                "tdx": bool(source_config.get("tdx_access_key")),
                "tushare": bool(source_config.get("tushare_token")),
                "akshare": bool(source_config.get("akshare_enabled", True)),
            },
        )
        return (
            router,
            TdxAdapter(),
            TushareAdapter(
                str(source_config["tushare_token"]),
                min_interval_seconds=tushare_interval,
            ),
            AkshareAdapter(),
        )

    @staticmethod
    def _validate_routed_rows(
        rows: list[RawRow],
        normalizer: Normalizer,
        *,
        allow_empty: bool = False,
    ) -> None:
        if not rows and allow_empty:
            return
        if not rows:
            raise DataSourceError("鏁版嵁婧愯繑鍥炵┖鏁版嵁")
        accepted = sum(normalizer(row).row is not None for row in rows)
        if accepted == 0 or accepted / len(rows) < 0.95:
            raise DataSourceError(f"关键字段通过率不足，已通过={accepted}/{len(rows)}")

    @staticmethod
    def _validate_daily_routed_rows(
        rows: list[RawRow],
        expected_codes: int,
    ) -> None:
        FoundationSyncService._validate_routed_rows(
            rows,
            normalize_daily_bar,
        )
        normalized = [normalize_daily_bar(row).row for row in rows]
        complete_returns = sum(
            row is not None and row["pre_close"] is not None and row["pct_change"] is not None
            for row in normalized
        )
        if complete_returns == 0 or complete_returns / len(rows) < 0.95:
            raise DataSourceError(
                "昨收与涨跌幅完整性门禁未通过："
                f"有效返回数={complete_returns}/{len(rows)}"
            )
        minimum_coverage = int(expected_codes * 0.95)
        if expected_codes and len(rows) < minimum_coverage:
            raise DataSourceError(f"数量覆盖不足: {len(rows)}/{expected_codes}")

    @staticmethod
    def _route_calendar(
        router: DataSourceRouter,
        tushare: TushareAdapter,
        akshare: AkshareAdapter,
        exchange: str,
        start_date: date,
        end_date: date,
    ) -> RoutedRows:
        return router.fetch(
            "trade_calendar",
            {
                "tushare": partial(
                    tushare.fetch_trade_calendar,
                    exchange,
                    start_date,
                    end_date,
                ),
                "akshare": partial(
                    akshare.fetch_trade_calendar,
                    start_date,
                    end_date,
                    exchange=exchange,
                ),
            },
            validator=lambda rows: FoundationSyncService._validate_routed_rows(
                rows,
                normalize_trade_calendar,
            ),
        )

    @staticmethod
    def _route_daily_bar(
        router: DataSourceRouter,
        tdx: TdxAdapter,
        tushare: TushareAdapter,
        akshare: AkshareAdapter,
        stock_codes: list[str],
        trade_date: date,
    ) -> RoutedRows:
        return router.fetch(
            "daily_bar",
            {
                "tdx": partial(
                    tdx.fetch_daily_bars,
                    stock_codes,
                    trade_date,
                ),
                "tushare": partial(tushare.fetch_daily, trade_date),
                "akshare": partial(akshare.fetch_daily, trade_date),
            },
            validator=lambda rows: FoundationSyncService._validate_daily_routed_rows(
                rows,
                len(stock_codes),
            ),
        )

    @staticmethod
    def _route_tushare_dataset(
        router: DataSourceRouter,
        dataset: str,
        fetcher: Callable[[], list[RawRow]],
        normalizer: Normalizer,
        *,
        allow_empty: bool = False,
    ) -> RoutedRows:
        return router.fetch(
            dataset,
            {"tushare": fetcher},
            allow_empty=allow_empty,
            validator=lambda rows: FoundationSyncService._validate_routed_rows(
                rows,
                normalizer,
                allow_empty=allow_empty,
            ),
        )

    def prepare_job(self, request: FoundationSyncRequest) -> UUID:
        return self._prepare_job("foundation_sync", request.model_dump(mode="json"))

    def prepare_backfill_job(self, request: DailyBackfillRequest) -> UUID:
        return self._prepare_job("daily_backfill", request.model_dump(mode="json"))

    def prepare_reference_backfill_job(self, request: ReferenceBackfillRequest) -> UUID:
        return self._prepare_job("reference_backfill", request.model_dump(mode="json"))

    def prepare_dividend_backfill_job(self, request: DividendBackfillRequest) -> UUID:
        return self._prepare_job("dividend_backfill", request.model_dump(mode="json"))

    def prepare_market_evidence_job(self, request: MarketEvidenceSyncRequest) -> UUID:
        return self._prepare_job("market_evidence_sync", request.model_dump(mode="json"))

    def _prepare_job(self, job_type: str, parameters: dict[str, Any]) -> UUID:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                return repository.create_job(job_type, parameters)
        except (DatabaseUnavailableError, MigrationError) as exc:
            raise DataSyncError(str(exc)) from exc

    def run_job(self, job_id: UUID, request: FoundationSyncRequest) -> None:
        try:
            source_config = self._sources()
            router, tdx, tushare, akshare = self._source_clients(source_config)
            primary_source = router.priority[0]
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                repository.mark_job_running(job_id)
                summaries: list[dict[str, Any]] = []
                retry_datasets = set(request.retry_datasets or [])

                def should_sync(dataset: str) -> bool:
                    return not retry_datasets or dataset in retry_datasets

                def reused_summary(dataset: str, source: str = primary_source) -> dict[str, Any]:
                    return {
                        "dataset": dataset,
                        "source": source,
                        "status": "succeeded",
                        "accepted_count": 0,
                        "rejected_count": 0,
                        "reason": "reused_previous_success",
                    }

                summaries.append(
                    self._ingest(
                        repository,
                        job_id=job_id,
                        source=primary_source,
                        dataset="security_master",
                        mode="full",
                        fetcher=lambda: router.fetch(
                            "security_master",
                            {
                                "tushare": tushare.fetch_security_master,
                                "akshare": akshare.fetch_security_master,
                            },
                            validator=lambda rows: self._validate_routed_rows(
                                rows,
                                normalize_security,
                            ),
                        ),
                        normalizer=normalize_security,
                        upserter=repository.upsert_securities,
                        key_fields=("ts_code",),
                    )
                    if should_sync("security_master")
                    else reused_summary("security_master")
                )

                company_observed_on = date.today()
                latest_company_observation = (
                    repository.latest_company_profile_observed_on()
                )
                company_profile_due = (
                    request.trigger == "manual"
                    or latest_company_observation is None
                    or latest_company_observation <= company_observed_on - timedelta(days=7)
                )
                if not should_sync("security_company_profile_snapshot"):
                    summaries.append(
                        reused_summary("security_company_profile_snapshot", "tushare")
                    )
                elif company_profile_due:
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source="tushare",
                            dataset="security_company_profile_snapshot",
                            mode="observation_snapshot",
                            requested_start=company_observed_on,
                            requested_end=company_observed_on,
                            fetcher=tushare.fetch_company_profiles,
                            normalizer=partial(
                                normalize_company_profile,
                                observed_on=company_observed_on,
                            ),
                            upserter=repository.upsert_company_profiles,
                            key_fields=("ts_code",),
                            metadata={
                                "availability_scope": "observation_snapshot",
                                "historical_backfill_forbidden": True,
                                "automatic_refresh_interval_days": 7,
                            },
                            validate_security_reference=True,
                            skip_unreferenced=True,
                        )
                    )
                else:
                    assert latest_company_observation is not None
                    summaries.append(
                        {
                            "dataset": "security_company_profile_snapshot",
                            "source": "tushare",
                            "status": "skipped",
                            "reason": "automatic_weekly_snapshot_not_due",
                            "latest_observed_on": latest_company_observation.isoformat(),
                        }
                    )

                for exchange in ("SSE", "SZSE"):
                    dataset = f"trade_calendar_{exchange.lower()}"
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset=dataset,
                            mode="range",
                            requested_start=request.calendar_start,
                            requested_end=request.calendar_end,
                            fetcher=partial(
                                self._route_calendar,
                                router,
                                tushare,
                                akshare,
                                exchange,
                                request.calendar_start,
                                request.calendar_end,
                            ),
                            normalizer=normalize_trade_calendar,
                            upserter=repository.upsert_trade_calendar,
                            key_fields=("exchange", "cal_date"),
                        )
                        if should_sync(dataset)
                        else reused_summary(dataset)
                    )

                daily_date = request.daily_trade_date or repository.latest_open_date(
                    "SSE",
                    min(request.calendar_end, date.today()),
                )
                if daily_date is None:
                    summaries.append(
                        {
                            "dataset": "daily_bar",
                            "status": "failed",
                            "accepted_count": 0,
                            "rejected_count": 0,
                            "message": "浜ゆ槗鏃ュ巻涓病鏈夊彲鐢ㄤ氦鏄撴棩",
                        }
                    )
                else:
                    stock_codes = repository.security_codes_for_range(
                        daily_date,
                        daily_date,
                    )
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset="daily_bar",
                            mode="trade_date",
                            requested_start=daily_date,
                            requested_end=daily_date,
                            fetcher=partial(
                                self._route_daily_bar,
                                router,
                                tdx,
                                tushare,
                                akshare,
                                stock_codes,
                                daily_date,
                            ),
                            normalizer=normalize_daily_bar,
                            upserter=repository.upsert_daily_bars,
                            key_fields=("ts_code", "trade_date"),
                            metadata={
                                "trade_date": daily_date.isoformat(),
                                "volume_unit": "share",
                                "amount_unit": "CNY",
                                "source_volume_unit": "hand",
                                "source_amount_unit": "thousand_CNY",
                            },
                            validate_security_reference=True,
                        )
                        if should_sync("daily_bar")
                        else reused_summary("daily_bar")
                    )
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset="daily_basic",
                            mode="trade_date",
                            requested_start=daily_date,
                            requested_end=daily_date,
                            fetcher=lambda: router.fetch(
                                "daily_basic",
                                {"tushare": lambda: tushare.fetch_daily_basic_metrics(daily_date)},
                                validator=lambda rows: self._validate_routed_rows(
                                    rows,
                                    normalize_daily_basic_metric,
                                ),
                            ),
                            normalizer=normalize_daily_basic_metric,
                            upserter=repository.upsert_daily_basic_metrics,
                            key_fields=("ts_code", "trade_date"),
                            metadata={
                                "trade_date": daily_date.isoformat(),
                                "share_unit": "share",
                                "market_value_unit": "CNY",
                                "source_share_unit": "ten_thousand_share",
                                "source_market_value_unit": "ten_thousand_CNY",
                                "synchronized_with_daily_bar": True,
                            },
                            validate_security_reference=True,
                        )
                        if should_sync("daily_basic")
                        else reused_summary("daily_basic")
                    )
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset="adjustment_factor",
                            mode="trade_date",
                            requested_start=daily_date,
                            requested_end=daily_date,
                            fetcher=lambda: router.fetch(
                                "adjustment_factor",
                                {"tushare": lambda: tushare.fetch_adjustment_factors(daily_date)},
                                validator=lambda rows: self._validate_routed_rows(
                                    rows,
                                    normalize_adjustment_factor,
                                ),
                            ),
                            normalizer=normalize_adjustment_factor,
                            upserter=repository.upsert_adjustment_factors,
                            key_fields=("ts_code", "trade_date"),
                            metadata={
                                "trade_date": daily_date.isoformat(),
                                "point_in_time": True,
                                "automatic_research_input": True,
                            },
                            validate_security_reference=True,
                        )
                        if should_sync("adjustment_factor")
                        else reused_summary("adjustment_factor")
                    )
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset="trading_halt",
                            mode="trade_date",
                            requested_start=daily_date,
                            requested_end=daily_date,
                            fetcher=lambda: router.fetch(
                                "trading_halt",
                                {"tushare": lambda: tushare.fetch_trading_halts(daily_date)},
                                allow_empty=True,
                                validator=lambda rows: self._validate_routed_rows(
                                    rows,
                                    normalize_trading_halt,
                                    allow_empty=True,
                                ),
                            ),
                            normalizer=normalize_trading_halt,
                            upserter=repository.upsert_trading_halts,
                            key_fields=(
                                "ts_code",
                                "trade_date",
                                "suspend_type",
                                "suspend_timing",
                            ),
                            metadata={
                                "trade_date": daily_date.isoformat(),
                                "point_in_time": True,
                                "automatic_research_input": True,
                            },
                            validate_security_reference=True,
                            allow_empty=True,
                        )
                        if should_sync("trading_halt")
                        else reused_summary("trading_halt")
                    )
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset="price_limit",
                            mode="trade_date",
                            requested_start=daily_date,
                            requested_end=daily_date,
                            fetcher=lambda: router.fetch(
                                "price_limit",
                                {"tushare": lambda: tushare.fetch_price_limits(daily_date)},
                                validator=lambda rows: self._validate_routed_rows(
                                    rows,
                                    normalize_price_limit,
                                ),
                            ),
                            normalizer=normalize_price_limit,
                            upserter=repository.upsert_price_limits,
                            key_fields=("ts_code", "trade_date"),
                            metadata={
                                "trade_date": daily_date.isoformat(),
                                "point_in_time": True,
                                "scope": "security_master_equities",
                                "automatic_research_input": True,
                            },
                            validate_security_reference=True,
                            skip_unreferenced=True,
                        )
                        if should_sync("price_limit")
                        else reused_summary("price_limit")
                    )
                    summaries.append(
                        self._ingest(
                            repository,
                            job_id=job_id,
                            source=primary_source,
                            dataset="st_status",
                            mode="trade_date",
                            requested_start=daily_date,
                            requested_end=daily_date,
                            fetcher=lambda: router.fetch(
                                "st_status",
                                {"tushare": lambda: tushare.fetch_st_statuses(daily_date)},
                                allow_empty=True,
                                validator=lambda rows: self._validate_routed_rows(
                                    rows,
                                    normalize_st_status,
                                    allow_empty=True,
                                ),
                            ),
                            normalizer=normalize_st_status,
                            upserter=repository.upsert_st_statuses,
                            key_fields=("ts_code", "trade_date"),
                            metadata={
                                "trade_date": daily_date.isoformat(),
                                "point_in_time": True,
                                "source_coverage_start": "2016-01-01",
                                "automatic_research_input": True,
                            },
                            validate_security_reference=True,
                            allow_empty=True,
                        )
                        if should_sync("st_status")
                        else reused_summary("st_status")
                    )

                failed = sum(summary["status"] == "failed" for summary in summaries)
                partial_count = sum(summary["status"] == "partial" for summary in summaries)
                status = (
                    "failed"
                    if failed == len(summaries)
                    else "partial"
                    if failed or partial_count
                    else "succeeded"
                )
                research_result: dict[str, Any] = {
                    "status": "not_requested",
                }
                research_required = {
                    "daily_bar",
                    "daily_basic",
                    "adjustment_factor",
                    "trading_halt",
                    "price_limit",
                    "st_status",
                }
                research_input_status = {
                    str(summary["dataset"]): str(summary["status"])
                    for summary in summaries
                    if summary["dataset"] in research_required
                }
                research_inputs_ready = (
                    daily_date is not None
                    and set(research_input_status) == research_required
                    and all(value == "succeeded" for value in research_input_status.values())
                )
                if research_inputs_ready and request.advance_research:
                    try:
                        freshness_service = ResearchFreshnessService(
                            store=self.store,
                            database_config=self.database_config,
                        )
                        freshness = freshness_service.snapshot()
                        if freshness["strategy_current"]:
                            research_result = {
                                "status": "already_current",
                                "target_trade_date": self._json_safe_date(
                                    freshness["latest_input_date"]
                                ),
                            }
                        else:
                            advancement_id = freshness_service.prepare_advancement()
                            freshness_service.run_advancement(advancement_id)
                            advancement = freshness_service.get_run(advancement_id)
                            research_result = {
                                "status": (advancement["status"] if advancement else "unknown"),
                                "run_id": str(advancement_id),
                                "target_trade_date": (
                                    daily_date.isoformat() if daily_date else None
                                ),
                            }
                            if not advancement or advancement["status"] != "succeeded":
                                status = "partial"
                    except Exception as exc:
                        status = "partial"
                        research_result = {
                            "status": "failed",
                            "message": str(exc),
                        }
                repository.complete_job(
                    job_id,
                    status,
                    {
                        "datasets": summaries,
                        "daily_trade_date": daily_date.isoformat() if daily_date else None,
                        "research_advancement": research_result,
                    },
                    error_message=FoundationSyncService._first_failure_message(summaries),
                )
        except Exception as exc:
            self._mark_failed(job_id, exc)

    def run_daily_backfill(
        self,
        job_id: UUID,
        request: DailyBackfillRequest,
    ) -> None:
        try:
            source_config = self._sources()
            router, tdx, tushare, akshare = self._source_clients(source_config)
            primary_source = router.priority[0]
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                repository.mark_job_running(job_id)
                calendar_dates = repository.open_trade_dates(
                    request.start_date,
                    request.end_date,
                )
                pending_dates = [
                    trade_date
                    for trade_date in calendar_dates
                    if request.force or not repository.has_completed_daily_batch(trade_date)
                ]
                selected_dates = pending_dates[: request.max_trade_days]
                skipped_count = len(calendar_dates) - len(pending_dates)
                summaries: list[dict[str, Any]] = []

                for trade_date in selected_dates:
                    stock_codes = repository.security_codes_for_range(
                        trade_date,
                        trade_date,
                    )
                    summary = self._ingest(
                        repository,
                        job_id=job_id,
                        source=primary_source,
                        dataset="daily_bar",
                        mode="historical_backfill",
                        requested_start=trade_date,
                        requested_end=trade_date,
                        fetcher=partial(
                            self._route_daily_bar,
                            router,
                            tdx,
                            tushare,
                            akshare,
                            stock_codes,
                            trade_date,
                        ),
                        normalizer=normalize_daily_bar,
                        upserter=repository.upsert_daily_bars,
                        key_fields=("ts_code", "trade_date"),
                        metadata={
                            "trade_date": trade_date.isoformat(),
                            "volume_unit": "share",
                            "amount_unit": "CNY",
                            "source_volume_unit": "hand",
                            "source_amount_unit": "thousand_CNY",
                            "backfill": True,
                        },
                        validate_security_reference=True,
                    )
                    summaries.append(summary)
                    repository.update_checkpoint(
                        dataset="daily_bar",
                        scope="SSE_SZSE_BSE",
                        status=str(summary["status"]),
                        job_id=job_id,
                        attempt_date=trade_date,
                        batch_id=UUID(str(summary["batch_id"])),
                        metadata={
                            "requested_start": request.start_date.isoformat(),
                            "requested_end": request.end_date.isoformat(),
                        },
                    )
                    repository.update_job_progress(
                        job_id,
                        {
                            "processed_trade_days": len(summaries),
                            "selected_trade_days": len(selected_dates),
                            "skipped_trade_days": skipped_count,
                            "remaining_trade_days": max(
                                0,
                                len(pending_dates) - len(selected_dates),
                            ),
                            "latest_trade_date": trade_date.isoformat(),
                            "datasets": summaries,
                        },
                    )

                failed = sum(summary["status"] == "failed" for summary in summaries)
                partial_count = sum(summary["status"] == "partial" for summary in summaries)
                if summaries and failed == len(summaries):
                    final_status = "failed"
                elif failed or partial_count:
                    final_status = "partial"
                else:
                    final_status = "succeeded"
                repository.complete_job(
                    job_id,
                    final_status,
                    {
                        "processed_trade_days": len(summaries),
                        "selected_trade_days": len(selected_dates),
                        "skipped_trade_days": skipped_count,
                        "remaining_trade_days": max(
                            0,
                            len(pending_dates) - len(selected_dates),
                        ),
                        "datasets": summaries,
                    },
                    error_message=FoundationSyncService._first_failure_message(summaries),
                )
        except Exception as exc:
            self._mark_failed(job_id, exc)

    def run_reference_backfill(
        self,
        job_id: UUID,
        request: ReferenceBackfillRequest,
    ) -> None:
        try:
            source_config = self._sources()
            router, _, tushare, _ = self._source_clients(source_config)
            primary_source = router.priority[0]
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                repository.mark_job_running(job_id)
                calendar_dates = repository.open_trade_dates(
                    request.start_date,
                    request.end_date,
                )
                pending_dates = [
                    trade_date
                    for trade_date in calendar_dates
                    if request.force
                    or any(
                        not repository.has_completed_batch(
                            dataset,
                            trade_date,
                            trade_date,
                        )
                        for dataset in request.datasets
                        if not (dataset == "st_status" and trade_date < date(2016, 1, 1))
                    )
                ]
                selected_dates = pending_dates[: request.max_trade_days]
                summaries: list[dict[str, Any]] = []
                processed_dates = 0
                consecutive_failed_dates = 0

                for index, trade_date in enumerate(selected_dates, start=1):
                    date_summaries: list[dict[str, Any]] = []
                    if "adjustment_factor" in request.datasets and (
                        request.force
                        or not repository.has_completed_batch(
                            "adjustment_factor",
                            trade_date,
                            trade_date,
                        )
                    ):
                        date_summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset="adjustment_factor",
                                mode="historical_backfill",
                                requested_start=trade_date,
                                requested_end=trade_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    "adjustment_factor",
                                    partial(
                                        tushare.fetch_adjustment_factors,
                                        trade_date,
                                    ),
                                    normalize_adjustment_factor,
                                ),
                                normalizer=normalize_adjustment_factor,
                                upserter=repository.upsert_adjustment_factors,
                                key_fields=("ts_code", "trade_date"),
                                metadata={
                                    "trade_date": trade_date.isoformat(),
                                    "backfill": True,
                                    "point_in_time": True,
                                },
                                validate_security_reference=True,
                            )
                        )
                    if "daily_basic" in request.datasets and (
                        request.force
                        or not repository.has_completed_batch(
                            "daily_basic",
                            trade_date,
                            trade_date,
                        )
                    ):
                        date_summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset="daily_basic",
                                mode="historical_backfill",
                                requested_start=trade_date,
                                requested_end=trade_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    "daily_basic",
                                    partial(
                                        tushare.fetch_daily_basic_metrics,
                                        trade_date,
                                    ),
                                    normalize_daily_basic_metric,
                                ),
                                normalizer=normalize_daily_basic_metric,
                                upserter=repository.upsert_daily_basic_metrics,
                                key_fields=("ts_code", "trade_date"),
                                metadata={
                                    "trade_date": trade_date.isoformat(),
                                    "backfill": True,
                                    "share_unit": "share",
                                    "market_value_unit": "CNY",
                                    "source_share_unit": "ten_thousand_share",
                                    "source_market_value_unit": "ten_thousand_CNY",
                                },
                                validate_security_reference=True,
                            )
                        )
                    if "trading_halt" in request.datasets and (
                        request.force
                        or not repository.has_completed_batch(
                            "trading_halt",
                            trade_date,
                            trade_date,
                        )
                    ):
                        date_summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset="trading_halt",
                                mode="historical_backfill",
                                requested_start=trade_date,
                                requested_end=trade_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    "trading_halt",
                                    partial(tushare.fetch_trading_halts, trade_date),
                                    normalize_trading_halt,
                                    allow_empty=True,
                                ),
                                normalizer=normalize_trading_halt,
                                upserter=repository.upsert_trading_halts,
                                key_fields=(
                                    "ts_code",
                                    "trade_date",
                                    "suspend_type",
                                    "suspend_timing",
                                ),
                                metadata={
                                    "trade_date": trade_date.isoformat(),
                                    "backfill": True,
                                    "point_in_time": True,
                                },
                                validate_security_reference=True,
                                allow_empty=True,
                            )
                        )
                    if "price_limit" in request.datasets and (
                        request.force
                        or not repository.has_completed_batch(
                            "price_limit",
                            trade_date,
                            trade_date,
                        )
                    ):
                        date_summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset="price_limit",
                                mode="historical_backfill",
                                requested_start=trade_date,
                                requested_end=trade_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    "price_limit",
                                    partial(tushare.fetch_price_limits, trade_date),
                                    normalize_price_limit,
                                ),
                                normalizer=normalize_price_limit,
                                upserter=repository.upsert_price_limits,
                                key_fields=("ts_code", "trade_date"),
                                metadata={
                                    "trade_date": trade_date.isoformat(),
                                    "backfill": True,
                                    "point_in_time": True,
                                    "scope": "security_master_equities",
                                },
                                validate_security_reference=True,
                                skip_unreferenced=True,
                            )
                        )
                    if (
                        "st_status" in request.datasets
                        and trade_date >= date(2016, 1, 1)
                        and (
                            request.force
                            or not repository.has_completed_batch(
                                "st_status",
                                trade_date,
                                trade_date,
                            )
                        )
                    ):
                        date_summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset="st_status",
                                mode="historical_backfill",
                                requested_start=trade_date,
                                requested_end=trade_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    "st_status",
                                    partial(tushare.fetch_st_statuses, trade_date),
                                    normalize_st_status,
                                    allow_empty=True,
                                ),
                                normalizer=normalize_st_status,
                                upserter=repository.upsert_st_statuses,
                                key_fields=("ts_code", "trade_date"),
                                metadata={
                                    "trade_date": trade_date.isoformat(),
                                    "backfill": True,
                                    "point_in_time": True,
                                    "source_coverage_start": "2016-01-01",
                                    "source_api": "stock_st_or_namechange_fallback",
                                    "fallback_rule": (
                                        "active_name_contains_ST_and_"
                                        "announcement_not_after_trade_date"
                                    ),
                                },
                                validate_security_reference=True,
                                allow_empty=True,
                            )
                        )
                    summaries.extend(date_summaries)
                    processed_dates = index
                    if date_summaries and all(
                        summary["status"] == "failed" for summary in date_summaries
                    ):
                        consecutive_failed_dates += 1
                    else:
                        consecutive_failed_dates = 0
                    for summary in date_summaries:
                        repository.update_checkpoint(
                            dataset=str(summary["dataset"]),
                            scope="SSE_SZSE_BSE",
                            status=str(summary["status"]),
                            job_id=job_id,
                            attempt_date=trade_date,
                            batch_id=UUID(str(summary["batch_id"])),
                            metadata={
                                "requested_start": request.start_date.isoformat(),
                                "requested_end": request.end_date.isoformat(),
                            },
                        )
                    repository.update_job_progress(
                        job_id,
                        {
                            "processed_trade_days": index,
                            "selected_trade_days": len(selected_dates),
                            "remaining_trade_days": max(
                                0,
                                len(pending_dates) - len(selected_dates),
                            ),
                            "latest_trade_date": trade_date.isoformat(),
                            "datasets": summaries,
                        },
                    )
                    if consecutive_failed_dates >= 3:
                        break

                if "cross_asset_phase2" in request.datasets:
                    repository.record_cross_asset_reference_observation(
                        observed_on=request.end_date,
                        job_id=job_id,
                        summaries=summaries,
                    )

                self._complete_segmented_job(
                    repository,
                    job_id,
                    summaries,
                    {
                        "processed_trade_days": processed_dates,
                        "selected_trade_days": len(selected_dates),
                        "skipped_trade_days": len(calendar_dates) - len(pending_dates),
                        "remaining_trade_days": max(
                            0,
                            len(pending_dates) - processed_dates,
                        ),
                        "circuit_breaker_triggered": (consecutive_failed_dates >= 3),
                        "datasets": summaries,
                    },
                )
        except Exception as exc:
            self._mark_failed(job_id, exc)

    def run_dividend_backfill(
        self,
        job_id: UUID,
        request: DividendBackfillRequest,
    ) -> None:
        try:
            source_config = self._sources()
            router, _, tushare, _ = self._source_clients(
                source_config,
                tushare_interval=0.22,
            )
            primary_source = router.priority[0]
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                repository.mark_job_running(job_id)
                security_codes = repository.security_codes_for_range(
                    request.start_date,
                    request.end_date,
                )
                pending_codes = [
                    ts_code
                    for ts_code in security_codes
                    if request.force
                    or not repository.has_completed_batch(
                        "dividend_event",
                        request.start_date,
                        request.end_date,
                        metadata_ts_code=ts_code,
                    )
                ]
                selected_codes = pending_codes[: request.max_securities]
                summaries: list[dict[str, Any]] = []
                consecutive_failures = 0

                for index, ts_code in enumerate(selected_codes, start=1):
                    summary = self._ingest(
                        repository,
                        job_id=job_id,
                        source=primary_source,
                        dataset="dividend_event",
                        mode="historical_backfill",
                        requested_start=request.start_date,
                        requested_end=request.end_date,
                        fetcher=partial(
                            self._route_tushare_dataset,
                            router,
                            "dividend_event",
                            partial(
                                tushare.fetch_dividends,
                                ts_code,
                                request.start_date,
                                request.end_date,
                            ),
                            normalize_dividend_event,
                            allow_empty=True,
                        ),
                        normalizer=normalize_dividend_event,
                        upserter=repository.upsert_dividend_events,
                        key_fields=(
                            "ts_code",
                            "end_date",
                            "ann_date",
                            "div_proc",
                            "imp_ann_date",
                        ),
                        metadata={
                            "ts_code": ts_code,
                            "backfill": True,
                            "point_in_time": True,
                        },
                        validate_security_reference=True,
                        allow_empty=True,
                    )
                    summaries.append(summary)
                    if summary["status"] == "failed":
                        consecutive_failures += 1
                    else:
                        consecutive_failures = 0
                    repository.update_checkpoint(
                        dataset="dividend_event",
                        scope=ts_code,
                        status=str(summary["status"]),
                        job_id=job_id,
                        attempt_date=request.end_date,
                        batch_id=UUID(str(summary["batch_id"])),
                        metadata={
                            "requested_start": request.start_date.isoformat(),
                            "requested_end": request.end_date.isoformat(),
                        },
                    )
                    repository.update_job_progress(
                        job_id,
                        {
                            "processed_securities": index,
                            "selected_securities": len(selected_codes),
                            "remaining_securities": max(
                                0,
                                len(pending_codes) - len(selected_codes),
                            ),
                            "latest_ts_code": ts_code,
                            "datasets": summaries,
                        },
                    )
                    if consecutive_failures >= 5:
                        break

                processed_count = len(summaries)
                self._complete_segmented_job(
                    repository,
                    job_id,
                    summaries,
                    {
                        "processed_securities": processed_count,
                        "selected_securities": len(selected_codes),
                        "skipped_securities": len(security_codes) - len(pending_codes),
                        "remaining_securities": max(
                            0,
                            len(pending_codes) - processed_count,
                        ),
                        "datasets": summaries,
                    },
                )
        except Exception as exc:
            self._mark_failed(job_id, exc)

    def run_market_evidence_sync(
        self,
        job_id: UUID,
        request: MarketEvidenceSyncRequest,
    ) -> None:
        """Synchronize bounded, provider-defined market evidence datasets.

        This task deliberately remains segmented and fails closed. Money flow and
        dragon-tiger data are post-close evidence; margin data is next-morning
        evidence. Their presence must never be interpreted as intraday availability.
        """
        try:
            source_config = self._sources()
            router, _, tushare, _ = self._source_clients(
                source_config,
                tushare_interval=0.22,
            )
            primary_source = router.priority[0]
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                repository = DataRepository(connection)
                repository.mark_job_running(job_id)
                summaries: list[dict[str, Any]] = []

                if "cross_asset_phase2" in request.datasets:
                    observed_on = request.end_date
                    phase2_specs = (
                        (
                            "futures_contract_profile",
                            tushare.fetch_futures_contracts,
                            partial(
                                normalize_futures_contract_profile,
                                observed_on=observed_on,
                            ),
                            repository.upsert_futures_contract_profiles,
                            "fut_basic",
                            {
                                "futures_type": "ordinary_contracts_only",
                                "exchanges": [
                                    "CFFEX", "DCE", "CZCE", "SHFE", "INE", "GFEX"
                                ],
                                "continuous_mapping": "locked",
                            },
                        ),
                        (
                            "hk_security_profile",
                            tushare.fetch_hk_securities,
                            partial(
                                normalize_hk_security_profile,
                                observed_on=observed_on,
                            ),
                            repository.upsert_hk_security_profiles,
                            "hk_basic",
                            {
                                "list_status": "L",
                                "price_capability": "locked",
                            },
                        ),
                        (
                            "fx_instrument_profile",
                            tushare.fetch_fx_instruments,
                            partial(
                                normalize_fx_instrument_profile,
                                observed_on=observed_on,
                            ),
                            repository.upsert_fx_instrument_profiles,
                            "fx_obasic",
                            {
                                "vendor_scope": "FXCM",
                                "conversion_rate_capability": "locked",
                            },
                        ),
                    )
                    for (
                        phase2_dataset,
                        phase2_fetcher,
                        phase2_normalizer,
                        phase2_upserter,
                        phase2_source_api,
                        phase2_metadata,
                    ) in phase2_specs:
                        if not request.force and repository.has_completed_batch(
                            phase2_dataset, observed_on, observed_on
                        ):
                            continue
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset=phase2_dataset,
                                mode="observation_snapshot",
                                requested_start=observed_on,
                                requested_end=observed_on,
                                fetcher=phase2_fetcher,
                                normalizer=phase2_normalizer,
                                upserter=phase2_upserter,
                                key_fields=("ts_code",),
                                metadata={
                                    "source_api": phase2_source_api,
                                    "observed_on": observed_on.isoformat(),
                                    "point_in_time": False,
                                    "availability_scope": "observation_snapshot",
                                    "universe_isolation": "not_a_share_security_master",
                                    "trading_capability": "locked",
                                    **phase2_metadata,
                                },
                                allow_empty=False,
                            )
                        )

                if "cross_asset_phase1" in request.datasets:
                    observed_on = request.end_date
                    broker_months = _month_keys(request.start_date, request.end_date)
                    schedule_months = _month_keys(
                        request.start_date,
                        request.end_date,
                        future_months=2,
                    )

                    if request.force or not repository.has_completed_batch(
                        "fund_profile", observed_on, observed_on
                    ):
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="fund_profile",
                                mode="observation_snapshot",
                                requested_start=observed_on,
                                requested_end=observed_on,
                                fetcher=tushare.fetch_exchange_funds,
                                normalizer=partial(
                                    normalize_fund_profile,
                                    observed_on=observed_on,
                                ),
                                upserter=repository.upsert_fund_profiles,
                                key_fields=("ts_code",),
                                metadata={
                                    "source_api": "fund_basic",
                                    "market": "E",
                                    "observed_on": observed_on.isoformat(),
                                    "point_in_time": False,
                                    "availability_scope": "observation_snapshot",
                                    "universe_isolation": "not_a_share_security_master",
                                },
                                allow_empty=False,
                            )
                        )

                    if request.force or not repository.has_completed_batch(
                        "macro_cn_gdp", observed_on, observed_on
                    ):
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="macro_cn_gdp",
                                mode="observation_snapshot",
                                requested_start=observed_on,
                                requested_end=observed_on,
                                fetcher=tushare.fetch_cn_gdp,
                                normalizer=partial(
                                    normalize_cn_gdp,
                                    observed_on=observed_on,
                                ),
                                upserter=repository.upsert_macro_observations,
                                key_fields=(
                                    "series_code",
                                    "observation_period",
                                    "observed_on",
                                ),
                                metadata={
                                    "source_api": "cn_gdp",
                                    "observed_on": observed_on.isoformat(),
                                    "point_in_time": True,
                                    "availability_scope": "observation_snapshot",
                                    "historical_backtest": "locked_without_release_time",
                                },
                                allow_empty=False,
                            )
                        )

                    if request.force or not repository.has_completed_batch(
                        "macro_shibor", request.start_date, request.end_date
                    ):
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="macro_shibor",
                                mode="historical_backfill",
                                requested_start=request.start_date,
                                requested_end=request.end_date,
                                fetcher=partial(
                                    tushare.fetch_shibor,
                                    request.start_date,
                                    request.end_date,
                                ),
                                normalizer=normalize_shibor,
                                upserter=repository.upsert_macro_observations,
                                key_fields=(
                                    "series_code",
                                    "observation_period",
                                    "observed_on",
                                ),
                                metadata={
                                    "source_api": "shibor",
                                    "point_in_time": True,
                                    "availability_scope": "official_observation_date",
                                },
                                allow_empty=True,
                            )
                        )

                    if request.force or not repository.has_completed_batch(
                        "macro_release_schedule", request.start_date, request.end_date
                    ):
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="macro_release_schedule",
                                mode="observation_snapshot",
                                requested_start=request.start_date,
                                requested_end=request.end_date,
                                fetcher=lambda: [
                                    row
                                    for month in schedule_months
                                    for row in tushare.fetch_cn_schedule(month)
                                ],
                                normalizer=partial(
                                    normalize_macro_schedule,
                                    observed_on=observed_on,
                                ),
                                upserter=repository.upsert_macro_release_schedules,
                                key_fields=(
                                    "publish_date",
                                    "title",
                                    "issuing_org",
                                    "observed_on",
                                ),
                                metadata={
                                    "source_api": "cn_schedule",
                                    "observed_on": observed_on.isoformat(),
                                    "schedule_through": schedule_months[-1],
                                    "point_in_time": True,
                                    "availability_scope": "observation_snapshot",
                                },
                                allow_empty=True,
                            )
                        )

                    if request.force or not repository.has_completed_batch(
                        "broker_monthly_recommendation",
                        request.start_date,
                        request.end_date,
                    ):
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="broker_monthly_recommendation",
                                mode="observation_snapshot",
                                requested_start=request.start_date,
                                requested_end=request.end_date,
                                fetcher=lambda: [
                                    row
                                    for month in broker_months
                                    for row in tushare.fetch_broker_recommendations(month)
                                ],
                                normalizer=partial(
                                    normalize_broker_recommendation,
                                    observed_on=observed_on,
                                ),
                                upserter=repository.upsert_broker_recommendations,
                                key_fields=(
                                    "recommendation_month",
                                    "broker",
                                    "ts_code",
                                ),
                                metadata={
                                    "source_api": "broker_recommend",
                                    "observed_on": observed_on.isoformat(),
                                    "point_in_time": True,
                                    "availability_scope": "first_observed_snapshot",
                                    "signal_semantics": "research_evidence_only",
                                },
                                validate_security_reference=True,
                                skip_unreferenced=True,
                                allow_empty=True,
                            )
                        )

                if "index_weight" in request.datasets:
                    for index_code in request.index_codes:
                        if not request.force and repository.has_completed_batch(
                            "index_constituent_weight",
                            request.start_date,
                            request.end_date,
                            metadata_ts_code=index_code,
                        ):
                            continue
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset="index_constituent_weight",
                                mode="historical_backfill",
                                requested_start=request.start_date,
                                requested_end=request.end_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    "index_constituent_weight",
                                    partial(
                                        tushare.fetch_index_weights,
                                        index_code,
                                        request.start_date - timedelta(days=62),
                                        request.end_date,
                                    ),
                                    normalize_index_weight,
                                    allow_empty=True,
                                ),
                                normalizer=normalize_index_weight,
                                upserter=repository.upsert_index_weights,
                                key_fields=("index_code", "con_code", "trade_date"),
                                metadata={
                                    "ts_code": index_code,
                                    "index_code": index_code,
                                    "point_in_time": True,
                                    "source_api": "index_weight",
                                },
                                validate_security_reference=True,
                                skip_unreferenced=True,
                                allow_empty=True,
                            )
                        )

                if "concept_membership" in request.datasets:
                    concept_rows = tushare.fetch_ths_concepts()
                    if request.force or not repository.has_completed_batch(
                        "market_concept_master",
                        request.end_date,
                        request.end_date,
                    ):
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="market_concept_master",
                                mode="snapshot",
                                requested_start=request.end_date,
                                requested_end=request.end_date,
                                fetcher=partial(list, concept_rows),
                                normalizer=normalize_concept_master,
                                upserter=repository.upsert_concept_master,
                                key_fields=("ts_code",),
                                metadata={
                                    "observed_on": request.end_date.isoformat(),
                                    "source_api": "ths_index",
                                    "point_in_time": False,
                                },
                                allow_empty=False,
                            )
                        )
                    for concept_row in concept_rows:
                        concept_code = str(concept_row.get("ts_code") or "").strip()
                        if not concept_code:
                            continue
                        if not request.force and repository.has_completed_batch(
                            "market_concept_membership",
                            request.end_date,
                            request.end_date,
                            metadata_ts_code=concept_code,
                        ):
                            continue
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="market_concept_membership",
                                mode="snapshot",
                                requested_start=request.end_date,
                                requested_end=request.end_date,
                                fetcher=partial(
                                    tushare.fetch_ths_concept_members,
                                    concept_code,
                                ),
                                normalizer=normalize_concept_membership,
                                upserter=repository.upsert_concept_memberships,
                                key_fields=("concept_code", "con_code"),
                                metadata={
                                    "ts_code": concept_code,
                                    "concept_code": concept_code,
                                    "observed_on": request.end_date.isoformat(),
                                    "source_api": "ths_member",
                                    "point_in_time": True,
                                },
                                validate_security_reference=True,
                                skip_unreferenced=True,
                                allow_empty=True,
                            )
                        )

                if "pledge_snapshot" in request.datasets:
                    security_rows = connection.execute(
                        """
                        select ts_code
                        from security_master
                        where list_status='L'
                        order by ts_code
                        limit %s
                        """,
                        (request.max_securities,),
                    ).fetchall()
                    pledge_normalizer = partial(
                        normalize_pledge_snapshot,
                        observed_on=request.end_date,
                    )
                    for security_row in security_rows:
                        ts_code = str(security_row["ts_code"])
                        if not request.force and repository.has_completed_batch(
                            "security_pledge_snapshot",
                            request.end_date,
                            request.end_date,
                            metadata_ts_code=ts_code,
                        ):
                            continue
                        summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source="tushare",
                                dataset="security_pledge_snapshot",
                                mode="observation_snapshot",
                                requested_start=request.end_date,
                                requested_end=request.end_date,
                                fetcher=partial(tushare.fetch_pledge_statistics, ts_code),
                                normalizer=pledge_normalizer,
                                upserter=repository.upsert_pledge_snapshots,
                                key_fields=("ts_code", "end_date", "observed_on"),
                                metadata={
                                    "ts_code": ts_code,
                                    "observed_on": request.end_date.isoformat(),
                                    "source_api": "pledge_stat",
                                    "point_in_time": False,
                                    "availability_scope": "observation_snapshot",
                                },
                                validate_security_reference=True,
                                skip_unreferenced=True,
                                allow_empty=True,
                            )
                        )

                if "shareholder_structure" in request.datasets:
                    announcement_days = [
                        request.start_date + timedelta(days=offset)
                        for offset in range(
                            (request.end_date - request.start_date).days + 1
                        )
                    ]
                    consecutive_shareholder_failures = 0
                    for announcement_date in announcement_days:
                        shareholder_specs: list[
                            tuple[
                                str,
                                Callable[[], list[RawRow]],
                                Normalizer,
                                Upserter,
                                tuple[str, ...],
                            ]
                        ] = [
                            (
                                "security_shareholder_number",
                                partial(
                                    tushare.fetch_shareholder_numbers,
                                    announcement_date,
                                ),
                                normalize_shareholder_number,
                                repository.upsert_shareholder_numbers,
                                ("ts_code", "ann_date", "end_date"),
                            ),
                            (
                                "security_top_holder_total",
                                partial(
                                    tushare.fetch_top_holders,
                                    announcement_date,
                                    floating=False,
                                ),
                                partial(normalize_top_holder, holder_scope="total"),
                                repository.upsert_top_holders,
                                (
                                    "ts_code",
                                    "ann_date",
                                    "end_date",
                                    "holder_name",
                                ),
                            ),
                            (
                                "security_top_holder_float",
                                partial(
                                    tushare.fetch_top_holders,
                                    announcement_date,
                                    floating=True,
                                ),
                                partial(normalize_top_holder, holder_scope="float"),
                                repository.upsert_top_holders,
                                (
                                    "ts_code",
                                    "ann_date",
                                    "end_date",
                                    "holder_name",
                                ),
                            ),
                        ]
                        day_summaries: list[dict[str, Any]] = []
                        for (
                            dataset,
                            fetcher,
                            normalizer,
                            upserter,
                            keys,
                        ) in shareholder_specs:
                            if not request.force and repository.has_completed_batch(
                                dataset,
                                announcement_date,
                                announcement_date,
                            ):
                                continue
                            day_summaries.append(
                                self._ingest(
                                    repository,
                                    job_id=job_id,
                                    source="tushare",
                                    dataset=dataset,
                                    mode="announcement_incremental",
                                    requested_start=announcement_date,
                                    requested_end=announcement_date,
                                    fetcher=fetcher,
                                    normalizer=normalizer,
                                    upserter=upserter,
                                    key_fields=keys,
                                    metadata={
                                        "announcement_date": (
                                            announcement_date.isoformat()
                                        ),
                                        "point_in_time": True,
                                        "availability_scope": "announcement_date",
                                    },
                                    validate_security_reference=True,
                                    skip_unreferenced=True,
                                    allow_empty=True,
                                )
                            )
                        summaries.extend(day_summaries)
                        if day_summaries and all(
                            item["status"] == "failed" for item in day_summaries
                        ):
                            consecutive_shareholder_failures += 1
                        else:
                            consecutive_shareholder_failures = 0
                        if consecutive_shareholder_failures >= 3:
                            break

                daily_datasets = {
                    "moneyflow",
                    "industry_moneyflow",
                    "concept_moneyflow",
                    "margin_detail",
                    "disclosure_schedule",
                    "share_float",
                    "dragon_tiger",
                    "corporate_events",
                }
                open_dates = (
                    repository.open_trade_dates(request.start_date, request.end_date)
                    if daily_datasets.intersection(request.datasets)
                    else []
                )
                selected_dates = open_dates[-request.max_trade_days :]
                consecutive_failed_dates = 0
                for index, trade_date in enumerate(selected_dates, start=1):
                    date_summaries: list[dict[str, Any]] = []
                    specifications: list[
                        tuple[
                            str,
                            Callable[[], list[RawRow]],
                            Normalizer,
                            Upserter,
                            tuple[str, ...],
                            bool,
                        ]
                    ] = []
                    if "moneyflow" in request.datasets:
                        specifications.append(
                            (
                                "security_moneyflow_daily",
                                partial(tushare.fetch_moneyflow, trade_date),
                                normalize_security_moneyflow,
                                repository.upsert_security_moneyflows,
                                ("ts_code", "trade_date"),
                                False,
                            )
                        )
                    if "industry_moneyflow" in request.datasets:
                        industry_moneyflow_allow_empty = request.trigger != "automatic"
                        specifications.append(
                            (
                                "market_industry_moneyflow_daily",
                                partial(tushare.fetch_industry_moneyflow, trade_date),
                                normalize_industry_moneyflow,
                                repository.upsert_industry_moneyflows,
                                ("trade_date", "ts_code"),
                                industry_moneyflow_allow_empty,
                            )
                        )
                    if "concept_moneyflow" in request.datasets:
                        concept_moneyflow_allow_empty = request.trigger != "automatic"
                        specifications.append(
                            (
                                "market_concept_moneyflow_daily",
                                partial(tushare.fetch_concept_moneyflow, trade_date),
                                normalize_concept_moneyflow,
                                repository.upsert_concept_moneyflows,
                                ("trade_date", "ts_code"),
                                concept_moneyflow_allow_empty,
                            )
                        )
                    if "margin_detail" in request.datasets:
                        specifications.append(
                            (
                                "security_margin_daily",
                                partial(tushare.fetch_margin_detail, trade_date),
                                normalize_security_margin,
                                repository.upsert_security_margins,
                                ("ts_code", "trade_date"),
                                True,
                            )
                        )
                    if "disclosure_schedule" in request.datasets:
                        specifications.append(
                            (
                                "security_disclosure_schedule",
                                partial(tushare.fetch_disclosure_schedule, trade_date),
                                normalize_disclosure_schedule,
                                repository.upsert_disclosure_schedules,
                                ("ts_code", "ann_date", "end_date"),
                                True,
                            )
                        )
                    if "share_float" in request.datasets:
                        specifications.append(
                            (
                                "security_share_float_event",
                                partial(tushare.fetch_share_float, trade_date),
                                normalize_share_float_event,
                                repository.upsert_share_float_events,
                                ("ts_code", "ann_date", "float_date", "holder_name"),
                                True,
                            )
                        )
                    if "dragon_tiger" in request.datasets:
                        dragon_tiger_allow_empty = request.trigger != "automatic"
                        specifications.extend(
                            [
                                (
                                    "security_dragon_tiger_daily",
                                    partial(tushare.fetch_dragon_tiger_daily, trade_date),
                                    normalize_dragon_tiger_daily,
                                    repository.upsert_dragon_tiger_daily,
                                    ("ts_code", "trade_date", "reason"),
                                    dragon_tiger_allow_empty,
                                ),
                                (
                                    "security_dragon_tiger_seat",
                                    partial(tushare.fetch_dragon_tiger_seats, trade_date),
                                    normalize_dragon_tiger_seat,
                                    repository.upsert_dragon_tiger_seats,
                                    ("ts_code", "trade_date", "exalter", "side"),
                                    dragon_tiger_allow_empty,
                                ),
                            ]
                        )
                    if "corporate_events" in request.datasets:
                        specifications.extend(
                            [
                                (
                                    "security_repurchase_event",
                                    partial(tushare.fetch_repurchase_events, trade_date),
                                    normalize_repurchase_event,
                                    repository.upsert_repurchase_events,
                                    ("ts_code", "ann_date", "proc", "end_date"),
                                    True,
                                ),
                                (
                                    "security_holder_trade_event",
                                    partial(tushare.fetch_holder_trades, trade_date),
                                    normalize_holder_trade_event,
                                    (repository.upsert_holder_trade_events),
                                    ("ts_code", "ann_date", "holder_name", "in_de"),
                                    True,
                                ),
                            ]
                        )

                    for dataset, fetcher, normalizer, upserter, keys, allow_empty in specifications:
                        if not request.force and repository.has_completed_batch(
                            dataset, trade_date, trade_date
                        ):
                            continue
                        date_summaries.append(
                            self._ingest(
                                repository,
                                job_id=job_id,
                                source=primary_source,
                                dataset=dataset,
                                mode="historical_backfill",
                                requested_start=trade_date,
                                requested_end=trade_date,
                                fetcher=partial(
                                    self._route_tushare_dataset,
                                    router,
                                    dataset,
                                    fetcher,
                                    normalizer,
                                    allow_empty=allow_empty,
                                ),
                                normalizer=normalizer,
                                upserter=upserter,
                                key_fields=keys,
                                metadata={
                                    "trade_date": trade_date.isoformat(),
                                    "point_in_time": True,
                                    "availability_scope": (
                                        "next_morning"
                                        if dataset == "security_margin_daily"
                                        else "announcement_date"
                                        if dataset in {
                                            "security_repurchase_event",
                                            "security_holder_trade_event",
                                        }
                                        else "post_close"
                                    ),
                                },
                                validate_security_reference=dataset not in {
                                    "market_industry_moneyflow_daily",
                                    "market_concept_moneyflow_daily",
                                },
                                skip_unreferenced=True,
                                allow_empty=allow_empty,
                            )
                        )
                    summaries.extend(date_summaries)
                    if date_summaries and all(
                        item["status"] == "failed" for item in date_summaries
                    ):
                        consecutive_failed_dates += 1
                    else:
                        consecutive_failed_dates = 0
                    repository.update_job_progress(
                        job_id,
                        {
                            "processed_trade_days": index,
                            "selected_trade_days": len(selected_dates),
                            "latest_trade_date": trade_date.isoformat(),
                            "datasets": summaries,
                        },
                    )
                    if consecutive_failed_dates >= 3:
                        break

                self._complete_segmented_job(
                    repository,
                    job_id,
                    summaries,
                    {
                        "processed_trade_days": min(
                            len(selected_dates), index if selected_dates else 0
                        ),
                        "selected_trade_days": len(selected_dates),
                        "circuit_breaker_triggered": consecutive_failed_dates >= 3,
                        "datasets": summaries,
                    },
                )
        except Exception as exc:
            self._mark_failed(job_id, exc)

    @staticmethod
    def _complete_segmented_job(
        repository: DataRepository,
        job_id: UUID,
        summaries: list[dict[str, Any]],
        result: dict[str, Any],
    ) -> None:
        error_message = FoundationSyncService._first_failure_message(summaries)
        if error_message is not None:
            result["error_summary"] = error_message
        failed = sum(summary["status"] == "failed" for summary in summaries)
        partial_count = sum(summary["status"] == "partial" for summary in summaries)
        if summaries and failed == len(summaries):
            final_status = "failed"
        elif failed or partial_count:
            final_status = "partial"
        else:
            final_status = "succeeded"
        repository.complete_job(job_id, final_status, result, error_message=error_message)

    @staticmethod
    def _first_failure_message(summaries: list[dict[str, Any]]) -> str | None:
        first_failed = next(
            (
                item
                for item in summaries
                if item.get("status") == "failed"
                and str(item.get("error_message") or "").strip()
            ),
            None,
        )
        if first_failed is None:
            return None
        message = str(first_failed["error_message"])
        return message[:1200] if message else None

    @staticmethod
    def _safe_exception_summary(exc: Exception) -> str:
        message = " ".join(str(exc).split())
        message = re.sub(
            r"(?i)\b(?:postgres(?:ql)?|https?)://\S+",
            "<redacted-uri>",
            message,
        )
        message = re.sub(
            r"(?i)\b(token|api[_-]?key|password|secret|authorization)"
            r"\s*[:=]\s*[^\s,;]+",
            r"\1=<redacted>",
            message,
        )
        detail = message[:180] if message else "未能解析到错误详情"
        return f"{type(exc).__name__}: {detail}"

    def _mark_failed(self, job_id: UUID, exc: Exception | None = None) -> None:
        error_message = "数据同步失败，请查看作业日志"
        if exc is not None:
            if isinstance(exc, DataSourceFailoverError):
                detail = exc.detail_summary()
                if detail:
                    error_message = f"{error_message}；{detail}"
            else:
                error_message = f"{error_message}；{self._safe_exception_summary(exc)}"
        try:
            with open_database(self.store, self.database_config) as connection:
                DataRepository(connection).complete_job(
                    job_id,
                    "failed",
                    error_message=error_message,
                )
        except Exception:
            return
    def _ingest(
        self,
        repository: DataRepository,
        *,
        job_id: UUID,
        source: str,
        dataset: str,
        mode: str,
        fetcher: Callable[[], list[RawRow] | RoutedRows],
        normalizer: Normalizer,
        upserter: Upserter,
        key_fields: tuple[str, ...],
        requested_start: date | None = None,
        requested_end: date | None = None,
        metadata: dict[str, Any] | None = None,
        validate_security_reference: bool = False,
        skip_unreferenced: bool = False,
        allow_empty: bool = False,
    ) -> dict[str, Any]:
        batch_id = repository.create_batch(
            job_id=job_id,
            source=source,
            dataset=dataset,
            mode=mode,
            requested_start=requested_start,
            requested_end=requested_end,
        )
        raw_rows: list[RawRow] = []
        selected_source = source
        routing_metadata: dict[str, Any] = {}
        accepted: list[dict[str, Any]] = []
        normalized_natural_keys: list[str] = []
        out_of_scope_keys: list[str] = []
        rejected = 0
        quarantined_rejections = 0
        try:
            fetched = fetcher()
            if isinstance(fetched, RoutedRows):
                selected_source = fetched.source
                raw_rows = fetched.rows
                routing_metadata = {
                    "source_priority": [provider for provider in fetched.priority],
                    "source_attempts": [attempt.as_dict() for attempt in fetched.attempts],
                    "selected_source": selected_source,
                    "automatic_switch_used": fetched.switched,
                }
                repository.update_batch_source(batch_id, selected_source)
            else:
                raw_rows = fetched
            if not raw_rows and not allow_empty:
                raise DataSourceError(f"{dataset}返回空数据")
            repository.store_raw_rows(
                batch_id,
                selected_source,
                dataset,
                raw_rows,
                key_fields,
            )
            for raw_row in raw_rows:
                result = normalizer(raw_row)
                natural_key = "|".join(str(raw_row.get(field) or "") for field in key_fields)
                repository.store_quality_issues(
                    batch_id,
                    dataset,
                    natural_key,
                    result.issues,
                )
                if result.row is None:
                    rejected += 1
                    if quality_issues_are_quarantined(
                        dataset,
                        natural_key,
                        result.issues,
                    ):
                        quarantined_rejections += 1
                else:
                    accepted.append(result.row)
                    normalized_natural_keys.append(natural_key)
            if validate_security_reference:
                reference_date = requested_start
                if reference_date is None and accepted:
                    candidate_date = accepted[0].get("trade_date")
                    reference_date = candidate_date if isinstance(candidate_date, date) else None
                aliases = (
                    repository.security_code_aliases(
                        [str(row["ts_code"]) for row in accepted],
                        reference_date,
                    )
                    if reference_date is not None
                    else {}
                )
                recovered_issue_keys: list[str] = []
                for row in accepted:
                    source_ts_code = str(row["ts_code"])
                    canonical_ts_code = aliases.get(source_ts_code)
                    if canonical_ts_code:
                        recovered_issue_keys.append(
                            "|".join(str(row.get(field) or "") for field in key_fields)
                        )
                        row["ts_code"] = canonical_ts_code
                existing_codes = repository.existing_security_codes(
                    [str(row["ts_code"]) for row in accepted]
                )
                referenced: list[dict[str, Any]] = []
                for row in accepted:
                    ts_code = str(row["ts_code"])
                    if ts_code in existing_codes:
                        referenced.append(row)
                        continue
                    natural_key = "|".join(str(row.get(field) or "") for field in key_fields)
                    if skip_unreferenced:
                        out_of_scope_keys.append(natural_key)
                        continue
                    rejected += 1
                    trade_date = row.get("trade_date")
                    natural_key = f"{ts_code}|{trade_date}"
                    repository.store_quality_issues(
                        batch_id,
                        dataset,
                        natural_key,
                        [
                            QualityIssue(
                                "SECURITY_NOT_FOUND",
                                "error",
                                {"ts_code": ts_code},
                            )
                        ],
                    )
                accepted = referenced
            else:
                recovered_issue_keys = []
            if not accepted and not allow_empty:
                raise DataSyncError(f"{dataset}存在通过验证后有效记录为0")
            if accepted:
                upserter(accepted, selected_source, batch_id)
            repository.resolve_quality_issues(
                dataset=dataset,
                rule_code="SECURITY_NOT_FOUND",
                natural_keys=recovered_issue_keys,
            )
            if skip_unreferenced:
                repository.resolve_quality_issues(
                    dataset=dataset,
                    rule_code="SECURITY_NOT_FOUND",
                    natural_keys=out_of_scope_keys,
                )
            if dataset == "price_limit":
                repository.resolve_quality_issues(
                    dataset=dataset,
                    rule_code="INVALID_PRICE_LIMIT",
                    natural_keys=normalized_natural_keys,
                )
            repository.connection.commit()
            status, blocking_rejections = self._batch_completion_status(
                rejected,
                quarantined_rejections,
            )
            completed_metadata = (
                (metadata or {})
                | routing_metadata
                | {
                    "out_of_scope_skipped_count": len(out_of_scope_keys),
                    "quarantined_rejection_count": quarantined_rejections,
                    "blocking_rejection_count": blocking_rejections,
                }
            )
            repository.complete_batch(
                batch_id,
                status=status,
                row_count=len(raw_rows),
                accepted_count=len(accepted),
                rejected_count=rejected,
                metadata=completed_metadata,
            )
            return {
                "batch_id": str(batch_id),
                "dataset": dataset,
                "source": selected_source,
                "automatic_switch_used": routing_metadata.get("automatic_switch_used", False),
                "status": status,
                "row_count": len(raw_rows),
                "accepted_count": len(accepted),
                "rejected_count": rejected,
                "quarantined_rejection_count": quarantined_rejections,
                "blocking_rejection_count": blocking_rejections,
                "out_of_scope_skipped_count": len(out_of_scope_keys),
            }
        except Exception as exc:
            repository.connection.rollback()
            if isinstance(exc, DataSourceFailoverError):
                routing_metadata = {
                    "source_attempts": [attempt.as_dict() for attempt in exc.attempts],
                    "selected_source": None,
                    "automatic_switch_used": True,
                }
            if isinstance(exc, DataSourceFailoverError):
                error_message = f"{dataset}同步失败：{exc.detail_summary()}"
            else:
                error_message = (
                    f"{dataset}同步失败：{type(exc).__name__}："
                    f"{self._safe_exception_summary(exc)}"
                )
            repository.complete_batch(
                batch_id,
                status="failed",
                row_count=len(raw_rows),
                accepted_count=0,
                rejected_count=len(raw_rows),
                metadata=(metadata or {}) | routing_metadata,
                error_message=error_message,
            )
            return {
                "batch_id": str(batch_id),
                "dataset": dataset,
                "source": selected_source,
                "status": "failed",
                "row_count": len(raw_rows),
                "accepted_count": 0,
                "rejected_count": len(raw_rows),
                "error_message": error_message,
            }

    @staticmethod
    def _batch_completion_status(
        rejected_count: int,
        quarantined_rejection_count: int,
    ) -> tuple[str, int]:
        blocking_rejections = max(0, rejected_count - quarantined_rejection_count)
        return ("partial" if blocking_rejections else "succeeded"), blocking_rejections

    @staticmethod
    def _json_safe_date(value: Any) -> Any:
        return value.isoformat() if isinstance(value, date) else value
