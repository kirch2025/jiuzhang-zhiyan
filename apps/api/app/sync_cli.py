import argparse
import json
import os
from datetime import date
from typing import Any
from uuid import UUID

from .broker_execution_service import (
    BrokerExecutionConfig,
    BrokerExecutionService,
)
from .config_store import EncryptedBootstrapStore
from .data_repository import DataRepository
from .data_sync import FoundationSyncService
from .database import open_database
from .executable_portfolio_service import (
    ExecutablePortfolioConfig,
    ExecutablePortfolioService,
)
from .factor_research_service import FactorResearchService
from .factor_service import FactorCalculationService
from .forward_account_service import ForwardAccountService
from .forward_advancement_service import ForwardAdvancementService
from .forward_shadow_service import ForwardShadowService
from .forward_stability_service import (
    ForwardStabilityConfig,
    ForwardStabilityService,
)
from .intraday_minute_service import IntradayMinutePocService
from .linear_model_service import LinearFactorModelService, LinearModelConfig
from .migrations import apply_migrations
from .portfolio_nav_service import PortfolioNavConfig, PortfolioNavService
from .research_freshness_service import ResearchFreshnessService
from .risk_monitor_service import RiskMonitorConfig, RiskMonitorService
from .schemas import (
    DailyBackfillRequest,
    DividendBackfillRequest,
    FoundationSyncRequest,
    ReferenceBackfillRequest,
)
from .score_stability_service import (
    ScoreStabilityConfig,
    ScoreStabilityService,
)
from .terminal_position_service import (
    TerminalPositionConfig,
    TerminalPositionService,
)
from .tradeability_service import TradeabilityConfig, TradeabilityService
from .turnover_control_service import (
    TurnoverControlConfig,
    TurnoverControlService,
)


def _optional_environment_config(
    prefix: str,
    fields: tuple[str, ...],
) -> dict[str, str] | None:
    values = {field: os.getenv(f"{prefix}_{field.upper()}") for field in fields}
    configured = {field: value for field, value in values.items() if value}
    if not configured:
        return None
    missing = [field for field in fields if not values[field]]
    if missing:
        missing_names = ", ".join(f"{prefix}_{field.upper()}" for field in missing)
        raise RuntimeError(f"环境变量配置不完整，缺少：{missing_names}")
    return {field: str(value) for field, value in values.items()}


def _database_config() -> dict[str, Any] | None:
    values = _optional_environment_config(
        "JIUZHANG_SYNC_DB",
        ("host", "port", "username", "password", "database", "sslmode"),
    )
    if values is None:
        return None
    return values | {"port": int(values["port"])}


def _source_config() -> dict[str, Any] | None:
    token = os.getenv("JIUZHANG_SYNC_TUSHARE_TOKEN")
    if not token:
        return None
    return {
        "tushare_token": token,
        "tdx_access_key": os.getenv("JIUZHANG_SYNC_TDX_KEY", ""),
        "akshare_enabled": True,
        "priority": ["tdx", "tushare", "akshare"],
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="九章智研可信数据基础同步")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--migrate-only", action="store_true")
    mode.add_argument("--daily-backfill", action="store_true")
    mode.add_argument("--reference-backfill", action="store_true")
    mode.add_argument("--dividend-backfill", action="store_true")
    mode.add_argument("--calculate-factors", action="store_true")
    mode.add_argument("--research-factors", action="store_true")
    mode.add_argument("--resume-research-run", type=UUID)
    mode.add_argument("--linear-factor-model", action="store_true")
    mode.add_argument("--turnover-control-model", action="store_true")
    mode.add_argument("--score-stability-model", action="store_true")
    mode.add_argument("--executable-portfolio-model", action="store_true")
    mode.add_argument("--terminal-position-model", action="store_true")
    mode.add_argument("--portfolio-nav-ledger", action="store_true")
    mode.add_argument("--broker-execution", action="store_true")
    mode.add_argument("--risk-monitor", action="store_true")
    mode.add_argument("--forward-advancement", action="store_true")
    mode.add_argument("--forward-shadow", action="store_true")
    mode.add_argument("--forward-account", action="store_true")
    mode.add_argument("--forward-stability", action="store_true")
    mode.add_argument("--research-advance", action="store_true")
    mode.add_argument("--intraday-rebuild-subscriptions", action="store_true")
    mode.add_argument("--intraday-minute-poc", action="store_true")
    mode.add_argument("--calculate-tradeability", action="store_true")
    mode.add_argument("--resume-tradeability-run", type=UUID)
    parser.add_argument("--calendar-start", type=date.fromisoformat)
    parser.add_argument("--calendar-end", type=date.fromisoformat)
    parser.add_argument("--daily-trade-date", type=date.fromisoformat)
    parser.add_argument("--backfill-start", type=date.fromisoformat)
    parser.add_argument("--backfill-end", type=date.fromisoformat)
    parser.add_argument("--max-trade-days", type=int, default=20)
    parser.add_argument("--max-securities", type=int, default=100)
    parser.add_argument(
        "--reference-dataset",
        action="append",
        choices=(
            "adjustment_factor",
            "trading_halt",
            "daily_basic",
            "price_limit",
            "st_status",
        ),
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--factor-start", type=date.fromisoformat)
    parser.add_argument("--factor-end", type=date.fromisoformat)
    parser.add_argument("--research-start", type=date.fromisoformat)
    parser.add_argument("--research-end", type=date.fromisoformat)
    parser.add_argument("--tradeability-start", type=date.fromisoformat)
    parser.add_argument("--tradeability-end", type=date.fromisoformat)
    return parser


def main() -> int:
    args = _parser().parse_args()
    store = EncryptedBootstrapStore()
    database_config = _database_config()
    source_config = _source_config()

    if args.resume_tradeability_run:
        with open_database(store, database_config) as connection:
            existing = DataRepository(connection).get_tradeability_run(args.resume_tradeability_run)
        if existing is None:
            raise RuntimeError("指定的可交易性运行不存在")
        tradeability_config = TradeabilityConfig(
            requested_start=existing["requested_start"],
            requested_end=existing["requested_end"],
            minimum_listing_trade_days=existing["minimum_listing_trade_days"],
        )
        tradeability_service = TradeabilityService(
            store=store,
            database_config=database_config,
        )
        tradeability_service.run(args.resume_tradeability_run, tradeability_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_tradeability_run(args.resume_tradeability_run)
        print(
            json.dumps(
                {
                    "run_id": str(args.resume_tradeability_run),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "snapshot_row_count": (run["snapshot_row_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1

    if args.migrate_only:
        migration_config = database_config or store.raw_migration_database()
        with open_database(store, migration_config) as connection:
            applied = apply_migrations(connection, allow_changes=True)
        print(json.dumps({"status": "ok", "applied_migrations": applied}, ensure_ascii=False))
        return 0

    if args.intraday_rebuild_subscriptions:
        result = IntradayMinutePocService(store=store).rebuild_subscriptions()
        print(json.dumps(result, ensure_ascii=False, default=str))
        return 0

    if args.intraday_minute_poc:
        minute_service = IntradayMinutePocService(store=store)
        run_id = minute_service.collect_once()
        run = minute_service.get_run(run_id)
        print(json.dumps(dict(run or {}), ensure_ascii=False, default=str))
        return 0 if run and run["status"] == "succeeded" else 1

    if args.research_advance:
        freshness_service = ResearchFreshnessService(
            store=store,
            database_config=database_config,
        )
        run_id = freshness_service.prepare_advancement()
        freshness_service.run_advancement(run_id)
        run = freshness_service.get_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "target_trade_date": (run["target_trade_date"] if run else None),
                    "score_row_count": run["score_row_count"] if run else 0,
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1

    service = FoundationSyncService(
        store=store,
        database_config=database_config,
        source_config=source_config,
    )
    if args.calculate_tradeability:
        tradeability_config = TradeabilityConfig(
            requested_start=args.tradeability_start or date(2020, 2, 3),
            requested_end=args.tradeability_end or date(2026, 7, 1),
        )
        tradeability_service = TradeabilityService(
            store=store,
            database_config=database_config,
        )
        run_id = tradeability_service.prepare(tradeability_config)
        tradeability_service.run(run_id, tradeability_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_tradeability_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "snapshot_row_count": (run["snapshot_row_count"] if run else 0),
                    "readiness_passed": (run["readiness_passed"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.calculate_factors:
        factor_start = args.factor_start or date(2014, 1, 1)
        factor_end = args.factor_end or date.today()
        factor_service = FactorCalculationService(
            store=store,
            database_config=database_config,
        )
        run_id = factor_service.prepare(factor_start, factor_end)
        factor_service.run(run_id, factor_start, factor_end)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_factor_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "row_count": run["row_count"] if run else 0,
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.research_factors or args.resume_research_run:
        research_service = FactorResearchService(
            store=store,
            database_config=database_config,
        )
        if args.resume_research_run:
            run_id = args.resume_research_run
            with open_database(store, database_config) as connection:
                existing_run = DataRepository(connection).get_factor_research_run(run_id)
            if existing_run is None:
                raise RuntimeError("指定的因子研究运行不存在")
            research_start = existing_run["requested_start"]
            research_end = existing_run["requested_end"]
        else:
            research_start = args.research_start or date(2014, 1, 1)
            research_end = args.research_end or date.today()
            run_id = research_service.prepare(research_start, research_end)
        research_service.run(
            run_id,
            research_start,
            research_end,
            resume_after_merge=bool(args.resume_research_run),
        )
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_factor_research_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "stage": run["stage"] if run else "unknown",
                    "processed_row_count": (run["processed_row_count"] if run else 0),
                    "evaluation_row_count": (run["evaluation_row_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.linear_factor_model:
        config = LinearModelConfig(
            train_start=date(2014, 1, 30),
            train_end=date(2019, 12, 2),
            train_half_a_end=date(2016, 12, 30),
            validation_start=date(2020, 2, 3),
            validation_end=date(2022, 12, 1),
            test_start=date(2023, 2, 1),
            test_end=date(2026, 7, 1),
        )
        linear_service = LinearFactorModelService(
            store=store,
            database_config=database_config,
        )
        run_id = linear_service.prepare(config)
        linear_service.run(run_id, config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_linear_model_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "scored_row_count": (run["scored_row_count"] if run else 0),
                    "evaluation_row_count": (run["evaluation_row_count"] if run else 0),
                    "rebalance_row_count": (run["rebalance_row_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.turnover_control_model:
        turnover_config = TurnoverControlConfig()
        turnover_service = TurnoverControlService(
            store=store,
            database_config=database_config,
        )
        run_id = turnover_service.prepare(turnover_config)
        turnover_service.run(run_id, turnover_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_turnover_control_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "rebalance_row_count": (run["rebalance_row_count"] if run else 0),
                    "constituent_row_count": (run["constituent_row_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.score_stability_model:
        stability_config = ScoreStabilityConfig()
        stability_service = ScoreStabilityService(
            store=store,
            database_config=database_config,
        )
        run_id = stability_service.prepare(stability_config)
        stability_service.run(run_id, stability_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_score_stability_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "rebalance_row_count": (run["rebalance_row_count"] if run else 0),
                    "constituent_row_count": (run["constituent_row_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.executable_portfolio_model:
        executable_config = ExecutablePortfolioConfig()
        executable_service = ExecutablePortfolioService(
            store=store,
            database_config=database_config,
        )
        run_id = executable_service.prepare(executable_config)
        executable_service.run(run_id, executable_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_executable_portfolio_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "rebalance_row_count": (run["rebalance_row_count"] if run else 0),
                    "constituent_row_count": (run["constituent_row_count"] if run else 0),
                    "order_audit_row_count": (run["order_audit_row_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.terminal_position_model:
        terminal_config = TerminalPositionConfig()
        terminal_service = TerminalPositionService(
            store=store,
            database_config=database_config,
        )
        run_id = terminal_service.prepare(terminal_config)
        terminal_service.run(run_id, terminal_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_terminal_position_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "episode_count": run["episode_count"] if run else 0,
                    "retry_row_count": (run["retry_row_count"] if run else 0),
                    "resolved_market_exit_count": (run["resolved_market_exit_count"] if run else 0),
                    "delisted_unresolved_count": (run["delisted_unresolved_count"] if run else 0),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.portfolio_nav_ledger:
        nav_config = PortfolioNavConfig()
        nav_service = PortfolioNavService(
            store=store,
            database_config=database_config,
        )
        run_id = nav_service.prepare(nav_config)
        nav_service.run(run_id, nav_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_portfolio_nav_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "daily_row_count": (run["daily_row_count"] if run else 0),
                    "position_row_count": (run["position_row_count"] if run else 0),
                    "trade_audit_row_count": (run["trade_audit_row_count"] if run else 0),
                    "terminal_unresolved_day_count": (
                        run["terminal_unresolved_day_count"] if run else 0
                    ),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.broker_execution:
        broker_config = BrokerExecutionConfig()
        broker_service = BrokerExecutionService(
            store=store,
            database_config=database_config,
        )
        run_id = broker_service.prepare(broker_config)
        broker_service.run(run_id, broker_config)
        with open_database(store, database_config) as connection:
            run = DataRepository(connection).get_broker_execution_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "daily_row_count": (run["daily_row_count"] if run else 0),
                    "source_audit_row_count": (run["source_audit_row_count"] if run else 0),
                    "executed_order_count": (run["executed_order_count"] if run else 0),
                    "terminal_unresolved_day_count": (
                        run["terminal_unresolved_day_count"] if run else 0
                    ),
                    "readiness_passed": (run["readiness_passed"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.forward_shadow:
        shadow_service = ForwardShadowService(
            store=store,
            database_config=database_config,
        )
        run_id = shadow_service.prepare()
        shadow_service.run(run_id)
        run = shadow_service.get_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "signal_count": run["signal_count"] if run else 0,
                    "order_row_count": (run["order_row_count"] if run else 0),
                    "executed_buy_count": (run["executed_buy_count"] if run else 0),
                    "executed_sell_count": (run["executed_sell_count"] if run else 0),
                    "blocked_buy_count": (run["blocked_buy_count"] if run else 0),
                    "blocked_sell_count": (run["blocked_sell_count"] if run else 0),
                    "readiness_passed": (run["readiness_passed"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.forward_account:
        account_config = BrokerExecutionConfig()
        account_service = ForwardAccountService(
            store=store,
            database_config=database_config,
        )
        run_id = account_service.prepare(account_config)
        account_service.run(run_id, account_config)
        run = account_service.get_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "daily_row_count": (run["daily_row_count"] if run else 0),
                    "source_audit_row_count": (run["source_audit_row_count"] if run else 0),
                    "executed_order_count": (run["executed_order_count"] if run else 0),
                    "terminal_unresolved_day_count": (
                        run["terminal_unresolved_day_count"] if run else 0
                    ),
                    "readiness_passed": (run["readiness_passed"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.forward_stability:
        forward_stability_config = ForwardStabilityConfig()
        forward_stability_service = ForwardStabilityService(
            store=store,
            database_config=database_config,
        )
        run_id = forward_stability_service.prepare(forward_stability_config)
        forward_stability_service.run(
            run_id,
            forward_stability_config,
        )
        run = forward_stability_service.get_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "forward_observation_day_count": (
                        run["forward_observation_day_count"] if run else 0
                    ),
                    "complete_weekly_period_count": (
                        run["complete_weekly_period_count"] if run else 0
                    ),
                    "complete_monthly_period_count": (
                        run["complete_monthly_period_count"] if run else 0
                    ),
                    "drift_breach_count": (run["drift_breach_count"] if run else 0),
                    "stability_gate_eligible": (run["stability_gate_eligible"] if run else False),
                    "evidence_ready": (run["evidence_ready"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.forward_advancement:
        advancement_service = ForwardAdvancementService(
            store=store,
            database_config=database_config,
        )
        run_id = advancement_service.prepare()
        advancement_service.run(run_id)
        run = advancement_service.get_run(run_id)
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "requested_start": (run["requested_start"] if run else None),
                    "requested_end": run["requested_end"] if run else None,
                    "actual_ready_end": (run["actual_ready_end"] if run else None),
                    "ready_trade_day_count": (run["ready_trade_day_count"] if run else 0),
                    "blocked_trade_day_count": (run["blocked_trade_day_count"] if run else 0),
                    "rebalance_signal_count": (run["rebalance_signal_count"] if run else 0),
                    "readiness_passed": (run["readiness_passed"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.risk_monitor:
        risk_config = RiskMonitorConfig()
        risk_service = RiskMonitorService(
            store=store,
            database_config=database_config,
        )
        run_id = risk_service.prepare(risk_config)
        risk_service.run(run_id, risk_config)
        with open_database(store, database_config) as connection:
            run = connection.execute(
                "select * from risk_monitor_run where id=%s",
                (run_id,),
            ).fetchone()
        print(
            json.dumps(
                {
                    "run_id": str(run_id),
                    "status": run["status"] if run else "unknown",
                    "governance_status": (run["governance_status"] if run else "unknown"),
                    "daily_row_count": (run["daily_row_count"] if run else 0),
                    "forward_observation_day_count": (
                        run["forward_observation_day_count"] if run else 0
                    ),
                    "forward_lineage_gap_day_count": (
                        run["forward_lineage_gap_day_count"] if run else 0
                    ),
                    "readiness_passed": (run["readiness_passed"] if run else False),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        return 0 if run and run["status"] == "succeeded" else 1
    if args.daily_backfill:
        backfill_values: dict[str, Any] = {
            "max_trade_days": args.max_trade_days,
            "force": args.force,
        }
        if args.backfill_start:
            backfill_values["start_date"] = args.backfill_start
        if args.backfill_end:
            backfill_values["end_date"] = args.backfill_end
        backfill_request = DailyBackfillRequest(**backfill_values)
        job_id = service.prepare_backfill_job(backfill_request)
        service.run_daily_backfill(job_id, backfill_request)
    elif args.reference_backfill:
        reference_values: dict[str, Any] = {
            "max_trade_days": args.max_trade_days,
            "force": args.force,
        }
        if args.backfill_start:
            reference_values["start_date"] = args.backfill_start
        if args.backfill_end:
            reference_values["end_date"] = args.backfill_end
        if args.reference_dataset:
            reference_values["datasets"] = args.reference_dataset
        reference_request = ReferenceBackfillRequest(**reference_values)
        job_id = service.prepare_reference_backfill_job(reference_request)
        service.run_reference_backfill(job_id, reference_request)
    elif args.dividend_backfill:
        dividend_values: dict[str, Any] = {
            "max_securities": args.max_securities,
            "force": args.force,
        }
        if args.backfill_start:
            dividend_values["start_date"] = args.backfill_start
        if args.backfill_end:
            dividend_values["end_date"] = args.backfill_end
        dividend_request = DividendBackfillRequest(**dividend_values)
        job_id = service.prepare_dividend_backfill_job(dividend_request)
        service.run_dividend_backfill(job_id, dividend_request)
    else:
        request_values: dict[str, Any] = {}
        if args.calendar_start:
            request_values["calendar_start"] = args.calendar_start
        if args.calendar_end:
            request_values["calendar_end"] = args.calendar_end
        if args.daily_trade_date:
            request_values["daily_trade_date"] = args.daily_trade_date
        request = FoundationSyncRequest(**request_values)
        job_id = service.prepare_job(request)
        service.run_job(job_id, request)
    with open_database(store, database_config) as connection:
        job = DataRepository(connection).get_job(job_id)
    print(
        json.dumps(
            {
                "job_id": str(job_id),
                "status": job["status"] if job else "unknown",
                "result": job["result"] if job else None,
            },
            ensure_ascii=False,
            default=str,
        )
    )
    return 0 if job and job["status"] in {"succeeded", "partial"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
