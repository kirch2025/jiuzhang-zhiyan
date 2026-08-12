from datetime import date
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .backtest_center_service import BacktestCenterService
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_portfolio_attribution_service import (
    ModelPortfolioAttributionError,
    ModelPortfolioAttributionService,
)
from .short_backtest_service import (
    COMMISSION_RATE,
    MAX_PARTICIPATION,
    MINIMUM_COMMISSION,
    SLIPPAGE_RATE,
    STAMP_DUTY_RATE,
    ShortBacktestService,
)

COMPARISON_VERSION = "jz-model-fair-cost-medium-v1.1"
SIGNAL_SOURCES = (
    "linear_factor",
    "lightgbm_lambdarank",
    "xgboost_ranker",
)


class ModelFairBacktestService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(
        self,
        start_date: date,
        end_date: date,
        *,
        source_research_model_run_id: UUID | None = None,
    ) -> dict[str, Any]:
        BacktestCenterService(self.store).readiness()
        batch_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            profile = connection.execute(
                """
                select id from backtest_strategy_version
                where strategy_code='jz-multifactor-medium'
                  and version='2.0.0-draft'
                  and horizon_profile='medium'
                """
            ).fetchone()
            if profile is None:
                raise RuntimeError("中期策略契约尚未注册")
            model_run = connection.execute(
                """
                select run.id
                from model_research_run run
                join model_research_artifact lightgbm
                  on lightgbm.run_id=run.id
                 and lightgbm.algorithm_code='lightgbm_lambdarank'
                 and lightgbm.lifecycle_status='research_candidate'
                join model_research_artifact xgboost
                  on xgboost.run_id=run.id
                 and xgboost.algorithm_code='xgboost_ranker'
                 and xgboost.lifecycle_status='research_candidate'
                where run.status='succeeded'
                  and run.train_end<%s and run.test_end>=%s
                  and (%s::uuid is null or run.id=%s)
                order by run.completed_at desc
                limit 1
                """,
                (
                    start_date,
                    end_date,
                    source_research_model_run_id,
                    source_research_model_run_id,
                ),
            ).fetchone()
            if model_run is None:
                raise RuntimeError("No frozen challenger artifact covers this window")
            frozen_model_run_id = model_run["id"]
            cost_configuration = {
                "commission_rate": str(COMMISSION_RATE),
                "minimum_commission_cny": str(MINIMUM_COMMISSION),
                "stamp_duty_rate": str(STAMP_DUTY_RATE),
                "slippage_rate": str(SLIPPAGE_RATE),
                "max_participation_rate": str(MAX_PARTICIPATION),
                "target_size": 30,
                "rebalance_trade_days": 10,
                "same_tradeability_run_required": True,
                "automatic_execution": False,
            }
            connection.execute(
                """
                insert into backtest_model_comparison_batch(
                    id, strategy_version_id, evaluation_start, evaluation_end,
                    status, comparison_version, cost_configuration,
                    automatic_execution_allowed, source_research_model_run_id
                ) values (%s, %s, %s, %s, 'running', %s, %s, false, %s)
                """,
                (
                    batch_id,
                    profile["id"],
                    start_date,
                    end_date,
                    COMPARISON_VERSION,
                    Jsonb(cost_configuration),
                    frozen_model_run_id,
                ),
            )
            connection.commit()

        service = ShortBacktestService(self.store)
        results: list[dict[str, Any]] = []
        try:
            for signal_source in SIGNAL_SOURCES:
                run_id = service.prepare(
                    start_date,
                    end_date,
                    horizon_profile="medium",
                    signal_source=signal_source,
                    source_research_model_run_id=frozen_model_run_id,
                )
                service.run(run_id)
                results.append(self._record_item(batch_id, signal_source, run_id))
            summary = self._summary(results, frozen_model_run_id)
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_model_comparison_batch
                    set status='succeeded', summary=%s, tradeability_run_id=%s,
                        completed_at=clock_timestamp(),
                        automatic_execution_allowed=false
                    where id=%s
                    """,
                    (Jsonb(summary), results[0]["tradeability_run_id"], batch_id),
                )
                connection.commit()
            try:
                attribution = ModelPortfolioAttributionService(self.store).diagnose(
                    batch_id
                )
                attribution_error = None
            except ModelPortfolioAttributionError as exc:
                attribution = None
                attribution_error = str(exc)
            return {
                "batch_id": str(batch_id),
                "status": "succeeded",
                **summary,
                "portfolio_attribution": attribution,
                "portfolio_attribution_error": attribution_error,
            }
        except Exception as exc:
            self._mark_failed(batch_id, str(exc))
            raise

    def _record_item(
        self,
        batch_id: UUID,
        signal_source: str,
        run_id: UUID,
    ) -> dict[str, Any]:
        with open_database(self.store) as connection:
            row = connection.execute(
                """
                select metrics, point_in_time_violation_count,
                       accounting_identity_break_count, tradeability_run_id
                from backtest_run where id=%s and status='succeeded'
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError("模型公平对照缺少成功回测证据")
            metrics = dict(row["metrics"] or {})
            connection.execute(
                """
                insert into backtest_model_comparison_item(
                    batch_id, signal_source, backtest_run_id,
                    total_return, benchmark_return, active_return,
                    maximum_drawdown, turnover, transaction_cost_cny,
                    point_in_time_violation_count,
                    accounting_identity_break_count
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    batch_id,
                    signal_source,
                    run_id,
                    metrics.get("total_return"),
                    metrics.get("benchmark_return"),
                    metrics.get("active_return"),
                    metrics.get("maximum_drawdown"),
                    metrics.get("turnover"),
                    metrics.get("transaction_cost_cny"),
                    row["point_in_time_violation_count"],
                    row["accounting_identity_break_count"],
                ),
            )
            connection.commit()
            return {
                "signal_source": signal_source,
                "backtest_run_id": str(run_id),
                "tradeability_run_id": str(row["tradeability_run_id"]),
                "total_return": metrics.get("total_return"),
                "benchmark_return": metrics.get("benchmark_return"),
                "active_return": metrics.get("active_return"),
                "maximum_drawdown": metrics.get("maximum_drawdown"),
                "turnover": metrics.get("turnover"),
                "transaction_cost_cny": metrics.get("transaction_cost_cny"),
                "point_in_time_violation_count": int(
                    row["point_in_time_violation_count"] or 0
                ),
                "accounting_identity_break_count": int(
                    row["accounting_identity_break_count"] or 0
                ),
            }

    @staticmethod
    def _summary(
        results: list[dict[str, Any]], frozen_model_run_id: UUID
    ) -> dict[str, Any]:
        tradeability_runs = {item["tradeability_run_id"] for item in results}
        integrity_ready = len(tradeability_runs) == 1 and all(
            item["point_in_time_violation_count"] == 0
            and item["accounting_identity_break_count"] == 0
            for item in results
        )
        return {
            "comparison_version": COMPARISON_VERSION,
            "source_research_model_run_id": str(frozen_model_run_id),
            "same_dates": True,
            "same_cost_configuration": True,
            "same_tradeability_run": len(tradeability_runs) == 1,
            "integrity_ready": integrity_ready,
            "results": results,
            "promotion_authorized": False,
            "automatic_execution": False,
            "boundary": (
                "三模型仅比较冻结测试区间的同成本组合结果；"
                "不因单次领先自动替换Champion或触发交易。"
            ),
        }

    def _mark_failed(self, batch_id: UUID, message: str) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update backtest_model_comparison_batch
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp(),
                        automatic_execution_allowed=false
                    where id=%s
                    """,
                    (message[:2000], batch_id),
                )
                connection.commit()
        except Exception:
            return
