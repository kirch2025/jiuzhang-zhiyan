from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

from .broker_execution_service import BrokerExecutionConfig
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .factor_research_service import FactorResearchService
from .factor_service import FactorCalculationService
from .forward_account_service import ForwardAccountService
from .forward_advancement_service import ForwardAdvancementService
from .forward_shadow_service import ForwardShadowService
from .forward_stability_service import (
    ForwardStabilityConfig,
    ForwardStabilityService,
)
from .linear_model_service import (
    FACTOR_SCORE_COLUMNS,
    PREPROCESSING_VERSION,
)
from .linear_model_service import (
    MODEL_VERSION as SCORE_MODEL_VERSION,
)
from .migrations import apply_migrations
from .risk_monitor_service import RiskMonitorConfig, RiskMonitorService
from .tradeability_service import TradeabilityConfig, TradeabilityService

LOCK_NAME = "jiuzhang_research_advancement_v1"
MAX_AUTOMATIC_TRADE_DAYS = 5


class ResearchFreshnessError(RuntimeError):
    """Raised when research freshness cannot be inspected or advanced safely."""


def classify_freshness(
    lag_trade_days: int | None,
    *,
    inputs_ready: bool,
    running: bool,
) -> str:
    if running:
        return "advancing"
    if not inputs_ready or lag_trade_days is None:
        return "blocked"
    if lag_trade_days == 0:
        return "current"
    if lag_trade_days == 1:
        return "lagging"
    return "stale"


class FrozenScoreExtensionService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def extend(self, base_run_id: UUID, start_date: date, end_date: date) -> int:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            connection.execute("set statement_timeout = '300s'")
            connection.execute(
                "select pg_advisory_lock(hashtext('jiuzhang_frozen_score_extension_v1'))"
            )
            try:
                weights = connection.execute(
                    """
                    select factor_code, weight
                    from linear_factor_model_weight
                    where run_id=%s and included=true
                    order by factor_code
                    """,
                    (base_run_id,),
                ).fetchall()
                terms: list[str] = []
                for row in weights:
                    factor_code = str(row["factor_code"])
                    column = FACTOR_SCORE_COLUMNS.get(factor_code)
                    if column is None:
                        raise ResearchFreshnessError(f"冻结模型包含未注册因子：{factor_code}")
                    terms.append(f"({float(row['weight']):.17g} * processed.{column})")
                if not terms:
                    raise ResearchFreshnessError("冻结模型没有可用权重")

                conflicting = connection.execute(
                    """
                    select count(*)::integer as row_count
                    from daily_linear_factor_score
                    where model_version=%s
                      and trade_date between %s and %s
                      and calculation_run_id<>%s
                    """,
                    (
                        SCORE_MODEL_VERSION,
                        start_date,
                        end_date,
                        base_run_id,
                    ),
                ).fetchone()
                if conflicting and int(conflicting["row_count"]) > 0:
                    raise ResearchFreshnessError("目标日期已有其他模型运行的评分，禁止覆盖")

                raw_expression = " + ".join(terms)
                connection.execute(
                    f"""
                    with raw as materialized (
                        select processed.ts_code,
                               processed.trade_date,
                               processed.signal_available_date,
                               ({raw_expression})::double precision as raw_score
                        from daily_factor_processed processed
                        where processed.preprocessing_version=%s
                          and processed.trade_date between %s and %s
                    ), moments as (
                        select trade_date,
                               avg(raw_score) as mean_score,
                               stddev_samp(raw_score) as stddev_score
                        from raw
                        group by trade_date
                    )
                    insert into daily_linear_factor_score(
                        model_version, ts_code, trade_date,
                        signal_available_date, raw_score, model_score,
                        calculation_run_id, preprocessing_version, calculated_at
                    )
                    select %s, raw.ts_code, raw.trade_date,
                           raw.signal_available_date, raw.raw_score,
                           ((raw.raw_score-moments.mean_score)
                             / moments.stddev_score)::double precision,
                           %s, %s, clock_timestamp()
                    from raw
                    join moments using(trade_date)
                    where moments.stddev_score > 0
                    on conflict (model_version, ts_code, trade_date) do nothing
                    """,
                    (
                        PREPROCESSING_VERSION,
                        start_date,
                        end_date,
                        SCORE_MODEL_VERSION,
                        base_run_id,
                        PREPROCESSING_VERSION,
                    ),
                )
                available = connection.execute(
                    """
                    select count(*)::bigint as row_count
                    from daily_linear_factor_score
                    where calculation_run_id=%s
                      and trade_date between %s and %s
                    """,
                    (base_run_id, start_date, end_date),
                ).fetchone()
                connection.commit()
                return int(available["row_count"] or 0) if available else 0
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.execute(
                    "select pg_advisory_unlock(hashtext('jiuzhang_frozen_score_extension_v1'))"
                )


class ResearchFreshnessService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def snapshot(self) -> dict[str, Any]:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = self._snapshot_row(connection)
            if row is None:
                raise ResearchFreshnessError("无法读取研究时效水位")
            result = dict(row)
            target = result["latest_input_date"]
            strategy = result["strategy_date"]
            lag_row = connection.execute(
                """
                select count(*)::integer as lag_days
                from trade_calendar
                where exchange='SSE' and is_open=true
                  and (%s::date is null or cal_date>%s)
                  and (%s::date is null or cal_date<=%s)
                """,
                (strategy, strategy, target, target),
            ).fetchone()
            lag_days = (
                int(lag_row["lag_days"]) if lag_row is not None and target is not None else None
            )
            required_dates = (
                result["price_date"],
                result["metric_date"],
                result["adjustment_date"],
                result["halt_batch_date"],
                result["price_limit_batch_date"],
                result["st_batch_date"],
            )
            inputs_ready = target is not None and all(
                value is not None and value >= target for value in required_dates
            )
            running = result["advancement_status"] == "running"
            result["lag_trade_days"] = lag_days
            result["inputs_ready"] = inputs_ready
            result["strategy_current"] = bool(inputs_ready and lag_days == 0)
            result["freshness_status"] = classify_freshness(
                lag_days,
                inputs_ready=inputs_ready,
                running=running,
            )
            return result

    def prepare_advancement(self) -> UUID:
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise ResearchFreshnessError("已有研究时效推进任务正在运行")
            try:
                connection.execute(
                    """
                    update research_advancement_run
                    set status='failed', stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                snapshot = self._snapshot_row(connection)
                if snapshot is None or snapshot["latest_input_date"] is None:
                    raise ResearchFreshnessError("研究必需输入尚未形成共同交易日")
                if snapshot["base_linear_model_run_id"] is None:
                    raise ResearchFreshnessError("没有可绑定的冻结线性模型")
                fingerprint = snapshot["frozen_weight_fingerprint"]
                if not fingerprint:
                    raise ResearchFreshnessError("冻结模型权重指纹缺失")

                current_dates = [
                    snapshot["factor_date"],
                    snapshot["processed_date"],
                    snapshot["score_date"],
                ]
                current = snapshot["strategy_date"] or min(
                    value for value in current_dates if value is not None
                )
                factor_start_row = connection.execute(
                    """
                    select min(cal_date) as factor_start
                    from trade_calendar
                    where exchange='SSE' and is_open=true and cal_date>%s
                      and cal_date<=%s
                    """,
                    (current, snapshot["latest_input_date"]),
                ).fetchone()
                factor_start = factor_start_row["factor_start"] if factor_start_row else None
                pending_days_row = connection.execute(
                    """
                    select count(*)::integer as pending_days
                    from trade_calendar
                    where exchange='SSE' and is_open=true
                      and (%s::date is null or cal_date>=%s)
                      and cal_date<=%s
                    """,
                    (factor_start, factor_start, snapshot["latest_input_date"]),
                ).fetchone()
                if pending_days_row is None:
                    raise ResearchFreshnessError("无法计算待推进交易日")
                pending_days = int(pending_days_row["pending_days"])
                if pending_days > MAX_AUTOMATIC_TRADE_DAYS:
                    raise ResearchFreshnessError(f"待推进{pending_days}个交易日，超过自动上限")
                connection.execute(
                    """
                    insert into research_advancement_run(
                        id, status, stage, progress_percent,
                        target_trade_date, prior_strategy_date, factor_start,
                        base_linear_model_run_id, frozen_weight_fingerprint,
                        configuration
                    ) values (
                        %s, 'running', 'prepared', 0, %s, %s, %s, %s, %s,
                        jsonb_build_object(
                            'automatic_trade_day_limit', %s,
                            'model_retraining', false,
                            'parameter_change', false,
                            'lightgbm_upgrade', false,
                            'automatic_trading_enabled', false
                        )
                    )
                    """,
                    (
                        run_id,
                        snapshot["latest_input_date"],
                        snapshot["strategy_date"],
                        factor_start,
                        snapshot["base_linear_model_run_id"],
                        fingerprint,
                        MAX_AUTOMATIC_TRADE_DAYS,
                    ),
                )
                connection.commit()
            finally:
                connection.execute("select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,))
        return run_id

    def run_advancement(self, run_id: UUID) -> None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            run = connection.execute(
                "select * from research_advancement_run where id=%s", (run_id,)
            ).fetchone()
        if run is None:
            raise ResearchFreshnessError("研究时效推进任务不存在")

        target = run["target_trade_date"]
        factor_start = run["factor_start"]
        base_run_id = run["base_linear_model_run_id"]
        try:
            factor_count = 0
            processed_count = 0
            score_count = 0
            if factor_start is not None:
                self._progress(run_id, "calculating_base_factors", 10)
                factor_service = FactorCalculationService(
                    store=self.store, database_config=self.database_config
                )
                factor_run_id = factor_service.prepare(factor_start, target)
                factor_service.run(factor_run_id, factor_start, target)
                self._assert_run_succeeded("factor_calculation_run", factor_run_id)
                factor_count = self._run_count("factor_calculation_run", factor_run_id, "row_count")

                self._progress(run_id, "processing_cross_section", 25)
                research_service = FactorResearchService(
                    store=self.store, database_config=self.database_config
                )
                research_run_id = research_service.prepare(factor_start, target)
                research_service.run(research_run_id, factor_start, target)
                self._assert_run_succeeded("factor_research_run", research_run_id)
                processed_count = self._run_count(
                    "factor_research_run", research_run_id, "processed_row_count"
                )

                self._progress(run_id, "extending_frozen_scores", 42)
                score_count = FrozenScoreExtensionService(
                    store=self.store, database_config=self.database_config
                ).extend(base_run_id, factor_start, target)

            self._progress(run_id, "calculating_tradeability", 52)
            trade_start = self._forward_start()
            trade_config = TradeabilityConfig(
                requested_start=trade_start,
                requested_end=target,
            )
            trade_service = TradeabilityService(
                store=self.store, database_config=self.database_config
            )
            trade_run_id = trade_service.prepare(trade_config)
            trade_service.run(trade_run_id, trade_config)
            self._assert_ready_run("tradeability_calculation_run", trade_run_id)
            self._set_id(run_id, "tradeability_run_id", trade_run_id)

            self._progress(run_id, "advancing_forward_gate", 65)
            advancement = ForwardAdvancementService(
                store=self.store, database_config=self.database_config
            )
            advancement_id = advancement.prepare()
            advancement.run(advancement_id)
            self._assert_ready_run("forward_advancement_run", advancement_id)
            self._set_id(run_id, "forward_advancement_run_id", advancement_id)

            self._progress(run_id, "building_shadow_orders", 73)
            shadow = ForwardShadowService(store=self.store, database_config=self.database_config)
            shadow_id = shadow.prepare()
            shadow.run(shadow_id)
            self._assert_ready_run("forward_shadow_run", shadow_id)
            self._set_id(run_id, "forward_shadow_run_id", shadow_id)

            self._progress(run_id, "extending_reference_account", 81)
            account_config = BrokerExecutionConfig()
            account = ForwardAccountService(store=self.store, database_config=self.database_config)
            account_id = account.prepare(account_config)
            account.run(account_id, account_config)
            self._assert_ready_run("broker_execution_run", account_id)
            self._set_id(run_id, "forward_account_run_id", account_id)

            self._progress(run_id, "refreshing_risk_monitor", 89)
            risk_config = RiskMonitorConfig()
            risk = RiskMonitorService(store=self.store, database_config=self.database_config)
            risk_id = risk.prepare(risk_config)
            risk.run(risk_id, risk_config)
            self._assert_ready_run("risk_monitor_run", risk_id)
            self._set_id(run_id, "risk_monitor_run_id", risk_id)

            self._progress(run_id, "refreshing_stability", 96)
            stability_config = ForwardStabilityConfig()
            stability = ForwardStabilityService(
                store=self.store, database_config=self.database_config
            )
            stability_id = stability.prepare(stability_config)
            stability.run(stability_id, stability_config)
            self._set_id(run_id, "stability_run_id", stability_id)

            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update research_advancement_run
                    set status='succeeded', stage='completed', progress_percent=100,
                        factor_row_count=%s, processed_row_count=%s,
                        score_row_count=%s, completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (factor_count, processed_count, score_count, run_id),
                )
                connection.commit()
        except Exception as exc:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update research_advancement_run
                    set status='failed', stage='failed',
                        error_message=%s, completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc), run_id),
                )
                connection.commit()
            raise

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = connection.execute(
                "select * from research_advancement_run where id=%s", (run_id,)
            ).fetchone()
            return dict(row) if row else None

    @staticmethod
    def _snapshot_row(connection: Any) -> Any:
        return connection.execute(
            """
            with base as (
                select executable.base_model_run_id as linear_run_id
                from broker_execution_run broker
                join portfolio_nav_run nav on nav.id=broker.base_nav_run_id
                join executable_portfolio_model_run executable
                  on executable.id=nav.base_executable_run_id
                where broker.status='succeeded'
                  and broker.governance_status='scenario_ready'
                  and broker.readiness_passed=true
                order by broker.completed_at desc
                limit 1
            ), dates as (
                select
                    (select max(trade_date) from daily_bar) as price_date,
                    (select max(trade_date) from daily_basic_metric) as metric_date,
                    (select max(trade_date) from adjustment_factor) as adjustment_date,
                    (
                        select max(requested_end) from data_batch
                        where dataset='trading_halt' and status='succeeded'
                    ) as halt_batch_date,
                    (
                        select max(requested_end) from data_batch
                        where dataset='price_limit' and status='succeeded'
                    ) as price_limit_batch_date,
                    (
                        select max(requested_end) from data_batch
                        where dataset='st_status' and status='succeeded'
                    ) as st_batch_date,
                    (select max(trade_date) from daily_factor_snapshot) as factor_date,
                    (
                        select max(trade_date) from daily_factor_processed
                        where preprocessing_version=%s
                    ) as processed_date,
                    (
                        select max(score.trade_date)
                        from daily_linear_factor_score score, base
                        where score.calculation_run_id=base.linear_run_id
                    ) as score_date,
                    (
                        select max(requested_end)
                        from tradeability_calculation_run
                        where status='succeeded'
                          and governance_status='ready'
                          and readiness_passed=true
                    ) as tradeability_date,
                    (
                        select max(actual_ready_end)
                        from forward_advancement_run
                        where status='succeeded' and readiness_passed=true
                    ) as advancement_date,
                    (
                        select max(evaluation_end) from risk_monitor_run
                        where status='succeeded'
                    ) as risk_date,
                    (
                        select max(forward_end) from forward_stability_run
                        where status='succeeded'
                    ) as strategy_date,
                    (
                        select status from research_advancement_run
                        order by started_at desc limit 1
                    ) as advancement_status,
                    (
                        select stage from research_advancement_run
                        order by started_at desc limit 1
                    ) as advancement_stage,
                    (
                        select progress_percent from research_advancement_run
                        order by started_at desc limit 1
                    ) as advancement_progress_percent,
                    (
                        select completed_at from research_advancement_run
                        order by started_at desc limit 1
                    ) as last_advanced_at
            )
            select dates.*,
                   least(price_date, metric_date, adjustment_date,
                         halt_batch_date, price_limit_batch_date, st_batch_date)
                     as latest_input_date,
                   base.linear_run_id as base_linear_model_run_id,
                   (
                     select md5(string_agg(
                         weight.factor_code || ':' || weight.weight::text,
                         ',' order by weight.factor_code
                     ))
                     from linear_factor_model_weight weight
                     where weight.run_id=base.linear_run_id and weight.included=true
                   ) as frozen_weight_fingerprint
            from dates cross join base
            """,
            (PREPROCESSING_VERSION,),
        ).fetchone()

    def _progress(self, run_id: UUID, stage: str, progress: int) -> None:
        with open_database(self.store, self.database_config) as connection:
            connection.execute(
                """
                update research_advancement_run
                set stage=%s, progress_percent=%s
                where id=%s
                """,
                (stage, progress, run_id),
            )
            connection.commit()

    def _set_id(self, run_id: UUID, column: str, value: UUID) -> None:
        allowed = {
            "tradeability_run_id",
            "forward_advancement_run_id",
            "forward_shadow_run_id",
            "forward_account_run_id",
            "risk_monitor_run_id",
            "stability_run_id",
        }
        if column not in allowed:
            raise ResearchFreshnessError("非法运行血缘字段")
        with open_database(self.store, self.database_config) as connection:
            connection.execute(
                f"update research_advancement_run set {column}=%s where id=%s",
                (value, run_id),
            )
            connection.commit()

    def _run_count(self, table: str, run_id: UUID, column: str) -> int:
        allowed = {
            ("factor_calculation_run", "row_count"),
            ("factor_research_run", "processed_row_count"),
        }
        if (table, column) not in allowed:
            raise ResearchFreshnessError("非法运行统计字段")
        with open_database(self.store, self.database_config) as connection:
            row = connection.execute(
                f"select {column} from {table} where id=%s", (run_id,)
            ).fetchone()
            return int(row[column] or 0) if row else 0

    def _assert_run_succeeded(self, table: str, run_id: UUID) -> None:
        allowed = {"factor_calculation_run", "factor_research_run"}
        if table not in allowed:
            raise ResearchFreshnessError("非法运行状态表")
        with open_database(self.store, self.database_config) as connection:
            row = connection.execute(
                f"select status, error_message from {table} where id=%s",
                (run_id,),
            ).fetchone()
            if row is None or row["status"] != "succeeded":
                message = row["error_message"] if row else "运行记录缺失"
                raise ResearchFreshnessError(f"{table}未成功：{message}")

    def _assert_ready_run(self, table: str, run_id: UUID) -> None:
        allowed = {
            "tradeability_calculation_run",
            "forward_advancement_run",
            "forward_shadow_run",
            "broker_execution_run",
            "risk_monitor_run",
        }
        if table not in allowed:
            raise ResearchFreshnessError("非法就绪状态表")
        with open_database(self.store, self.database_config) as connection:
            row = connection.execute(
                f"select status, readiness_passed, error_message from {table} where id=%s",
                (run_id,),
            ).fetchone()
            if row is None or row["status"] != "succeeded" or not bool(row["readiness_passed"]):
                message = row["error_message"] if row else "运行记录缺失"
                raise ResearchFreshnessError(
                    f"{table} 未通过就绪门禁：{message or 'readiness_passed=false'}"
                )

    def _forward_start(self) -> date:
        with open_database(self.store, self.database_config) as connection:
            row = connection.execute(
                """
                select requested_start
                from forward_advancement_run
                where status='succeeded'
                order by completed_at desc
                limit 1
                """
            ).fetchone()
            if row is None or row["requested_start"] is None:
                raise ResearchFreshnessError("缺少前瞻观察起始日")
            return cast(date, row["requested_start"])
