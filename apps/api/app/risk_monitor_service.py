from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, cast
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-forward-risk-monitor-v1.7.0"
LOCK_NAME = "jiuzhang_forward_risk_monitor_v17"
CENT = Decimal("0.01")
Q12 = Decimal("0.000000000001")
ZERO = Decimal("0")
ANNUALIZATION = Decimal("252").sqrt()
FACTOR_FIELDS = (
    "momentum_20_standardized",
    "reversal_5_standardized",
    "volatility_20_standardized",
    "liquidity_20_standardized",
    "size_log_mv_standardized",
)


class RiskMonitorError(RuntimeError):
    """Raised when the frozen forward-risk monitor cannot run safely."""


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _q12(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Q12, rounding=ROUND_HALF_UP)


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def _sample_std(values: list[Decimal]) -> Decimal | None:
    if len(values) < 2:
        return None
    mean = sum(values, ZERO) / Decimal(len(values))
    variance = sum((value - mean) ** 2 for value in values) / Decimal(len(values) - 1)
    return variance.sqrt()


def _beta(
    portfolio_returns: list[Decimal],
    benchmark_returns: list[Decimal],
) -> Decimal | None:
    if len(portfolio_returns) < 2 or len(portfolio_returns) != len(benchmark_returns):
        return None
    count = Decimal(len(portfolio_returns))
    portfolio_mean = sum(portfolio_returns, ZERO) / count
    benchmark_mean = sum(benchmark_returns, ZERO) / count
    covariance = sum(
        (portfolio - portfolio_mean) * (benchmark - benchmark_mean)
        for portfolio, benchmark in zip(portfolio_returns, benchmark_returns, strict=True)
    ) / Decimal(len(portfolio_returns) - 1)
    benchmark_variance = sum(
        (benchmark - benchmark_mean) ** 2 for benchmark in benchmark_returns
    ) / Decimal(len(benchmark_returns) - 1)
    if benchmark_variance == 0:
        return None
    return covariance / benchmark_variance


@dataclass(frozen=True)
class RiskMonitorConfig:
    volatility_20_threshold: Decimal = Decimal("0.30")
    tracking_error_60_threshold: Decimal = Decimal("0.25")
    beta_lower_threshold: Decimal = Decimal("0.70")
    beta_upper_threshold: Decimal = Decimal("1.30")
    drawdown_threshold: Decimal = Decimal("-0.20")
    maximum_security_weight_threshold: Decimal = Decimal("0.05")
    top10_weight_threshold: Decimal = Decimal("0.20")
    cash_weight_threshold: Decimal = Decimal("0.25")
    factor_coverage_threshold: Decimal = Decimal("0.95")
    absolute_factor_exposure_threshold: Decimal = Decimal("0.50")

    def validate(self) -> None:
        expected = (
            self.volatility_20_threshold == Decimal("0.30")
            and self.tracking_error_60_threshold == Decimal("0.25")
            and self.beta_lower_threshold == Decimal("0.70")
            and self.beta_upper_threshold == Decimal("1.30")
            and self.drawdown_threshold == Decimal("-0.20")
            and self.maximum_security_weight_threshold == Decimal("0.05")
            and self.top10_weight_threshold == Decimal("0.20")
            and self.cash_weight_threshold == Decimal("0.25")
            and self.factor_coverage_threshold == Decimal("0.95")
            and self.absolute_factor_exposure_threshold == Decimal("0.50")
        )
        if not expected:
            raise RiskMonitorError("V1.7只允许使用预注册的风险告警阈值")


class RiskMonitorService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: RiskMonitorConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise RiskMonitorError("已有V1.7风险监控正在运行")
            try:
                connection.execute(
                    """
                    update risk_monitor_run
                    set status='failed',
                        governance_status='draft',
                        stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                base = connection.execute(
                    """
                    with recursive latest as (
                        select *
                        from broker_execution_run
                        where status='succeeded'
                          and governance_status='scenario_ready'
                          and readiness_passed=true
                        order by completed_at desc
                        limit 1
                    ),
                    lineage as (
                        select id, parent_broker_run_id, evaluation_start,
                            evaluation_end, opening_snapshot_date
                        from latest
                        union all
                        select parent.id, parent.parent_broker_run_id,
                            parent.evaluation_start, parent.evaluation_end,
                            parent.opening_snapshot_date
                        from broker_execution_run parent
                        join lineage child
                          on parent.id=child.parent_broker_run_id
                    )
                    select
                        latest.id,
                        min(lineage.evaluation_start) as evaluation_start,
                        latest.evaluation_end,
                        coalesce(
                            (
                                select coalesce(
                                    root.opening_snapshot_date,
                                    root.evaluation_end
                                )
                                from lineage root
                                where root.parent_broker_run_id is null
                                limit 1
                            ),
                            latest.evaluation_end
                        ) as forward_boundary_date
                    from latest
                    cross join lineage
                    group by
                        latest.id,
                        latest.evaluation_end,
                        latest.opening_snapshot_date
                    """
                ).fetchone()
                if base is None:
                    raise RiskMonitorError("没有可绑定的V1.6 scenario_ready参考账户")
                latest_market = connection.execute(
                    """
                    select max(trade_date) as latest_date
                    from daily_factor_snapshot
                    where quality_status='valid'
                    """
                ).fetchone()
                market_latest_date = (
                    latest_market["latest_date"] if latest_market is not None else None
                )
                connection.execute(
                    """
                    insert into risk_monitor_run(
                        id, base_broker_run_id, model_version,
                        status, governance_status, stage, progress_percent,
                        evaluation_start, evaluation_end,
                        forward_boundary_date, market_data_latest_date,
                        configuration
                    )
                    values (
                        %s, %s, %s, 'running', 'draft', 'prepared', 0,
                        %s, %s, %s, %s,
                        jsonb_build_object(
                            'model_parameter_change', false,
                            'lightgbm_upgrade', false,
                            'historical_relabel_as_forward_forbidden', true,
                            'industry_attribution_enabled', false,
                            'industry_reason',
                                'no_point_in_time_industry_observation',
                            'official_benchmark_enabled', false,
                            'benchmark_proxy',
                                'equal_weight_valid_daily_factor_universe',
                            'benchmark_proxy_official_index_claim', false,
                            'active_residual_alpha_claim', false,
                            'rolling_windows', jsonb_build_array(20, 60),
                            'annualization_days', 252,
                            'volatility_20_threshold', 0.30,
                            'tracking_error_60_threshold', 0.25,
                            'beta_lower_threshold', 0.70,
                            'beta_upper_threshold', 1.30,
                            'drawdown_threshold', -0.20,
                            'maximum_security_weight_threshold', 0.05,
                            'top10_weight_threshold', 0.20,
                            'cash_weight_threshold', 0.25,
                            'factor_coverage_threshold', 0.95,
                            'absolute_factor_exposure_threshold', 0.50,
                            'automatic_trading_enabled', false
                        )
                    )
                    """,
                    (
                        run_id,
                        base["id"],
                        MODEL_VERSION,
                        base["evaluation_start"],
                        base["evaluation_end"],
                        base["forward_boundary_date"],
                        market_latest_date,
                    ),
                )
                connection.commit()
            finally:
                connection.execute("select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,))
        return run_id

    def run(self, run_id: UUID, config: RiskMonitorConfig) -> None:
        config.validate()
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout = '60s'")
                connection.execute("select pg_advisory_lock(hashtext(%s))", (LOCK_NAME,))
                try:
                    run = connection.execute(
                        """
                        select
                            base_broker_run_id, evaluation_start,
                            evaluation_end, forward_boundary_date,
                            market_data_latest_date
                        from risk_monitor_run
                        where id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise RiskMonitorError("V1.7风险监控运行不存在")
                    self._set_progress(connection, run_id, "loading_frozen_account", 5)
                    self._clear_evidence(connection, run_id)
                    account_days = self._account_days(connection, run["base_broker_run_id"])
                    if not account_days:
                        raise RiskMonitorError("V1.6账户没有逐日记录")
                    universe = self._universe_returns(
                        connection,
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    position_risk = self._position_risk(
                        connection,
                        run_id,
                        run["base_broker_run_id"],
                        [row["trade_date"] for row in account_days],
                    )
                    counts = self._build_monitor(
                        connection=connection,
                        run_id=run_id,
                        account_days=account_days,
                        universe=universe,
                        position_risk=position_risk,
                        forward_boundary=run["forward_boundary_date"],
                        config=config,
                    )
                    gap_days = self._forward_gap_days(
                        connection,
                        run["base_broker_run_id"],
                        run["forward_boundary_date"],
                        run["market_data_latest_date"],
                    )
                    ready = bool(
                        counts["daily_rows"] == len(account_days)
                        and counts["identity_breaks"] == 0
                        and counts["pit_violations"] == 0
                        and counts["missing_universe_days"] == 0
                    )
                    governance = (
                        "forward_monitoring"
                        if ready and counts["forward_days"] > 0
                        else "baseline_ready"
                        if ready
                        else "incomplete"
                    )
                    connection.execute(
                        """
                        update risk_monitor_run
                        set status='succeeded',
                            governance_status=%s,
                            stage='completed',
                            progress_percent=100,
                            historical_baseline_day_count=%s,
                            forward_observation_day_count=%s,
                            forward_lineage_gap_day_count=%s,
                            daily_row_count=%s,
                            alert_row_count=%s,
                            critical_alert_row_count=%s,
                            warning_alert_row_count=%s,
                            factor_coverage_pass_day_count=%s,
                            attribution_identity_break_count=%s,
                            point_in_time_violation_count=%s,
                            readiness_passed=%s,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            governance,
                            counts["baseline_days"],
                            counts["forward_days"],
                            gap_days,
                            counts["daily_rows"],
                            counts["alerts"],
                            counts["critical_alerts"],
                            counts["warning_alerts"],
                            counts["factor_coverage_pass_days"],
                            counts["identity_breaks"],
                            counts["pit_violations"],
                            ready,
                            run_id,
                        ),
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.execute("select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,))
                    connection.commit()
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    @staticmethod
    def _account_days(connection: Any, broker_run_id: UUID) -> list[dict[str, Any]]:
        return cast(
            list[dict[str, Any]],
            connection.execute(
                """
            with recursive lineage as (
                select id, parent_broker_run_id, 1 as depth
                from broker_execution_run
                where id=%s
                union all
                select parent.id, parent.parent_broker_run_id,
                    child.depth + 1
                from broker_execution_run parent
                join lineage child
                  on parent.id=child.parent_broker_run_id
            )
            select distinct on (daily.trade_date)
                daily.trade_date, daily.opening_cash,
                daily.dividend_cash_received, daily.buy_gross_amount,
                daily.sell_gross_amount, daily.commission_amount,
                daily.stamp_duty_amount, daily.slippage_cost,
                daily.closing_cash, daily.observable_nav,
                daily.observable_daily_return,
                daily.terminal_unresolved_count
            from broker_execution_daily daily
            join lineage on lineage.id=daily.run_id
            order by daily.trade_date, lineage.depth
            """,
                (broker_run_id,),
            ).fetchall(),
        )

    @staticmethod
    def _universe_returns(
        connection: Any, start_date: date, end_date: date
    ) -> dict[date, dict[str, Any]]:
        rows = connection.execute(
            """
            select
                trade_date,
                avg(return_1d) as equal_weight_return,
                count(return_1d) as sample_count,
                max(signal_available_date) as available_date
            from daily_factor_snapshot
            where trade_date between %s and %s
              and quality_status='valid'
              and return_1d is not null
            group by trade_date
            order by trade_date
            """,
            (start_date, end_date),
        ).fetchall()
        return {row["trade_date"]: row for row in rows}

    def _position_risk(
        self,
        connection: Any,
        run_id: UUID,
        broker_run_id: UUID,
        dates: list[date],
    ) -> dict[date, dict[str, Any]]:
        results: dict[date, dict[str, Any]] = {}
        for start in range(0, len(dates), 50):
            chunk = dates[start : start + 50]
            rows = connection.execute(
                """
                with recursive lineage as (
                    select id, parent_broker_run_id
                    from broker_execution_run
                    where id=%s
                    union all
                    select parent.id, parent.parent_broker_run_id
                    from broker_execution_run parent
                    join lineage child
                      on parent.id=child.parent_broker_run_id
                )
                select
                    position.trade_date,
                    position.observable_weight,
                    processed.signal_available_date,
                    processed.momentum_20_standardized,
                    processed.reversal_5_standardized,
                    processed.volatility_20_standardized,
                    processed.liquidity_20_standardized,
                    processed.size_log_mv_standardized
                from broker_execution_position_daily position
                left join daily_factor_processed processed
                  on processed.ts_code=position.ts_code
                 and processed.trade_date=position.trade_date
                join lineage on lineage.id=position.run_id
                where position.trade_date=any(%s)
                order by
                    position.trade_date,
                    position.observable_weight desc nulls last,
                    position.ts_code
                """,
                (broker_run_id, chunk),
            ).fetchall()
            grouped: dict[date, list[dict[str, Any]]] = {}
            for row in rows:
                grouped.setdefault(row["trade_date"], []).append(row)
            for trade_date in chunk:
                results[trade_date] = self._aggregate_positions(
                    trade_date, grouped.get(trade_date, [])
                )
            completed = min(start + len(chunk), len(dates))
            self._set_progress(
                connection,
                run_id,
                f"aggregating_position_risk:{completed}/{len(dates)}",
                min(65, 10 + round(completed / len(dates) * 55)),
            )
        return results

    @staticmethod
    def _aggregate_positions(trade_date: date, rows: list[dict[str, Any]]) -> dict[str, Any]:
        weights = [_decimal(row["observable_weight"]) or ZERO for row in rows]
        total_weight = sum(weights, ZERO)
        maximum_weight = max(weights, default=ZERO)
        top10_weight = sum(sorted(weights, reverse=True)[:10], ZERO)
        hhi = sum((weight**2 for weight in weights), ZERO)
        complete_weight = ZERO
        exposures = [ZERO for _ in FACTOR_FIELDS]
        available_date = trade_date
        for row, weight in zip(rows, weights, strict=True):
            values = [_decimal(row[field]) for field in FACTOR_FIELDS]
            if all(value is not None for value in values):
                complete_weight += weight
                for index, value in enumerate(values):
                    if value is not None:
                        exposures[index] += weight * value
                signal_date = row["signal_available_date"]
                if signal_date is not None:
                    available_date = max(available_date, signal_date)
        coverage = complete_weight / total_weight if total_weight > 0 else Decimal("1")
        normalized_exposures: list[Decimal | None] = [
            exposure / complete_weight if complete_weight > 0 else None for exposure in exposures
        ]
        return {
            "available_date": available_date,
            "maximum_weight": maximum_weight,
            "top10_weight": top10_weight,
            "hhi": hhi,
            "coverage": coverage,
            "exposures": normalized_exposures,
        }

    @staticmethod
    def _forward_gap_days(
        connection: Any,
        broker_run_id: UUID,
        boundary_date: date,
        market_latest_date: date | None,
    ) -> int:
        if market_latest_date is None or market_latest_date <= boundary_date:
            return 0
        row = connection.execute(
            """
            with recursive lineage as (
                select id, parent_broker_run_id
                from broker_execution_run
                where id=%s
                union all
                select parent.id, parent.parent_broker_run_id
                from broker_execution_run parent
                join lineage child
                  on parent.id=child.parent_broker_run_id
            )
            select count(*) as day_count
            from trade_calendar calendar
            where calendar.exchange='SSE'
              and calendar.is_open=true
              and calendar.cal_date > %s
              and calendar.cal_date <= %s
              and not exists (
                  select 1
                  from broker_execution_daily daily
                  join lineage on lineage.id=daily.run_id
                  where daily.trade_date=calendar.cal_date
              )
            """,
            (broker_run_id, boundary_date, market_latest_date),
        ).fetchone()
        return int(row["day_count"])

    def _build_monitor(
        self,
        *,
        connection: Any,
        run_id: UUID,
        account_days: list[dict[str, Any]],
        universe: dict[date, dict[str, Any]],
        position_risk: dict[date, dict[str, Any]],
        forward_boundary: date,
        config: RiskMonitorConfig,
    ) -> dict[str, int]:
        daily_rows: list[tuple[Any, ...]] = []
        alert_rows: list[tuple[Any, ...]] = []
        portfolio_history: list[Decimal] = []
        benchmark_history: list[Decimal] = []
        active_history: list[Decimal] = []
        peak_nav = ZERO
        previous_nav: Decimal | None = None
        counts = {
            "baseline_days": 0,
            "forward_days": 0,
            "daily_rows": 0,
            "alerts": 0,
            "critical_alerts": 0,
            "warning_alerts": 0,
            "factor_coverage_pass_days": 0,
            "identity_breaks": 0,
            "pit_violations": 0,
            "missing_universe_days": 0,
        }
        for index, day in enumerate(account_days, start=1):
            trade_date = day["trade_date"]
            regime = (
                "forward_observation" if trade_date > forward_boundary else "historical_baseline"
            )
            counts["forward_days" if regime == "forward_observation" else "baseline_days"] += 1
            universe_day = universe.get(trade_date)
            if universe_day is None:
                counts["missing_universe_days"] += 1
                benchmark_return = None
                sample_count = 0
                universe_available = trade_date
            else:
                benchmark_return = _decimal(universe_day["equal_weight_return"])
                sample_count = int(universe_day["sample_count"])
                universe_available = universe_day["available_date"] or trade_date
            portfolio_return = _decimal(day["observable_daily_return"])
            if portfolio_return is not None:
                portfolio_history.append(portfolio_return)
            if benchmark_return is not None:
                benchmark_history.append(benchmark_return)
            active_return = (
                portfolio_return - benchmark_return
                if portfolio_return is not None and benchmark_return is not None
                else None
            )
            if active_return is not None:
                active_history.append(active_return)

            nav = day["observable_nav"]
            peak_nav = max(peak_nav, nav)
            drawdown = nav / peak_nav - Decimal("1")
            opening_nav = previous_nav or nav
            turnover = (
                (day["buy_gross_amount"] + day["sell_gross_amount"]) / (Decimal("2") * opening_nav)
                if opening_nav > 0
                else ZERO
            )
            cash_weight = day["closing_cash"] / nav if nav > 0 else ZERO
            risk = position_risk[trade_date]
            available_date = max(
                trade_date,
                universe_available,
                risk["available_date"],
            )
            if available_date < trade_date:
                counts["pit_violations"] += 1

            volatility_20 = self._annualized_std(portfolio_history[-20:], minimum=20)
            volatility_60 = self._annualized_std(portfolio_history[-60:], minimum=60)
            tracking_error_60 = self._annualized_std(active_history[-60:], minimum=60)
            beta_60 = (
                _beta(
                    portfolio_history[-60:],
                    benchmark_history[-60:],
                )
                if len(portfolio_history) >= 60 and len(benchmark_history) >= 60
                else None
            )

            if previous_nav is None:
                net_pnl = None
                market_pnl = None
                active_residual = None
                identity_residual = ZERO
            else:
                net_pnl = _money(nav - previous_nav)
                market_pnl = _money(previous_nav * (benchmark_return or ZERO))
                active_residual = _money(
                    net_pnl
                    - market_pnl
                    - day["dividend_cash_received"]
                    + day["commission_amount"]
                    + day["stamp_duty_amount"]
                    + day["slippage_cost"]
                )
                identity_residual = _money(
                    net_pnl
                    - (
                        market_pnl
                        + active_residual
                        + day["dividend_cash_received"]
                        - day["commission_amount"]
                        - day["stamp_duty_amount"]
                        - day["slippage_cost"]
                    )
                )
            if identity_residual != 0:
                counts["identity_breaks"] += 1

            alerts = self._alerts(
                terminal_count=int(day["terminal_unresolved_count"]),
                coverage=risk["coverage"],
                drawdown=drawdown,
                volatility_20=volatility_20,
                tracking_error_60=tracking_error_60,
                beta_60=beta_60,
                maximum_weight=risk["maximum_weight"],
                top10_weight=risk["top10_weight"],
                cash_weight=cash_weight,
                exposures=risk["exposures"],
                config=config,
            )
            for code, severity, metric, actual, threshold in alerts:
                alert_rows.append(
                    (
                        run_id,
                        trade_date,
                        code,
                        severity,
                        metric,
                        actual,
                        threshold,
                        regime,
                    )
                )
                counts["alerts"] += 1
                counts["critical_alerts" if severity == "critical" else "warning_alerts"] += 1
            if risk["coverage"] >= config.factor_coverage_threshold:
                counts["factor_coverage_pass_days"] += 1
            exposures = risk["exposures"]
            daily_rows.append(
                (
                    run_id,
                    trade_date,
                    available_date,
                    regime,
                    nav,
                    _q12(portfolio_return),
                    _q12(benchmark_return),
                    sample_count,
                    _q12(active_return),
                    net_pnl,
                    market_pnl,
                    active_residual,
                    day["dividend_cash_received"],
                    -day["commission_amount"],
                    -day["stamp_duty_amount"],
                    -day["slippage_cost"],
                    identity_residual,
                    _q12(volatility_20),
                    _q12(volatility_60),
                    _q12(tracking_error_60),
                    _q12(beta_60),
                    _q12(drawdown),
                    _q12(turnover),
                    _q12(cash_weight),
                    _q12(risk["maximum_weight"]),
                    _q12(risk["top10_weight"]),
                    _q12(risk["hhi"]),
                    _q12(risk["coverage"]),
                    *(_q12(value) for value in exposures),
                    int(day["terminal_unresolved_count"]),
                    len(alerts),
                )
            )
            counts["daily_rows"] += 1
            previous_nav = nav
            if index % 100 == 0 or index == len(account_days):
                self._flush(connection, daily_rows, alert_rows)
                daily_rows.clear()
                alert_rows.clear()
                self._set_progress(
                    connection,
                    run_id,
                    f"building_risk_monitor:{index}/{len(account_days)}",
                    min(96, 68 + round(index / len(account_days) * 28)),
                )
        return counts

    @staticmethod
    def _annualized_std(values: list[Decimal], *, minimum: int) -> Decimal | None:
        if len(values) < minimum:
            return None
        standard_deviation = _sample_std(values)
        if standard_deviation is None:
            return None
        return standard_deviation * ANNUALIZATION

    @staticmethod
    def _alerts(
        *,
        terminal_count: int,
        coverage: Decimal,
        drawdown: Decimal,
        volatility_20: Decimal | None,
        tracking_error_60: Decimal | None,
        beta_60: Decimal | None,
        maximum_weight: Decimal,
        top10_weight: Decimal,
        cash_weight: Decimal,
        exposures: list[Decimal | None],
        config: RiskMonitorConfig,
    ) -> list[tuple[str, str, str, Decimal, str]]:
        alerts: list[tuple[str, str, str, Decimal, str]] = []
        if terminal_count > 0:
            alerts.append(
                (
                    "terminal_unresolved",
                    "critical",
                    "terminal_unresolved_count",
                    Decimal(terminal_count),
                    "> 0",
                )
            )
        if coverage < config.factor_coverage_threshold:
            alerts.append(
                (
                    "factor_coverage_low",
                    "critical",
                    "factor_coverage_weight",
                    coverage,
                    "< 0.95",
                )
            )
        if drawdown <= config.drawdown_threshold:
            alerts.append(
                (
                    "drawdown_20pct",
                    "critical",
                    "drawdown",
                    drawdown,
                    "<= -0.20",
                )
            )
        warning_checks = (
            (
                "volatility_20_high",
                "volatility_20_annualized",
                volatility_20,
                volatility_20 is not None and volatility_20 > config.volatility_20_threshold,
                "> 0.30",
            ),
            (
                "tracking_error_60_high",
                "tracking_error_60_annualized",
                tracking_error_60,
                tracking_error_60 is not None
                and tracking_error_60 > config.tracking_error_60_threshold,
                "> 0.25",
            ),
            (
                "beta_60_outside_band",
                "beta_60",
                beta_60,
                beta_60 is not None
                and (
                    beta_60 < config.beta_lower_threshold or beta_60 > config.beta_upper_threshold
                ),
                "< 0.70 or > 1.30",
            ),
            (
                "maximum_security_weight_high",
                "maximum_security_weight",
                maximum_weight,
                maximum_weight > config.maximum_security_weight_threshold,
                "> 0.05",
            ),
            (
                "top10_weight_high",
                "top10_weight",
                top10_weight,
                top10_weight > config.top10_weight_threshold,
                "> 0.20",
            ),
            (
                "cash_weight_high",
                "cash_weight",
                cash_weight,
                cash_weight > config.cash_weight_threshold,
                "> 0.25",
            ),
        )
        for code, metric, actual, triggered, threshold in warning_checks:
            if triggered and actual is not None:
                alerts.append((code, "warning", metric, actual, threshold))
        factor_names = (
            "momentum_20",
            "reversal_5",
            "volatility_20",
            "liquidity_20",
            "size_log_mv",
        )
        for factor_name, exposure in zip(factor_names, exposures, strict=True):
            if exposure is not None and abs(exposure) > config.absolute_factor_exposure_threshold:
                alerts.append(
                    (
                        f"{factor_name}_exposure_high",
                        "warning",
                        f"{factor_name}_exposure",
                        exposure,
                        "absolute value > 0.50",
                    )
                )
        return alerts

    @staticmethod
    def _flush(
        connection: Any,
        daily_rows: list[tuple[Any, ...]],
        alert_rows: list[tuple[Any, ...]],
    ) -> None:
        cursor = connection.cursor()
        if daily_rows:
            cursor.executemany(
                """
                insert into risk_monitor_daily(
                    run_id, trade_date, available_date, observation_regime,
                    observable_nav, observable_return,
                    universe_equal_weight_return, universe_sample_count,
                    active_return, net_pnl, reference_market_pnl,
                    active_timing_residual_pnl, dividend_pnl,
                    commission_drag, stamp_duty_drag, slippage_drag,
                    attribution_identity_residual,
                    volatility_20_annualized, volatility_60_annualized,
                    tracking_error_60_annualized, beta_60, drawdown,
                    one_way_turnover, cash_weight,
                    maximum_security_weight, top10_weight,
                    concentration_hhi, factor_coverage_weight,
                    momentum_20_exposure, reversal_5_exposure,
                    volatility_20_exposure, liquidity_20_exposure,
                    size_log_mv_exposure, terminal_unresolved_count,
                    alert_count
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                """,
                daily_rows,
            )
        if alert_rows:
            cursor.executemany(
                """
                insert into risk_monitor_alert(
                    run_id, trade_date, alert_code, severity,
                    metric_name, actual_value, threshold_description,
                    observation_regime
                )
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                alert_rows,
            )
        connection.commit()

    @staticmethod
    def _clear_evidence(connection: Any, run_id: UUID) -> None:
        for table in ("risk_monitor_alert", "risk_monitor_daily"):
            connection.execute(f"delete from {table} where run_id=%s", (run_id,))
        connection.commit()

    @staticmethod
    def _set_progress(connection: Any, run_id: UUID, stage: str, percent: int) -> None:
        connection.execute(
            """
            update risk_monitor_run
            set stage=%s, progress_percent=%s
            where id=%s
            """,
            (stage, percent, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update risk_monitor_run
                    set status='failed',
                        governance_status='incomplete',
                        stage='failed',
                        error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], run_id),
                )
        except Exception:
            return
