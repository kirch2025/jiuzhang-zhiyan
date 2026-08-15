from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from math import sqrt
from statistics import fmean, stdev
from time import monotonic
from typing import Any, TypedDict, cast
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import numpy as np
from psycopg.types.json import Jsonb

from .backtest_center_service import ENGINE_VERSION
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .model_research_service import FEATURE_COLUMNS, ModelResearchService
from .tradeability_rules import evaluate_order

LOCK_NAME = "jiuzhang_short_backtest_p2"
SHANGHAI = ZoneInfo("Asia/Shanghai")
CENT = Decimal("0.01")
PRICE_SCALE = Decimal("0.000001")
UNIT_SCALE = Decimal("0.000000000000000001")
INITIAL_CAPITAL = Decimal("1000000.00")
COMMISSION_RATE = Decimal("0.00025")
MINIMUM_COMMISSION = Decimal("5.00")
STAMP_DUTY_RATE = Decimal("0.0005")
SLIPPAGE_RATE = Decimal("0.0005")
MAX_PARTICIPATION = Decimal("0.05")
MINIMUM_SIGNAL_AMOUNT = Decimal("20000000")
TARGET_SIZE = 20
REBALANCE_DAYS = 5
MAX_CALENDAR_DAYS = 183
MAX_RUNTIME_SECONDS = 60.0
MAX_CANDIDATES = 120
PORT_HORIZON_EXPERIMENT_CODE = "PORT-HORIZON-R1"
class ProfileRule(TypedDict):
    strategy_code: str
    target_size: int
    rebalance_days: int


SUPPORTED_PROFILE_RULES: dict[str, ProfileRule] = {
    "short": {"strategy_code": "jz-multifactor-short", "target_size": 20, "rebalance_days": 5},
    "medium": {"strategy_code": "jz-multifactor-medium", "target_size": 30, "rebalance_days": 10},
}


class ShortBacktestError(RuntimeError):
    """Raised when the bounded P2 short baseline cannot produce valid evidence."""


@dataclass
class Position:
    acquired_trade_date: date
    units: Decimal
    last_hfq_close: Decimal


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _price(value: Decimal) -> Decimal:
    return value.quantize(PRICE_SCALE, rounding=ROUND_HALF_UP)


def _units(value: Decimal) -> Decimal:
    return value.quantize(UNIT_SCALE, rounding=ROUND_DOWN)


def _decimal_metric(value: float | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal("0.000000000001"))


class ShortBacktestService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def prepare(
        self,
        start_date: date,
        end_date: date,
        *,
        horizon_profile: str = "short",
        strategy_version_id: UUID | None = None,
        signal_source: str = "linear_factor",
        source_research_model_run_id: UUID | None = None,
        tradeability_run_id: UUID | None = None,
    ) -> UUID:
        self._validate_range(start_date, end_date)
        profile_rule = SUPPORTED_PROFILE_RULES.get(horizon_profile)
        if profile_rule is None:
            raise ShortBacktestError("当前日频撮合器只支持短期与中期策略")
        run_id = uuid4()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            if strategy_version_id is None:
                profile = connection.execute(
                    """
                    select id, configuration
                    from backtest_strategy_version
                    where strategy_code=%s
                      and version='2.0.0-draft'
                      and horizon_profile=%s
                      and lifecycle_status in ('draft', 'frozen')
                    limit 1
                    """,
                    (profile_rule["strategy_code"], horizon_profile),
                ).fetchone()
            else:
                profile = connection.execute(
                    """
                    select id, configuration
                    from backtest_strategy_version
                    where id=%s and horizon_profile=%s
                      and lifecycle_status in ('draft', 'frozen')
                    """,
                    (strategy_version_id, horizon_profile),
                ).fetchone()
            if profile is None:
                raise ShortBacktestError(f"{horizon_profile}策略契约尚未注册")
            model = None
            research_model = None
            artifact = None
            if signal_source == "linear_factor":
                model = connection.execute(
                    """
                    select id, train_end
                    from linear_factor_model_run
                    where status='succeeded'
                      and train_end<%s and test_end>=%s
                    order by completed_at desc
                    limit 1
                    """,
                    (start_date, end_date),
                ).fetchone()
                if model is None:
                    raise ShortBacktestError("没有覆盖回测区间的冻结评分运行")
            elif signal_source in {"lightgbm_lambdarank", "xgboost_ranker"}:
                research_model = connection.execute(
                    """
                    select run.id, run.train_end, run.test_end
                    from model_research_run run
                    join model_research_artifact artifact
                      on artifact.run_id=run.id
                     and artifact.algorithm_code=%s
                     and artifact.lifecycle_status='research_candidate'
                    where run.status='succeeded'
                      and run.train_end<%s and run.test_end>=%s
                      and (%s::uuid is null or run.id=%s)
                    order by run.completed_at desc
                    limit 1
                    """,
                    (
                        signal_source,
                        start_date,
                        end_date,
                        source_research_model_run_id,
                        source_research_model_run_id,
                    ),
                ).fetchone()
                if research_model is None:
                    raise ShortBacktestError("没有覆盖回测区间的挑战模型制品")
                artifact = connection.execute(
                    """
                    select model_version, artifact_checksum
                    from model_research_artifact
                    where run_id=%s and algorithm_code=%s
                      and lifecycle_status='research_candidate'
                    """,
                    (research_model["id"], signal_source),
                ).fetchone()
            else:
                raise ShortBacktestError("未知回测评分来源")
            if tradeability_run_id is None:
                tradeability = connection.execute(
                    """
                    select id
                    from tradeability_calculation_run
                    where status='succeeded' and readiness_passed=true
                      and requested_start<=%s and requested_end>=%s
                    order by snapshot_row_count desc, completed_at desc
                    limit 1
                    """,
                    (start_date, end_date),
                ).fetchone()
            else:
                tradeability = connection.execute(
                    """
                    select id
                    from tradeability_calculation_run
                    where id=%s and status='succeeded' and readiness_passed=true
                      and requested_start<=%s and requested_end>=%s
                    """,
                    (tradeability_run_id, start_date, end_date),
                ).fetchone()
            if tradeability is None:
                raise ShortBacktestError("没有覆盖回测区间的可交易性证据")
            configuration = {
                **dict(profile["configuration"]),
                "initial_capital_cny": str(INITIAL_CAPITAL),
                "commission_rate": str(COMMISSION_RATE),
                "minimum_commission_cny": str(MINIMUM_COMMISSION),
                "stamp_duty_rate": str(STAMP_DUTY_RATE),
                "slippage_bps": "5",
                "max_participation_rate": str(MAX_PARTICIPATION),
                "minimum_signal_amount_cny": str(MINIMUM_SIGNAL_AMOUNT),
                "position_ledger": "economic_units_hfq_research_only",
                "board_lot_enforced": False,
                "automatic_execution": False,
                "live_trading_enabled": False,
                "hard_runtime_seconds": int(MAX_RUNTIME_SECONDS),
                "signal_source": signal_source,
                "source_model_version": (
                    artifact["model_version"]
                    if artifact is not None
                    else "jz-factor-score-v1.0.0"
                ),
                "source_artifact_checksum": (
                    artifact["artifact_checksum"] if artifact is not None else None
                ),
            }
            connection.execute(
                """
                insert into backtest_run(
                    id, strategy_version_id, source_model_run_id,
                    signal_source, source_research_model_run_id,
                    source_algorithm_code,
                    tradeability_run_id, engine_version, status,
                    governance_status, evaluation_start, evaluation_end,
                    benchmark_code, benchmark_kind, configuration
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, 'prepared', 'draft', %s, %s,
                    'A_SHARE_ELIGIBLE_EW', 'internal_equal_weight_proxy', %s
                )
                """,
                (
                    run_id,
                    profile["id"],
                    model["id"] if model is not None else None,
                    signal_source,
                    research_model["id"] if research_model is not None else None,
                    signal_source if research_model is not None else None,
                    tradeability["id"],
                    ENGINE_VERSION,
                    start_date,
                    end_date,
                    Jsonb(configuration),
                ),
            )
            connection.commit()
        return run_id

    def run(
        self, run_id: UUID, *, max_runtime_seconds: float = MAX_RUNTIME_SECONDS
    ) -> dict[str, Any]:
        if not 1 <= max_runtime_seconds <= MAX_RUNTIME_SECONDS:
            raise ShortBacktestError("单次运行时限必须在1至60秒之间")
        started = monotonic()
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                statement_timeout_ms = int(max_runtime_seconds * 1000)
                connection.execute(
                    "select set_config('statement_timeout', %s, false)",
                    (f"{statement_timeout_ms}ms",),
                )
                lock = connection.execute(
                    "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                    (LOCK_NAME,),
                ).fetchone()
                if not lock or not bool(lock["acquired"]):
                    raise ShortBacktestError("已有短期受控基线正在运行")
                try:
                    run = connection.execute(
                        """
                        select source_model_run_id,
                               source_research_model_run_id,
                               source_algorithm_code, signal_source,
                               tradeability_run_id,
                               evaluation_start, evaluation_end, configuration
                        from backtest_run
                        where id=%s and status='prepared'
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise ShortBacktestError("短期基线运行不存在或状态不可执行")
                    connection.execute(
                        """
                        update backtest_run
                        set status='running', started_at=clock_timestamp(),
                            heartbeat_at=clock_timestamp(),
                            error_summary=null
                        where id=%s
                        """,
                        (run_id,),
                    )
                    self._clear_evidence(connection, run_id)
                    connection.commit()
                    result = self._simulate(
                        connection,
                        run_id,
                        dict(run),
                        started,
                        max_runtime_seconds,
                    )
                    connection.commit()
                    return result
                finally:
                    connection.rollback()
                    connection.execute(
                        "select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,)
                    )
                    connection.commit()
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    def _simulate(
        self,
        connection: Any,
        run_id: UUID,
        run: dict[str, Any],
        started: float,
        max_runtime_seconds: float,
    ) -> dict[str, Any]:
        calendar = self._calendar(
            connection, run["evaluation_start"], run["evaluation_end"]
        )
        if len(calendar) < 60:
            raise ShortBacktestError("短期基线至少需要60个开放交易日")
        configuration = dict(run["configuration"])
        horizon_profile = str(configuration.get("horizon_profile", "short"))
        profile_rule = SUPPORTED_PROFILE_RULES.get(horizon_profile)
        if profile_rule is None:
            raise ShortBacktestError("回测策略周期未受当前撮合器支持")
        target_size = int(configuration.get("target_size", TARGET_SIZE))
        rebalance_days = int(
            configuration.get("rebalance_trade_days", REBALANCE_DAYS)
        )
        if target_size != int(profile_rule["target_size"]):
            raise ShortBacktestError("目标组合规模与冻结策略周期契约不一致")
        self._validate_rebalance_contract(
            run,
            configuration,
            horizon_profile=horizon_profile,
            target_size=target_size,
            rebalance_days=rebalance_days,
            baseline_rebalance_days=int(profile_rule["rebalance_days"]),
        )
        executions = {
            calendar[index + 1]: calendar[index]
            for index in range(0, len(calendar) - 1, rebalance_days)
        }
        benchmark_returns = self._benchmark_returns(
            connection,
            run["tradeability_run_id"],
            run["evaluation_start"],
            run["evaluation_end"],
        )
        cash = INITIAL_CAPITAL
        holdings: dict[str, Position] = {}
        nav_rows: list[tuple[Any, ...]] = []
        position_rows: list[tuple[Any, ...]] = []
        order_rows: list[tuple[Any, ...]] = []
        nav = INITIAL_CAPITAL
        peak_nav = INITIAL_CAPITAL
        benchmark_nav = Decimal("1")
        previous_nav: Decimal | None = None
        order_sequence = 0
        rejection_count = 0
        stale_days = 0
        identity_breaks = 0
        signal_rows = 0
        cumulative_cost = Decimal("0")
        daily_returns: list[float] = []
        benchmark_daily: list[float] = []
        drawdowns: list[float] = []
        turnover_values: list[float] = []

        for day_index, trade_date in enumerate(calendar):
            self._check_deadline(started, max_runtime_seconds)
            if day_index and day_index % 10 == 0:
                connection.execute(
                    """
                    update backtest_run
                    set heartbeat_at=clock_timestamp()
                    where id=%s and status='running'
                    """,
                    (run_id,),
                )
            opening_cash = cash
            opening_nav = nav
            buy_gross = Decimal("0")
            sell_gross = Decimal("0")
            commissions = Decimal("0")
            stamp_duty = Decimal("0")
            slippage_cost = Decimal("0")
            executed_today = 0
            rejected_today = 0
            signal_date = executions.get(trade_date)
            candidates: list[dict[str, Any]] = []
            if signal_date is not None:
                candidates = self._candidates(
                    connection,
                    run,
                    run["tradeability_run_id"],
                    signal_date,
                    trade_date,
                )
                signal_rows += len(candidates)
                if len(candidates) < target_size:
                    raise ShortBacktestError(
                        f"{signal_date.isoformat()}历史时点候选不足{target_size}只"
                    )
                beta_audit: dict[str, Any] | None = None
                beta_soft_audit: dict[str, Any] | None = None
                selection_rule = configuration.get("portfolio_selection_rule")
                if selection_rule in {
                    "port_beta_r1_minimum_floor",
                    "port_beta_soft_r1_fixed_blend",
                }:
                    candidates = self._attach_candidate_betas(
                        connection,
                        run["tradeability_run_id"],
                        signal_date,
                        candidates,
                        configuration,
                    )
                    if selection_rule == "port_beta_r1_minimum_floor":
                        desired, beta_audit = self._beta_constrained_codes(
                            candidates, configuration
                        )
                    else:
                        desired, beta_soft_audit = self._beta_soft_adjusted_codes(
                            candidates, configuration
                        )
                else:
                    desired = self._desired_codes(candidates, holdings, configuration)
                self._record_signal_candidates(
                    connection,
                    run_id,
                    signal_date,
                    trade_date,
                    candidates,
                    desired,
                    str(run["signal_source"]),
                )
                if beta_audit is not None:
                    self._record_beta_constraint_audit(
                        connection,
                        run_id,
                        signal_date,
                        trade_date,
                        beta_audit,
                    )
                if beta_soft_audit is not None:
                    self._record_beta_soft_adjustment_audit(
                        connection,
                        run_id,
                        signal_date,
                        trade_date,
                        beta_soft_audit,
                    )
                price_codes = set(holdings) | {
                    str(item["ts_code"]) for item in candidates
                }
                prices = self._prices(connection, trade_date, price_codes)
                sell_snapshots = self._tradeability_snapshots(
                    connection,
                    run["tradeability_run_id"],
                    trade_date,
                    set(holdings) - desired,
                )
                for code in sorted(set(holdings) - desired):
                    position = holdings[code]
                    order_sequence += 1
                    price_row = prices.get(code)
                    snapshot = sell_snapshots.get(code)
                    reasons: list[str]
                    allowed = False
                    if price_row is None:
                        reasons = ["execution_price_missing"]
                    elif snapshot is None:
                        reasons = ["tradeability_snapshot_missing"]
                    else:
                        allowed, reasons = evaluate_order(
                            snapshot,
                            side="SELL",
                            trade_date=trade_date,
                            acquired_trade_date=position.acquired_trade_date,
                        )
                    raw_open = Decimal(price_row["hfq_open"]) if price_row else None
                    execution_price = (
                        _price(raw_open * (Decimal("1") - SLIPPAGE_RATE))
                        if raw_open is not None
                        else None
                    )
                    gross = (
                        _money(position.units * execution_price)
                        if execution_price is not None
                        else Decimal("0")
                    )
                    capacity = (
                        _money(Decimal(price_row["amount"]) * MAX_PARTICIPATION)
                        if price_row is not None
                        else Decimal("0")
                    )
                    if allowed and gross > capacity:
                        allowed = False
                        reasons = [*reasons, "sell_capacity_all_or_none"]
                    commission = self._commission(gross) if allowed else Decimal("0")
                    duty = _money(gross * STAMP_DUTY_RATE) if allowed else Decimal("0")
                    slip = (
                        _money(position.units * (raw_open - execution_price))
                        if allowed and raw_open is not None and execution_price is not None
                        else Decimal("0")
                    )
                    status = "executed" if allowed else "blocked"
                    if allowed:
                        cash = _money(cash + gross - commission - duty)
                        sell_gross += gross
                        commissions += commission
                        stamp_duty += duty
                        slippage_cost += slip
                        executed_today += 1
                        del holdings[code]
                    else:
                        rejection_count += 1
                        rejected_today += 1
                    order_rows.append(
                        (
                            run_id, trade_date, order_sequence, code, "SELL",
                            signal_date, position.acquired_trade_date, None, None,
                            execution_price, gross if allowed else Decimal("0"),
                            commission, duty, slip, status, Jsonb(reasons),
                            self._known_at(trade_date),
                        )
                    )

                slots = max(0, target_size - len(holdings))
                for item in candidates:
                    if slots <= 0:
                        break
                    code = str(item["ts_code"])
                    if code in holdings or code not in desired:
                        continue
                    order_sequence += 1
                    price_row = prices.get(code)
                    reasons = list(item.get("restriction_reasons") or [])
                    allowed = bool(item["can_buy_at_open"]) and price_row is not None
                    if not bool(item["can_buy_at_open"]):
                        reasons.append("buy_not_allowed_at_open")
                    if price_row is None:
                        reasons.append("execution_price_missing")
                    raw_open = Decimal(price_row["hfq_open"]) if price_row else None
                    execution_price = (
                        _price(raw_open * (Decimal("1") + SLIPPAGE_RATE))
                        if raw_open is not None
                        else None
                    )
                    gross = Decimal("0")
                    commission = Decimal("0")
                    slip = Decimal("0")
                    units = Decimal("0")
                    if allowed and execution_price is not None and price_row is not None:
                        assert raw_open is not None
                        allocation = cash / Decimal(slots)
                        capacity = _money(
                            Decimal(price_row["amount"]) * MAX_PARTICIPATION
                        )
                        gross = _money(min(allocation, capacity))
                        commission = self._commission(gross)
                        if gross + commission > cash:
                            gross = _money(
                                max(Decimal("0"), cash - MINIMUM_COMMISSION)
                                / (Decimal("1") + COMMISSION_RATE)
                            )
                            commission = self._commission(gross)
                        units = _units(gross / execution_price) if gross > 0 else Decimal("0")
                        if units <= 0 or gross < Decimal("100"):
                            allowed = False
                            reasons.append("cash_or_capacity_insufficient")
                        else:
                            slip = _money(units * (execution_price - raw_open))
                    status = "executed" if allowed else "rejected"
                    if allowed and execution_price is not None and price_row is not None:
                        cash = _money(cash - gross - commission)
                        buy_gross += gross
                        commissions += commission
                        slippage_cost += slip
                        executed_today += 1
                        holdings[code] = Position(
                            acquired_trade_date=trade_date,
                            units=units,
                            last_hfq_close=Decimal(price_row["hfq_close"]),
                        )
                        slots -= 1
                    else:
                        rejection_count += 1
                        rejected_today += 1
                    order_rows.append(
                        (
                            run_id, trade_date, order_sequence, code, "BUY",
                            signal_date, None, None, None, execution_price,
                            gross if allowed else Decimal("0"), commission,
                            Decimal("0"), slip, status, Jsonb(reasons),
                            self._known_at(trade_date),
                        )
                    )

            mark_prices = self._prices(connection, trade_date, set(holdings))
            stale_marks = 0
            values: dict[str, Decimal] = {}
            for code, position in holdings.items():
                price_row = mark_prices.get(code)
                if price_row is not None:
                    position.last_hfq_close = Decimal(price_row["hfq_close"])
                else:
                    stale_marks += 1
                values[code] = _money(position.units * position.last_hfq_close)
            position_value = sum(values.values(), Decimal("0"))
            nav = _money(cash + position_value)
            if nav <= 0:
                raise ShortBacktestError(f"{trade_date.isoformat()}净值非正")
            identity_residual = _money(nav - cash - position_value)
            if identity_residual != 0:
                identity_breaks += 1
            daily_return = (
                (nav / previous_nav - Decimal("1")) if previous_nav else None
            )
            benchmark_return = benchmark_returns.get(trade_date)
            if benchmark_return is not None:
                benchmark_nav *= Decimal("1") + benchmark_return
            active_return = (
                daily_return - benchmark_return
                if daily_return is not None and benchmark_return is not None
                else None
            )
            peak_nav = max(peak_nav, nav)
            drawdown = nav / peak_nav - Decimal("1")
            turnover = (
                (buy_gross + sell_gross) / opening_nav
                if opening_nav > 0
                else Decimal("0")
            )
            day_cost = commissions + stamp_duty + slippage_cost
            cumulative_cost += day_cost
            if stale_marks:
                stale_days += 1
            nav_rows.append(
                (
                    run_id, trade_date, trade_date, nav / INITIAL_CAPITAL,
                    benchmark_nav, daily_return, benchmark_return, active_return,
                    drawdown, cash / nav, len(holdings), turnover, day_cost,
                    "stale_mark" if stale_marks else "complete",
                )
            )
            for code, position in holdings.items():
                position_rows.append(
                    (
                        run_id, trade_date, code, position.acquired_trade_date,
                        position.units, position.last_hfq_close, values[code],
                        values[code] / nav,
                        "stale_carried" if code not in mark_prices else "observed",
                    )
                )
            if daily_return is not None:
                daily_returns.append(float(daily_return))
            if benchmark_return is not None:
                benchmark_daily.append(float(benchmark_return))
            drawdowns.append(float(drawdown))
            turnover_values.append(float(turnover))
            previous_nav = nav
            _ = opening_cash, executed_today, rejected_today

        if len(nav_rows) < 60 or not holdings:
            raise ShortBacktestError("短期基线未形成足够逐日净值或有效持仓")
        self._flush(connection, nav_rows, position_rows, order_rows)
        metrics = self._performance(
            daily_returns,
            benchmark_daily,
            drawdowns,
            turnover_values,
            nav / INITIAL_CAPITAL,
            benchmark_nav,
            cumulative_cost,
            rejection_count,
            len(order_rows),
        )
        connection.execute(
            """
            insert into backtest_performance_metric(
                run_id, metric_scope, scope_label, period_start, period_end,
                observation_days, total_return, annualized_return,
                annualized_volatility, sharpe_ratio, maximum_drawdown,
                benchmark_return, active_return, tracking_error,
                information_ratio, positive_day_ratio, turnover,
                transaction_cost_cny, rejected_order_ratio
            ) values (
                %s, 'full', 'FULL', %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                run_id, run["evaluation_start"], run["evaluation_end"],
                len(nav_rows), metrics["total_return"],
                metrics["annualized_return"], metrics["annualized_volatility"],
                metrics["sharpe_ratio"], metrics["maximum_drawdown"],
                metrics["benchmark_return"], metrics["active_return"],
                metrics["tracking_error"], metrics["information_ratio"],
                metrics["positive_day_ratio"], metrics["turnover"],
                cumulative_cost, metrics["rejected_order_ratio"],
            ),
        )
        elapsed_ms = int((monotonic() - started) * 1000)
        run_metrics = {
            **{
                key: str(value) if isinstance(value, Decimal) else value
                for key, value in metrics.items()
            },
            "runtime_ms": elapsed_ms,
            "stale_mark_day_count": stale_days,
            "position_ledger": "economic_units_hfq_research_only",
            "broker_share_claim": False,
            "automatic_execution": False,
            "portfolio_selection_rule": configuration.get(
                "portfolio_selection_rule", "top_n_full_refresh"
            ),
        }
        governance = (
            "evidence_ready"
            if identity_breaks == 0 and len(nav_rows) >= 60
            else "rejected"
        )
        connection.execute(
            """
            update backtest_run
            set status='succeeded', governance_status=%s,
                signal_row_count=%s, order_row_count=%s,
                position_row_count=%s, nav_row_count=%s,
                rejection_row_count=%s, point_in_time_violation_count=0,
                accounting_identity_break_count=%s, metrics=%s,
                heartbeat_at=clock_timestamp(),
                completed_at=clock_timestamp()
            where id=%s
            """,
            (
                governance, signal_rows, len(order_rows), len(position_rows),
                len(nav_rows), rejection_count, identity_breaks,
                Jsonb(run_metrics), run_id,
            ),
        )
        return {
            "run_id": str(run_id),
            "status": "succeeded",
            "governance_status": governance,
            "nav_rows": len(nav_rows),
            "order_rows": len(order_rows),
            "position_rows": len(position_rows),
            "rejection_count": rejection_count,
            "identity_breaks": identity_breaks,
            "runtime_ms": elapsed_ms,
            "metrics": run_metrics,
        }

    @staticmethod
    def _validate_rebalance_contract(
        run: dict[str, Any],
        configuration: dict[str, Any],
        *,
        horizon_profile: str,
        target_size: int,
        rebalance_days: int,
        baseline_rebalance_days: int,
    ) -> None:
        experiment_code = configuration.get("portfolio_experiment_code")
        if experiment_code is None:
            if rebalance_days != baseline_rebalance_days:
                raise ShortBacktestError("调仓周期与冻结策略周期契约不一致")
            return
        if experiment_code != PORT_HORIZON_EXPERIMENT_CODE:
            raise ShortBacktestError("未知组合周期实验")
        if not (
            horizon_profile == "medium"
            and run.get("signal_source") == "lightgbm_lambdarank"
            and run.get("source_algorithm_code") == "lightgbm_lambdarank"
            and target_size == 30
            and int(configuration.get("holding_trade_days") or 0) == 20
            and baseline_rebalance_days == 10
            and rebalance_days == 20
            and configuration.get("portfolio_selection_rule", "top_n_full_refresh")
            == "top_n_full_refresh"
            and configuration.get("only_changed_variable")
            == "rebalance_trade_days_10_to_20"
            and configuration.get("automatic_execution") is False
            and configuration.get("live_trading_enabled") is False
        ):
            raise ShortBacktestError(
                "PORT-HORIZON-R1只允许冻结V1.4 Top30并把调仓周期10日改为20日"
            )

    @staticmethod
    def _desired_codes(
        candidates: list[dict[str, Any]],
        holdings: dict[str, Position],
        configuration: dict[str, Any],
    ) -> set[str]:
        target_size = int(configuration.get("target_size", TARGET_SIZE))
        ranked_codes = [str(item["ts_code"]) for item in candidates]
        selection_rule = str(
            configuration.get("portfolio_selection_rule", "top_n_full_refresh")
        )
        if selection_rule == "top_n_full_refresh":
            return set(ranked_codes[:target_size])
        supported_buffer_rules = {
            "turn_r1_top20_entry_top40_retain_max4",
            "turn_r1b_top20_entry_top40_retain_forced_exit",
            "turn_m1_top30_entry_top60_retain_forced_exit",
        }
        if selection_rule not in supported_buffer_rules:
            raise ShortBacktestError(f"未知短期组合形成规则：{selection_rule}")

        entry_rank = int(configuration.get("entry_rank_lte", target_size))
        retention_rank = int(configuration.get("retain_rank_lte", 40))
        if entry_rank != target_size or retention_rank < entry_rank:
            raise ShortBacktestError("换手缓冲进入或保留排名配置不合法")
        if not holdings:
            return set(ranked_codes[:target_size])

        ranks = {code: index for index, code in enumerate(ranked_codes, start=1)}
        current = set(holdings)
        outside_buffer = sorted(
            (code for code in current if ranks.get(code, MAX_CANDIDATES + 1) > retention_rank),
            key=lambda code: (-ranks.get(code, MAX_CANDIDATES + 1), code),
        )
        if selection_rule == "turn_r1_top20_entry_top40_retain_max4":
            max_replacements = int(
                configuration.get("maximum_replacements_per_rebalance", 4)
            )
            if not 1 <= max_replacements <= target_size:
                raise ShortBacktestError("TURN-R1单次替换上限不合法")
            replacements = set(outside_buffer[:max_replacements])
        else:
            if configuration.get("maximum_replacements_per_rebalance") is not None:
                raise ShortBacktestError("换手缓冲候选禁止使用固定替换只数限制越界退出")
            if configuration.get("force_exit_rank_gt") != retention_rank:
                raise ShortBacktestError("换手缓冲越界退出线必须与保留线一致")
            replacements = set(outside_buffer)
        desired = current - replacements
        for code in ranked_codes[:entry_rank]:
            if len(desired) >= target_size:
                break
            desired.add(code)
        for code in ranked_codes:
            if len(desired) >= target_size:
                break
            desired.add(code)
        return desired

    @staticmethod
    def _attach_candidate_betas(
        connection: Any,
        tradeability_run_id: UUID,
        signal_date: date,
        candidates: list[dict[str, Any]],
        configuration: dict[str, Any],
    ) -> list[dict[str, Any]]:
        lookback = int(configuration.get("beta_lookback_trade_days", 60))
        minimum_observations = int(
            configuration.get("beta_minimum_observations", 40)
        )
        pool_size = int(configuration.get("beta_candidate_pool_size", 60))
        if not 20 <= minimum_observations <= lookback <= 252:
            raise ShortBacktestError("PORT-BETA-R1 Beta观察窗口配置不合法")
        if not 30 <= pool_size <= 100 or len(candidates) < pool_size:
            raise ShortBacktestError("PORT-BETA-R1 Top60候选证据不完整")
        pool_codes = [str(item["ts_code"]) for item in candidates[:pool_size]]
        beta_by_code, observation_by_code = (
            ShortBacktestService._candidate_beta_evidence(
                connection,
                signal_date,
                pool_codes,
                lookback=lookback,
                minimum_observations=minimum_observations,
            )
        )
        enriched: list[dict[str, Any]] = []
        for rank, item in enumerate(candidates, start=1):
            enriched_item = dict(item)
            evidence = beta_by_code.get(str(item["ts_code"]))
            if evidence is not None:
                enriched_item["beta_60"] = evidence[0]
                enriched_item["beta_observations"] = evidence[1]
            else:
                enriched_item["beta_observations"] = observation_by_code.get(
                    str(item["ts_code"]), 0
                )
            enriched_item["universe_rank"] = rank
            enriched.append(enriched_item)
        return enriched

    @staticmethod
    def _candidate_beta_evidence(
        connection: Any,
        signal_date: date,
        codes: list[str],
        *,
        lookback: int = 60,
        minimum_observations: int = 40,
    ) -> tuple[dict[str, tuple[Decimal, int]], dict[str, int]]:
        """Return PIT beta evidence without changing scores, ranks or membership."""
        if not 20 <= minimum_observations <= lookback <= 252:
            raise ShortBacktestError("Beta观察窗口配置不合法")
        if not codes:
            return {}, {}
        rows = connection.execute(
            """
            with open_days as (
                select cal_date
                from trade_calendar
                where exchange='SSE' and is_open=true and cal_date<=%s
                order by cal_date desc
                limit %s
            ), benchmark as (
                select bar.trade_date,
                       avg((bar.close/nullif(bar.pre_close, 0)-1)::double precision)
                           as benchmark_return
                from daily_bar bar
                join open_days day on day.cal_date=bar.trade_date
                join security_master security on security.ts_code=bar.ts_code
                where security.asset_class='stock'
                  and security.exchange in ('SSE', 'SZSE', 'BSE')
                  and security.list_date<=bar.trade_date
                  and (
                      security.delist_date is null
                      or security.delist_date>=bar.trade_date
                  )
                  and bar.pre_close>0
                  and bar.quality_status='valid'
                group by bar.trade_date
            ), observations as (
                select bar.ts_code,
                       (bar.close/nullif(bar.pre_close, 0)-1)::double precision
                           as security_return,
                       benchmark.benchmark_return
                from daily_bar bar
                join open_days day on day.cal_date=bar.trade_date
                join benchmark on benchmark.trade_date=bar.trade_date
                where bar.ts_code=any(%s)
                  and bar.pre_close>0
                  and bar.quality_status='valid'
            )
            select ts_code,
                   count(*)::integer as observation_count,
                   regr_slope(security_return, benchmark_return) as beta_60
            from observations
            group by ts_code
            """,
            (
                signal_date,
                lookback,
                codes,
            ),
        ).fetchall()
        beta_by_code = {
            str(row["ts_code"]): (
                Decimal(str(row["beta_60"])),
                int(row["observation_count"]),
            )
            for row in rows
            if row["beta_60"] is not None
            and int(row["observation_count"]) >= minimum_observations
        }
        observation_by_code = {
            str(row["ts_code"]): int(row["observation_count"]) for row in rows
        }
        return beta_by_code, observation_by_code

    @staticmethod
    def _beta_constrained_codes(
        candidates: list[dict[str, Any]],
        configuration: dict[str, Any],
    ) -> tuple[set[str], dict[str, Any]]:
        target_size = int(configuration.get("target_size", TARGET_SIZE))
        pool_size = int(configuration.get("beta_candidate_pool_size", 60))
        beta_floor = Decimal(str(configuration.get("portfolio_beta_floor", "0.80")))
        pool = candidates[:pool_size]
        if target_size != 30 or len(pool) < pool_size:
            raise ShortBacktestError("PORT-BETA-R1仅支持中期Top30/Top60预注册口径")
        baseline = pool[:target_size]
        selected = list(baseline)
        baseline_beta = (
            sum(
                (Decimal(str(item["beta_60"])) for item in selected), Decimal("0")
            )
            / Decimal(target_size)
            if all(item.get("beta_60") is not None for item in selected)
            else None
        )
        replacements: list[dict[str, Any]] = []
        missing_selected = [item for item in selected if item.get("beta_60") is None]
        evidence_reserves = sorted(
            (item for item in pool[target_size:] if item.get("beta_60") is not None),
            key=lambda item: (
                -Decimal(str(item["beta_60"])),
                int(item["universe_rank"]),
            ),
        )
        for outgoing in missing_selected:
            if not evidence_reserves:
                raise ShortBacktestError("PORT-BETA-R1 Top60 Beta证据不足以形成Top30")
            incoming = evidence_reserves.pop(0)
            selected.remove(outgoing)
            selected.append(incoming)
            replacements.append(
                {
                    "reason": "beta_evidence_missing",
                    "outgoing_code": str(outgoing["ts_code"]),
                    "outgoing_rank": int(outgoing["universe_rank"]),
                    "outgoing_beta": None,
                    "outgoing_observations": int(
                        outgoing.get("beta_observations") or 0
                    ),
                    "incoming_code": str(incoming["ts_code"]),
                    "incoming_rank": int(incoming["universe_rank"]),
                    "incoming_beta": str(incoming["beta_60"]),
                }
            )
        candidate_beta = sum(
            (Decimal(str(item["beta_60"])) for item in selected), Decimal("0")
        ) / Decimal(target_size)
        if candidate_beta < beta_floor:
            removable = sorted(
                selected,
                key=lambda item: (
                    Decimal(str(item["beta_60"])),
                    -int(item["universe_rank"]),
                ),
            )
            reserves = sorted(
                (
                    item
                    for item in pool[target_size:]
                    if item.get("beta_60") is not None and item not in selected
                ),
                key=lambda item: (
                    -Decimal(str(item["beta_60"])),
                    int(item["universe_rank"]),
                ),
            )
            for outgoing, incoming in zip(removable, reserves, strict=False):
                outgoing_beta = Decimal(str(outgoing["beta_60"]))
                incoming_beta = Decimal(str(incoming["beta_60"]))
                if incoming_beta <= outgoing_beta:
                    break
                selected.remove(outgoing)
                selected.append(incoming)
                replacements.append(
                    {
                        "reason": "portfolio_beta_floor",
                        "outgoing_code": str(outgoing["ts_code"]),
                        "outgoing_rank": int(outgoing["universe_rank"]),
                        "outgoing_beta": str(outgoing_beta),
                        "incoming_code": str(incoming["ts_code"]),
                        "incoming_rank": int(incoming["universe_rank"]),
                        "incoming_beta": str(incoming_beta),
                    }
                )
                candidate_beta = sum(
                    (Decimal(str(item["beta_60"])) for item in selected),
                    Decimal("0"),
                ) / Decimal(target_size)
                if candidate_beta >= beta_floor:
                    break

        selected = sorted(selected, key=lambda item: int(item["universe_rank"]))
        selected_codes = [str(item["ts_code"]) for item in selected]
        audit = {
            "lookback_trade_days": int(
                configuration.get("beta_lookback_trade_days", 60)
            ),
            "minimum_observations": int(
                configuration.get("beta_minimum_observations", 40)
            ),
            "candidate_pool_size": pool_size,
            "evidence_security_count": sum(
                1 for item in pool if item.get("beta_60") is not None
            ),
            "baseline_portfolio_beta": baseline_beta,
            "candidate_portfolio_beta": candidate_beta,
            "beta_floor": beta_floor,
            "replacement_count": len(replacements),
            "constraint_satisfied": candidate_beta >= beta_floor,
            "selected_codes": selected_codes,
            "replacement_pairs": replacements,
        }
        return set(selected_codes), audit

    @staticmethod
    def _beta_soft_adjusted_codes(
        candidates: list[dict[str, Any]],
        configuration: dict[str, Any],
    ) -> tuple[set[str], dict[str, Any]]:
        """Apply one preregistered Beta blend without mutating model scores or ranks."""
        target_size = int(configuration.get("target_size", TARGET_SIZE))
        pool_size = int(configuration.get("beta_candidate_pool_size", 60))
        blend_weight = Decimal(str(configuration.get("beta_blend_weight", "0.10")))
        if target_size != 30 or pool_size != 60 or len(candidates) < pool_size:
            raise ShortBacktestError("PORT-BETA-SOFT-R1仅支持中期Top30/Top60预注册口径")
        if blend_weight != Decimal("0.10"):
            raise ShortBacktestError("PORT-BETA-SOFT-R1固定Beta权重必须为10%")

        pool = candidates[:pool_size]
        complete = [item for item in pool if item.get("beta_60") is not None]
        if len(complete) < target_size:
            raise ShortBacktestError("PORT-BETA-SOFT-R1 Top60有效Beta证据不足30只")
        complete_count = len(complete)

        beta_percentiles: dict[str, Decimal] = {}
        for item in complete:
            beta = Decimal(str(item["beta_60"]))
            lower = sum(
                1 for peer in complete if Decimal(str(peer["beta_60"])) < beta
            )
            equal = sum(
                1 for peer in complete if Decimal(str(peer["beta_60"])) == beta
            )
            beta_percentiles[str(item["ts_code"])] = (
                Decimal(lower) + (Decimal(equal - 1) / Decimal("2"))
            ) / Decimal(max(1, complete_count - 1))

        evidence: list[dict[str, Any]] = []
        for original_rank, item in enumerate(pool, start=1):
            model_percentile = Decimal(pool_size - original_rank) / Decimal(
                pool_size - 1
            )
            beta_percentile = beta_percentiles.get(str(item["ts_code"]))
            adjusted_score = (
                model_percentile
                if beta_percentile is None
                else (Decimal("1") - blend_weight) * model_percentile
                + blend_weight * beta_percentile
            )
            evidence.append(
                {
                    **item,
                    "original_rank": original_rank,
                    "model_percentile": model_percentile,
                    "beta_percentile": beta_percentile,
                    "adjusted_score": adjusted_score,
                }
            )
        adjusted = sorted(
            evidence,
            key=lambda item: (
                -Decimal(str(item["adjusted_score"])),
                int(item["original_rank"]),
            ),
        )
        for adjusted_rank, item in enumerate(adjusted, start=1):
            item["adjusted_rank"] = adjusted_rank

        baseline = pool[:target_size]
        selected = adjusted[:target_size]

        def portfolio_beta(items: list[dict[str, Any]]) -> Decimal | None:
            if any(item.get("beta_60") is None for item in items):
                return None
            return sum(
                (Decimal(str(item["beta_60"])) for item in items), Decimal("0")
            ) / Decimal(target_size)

        baseline_codes = {str(item["ts_code"]) for item in baseline}
        selected_codes = {str(item["ts_code"]) for item in selected}
        audit_rows = [
            {
                "ts_code": str(item["ts_code"]),
                "original_rank": int(item["original_rank"]),
                "adjusted_rank": int(item["adjusted_rank"]),
                "beta_60": (
                    str(item["beta_60"]) if item.get("beta_60") is not None else None
                ),
                "beta_observations": int(item.get("beta_observations") or 0),
                "model_percentile": str(item["model_percentile"]),
                "beta_percentile": (
                    str(item["beta_percentile"])
                    if item["beta_percentile"] is not None
                    else None
                ),
                "adjusted_score": str(item["adjusted_score"]),
                "selected": str(item["ts_code"]) in selected_codes,
            }
            for item in sorted(evidence, key=lambda item: int(item["original_rank"]))
        ]
        return selected_codes, {
            "lookback_trade_days": int(
                configuration.get("beta_lookback_trade_days", 60)
            ),
            "minimum_observations": int(
                configuration.get("beta_minimum_observations", 40)
            ),
            "candidate_pool_size": pool_size,
            "target_size": target_size,
            "beta_blend_weight": blend_weight,
            "evidence_security_count": complete_count,
            "baseline_portfolio_beta": portfolio_beta(baseline),
            "adjusted_portfolio_beta": portfolio_beta(selected),
            "overlap_count": len(baseline_codes & selected_codes),
            "replacement_count": target_size - len(baseline_codes & selected_codes),
            "selected_codes": sorted(selected_codes),
            "rank_evidence": audit_rows,
        }

    @staticmethod
    def _record_beta_soft_adjustment_audit(
        connection: Any,
        run_id: UUID,
        signal_date: date,
        execution_date: date,
        audit: dict[str, Any],
    ) -> None:
        connection.execute(
            """
            insert into backtest_beta_soft_adjustment_audit(
                run_id, signal_trade_date, execution_trade_date,
                lookback_trade_days, minimum_observations,
                candidate_pool_size, target_size, beta_blend_weight,
                evidence_security_count, baseline_portfolio_beta,
                adjusted_portfolio_beta, overlap_count, replacement_count,
                selected_codes, rank_evidence, known_at
            ) values (
                %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                run_id,
                signal_date,
                execution_date,
                audit["lookback_trade_days"],
                audit["minimum_observations"],
                audit["candidate_pool_size"],
                audit["target_size"],
                audit["beta_blend_weight"],
                audit["evidence_security_count"],
                audit["baseline_portfolio_beta"],
                audit["adjusted_portfolio_beta"],
                audit["overlap_count"],
                audit["replacement_count"],
                Jsonb(audit["selected_codes"]),
                Jsonb(audit["rank_evidence"]),
                datetime.combine(signal_date, time(15, 1), tzinfo=SHANGHAI),
            ),
        )

    @staticmethod
    def _record_beta_constraint_audit(
        connection: Any,
        run_id: UUID,
        signal_date: date,
        execution_date: date,
        audit: dict[str, Any],
    ) -> None:
        connection.execute(
            """
            insert into backtest_beta_constraint_audit(
                run_id, signal_trade_date, execution_trade_date,
                lookback_trade_days, minimum_observations,
                candidate_pool_size, evidence_security_count,
                baseline_portfolio_beta, candidate_portfolio_beta, beta_floor,
                replacement_count, constraint_satisfied, selected_codes,
                replacement_pairs, known_at
            ) values (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                run_id,
                signal_date,
                execution_date,
                audit["lookback_trade_days"],
                audit["minimum_observations"],
                audit["candidate_pool_size"],
                audit["evidence_security_count"],
                audit["baseline_portfolio_beta"],
                audit["candidate_portfolio_beta"],
                audit["beta_floor"],
                audit["replacement_count"],
                audit["constraint_satisfied"],
                Jsonb(audit["selected_codes"]),
                Jsonb(audit["replacement_pairs"]),
                datetime.combine(signal_date, time(15, 1), tzinfo=SHANGHAI),
            ),
        )

    @staticmethod
    def _validate_range(start_date: date, end_date: date) -> None:
        if start_date >= end_date:
            raise ShortBacktestError("短期基线开始日期必须早于结束日期")
        if (end_date - start_date).days > MAX_CALENDAR_DAYS:
            raise ShortBacktestError("短期基线单次范围不得超过183个自然日")

    @staticmethod
    def _check_deadline(started: float, max_runtime_seconds: float) -> None:
        if monotonic() - started >= max_runtime_seconds:
            raise ShortBacktestError(
                f"短期基线超过{max_runtime_seconds:g}秒硬时限"
            )

    @staticmethod
    def _calendar(connection: Any, start_date: date, end_date: date) -> list[date]:
        rows = connection.execute(
            """
            select cal_date
            from trade_calendar
            where exchange='SSE' and is_open=true
              and cal_date between %s and %s
            order by cal_date
            """,
            (start_date, end_date),
        ).fetchall()
        return [row["cal_date"] for row in rows]

    def _candidates(
        self,
        connection: Any,
        run: dict[str, Any],
        tradeability_run_id: UUID,
        signal_date: date,
        execution_date: date,
    ) -> list[dict[str, Any]]:
        signal_source = str(run["signal_source"])
        if signal_source == "linear_factor":
            rows = connection.execute(
                """
                select score.ts_code, score.model_score,
                       execution.can_buy_at_open,
                       execution.restriction_reasons
                from daily_linear_factor_score score
                join daily_bar signal_bar
                  on signal_bar.ts_code=score.ts_code
                 and signal_bar.trade_date=score.trade_date
                join daily_tradeability_snapshot signal
                  on signal.calculation_run_id=%s
                 and signal.ts_code=score.ts_code
                 and signal.trade_date=score.trade_date
                join daily_tradeability_snapshot execution
                  on execution.calculation_run_id=%s
                 and execution.ts_code=score.ts_code
                 and execution.trade_date=%s
                where score.calculation_run_id=%s
                  and score.trade_date=%s
                  and score.signal_available_date<=%s
                  and signal.eligible_for_research=true
                  and signal.st_status_known=true
                  and signal.price_limit_known=true
                  and signal_bar.amount>=%s
                order by score.model_score desc, score.ts_code
                limit %s
                """,
                (
                    tradeability_run_id,
                    tradeability_run_id,
                    execution_date,
                    run["source_model_run_id"],
                    signal_date,
                    execution_date,
                    MINIMUM_SIGNAL_AMOUNT,
                    MAX_CANDIDATES,
                ),
            ).fetchall()
            return cast(list[dict[str, Any]], rows)

        columns = [column for _, column in FEATURE_COLUMNS]
        selected = ", ".join(f"processed.{column}" for column in columns)
        completeness = " and ".join(
            f"processed.{column} is not null" for column in columns
        )
        rows = connection.execute(
            f"""
            select processed.ts_code, {selected},
                   execution.can_buy_at_open,
                   execution.restriction_reasons
            from daily_factor_processed processed
            join daily_bar signal_bar
              on signal_bar.ts_code=processed.ts_code
             and signal_bar.trade_date=processed.trade_date
            join daily_tradeability_snapshot signal
              on signal.calculation_run_id=%s
             and signal.ts_code=processed.ts_code
             and signal.trade_date=processed.trade_date
            join daily_tradeability_snapshot execution
              on execution.calculation_run_id=%s
             and execution.ts_code=processed.ts_code
             and execution.trade_date=%s
            where processed.trade_date=%s
              and processed.signal_available_date<=%s
              and signal.eligible_for_research=true
              and signal.st_status_known=true
              and signal.price_limit_known=true
              and signal_bar.amount>=%s
              and {completeness}
            order by processed.ts_code
            """,
            (
                tradeability_run_id,
                tradeability_run_id,
                execution_date,
                signal_date,
                execution_date,
                MINIMUM_SIGNAL_AMOUNT,
            ),
        ).fetchall()
        if len(rows) < MAX_CANDIDATES:
            return []
        artifact = connection.execute(
            """
            select artifact_format, artifact_payload, hyperparameters
            from model_research_artifact
            where run_id=%s and algorithm_code=%s
              and lifecycle_status='research_candidate'
            """,
            (run["source_research_model_run_id"], signal_source),
        ).fetchone()
        if artifact is None:
            raise ShortBacktestError("挑战模型制品在回测期间不可用")
        features = np.asarray(
            [[float(row[column]) for column in columns] for row in rows],
            dtype=np.float64,
        )
        scores = ModelResearchService._predict_artifact(dict(artifact), features)
        ranked = sorted(
            (
                {
                    "ts_code": row["ts_code"],
                    "model_score": float(score),
                    "can_buy_at_open": row["can_buy_at_open"],
                    "restriction_reasons": row["restriction_reasons"],
                }
                for row, score in zip(rows, scores, strict=True)
            ),
            key=lambda item: (-float(item["model_score"]), str(item["ts_code"])),
        )
        return ranked[:MAX_CANDIDATES]

    @staticmethod
    def _record_signal_candidates(
        connection: Any,
        run_id: UUID,
        signal_date: date,
        execution_date: date,
        candidates: list[dict[str, Any]],
        desired: set[str],
        signal_source: str,
    ) -> None:
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into backtest_signal_candidate(
                    run_id, signal_trade_date, execution_trade_date,
                    ts_code, universe_rank, model_score,
                    selected_for_target, signal_source, known_at
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        run_id,
                        signal_date,
                        execution_date,
                        item["ts_code"],
                        rank,
                        item["model_score"],
                        str(item["ts_code"]) in desired,
                        signal_source,
                        ShortBacktestService._known_at(execution_date),
                    )
                    for rank, item in enumerate(candidates, start=1)
                ],
            )

    @staticmethod
    def _prices(
        connection: Any, trade_date: date, codes: set[str]
    ) -> dict[str, dict[str, Any]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select bar.ts_code, bar.open*factor.adj_factor as hfq_open,
                   bar.close*factor.adj_factor as hfq_close,
                   bar.amount
            from daily_bar bar
            join adjustment_factor factor
              on factor.ts_code=bar.ts_code
             and factor.trade_date=bar.trade_date
            where bar.trade_date=%s and bar.ts_code=any(%s)
              and bar.open>0 and bar.close>0 and bar.amount>0
            """,
            (trade_date, sorted(codes)),
        ).fetchall()
        return {str(row["ts_code"]): dict(row) for row in rows}

    @staticmethod
    def _tradeability_snapshots(
        connection: Any,
        run_id: UUID,
        trade_date: date,
        codes: set[str],
    ) -> dict[str, dict[str, Any]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select ts_code, can_buy_at_open, can_sell_at_open,
                   restriction_reasons
            from daily_tradeability_snapshot
            where calculation_run_id=%s and trade_date=%s
              and ts_code=any(%s)
            """,
            (run_id, trade_date, sorted(codes)),
        ).fetchall()
        return {str(row["ts_code"]): dict(row) for row in rows}

    @staticmethod
    def _benchmark_returns(
        connection: Any,
        tradeability_run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> dict[date, Decimal]:
        rows = connection.execute(
            """
            select snapshot.trade_date,
                   avg(bar.close/bar.pre_close-1) as daily_return
            from daily_tradeability_snapshot snapshot
            join daily_bar bar
              on bar.ts_code=snapshot.ts_code
             and bar.trade_date=snapshot.trade_date
            where snapshot.calculation_run_id=%s
              and snapshot.trade_date between %s and %s
              and snapshot.eligible_for_research=true
              and bar.pre_close>0
            group by snapshot.trade_date
            order by snapshot.trade_date
            """,
            (tradeability_run_id, start_date, end_date),
        ).fetchall()
        return {
            row["trade_date"]: Decimal(row["daily_return"])
            for row in rows
            if row["daily_return"] is not None
        }

    @staticmethod
    def _known_at(trade_date: date) -> datetime:
        return datetime.combine(trade_date, time(9, 31), tzinfo=SHANGHAI)

    @staticmethod
    def _commission(gross: Decimal) -> Decimal:
        if gross <= 0:
            return Decimal("0")
        return _money(max(MINIMUM_COMMISSION, gross * COMMISSION_RATE))

    @staticmethod
    def _performance(
        returns: list[float],
        benchmark: list[float],
        drawdowns: list[float],
        turnovers: list[float],
        final_unit_nav: Decimal,
        benchmark_nav: Decimal,
        cumulative_cost: Decimal,
        rejection_count: int,
        order_count: int,
    ) -> dict[str, Decimal | None]:
        observation_days = len(returns)
        mean_return = fmean(returns) if returns else 0.0
        volatility = stdev(returns) * sqrt(252) if len(returns) >= 2 else None
        sharpe = (
            mean_return / stdev(returns) * sqrt(252)
            if len(returns) >= 2 and stdev(returns) > 0
            else None
        )
        total_return = float(final_unit_nav - Decimal("1"))
        annualized = (
            float(final_unit_nav) ** (252 / observation_days) - 1
            if observation_days > 0 and final_unit_nav > 0
            else None
        )
        aligned = min(len(returns), len(benchmark))
        active_series = [
            returns[index] - benchmark[index] for index in range(aligned)
        ]
        tracking = (
            stdev(active_series) * sqrt(252) if len(active_series) >= 2 else None
        )
        information = (
            fmean(active_series) / stdev(active_series) * sqrt(252)
            if len(active_series) >= 2 and stdev(active_series) > 0
            else None
        )
        return {
            "total_return": _decimal_metric(total_return),
            "annualized_return": _decimal_metric(annualized),
            "annualized_volatility": _decimal_metric(volatility),
            "sharpe_ratio": _decimal_metric(sharpe),
            "maximum_drawdown": _decimal_metric(min(drawdowns) if drawdowns else None),
            "benchmark_return": benchmark_nav - Decimal("1"),
            "active_return": (final_unit_nav - Decimal("1"))
            - (benchmark_nav - Decimal("1")),
            "tracking_error": _decimal_metric(tracking),
            "information_ratio": _decimal_metric(information),
            "positive_day_ratio": _decimal_metric(
                sum(value > 0 for value in returns) / len(returns) if returns else None
            ),
            "turnover": _decimal_metric(sum(turnovers)),
            "transaction_cost_cny": cumulative_cost,
            "rejected_order_ratio": _decimal_metric(
                rejection_count / order_count if order_count else 0.0
            ),
        }

    @staticmethod
    def _flush(
        connection: Any,
        nav_rows: list[tuple[Any, ...]],
        position_rows: list[tuple[Any, ...]],
        order_rows: list[tuple[Any, ...]],
    ) -> None:
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                insert into backtest_nav_daily(
                    run_id, trade_date, available_date, unit_nav,
                    benchmark_unit_nav, daily_return, benchmark_daily_return,
                    active_return, drawdown, cash_weight, position_count,
                    turnover, transaction_cost_cny, valuation_status
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                nav_rows,
            )
            cursor.executemany(
                """
                insert into backtest_position_daily(
                    run_id, trade_date, ts_code, acquired_trade_date,
                    economic_units, hfq_close_used, market_value_cny,
                    portfolio_weight, mark_status
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                position_rows,
            )
            cursor.executemany(
                """
                insert into backtest_order_audit(
                    run_id, trade_date, sequence_number, ts_code, side,
                    signal_trade_date, acquired_trade_date,
                    requested_share_quantity, executed_share_quantity,
                    execution_price, gross_amount_cny, commission_cny,
                    stamp_duty_cny, slippage_cny, execution_status,
                    restriction_reasons, known_at
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s
                )
                """,
                order_rows,
            )

    @staticmethod
    def _clear_evidence(connection: Any, run_id: UUID) -> None:
        for table in (
            "backtest_beta_constraint_audit",
            "backtest_order_audit",
        ):
            existing = connection.execute(
                f"select exists(select 1 from {table} where run_id=%s) as exists",
                (run_id,),
            ).fetchone()
            if existing and bool(existing["exists"]):
                raise RuntimeError(
                    f"回测运行{run_id}已存在只追加证据{table}，禁止覆盖；请新建运行"
                )
        for table in (
            "backtest_signal_candidate",
            "backtest_position_daily",
            "backtest_nav_daily",
            "backtest_performance_metric",
        ):
            connection.execute(f"delete from {table} where run_id=%s", (run_id,))

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                apply_migrations(connection)
                connection.execute(
                    """
                    update backtest_run
                    set status='failed', governance_status='draft',
                        error_summary=%s, heartbeat_at=clock_timestamp(),
                        completed_at=clock_timestamp()
                    where id=%s and status in ('prepared', 'running')
                    """,
                    (str(exc)[:1000], run_id),
                )
                connection.commit()
        except Exception:
            return
