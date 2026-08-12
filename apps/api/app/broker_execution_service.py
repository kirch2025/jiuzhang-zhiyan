from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations

MODEL_VERSION = "jz-broker-execution-v1.6.0"
LOCK_NAME = "jiuzhang_broker_execution_v16"
CENT = Decimal("0.01")
PRICE_TICK = Decimal("0.01")
ZERO = Decimal("0")
STAMP_CHANGE_DATE = date(2023, 8, 28)


class BrokerExecutionError(RuntimeError):
    """Raised when the frozen account execution simulation cannot run safely."""


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _rate(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Decimal("0.000000000001"))


def _floor_price(value: Decimal) -> Decimal:
    return value.quantize(PRICE_TICK, rounding=ROUND_FLOOR)


def _ceil_price(value: Decimal) -> Decimal:
    return value.quantize(PRICE_TICK, rounding=ROUND_CEILING)


@dataclass(frozen=True)
class BrokerExecutionConfig:
    initial_capital_cny: Decimal = Decimal("10000000")
    board_lot_size: int = 100
    commission_rate: Decimal = Decimal("0.00025")
    minimum_commission_cny: Decimal = Decimal("5")
    slippage_bps: Decimal = Decimal("5")
    max_participation_rate: Decimal = Decimal("0.05")

    def validate(self) -> None:
        expected = (
            self.initial_capital_cny == Decimal("10000000")
            and self.board_lot_size == 100
            and self.commission_rate == Decimal("0.00025")
            and self.minimum_commission_cny == Decimal("5")
            and self.slippage_bps == Decimal("5")
            and self.max_participation_rate == Decimal("0.05")
        )
        if not expected:
            raise BrokerExecutionError("V1.6只允许使用预注册的参考账户、费用、滑点和容量参数")


@dataclass
class Position:
    acquired_trade_date: date
    shares: int
    last_observed_trade_date: date
    last_raw_close: Decimal


@dataclass
class CashReceivable:
    event_key: str
    settlement_date: date
    amount: Decimal


@dataclass
class ShareReceivable:
    event_key: str
    acquired_trade_date: date
    settlement_date: date
    shares: int
    last_observed_trade_date: date
    last_raw_close: Decimal


class BrokerExecutionService:
    def __init__(
        self,
        *,
        store: EncryptedBootstrapStore | None = None,
        database_config: dict[str, Any] | None = None,
    ) -> None:
        self.store = store or EncryptedBootstrapStore()
        self.database_config = database_config

    def prepare(self, config: BrokerExecutionConfig) -> UUID:
        config.validate()
        run_id = uuid4()
        with open_database(self.store, self.database_config) as connection:
            apply_migrations(connection)
            lock = connection.execute(
                "select pg_try_advisory_lock(hashtext(%s)) as acquired",
                (LOCK_NAME,),
            ).fetchone()
            if not lock or not bool(lock["acquired"]):
                raise BrokerExecutionError("已有V1.6账户执行模拟正在运行")
            try:
                connection.execute(
                    """
                    update broker_execution_run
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
                    select
                        run.id,
                        run.evaluation_start,
                        run.evaluation_end,
                        run.target_size
                    from portfolio_nav_run run
                    where run.status='succeeded'
                      and run.governance_status='scenario_ready'
                      and run.readiness_passed=true
                    order by run.completed_at desc
                    limit 1
                    """
                ).fetchone()
                if base is None:
                    raise BrokerExecutionError("没有可绑定的V1.5 scenario_ready逐日净值运行")
                connection.execute(
                    """
                    insert into broker_execution_run(
                        id, base_nav_run_id, model_version,
                        status, governance_status, stage, progress_percent,
                        evaluation_start, evaluation_end,
                        initial_capital_cny, target_size, board_lot_size,
                        commission_rate, minimum_commission_cny,
                        slippage_bps, max_participation_rate, configuration
                    )
                    values (
                        %s, %s, %s, 'running', 'draft', 'prepared', 0,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        jsonb_build_object(
                            'model_parameter_change', false,
                            'lightgbm_upgrade', false,
                            'ledger_type', 'reference_account_execution',
                            'reference_account_only', true,
                            'simulation_only', true,
                            'automatic_signal_generation', true,
                            'automatic_simulated_execution', true,
                            'automatic_performance_attribution', true,
                            'broker_adapter_enabled', false,
                            'broker_order_submission_enabled', false,
                            'broker_statement_claim_forbidden', true,
                            'shorting_allowed', false,
                            'leverage_allowed', false,
                            'negative_cash_allowed', false,
                            'buy_lot_rule', '100_share_multiple',
                            'sell_odd_lot_rule', 'full_position_allowed',
                            'commission_rounding', 'fen_half_up',
                            'stamp_duty_side', 'sell_only',
                            'stamp_rate_before_2023_08_28', 0.001,
                            'stamp_rate_from_2023_08_28', 0.0005,
                            'execution_price', 'raw_open_adverse_5bps_tick',
                            'mark_price', 'raw_close',
                            'buy_capacity', 'partial_to_5pct_daily_amount',
                            'sell_capacity', 'all_or_none_5pct_daily_amount',
                            'corporate_action_accounting',
                                'ex_date_entitlement_settlement_date_posting',
                            'temporary_missing_mark', 'last_observable_carry',
                            'terminal_actual_nav_forbidden', true
                        )
                    )
                    """,
                    (
                        run_id,
                        base["id"],
                        MODEL_VERSION,
                        base["evaluation_start"],
                        base["evaluation_end"],
                        config.initial_capital_cny,
                        base["target_size"],
                        config.board_lot_size,
                        config.commission_rate,
                        config.minimum_commission_cny,
                        config.slippage_bps,
                        config.max_participation_rate,
                    ),
                )
                connection.commit()
            finally:
                connection.execute("select pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,))
        return run_id

    def run(self, run_id: UUID, config: BrokerExecutionConfig) -> None:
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
                            base_nav_run_id, evaluation_start,
                            evaluation_end, target_size
                        from broker_execution_run
                        where id=%s
                        """,
                        (run_id,),
                    ).fetchone()
                    if run is None:
                        raise BrokerExecutionError("V1.6账户执行模拟运行不存在")
                    self._set_progress(connection, run_id, "loading_frozen_lineage", 5)
                    self._clear_evidence(connection, run_id)
                    calendar = self._calendar(
                        connection,
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    if not calendar:
                        raise BrokerExecutionError("评估区间没有开放交易日")
                    orders = self._source_orders(connection, run["base_nav_run_id"])
                    terminal_episodes = self._terminal_episodes(connection, run["base_nav_run_id"])
                    actions = self._corporate_actions(
                        connection,
                        run["base_nav_run_id"],
                        run["evaluation_start"],
                        run["evaluation_end"],
                    )
                    counts = self._build_ledger(
                        connection=connection,
                        run_id=run_id,
                        calendar=calendar,
                        source_orders=orders,
                        terminal_episodes=terminal_episodes,
                        corporate_actions=actions,
                        target_size=int(run["target_size"]),
                        config=config,
                    )
                    expected = sum(len(items) for items in orders.values())
                    complete_source_audit = counts["source_audit_rows"] == expected
                    ready = bool(
                        complete_source_audit
                        and counts["missing_market_data"] == 0
                        and counts["negative_cash_days"] == 0
                        and counts["lot_violations"] == 0
                        and counts["participation_violations"] == 0
                        and counts["stamp_violations"] == 0
                        and counts["identity_breaks"] == 0
                    )
                    governed_complete = counts["terminal_days"] == 0
                    connection.execute(
                        """
                        update broker_execution_run
                        set status='succeeded',
                            governance_status=%s,
                            stage='completed',
                            progress_percent=100,
                            daily_row_count=%s,
                            position_row_count=%s,
                            source_audit_row_count=%s,
                            executed_order_count=%s,
                            blocked_source_count=%s,
                            source_skip_count=%s,
                            board_lot_rejection_count=%s,
                            capacity_limited_buy_count=%s,
                            cash_limited_buy_count=%s,
                            capacity_rejection_count=%s,
                            cash_rejection_count=%s,
                            path_skip_count=%s,
                            corporate_action_count=%s,
                            missing_market_data_count=%s,
                            negative_cash_day_count=%s,
                            lot_violation_count=%s,
                            participation_violation_count=%s,
                            stamp_duty_violation_count=%s,
                            accounting_identity_break_count=%s,
                            terminal_unresolved_day_count=%s,
                            governed_nav_complete=%s,
                            readiness_passed=%s,
                            completed_at=clock_timestamp()
                        where id=%s
                        """,
                        (
                            "scenario_ready" if ready else "incomplete",
                            counts["daily_rows"],
                            counts["position_rows"],
                            counts["source_audit_rows"],
                            counts["executed_orders"],
                            counts["blocked_source"],
                            counts["source_skips"],
                            counts["board_lot_rejections"],
                            counts["capacity_limited_buys"],
                            counts["cash_limited_buys"],
                            counts["capacity_rejections"],
                            counts["cash_rejections"],
                            counts["path_skips"],
                            counts["corporate_actions"],
                            counts["missing_market_data"],
                            counts["negative_cash_days"],
                            counts["lot_violations"],
                            counts["participation_violations"],
                            counts["stamp_violations"],
                            counts["identity_breaks"],
                            counts["terminal_days"],
                            governed_complete,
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
    def _calendar(connection: Any, start_date: date, end_date: date) -> list[date]:
        rows = connection.execute(
            """
            select cal_date
            from trade_calendar
            where exchange='SSE'
              and is_open=true
              and cal_date between %s and %s
            order by cal_date
            """,
            (start_date, end_date),
        ).fetchall()
        return [row["cal_date"] for row in rows]

    @staticmethod
    def _source_orders(connection: Any, base_nav_run_id: UUID) -> dict[date, list[dict[str, Any]]]:
        rows = connection.execute(
            """
            select
                trade_date,
                ledger_sequence,
                source_type,
                ts_code,
                side,
                source_executed,
                ledger_status,
                source_acquired_trade_date,
                restriction_reasons
            from portfolio_nav_trade_audit
            where run_id=%s
            order by trade_date, ledger_sequence
            """,
            (base_nav_run_id,),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["trade_date"], []).append(row)
        return grouped

    @staticmethod
    def _terminal_episodes(
        connection: Any, base_nav_run_id: UUID
    ) -> dict[tuple[str, date], dict[str, Any]]:
        rows = connection.execute(
            """
            select
                episode.ts_code,
                episode.acquired_trade_date,
                episode.delist_date,
                episode.resolution_status
            from terminal_position_episode episode
            join portfolio_nav_run nav
              on nav.terminal_position_run_id=episode.run_id
            where nav.id=%s
            """,
            (base_nav_run_id,),
        ).fetchall()
        return {(str(row["ts_code"]), row["acquired_trade_date"]): row for row in rows}

    @staticmethod
    def _corporate_actions(
        connection: Any,
        base_nav_run_id: UUID,
        start_date: date,
        end_date: date,
    ) -> dict[date, list[dict[str, Any]]]:
        rows = connection.execute(
            """
            select distinct on (
                event.ts_code, event.end_date, event.ex_date
            )
                event.event_key,
                event.ts_code,
                event.end_date,
                event.known_at,
                event.ex_date,
                event.pay_date,
                event.div_listdate,
                event.cash_div,
                event.cash_div_tax,
                (
                    coalesce(event.stk_div, 0)
                    + coalesce(event.stk_bo_rate, 0)
                    + coalesce(event.stk_co_rate, 0)
                ) as stock_distribution_rate
            from dividend_event event
            where event.quality_status='valid'
              and event.div_proc='实施'
              and event.ex_date between %s and %s
              and event.known_at <= event.ex_date
              and event.ts_code in (
                  select distinct audit.ts_code
                  from portfolio_nav_trade_audit audit
                  where audit.run_id=%s
              )
            order by
                event.ts_code,
                event.end_date,
                event.ex_date,
                event.imp_ann_date desc nulls last,
                event.ann_date desc,
                event.updated_at desc
            """,
            (start_date, end_date, base_nav_run_id),
        ).fetchall()
        grouped: dict[date, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["ex_date"], []).append(row)
        return grouped

    @staticmethod
    def _prices(
        connection: Any, trade_date: date, codes: set[str]
    ) -> dict[str, dict[str, Decimal]]:
        if not codes:
            return {}
        rows = connection.execute(
            """
            select ts_code, open, high, low, close, amount
            from daily_bar
            where trade_date=%s
              and quality_status='valid'
              and ts_code=any(%s)
            """,
            (trade_date, sorted(codes)),
        ).fetchall()
        return {
            str(row["ts_code"]): {
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "amount": row["amount"],
            }
            for row in rows
        }

    @staticmethod
    def _settlement_date(official_date: date | None, calendar: list[date]) -> date | None:
        if official_date is None:
            return None
        index = bisect_left(calendar, official_date)
        if index >= len(calendar):
            return official_date
        return calendar[index]

    @staticmethod
    def _commission(gross: Decimal, config: BrokerExecutionConfig) -> Decimal:
        if gross <= 0:
            return ZERO
        return _money(max(gross * config.commission_rate, config.minimum_commission_cny))

    @staticmethod
    def _stamp_rate(trade_date: date) -> Decimal:
        if trade_date < STAMP_CHANGE_DATE:
            return Decimal("0.001")
        return Decimal("0.0005")

    @staticmethod
    def _execution_price(
        side: str,
        bar: dict[str, Decimal],
        config: BrokerExecutionConfig,
    ) -> Decimal:
        slippage_rate = config.slippage_bps / Decimal("10000")
        if side == "BUY":
            adverse = _ceil_price(bar["open"] * (Decimal("1") + slippage_rate))
            high_tick = _floor_price(bar["high"])
            return min(adverse, high_tick)
        adverse = _floor_price(bar["open"] * (Decimal("1") - slippage_rate))
        low_tick = _ceil_price(bar["low"])
        return max(adverse, low_tick)

    @staticmethod
    def _is_terminal(
        code: str,
        acquired_date: date,
        trade_date: date,
        terminal_episodes: dict[tuple[str, date], dict[str, Any]],
    ) -> bool:
        episode = terminal_episodes.get((code, acquired_date))
        return bool(
            episode
            and episode["resolution_status"] == "delisted_unresolved"
            and episode["delist_date"] is not None
            and trade_date >= episode["delist_date"]
        )

    def _build_ledger(
        self,
        *,
        connection: Any,
        run_id: UUID,
        calendar: list[date],
        source_orders: dict[date, list[dict[str, Any]]],
        terminal_episodes: dict[tuple[str, date], dict[str, Any]],
        corporate_actions: dict[date, list[dict[str, Any]]],
        target_size: int,
        config: BrokerExecutionConfig,
        initial_cash: Decimal | None = None,
        initial_positions: dict[str, Position] | None = None,
        initial_cash_receivables: dict[str, CashReceivable] | None = None,
        initial_share_receivables: dict[str, ShareReceivable] | None = None,
        previous_observable_nav: Decimal | None = None,
        previous_stress_nav: Decimal | None = None,
        previous_governed_nav: Decimal | None = None,
        settlement_calendar: list[date] | None = None,
    ) -> dict[str, int]:
        cash = _money(initial_cash if initial_cash is not None else config.initial_capital_cny)
        positions = dict(initial_positions or {})
        cash_receivables = dict(initial_cash_receivables or {})
        share_receivables = dict(initial_share_receivables or {})
        if previous_observable_nav is None:
            previous_observable_nav = cash
        if previous_stress_nav is None:
            previous_stress_nav = cash
        if previous_governed_nav is None and initial_cash is None:
            previous_governed_nav = cash
        action_settlement_calendar = settlement_calendar or calendar
        counts = {
            "daily_rows": 0,
            "position_rows": 0,
            "source_audit_rows": 0,
            "executed_orders": 0,
            "blocked_source": 0,
            "source_skips": 0,
            "board_lot_rejections": 0,
            "capacity_limited_buys": 0,
            "cash_limited_buys": 0,
            "capacity_rejections": 0,
            "cash_rejections": 0,
            "path_skips": 0,
            "corporate_actions": 0,
            "missing_market_data": 0,
            "negative_cash_days": 0,
            "lot_violations": 0,
            "participation_violations": 0,
            "stamp_violations": 0,
            "identity_breaks": 0,
            "terminal_days": 0,
        }
        daily_rows: list[tuple[Any, ...]] = []
        position_rows: list[tuple[Any, ...]] = []
        order_rows: list[tuple[Any, ...]] = []
        action_rows: list[tuple[Any, ...]] = []

        for day_index, trade_date in enumerate(calendar, start=1):
            opening_cash = cash
            dividend_received = ZERO
            buy_gross = ZERO
            sell_gross = ZERO
            commission_total = ZERO
            stamp_total = ZERO
            slippage_total = ZERO
            day_executed = 0
            day_rejected = 0
            day_orders = source_orders.get(trade_date, [])
            day_actions = corporate_actions.get(trade_date, [])
            codes = set(positions)
            codes.update(receivable_code.split("|", 1)[0] for receivable_code in share_receivables)
            codes.update(str(row["ts_code"]) for row in day_orders)
            codes.update(str(row["ts_code"]) for row in day_actions)
            prices = self._prices(connection, trade_date, codes)

            for key, cash_item in list(cash_receivables.items()):
                if cash_item.settlement_date <= trade_date:
                    cash = _money(cash + cash_item.amount)
                    dividend_received = _money(dividend_received + cash_item.amount)
                    del cash_receivables[key]

            for key, share_item in list(share_receivables.items()):
                if share_item.settlement_date > trade_date:
                    continue
                code = key.split("|", 1)[0]
                position = positions.get(code)
                current_close = prices.get(code, {}).get("close")
                if position is None:
                    if current_close is None:
                        current_close = share_item.last_raw_close
                        observed_date = share_item.last_observed_trade_date
                    else:
                        observed_date = trade_date
                    positions[code] = Position(
                        acquired_trade_date=share_item.acquired_trade_date,
                        shares=share_item.shares,
                        last_observed_trade_date=observed_date,
                        last_raw_close=current_close,
                    )
                else:
                    position.shares += share_item.shares
                del share_receivables[key]

            for action in day_actions:
                code = str(action["ts_code"])
                position = positions.get(code)
                if position is None:
                    continue
                entitled = position.shares
                cash_per_share = (
                    action["cash_div_tax"]
                    if action["cash_div_tax"] is not None
                    else action["cash_div"]
                ) or ZERO
                stock_rate = action["stock_distribution_rate"] or ZERO
                cash_amount = _money(Decimal(entitled) * cash_per_share)
                raw_stock = Decimal(entitled) * stock_rate
                pending_shares = int(raw_stock.to_integral_value(rounding=ROUND_FLOOR))
                discarded = raw_stock - Decimal(pending_shares)
                cash_settlement = self._settlement_date(
                    action["pay_date"], action_settlement_calendar
                )
                share_settlement = self._settlement_date(
                    action["div_listdate"], action_settlement_calendar
                )
                incomplete = bool(
                    (cash_amount > 0 and cash_settlement is None)
                    or (pending_shares > 0 and share_settlement is None)
                )
                settled_same_day = True
                event_key = str(action["event_key"])
                if cash_amount > 0 and cash_settlement is not None:
                    if cash_settlement <= trade_date:
                        cash = _money(cash + cash_amount)
                        dividend_received = _money(dividend_received + cash_amount)
                    else:
                        cash_receivables[f"{code}|{event_key}"] = CashReceivable(
                            event_key=event_key,
                            settlement_date=cash_settlement,
                            amount=cash_amount,
                        )
                        settled_same_day = False
                if pending_shares > 0 and share_settlement is not None:
                    if share_settlement <= trade_date:
                        position.shares += pending_shares
                    else:
                        share_receivables[f"{code}|{event_key}"] = ShareReceivable(
                            event_key=event_key,
                            acquired_trade_date=(position.acquired_trade_date),
                            settlement_date=share_settlement,
                            shares=pending_shares,
                            last_observed_trade_date=(position.last_observed_trade_date),
                            last_raw_close=position.last_raw_close,
                        )
                        settled_same_day = False
                if incomplete:
                    accounting_status = "data_incomplete"
                elif cash_amount == 0 and pending_shares == 0:
                    accounting_status = "no_economic_distribution"
                elif settled_same_day:
                    accounting_status = "settled_same_day"
                else:
                    accounting_status = "receivable_recorded"
                action_rows.append(
                    (
                        run_id,
                        event_key,
                        code,
                        position.acquired_trade_date,
                        trade_date,
                        cash_settlement,
                        share_settlement,
                        entitled,
                        cash_per_share,
                        cash_amount,
                        stock_rate,
                        pending_shares,
                        discarded,
                        accounting_status,
                    )
                )
                counts["corporate_actions"] += 1
                if incomplete:
                    counts["missing_market_data"] += 1

            open_position_value = ZERO
            for code, position in positions.items():
                open_price = prices.get(code, {}).get("open", position.last_raw_close)
                open_position_value = _money(
                    open_position_value + _money(Decimal(position.shares) * open_price)
                )
            open_pending_value = ZERO
            for key, pending_item in share_receivables.items():
                code = key.split("|", 1)[0]
                pending_open = prices.get(code, {}).get("open")
                open_price = (
                    pending_open if pending_open is not None else pending_item.last_raw_close
                )
                open_pending_value = _money(
                    open_pending_value + _money(Decimal(pending_item.shares) * open_price)
                )
            cash_receivable_total = _money(
                sum(
                    (item.amount for item in cash_receivables.values()),
                    ZERO,
                )
            )
            pretrade_nav = _money(
                cash + cash_receivable_total + open_position_value + open_pending_value
            )
            target_notional = _money(pretrade_nav / Decimal(target_size))

            for order in day_orders:
                code = str(order["ts_code"])
                side = str(order["side"])
                source_status = str(order["ledger_status"])
                status = "blocked_source_order"
                requested_shares: int | None = None
                executed_shares: int | None = None
                raw_open: Decimal | None = None
                execution_price: Decimal | None = None
                daily_amount: Decimal | None = None
                gross = ZERO
                participation: Decimal | None = None
                commission = ZERO
                stamp_rate = ZERO
                stamp = ZERO
                slippage = ZERO
                cash_delta = ZERO
                reasons = list(order["restriction_reasons"] or [])
                bar = prices.get(code)

                if source_status == "blocked_source_order":
                    counts["blocked_source"] += 1
                elif not source_status.startswith("executed"):
                    status = "source_skip"
                    counts["source_skips"] += 1
                elif bar is None or bar["amount"] is None:
                    status = "data_incomplete"
                    reasons.append("missing_raw_ohlc_or_daily_amount")
                    counts["missing_market_data"] += 1
                    day_rejected += 1
                else:
                    raw_open = bar["open"]
                    daily_amount = bar["amount"]
                    execution_price = self._execution_price(side, bar, config)
                    capacity = _money(daily_amount * config.max_participation_rate)
                    if side == "BUY":
                        if code in positions:
                            status = "skipped_existing_position"
                            counts["path_skips"] += 1
                        else:
                            lot = config.board_lot_size
                            requested_shares = int(target_notional / execution_price) // lot * lot
                            if requested_shares <= 0:
                                status = "rejected_board_lot"
                                reasons.append("target_below_one_board_lot")
                                counts["board_lot_rejections"] += 1
                                day_rejected += 1
                            else:
                                capacity_shares = int(capacity / execution_price) // lot * lot
                                candidate = min(requested_shares, capacity_shares)
                                capacity_limited = candidate < requested_shares
                                if candidate <= 0:
                                    status = "rejected_capacity_all_or_none"
                                    reasons.append("daily_amount_capacity_below_one_lot")
                                    counts["capacity_rejections"] += 1
                                    day_rejected += 1
                                else:
                                    cash_limited = False
                                    while candidate > 0:
                                        candidate_gross = _money(
                                            Decimal(candidate) * execution_price
                                        )
                                        candidate_commission = self._commission(
                                            candidate_gross, config
                                        )
                                        if candidate_gross + candidate_commission <= cash:
                                            break
                                        candidate -= lot
                                        cash_limited = True
                                    if candidate <= 0:
                                        status = "rejected_cash"
                                        reasons.append("cash_below_one_board_lot_and_fee")
                                        counts["cash_rejections"] += 1
                                        day_rejected += 1
                                    else:
                                        executed_shares = candidate
                                        gross = _money(Decimal(candidate) * execution_price)
                                        commission = self._commission(gross, config)
                                        cash_delta = -_money(gross + commission)
                                        cash = _money(cash + cash_delta)
                                        close_price = bar["close"]
                                        positions[code] = Position(
                                            acquired_trade_date=trade_date,
                                            shares=candidate,
                                            last_observed_trade_date=trade_date,
                                            last_raw_close=close_price,
                                        )
                                        if cash_limited:
                                            status = "executed_cash_limited"
                                            counts["cash_limited_buys"] += 1
                                        elif capacity_limited:
                                            status = "executed_capacity_limited"
                                            counts["capacity_limited_buys"] += 1
                                        else:
                                            status = "executed"
                                        buy_gross = _money(buy_gross + gross)
                    else:
                        position = positions.get(code)
                        if position is None:
                            status = "skipped_no_position"
                            counts["path_skips"] += 1
                        else:
                            requested_shares = position.shares
                            candidate_gross = _money(Decimal(position.shares) * execution_price)
                            if candidate_gross > capacity:
                                status = "rejected_capacity_all_or_none"
                                reasons.append("full_position_exceeds_daily_capacity")
                                counts["capacity_rejections"] += 1
                                day_rejected += 1
                            else:
                                executed_shares = position.shares
                                gross = candidate_gross
                                commission = self._commission(gross, config)
                                stamp_rate = self._stamp_rate(trade_date)
                                stamp = _money(gross * stamp_rate)
                                cash_delta = _money(gross - commission - stamp)
                                cash = _money(cash + cash_delta)
                                del positions[code]
                                status = "executed"
                                sell_gross = _money(sell_gross + gross)

                    if executed_shares is not None:
                        day_executed += 1
                        counts["executed_orders"] += 1
                        commission_total = _money(commission_total + commission)
                        stamp_total = _money(stamp_total + stamp)
                        slippage = _money(
                            abs(execution_price - raw_open) * Decimal(executed_shares)
                        )
                        slippage_total = _money(slippage_total + slippage)
                        participation = _rate(gross / daily_amount)
                        if side == "BUY" and executed_shares % config.board_lot_size != 0:
                            counts["lot_violations"] += 1
                        if (
                            participation is not None
                            and participation > config.max_participation_rate
                        ):
                            counts["participation_violations"] += 1
                        expected_stamp = self._stamp_rate(trade_date) if side == "SELL" else ZERO
                        if stamp_rate != expected_stamp:
                            counts["stamp_violations"] += 1

                order_rows.append(
                    (
                        run_id,
                        trade_date,
                        int(order["ledger_sequence"]),
                        str(order["source_type"]),
                        source_status,
                        code,
                        side,
                        requested_shares,
                        executed_shares,
                        raw_open,
                        execution_price,
                        daily_amount,
                        gross,
                        participation,
                        commission,
                        stamp_rate,
                        stamp,
                        slippage,
                        cash_delta,
                        status,
                        reasons,
                    )
                )
                counts["source_audit_rows"] += 1

            observable_position_value = ZERO
            stress_position_value = ZERO
            stale_count = 0
            terminal_count = 0
            pending_by_code: dict[str, int] = {}
            pending_meta: dict[str, ShareReceivable] = {}
            for key, pending_item in share_receivables.items():
                code = key.split("|", 1)[0]
                pending_by_code[code] = pending_by_code.get(code, 0) + pending_item.shares
                pending_meta.setdefault(code, pending_item)

            for code in sorted(set(positions) | set(pending_by_code)):
                position = positions.get(code)
                pending = pending_by_code.get(code, 0)
                fallback = position or pending_meta[code]
                current_close = prices.get(code, {}).get("close")
                if current_close is not None:
                    raw_close = current_close
                    observed_date = trade_date
                    if position is not None:
                        position.last_raw_close = current_close
                        position.last_observed_trade_date = trade_date
                    for key, pending_item in share_receivables.items():
                        if key.startswith(f"{code}|"):
                            pending_item.last_raw_close = current_close
                            pending_item.last_observed_trade_date = trade_date
                else:
                    raw_close = fallback.last_raw_close
                    observed_date = fallback.last_observed_trade_date
                acquired_date = fallback.acquired_trade_date
                terminal = self._is_terminal(
                    code,
                    acquired_date,
                    trade_date,
                    terminal_episodes,
                )
                if terminal:
                    mark_status = "terminal_unresolved"
                    terminal_count += 1
                elif current_close is None:
                    mark_status = "stale_carried"
                    stale_count += 1
                else:
                    mark_status = "observed"
                actual_shares = position.shares if position is not None else 0
                total_shares = actual_shares + pending
                observable_value = _money(Decimal(total_shares) * raw_close)
                stress_value = ZERO if terminal else observable_value
                observable_position_value = _money(observable_position_value + observable_value)
                stress_position_value = _money(stress_position_value + stress_value)
                position_rows.append(
                    (
                        run_id,
                        trade_date,
                        code,
                        acquired_date,
                        actual_shares,
                        pending,
                        mark_status,
                        observed_date,
                        raw_close,
                        observable_value,
                        stress_value,
                        None,
                    )
                )

            cash_receivable_total = _money(
                sum(
                    (item.amount for item in cash_receivables.values()),
                    ZERO,
                )
            )
            observable_nav = _money(cash + cash_receivable_total + observable_position_value)
            stress_nav = _money(cash + cash_receivable_total + stress_position_value)
            governed_nav = None if terminal_count else observable_nav
            observable_return = _rate(
                observable_nav / previous_observable_nav - Decimal("1")
                if previous_observable_nav != 0
                else None
            )
            stress_return = _rate(
                stress_nav / previous_stress_nav - Decimal("1")
                if previous_stress_nav != 0
                else None
            )
            governed_return = _rate(
                governed_nav / previous_governed_nav - Decimal("1")
                if governed_nav is not None
                and previous_governed_nav is not None
                and previous_governed_nav != 0
                else None
            )
            observable_residual = _money(
                observable_nav - cash - cash_receivable_total - observable_position_value
            )
            stress_residual = _money(
                stress_nav - cash - cash_receivable_total - stress_position_value
            )
            expected_closing_cash = _money(
                opening_cash
                + dividend_received
                + sell_gross
                - buy_gross
                - commission_total
                - stamp_total
            )
            if observable_residual != 0 or stress_residual != 0 or expected_closing_cash != cash:
                counts["identity_breaks"] += 1
            if cash < 0:
                counts["negative_cash_days"] += 1
            if terminal_count:
                valuation_status = "terminal_unresolved"
                counts["terminal_days"] += 1
            elif stale_count:
                valuation_status = "stale_mark"
            else:
                valuation_status = "complete"

            row_start = len(position_rows) - len(set(positions) | set(pending_by_code))
            for row_index in range(row_start, len(position_rows)):
                row = position_rows[row_index]
                value = row[9]
                weight = _rate(value / observable_nav if observable_nav != 0 else None)
                position_rows[row_index] = (*row[:-1], weight)

            daily_rows.append(
                (
                    run_id,
                    trade_date,
                    opening_cash,
                    dividend_received,
                    buy_gross,
                    sell_gross,
                    commission_total,
                    stamp_total,
                    slippage_total,
                    cash,
                    cash_receivable_total,
                    _money(
                        sum(
                            (
                                Decimal(item.shares) * item.last_raw_close
                                for item in share_receivables.values()
                            ),
                            ZERO,
                        )
                    ),
                    observable_position_value,
                    stress_position_value,
                    observable_nav,
                    stress_nav,
                    governed_nav,
                    observable_return,
                    stress_return,
                    governed_return,
                    len(set(positions) | set(pending_by_code)),
                    stale_count,
                    terminal_count,
                    len(cash_receivables),
                    len(share_receivables),
                    day_executed,
                    day_rejected,
                    valuation_status,
                    observable_residual,
                    stress_residual,
                )
            )
            counts["daily_rows"] += 1
            counts["position_rows"] += len(set(positions) | set(pending_by_code))
            previous_observable_nav = observable_nav
            previous_stress_nav = stress_nav
            previous_governed_nav = governed_nav

            if day_index % 50 == 0 or day_index == len(calendar):
                self._flush(
                    connection,
                    daily_rows,
                    position_rows,
                    order_rows,
                    action_rows,
                )
                daily_rows.clear()
                position_rows.clear()
                order_rows.clear()
                action_rows.clear()
                self._set_progress(
                    connection,
                    run_id,
                    f"building_account_ledger:{day_index}/{len(calendar)}",
                    min(96, 10 + round(day_index / len(calendar) * 86)),
                )
        return counts

    @staticmethod
    def _flush(
        connection: Any,
        daily_rows: list[tuple[Any, ...]],
        position_rows: list[tuple[Any, ...]],
        order_rows: list[tuple[Any, ...]],
        action_rows: list[tuple[Any, ...]],
    ) -> None:
        cursor = connection.cursor()
        if daily_rows:
            cursor.executemany(
                """
                insert into broker_execution_daily(
                    run_id, trade_date, opening_cash,
                    dividend_cash_received, buy_gross_amount,
                    sell_gross_amount, commission_amount,
                    stamp_duty_amount, slippage_cost, closing_cash,
                    cash_dividend_receivable, share_receivable_value,
                    observable_position_value, stress_position_value,
                    observable_nav, zero_recovery_stress_nav, governed_nav,
                    observable_daily_return, stress_daily_return,
                    governed_daily_return, position_count, stale_mark_count,
                    terminal_unresolved_count, pending_cash_event_count,
                    pending_share_event_count, executed_order_count,
                    rejected_order_count, valuation_status,
                    observable_identity_residual, stress_identity_residual
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                daily_rows,
            )
        if position_rows:
            cursor.executemany(
                """
                insert into broker_execution_position_daily(
                    run_id, trade_date, ts_code, acquired_trade_date,
                    share_quantity, pending_share_quantity, mark_status,
                    last_observed_trade_date, raw_close_used,
                    observable_market_value, stress_market_value,
                    observable_weight
                )
                values (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                position_rows,
            )
        if order_rows:
            cursor.executemany(
                """
                insert into broker_execution_order_audit(
                    run_id, trade_date, ledger_sequence,
                    source_type, source_ledger_status, ts_code, side,
                    requested_share_quantity, executed_share_quantity,
                    raw_open, execution_price, daily_amount_cny,
                    gross_amount, participation_rate, commission_amount,
                    stamp_duty_rate, stamp_duty_amount, slippage_cost,
                    cash_delta, execution_status, audit_reasons
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    to_jsonb(%s::text[])
                )
                """,
                order_rows,
            )
        if action_rows:
            cursor.executemany(
                """
                insert into broker_execution_corporate_action(
                    run_id, event_key, ts_code, acquired_trade_date,
                    ex_date, cash_settlement_date, share_settlement_date,
                    entitled_share_quantity, cash_dividend_per_share,
                    cash_receivable_amount, stock_distribution_rate,
                    pending_share_quantity, discarded_fractional_share,
                    accounting_status
                )
                values (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s
                )
                """,
                action_rows,
            )
        connection.commit()

    @staticmethod
    def _clear_evidence(connection: Any, run_id: UUID) -> None:
        for table in (
            "broker_execution_corporate_action",
            "broker_execution_order_audit",
            "broker_execution_position_daily",
            "broker_execution_daily",
        ):
            connection.execute(f"delete from {table} where run_id=%s", (run_id,))
        connection.commit()

    @staticmethod
    def _set_progress(connection: Any, run_id: UUID, stage: str, percent: int) -> None:
        connection.execute(
            """
            update broker_execution_run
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
                    update broker_execution_run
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
