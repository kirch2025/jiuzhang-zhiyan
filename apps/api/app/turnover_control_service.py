from dataclasses import dataclass
from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-turnover-control-v1.1.0"
CONTROL_VARIANT = "control_top100"
BUFFERED_VARIANT = "buffered_top100_r150"


class TurnoverControlError(RuntimeError):
    """Raised when the turnover-control research workflow cannot run."""


@dataclass(frozen=True)
class TurnoverControlConfig:
    evaluation_start: date = date(2020, 2, 3)
    evaluation_end: date = date(2026, 7, 1)
    target_size: int = 100
    retention_rank: int = 150
    rebalance_interval_days: int = 10
    holding_horizon_days: int = 10
    minimum_signal_amount_cny: int = 20_000_000
    round_trip_cost_bps: float = 30.0

    def validate(self) -> None:
        if self.evaluation_start >= self.evaluation_end:
            raise TurnoverControlError("评估开始日期必须早于结束日期")
        if self.target_size < 20:
            raise TurnoverControlError("目标持仓数不得少于20")
        if self.retention_rank < self.target_size:
            raise TurnoverControlError("持仓保留排名不得小于目标持仓数")
        if self.rebalance_interval_days < 1:
            raise TurnoverControlError("调仓间隔不得少于1个交易日")
        if self.holding_horizon_days != 10:
            raise TurnoverControlError("v1.1固定使用10交易日持有期")
        if self.minimum_signal_amount_cny <= 0:
            raise TurnoverControlError("最低信号日成交额必须大于0")
        if self.round_trip_cost_bps < 0:
            raise TurnoverControlError("摩擦成本不得为负数")


class TurnoverControlService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: TurnoverControlConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            base = connection.execute(
                """
                select run.id
                from linear_factor_model_run run
                where run.status = 'succeeded'
                  and exists (
                    select 1
                    from daily_linear_factor_score score
                    where score.calculation_run_id = run.id
                  )
                order by run.completed_at desc
                limit 1
                """
            ).fetchone()
            if base is None:
                raise TurnoverControlError("没有可复用的成功线性多因子评分运行")
            connection.execute(
                """
                insert into turnover_control_model_run(
                    id, base_model_run_id, model_version,
                    status, governance_status, stage, progress_percent,
                    evaluation_start, evaluation_end,
                    target_size, retention_rank,
                    rebalance_interval_days, holding_horizon_days,
                    minimum_signal_amount_cny, round_trip_cost_bps,
                    configuration
                )
                values (
                    %s, %s, %s, 'running', 'draft', 'prepared', 0,
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    jsonb_build_object(
                        'base_scores_refit', false,
                        'parameter_search', false,
                        'selection_rule', 'retain_to_rank_then_fill',
                        'control_variant', %s::text,
                        'buffered_variant', %s::text,
                        'historical_interval_previously_observed', true,
                        'production_release_allowed', false,
                        'historical_st_filter', false,
                        'historical_price_limit_filter', false
                    )
                )
                """,
                (
                    run_id,
                    base["id"],
                    MODEL_VERSION,
                    config.evaluation_start,
                    config.evaluation_end,
                    config.target_size,
                    config.retention_rank,
                    config.rebalance_interval_days,
                    config.holding_horizon_days,
                    config.minimum_signal_amount_cny,
                    config.round_trip_cost_bps,
                    CONTROL_VARIANT,
                    BUFFERED_VARIANT,
                ),
            )
            connection.commit()
        return run_id

    def run(self, run_id: UUID, config: TurnoverControlConfig) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                apply_migrations(connection)
                connection.execute(
                    "select pg_advisory_lock(hashtext('jiuzhang_turnover_control_v11'))"
                )
                try:
                    base_row = connection.execute(
                        """
                        select base_model_run_id
                        from turnover_control_model_run
                        where id = %s
                        """,
                        (run_id,),
                    ).fetchone()
                    if base_row is None:
                        raise TurnoverControlError("换手约束运行不存在")
                    base_run_id = base_row["base_model_run_id"]
                    self._set_progress(connection, run_id, "building_rebalance_schedule", 10)
                    dates = self._rebalance_dates(connection, base_run_id, config)
                    if len(dates) < 20:
                        raise TurnoverControlError("可评估调仓日期不足20期")
                    rebalance_rows, constituent_rows = self._evaluate_variants(
                        connection, run_id, base_run_id, dates, config
                    )
                    self._set_progress(connection, run_id, "summarizing_walk_forward_folds", 80)
                    self._summarize(connection, run_id)
                    gate_passed = self._shadow_gate(connection, run_id)
                    connection.execute(
                        """
                        update turnover_control_model_run
                        set status = 'succeeded',
                            governance_status = %s,
                            stage = 'completed',
                            progress_percent = 100,
                            rebalance_row_count = %s,
                            constituent_row_count = %s,
                            shadow_gate_passed = %s,
                            completed_at = clock_timestamp()
                        where id = %s
                        """,
                        (
                            "shadow" if gate_passed else "rejected",
                            rebalance_rows,
                            constituent_rows,
                            gate_passed,
                            run_id,
                        ),
                    )
                    connection.commit()
                finally:
                    connection.execute(
                        "select pg_advisory_unlock(hashtext('jiuzhang_turnover_control_v11'))"
                    )
        except Exception as exc:
            self._mark_failed(run_id, exc)

    def _rebalance_dates(
        self,
        connection: Any,
        base_run_id: UUID,
        config: TurnoverControlConfig,
    ) -> list[date]:
        rows = connection.execute(
            """
            with available_dates as (
                select
                    trade_date,
                    row_number() over (order by trade_date) as day_number
                from (
                    select distinct score.trade_date
                    from daily_linear_factor_score score
                    where score.calculation_run_id = %s
                      and score.trade_date between %s and %s
                ) dates
            )
            select trade_date
            from available_dates
            where mod(day_number - 1, %s) = 0
            order by trade_date
            """,
            (
                base_run_id,
                config.evaluation_start,
                config.evaluation_end,
                config.rebalance_interval_days,
            ),
        ).fetchall()
        return [row["trade_date"] for row in rows]

    def _candidates(
        self,
        connection: Any,
        base_run_id: UUID,
        trade_date: date,
        config: TurnoverControlConfig,
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            """
            select
                score.ts_code,
                score.model_score,
                signal_bar.amount as signal_amount_cny,
                label.entry_date,
                label.exit_10_date as exit_date,
                label.label_10_available_date as evaluation_available_date,
                label.forward_return_10,
                row_number() over (
                    order by score.model_score desc, score.ts_code
                )::integer as candidate_rank
            from daily_linear_factor_score score
            join daily_forward_return_label label
              on label.ts_code = score.ts_code
             and label.factor_trade_date = score.trade_date
            join daily_bar signal_bar
              on signal_bar.ts_code = score.ts_code
             and signal_bar.trade_date = score.trade_date
            where score.calculation_run_id = %s
              and score.trade_date = %s
              and signal_bar.amount >= %s
              and label.entry_hfq_open is not null
              and label.exit_10_date is not null
              and label.label_10_available_date is not null
              and label.forward_return_10 is not null
            order by score.model_score desc, score.ts_code
            limit %s
            """,
            (
                base_run_id,
                trade_date,
                config.minimum_signal_amount_cny,
                config.retention_rank,
            ),
        ).fetchall()
        return cast(list[dict[str, Any]], rows)

    def _evaluate_variants(
        self,
        connection: Any,
        run_id: UUID,
        base_run_id: UUID,
        dates: list[date],
        config: TurnoverControlConfig,
    ) -> tuple[int, int]:
        connection.execute(
            "delete from turnover_control_rebalance_evaluation where run_id = %s",
            (run_id,),
        )
        connection.execute(
            "delete from turnover_control_rebalance_constituent where run_id = %s",
            (run_id,),
        )
        connection.commit()
        previous: dict[str, set[str]] = {
            CONTROL_VARIANT: set(),
            BUFFERED_VARIANT: set(),
        }
        rebalance_rows: list[tuple[Any, ...]] = []
        constituent_rows: list[tuple[Any, ...]] = []

        for index, trade_date in enumerate(dates, start=1):
            candidates = self._candidates(connection, base_run_id, trade_date, config)
            if len(candidates) < config.target_size:
                raise TurnoverControlError(
                    f"{trade_date.isoformat()}满足约束的候选证券不足目标持仓数"
                )
            by_code = {str(item["ts_code"]): item for item in candidates}
            control = candidates[: config.target_size]
            retained_codes = {code for code in previous[BUFFERED_VARIANT] if code in by_code}
            buffered = [item for item in candidates if str(item["ts_code"]) in retained_codes]
            buffered_codes = {str(item["ts_code"]) for item in buffered}
            for item in candidates:
                code = str(item["ts_code"])
                if len(buffered) >= config.target_size:
                    break
                if code not in buffered_codes:
                    buffered.append(item)
                    buffered_codes.add(code)

            selections = {
                CONTROL_VARIANT: control,
                BUFFERED_VARIANT: buffered,
            }
            for variant, selected in selections.items():
                current_codes = {str(item["ts_code"]) for item in selected}
                overlap = len(previous[variant] & current_codes)
                turnover = 1.0 if not previous[variant] else 1.0 - overlap / len(current_codes)
                gross_return = sum(float(item["forward_return_10"]) for item in selected) / len(
                    selected
                )
                friction_cost = turnover * config.round_trip_cost_bps / 10_000.0
                net_return = gross_return - friction_cost
                entry_date = max(item["entry_date"] for item in selected)
                exit_date = max(item["exit_date"] for item in selected)
                evaluation_available_date = max(
                    item["evaluation_available_date"] for item in selected
                )
                rebalance_rows.append(
                    (
                        run_id,
                        variant,
                        trade_date.year,
                        trade_date,
                        entry_date,
                        exit_date,
                        evaluation_available_date,
                        len(selected),
                        overlap,
                        turnover,
                        gross_return,
                        friction_cost,
                        net_return,
                    )
                )
                for item in selected:
                    code = str(item["ts_code"])
                    if variant == CONTROL_VARIANT:
                        reason = "top_rank"
                    elif code in retained_codes:
                        reason = "retained"
                    else:
                        reason = "buffer_fill"
                    constituent_rows.append(
                        (
                            run_id,
                            variant,
                            trade_date.year,
                            trade_date,
                            code,
                            item["candidate_rank"],
                            reason,
                            item["model_score"],
                            item["signal_amount_cny"],
                            item["entry_date"],
                            item["exit_date"],
                            item["evaluation_available_date"],
                            item["forward_return_10"],
                        )
                    )
                previous[variant] = current_codes

            if index % 25 == 0:
                self._set_progress(
                    connection,
                    run_id,
                    "evaluating_turnover_control",
                    min(75, 10 + round(index / len(dates) * 65)),
                )

        cursor = connection.cursor()
        cursor.executemany(
            """
            insert into turnover_control_rebalance_constituent(
                run_id, variant, fold_year, signal_trade_date,
                ts_code, candidate_rank, selection_reason,
                model_score, signal_amount_cny,
                entry_date, exit_date, evaluation_available_date,
                forward_return_10
            )
            values (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s
            )
            """,
            constituent_rows,
        )
        cursor.executemany(
            """
            insert into turnover_control_rebalance_evaluation(
                run_id, variant, fold_year, signal_trade_date,
                entry_date, exit_date, evaluation_available_date,
                selected_count, overlap_count, one_way_turnover,
                gross_return, friction_cost, net_return
            )
            values (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s
            )
            """,
            rebalance_rows,
        )
        connection.commit()
        return len(rebalance_rows), len(constituent_rows)

    def _summarize(self, connection: Any, run_id: UUID) -> None:
        connection.execute(
            "delete from turnover_control_period_metric where run_id = %s",
            (run_id,),
        )
        connection.execute(
            """
            insert into turnover_control_period_metric(
                run_id, variant, fold_label, fold_start, fold_end,
                rebalance_count, average_selected_count,
                average_one_way_turnover, mean_gross_return,
                mean_net_return, cumulative_gross_return,
                cumulative_net_return, positive_net_return_ratio,
                worst_net_return
            )
            select
                run_id,
                variant,
                'wf_' || fold_year::text,
                min(signal_trade_date),
                max(signal_trade_date),
                count(*)::integer,
                avg(selected_count)::double precision,
                avg(one_way_turnover)::double precision,
                avg(gross_return)::double precision,
                avg(net_return)::double precision,
                (exp(sum(ln(1 + gross_return))) - 1)::double precision,
                (exp(sum(ln(1 + net_return))) - 1)::double precision,
                avg(case when net_return > 0 then 1.0 else 0.0 end)
                    ::double precision,
                min(net_return)::double precision
            from turnover_control_rebalance_evaluation
            where run_id = %s
              and gross_return > -1
              and net_return > -1
            group by run_id, variant, fold_year
            """,
            (run_id,),
        )
        connection.execute(
            """
            insert into turnover_control_period_metric(
                run_id, variant, fold_label, fold_start, fold_end,
                rebalance_count, average_selected_count,
                average_one_way_turnover, mean_gross_return,
                mean_net_return, cumulative_gross_return,
                cumulative_net_return, positive_net_return_ratio,
                worst_net_return
            )
            select
                run_id,
                variant,
                'aggregate',
                min(signal_trade_date),
                max(signal_trade_date),
                count(*)::integer,
                avg(selected_count)::double precision,
                avg(one_way_turnover)::double precision,
                avg(gross_return)::double precision,
                avg(net_return)::double precision,
                (exp(sum(ln(1 + gross_return))) - 1)::double precision,
                (exp(sum(ln(1 + net_return))) - 1)::double precision,
                avg(case when net_return > 0 then 1.0 else 0.0 end)
                    ::double precision,
                min(net_return)::double precision
            from turnover_control_rebalance_evaluation
            where run_id = %s
              and gross_return > -1
              and net_return > -1
            group by run_id, variant
            """,
            (run_id,),
        )
        connection.commit()

    def _shadow_gate(self, connection: Any, run_id: UUID) -> bool:
        row = connection.execute(
            """
            with aggregate as (
                select
                    variant,
                    average_one_way_turnover,
                    mean_net_return,
                    cumulative_net_return,
                    positive_net_return_ratio
                from turnover_control_period_metric
                where run_id = %s and fold_label = 'aggregate'
            ),
            positive_folds as (
                select count(*)::integer as fold_count
                from turnover_control_period_metric
                where run_id = %s
                  and variant = %s
                  and fold_label <> 'aggregate'
                  and mean_net_return > 0
            )
            select
                buffered.average_one_way_turnover as buffered_turnover,
                control.average_one_way_turnover as control_turnover,
                buffered.mean_net_return,
                buffered.cumulative_net_return,
                buffered.positive_net_return_ratio,
                positive_folds.fold_count
            from aggregate buffered
            join aggregate control on control.variant = %s
            cross join positive_folds
            where buffered.variant = %s
            """,
            (
                run_id,
                run_id,
                BUFFERED_VARIANT,
                CONTROL_VARIANT,
                BUFFERED_VARIANT,
            ),
        ).fetchone()
        if row is None:
            return False
        return bool(
            float(row["buffered_turnover"]) <= 0.55
            and float(row["buffered_turnover"]) <= float(row["control_turnover"]) * 0.75
            and float(row["mean_net_return"]) > 0
            and float(row["cumulative_net_return"]) > 0
            and float(row["positive_net_return_ratio"]) > 0.5
            and int(row["fold_count"]) >= 4
        )

    def _set_progress(
        self,
        connection: Any,
        run_id: UUID,
        stage: str,
        progress: int,
    ) -> None:
        connection.execute(
            """
            update turnover_control_model_run
            set stage = %s, progress_percent = %s
            where id = %s
            """,
            (stage, progress, run_id),
        )
        connection.commit()

    def _mark_failed(self, run_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store, self.database_config) as connection:
                connection.execute(
                    """
                    update turnover_control_model_run
                    set status = 'failed',
                        governance_status = 'draft',
                        stage = 'failed',
                        error_message = %s,
                        completed_at = clock_timestamp()
                    where id = %s
                    """,
                    (f"{type(exc).__name__}: {str(exc)[:500]}", run_id),
                )
                connection.commit()
        except Exception:
            return
