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

ATTRIBUTION_VERSION = "jz-model-portfolio-attribution-v1.0"
TWELVE = Decimal("0.000000000001")
FIVE_PERCENT = Decimal("0.05")


class ModelPortfolioAttributionError(RuntimeError):
    """Raised when a fair-comparison batch lacks immutable attribution evidence."""


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal) -> str:
    return str(value.quantize(TWELVE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class ModelPortfolioAttributionService:
    """Explain ranking-to-portfolio transmission without changing model or portfolio rules."""

    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def diagnose(self, batch_id: UUID | None = None) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            batch = self._load_batch(connection, batch_id)
            existing = connection.execute(
                """
                select diagnostic
                from backtest_model_portfolio_attribution_snapshot
                where batch_id=%s and diagnostic_version=%s
                """,
                (batch["id"], ATTRIBUTION_VERSION),
            ).fetchone()
            if existing is not None:
                return dict(existing["diagnostic"])

            item_rows = connection.execute(
                """
                select item.signal_source, item.backtest_run_id,
                       run.configuration, run.metrics, run.order_row_count,
                       run.rejection_row_count,
                       run.point_in_time_violation_count,
                       run.accounting_identity_break_count
                from backtest_model_comparison_item item
                join backtest_run run on run.id=item.backtest_run_id
                where item.batch_id=%s
                  and run.status='succeeded'
                  and run.governance_status='evidence_ready'
                order by case item.signal_source
                    when 'linear_factor' then 1
                    when 'lightgbm_lambdarank' then 2
                    else 3 end
                """,
                (batch["id"],),
            ).fetchall()
            if len(item_rows) != 3:
                raise ModelPortfolioAttributionError("公平回测必须包含三项证据就绪模型")

            diagnostics = [
                self._diagnose_item(connection, dict(row)) for row in item_rows
            ]
            result = self._build_batch(dict(batch), diagnostics)
            fingerprint = hashlib.sha256(_canonical(result).encode("utf-8")).hexdigest()
            result["evidence_fingerprint"] = fingerprint
            connection.execute(
                """
                insert into backtest_model_portfolio_attribution_snapshot(
                    batch_id, diagnostic_version, status,
                    evidence_fingerprint, diagnostic
                ) values (%s, %s, 'evidence_ready', %s, %s)
                on conflict(batch_id, diagnostic_version) do nothing
                """,
                (batch["id"], ATTRIBUTION_VERSION, fingerprint, Jsonb(result)),
            )
            connection.commit()
            return result

    @staticmethod
    def _load_batch(connection: Any, batch_id: UUID | None) -> dict[str, Any]:
        row = connection.execute(
            """
            select id, evaluation_start, evaluation_end, comparison_version,
                   cost_configuration, source_research_model_run_id
            from backtest_model_comparison_batch
            where (%s::uuid is null or id=%s)
              and status='succeeded'
            order by completed_at desc
            limit 1
            """,
            (batch_id, batch_id),
        ).fetchone()
        if row is None:
            raise ModelPortfolioAttributionError("没有可归因的三模型公平回测")
        return dict(row)

    def _diagnose_item(self, connection: Any, item: dict[str, Any]) -> dict[str, Any]:
        run_id = item["backtest_run_id"]
        nav_rows = connection.execute(
            """
            select trade_date, unit_nav, daily_return, benchmark_daily_return,
                   active_return, cash_weight, position_count, turnover,
                   transaction_cost_cny
            from backtest_nav_daily
            where run_id=%s
            order by trade_date
            """,
            (run_id,),
        ).fetchall()
        if len(nav_rows) < 60:
            raise ModelPortfolioAttributionError("逐日净值证据不足60个交易日")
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
            order by position.trade_date, position.ts_code
            """,
            (run_id,),
        ).fetchall()
        order_state = connection.execute(
            """
            select count(*)::integer as order_rows,
                   count(*) filter (where execution_status='executed')::integer
                       as executed_rows,
                   count(*) filter (
                       where execution_status in ('blocked', 'rejected', 'data_incomplete')
                   )::integer as unexecuted_rows
            from backtest_order_audit
            where run_id=%s
            """,
            (run_id,),
        ).fetchone()
        return self._build_item(
            item,
            [dict(row) for row in nav_rows],
            [dict(row) for row in industry_rows],
            dict(order_state or {}),
        )

    @staticmethod
    def _build_item(
        item: dict[str, Any],
        nav_rows: list[dict[str, Any]],
        industry_rows: list[dict[str, Any]],
        order_state: dict[str, Any],
    ) -> dict[str, Any]:
        configuration = dict(item["configuration"] or {})
        metrics = dict(item["metrics"] or {})
        initial_capital = _decimal(configuration["initial_capital_cny"])
        target_size = int(configuration.get("target_size") or 0)
        returns = [
            (_decimal(row["daily_return"]), _decimal(row["benchmark_daily_return"]))
            for row in nav_rows
            if row["daily_return"] is not None
            and row["benchmark_daily_return"] is not None
        ]
        beta = ModelPortfolioAttributionService._beta(returns)
        market_states = ModelPortfolioAttributionService._market_states(nav_rows)
        industry = ModelPortfolioAttributionService._industry(industry_rows)
        total_cost = sum(
            (_decimal(row["transaction_cost_cny"]) for row in nav_rows),
            Decimal("0"),
        )
        cost_share = total_cost / initial_capital
        total_return = _decimal(metrics["total_return"])
        benchmark_return = _decimal(metrics["benchmark_return"])
        active_return = _decimal(metrics["active_return"])
        gross_proxy_active = total_return + cost_share - benchmark_return
        cash_weights = [_decimal(row["cash_weight"]) for row in nav_rows]
        position_counts = [int(row["position_count"]) for row in nav_rows]
        turnovers = [_decimal(row["turnover"]) for row in nav_rows]
        rebalance_turnovers = [value for value in turnovers if value > 0]
        order_rows = int(order_state.get("order_rows") or 0)
        unexecuted_rows = int(order_state.get("unexecuted_rows") or 0)
        findings = ModelPortfolioAttributionService._findings(
            active_return=active_return,
            gross_proxy_active=gross_proxy_active,
            benchmark_return=benchmark_return,
            beta=beta,
            cost_share=cost_share,
            average_cash=sum(cash_weights, Decimal("0")) / Decimal(len(cash_weights)),
            industry=industry,
        )
        return {
            "signal_source": str(item["signal_source"]),
            "backtest_run_id": str(item["backtest_run_id"]),
            "return_transmission": {
                "net_total_return": _metric(total_return),
                "benchmark_return": _metric(benchmark_return),
                "active_return": _metric(active_return),
                "gross_active_static_proxy": _metric(gross_proxy_active),
                "gross_proxy_is_exact": False,
            },
            "market_beta": {
                "beta": _metric(beta) if beta is not None else None,
                "aligned_day_count": len(returns),
                "market_state_evidence": market_states,
            },
            "portfolio_construction": {
                "target_size": target_size,
                "average_position_count": _metric(
                    Decimal(sum(position_counts)) / Decimal(len(position_counts))
                ),
                "underfilled_day_count": sum(
                    1 for value in position_counts if target_size and value < target_size
                ),
                "average_cash_weight": _metric(
                    sum(cash_weights, Decimal("0")) / Decimal(len(cash_weights))
                ),
                "maximum_cash_weight": _metric(max(cash_weights)),
                "cash_above_5pct_days": sum(
                    1 for value in cash_weights if value > FIVE_PERCENT
                ),
                "industry_concentration": industry,
            },
            "turnover_and_cost": {
                "total_turnover": _metric(sum(turnovers, Decimal("0"))),
                "rebalance_days": len(rebalance_turnovers),
                "average_turnover_per_rebalance": _metric(
                    sum(rebalance_turnovers, Decimal("0"))
                    / Decimal(len(rebalance_turnovers))
                    if rebalance_turnovers
                    else Decimal("0")
                ),
                "transaction_cost_cny": str(total_cost),
                "cost_share_of_initial_capital": _metric(cost_share),
                "order_rows": order_rows,
                "unexecuted_order_rows": unexecuted_rows,
                "unexecuted_order_ratio": _metric(
                    Decimal(unexecuted_rows) / Decimal(order_rows)
                    if order_rows
                    else Decimal("0")
                ),
            },
            "evidence_findings": findings,
            "integrity": {
                "point_in_time_violation_count": int(
                    item["point_in_time_violation_count"] or 0
                ),
                "accounting_identity_break_count": int(
                    item["accounting_identity_break_count"] or 0
                ),
            },
        }

    @staticmethod
    def _beta(values: list[tuple[Decimal, Decimal]]) -> Decimal | None:
        if len(values) < 2:
            return None
        strategy_mean = sum((value[0] for value in values), Decimal("0")) / Decimal(
            len(values)
        )
        benchmark_mean = sum((value[1] for value in values), Decimal("0")) / Decimal(
            len(values)
        )
        covariance = sum(
            (
                (strategy - strategy_mean) * (benchmark - benchmark_mean)
                for strategy, benchmark in values
            ),
            Decimal("0"),
        )
        variance = sum(
            ((benchmark - benchmark_mean) ** 2 for _, benchmark in values),
            Decimal("0"),
        )
        return covariance / variance if variance > 0 else None

    @staticmethod
    def _market_states(nav_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[str, list[Decimal]] = defaultdict(list)
        for row in nav_rows:
            if row["benchmark_daily_return"] is None or row["active_return"] is None:
                continue
            benchmark = _decimal(row["benchmark_daily_return"])
            state = (
                "market_up"
                if benchmark > Decimal("0.005")
                else "market_down"
                if benchmark < Decimal("-0.005")
                else "market_balanced"
            )
            grouped[state].append(_decimal(row["active_return"]))
        return [
            {
                "state": state,
                "days": len(grouped[state]),
                "mean_active_return": _metric(
                    sum(grouped[state], Decimal("0")) / Decimal(len(grouped[state]))
                ),
            }
            for state in ("market_up", "market_balanced", "market_down")
            if grouped[state]
        ]

    @staticmethod
    def _industry(rows: list[dict[str, Any]]) -> dict[str, Any]:
        by_date: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_date[row["trade_date"]].append(row)
        coverage_weights = Decimal("0")
        invested_weights = Decimal("0")
        top_weights: list[Decimal] = []
        hhi_values: list[Decimal] = []
        industry_totals: dict[str, Decimal] = defaultdict(Decimal)
        industry_peaks: dict[str, Decimal] = defaultdict(Decimal)
        ambiguous_rows = 0
        for daily_rows in by_date.values():
            daily: dict[str, Decimal] = defaultdict(Decimal)
            known = Decimal("0")
            invested = Decimal("0")
            for row in daily_rows:
                weight = _decimal(row["portfolio_weight"])
                invested += weight
                if row["industry_name"] is None:
                    if int(row["match_count"] or 0) > 1:
                        ambiguous_rows += 1
                    continue
                name = str(row["industry_name"])
                daily[name] += weight
                known += weight
            invested_weights += invested
            coverage_weights += known
            if known <= 0:
                continue
            normalized = {name: weight / known for name, weight in daily.items()}
            top_weights.append(max(normalized.values()))
            hhi_values.append(sum((value * value for value in normalized.values()), Decimal("0")))
            for name, weight in daily.items():
                industry_totals[name] += weight
                industry_peaks[name] = max(industry_peaks[name], weight)
        day_count = Decimal(len(by_date) or 1)
        average_hhi = (
            sum(hhi_values, Decimal("0")) / Decimal(len(hhi_values))
            if hhi_values
            else Decimal("0")
        )
        ranked = sorted(
            industry_totals,
            key=lambda name: (industry_totals[name], industry_peaks[name], name),
            reverse=True,
        )[:5]
        return {
            "coverage_ratio": _metric(
                coverage_weights / invested_weights
                if invested_weights > 0
                else Decimal("0")
            ),
            "ambiguous_position_rows": ambiguous_rows,
            "average_top_industry_weight": _metric(
                sum(top_weights, Decimal("0")) / Decimal(len(top_weights))
                if top_weights
                else Decimal("0")
            ),
            "maximum_top_industry_weight": _metric(
                max(top_weights) if top_weights else Decimal("0")
            ),
            "average_hhi": _metric(average_hhi),
            "effective_industry_count": _metric(
                Decimal("1") / average_hhi if average_hhi > 0 else Decimal("0")
            ),
            "top_industries": [
                {
                    "industry_name": name,
                    "average_portfolio_weight": _metric(industry_totals[name] / day_count),
                    "maximum_portfolio_weight": _metric(industry_peaks[name]),
                }
                for name in ranked
            ],
        }

    @staticmethod
    def _findings(
        *,
        active_return: Decimal,
        gross_proxy_active: Decimal,
        benchmark_return: Decimal,
        beta: Decimal | None,
        cost_share: Decimal,
        average_cash: Decimal,
        industry: dict[str, Any],
    ) -> list[str]:
        findings: list[str] = []
        if active_return < 0 and gross_proxy_active < 0:
            findings.append("selection_or_exposure_gap")
        elif active_return < 0 <= gross_proxy_active:
            findings.append("cost_dominant_gap")
        if benchmark_return > 0 and beta is not None and beta < Decimal("0.8"):
            findings.append("market_participation_gap")
        if _decimal(industry["average_top_industry_weight"]) > Decimal("0.25"):
            findings.append("industry_concentration")
        if _decimal(industry["average_hhi"]) > Decimal("0.15"):
            findings.append("low_industry_diversification")
        if average_cash > FIVE_PERCENT:
            findings.append("cash_drag")
        if cost_share > Decimal("0.005"):
            findings.append("material_cost_drag")
        return findings or ["no_single_dominant_gap"]

    @staticmethod
    def _build_batch(batch: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
        by_source = {item["signal_source"]: item for item in items}
        active_rank = sorted(
            items,
            key=lambda item: _decimal(item["return_transmission"]["active_return"]),
            reverse=True,
        )
        return {
            "batch_id": str(batch["id"]),
            "diagnostic_version": ATTRIBUTION_VERSION,
            "evaluation_start": batch["evaluation_start"].isoformat(),
            "evaluation_end": batch["evaluation_end"].isoformat(),
            "source_research_model_run_id": str(batch["source_research_model_run_id"]),
            "items": items,
            "comparison": {
                "best_active_signal_source": active_rank[0]["signal_source"],
                "lightgbm_active_improvement_vs_linear": _metric(
                    _decimal(
                        by_source["lightgbm_lambdarank"]["return_transmission"][
                            "active_return"
                        ]
                    )
                    - _decimal(
                        by_source["linear_factor"]["return_transmission"]["active_return"]
                    )
                ),
                "xgboost_active_improvement_vs_linear": _metric(
                    _decimal(
                        by_source["xgboost_ranker"]["return_transmission"]["active_return"]
                    )
                    - _decimal(
                        by_source["linear_factor"]["return_transmission"]["active_return"]
                    )
                ),
            },
            "evidence_boundaries": {
                "same_dates_costs_and_tradeability": True,
                "point_in_time_industry_membership": True,
                "gross_return_is_static_proxy": True,
                "causal_attribution_claimed": False,
                "parameter_tuning_performed": False,
                "portfolio_rule_changed": False,
                "model_promotion_authorized": False,
                "automatic_execution_allowed": False,
            },
            "next_research_step": (
                "仅在归因确认后，预注册行业约束、Beta或换手缓冲的单变量候选；"
                "保持当前模型、排名与交易边界不变。"
            ),
        }
