import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from time import monotonic
from typing import Any

from psycopg.types.json import Jsonb

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .short_backtest_service import INITIAL_CAPITAL, ShortBacktestService

DIAGNOSTIC_VERSION = "jz-turn-r1-failure-diagnostic-p2.2"
TARGET_SEQUENCES = (9, 10)
MAX_RUNTIME_SECONDS = 30.0
SCALE = Decimal("0.000000000001")


class BacktestTurnoverDiagnosticError(RuntimeError):
    """Raised when failed-window evidence cannot be diagnosed safely."""


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _metric(value: Decimal) -> str:
    return str(value.quantize(SCALE, rounding=ROUND_HALF_UP))


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _average(values: list[Decimal]) -> Decimal | None:
    return sum(values, Decimal("0")) / Decimal(len(values)) if values else None


class BacktestTurnoverDiagnosticService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def run(self) -> dict[str, Any]:
        started = monotonic()
        with open_database(self.store) as connection:
            apply_migrations(connection)
            connection.execute(
                "select set_config('statement_timeout', '30000ms', false)"
            )
            batch = connection.execute(
                """
                select id, summary, evidence_fingerprint
                from backtest_turnover_comparison_batch
                where status='succeeded' and assessment='historical_rejected'
                order by completed_at desc limit 1
                """
            ).fetchone()
            if batch is None:
                raise BacktestTurnoverDiagnosticError("没有可诊断的TURN-R1拒绝批次")
            existing = connection.execute(
                """
                select assessment, diagnostic, evidence_boundaries,
                       evidence_fingerprint, calculated_at
                from backtest_turnover_diagnostic_snapshot
                where comparison_batch_id=%s and diagnostic_version=%s
                """,
                (batch["id"], DIAGNOSTIC_VERSION),
            ).fetchone()
            if existing is not None:
                return {
                    "comparison_batch_id": str(batch["id"]),
                    "diagnostic_version": DIAGNOSTIC_VERSION,
                    **dict(existing),
                    "reused_existing_snapshot": True,
                }

            windows = connection.execute(
                """
                select sequence_number, evaluation_period, evaluation_start,
                       evaluation_end, baseline_run_id, candidate_run_id, metrics
                from backtest_turnover_comparison_window
                where batch_id=%s and sequence_number=any(%s)
                order by sequence_number
                """,
                (batch["id"], list(TARGET_SEQUENCES)),
            ).fetchall()
            if len(windows) != len(TARGET_SEQUENCES):
                raise BacktestTurnoverDiagnosticError("第9、10窗口证据不完整")

            window_diagnostics = [
                self._diagnose_window(connection, dict(window), started)
                for window in windows
            ]
            spreads = [
                _decimal(event["forward_return_spread"])
                for window in window_diagnostics
                for event in window["rebalance_divergence"]
                if event["forward_return_spread"] is not None
            ]
            negative_spread_events = sum(value < 0 for value in spreads)
            candidate_only_total = sum(
                int(event["candidate_only_count"])
                for window in window_diagnostics
                for event in window["rebalance_divergence"]
            )
            outside_buffer_total = sum(
                int(event["candidate_outside_buffer_count"])
                for window in window_diagnostics
                for event in window["rebalance_divergence"]
            )
            outside_buffer_ratio = (
                Decimal(outside_buffer_total) / Decimal(candidate_only_total)
                if candidate_only_total
                else None
            )
            cost_savings = sum(
                (
                    _decimal(window["transaction_cost_saving_cny"])
                    for window in window_diagnostics
                ),
                Decimal("0"),
            )
            mean_spread = _average(spreads)
            if mean_spread is None or outside_buffer_ratio is None:
                assessment = "insufficient_evidence"
            elif mean_spread < 0 and outside_buffer_ratio >= Decimal("0.50"):
                assessment = "replacement_limit_lag_dominant"
            elif mean_spread < 0 and negative_spread_events >= len(spreads) / 2:
                assessment = "retention_drag_dominant"
            elif mean_spread < 0:
                assessment = "state_dependent_retention_drag"
            elif cost_savings <= 0:
                assessment = "execution_or_cost_dominant"
            else:
                assessment = "state_dependent_retention_drag"

            missed_winners = sorted(
                [
                    security
                    for window in window_diagnostics
                    for event in window["rebalance_divergence"]
                    for security in event["baseline_only_top"]
                ],
                key=lambda item: _decimal(item["forward_return"]),
                reverse=True,
            )[:8]
            retained_laggards = sorted(
                [
                    security
                    for window in window_diagnostics
                    for event in window["rebalance_divergence"]
                    for security in event["candidate_only_bottom"]
                ],
                key=lambda item: _decimal(item["forward_return"]),
            )[:8]
            boundaries = {
                "strict_security_lot_pnl_attribution_available": False,
                "forward_return_is_ex_post_diagnostic_only": True,
                "forward_return_used_by_signal": False,
                "equal_weight_divergence_proxy": True,
                "parameter_tuning_performed": False,
                "model_upgrade_performed": False,
                "market_regime_gate_implemented": False,
                "turn_r2_implemented": False,
                "live_trade_authorized": False,
            }
            diagnostic = {
                "comparison_batch_id": str(batch["id"]),
                "source_comparison_fingerprint": batch["evidence_fingerprint"],
                "target_sequences": list(TARGET_SEQUENCES),
                "assessment": assessment,
                "mean_five_day_divergence_spread": (
                    _metric(mean_spread) if mean_spread is not None else None
                ),
                "negative_spread_events": negative_spread_events,
                "evaluable_divergence_events": len(spreads),
                "candidate_only_position_observations": candidate_only_total,
                "outside_top40_position_observations": outside_buffer_total,
                "outside_top40_position_ratio": (
                    _metric(outside_buffer_ratio)
                    if outside_buffer_ratio is not None
                    else None
                ),
                "transaction_cost_saving_cny": _metric(cost_savings),
                "missed_winner_examples": missed_winners,
                "retained_laggard_examples": retained_laggards,
                "windows": window_diagnostics,
                "runtime_ms": int((monotonic() - started) * 1000),
            }
            fingerprint_contract = {
                "diagnostic_version": DIAGNOSTIC_VERSION,
                "diagnostic": diagnostic,
                "evidence_boundaries": boundaries,
            }
            fingerprint = hashlib.sha256(
                _canonical(fingerprint_contract).encode("utf-8")
            ).hexdigest()
            connection.execute(
                """
                insert into backtest_turnover_diagnostic_snapshot(
                    comparison_batch_id, diagnostic_version, target_sequences,
                    status, assessment, diagnostic, evidence_boundaries,
                    evidence_fingerprint
                ) values (%s, %s, %s, 'evidence_ready', %s, %s, %s, %s)
                on conflict(comparison_batch_id, diagnostic_version) do nothing
                """,
                (
                    batch["id"],
                    DIAGNOSTIC_VERSION,
                    Jsonb(list(TARGET_SEQUENCES)),
                    assessment,
                    Jsonb(diagnostic),
                    Jsonb(boundaries),
                    fingerprint,
                ),
            )
            connection.commit()
            return {
                "comparison_batch_id": str(batch["id"]),
                "diagnostic_version": DIAGNOSTIC_VERSION,
                "assessment": assessment,
                "diagnostic": diagnostic,
                "evidence_boundaries": boundaries,
                "evidence_fingerprint": fingerprint,
                "reused_existing_snapshot": False,
            }

    def _diagnose_window(
        self,
        connection: Any,
        window: dict[str, Any],
        started: float,
    ) -> dict[str, Any]:
        if monotonic() - started >= MAX_RUNTIME_SECONDS:
            raise BacktestTurnoverDiagnosticError("失败窗口诊断超过30秒硬时限")
        run_contract = connection.execute(
            """
            select source_model_run_id, signal_source,
                   source_research_model_run_id, tradeability_run_id
            from backtest_run where id=%s
            """,
            (window["candidate_run_id"],),
        ).fetchone()
        if run_contract is None:
            raise BacktestTurnoverDiagnosticError("候选运行契约不存在")
        daily_rows = connection.execute(
            """
            select baseline.trade_date,
                   baseline.daily_return as baseline_return,
                   candidate.daily_return as candidate_return,
                   baseline.drawdown as baseline_drawdown,
                   candidate.drawdown as candidate_drawdown,
                   baseline.transaction_cost_cny as baseline_cost,
                   candidate.transaction_cost_cny as candidate_cost
            from backtest_nav_daily baseline
            join backtest_nav_daily candidate
              on candidate.trade_date=baseline.trade_date
             and candidate.run_id=%s
            where baseline.run_id=%s
            order by baseline.trade_date
            """,
            (window["candidate_run_id"], window["baseline_run_id"]),
        ).fetchall()
        relative_days = [
            {
                "trade_date": row["trade_date"].isoformat(),
                "baseline_return": str(row["baseline_return"]),
                "candidate_return": str(row["candidate_return"]),
                "candidate_minus_baseline": _metric(
                    _decimal(row["candidate_return"])
                    - _decimal(row["baseline_return"])
                ),
            }
            for row in daily_rows
            if row["baseline_return"] is not None
            and row["candidate_return"] is not None
        ]
        worst_relative_days = sorted(
            relative_days,
            key=lambda item: _decimal(item["candidate_minus_baseline"]),
        )[:5]
        baseline_cost = sum(
            (_decimal(row["baseline_cost"]) for row in daily_rows), Decimal("0")
        )
        candidate_cost = sum(
            (_decimal(row["candidate_cost"]) for row in daily_rows), Decimal("0")
        )
        rebalance_dates = connection.execute(
            """
            select trade_date
            from backtest_nav_daily
            where run_id=%s and turnover>0
            order by trade_date
            """,
            (window["candidate_run_id"],),
        ).fetchall()
        divergence: list[dict[str, Any]] = []
        for row in rebalance_dates[1:]:
            if monotonic() - started >= MAX_RUNTIME_SECONDS:
                raise BacktestTurnoverDiagnosticError("失败窗口诊断超过30秒硬时限")
            event = self._diagnose_rebalance(
                connection,
                window,
                dict(run_contract),
                row["trade_date"],
            )
            if event is not None:
                divergence.append(event)
        overlap = [
            _decimal(event["position_overlap_ratio"]) for event in divergence
        ]
        blocked = {}
        for label, run_id in (
            ("baseline", window["baseline_run_id"]),
            ("candidate", window["candidate_run_id"]),
        ):
            row = connection.execute(
                """
                select count(*) filter (
                           where execution_status in ('blocked', 'rejected')
                       )::integer as rejected,
                       count(*)::integer as orders
                from backtest_order_audit where run_id=%s
                """,
                (run_id,),
            ).fetchone()
            blocked[label] = dict(row) if row else {"rejected": 0, "orders": 0}
        metrics = dict(window["metrics"])
        average_overlap = _average(overlap)
        return {
            "sequence_number": int(window["sequence_number"]),
            "period": window["evaluation_period"],
            "evaluation_start": window["evaluation_start"].isoformat(),
            "evaluation_end": window["evaluation_end"].isoformat(),
            "baseline_active_return": str(metrics["baseline_active_return"]),
            "candidate_active_return": str(metrics["candidate_active_return"]),
            "active_return_delta": str(metrics["active_return_delta"]),
            "maximum_drawdown_deterioration": str(
                metrics["maximum_drawdown_deterioration"]
            ),
            "baseline_transaction_cost_cny": _metric(baseline_cost),
            "candidate_transaction_cost_cny": _metric(candidate_cost),
            "transaction_cost_saving_cny": _metric(baseline_cost - candidate_cost),
            "transaction_cost_saving_ratio": _metric(
                (baseline_cost - candidate_cost) / INITIAL_CAPITAL
            ),
            "average_position_overlap_ratio": (
                _metric(average_overlap) if average_overlap is not None else None
            ),
            "order_audit": blocked,
            "worst_relative_days": worst_relative_days,
            "rebalance_divergence": divergence,
        }

    @staticmethod
    def _diagnose_rebalance(
        connection: Any,
        window: dict[str, Any],
        contract: dict[str, Any],
        trade_date: Any,
    ) -> dict[str, Any] | None:
        baseline_positions = BacktestTurnoverDiagnosticService._positions(
            connection, window["baseline_run_id"], trade_date
        )
        candidate_positions = BacktestTurnoverDiagnosticService._positions(
            connection, window["candidate_run_id"], trade_date
        )
        baseline_codes = set(baseline_positions)
        candidate_codes = set(candidate_positions)
        baseline_only = baseline_codes - candidate_codes
        candidate_only = candidate_codes - baseline_codes
        if not baseline_only and not candidate_only:
            return None
        signal = connection.execute(
            """
            select min(signal_trade_date) as signal_date
            from backtest_order_audit
            where run_id=%s and trade_date=%s
            """,
            (window["candidate_run_id"], trade_date),
        ).fetchone()
        if signal is None or signal["signal_date"] is None:
            return None
        candidates = ShortBacktestService()._candidates(
            connection,
            contract,
            contract["tradeability_run_id"],
            signal["signal_date"],
            trade_date,
        )
        ranks = {
            str(item["ts_code"]): index
            for index, item in enumerate(candidates, start=1)
        }
        future_rows = connection.execute(
            """
            select cal_date from trade_calendar
            where exchange='SSE' and is_open=true
              and cal_date>%s and cal_date<=%s
            order by cal_date limit 5
            """,
            (trade_date, window["evaluation_end"]),
        ).fetchall()
        if not future_rows:
            return None
        forward_date = future_rows[-1]["cal_date"]
        returns = BacktestTurnoverDiagnosticService._forward_returns(
            connection,
            trade_date,
            forward_date,
            baseline_only | candidate_only,
        )
        baseline_values = [
            returns[code]["forward_return"]
            for code in baseline_only
            if code in returns
        ]
        candidate_values = [
            returns[code]["forward_return"]
            for code in candidate_only
            if code in returns
        ]
        baseline_average = _average(baseline_values)
        candidate_average = _average(candidate_values)
        spread = (
            candidate_average - baseline_average
            if baseline_average is not None and candidate_average is not None
            else None
        )
        overlap_count = len(baseline_codes & candidate_codes)
        denominator = max(len(baseline_codes), len(candidate_codes), 1)

        def security_rows(codes: set[str], reverse: bool) -> list[dict[str, Any]]:
            rows = [
                {
                    "ts_code": code,
                    "name": returns[code]["name"],
                    "signal_rank": ranks.get(code),
                    "forward_return": _metric(returns[code]["forward_return"]),
                }
                for code in codes
                if code in returns
            ]
            return sorted(
                rows,
                key=lambda item: _decimal(item["forward_return"]),
                reverse=reverse,
            )[:3]

        return {
            "execution_date": trade_date.isoformat(),
            "signal_date": signal["signal_date"].isoformat(),
            "forward_end_date": forward_date.isoformat(),
            "baseline_only_count": len(baseline_only),
            "candidate_only_count": len(candidate_only),
            "candidate_buffer_rank_21_40_count": sum(
                21 <= ranks.get(code, 9999) <= 40 for code in candidate_only
            ),
            "candidate_outside_buffer_count": sum(
                ranks.get(code, 9999) > 40 for code in candidate_only
            ),
            "position_overlap_ratio": _metric(
                Decimal(overlap_count) / Decimal(denominator)
            ),
            "baseline_only_forward_return": (
                _metric(baseline_average) if baseline_average is not None else None
            ),
            "candidate_only_forward_return": (
                _metric(candidate_average) if candidate_average is not None else None
            ),
            "forward_return_spread": _metric(spread) if spread is not None else None,
            "baseline_only_top": security_rows(baseline_only, True),
            "candidate_only_bottom": security_rows(candidate_only, False),
        }

    @staticmethod
    def _positions(connection: Any, run_id: Any, trade_date: Any) -> dict[str, Any]:
        rows = connection.execute(
            """
            select ts_code, portfolio_weight
            from backtest_position_daily
            where run_id=%s and trade_date=%s
            """,
            (run_id, trade_date),
        ).fetchall()
        return {str(row["ts_code"]): dict(row) for row in rows}

    @staticmethod
    def _forward_returns(
        connection: Any,
        start_date: Any,
        end_date: Any,
        codes: set[str],
    ) -> dict[str, dict[str, Any]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select start_bar.ts_code, master.name,
                   (end_bar.close*end_factor.adj_factor)
                   /(start_bar.close*start_factor.adj_factor)-1 as forward_return
            from daily_bar start_bar
            join adjustment_factor start_factor
              on start_factor.ts_code=start_bar.ts_code
             and start_factor.trade_date=start_bar.trade_date
            join daily_bar end_bar
              on end_bar.ts_code=start_bar.ts_code and end_bar.trade_date=%s
            join adjustment_factor end_factor
              on end_factor.ts_code=end_bar.ts_code
             and end_factor.trade_date=end_bar.trade_date
            join security_master master on master.ts_code=start_bar.ts_code
            where start_bar.trade_date=%s and start_bar.ts_code=any(%s)
              and start_bar.close>0 and end_bar.close>0
            """,
            (end_date, start_date, sorted(codes)),
        ).fetchall()
        return {
            str(row["ts_code"]): {
                "name": row["name"],
                "forward_return": _decimal(row["forward_return"]),
            }
            for row in rows
            if row["forward_return"] is not None
        }
