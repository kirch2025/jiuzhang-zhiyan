import hashlib
import json
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

DIAGNOSTIC_VERSION = "jz-short-baseline-diagnostic-p2.1"
TWELVE = Decimal("0.000000000001")
FACTOR_COLUMNS = {
    "momentum_20": "momentum_20_standardized",
    "reversal_5": "reversal_5_standardized",
    "volatility_20": "volatility_20_standardized",
    "liquidity_20": "liquidity_20_standardized",
    "size_log_mv": "size_log_mv_standardized",
}


class BacktestDiagnosticError(RuntimeError):
    """Raised when a backtest does not have sufficient immutable evidence."""


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal) -> str:
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _compound(values: list[Decimal]) -> Decimal:
    result = Decimal("1")
    for value in values:
        result *= Decimal("1") + value
    return result - Decimal("1")


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class BacktestDiagnosticService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def diagnose(self, run_id: UUID | None = None) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            run = self._load_run(connection, run_id)
            existing = connection.execute(
                """
                select diagnostic
                from backtest_diagnostic_snapshot
                where run_id=%s and diagnostic_version=%s
                """,
                (run["id"], DIAGNOSTIC_VERSION),
            ).fetchone()
            if existing is not None:
                return dict(existing["diagnostic"])

            nav_rows = connection.execute(
                """
                select trade_date, unit_nav, benchmark_unit_nav, daily_return,
                       benchmark_daily_return, active_return, drawdown,
                       turnover, transaction_cost_cny, position_count
                from backtest_nav_daily
                where run_id=%s
                order by trade_date
                """,
                (run["id"],),
            ).fetchall()
            if len(nav_rows) < 60:
                raise BacktestDiagnosticError("逐日净值证据少于60个交易日")

            factor_weights = connection.execute(
                """
                select weight.factor_code, definition.factor_name,
                       weight.included, weight.learned_sign, weight.weight,
                       weight.train_half_a_mean_rank_ic,
                       weight.train_half_b_mean_rank_ic,
                       weight.exclusion_reason
                from linear_factor_model_weight weight
                join factor_definition definition
                  on definition.factor_code=weight.factor_code
                where weight.run_id=%s
                order by abs(weight.weight) desc, weight.factor_code
                """,
                (run["source_model_run_id"],),
            ).fetchall()
            factor_exposure_rows = connection.execute(
                """
                with rebalance_signal as (
                    select trade_date, max(signal_trade_date) as signal_trade_date
                    from backtest_order_audit
                    where run_id=%s
                    group by trade_date
                )
                select position.trade_date, position.portfolio_weight,
                       processed.momentum_20_standardized,
                       processed.reversal_5_standardized,
                       processed.volatility_20_standardized,
                       processed.liquidity_20_standardized,
                       processed.size_log_mv_standardized
                from backtest_position_daily position
                join rebalance_signal signal
                  on signal.trade_date=position.trade_date
                left join daily_factor_processed processed
                  on processed.ts_code=position.ts_code
                 and processed.trade_date=signal.signal_trade_date
                 and processed.signal_available_date<=position.trade_date
                where position.run_id=%s
                order by position.trade_date, position.ts_code
                """,
                (run["id"], run["id"]),
            ).fetchall()
            industry_rows = connection.execute(
                """
                select position.trade_date, position.portfolio_weight,
                       case when membership.match_count=1
                            then membership.industry_name end as industry_name,
                       membership.match_count
                from backtest_position_daily position
                left join lateral (
                    select count(*)::integer as match_count,
                           max(member.l1_name) as industry_name
                    from security_industry_membership member
                    where member.classification_source='SW2021'
                      and member.ts_code=position.ts_code
                      and member.valid_from<=position.trade_date
                      and (
                          member.valid_to_exclusive is null
                          or member.valid_to_exclusive>position.trade_date
                      )
                ) membership on true
                where position.run_id=%s
                order by position.trade_date
                """,
                (run["id"],),
            ).fetchall()

            diagnostic = self._build(
                dict(run),
                [dict(row) for row in nav_rows],
                [dict(row) for row in factor_weights],
                [dict(row) for row in factor_exposure_rows],
                [dict(row) for row in industry_rows],
            )
            fingerprint = hashlib.sha256(
                _canonical(diagnostic).encode("utf-8")
            ).hexdigest()
            connection.execute(
                """
                insert into backtest_diagnostic_snapshot(
                    run_id, diagnostic_version, status,
                    performance_assessment, evidence_fingerprint, diagnostic
                ) values (%s, %s, 'evidence_ready', %s, %s, %s)
                on conflict(run_id, diagnostic_version) do nothing
                """,
                (
                    run["id"],
                    DIAGNOSTIC_VERSION,
                    diagnostic["performance_assessment"],
                    fingerprint,
                    Jsonb(diagnostic),
                ),
            )
            connection.commit()
            return diagnostic

    @staticmethod
    def _load_run(connection: Any, run_id: UUID | None) -> dict[str, Any]:
        row = connection.execute(
            """
            select run.id, run.source_model_run_id, run.evaluation_start,
                   run.evaluation_end, run.metrics, run.configuration,
                   run.order_row_count, run.position_row_count,
                   profile.horizon_profile
            from backtest_run run
            join backtest_strategy_version profile
              on profile.id=run.strategy_version_id
            where (%s::uuid is null or run.id=%s)
              and run.status='succeeded'
              and run.governance_status='evidence_ready'
              and profile.horizon_profile='short'
            order by run.completed_at desc
            limit 1
            """,
            (run_id, run_id),
        ).fetchone()
        if row is None:
            raise BacktestDiagnosticError("没有可诊断的短期证据就绪回测")
        return dict(row)

    @staticmethod
    def _build(
        run: dict[str, Any],
        nav_rows: list[dict[str, Any]],
        factor_weights: list[dict[str, Any]],
        exposure_rows: list[dict[str, Any]],
        industry_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        configuration = dict(run["configuration"])
        metrics = dict(run["metrics"])
        initial_capital = _decimal(configuration["initial_capital_cny"])
        total_cost = sum(
            (_decimal(row["transaction_cost_cny"]) for row in nav_rows),
            Decimal("0"),
        )
        total_return = _decimal(metrics["total_return"])
        benchmark_return = _decimal(metrics["benchmark_return"])
        active_return = _decimal(metrics["active_return"])
        cost_share = total_cost / initial_capital
        turnover_total = sum(
            (_decimal(row["turnover"]) for row in nav_rows), Decimal("0")
        )
        rebalance_rows = [row for row in nav_rows if _decimal(row["turnover"]) > 0]

        state_groups: dict[str, dict[str, list[Decimal]]] = defaultdict(
            lambda: {"strategy": [], "benchmark": [], "active": []}
        )
        daily_evidence: list[dict[str, Any]] = []
        for row in nav_rows:
            strategy = row["daily_return"]
            benchmark = row["benchmark_daily_return"]
            active = row["active_return"]
            if strategy is None or benchmark is None or active is None:
                continue
            strategy_decimal = _decimal(strategy)
            benchmark_decimal = _decimal(benchmark)
            active_decimal = _decimal(active)
            state = (
                "market_up"
                if benchmark_decimal > Decimal("0.005")
                else "market_down"
                if benchmark_decimal < Decimal("-0.005")
                else "market_balanced"
            )
            state_groups[state]["strategy"].append(strategy_decimal)
            state_groups[state]["benchmark"].append(benchmark_decimal)
            state_groups[state]["active"].append(active_decimal)
            daily_evidence.append(
                {
                    "trade_date": row["trade_date"].isoformat(),
                    "strategy_return": _metric(strategy_decimal),
                    "benchmark_return": _metric(benchmark_decimal),
                    "active_return": _metric(active_decimal),
                    "turnover": _metric(_decimal(row["turnover"])),
                    "transaction_cost_cny": str(row["transaction_cost_cny"]),
                }
            )
        worst_days = sorted(
            daily_evidence, key=lambda item: Decimal(item["active_return"])
        )[:5]

        factor_exposures = BacktestDiagnosticService._factor_exposures(exposure_rows)
        weights_by_code = {str(row["factor_code"]): row for row in factor_weights}
        factor_diagnostic = []
        for factor_code, column in FACTOR_COLUMNS.items():
            weight = weights_by_code.get(factor_code, {})
            factor_diagnostic.append(
                {
                    "factor_code": factor_code,
                    "factor_name": weight.get("factor_name", factor_code),
                    "included": bool(weight.get("included")),
                    "model_weight": str(weight.get("weight") or 0),
                    "learned_sign": weight.get("learned_sign"),
                    "selection_exposure_z": factor_exposures.get(column),
                    "train_half_a_rank_ic": weight.get("train_half_a_mean_rank_ic"),
                    "train_half_b_rank_ic": weight.get("train_half_b_mean_rank_ic"),
                    "exclusion_reason": weight.get("exclusion_reason"),
                }
            )

        industry = BacktestDiagnosticService._industry(industry_rows, len(nav_rows))
        state_diagnostic = []
        for state in ("market_up", "market_balanced", "market_down"):
            group = state_groups.get(state)
            if not group:
                continue
            state_diagnostic.append(
                {
                    "state": state,
                    "days": len(group["strategy"]),
                    "strategy_return": _metric(_compound(group["strategy"])),
                    "benchmark_return": _metric(_compound(group["benchmark"])),
                    "mean_active_return": _metric(
                        sum(group["active"], Decimal("0"))
                        / Decimal(len(group["active"]))
                    ),
                }
            )

        negative_reasons = []
        if total_return <= 0:
            negative_reasons.append("区间净收益为负")
        if active_return <= 0:
            negative_reasons.append("相对内部等权基准收益为负")
        if _decimal(metrics["maximum_drawdown"]) <= Decimal("-0.15"):
            negative_reasons.append("最大回撤超过15%诊断线")
        if turnover_total >= Decimal("10"):
            negative_reasons.append("短区间累计换手超过10倍")

        return {
            "run_id": str(run["id"]),
            "diagnostic_version": DIAGNOSTIC_VERSION,
            "evaluation_start": run["evaluation_start"].isoformat(),
            "evaluation_end": run["evaluation_end"].isoformat(),
            "performance_assessment": (
                "negative_evidence" if negative_reasons else "mixed"
            ),
            "negative_evidence": negative_reasons,
            "return_and_cost": {
                "net_total_return": _metric(total_return),
                "benchmark_return": _metric(benchmark_return),
                "active_return": _metric(active_return),
                "transaction_cost_cny": str(total_cost),
                "cost_share_of_initial_capital": _metric(cost_share),
                "gross_return_static_proxy": _metric(total_return + cost_share),
                "gross_proxy_is_exact": False,
            },
            "turnover": {
                "total": _metric(turnover_total),
                "rebalance_days": len(rebalance_rows),
                "average_per_rebalance": _metric(
                    turnover_total / Decimal(len(rebalance_rows))
                    if rebalance_rows
                    else Decimal("0")
                ),
                "order_rows": int(run["order_row_count"]),
            },
            "market_direction_diagnostic": state_diagnostic,
            "worst_active_days": worst_days,
            "industry_concentration": industry,
            "factor_selection_exposure": factor_diagnostic,
            "evidence_boundaries": {
                "strict_portfolio_accounting": True,
                "point_in_time_industry_membership": True,
                "factor_exposure_is_selection_diagnostic": True,
                "factor_return_attribution_available": False,
                "security_lot_pnl_attribution_available": False,
                "official_index_benchmark_available": False,
                "parameter_tuning_performed": False,
                "model_upgrade_performed": False,
                "live_trade_authorized": False,
            },
        }

    @staticmethod
    def _factor_exposures(rows: list[dict[str, Any]]) -> dict[str, str | None]:
        by_date: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_date[row["trade_date"]].append(row)
        result: dict[str, str | None] = {}
        for column in FACTOR_COLUMNS.values():
            daily_values: list[Decimal] = []
            for items in by_date.values():
                numerator = Decimal("0")
                coverage = Decimal("0")
                for item in items:
                    if item[column] is None:
                        continue
                    weight = _decimal(item["portfolio_weight"])
                    numerator += weight * _decimal(item[column])
                    coverage += weight
                if coverage > 0:
                    daily_values.append(numerator / coverage)
            result[column] = (
                _metric(sum(daily_values, Decimal("0")) / Decimal(len(daily_values)))
                if daily_values
                else None
            )
        return result

    @staticmethod
    def _industry(rows: list[dict[str, Any]], nav_days: int) -> dict[str, Any]:
        totals: dict[str, Decimal] = defaultdict(Decimal)
        maximums: dict[str, Decimal] = defaultdict(Decimal)
        daily: dict[tuple[Any, str], Decimal] = defaultdict(Decimal)
        known_weight = Decimal("0")
        all_weight = Decimal("0")
        ambiguous_rows = 0
        for row in rows:
            weight = _decimal(row["portfolio_weight"])
            all_weight += weight
            industry_name = row["industry_name"]
            if industry_name is None:
                if int(row["match_count"] or 0) > 1:
                    ambiguous_rows += 1
                continue
            known_weight += weight
            daily[(row["trade_date"], str(industry_name))] += weight
        for (_, industry_name), weight in daily.items():
            totals[industry_name] += weight
            maximums[industry_name] = max(maximums[industry_name], weight)
        ranked = sorted(
            totals,
            key=lambda name: (totals[name], maximums[name], name),
            reverse=True,
        )[:8]
        return {
            "coverage_ratio": _metric(
                known_weight / all_weight if all_weight > 0 else Decimal("0")
            ),
            "ambiguous_position_rows": ambiguous_rows,
            "top_industries": [
                {
                    "industry_name": name,
                    "average_weight": _metric(totals[name] / Decimal(nav_days)),
                    "maximum_weight": _metric(maximums[name]),
                }
                for name in ranked
            ],
        }
