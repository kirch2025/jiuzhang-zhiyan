from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-forward-stability-v1.9.0"
LOCK_NAME = "jiuzhang_forward_stability_v19"
Q12 = Decimal("0.000000000001")
ZERO = Decimal("0")
ONE = Decimal("1")
DRIFT_THRESHOLD = Decimal("1")
MINIMUM_FORWARD_DAYS = 60
PROMOTION_REVIEW_DAYS = 120
MINIMUM_DRIFT_DAYS = 20

DRIFT_FIELDS = (
    ("observable_return", "observable_return"),
    ("universe_equal_weight_return", "universe_equal_weight_return"),
    ("active_return", "active_return"),
    ("one_way_turnover", "one_way_turnover"),
    ("cash_weight", "cash_weight"),
    ("maximum_security_weight", "maximum_security_weight"),
    ("top10_weight", "top10_weight"),
    ("momentum_20_exposure", "momentum_20_exposure"),
    ("reversal_5_exposure", "reversal_5_exposure"),
    ("volatility_20_exposure", "volatility_20_exposure"),
    ("liquidity_20_exposure", "liquidity_20_exposure"),
    ("size_log_mv_exposure", "size_log_mv_exposure"),
)


class ForwardStabilityError(RuntimeError):
    """Raised when forward stability evidence cannot be calculated safely."""


def _q12(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Q12, rounding=ROUND_HALF_UP)


def _mean(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    return sum(values, ZERO) / Decimal(len(values))


def _sample_std(values: list[Decimal]) -> Decimal | None:
    if len(values) < 2:
        return None
    mean = _mean(values)
    if mean is None:
        return None
    variance = sum((value - mean) ** 2 for value in values) / Decimal(len(values) - 1)
    return variance.sqrt()


def _compounded(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    result = ONE
    for value in values:
        result *= ONE + value
    return result - ONE


@dataclass(frozen=True)
class ForwardStabilityConfig:
    weekly_window_days: int = 5
    monthly_window_days: int = 20
    minimum_gate_days: int = MINIMUM_FORWARD_DAYS
    promotion_review_days: int = PROMOTION_REVIEW_DAYS
    drift_threshold: Decimal = DRIFT_THRESHOLD
    minimum_factor_coverage: Decimal = Decimal("0.95")

    def validate(self) -> None:
        expected = (
            self.weekly_window_days == 5
            and self.monthly_window_days == 20
            and self.minimum_gate_days == 60
            and self.promotion_review_days == 120
            and self.drift_threshold == Decimal("1")
            and self.minimum_factor_coverage == Decimal("0.95")
        )
        if not expected:
            raise ForwardStabilityError(
                "V1.9 only accepts the preregistered observation windows and drift thresholds"
            )


class ForwardStabilityService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: ForwardStabilityConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise ForwardStabilityError(
                    "A V1.9 forward stability calculation is already running"
                )
            try:
                connection.execute(
                    """
                    update forward_stability_run
                    set status='failed', governance_status='draft',
                        stage='interrupted',
                        error_message='Interrupted worker recovered by next run',
                        completed_at=clock_timestamp()
                    where status='running'
                    """
                )
                base = connection.execute(
                    """
                    select risk.*,
                        min(daily.trade_date) filter (
                            where daily.observation_regime='forward_observation'
                        ) as forward_start,
                        max(daily.trade_date) filter (
                            where daily.observation_regime='forward_observation'
                        ) as forward_end
                    from risk_monitor_run risk
                    join risk_monitor_daily daily on daily.run_id=risk.id
                    where risk.status='succeeded'
                      and risk.governance_status='forward_monitoring'
                      and risk.readiness_passed=true
                    group by risk.id
                    order by risk.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None or base["forward_start"] is None or base["forward_end"] is None:
                    raise ForwardStabilityError("No forward-monitoring risk run is available")
                connection.execute(
                    """
                    insert into forward_stability_run(
                        id, base_risk_run_id, model_version,
                        status, governance_status, stage, progress_percent,
                        forward_start, forward_end,
                        minimum_gate_day_count, promotion_review_day_count,
                        configuration
                    )
                    values (
                        %s, %s, %s, 'running', 'draft', 'prepared', 0,
                        %s, %s, %s, %s,
                        jsonb_build_object(
                            'weekly_window_days', 5,
                            'monthly_window_days', 20,
                            'minimum_gate_days', 60,
                            'promotion_review_days', 120,
                            'minimum_drift_days', 20,
                            'normalized_shift_threshold', 1.0,
                            'minimum_factor_coverage', 0.95,
                            'calendar_window_claim', false,
                            'model_parameter_change', false,
                            'model_retraining', false,
                            'lightgbm_upgrade', false,
                            'automatic_model_promotion', false,
                            'automatic_trading_enabled', false,
                            'active_residual_alpha_claim', false
                        )
                    )
                    """,
                    (
                        run_id,
                        base["id"],
                        MODEL_VERSION,
                        base["forward_start"],
                        base["forward_end"],
                        config.minimum_gate_days,
                        config.promotion_review_days,
                    ),
                )
                connection.commit()
            finally:
                connection.execute(
                    "select pg_advisory_unlock(hashtext(%s))",
                    (LOCK_NAME,),
                )
        return run_id

    def run(self, run_id: UUID, config: ForwardStabilityConfig) -> None:
        config.validate()
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute("set statement_timeout='60s'")
                connection.execute(
                    "select pg_advisory_lock(hashtext(%s))",
                    (LOCK_NAME,),
                )
                try:
                    run = connection.execute(
                        """
                        select stability.*, risk.forward_boundary_date,
                            risk.forward_observation_day_count,
                            risk.forward_lineage_gap_day_count,
                            risk.attribution_identity_break_count,
                            risk.point_in_time_violation_count,
                            risk.readiness_passed as risk_readiness_passed
                        from forward_stability_run stability
                        join risk_monitor_run risk
                          on risk.id=stability.base_risk_run_id
                        where stability.id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise ForwardStabilityError("The V1.9 stability run does not exist")
                    self._set_progress(connection, run_id, "loading_forward_evidence", 5)
                    self._clear_evidence(connection, run_id)
                    daily = connection.execute(
                        """
                        select *
                        from risk_monitor_daily
                        where run_id=%s
                        order by trade_date
                        """,
                        (run["base_risk_run_id"],),
                    ).fetchall()
                    baseline = [
                        row for row in daily if row["observation_regime"] == "historical_baseline"
                    ]
                    forward = [
                        row for row in daily if row["observation_regime"] == "forward_observation"
                    ]
                    if not forward:
                        raise ForwardStabilityError(
                            "The bound risk run has no forward observations"
                        )
                    alerts = self._alert_counts(connection, run["base_risk_run_id"])
                    period_rows = self._period_rows(
                        run_id,
                        forward,
                        alerts,
                        config,
                    )
                    drift_rows = self._drift_rows(
                        run_id,
                        baseline,
                        forward,
                        config,
                    )
                    cursor = connection.cursor()
                    cursor.executemany(
                        """
                        insert into forward_stability_period(
                            run_id, frequency, period_index,
                            period_start, period_end,
                            observation_day_count, expected_day_count,
                            complete, account_compounded_return,
                            benchmark_compounded_return,
                            observed_return_spread,
                            average_one_way_turnover, worst_drawdown,
                            average_cash_weight, maximum_security_weight,
                            maximum_top10_weight, minimum_factor_coverage,
                            critical_alert_count, warning_alert_count,
                            terminal_unresolved_day_count
                        )
                        values (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        """,
                        period_rows,
                    )
                    cursor.executemany(
                        """
                        insert into forward_stability_drift(
                            run_id, metric_code,
                            baseline_observation_count,
                            forward_observation_count,
                            baseline_mean, baseline_sample_std,
                            forward_mean, normalized_shift,
                            absolute_shift_threshold,
                            insufficient_reference, breach
                        )
                        values (
                            %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s
                        )
                        """,
                        drift_rows,
                    )
                    hard_violations = self._hard_integrity_violations(
                        connection,
                        run,
                        forward,
                        config,
                    )
                    complete_weekly = sum(
                        1 for row in period_rows if row[1] == "weekly_5d" and row[7]
                    )
                    complete_monthly = sum(
                        1 for row in period_rows if row[1] == "monthly_20d" and row[7]
                    )
                    partial_periods = sum(1 for row in period_rows if not row[7])
                    drift_breaches = sum(1 for row in drift_rows if row[-1])
                    critical_alerts = sum(counts["critical"] for counts in alerts.values())
                    warning_alerts = sum(counts["warning"] for counts in alerts.values())
                    evidence_ready = hard_violations == 0
                    eligible = bool(evidence_ready and len(forward) >= config.minimum_gate_days)
                    stability_passed = drift_breaches == 0 if eligible else None
                    if not evidence_ready:
                        governance = "incomplete"
                    elif not eligible:
                        governance = "accumulating"
                    elif stability_passed:
                        governance = "stable_observation"
                    else:
                        governance = "review_required"
                    connection.execute(
                        """
                        update forward_stability_run
                        set status='succeeded', governance_status=%s,
                            stage='completed', progress_percent=100,
                            forward_observation_day_count=%s,
                            complete_weekly_period_count=%s,
                            complete_monthly_period_count=%s,
                            partial_period_count=%s,
                            drift_metric_count=%s,
                            drift_breach_count=%s,
                            critical_alert_count=%s,
                            warning_alert_count=%s,
                            hard_integrity_violation_count=%s,
                            evidence_ready=%s,
                            stability_gate_eligible=%s,
                            stability_gate_passed=%s,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            governance,
                            len(forward),
                            complete_weekly,
                            complete_monthly,
                            partial_periods,
                            len(drift_rows),
                            drift_breaches,
                            critical_alerts,
                            warning_alerts,
                            hard_violations,
                            evidence_ready,
                            eligible,
                            stability_passed,
                            run_id,
                        ),
                    )
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext(%s))",
                        (LOCK_NAME,),
                    )
                    connection.commit()
        except Exception as exc:
            self._mark_failed(run_id, exc)
            raise

    @staticmethod
    def _alert_counts(connection: Any, risk_run_id: UUID) -> dict[date, dict[str, int]]:
        rows = connection.execute(
            """
            select trade_date, severity, count(*)::integer as alert_count
            from risk_monitor_alert
            where run_id=%s
              and observation_regime='forward_observation'
            group by trade_date, severity
            """,
            (risk_run_id,),
        ).fetchall()
        counts: dict[date, dict[str, int]] = {}
        for row in rows:
            item = counts.setdefault(
                row["trade_date"],
                {"critical": 0, "warning": 0},
            )
            item[str(row["severity"])] = int(row["alert_count"])
        return counts

    @staticmethod
    def _period_rows(
        run_id: UUID,
        forward: list[dict[str, Any]],
        alerts: dict[date, dict[str, int]],
        config: ForwardStabilityConfig,
    ) -> list[tuple[Any, ...]]:
        rows: list[tuple[Any, ...]] = []
        frequencies = (
            ("weekly_5d", config.weekly_window_days),
            ("monthly_20d", config.monthly_window_days),
        )
        for frequency, window in frequencies:
            for start in range(0, len(forward), window):
                chunk = forward[start : start + window]
                account_returns = [
                    Decimal(item["observable_return"])
                    for item in chunk
                    if item["observable_return"] is not None
                ]
                benchmark_returns = [
                    Decimal(item["universe_equal_weight_return"])
                    for item in chunk
                    if item["universe_equal_weight_return"] is not None
                ]
                account_compounded = _compounded(account_returns)
                benchmark_compounded = _compounded(benchmark_returns)
                spread = (
                    account_compounded - benchmark_compounded
                    if account_compounded is not None and benchmark_compounded is not None
                    else None
                )
                critical = sum(
                    alerts.get(item["trade_date"], {}).get("critical", 0) for item in chunk
                )
                warning = sum(
                    alerts.get(item["trade_date"], {}).get("warning", 0) for item in chunk
                )
                rows.append(
                    (
                        run_id,
                        frequency,
                        start // window + 1,
                        chunk[0]["trade_date"],
                        chunk[-1]["trade_date"],
                        len(chunk),
                        window,
                        len(chunk) == window,
                        _q12(account_compounded),
                        _q12(benchmark_compounded),
                        _q12(spread),
                        _q12(_mean([Decimal(item["one_way_turnover"]) for item in chunk])),
                        min(Decimal(item["drawdown"]) for item in chunk),
                        _q12(_mean([Decimal(item["cash_weight"]) for item in chunk])),
                        max(Decimal(item["maximum_security_weight"]) for item in chunk),
                        max(Decimal(item["top10_weight"]) for item in chunk),
                        min(Decimal(item["factor_coverage_weight"]) for item in chunk),
                        critical,
                        warning,
                        sum(1 for item in chunk if int(item["terminal_unresolved_count"]) > 0),
                    )
                )
        return rows

    @staticmethod
    def _drift_rows(
        run_id: UUID,
        baseline: list[dict[str, Any]],
        forward: list[dict[str, Any]],
        config: ForwardStabilityConfig,
    ) -> list[tuple[Any, ...]]:
        rows: list[tuple[Any, ...]] = []
        for metric_code, field in DRIFT_FIELDS:
            baseline_values = [Decimal(item[field]) for item in baseline if item[field] is not None]
            forward_values = [Decimal(item[field]) for item in forward if item[field] is not None]
            baseline_mean = _mean(baseline_values)
            baseline_std = _sample_std(baseline_values)
            forward_mean = _mean(forward_values)
            insufficient = bool(
                len(forward_values) < MINIMUM_DRIFT_DAYS
                or len(baseline_values) < 2
                or baseline_std is None
                or baseline_std == 0
                or forward_mean is None
                or baseline_mean is None
            )
            shift: Decimal | None = None
            if (
                not insufficient
                and forward_mean is not None
                and baseline_mean is not None
                and baseline_std is not None
                and baseline_std != 0
            ):
                shift = (forward_mean - baseline_mean) / baseline_std
            breach = bool(shift is not None and abs(shift) > config.drift_threshold)
            rows.append(
                (
                    run_id,
                    metric_code,
                    len(baseline_values),
                    len(forward_values),
                    _q12(baseline_mean),
                    _q12(baseline_std),
                    _q12(forward_mean),
                    _q12(shift),
                    config.drift_threshold,
                    insufficient,
                    breach,
                )
            )
        return rows

    @staticmethod
    def _hard_integrity_violations(
        connection: Any,
        run: dict[str, Any],
        forward: list[dict[str, Any]],
        config: ForwardStabilityConfig,
    ) -> int:
        violations = (
            int(run["forward_lineage_gap_day_count"])
            + int(run["attribution_identity_break_count"])
            + int(run["point_in_time_violation_count"])
        )
        if not bool(run["risk_readiness_passed"]):
            violations += 1
        if len(forward) != int(run["forward_observation_day_count"]):
            violations += 1
        violations += sum(
            1
            for item in forward
            if Decimal(item["factor_coverage_weight"]) < config.minimum_factor_coverage
        )
        calendar = connection.execute(
            """
            select count(*)::integer as day_count
            from trade_calendar
            where exchange='SSE' and is_open=true
              and cal_date between %s and %s
            """,
            (forward[0]["trade_date"], forward[-1]["trade_date"]),
        ).fetchone()
        if calendar is None or int(calendar["day_count"]) != len(forward):
            violations += 1
        return violations

    def latest_overview(self) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select *
                from forward_stability_run
                order by started_at desc
                limit 1
                """
            ).fetchone()
            return dict(row) if row is not None else None

    def periods(self, run_id: UUID) -> list[dict[str, Any]]:
        with open_database(self.store, self.database_config) as connection:
            rows = connection.execute(
                """
                select *
                from forward_stability_period
                where run_id=%s
                order by frequency, period_index
                """,
                (run_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def drifts(self, run_id: UUID) -> list[dict[str, Any]]:
        with open_database(self.store, self.database_config) as connection:
            rows = connection.execute(
                """
                select *
                from forward_stability_drift
                where run_id=%s
                order by breach desc, metric_code
                """,
                (run_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            row = connection.execute(
                "select * from forward_stability_run where id=%s",
                (run_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    @staticmethod
    def _clear_evidence(connection: Any, run_id: UUID) -> None:
        connection.execute(
            "delete from forward_stability_drift where run_id=%s",
            (run_id,),
        )
        connection.execute(
            "delete from forward_stability_period where run_id=%s",
            (run_id,),
        )
        connection.commit()

    @staticmethod
    def _set_progress(connection: Any, run_id: UUID, stage: str, percent: int) -> None:
        connection.execute(
            """
            update forward_stability_run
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
                    update forward_stability_run
                    set status='failed', governance_status='incomplete',
                        stage='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], run_id),
                )
                connection.commit()
        except Exception:
            return
