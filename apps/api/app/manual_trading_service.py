from __future__ import annotations

import hashlib
import json
import time as monotonic_time
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from threading import RLock
from typing import Any, cast
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .backtest_center_service import BacktestCenterService
from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations
from .screener_service import ScreenerService

ACCOUNT_CODE = "manual-20260810"
ACCOUNT_ID = uuid5(NAMESPACE_URL, f"jiuzhang://manual-account/{ACCOUNT_CODE}")
START_TRADE_DATE = date(2026, 8, 10)
INITIAL_CAPITAL = Decimal("200000.00")
TOTAL_POSITION_LIMIT = Decimal("0.20")
SINGLE_POSITION_LIMIT = Decimal("0.05")
MODEL_TRIAL_TOTAL_LIMIT = Decimal("0.05")
MODEL_TRIAL_SINGLE_LIMIT = Decimal("0.01")
MAXIMUM_HOLDING_COUNT = 3
BOARD_LOT = 100
PRECHECK_TTL_SECONDS = 300
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
CENT = Decimal("0.01")
MANUAL_FEE_POLICY_VERSION = "cn-a-share-manual-v1.0"
COMMISSION_RATE = Decimal("0.00025")
MINIMUM_COMMISSION_CNY = Decimal("5.00")
STAMP_DUTY_SELL_RATE = Decimal("0.0005")
A_SHARE_TRANSFER_FEE_RATE = Decimal("0.00001")
PER_TRADE_RISK_BUDGET_RATE = Decimal("0.005")
INDUSTRY_POSITION_LIMIT_RATE = Decimal("0.15")
RISK_LINE_FALLBACK_RATE = Decimal("0.08")
MANUAL_OVERVIEW_CACHE_SECONDS = 30.0
_manual_overview_cache_lock = RLock()
_manual_overview_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def invalidate_manual_overview_cache() -> None:
    with _manual_overview_cache_lock:
        _manual_overview_cache.clear()


def _cash_confirmation_state(
    connection: Any,
    *,
    account_id: UUID,
    trade_date_value: date,
) -> dict[str, Any] | None:
    """Return the latest confirmation and invalidate it after a later cash flow."""
    row = connection.execute(
        """
        select confirmation.*,
               not exists (
                   select 1 from manual_account_cash_flow flow
                   where flow.account_id=confirmation.account_id
                     and flow.created_at > confirmation.confirmed_at
               ) as no_later_cash_flow
        from manual_account_daily_cash_confirmation confirmation
        where confirmation.account_id=%s and confirmation.trade_date=%s
        order by confirmation.confirmed_at desc
        limit 1
        """,
        (account_id, trade_date_value),
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["valid_for_pretrade"] = bool(
        result["confirmation_status"] == "matched"
        and result["no_later_cash_flow"]
    )
    return result


def _is_a_share_order_entry_time(value: time) -> bool:
    """Return whether Shanghai/Shenzhen A-shares accept auction orders."""
    return (
        time(9, 15) <= value <= time(9, 25)
        or time(9, 30) <= value <= time(11, 30)
        or time(13, 0) <= value <= time(15, 0)
    )


def _is_a_share_execution_time(value: time) -> bool:
    """Return whether a broker fill can be timestamped in an auction session."""
    return (
        value == time(9, 25)
        or time(9, 30) <= value <= time(11, 30)
        or time(13, 0) <= value <= time(14, 57)
        or value == time(15, 0)
    )


class ManualTradingError(RuntimeError):
    """Raised when a manual-account invariant or trade gate is violated."""


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(value: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _rate(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP)


def _board_lot_floor(value: Decimal) -> int:
    """Round a positive share allowance down to the A-share board lot."""
    if value <= 0:
        return 0
    return (int(value) // BOARD_LOT) * BOARD_LOT


def _suggested_position_range(regime_code: str | None) -> tuple[Decimal, Decimal]:
    """Return an advisory range that never exceeds the frozen account cap."""
    ranges = {
        "broad_risk_on": (Decimal("0.12"), Decimal("0.20")),
        "trend_pullback": (Decimal("0.08"), Decimal("0.16")),
        "breadth_rebound": (Decimal("0.06"), Decimal("0.12")),
        "risk_off": (Decimal("0.00"), Decimal("0.08")),
    }
    return ranges.get(regime_code or "", (Decimal("0.05"), Decimal("0.10")))


def _next_trade_calendar_floor(value: datetime) -> date:
    """Return the earliest calendar date that may still be traded manually."""
    local_value = value.astimezone(SHANGHAI_TZ)
    return local_value.date() + (
        timedelta(days=1)
        if local_value.time().replace(tzinfo=None) > time(15, 0)
        else timedelta(0)
    )


def _advisory_budget(nav: Decimal, rate: Decimal) -> Decimal:
    """Calculate an advisory position budget from the current observable NAV."""
    return _money(max(nav, Decimal("0")) * rate)


def _marked_position_values(
    connection: Any,
    open_rows: list[Any],
    trade_date_value: date,
) -> dict[str, Decimal]:
    """Value open positions using the latest authoritative close available at the PIT date."""
    values: dict[str, Decimal] = {}
    for item in open_rows:
        mark = connection.execute(
            """
            select close from daily_bar
            where ts_code=%s and trade_date<=%s and quality_status='valid'
            order by trade_date desc limit 1
            """,
            (item["ts_code"], trade_date_value),
        ).fetchone()
        value = (
            Decimal(item["shares"] or 0) * Decimal(mark["close"])
            if mark and mark["close"] is not None
            else Decimal(item["remaining_cost"] or 0)
        )
        code = str(item["ts_code"])
        values[code] = values.get(code, Decimal("0")) + value
    return values


def _json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime, UUID, Decimal)):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


def _manual_fee_quote(
    *,
    side: str,
    shares: int,
    execution_price: Decimal,
) -> dict[str, Any]:
    if side not in {"BUY", "SELL"}:
        raise ManualTradingError("成交方向必须为买入或卖出")
    if shares <= 0 or execution_price <= 0:
        raise ManualTradingError("成交数量和成交价格必须大于0")
    gross = _money(execution_price * Decimal(shares))
    commission = _money(max(gross * COMMISSION_RATE, MINIMUM_COMMISSION_CNY))
    stamp_duty = (
        _money(gross * STAMP_DUTY_SELL_RATE)
        if side == "SELL"
        else Decimal("0.00")
    )
    transfer_fee = _money(gross * A_SHARE_TRANSFER_FEE_RATE)
    total_fee = _money(commission + stamp_duty + transfer_fee)
    cash_delta = _money(
        (-gross - total_fee) if side == "BUY" else (gross - total_fee)
    )
    policy_snapshot = {
        "policy_version": MANUAL_FEE_POLICY_VERSION,
        "instrument_scope": "cn_a_share_sh_sz",
        "commission_rate": str(COMMISSION_RATE),
        "minimum_commission_cny": str(MINIMUM_COMMISSION_CNY),
        "commission_basis": "account_research_template_pending_broker_reconciliation",
        "stamp_duty_sell_rate": str(STAMP_DUTY_SELL_RATE),
        "stamp_duty_basis": "statutory_seller_only_from_2023_08_28",
        "transfer_fee_rate": str(A_SHARE_TRANSFER_FEE_RATE),
        "transfer_fee_basis": "chinaclear_a_share_bilateral",
        "rounding": "cny_cent_half_up",
    }
    quote_payload = {
        "side": side,
        "share_quantity": shares,
        "execution_price": str(execution_price),
        "gross_amount_cny": str(gross),
        "commission_cny": str(commission),
        "stamp_duty_cny": str(stamp_duty),
        "transfer_fee_cny": str(transfer_fee),
        "total_fee_cny": str(total_fee),
        "cash_delta_cny": str(cash_delta),
        "policy_snapshot": policy_snapshot,
    }
    return {
        **quote_payload,
        "quote_fingerprint": _fingerprint(quote_payload),
        "fee_source": "system_standard_estimate",
        "requires_user_confirmation": True,
        "result_boundary": (
            "法定税费按现行A股规则计算；佣金按账户研究模板估算，"
            "最终以券商交割单逐笔对账为准。"
        ),
    }


class ManualTradingService:
    def __init__(self, store: EncryptedBootstrapStore | None = None) -> None:
        self.store = store or EncryptedBootstrapStore()

    def initialize(self, actor: str) -> dict[str, Any]:
        # Ensures the immutable short/medium/long research definitions exist first.
        BacktestCenterService(store=self.store).readiness()
        configuration = {
            "account_purpose": "human_directed_manual_execution_research",
            "account_role": "primary_performance_account",
            "configuration_version": "manual-account-v1.2-continuous-observation",
            "initialization_date": "2026-08-08",
            "start_trade_date": str(START_TRADE_DATE),
            "initial_capital_cny": str(INITIAL_CAPITAL),
            "advisory_total_position_rate": str(TOTAL_POSITION_LIMIT),
            "advisory_single_position_rate": str(SINGLE_POSITION_LIMIT),
            "advisory_holding_count": MAXIMUM_HOLDING_COUNT,
            "risk_controls_mode": "advisory_with_human_acknowledgement",
            "board_lot_size": BOARD_LOT,
            "order_mode": "manual_limit_only",
            "broker_order_submission": "forbidden",
            "automatic_order_allowed": False,
            "leverage_allowed": False,
            "shorting_allowed": False,
            "fee_source": "actual_broker_fill_preferred",
            "slippage_rule": "actual_fill_minus_pretrade_reference",
            "pretrade_check_ttl_seconds": PRECHECK_TTL_SECONDS,
            "recommended_observation_windows": ["09:40-10:30", "13:30-14:30"],
            "operating_window_is_hard_gate": False,
            "review_checkpoints_trade_days": [1, 3, 5, 10],
            "day_20_role": "research_comparison_only",
            "profitability_required_for_manual_release": False,
            "post_exit_review": "automatic_on_full_exit",
            "benchmark": "internal_equal_weight_plus_security_industry_when_available",
            "evidence_boundary": (
                "The account records human-entered external broker fills only. "
                "It never creates, routes or submits an order."
            ),
        }
        fingerprint = _fingerprint(configuration)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            existing = connection.execute(
                "select * from manual_trading_account where id=%s",
                (ACCOUNT_ID,),
            ).fetchone()
            if existing is None:
                connection.execute(
                    """
                    insert into manual_trading_account(
                        id, account_code, account_name, lifecycle_status,
                        start_trade_date, initial_capital_cny, cash_balance_cny,
                        total_position_limit_rate, single_position_limit_rate,
                        maximum_holding_count, board_lot_size, order_mode,
                        automatic_order_allowed, leverage_allowed, shorting_allowed,
                        post_exit_review_mode, configuration,
                        configuration_fingerprint, created_by
                    ) values (
                        %s, %s, %s, 'active', %s, %s, %s,
                        %s, %s, %s, %s, 'manual_limit_only',
                        false, false, false, 'automatic_on_full_exit',
                        %s, %s, %s
                    )
                    """,
                    (
                        ACCOUNT_ID,
                        ACCOUNT_CODE,
                        "2026-08-10人工实操账户",
                        START_TRADE_DATE,
                        INITIAL_CAPITAL,
                        INITIAL_CAPITAL,
                        TOTAL_POSITION_LIMIT,
                        SINGLE_POSITION_LIMIT,
                        MAXIMUM_HOLDING_COUNT,
                        BOARD_LOT,
                        Jsonb(configuration),
                        fingerprint,
                        actor,
                    ),
                )
            elif Decimal(existing["initial_capital_cny"]) != INITIAL_CAPITAL:
                raise ManualTradingError("人工实操账户已存在，但初始资金不是已确认的20万元")
            elif str(existing["configuration_fingerprint"]) != fingerprint:
                fill_count = connection.execute(
                    "select count(*) as count from manual_trade_fill where account_id=%s",
                    (ACCOUNT_ID,),
                ).fetchone()
                assert fill_count is not None
                if int(fill_count["count"]) > 0:
                    raise ManualTradingError("人工账户已有成交，禁止原位改写历史配置")
                connection.execute(
                    """
                    update manual_trading_account
                    set lifecycle_status='active', risk_controls_mode='advisory',
                        performance_primary=true, configuration=%s,
                        configuration_fingerprint=%s,
                        updated_at=clock_timestamp()
                    where id=%s
                    """,
                    (Jsonb(configuration), fingerprint, ACCOUNT_ID),
                )

            profiles = connection.execute(
                """
                select id, strategy_code, strategy_name, version, horizon_profile,
                       lifecycle_status, configuration, configuration_fingerprint
                from backtest_strategy_version
                where (strategy_code, version) in (
                    ('jz-multifactor-short', '2.0.0-draft'),
                    ('jz-multifactor-medium', '2.0.0-draft'),
                    ('jz-quality-value-long', '2.0.0-draft')
                )
                order by horizon_profile
                """
            ).fetchall()
            if len(profiles) != 3:
                raise ManualTradingError("短期、中期、长期策略模板没有完整初始化")
            for profile in profiles:
                active = profile["strategy_code"] == "jz-multifactor-medium"
                frozen = {
                    "strategy_code": profile["strategy_code"],
                    "strategy_name": profile["strategy_name"],
                    "version": profile["version"],
                    "horizon_profile": profile["horizon_profile"],
                    "lifecycle_status": profile["lifecycle_status"],
                    "strategy_configuration": profile["configuration"],
                    "strategy_configuration_fingerprint": profile["configuration_fingerprint"],
                    "manual_execution_only": True,
                    "production_approval_claim": False,
                }
                binding_id = uuid5(
                    NAMESPACE_URL,
                    f"jiuzhang://manual-binding/{ACCOUNT_CODE}/{profile['strategy_code']}/{profile['version']}",
                )
                connection.execute(
                    """
                    insert into manual_strategy_binding(
                        id, account_id, strategy_version_id, activation_status,
                        allocation_limit_rate, frozen_configuration,
                        frozen_fingerprint, created_by
                    ) values (%s, %s, %s, %s, %s, %s, %s, %s)
                    on conflict(account_id, strategy_version_id) do update
                    set allocation_limit_rate=excluded.allocation_limit_rate
                    """,
                    (
                        binding_id,
                        ACCOUNT_ID,
                        profile["id"],
                        "active_observation" if active else "initialized_disabled",
                        Decimal("1") if active else Decimal("0"),
                        Jsonb(frozen),
                        _fingerprint(frozen),
                        actor,
                    ),
                )
            connection.commit()
        return self.overview()

    def confirm_daily_cash(
        self,
        *,
        actor: str,
        trade_date_value: date,
        broker_cash_balance_cny: Decimal,
        broker_account_reference: str,
        note: str | None,
    ) -> dict[str, Any]:
        """Append a same-day broker cash comparison without changing the ledger."""
        today = datetime.now(SHANGHAI_TZ).date()
        if trade_date_value != today:
            raise ManualTradingError("券商资金确认只能登记当前交易日")
        broker_reference = broker_account_reference.strip()
        if not broker_reference:
            raise ManualTradingError("券商账户参考编号不能为空")
        broker_cash = _money(broker_cash_balance_cny)
        if broker_cash < 0:
            raise ManualTradingError("券商可用资金不能为负数")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            account = connection.execute(
                "select * from manual_trading_account where id=%s for update",
                (ACCOUNT_ID,),
            ).fetchone()
            if account is None:
                raise ManualTradingError("人工实操账户尚未初始化")
            ledger_cash = _money(Decimal(account["cash_balance_cny"]))
            difference = _money(broker_cash - ledger_cash)
            confirmation_status = "matched" if difference == 0 else "mismatch"
            confirmation_id = uuid4()
            row = connection.execute(
                """
                insert into manual_account_daily_cash_confirmation(
                    id, account_id, trade_date, broker_cash_balance_cny,
                    ledger_cash_balance_cny, difference_cny, confirmation_status,
                    broker_account_reference, note, confirmed_by
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                returning confirmed_at
                """,
                (
                    confirmation_id,
                    ACCOUNT_ID,
                    trade_date_value,
                    broker_cash,
                    ledger_cash,
                    difference,
                    confirmation_status,
                    broker_reference,
                    (note or "").strip() or None,
                    actor,
                ),
            ).fetchone()
            assert row is not None
            connection.commit()
        return {
            "confirmation_id": confirmation_id,
            "trade_date": trade_date_value,
            "broker_cash_balance_cny": broker_cash,
            "ledger_cash_balance_cny": ledger_cash,
            "difference_cny": difference,
            "confirmation_status": confirmation_status,
            "broker_account_reference": broker_reference,
            "confirmed_by": actor,
            "confirmed_at": row["confirmed_at"],
            "valid_for_pretrade": confirmation_status == "matched",
            "result_boundary": (
                "该记录只比较券商可用资金与系统账本，不会自动冲正资金。"
                "存在差异时须先登记可追溯的充值、取现或冲正流水，再重新确认。"
            ),
        }

    def freeze_daily_candidates(
        self,
        *,
        actor: str,
        trade_date_value: date,
        screener_run_id: UUID | None,
    ) -> dict[str, Any]:
        """Freeze one successful PIT-safe screener run for today's manual workflow."""
        today = datetime.now(SHANGHAI_TZ).date()
        if trade_date_value != today:
            raise ManualTradingError("候选池只能冻结到当前交易日")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            existing = connection.execute(
                """
                select * from manual_daily_candidate_freeze
                where account_id=%s and trade_date=%s
                """,
                (ACCOUNT_ID, trade_date_value),
            ).fetchone()
            if existing is not None:
                return self._daily_candidate_freeze_payload(dict(existing))
            run = connection.execute(
                """
                select * from screener_evaluation_run
                where status='succeeded'
                  and signal_available_date<=%s
                  and (%s::uuid is null or id=%s::uuid)
                order by case when id=%s::uuid then 0 else 1 end,
                         signal_available_date desc, created_at desc
                limit 1
                """,
                (
                    trade_date_value,
                    screener_run_id,
                    screener_run_id,
                    screener_run_id,
                ),
            ).fetchone()
            if run is None:
                raise ManualTradingError("没有信号已可用的成功候选池可供冻结")
            if int(run["result_count"] or 0) <= 0:
                raise ManualTradingError("候选池为空，禁止冻结为今日执行依据")
            freeze_id = uuid4()
            frozen = connection.execute(
                """
                insert into manual_daily_candidate_freeze(
                    id, account_id, trade_date, screener_run_id, result_digest,
                    candidate_count, factor_trade_date, signal_available_date,
                    ranking_model, ranking_policy_version, frozen_by
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                returning *
                """,
                (
                    freeze_id,
                    ACCOUNT_ID,
                    trade_date_value,
                    run["id"],
                    run["result_digest"],
                    run["result_count"],
                    run["factor_trade_date"],
                    run["signal_available_date"],
                    run["ranking_model"],
                    run["ranking_policy_version"],
                    actor,
                ),
            ).fetchone()
            assert frozen is not None
            connection.commit()
        return self._daily_candidate_freeze_payload(dict(frozen))

    @staticmethod
    def _daily_candidate_freeze_payload(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "freeze_id": row["id"],
            "trade_date": row["trade_date"],
            "screener_run_id": row["screener_run_id"],
            "result_digest": row["result_digest"],
            "candidate_count": row["candidate_count"],
            "factor_trade_date": row["factor_trade_date"],
            "signal_available_date": row["signal_available_date"],
            "ranking_model": row["ranking_model"],
            "ranking_policy_version": row["ranking_policy_version"],
            "frozen_by": row["frozen_by"],
            "frozen_at": row["frozen_at"],
            "result_boundary": (
                "当日只冻结研究证据，不创建订单；盘中新候选运行不会替换该批次。"
                "池外证券仍可人工研究，但须在预交易记录中明确标注。"
            ),
        }

    def overview(self) -> dict[str, Any]:
        cache_key = str(getattr(self.store, "_path", "default"))
        now = monotonic_time.monotonic()
        with _manual_overview_cache_lock:
            cached = _manual_overview_cache.get(cache_key)
            if cached is not None and now - cached[0] <= MANUAL_OVERVIEW_CACHE_SECONDS:
                return deepcopy(cached[1])
        result = self._load_overview()
        with _manual_overview_cache_lock:
            _manual_overview_cache[cache_key] = (now, deepcopy(result))
        return result

    def _load_overview(self) -> dict[str, Any]:
        now = datetime.now(SHANGHAI_TZ)
        calendar_floor_date = _next_trade_calendar_floor(now)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            account = connection.execute(
                "select * from manual_trading_account where id=%s",
                (ACCOUNT_ID,),
            ).fetchone()
            if account is None:
                return {"initialized": False, "account": None, "strategies": [], "positions": []}
            strategies = connection.execute(
                """
                select b.id as binding_id, b.activation_status,
                       b.allocation_limit_rate, s.strategy_code, s.strategy_name,
                       s.version, s.horizon_profile, s.lifecycle_status,
                       s.configuration
                from manual_strategy_binding b
                join backtest_strategy_version s on s.id=b.strategy_version_id
                where b.account_id=%s
                order by case s.horizon_profile
                    when 'short' then 1 when 'medium' then 2 else 3 end
                """,
                (ACCOUNT_ID,),
            ).fetchall()
            evidence = connection.execute(
                """
                select
                    (select max(trade_date) from daily_bar
                     where quality_status='valid') as authority_trade_date,
                    (select max(trade_date) from daily_factor_processed)
                        as factor_trade_date,
                    (select max(trade_date) from daily_linear_factor_score)
                        as score_trade_date,
                    (select max(signal_available_date)
                     from daily_linear_factor_score
                     where trade_date=(select max(trade_date)
                                       from daily_linear_factor_score))
                        as score_signal_available_date,
                    (select max(trade_date) from daily_tradeability_snapshot)
                        as tradeability_trade_date,
                    (select min(cal_date) from trade_calendar
                     where exchange='SSE' and is_open=true
                       and cal_date >= greatest(
                           %s::date,
                           %s::date
                       )) as next_open_trade_date
                """,
                (START_TRADE_DATE, calendar_floor_date),
            ).fetchone() or {}
            positions = connection.execute(
                """
                with open_position as (
                    select l.ts_code, sum(l.remaining_share_quantity) as shares,
                           min(l.acquired_trade_date) as acquired_trade_date,
                           sum(l.cost_basis_cny * l.remaining_share_quantity /
                               l.original_share_quantity) as remaining_cost
                    from manual_position_lot l
                    where l.account_id=%s and l.remaining_share_quantity > 0
                    group by l.ts_code
                )
                select p.ts_code, m.name, p.shares, p.acquired_trade_date,
                       p.remaining_cost,
                       mark.trade_date as mark_trade_date, mark.close as mark_price,
                       case when mark.close is null then null
                            else p.shares * mark.close end as market_value,
                       case when p.shares=0 then null
                            else p.remaining_cost/p.shares end as average_cost,
                       case when mark.close is null then null
                            else p.shares*mark.close-p.remaining_cost end
                            as unrealized_pnl,
                       case when mark.close is null or p.remaining_cost=0 then null
                            else (p.shares*mark.close-p.remaining_cost)/p.remaining_cost end
                            as unrealized_return,
                       coalesce(path.observed_trade_days, 0) as observed_trade_days,
                       case when path.maximum_high is null or p.remaining_cost=0 then null
                            else path.maximum_high/(p.remaining_cost/p.shares)-1 end
                            as maximum_favorable_excursion,
                       case when path.minimum_low is null or p.remaining_cost=0 then null
                            else path.minimum_low/(p.remaining_cost/p.shares)-1 end
                            as maximum_adverse_excursion
                from open_position p
                join security_master m on m.ts_code=p.ts_code
                left join lateral (
                    select d.trade_date, d.close
                    from daily_bar d
                    where d.ts_code=p.ts_code and d.quality_status='valid'
                    order by d.trade_date desc limit 1
                ) mark on true
                left join lateral (
                    select count(*)::integer as observed_trade_days,
                           max(d.high) as maximum_high,
                           min(d.low) as minimum_low
                    from daily_bar d
                    where d.ts_code=p.ts_code
                      and d.quality_status='valid'
                      and d.trade_date>=p.acquired_trade_date
                ) path on true
                order by p.ts_code
                """,
                (ACCOUNT_ID,),
            ).fetchall()
            action_freeze = connection.execute(
                """
                select screener_run_id
                from manual_daily_candidate_freeze
                where account_id=%s and trade_date=%s
                limit 1
                """,
                (ACCOUNT_ID, evidence.get("next_open_trade_date") or now.date()),
            ).fetchone()
            action_items = self._research_actions(
                connection,
                positions,
                (
                    cast(UUID, action_freeze["screener_run_id"])
                    if action_freeze is not None
                    else None
                ),
            )
            counts = connection.execute(
                """
                select
                    (select count(*) from manual_trade_fill where account_id=%s) as fill_count,
                    (select count(*) from manual_closed_episode
                     where account_id=%s) as closed_episode_count,
                    (select count(*) from manual_post_exit_review r
                     join manual_closed_episode e on e.id=r.episode_id
                     where e.account_id=%s and r.status='completed') as completed_review_count,
                    (select count(*) from manual_broker_fill_reconciliation
                     where account_id=%s
                       and reconciliation_status='exact_match') as exact_match_count,
                    (select count(*) from manual_broker_fill_reconciliation
                     where account_id=%s
                       and reconciliation_status in ('mismatch', 'unmatched'))
                        as reconciliation_issue_count
                """,
                (ACCOUNT_ID, ACCOUNT_ID, ACCOUNT_ID, ACCOUNT_ID, ACCOUNT_ID),
            ).fetchone()
            assert counts is not None
            active_strategies = [
                item
                for item in strategies
                if item["activation_status"] == "active_observation"
            ]
            authority_date = evidence.get("authority_trade_date")
            factor_date = evidence.get("factor_trade_date")
            score_date = evidence.get("score_trade_date")
            score_available_date = evidence.get("score_signal_available_date")
            tradeability_date = evidence.get("tradeability_trade_date")
            next_open_date = evidence.get("next_open_trade_date")
            position_events, position_event_state = self._position_events(
                connection,
                positions,
                authority_date,
            )
            account_control_ready = (
                account["lifecycle_status"] == "active"
                and not bool(account["automatic_order_allowed"])
                and not bool(account["leverage_allowed"])
                and not bool(account["shorting_allowed"])
                and account["order_mode"] == "manual_limit_only"
            )
            strategy_ready = (
                len(active_strategies) == 1
                and active_strategies[0]["horizon_profile"] == "medium"
            )
            authority_ready = authority_date is not None
            research_ready = bool(
                authority_date
                and factor_date == authority_date
                and score_date == authority_date
                and score_available_date
                and next_open_date
                and score_available_date <= next_open_date
            )
            tradeability_ready = bool(
                authority_date and tradeability_date == authority_date
            )
            cash_confirmation = _cash_confirmation_state(
                connection,
                account_id=ACCOUNT_ID,
                trade_date_value=next_open_date or now.date(),
            )
            cash_confirmation_ready = bool(
                cash_confirmation is not None
                and cash_confirmation["valid_for_pretrade"]
            )
            cash_confirmation_date = (
                cash_confirmation.get("trade_date")
                if cash_confirmation is not None
                else None
            )
            daily_candidate_freeze = connection.execute(
                """
                select * from manual_daily_candidate_freeze
                where account_id=%s and trade_date=%s
                limit 1
                """,
                (ACCOUNT_ID, next_open_date or now.date()),
            ).fetchone()
            daily_candidate_freeze_payload = (
                self._daily_candidate_freeze_payload(dict(daily_candidate_freeze))
                if daily_candidate_freeze is not None
                else {}
            )
            daily_candidate_ready = daily_candidate_freeze is not None
            daily_candidate_evidence = (
                f"已冻结 {daily_candidate_freeze_payload['candidate_count']} 只候选 · "
                f"{daily_candidate_freeze_payload['ranking_model']}"
                if daily_candidate_ready
                else "盘前须人工冻结一个PIT安全候选批次；盘中新批次不得静默替换"
            )
            readiness_items: list[dict[str, Any]] = [
                {
                    "code": "manual-account-control",
                    "name": "人工账户控制",
                    "status": "passed" if account_control_ready else "blocked",
                    "evidence": (
                        "账户有效；自动下单、杠杆和做空均由数据库硬关闭"
                        if account_control_ready
                        else "账户状态或人工限价控制未满足冻结契约"
                    ),
                    "blocking": True,
                },
                {
                    "code": "strategy-binding",
                    "name": "策略绑定",
                    "status": "passed" if strategy_ready else "blocked",
                    "evidence": (
                        "唯一启用中期20日人工观察策略"
                        if strategy_ready
                        else "必须且只能启用一个中期人工观察策略"
                    ),
                    "blocking": True,
                },
                {
                    "code": "authority-close",
                    "name": "收盘权威数据",
                    "status": "passed" if authority_ready else "blocked",
                    "evidence": f"最新权威交易日 {authority_date or '—'}",
                    "blocking": True,
                },
                {
                    "code": "research-signal",
                    "name": "因子与评级信号",
                    "status": "passed" if research_ready else "blocked",
                    "evidence": (
                        f"因子 {factor_date or '—'} · 评分 {score_date or '—'} · "
                        f"信号可用 {score_available_date or '—'}"
                    ),
                    "blocking": True,
                },
                {
                    "code": "tradeability-snapshot",
                    "name": "可交易性门禁",
                    "status": "passed" if tradeability_ready else "blocked",
                    "evidence": f"门禁快照 {tradeability_date or '—'}",
                    "blocking": True,
                },
                {
                    "code": "broker-cash-confirmation",
                    "name": "券商可用资金确认",
                    "status": "passed" if cash_confirmation_ready else "blocked",
                    "evidence": (
                        f"{cash_confirmation_date} 账本与券商可用资金一致"
                        if cash_confirmation_ready
                        else "首笔交易前须确认当日券商可用资金；资金流水后必须重新确认"
                    ),
                    "blocking": True,
                },
                {
                    "code": "daily-candidate-freeze",
                    "name": "当日候选证据冻结",
                    "status": "passed" if daily_candidate_ready else "blocked",
                    "evidence": daily_candidate_evidence,
                    "blocking": True,
                },
                {
                    "code": "intraday-quote",
                    "name": "盘中行情核验",
                    "status": "waiting",
                    "evidence": "仅在提交人工预检时读取5分钟有效的TDX优先快照",
                    "blocking": False,
                },
                {
                    "code": "broker-reconciliation",
                    "name": "券商成交对账",
                    "status": (
                        "passed"
                        if int(counts["fill_count"]) > 0
                        and int(counts["exact_match_count"]) == int(counts["fill_count"])
                        and int(counts["reconciliation_issue_count"]) == 0
                        else "waiting"
                    ),
                    "evidence": (
                        f"真实成交 {int(counts['fill_count'])} 笔 · "
                        f"精确匹配 {int(counts['exact_match_count'])} 笔 · "
                        f"待处理 {int(counts['reconciliation_issue_count'])} 笔"
                        if int(counts["fill_count"]) > 0
                        else "首笔成交后启用逐笔对账；当前不得虚构演练成交"
                    ),
                    "blocking": False,
                },
            ]
            pilot_ready = all(
                item["status"] == "passed"
                for item in readiness_items
                if item["blocking"]
            )
            operational_readiness = {
                "ready_for_manual_pilot": pilot_ready,
                **dict(evidence),
                "passed_count": sum(
                    1 for item in readiness_items if item["status"] == "passed"
                ),
                "total_count": len(readiness_items),
                "items": readiness_items,
                "conclusion": (
                    "盘前静态证据已就绪；每笔交易仍须在5分钟内完成盘中预检，并由用户在外部券商人工限价下单。"
                    if pilot_ready
                    else "人工实操尚有静态阻断项；不得跳过门禁登记成交。"
                ),
            }
            cash_flow = connection.execute(
                """
                select
                    coalesce(sum(amount_cny) filter (where flow_type='DEPOSIT'), 0)
                        as deposit_cny,
                    coalesce(sum(amount_cny) filter (where flow_type='WITHDRAWAL'), 0)
                        as withdrawal_cny,
                    count(*) as cash_flow_count
                from manual_account_cash_flow
                where account_id=%s
                """,
                (ACCOUNT_ID,),
            ).fetchone()
            assert cash_flow is not None
            recent_cash_flows = connection.execute(
                """
                select id, flow_type, occurred_at, amount_cny,
                       cash_balance_after_cny, external_reference, note, created_by
                from manual_account_cash_flow
                where account_id=%s
                order by occurred_at desc, created_at desc
                limit 20
                """,
                (ACCOUNT_ID,),
            ).fetchall()
            realized = connection.execute(
                """
                select coalesce(sum(realized_pnl_cny), 0) as realized_pnl_cny
                from manual_closed_episode where account_id=%s
                """,
                (ACCOUNT_ID,),
            ).fetchone()
            assert realized is not None
            market_value = sum(
                (
                    Decimal(item["market_value"])
                    for item in positions
                    if item["market_value"] is not None
                ),
                Decimal("0"),
            )
            cash = Decimal(account["cash_balance_cny"])
            remaining_cost = sum(
                (Decimal(item["remaining_cost"]) for item in positions), Decimal("0")
            )
            unrealized_pnl = market_value - remaining_cost
            deposit_cny = Decimal(cash_flow["deposit_cny"])
            withdrawal_cny = Decimal(cash_flow["withdrawal_cny"])
            observable_nav = cash + market_value
            account_pnl = observable_nav - INITIAL_CAPITAL - deposit_cny + withdrawal_cny
            contributed_capital = INITIAL_CAPITAL + deposit_cny
            capital_based_return = (
                account_pnl / contributed_capital
                if contributed_capital > 0
                else Decimal("0")
            )
            result = {
                "initialized": True,
                "account": dict(account),
                "strategies": [dict(item) for item in strategies],
                "positions": [dict(item) for item in positions],
                "position_count": len(positions),
                "equity_market_value_cny": _money(market_value),
                "observable_nav_cny": _money(observable_nav),
                "net_external_cash_flow_cny": _money(deposit_cny - withdrawal_cny),
                "deposit_cny": _money(deposit_cny),
                "withdrawal_cny": _money(withdrawal_cny),
                "account_pnl_cny": _money(account_pnl),
                "realized_pnl_cny": _money(Decimal(realized["realized_pnl_cny"])),
                "unrealized_pnl_cny": _money(unrealized_pnl),
                "capital_based_return": capital_based_return.quantize(
                    Decimal("0.000000000001"), rounding=ROUND_HALF_UP
                ),
                "cash_flow_count": int(cash_flow["cash_flow_count"]),
                "recent_cash_flows": [dict(item) for item in recent_cash_flows],
                "action_items": action_items,
                "position_events": position_events,
                "position_event_state": position_event_state,
                "operational_readiness": operational_readiness,
                "daily_cash_confirmation": _json_safe(cash_confirmation or {}),
                "daily_candidate_freeze": _json_safe(
                    daily_candidate_freeze_payload
                ),
                "performance_policy": {
                    "release_stage": "live_observation",
                    "profitability_required_for_manual_release": False,
                    "monitoring_mode": "continuous_mark_to_market",
                    "stage_checkpoints_trade_days": [1, 3, 5, 10],
                    "day_20_role": "research_comparison_only",
                    "final_review_trigger": "full_exit",
                    "automatic_order_allowed": False,
                    "conclusion": (
                        "人工实操不等待20日，也不以收益为正作为放行条件；"
                        "持仓按每个权威交易日持续记录，卖清后形成最终复盘。"
                    ),
                },
                "current_position_budget_cny": _advisory_budget(
                    observable_nav, Decimal(account["total_position_limit_rate"])
                ),
                "current_single_position_budget_cny": _advisory_budget(
                    observable_nav, Decimal(account["single_position_limit_rate"])
                ),
                # Compatibility fields now follow the same current-NAV policy.
                "initial_position_budget_cny": _advisory_budget(
                    observable_nav, Decimal(account["total_position_limit_rate"])
                ),
                "single_position_budget_cny": _advisory_budget(
                    observable_nav, Decimal(account["single_position_limit_rate"])
                ),
                **dict(counts),
                "result_boundary": "仅记录人工在外部券商完成的成交；系统不会创建、路由或提交订单。",
            }
            return cast(dict[str, Any], _json_safe(result))

    def position_risk_manager(self) -> dict[str, Any]:
        """Build the manual account's explainable position and discipline view."""
        today = datetime.now(SHANGHAI_TZ).date()
        period_starts = {
            "day": today,
            "week": today - timedelta(days=today.weekday()),
            "month": today.replace(day=1),
        }
        with open_database(self.store) as connection:
            apply_migrations(connection)
            account = connection.execute(
                "select * from manual_trading_account where id=%s",
                (ACCOUNT_ID,),
            ).fetchone()
            if account is None:
                raise ManualTradingError("人工实操账户尚未初始化")
            positions = connection.execute(
                """
                with open_position as (
                    select l.ts_code, sum(l.remaining_share_quantity) shares,
                           sum(l.cost_basis_cny*l.remaining_share_quantity/
                               l.original_share_quantity) remaining_cost
                    from manual_position_lot l
                    where l.account_id=%s and l.remaining_share_quantity>0
                    group by l.ts_code
                )
                select p.ts_code, security.name, p.shares, p.remaining_cost,
                       mark.trade_date mark_trade_date, mark.close mark_price,
                       coalesce(mark.close*p.shares, p.remaining_cost) market_value,
                       industry.l1_code industry_l1_code,
                       industry.l1_name industry_l1_name
                from open_position p
                join security_master security on security.ts_code=p.ts_code
                left join lateral (
                    select trade_date, close from daily_bar
                    where ts_code=p.ts_code and quality_status='valid'
                    order by trade_date desc limit 1
                ) mark on true
                left join lateral (
                    select membership.l1_code, membership.l1_name
                    from security_industry_membership membership
                    where membership.classification_source='SW2021'
                      and membership.ts_code=p.ts_code
                      and membership.valid_from<=coalesce(mark.trade_date, %s)
                      and (membership.valid_to_exclusive is null
                           or membership.valid_to_exclusive>coalesce(mark.trade_date, %s))
                    order by membership.valid_from desc limit 1
                ) industry on true
                order by market_value desc, p.ts_code
                """,
                (ACCOUNT_ID, today, today),
            ).fetchall()
            cash = Decimal(account["cash_balance_cny"])
            market_value = sum(
                (Decimal(item["market_value"] or 0) for item in positions),
                Decimal("0"),
            )
            nav = cash + market_value
            position_rate = market_value / nav if nav > 0 else Decimal("0")
            factor_row = connection.execute(
                """
                select max(trade_date) trade_date from daily_factor_snapshot
                where trade_date<=%s and quality_status='valid'
                """,
                (today,),
            ).fetchone() or {}
            regime = (
                ScreenerService._market_regime(connection, factor_row["trade_date"])
                if factor_row.get("trade_date") is not None
                else {"status": "unavailable", "affects_ranking": False}
            )
            suggested_min, suggested_max = _suggested_position_range(
                str(regime.get("regime_code") or "")
            )
            single_weights = [
                Decimal(item["market_value"] or 0) / nav if nav > 0 else Decimal("0")
                for item in positions
            ]
            industry_values: dict[str, Decimal] = {}
            industry_labels: dict[str, str] = {}
            for item in positions:
                code = str(item["industry_l1_code"] or "UNCLASSIFIED")
                industry_values[code] = industry_values.get(code, Decimal("0")) + Decimal(
                    item["market_value"] or 0
                )
                industry_labels[code] = str(item["industry_l1_name"] or "行业待核验")
            largest_industry_code = max(
                industry_values,
                key=lambda key: industry_values[key],
                default="UNCLASSIFIED",
            )
            concentrations = {
                "single_security_rate": _rate(max(single_weights, default=Decimal("0"))),
                "top3_rate": _rate(sum(single_weights[:3], Decimal("0"))),
                "largest_industry_code": largest_industry_code,
                "largest_industry_name": industry_labels.get(
                    largest_industry_code, "暂无持仓"
                ),
                "largest_industry_rate": _rate(
                    industry_values.get(largest_industry_code, Decimal("0")) / nav
                    if nav > 0
                    else Decimal("0")
                ),
            }
            periods: list[dict[str, Any]] = []
            for code, started_on in period_starts.items():
                row = connection.execute(
                    """
                    select
                        (select count(*) from manual_trade_fill
                         where account_id=%s and trade_date between %s and %s) fill_count,
                        (select count(*) from manual_trade_fill
                         where account_id=%s and trade_date between %s and %s
                           and gate_exception=true) exception_count,
                        (select coalesce(sum(commission_cny+stamp_duty_cny+
                                             other_fee_cny), 0)
                         from manual_trade_fill
                         where account_id=%s and trade_date between %s and %s) fee_cny,
                        (select coalesce(sum(realized_pnl_cny), 0)
                         from manual_closed_episode
                         where account_id=%s and closed_trade_date between %s and %s)
                            realized_pnl_cny,
                        (select count(*) from manual_broker_fill_reconciliation
                         where account_id=%s and reconciliation_status in
                               ('mismatch', 'unmatched')
                           and reconciled_at::date between %s and %s) reconciliation_issue_count
                    """,
                    (
                        ACCOUNT_ID, started_on, today,
                        ACCOUNT_ID, started_on, today,
                        ACCOUNT_ID, started_on, today,
                        ACCOUNT_ID, started_on, today,
                        ACCOUNT_ID, started_on, today,
                    ),
                ).fetchone() or {}
                exceptions = int(row.get("exception_count") or 0)
                reconciliation_issues = int(row.get("reconciliation_issue_count") or 0)
                discipline_score = max(0, 100 - exceptions * 10 - reconciliation_issues * 15)
                periods.append(
                    {
                        "period": code,
                        "started_on": started_on,
                        "ended_on": today,
                        "fill_count": int(row.get("fill_count") or 0),
                        "realized_pnl_cny": _money(Decimal(row.get("realized_pnl_cny") or 0)),
                        "fee_cny": _money(Decimal(row.get("fee_cny") or 0)),
                        "soft_gate_override_count": exceptions,
                        "reconciliation_issue_count": reconciliation_issues,
                        "discipline_score": discipline_score,
                    }
                )
            result = {
                "as_of": factor_row.get("trade_date"),
                "observable_nav_cny": _money(nav),
                "equity_market_value_cny": _money(market_value),
                "cash_cny": _money(cash),
                "current_position_rate": _rate(position_rate),
                "suggested_position_min_rate": suggested_min,
                "suggested_position_max_rate": min(
                    suggested_max, Decimal(account["total_position_limit_rate"])
                ),
                "total_position_limit_rate": Decimal(account["total_position_limit_rate"]),
                "single_position_limit_rate": Decimal(account["single_position_limit_rate"]),
                "industry_position_limit_rate": INDUSTRY_POSITION_LIMIT_RATE,
                "per_trade_risk_budget_rate": PER_TRADE_RISK_BUDGET_RATE,
                "per_trade_risk_budget_cny": _money(nav * PER_TRADE_RISK_BUDGET_RATE),
                "market_regime": regime,
                "concentrations": concentrations,
                "positions": [dict(item) for item in positions],
                "performance_periods": periods,
                "discipline_policy": {
                    "score_base": 100,
                    "soft_gate_override_penalty": 10,
                    "reconciliation_issue_penalty": 15,
                    "meaning": "只评价是否遵守既定流程，不以盈利与否奖惩纪律分。",
                },
                "automatic_order_allowed": False,
                "result_boundary": (
                    "仓位区间、风险预算与纪律分仅作人工决策提示；"
                    "系统不创建、路由或提交任何订单。"
                ),
            }
            return cast(dict[str, Any], _json_safe(result))

    @staticmethod
    def _decision_sheet(
        *,
        connection: Any,
        account: Any,
        ts_code: str,
        trade_date_value: date,
        side: str,
        shares: int,
        reference_price: Decimal,
        open_rows: list[Any],
        market_regime: dict[str, Any],
    ) -> dict[str, Any]:
        """Create one reproducible pre-buy decision sheet from verified evidence."""
        bars = connection.execute(
            """
            select trade_date, low, close from daily_bar
            where ts_code=%s and trade_date<=%s and quality_status='valid'
            order by trade_date desc limit 20
            """,
            (ts_code, trade_date_value),
        ).fetchall()
        twenty_day_low = min((Decimal(item["low"]) for item in bars), default=None)
        fallback_line = reference_price * (Decimal("1") - RISK_LINE_FALLBACK_RATE)
        risk_line = (
            twenty_day_low
            if twenty_day_low and twenty_day_low < reference_price
            else fallback_line
        )
        risk_line_source = "20日最低价" if risk_line == twenty_day_low else "参考价下方8%保守线"
        risk_per_share = max(reference_price - risk_line, Decimal("0.01"))
        cash = Decimal(account["cash_balance_cny"])
        marked_values = _marked_position_values(connection, open_rows, trade_date_value)
        current_values: list[tuple[str, Decimal]] = list(marked_values.items())
        current_industry_values: dict[str, Decimal] = {}
        target_industry = connection.execute(
            """
            select l1_code, l1_name from security_industry_membership
            where classification_source='SW2021' and ts_code=%s
              and valid_from<=%s
              and (valid_to_exclusive is null or valid_to_exclusive>%s)
            order by valid_from desc limit 1
            """,
            (ts_code, trade_date_value, trade_date_value),
        ).fetchone()
        target_industry_code = (
            str(target_industry["l1_code"]) if target_industry else "UNCLASSIFIED"
        )
        target_industry_name = str(target_industry["l1_name"]) if target_industry else "行业待核验"
        for item in open_rows:
            value = marked_values.get(str(item["ts_code"]), Decimal("0"))
            industry = connection.execute(
                """
                select l1_code from security_industry_membership
                where classification_source='SW2021' and ts_code=%s
                  and valid_from<=%s
                  and (valid_to_exclusive is null or valid_to_exclusive>%s)
                order by valid_from desc limit 1
                """,
                (item["ts_code"], trade_date_value, trade_date_value),
            ).fetchone()
            industry_code = str(industry["l1_code"]) if industry else "UNCLASSIFIED"
            current_industry_values[industry_code] = (
                current_industry_values.get(industry_code, Decimal("0")) + value
            )
        market_value = sum((value for _, value in current_values), Decimal("0"))
        nav = cash + market_value
        total_limit = nav * Decimal(account["total_position_limit_rate"])
        single_limit = nav * Decimal(account["single_position_limit_rate"])
        risk_budget = nav * PER_TRADE_RISK_BUDGET_RATE
        current_security_value = sum(
            (value for code, value in current_values if code == ts_code), Decimal("0")
        )
        current_industry_value = current_industry_values.get(
            target_industry_code, Decimal("0")
        )
        allowances = {
            "risk_budget": risk_budget / risk_per_share,
            "available_cash": cash / reference_price,
            "single_security": max(
                single_limit - current_security_value, Decimal("0")
            ) / reference_price,
            "total_position": max(total_limit - market_value, Decimal("0")) / reference_price,
            "industry_concentration": max(
                nav * INDUSTRY_POSITION_LIMIT_RATE - current_industry_value,
                Decimal("0"),
            ) / reference_price,
        }
        suggested_shares = _board_lot_floor(min(allowances.values())) if side == "BUY" else 0
        proposed_gross = reference_price * Decimal(shares)
        proposed_position_value = (
            market_value + proposed_gross
            if side == "BUY"
            else max(market_value - proposed_gross, Decimal("0"))
        )
        proposed_security_value = (
            current_security_value + proposed_gross
            if side == "BUY"
            else max(current_security_value - proposed_gross, Decimal("0"))
        )
        proposed_industry_value = (
            current_industry_value + proposed_gross
            if side == "BUY"
            else max(current_industry_value - proposed_gross, Decimal("0"))
        )
        suggested_min, suggested_max = _suggested_position_range(
            str(market_regime.get("regime_code") or "")
        )
        return {
            "status": "ready" if bars else "limited_evidence",
            "side": side,
            "risk_budget_rate": PER_TRADE_RISK_BUDGET_RATE,
            "risk_budget_cny": _money(risk_budget),
            "risk_reference_price": risk_line.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
            "risk_reference_source": risk_line_source,
            "risk_per_share_cny": risk_per_share.quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            ),
            "suggested_share_quantity": suggested_shares if side == "BUY" else None,
            "requested_share_quantity": shares,
            "requested_exceeds_suggestion": side == "BUY" and shares > suggested_shares,
            "current_position_rate": _rate(market_value / nav if nav > 0 else Decimal("0")),
            "post_trade_position_rate": _rate(
                proposed_position_value / nav if nav > 0 else Decimal("0")
            ),
            "post_trade_security_rate": _rate(
                proposed_security_value / nav if nav > 0 else Decimal("0")
            ),
            "industry_l1_code": target_industry_code,
            "industry_l1_name": target_industry_name,
            "post_trade_industry_rate": _rate(
                proposed_industry_value / nav if nav > 0 else Decimal("0")
            ),
            "suggested_position_min_rate": suggested_min,
            "suggested_position_max_rate": min(
                suggested_max, Decimal(account["total_position_limit_rate"])
            ),
            "constraint_share_allowances": {
                key: _board_lot_floor(value) for key, value in allowances.items()
            },
            "evidence_trade_date": bars[0]["trade_date"] if bars else None,
            "automatic_order_allowed": False,
            "conclusion": (
                "建议数量按最严格约束取整手下限；可人工调整，但软预警覆盖必须说明理由。"
                if side == "BUY"
                else "卖出数量仍以真实持仓、T+1与券商成交回报为准。"
            ),
        }

    @staticmethod
    def _position_events(
        connection: Any,
        positions: list[dict[str, Any]],
        as_of: date | None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        codes = sorted({str(item["ts_code"]) for item in positions})
        boundary = (
            "仅扫描人工实操账户当前持仓；事件必须在权威截止日前已知，"
            "并且事件发生日在未来45个自然日窗口内。"
        )
        if not codes:
            return [], {
                "status": "no_positions",
                "as_of": as_of,
                "window_end": as_of + timedelta(days=45) if as_of else None,
                "held_security_count": 0,
                "covered_security_count": 0,
                "event_count": 0,
                "evidence_boundary": boundary,
            }
        if as_of is None:
            return [], {
                "status": "unavailable",
                "as_of": None,
                "window_end": None,
                "held_security_count": len(codes),
                "covered_security_count": 0,
                "event_count": 0,
                "evidence_boundary": "缺少权威交易日，禁止使用未绑定截止时点的持仓事件。",
            }

        window_end = as_of + timedelta(days=45)
        rows = connection.execute(
            """
            with parameters as (
                select %s::date as as_of, %s::date as window_end
            ), held as (
                select unnest(%s::text[]) as ts_code
            ), event_stream as (
                select d.event_key::text, d.ts_code, m.name,
                       'disclosure'::text as event_type,
                       coalesce(d.actual_date, d.planned_date) as event_date,
                       d.announcement_date as observed_on,
                       '财报披露'::text as title,
                       concat('报告期 ', d.report_period::text) as detail,
                       'watch'::text as severity, d.source
                from security_disclosure_schedule d
                join held h on h.ts_code=d.ts_code
                join security_master m on m.ts_code=d.ts_code
                cross join parameters p
                where d.quality_status='valid'
                  and d.announcement_date<=p.as_of
                  and coalesce(d.actual_date, d.planned_date)
                      between p.as_of and p.window_end

                union all

                select s.event_key::text, s.ts_code, m.name,
                       'share_float'::text,
                       s.float_date, s.announcement_date,
                       '限售解禁'::text,
                       concat_ws(' · ', coalesce(s.share_type, '限售股份'),
                           case when s.float_ratio is not null
                                then concat('占比 ', round(s.float_ratio, 2), '%') end),
                       'attention'::text, s.source
                from security_share_float_event s
                join held h on h.ts_code=s.ts_code
                join security_master m on m.ts_code=s.ts_code
                cross join parameters p
                where s.quality_status='valid'
                  and s.announcement_date<=p.as_of
                  and s.float_date between p.as_of and p.window_end

                union all

                select t.event_key::text, t.ts_code, m.name,
                       'holder_trade'::text,
                       coalesce(t.begin_date, t.close_date, t.announcement_date),
                       t.announcement_date,
                       case when t.direction='decrease' then '股东减持'
                            else '股东增持' end,
                       concat_ws(' · ', t.holder_name,
                           case when t.change_ratio is not null
                                then concat('比例 ', round(t.change_ratio, 3), '%') end),
                       case when t.direction='decrease' then 'attention'
                            else 'info' end,
                       t.source
                from security_holder_trade_event t
                join held h on h.ts_code=t.ts_code
                join security_master m on m.ts_code=t.ts_code
                cross join parameters p
                where t.quality_status='valid'
                  and t.announcement_date<=p.as_of
                  and coalesce(t.begin_date, t.close_date, t.announcement_date)
                      between p.as_of and p.window_end

                union all

                select concat(v.event_key, ':ex'), v.ts_code, m.name,
                       'dividend_ex_date'::text,
                       v.ex_date, v.known_at,
                       '分红除权除息'::text,
                       concat_ws(' · ', v.div_proc,
                           case when v.cash_div is not null
                                then concat('每股现金 ', v.cash_div) end),
                       'watch'::text, v.source
                from dividend_event v
                join held h on h.ts_code=v.ts_code
                join security_master m on m.ts_code=v.ts_code
                cross join parameters p
                where v.quality_status='valid' and v.known_at<=p.as_of
                  and v.ex_date between p.as_of and p.window_end

                union all

                select concat(v.event_key, ':pay'), v.ts_code, m.name,
                       'dividend_pay_date'::text,
                       v.pay_date, v.known_at,
                       '现金分红到账'::text,
                       concat_ws(' · ', v.div_proc,
                           case when v.cash_div_tax is not null
                                then concat('税后每股 ', v.cash_div_tax) end),
                       'info'::text, v.source
                from dividend_event v
                join held h on h.ts_code=v.ts_code
                join security_master m on m.ts_code=v.ts_code
                cross join parameters p
                where v.quality_status='valid' and v.known_at<=p.as_of
                  and v.pay_date between p.as_of and p.window_end
            )
            select event_key, ts_code, name, event_type, event_date,
                   observed_on, title, detail, severity, source
            from event_stream
            order by event_date,
                     case severity when 'attention' then 1
                                   when 'watch' then 2 else 3 end,
                     ts_code, event_key
            limit 30
            """,
            (as_of, window_end, codes),
        ).fetchall()
        events = [dict(item) for item in rows]
        return events, {
            "status": "ready",
            "as_of": as_of,
            "window_end": window_end,
            "held_security_count": len(codes),
            "covered_security_count": len(codes),
            "event_count": len(events),
            "evidence_boundary": boundary,
        }

    @staticmethod
    def _research_actions(
        connection: Any,
        positions: list[dict[str, Any]],
        frozen_screener_run_id: UUID | None,
    ) -> list[dict[str, Any]]:
        held_codes = [str(item["ts_code"]) for item in positions]
        candidates: list[dict[str, Any]] = []
        if frozen_screener_run_id is not None:
            candidates = connection.execute(
                """
            with frozen_screener as (
                select id, factor_trade_date, signal_available_date
                from screener_evaluation_run
                where id=%s and status='succeeded'
            ), ranked_score as (
                select score.ts_code, score.trade_date,
                       score.signal_available_date, score.model_score,
                       percent_rank() over (
                           order by score.model_score
                       ) * 100.0 as rating_score
                from daily_linear_factor_score score
                join frozen_screener latest
                  on latest.factor_trade_date=score.trade_date
                join linear_factor_model_run model
                  on model.id=score.calculation_run_id
                 and model.status='succeeded'
                where exists (
                    select 1
                    from linear_factor_model_period_metric validation
                    join linear_factor_model_period_metric test
                      on test.run_id=validation.run_id
                     and test.period='test' and test.horizon_days=20
                    where validation.run_id=model.id
                      and validation.period='validation'
                      and validation.horizon_days=20
                      and validation.mean_rank_ic > 0
                      and validation.positive_rank_ic_ratio > 0.5
                      and test.mean_rank_ic > 0
                      and test.positive_rank_ic_ratio > 0.5
                )
            )
            select result.rank as screener_rank, result.ts_code, security.name,
                   score.trade_date as factor_date,
                   score.signal_available_date, score.rating_score
            from frozen_screener latest
            join screener_evaluation_result result on result.run_id=latest.id
            join security_master security on security.ts_code=result.ts_code
            join ranked_score score on score.ts_code=result.ts_code
            where score.rating_score >= 80
              and not (result.ts_code = any(%s::text[]))
            order by result.rank
            limit 5
                """,
                (frozen_screener_run_id, held_codes),
            ).fetchall()
        held_ratings = []
        if held_codes:
            held_ratings = connection.execute(
                """
                with latest_date as (
                    select max(trade_date) as trade_date
                    from daily_linear_factor_score
                ), ranked_score as (
                    select score.ts_code, score.trade_date,
                           score.signal_available_date,
                           percent_rank() over (
                               order by score.model_score
                           ) * 100.0 as rating_score
                    from daily_linear_factor_score score
                    join latest_date latest on latest.trade_date=score.trade_date
                    join linear_factor_model_run model
                      on model.id=score.calculation_run_id
                     and model.status='succeeded'
                    where exists (
                        select 1
                        from linear_factor_model_period_metric validation
                        join linear_factor_model_period_metric test
                          on test.run_id=validation.run_id
                         and test.period='test' and test.horizon_days=20
                        where validation.run_id=model.id
                          and validation.period='validation'
                          and validation.horizon_days=20
                          and validation.mean_rank_ic > 0
                          and validation.positive_rank_ic_ratio > 0.5
                          and test.mean_rank_ic > 0
                          and test.positive_rank_ic_ratio > 0.5
                    )
                )
                select score.ts_code, security.name,
                       score.trade_date as factor_date,
                       score.signal_available_date, score.rating_score
                from ranked_score score
                join security_master security on security.ts_code=score.ts_code
                where score.ts_code = any(%s::text[])
                  and score.rating_score <= 20
                order by score.rating_score
                """,
                (held_codes,),
            ).fetchall()

        result: list[dict[str, Any]] = []
        for row in held_ratings:
            score = Decimal(str(row["rating_score"]))
            strong = score <= Decimal("5")
            result.append(
                {
                    "action_code": "SELL_REVIEW",
                    "priority": 1 if strong else 2,
                    "ts_code": row["ts_code"],
                    "name": row["name"],
                    "rating": "strong_sell" if strong else "sell",
                    "rating_label": "强烈卖出" if strong else "卖出",
                    "rating_score": score,
                    "screener_rank": None,
                    "factor_date": row["factor_date"],
                    "signal_available_date": row["signal_available_date"],
                    "current_position": True,
                    "reason": "持仓进入模型低分区，需结合T+1与盘中门禁人工复核退出",
                    "automatic_order": False,
                }
            )
        for row in candidates:
            score = Decimal(str(row["rating_score"]))
            strong = score >= Decimal("95")
            result.append(
                {
                    "action_code": "BUY_REVIEW",
                    "priority": 3 if strong else 4,
                    "ts_code": row["ts_code"],
                    "name": row["name"],
                    "rating": "strong_buy" if strong else "buy",
                    "rating_label": "强烈买入" if strong else "买入",
                    "rating_score": score,
                    "screener_rank": row["screener_rank"],
                    "factor_date": row["factor_date"],
                    "signal_available_date": row["signal_available_date"],
                    "current_position": False,
                    "reason": "智能选股候选与20日研究评级一致，待盘中门禁人工复核",
                    "automatic_order": False,
                }
            )
        return sorted(result, key=lambda item: (item["priority"], item["ts_code"]))

    def precheck(
        self,
        *,
        actor: str,
        ts_code: str,
        side: str,
        trade_date_value: date,
        shares: int,
        reference_price: Decimal,
        quote_snapshot: dict[str, Any],
        research_template_code: str | None = None,
        research_observation_run_id: UUID | None = None,
        model_trial_plan_id: UUID | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(SHANGHAI_TZ)
        hard_blocks: list[str] = []
        warnings: list[str] = []
        decision_time = now.time().replace(tzinfo=None)
        if not _is_a_share_order_entry_time(decision_time):
            hard_blocks.append(
                "当前不在沪深A股竞价申报时段"
                "（09:15-09:25、09:30-11:30、13:00-15:00）"
            )
        with open_database(self.store) as connection:
            apply_migrations(connection)
            account = connection.execute(
                "select * from manual_trading_account where id=%s for update",
                (ACCOUNT_ID,),
            ).fetchone()
            if account is None:
                raise ManualTradingError("人工实操账户尚未初始化")
            cash_confirmation = _cash_confirmation_state(
                connection,
                account_id=ACCOUNT_ID,
                trade_date_value=trade_date_value,
            )
            if not cash_confirmation or not cash_confirmation["valid_for_pretrade"]:
                hard_blocks.append("当日券商可用资金尚未与系统账本完成一致性确认")
            candidate_freeze = connection.execute(
                """
                select * from manual_daily_candidate_freeze
                where account_id=%s and trade_date=%s
                """,
                (ACCOUNT_ID, trade_date_value),
            ).fetchone()
            screener_signal_snapshot: dict[str, Any] = {}
            if candidate_freeze is None:
                hard_blocks.append("今日候选池尚未冻结")
            else:
                result = connection.execute(
                    """
                    select rank, composite_score, primary_model_score,
                           auxiliary_factor_score, evidence
                    from screener_evaluation_result
                    where run_id=%s and ts_code=%s
                    """,
                    (candidate_freeze["screener_run_id"], ts_code),
                ).fetchone()
                screener_signal_snapshot = {
                    "freeze_id": candidate_freeze["id"],
                    "screener_run_id": candidate_freeze["screener_run_id"],
                    "ranking_model": candidate_freeze["ranking_model"],
                    "factor_trade_date": candidate_freeze["factor_trade_date"],
                    "signal_available_date": candidate_freeze["signal_available_date"],
                    "candidate": _json_safe(dict(result)) if result else False,
                }
                if result is None:
                    warnings.append("该证券不在今日冻结候选池内，属于池外人工决策")
            if trade_date_value != now.date():
                hard_blocks.append("预交易门禁只能核验当前交易日")
            if trade_date_value < account["start_trade_date"]:
                hard_blocks.append("人工账户尚未到启用日期")
            exchange = "SSE" if ts_code.endswith(".SH") else "SZSE"
            calendar = connection.execute(
                "select is_open from trade_calendar where exchange=%s and cal_date=%s",
                (exchange, trade_date_value),
            ).fetchone()
            if not calendar or not bool(calendar["is_open"]):
                hard_blocks.append("权威交易日历未确认当日开市")
            security = connection.execute(
                "select ts_code, name from security_master where ts_code=%s",
                (ts_code,),
            ).fetchone()
            if security is None:
                hard_blocks.append("证券主数据不存在")
            research_signal_snapshot = self._research_signal_snapshot(
                connection=connection,
                ts_code=ts_code,
                trade_date_value=trade_date_value,
                research_template_code=research_template_code,
                research_observation_run_id=research_observation_run_id,
                model_trial_plan_id=model_trial_plan_id,
            )
            if research_signal_snapshot:
                if research_template_code == "v14_micro_pilot":
                    warnings.append(
                        "该证券来自V1.4人工微型试用池；其成交只计入独立试用绩效，不能证明Top30模型已晋级"
                    )
                else:
                    warnings.append(
                        "该证券来自已人工启用的行业龙头观察池；研究血缘已冻结，仍需人工决定是否成交"
                    )
            tradeability = connection.execute(
                """
                select s.*, r.engine_version
                from daily_tradeability_snapshot s
                join tradeability_calculation_run r on r.id=s.calculation_run_id
                where s.ts_code=%s and s.trade_date <= %s
                  and r.status='succeeded' and r.readiness_passed=true
                order by s.trade_date desc, r.completed_at desc
                limit 1
                """,
                (ts_code, trade_date_value),
            ).fetchone()
            if tradeability is None:
                warnings.append("没有可追溯的可交易性快照")
            else:
                if not bool(tradeability["st_status_known"]):
                    warnings.append("ST状态未知")
                elif bool(tradeability["is_st"]):
                    warnings.append("证券处于ST风险警示状态")
                if bool(tradeability["is_suspended"]):
                    if tradeability["trade_date"] == trade_date_value:
                        hard_blocks.append("当日停牌证券不可交易")
                    else:
                        warnings.append("最近可交易性快照记录为停牌，需以券商状态复核")
                if not bool(tradeability["price_limit_known"]):
                    warnings.append("涨跌停边界未知")
                if not bool(tradeability["eligible_for_research"]):
                    warnings.append("证券未通过研究门禁，但不限制人工决策")
            rating_snapshot = self._security_rating_snapshot(
                connection,
                ts_code,
                trade_date_value,
            )
            if rating_snapshot is None:
                warnings.append("缺少历史验证后的20日研究评级")
            else:
                rating = str(rating_snapshot["rating"])
                rating_label = str(rating_snapshot["rating_label"])
                if side == "BUY" and rating in {"neutral", "sell", "strong_sell"}:
                    warnings.append(f"当前20日研究评级为{rating_label}，请复核买入依据")
                if side == "SELL" and rating in {"buy", "strong_buy"}:
                    warnings.append(f"当前20日研究评级仍为{rating_label}，请复核退出依据")
            if shares <= 0:
                hard_blocks.append("成交数量必须大于0")
            if reference_price <= 0:
                hard_blocks.append("参考价格必须大于0")
            gross = _money(reference_price * Decimal(shares))
            open_rows = connection.execute(
                """
                select ts_code, sum(remaining_share_quantity) as shares,
                       sum(cost_basis_cny * remaining_share_quantity /
                           original_share_quantity) as remaining_cost,
                       min(acquired_trade_date) as acquired_trade_date
                from manual_position_lot
                where account_id=%s and remaining_share_quantity > 0
                group by ts_code
                """,
                (ACCOUNT_ID,),
            ).fetchall()
            open_by_code = {str(item["ts_code"]): item for item in open_rows}
            marked_values = _marked_position_values(
                connection, open_rows, trade_date_value
            )
            market_value = sum(marked_values.values(), Decimal("0"))
            observable_nav = Decimal(account["cash_balance_cny"]) + market_value
            single_budget = _advisory_budget(
                observable_nav, Decimal(account["single_position_limit_rate"])
            )
            total_budget = _advisory_budget(
                observable_nav, Decimal(account["total_position_limit_rate"])
            )
            trial_budget: dict[str, Any] | None = None
            if side == "BUY":
                if shares % BOARD_LOT != 0:
                    hard_blocks.append("买入数量必须为100股整数倍")
                current_security_value = marked_values.get(ts_code, Decimal("0"))
                if current_security_value + gross > single_budget:
                    warnings.append(
                        f"预计单券市值超过当前净值5%建议阈值（{single_budget}元）"
                    )
                if market_value + gross > total_budget:
                    warnings.append(
                        f"预计总持仓市值超过当前净值20%建议阈值（{total_budget}元）"
                    )
                if research_template_code == "v14_micro_pilot":
                    if model_trial_plan_id is None:
                        hard_blocks.append("V1.4人工微型试用缺少冻结计划标识")
                    else:
                        trial_budget = self._model_trial_budget_state(
                            connection=connection,
                            plan_id=model_trial_plan_id,
                            trade_date_value=trade_date_value,
                            observable_nav=observable_nav,
                            ts_code=ts_code,
                            requested_gross=gross,
                        )
                        hard_blocks.extend(trial_budget["hard_blocks"])
                if ts_code not in open_by_code and len(open_rows) >= MAXIMUM_HOLDING_COUNT:
                    warnings.append("持仓证券数量将超过3只建议阈值")
                estimated_fee = Decimal(
                    _manual_fee_quote(
                        side=side,
                        shares=shares,
                        execution_price=reference_price,
                    )["total_fee_cny"]
                )
                if gross + estimated_fee > Decimal(account["cash_balance_cny"]):
                    hard_blocks.append("可用现金不足，请先充值或降低买入金额")
                if tradeability is not None and not bool(tradeability["can_buy_at_open"]):
                    warnings.append("最近可交易性快照显示开盘买入受限")
            else:
                holding = open_by_code.get(ts_code)
                if holding is None:
                    hard_blocks.append("账户没有该证券的可卖持仓")
                else:
                    total_shares = int(holding["shares"])
                    sellable = connection.execute(
                        """
                        select coalesce(sum(remaining_share_quantity), 0) as shares
                        from manual_position_lot
                        where account_id=%s and ts_code=%s
                          and remaining_share_quantity > 0
                          and acquired_trade_date < %s
                        """,
                        (ACCOUNT_ID, ts_code, trade_date_value),
                    ).fetchone()
                    assert sellable is not None
                    if shares > int(sellable["shares"]):
                        hard_blocks.append("T+1可卖数量不足")
                    if shares % BOARD_LOT != 0 and shares != total_shares:
                        hard_blocks.append("零股卖出必须一次性卖清该证券")
                if tradeability is not None and not bool(tradeability["can_sell_at_open"]):
                    warnings.append("最近可交易性快照显示开盘卖出受限")

            quote_status = str(quote_snapshot.get("status") or "unavailable")
            if quote_status != "ready":
                hard_blocks.append("通达信优先的盘中行情不新鲜或不可用")
            if str(quote_snapshot.get("trade_date") or "") != str(trade_date_value):
                hard_blocks.append("盘中行情日期与当前交易日不一致")
            if quote_snapshot.get("up_limit") is None or quote_snapshot.get("down_limit") is None:
                hard_blocks.append("盘中涨跌停价格边界不完整")
            else:
                up_limit = Decimal(str(quote_snapshot["up_limit"]))
                down_limit = Decimal(str(quote_snapshot["down_limit"]))
                if side == "BUY" and reference_price >= up_limit:
                    warnings.append("参考价已触及或超过涨停价，成交概率与追高风险较高")
                if side == "SELL" and reference_price <= down_limit:
                    warnings.append("参考价已触及或低于跌停价，成交可行性不足")
            allowed = not hard_blocks
            reasons = [*hard_blocks, *warnings]
            check_id = uuid4()
            account_rules = {
                "initial_capital_cny": str(INITIAL_CAPITAL),
                "observable_nav_cny": str(_money(observable_nav)),
                "advisory_single_position_cny": str(single_budget),
                "advisory_total_position_cny": str(total_budget),
                "advisory_single_position_rate": str(
                    account["single_position_limit_rate"]
                ),
                "advisory_total_position_rate": str(
                    account["total_position_limit_rate"]
                ),
                "advisory_holding_count": MAXIMUM_HOLDING_COUNT,
                "risk_controls_mode": "advisory",
                "board_lot_size": BOARD_LOT,
                "manual_limit_only": True,
                "automatic_order_allowed": False,
            }
            if trial_budget is not None:
                account_rules["model_trial_overlay"] = trial_budget
            regime_date = (
                rating_snapshot.get("factor_date") if rating_snapshot else None
            )
            if regime_date is None:
                regime_row = connection.execute(
                    """
                    select max(trade_date) as trade_date
                    from daily_factor_snapshot
                    where trade_date<%s and quality_status='valid'
                    """,
                    (trade_date_value,),
                ).fetchone()
                regime_date = regime_row["trade_date"] if regime_row else None
            market_regime = (
                ScreenerService._market_regime(connection, regime_date)
                if regime_date is not None
                else {"status": "unavailable", "affects_ranking": False}
            )
            decision_sheet = self._decision_sheet(
                connection=connection,
                account=account,
                ts_code=ts_code,
                trade_date_value=trade_date_value,
                side=side,
                shares=shares,
                reference_price=reference_price,
                open_rows=open_rows,
                market_regime=market_regime,
            )
            if side == "BUY" and decision_sheet["requested_exceeds_suggestion"]:
                warnings.append(
                    "申请数量超过单笔风险预算与仓位约束共同计算的建议数量"
                )
                reasons = [*hard_blocks, *warnings]
            account_rules["market_regime_snapshot"] = market_regime
            account_rules["position_decision_sheet"] = decision_sheet
            connection.execute(
                """
                insert into manual_pretrade_check(
                    id, account_id, ts_code, side, trade_date,
                    requested_share_quantity, reference_price, allowed, reasons,
                    warnings, hard_block_reasons, acknowledgement_required,
                    account_rule_snapshot, tradeability_snapshot, quote_snapshot,
                    quant_rating_snapshot, research_template_code,
                    research_observation_run_id, model_trial_plan_id,
                    research_signal_snapshot,
                    daily_candidate_freeze_id, screener_signal_snapshot,
                    expires_at, created_by
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    check_id,
                    ACCOUNT_ID,
                    ts_code,
                    side,
                    trade_date_value,
                    shares,
                    reference_price,
                    allowed,
                    Jsonb(reasons),
                    Jsonb(warnings),
                    Jsonb(hard_blocks),
                    bool(warnings),
                    Jsonb(account_rules),
                    Jsonb(_json_safe(dict(tradeability) if tradeability else {})),
                    Jsonb(_json_safe(quote_snapshot)),
                    Jsonb(_json_safe(rating_snapshot or {})),
                    research_template_code,
                    research_observation_run_id,
                    model_trial_plan_id,
                    Jsonb(_json_safe(research_signal_snapshot)),
                    candidate_freeze["id"] if candidate_freeze else None,
                    Jsonb(_json_safe(screener_signal_snapshot)),
                    now + timedelta(seconds=PRECHECK_TTL_SECONDS),
                    actor,
                ),
            )
            connection.commit()
            return {
                "id": check_id,
                "allowed": allowed,
                "reasons": reasons,
                "warnings": warnings,
                "hard_block_reasons": hard_blocks,
                "acknowledgement_required": bool(warnings),
                "expires_at": now + timedelta(seconds=PRECHECK_TTL_SECONDS),
                "quote_source": quote_snapshot.get("source"),
                "quote_captured_at": quote_snapshot.get("captured_at"),
                "tradeability_date": tradeability["trade_date"] if tradeability else None,
                "quant_rating_label": (
                    rating_snapshot["rating_label"] if rating_snapshot else None
                ),
                "quant_rating_score": (
                    rating_snapshot["rating_score"] if rating_snapshot else None
                ),
                "quant_rating_signal_available_date": (
                    rating_snapshot["signal_available_date"] if rating_snapshot else None
                ),
                "market_regime": market_regime,
                "decision_sheet": decision_sheet,
                "research_template_code": research_template_code,
                "research_observation_run_id": research_observation_run_id,
                "model_trial_plan_id": model_trial_plan_id,
                "research_signal_snapshot": research_signal_snapshot,
                "result_boundary": "门禁结果只用于人工决策，不会创建、路由或提交订单。",
            }

    @staticmethod
    def _model_trial_budget_state(
        *,
        connection: Any,
        plan_id: UUID,
        trade_date_value: date,
        observable_nav: Decimal,
        ts_code: str,
        requested_gross: Decimal,
    ) -> dict[str, Any]:
        plan = connection.execute(
            """
            select micro_pilot_policy
            from model_v14_forward_trial_plan where id=%s
            """,
            (plan_id,),
        ).fetchone()
        if plan is None:
            raise ManualTradingError("V1.4人工微型试用计划不存在")
        policy = dict(plan.get("micro_pilot_policy") or {})
        if (
            Decimal(str(policy.get("total_capital_limit_rate")))
            != MODEL_TRIAL_TOTAL_LIMIT
            or Decimal(str(policy.get("single_security_limit_rate")))
            != MODEL_TRIAL_SINGLE_LIMIT
            or bool(policy.get("leverage_allowed"))
            or bool(policy.get("automatic_order_allowed"))
        ):
            raise ManualTradingError("V1.4人工微型试用风险契约发生漂移")
        open_rows = connection.execute(
            """
            select lot.ts_code,
                   sum(lot.remaining_share_quantity) as shares,
                   sum(lot.cost_basis_cny * lot.remaining_share_quantity /
                       lot.original_share_quantity) as remaining_cost
            from manual_position_lot lot
            join manual_trade_fill buy_fill on buy_fill.id=lot.buy_fill_id
            where lot.account_id=%s
              and lot.remaining_share_quantity>0
              and buy_fill.model_trial_plan_id=%s
            group by lot.ts_code
            """,
            (ACCOUNT_ID, plan_id),
        ).fetchall()
        values = _marked_position_values(connection, open_rows, trade_date_value)
        pilot_market_value = sum(values.values(), Decimal("0"))
        current_security_value = values.get(ts_code, Decimal("0"))
        total_limit = _advisory_budget(observable_nav, MODEL_TRIAL_TOTAL_LIMIT)
        single_limit = _advisory_budget(observable_nav, MODEL_TRIAL_SINGLE_LIMIT)
        hard_blocks: list[str] = []
        if current_security_value + requested_gross > single_limit:
            hard_blocks.append(
                f"V1.4微型试用单券硬上限为当前净值1%（{single_limit}元）"
            )
        if pilot_market_value + requested_gross > total_limit:
            hard_blocks.append(
                f"V1.4微型试用总资金硬上限为当前净值5%（{total_limit}元）"
            )
        if ts_code not in values and len(values) >= MAXIMUM_HOLDING_COUNT:
            hard_blocks.append("V1.4微型试用同时持仓不得超过3只")
        return {
            "plan_id": str(plan_id),
            "observable_nav_cny": str(_money(observable_nav)),
            "pilot_market_value_cny": str(_money(pilot_market_value)),
            "current_security_value_cny": str(_money(current_security_value)),
            "requested_gross_cny": str(_money(requested_gross)),
            "single_limit_rate": str(MODEL_TRIAL_SINGLE_LIMIT),
            "single_limit_cny": str(single_limit),
            "total_limit_rate": str(MODEL_TRIAL_TOTAL_LIMIT),
            "total_limit_cny": str(total_limit),
            "maximum_simultaneous_holdings": MAXIMUM_HOLDING_COUNT,
            "leverage_allowed": False,
            "automatic_order_allowed": False,
            "risk_controls_mode": "hard",
            "hard_blocks": hard_blocks,
        }

    @staticmethod
    def _research_signal_snapshot(
        *,
        connection: Any,
        ts_code: str,
        trade_date_value: date,
        research_template_code: str | None,
        research_observation_run_id: UUID | None,
        model_trial_plan_id: UUID | None = None,
    ) -> dict[str, Any]:
        if (
            research_template_code is None
            and research_observation_run_id is None
            and model_trial_plan_id is None
        ):
            return {}
        if research_template_code == "v14_micro_pilot":
            if model_trial_plan_id is None:
                raise ManualTradingError("V1.4人工微型试用缺少冻结计划")
            if research_observation_run_id is not None:
                raise ManualTradingError("V1.4人工微型试用不得混用行业龙头观察批次")
            row = connection.execute(
                """
                select plan.id, plan.plan_version, plan.model_version,
                       plan.artifact_checksum, plan.factor_trade_date,
                       plan.signal_available_date,
                       plan.shadow_strategy_code, plan.micro_strategy_code,
                       plan.evidence_fingerprint, member.observation_rank,
                       member.selection_reason, member.risk_items,
                       member.model_evidence
                from model_v14_forward_trial_plan plan
                join model_v14_forward_trial_micro_member member
                  on member.plan_id=plan.id
                where plan.id=%s and member.ts_code=%s
                  and plan.planned_start_date<=%s
                """,
                (model_trial_plan_id, ts_code, trade_date_value),
            ).fetchone()
            if row is None:
                raise ManualTradingError(
                    "证券不属于该时点已冻结的V1.4人工微型试用池"
                )
            return {
                "template_code": "v14_micro_pilot",
                "model_trial_plan_id": str(row["id"]),
                "plan_version": row["plan_version"],
                "model_version": row["model_version"],
                "artifact_checksum": str(row["artifact_checksum"]).strip(),
                "factor_trade_date": row["factor_trade_date"],
                "signal_available_date": row["signal_available_date"],
                "shadow_strategy_code": row["shadow_strategy_code"],
                "micro_strategy_code": row["micro_strategy_code"],
                "observation_rank": row["observation_rank"],
                "selection_reason": row["selection_reason"],
                "risk_items": row["risk_items"],
                "model_evidence": row["model_evidence"],
                "plan_evidence_fingerprint": str(
                    row["evidence_fingerprint"]
                ).strip(),
                "proves_v14_top30_performance": False,
                "automatic_order": False,
            }
        if research_template_code != "industry_leader":
            raise ManualTradingError("不支持的人工研究绩效血缘")
        if research_observation_run_id is None:
            raise ManualTradingError("行业龙头人工核验缺少观察批次")
        if model_trial_plan_id is not None:
            raise ManualTradingError("行业龙头观察池不得混用V1.4试用计划")
        row = connection.execute(
            """
            select run.id, run.observation_version, run.as_of_date,
                   run.signal_available_date, run.summary,
                   result.industry_l1_code, result.industry_l1_name,
                   result.industry_rank, result.composite_score,
                   result.scale_percentile, result.profitability_percentile,
                   result.liquidity_percentile
            from industry_leader_observation_run run
            join industry_leader_observation_result result
              on result.run_id=run.id
            where run.id=%s and run.status='succeeded'
              and run.lifecycle_status='active'
              and run.readiness_status='research_only'
              and run.signal_available_date<=%s
              and result.ts_code=%s
              and result.selected_for_observation=true
            """,
            (research_observation_run_id, trade_date_value, ts_code),
        ).fetchone()
        if row is None:
            raise ManualTradingError("证券不属于该时点已人工启用的行业龙头观察池")
        selected_per_industry = int((row.get("summary") or {}).get("selected_per_industry") or 0)
        if (
            selected_per_industry not in {6, 10}
            or int(row["industry_rank"]) > selected_per_industry
        ):
            raise ManualTradingError("观察批次不是已确认的行业Top6/Top10口径")
        return {
            "template_code": "industry_leader",
            "observation_run_id": str(row["id"]),
            "observation_version": row["observation_version"],
            "as_of_date": row["as_of_date"],
            "signal_available_date": row["signal_available_date"],
            "industry_l1_code": row["industry_l1_code"],
            "industry_l1_name": row["industry_l1_name"],
            "industry_rank": row["industry_rank"],
            "composite_score": row["composite_score"],
            "scale_percentile": row["scale_percentile"],
            "profitability_percentile": row["profitability_percentile"],
            "liquidity_percentile": row["liquidity_percentile"],
            "automatic_order": False,
        }

    @staticmethod
    def _security_rating_snapshot(
        connection: Any,
        ts_code: str,
        available_on: date,
    ) -> dict[str, Any] | None:
        row = connection.execute(
            """
            with latest_date as (
                select max(trade_date) as trade_date
                from daily_linear_factor_score
                where signal_available_date <= %s
            ), ranked_score as (
                select score.ts_code, score.trade_date,
                       score.signal_available_date, score.model_version,
                       score.calculation_run_id,
                       percent_rank() over (
                           order by score.model_score
                       ) * 100.0 as rating_score
                from daily_linear_factor_score score
                join latest_date latest on latest.trade_date=score.trade_date
                join linear_factor_model_run model
                  on model.id=score.calculation_run_id
                 and model.status='succeeded'
                where exists (
                    select 1
                    from linear_factor_model_period_metric validation
                    join linear_factor_model_period_metric test
                      on test.run_id=validation.run_id
                     and test.period='test' and test.horizon_days=20
                    where validation.run_id=model.id
                      and validation.period='validation'
                      and validation.horizon_days=20
                      and validation.mean_rank_ic > 0
                      and validation.positive_rank_ic_ratio > 0.5
                      and test.mean_rank_ic > 0
                      and test.positive_rank_ic_ratio > 0.5
                )
            )
            select * from ranked_score where ts_code=%s
            """,
            (available_on, ts_code),
        ).fetchone()
        if row is None:
            return None
        score = Decimal(str(row["rating_score"]))
        if score >= Decimal("95"):
            rating, label = "strong_buy", "强烈买入"
        elif score >= Decimal("80"):
            rating, label = "buy", "买入"
        elif score <= Decimal("5"):
            rating, label = "strong_sell", "强烈卖出"
        elif score <= Decimal("20"):
            rating, label = "sell", "卖出"
        else:
            rating, label = "neutral", "中性"
        return {
            **dict(row),
            "rating": rating,
            "rating_label": label,
            "release_scope": "research_only",
            "automatic_order": False,
        }

    def record_fill(
        self,
        *,
        actor: str,
        pretrade_check_id: UUID,
        executed_at: datetime,
        execution_price: Decimal,
        fee_quote_fingerprint: str,
        fee_quote_confirmed: bool,
        broker_reference: str,
        gate_exception_reason: str | None,
    ) -> dict[str, Any]:
        if executed_at.tzinfo is None:
            executed_at = executed_at.replace(tzinfo=SHANGHAI_TZ)
        local_executed = executed_at.astimezone(SHANGHAI_TZ)
        local_time = local_executed.time().replace(tzinfo=None)
        if not _is_a_share_execution_time(local_time):
            raise ManualTradingError(
                "成交时间不在沪深A股真实撮合时段内；集合竞价成交应记录09:25或15:00"
            )
        if execution_price <= 0:
            raise ManualTradingError("成交价格必须大于0")
        if not fee_quote_confirmed:
            raise ManualTradingError("请先确认系统自动计算的交易费用")
        broker_reference = broker_reference.strip()
        if not broker_reference:
            raise ManualTradingError("券商成交编号不能为空")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            check = connection.execute(
                "select * from manual_pretrade_check where id=%s for update",
                (pretrade_check_id,),
            ).fetchone()
            if check is None or check["account_id"] != ACCOUNT_ID:
                raise ManualTradingError("预交易门禁记录不存在")
            if not bool(check["allowed"]):
                raise ManualTradingError("交易所或账户账务硬约束未通过，禁止录入成交")
            expired = datetime.now(SHANGHAI_TZ) > check["expires_at"]
            warnings = list(check.get("warnings") or [])
            if expired:
                raise ManualTradingError("预交易门禁已过期，请重新获取实时行情并执行门禁")
            gate_exception = bool(warnings)
            if gate_exception and not (gate_exception_reason or "").strip():
                raise ManualTradingError("门禁存在研究预警，请填写人工确认原因")
            if local_executed.date() != check["trade_date"]:
                raise ManualTradingError("成交时间与门禁交易日不一致")
            quote_snapshot = check["quote_snapshot"]
            up_limit = quote_snapshot.get("up_limit")
            down_limit = quote_snapshot.get("down_limit")
            if up_limit is not None and execution_price > Decimal(str(up_limit)):
                raise ManualTradingError("成交价格超过门禁记录的涨停价")
            if down_limit is not None and execution_price < Decimal(str(down_limit)):
                raise ManualTradingError("成交价格低于门禁记录的跌停价")
            duplicate = connection.execute(
                "select 1 from manual_trade_fill where pretrade_check_id=%s",
                (pretrade_check_id,),
            ).fetchone()
            if duplicate:
                raise ManualTradingError("该预交易门禁已经绑定成交回报")
            account = connection.execute(
                "select * from manual_trading_account where id=%s for update",
                (ACCOUNT_ID,),
            ).fetchone()
            assert account is not None
            cash_confirmation = _cash_confirmation_state(
                connection,
                account_id=ACCOUNT_ID,
                trade_date_value=check["trade_date"],
            )
            if not cash_confirmation or not cash_confirmation["valid_for_pretrade"]:
                raise ManualTradingError("成交登记前券商可用资金确认已失效，请重新确认")
            shares = int(check["requested_share_quantity"])
            side = str(check["side"])
            fee_quote = _manual_fee_quote(
                side=side,
                shares=shares,
                execution_price=execution_price,
            )
            if fee_quote["quote_fingerprint"] != fee_quote_fingerprint:
                raise ManualTradingError("费用报价已变化，请重新核对系统自动计算结果")
            gross = Decimal(fee_quote["gross_amount_cny"])
            commission_cny = Decimal(fee_quote["commission_cny"])
            stamp_duty_cny = Decimal(fee_quote["stamp_duty_cny"])
            other_fee_cny = Decimal(fee_quote["transfer_fee_cny"])
            fees = Decimal(fee_quote["total_fee_cny"])
            cash_delta = Decimal(fee_quote["cash_delta_cny"])
            new_cash = _money(Decimal(account["cash_balance_cny"]) + cash_delta)
            if new_cash < 0:
                raise ManualTradingError("成交回报将导致账户现金为负，禁止录入")
            if side == "BUY" and check.get("research_template_code") == "v14_micro_pilot":
                plan_id = check.get("model_trial_plan_id")
                if plan_id is None:
                    raise ManualTradingError("V1.4微型试用成交缺少冻结计划血缘")
                open_rows = connection.execute(
                    """
                    select ts_code, sum(remaining_share_quantity) as shares,
                           sum(cost_basis_cny * remaining_share_quantity /
                               original_share_quantity) as remaining_cost
                    from manual_position_lot
                    where account_id=%s and remaining_share_quantity>0
                    group by ts_code
                    """,
                    (ACCOUNT_ID,),
                ).fetchall()
                market_value = sum(
                    _marked_position_values(
                        connection, open_rows, check["trade_date"]
                    ).values(),
                    Decimal("0"),
                )
                trial_budget = self._model_trial_budget_state(
                    connection=connection,
                    plan_id=plan_id,
                    trade_date_value=check["trade_date"],
                    observable_nav=Decimal(account["cash_balance_cny"]) + market_value,
                    ts_code=str(check["ts_code"]),
                    requested_gross=gross,
                )
                if trial_budget["hard_blocks"]:
                    raise ManualTradingError(
                        "成交登记时V1.4微型试用硬门禁已变化："
                        + "；".join(trial_budget["hard_blocks"])
                    )
            fill_id = uuid4()
            connection.execute(
                """
                insert into manual_trade_fill(
                    id, account_id, pretrade_check_id, ts_code, side, trade_date,
                    executed_at, share_quantity, execution_price, gross_amount_cny,
                    commission_cny, stamp_duty_cny, other_fee_cny, cash_delta_cny,
                    broker_reference, gate_exception, gate_exception_reason,
                    fee_calculation_source, fee_policy_snapshot,
                    fee_quote_fingerprint, fee_confirmed_by, fee_confirmed_at,
                    research_template_code, research_observation_run_id,
                    model_trial_plan_id, research_signal_snapshot,
                    daily_candidate_freeze_id,
                    screener_signal_snapshot, created_by
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, clock_timestamp(), %s, %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    fill_id,
                    ACCOUNT_ID,
                    pretrade_check_id,
                    check["ts_code"],
                    side,
                    check["trade_date"],
                    executed_at,
                    shares,
                    execution_price,
                    gross,
                    commission_cny,
                    stamp_duty_cny,
                    other_fee_cny,
                    cash_delta,
                    broker_reference,
                    gate_exception,
                    (gate_exception_reason or "").strip() or None,
                    "system_standard_estimate_confirmed",
                    Jsonb(fee_quote["policy_snapshot"]),
                    fee_quote["quote_fingerprint"],
                    actor,
                    check.get("research_template_code"),
                    check.get("research_observation_run_id"),
                    check.get("model_trial_plan_id"),
                    Jsonb(_json_safe(check.get("research_signal_snapshot") or {})),
                    check.get("daily_candidate_freeze_id"),
                    Jsonb(_json_safe(check.get("screener_signal_snapshot") or {})),
                    actor,
                ),
            )
            closed_episode_id: UUID | None = None
            review_id: UUID | None = None
            if side == "BUY":
                cycle = connection.execute(
                    """
                    select position_cycle_id from manual_position_lot
                    where account_id=%s and ts_code=%s and remaining_share_quantity > 0
                    order by acquired_trade_date limit 1
                    """,
                    (ACCOUNT_ID, check["ts_code"]),
                ).fetchone()
                cycle_id = cycle["position_cycle_id"] if cycle else uuid4()
                connection.execute(
                    """
                    insert into manual_position_lot(
                        id, position_cycle_id, account_id, ts_code, buy_fill_id,
                        acquired_trade_date, original_share_quantity,
                        remaining_share_quantity, cost_basis_cny
                    ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        uuid4(),
                        cycle_id,
                        ACCOUNT_ID,
                        check["ts_code"],
                        fill_id,
                        check["trade_date"],
                        shares,
                        shares,
                        _money(gross + fees),
                    ),
                )
            else:
                closed_episode_id, review_id = self._allocate_sale_and_review(
                    connection=connection,
                    actor=actor,
                    sell_fill_id=fill_id,
                    ts_code=str(check["ts_code"]),
                    trade_date_value=check["trade_date"],
                    shares=shares,
                )
            connection.execute(
                """
                update manual_trading_account
                set cash_balance_cny=%s, lifecycle_status='active',
                    updated_at=clock_timestamp()
                where id=%s
                """,
                (new_cash, ACCOUNT_ID),
            )
            connection.commit()
            return {
                "fill_id": fill_id,
                "side": side,
                "ts_code": check["ts_code"],
                "share_quantity": shares,
                "execution_price": execution_price,
                "gross_amount_cny": gross,
                "commission_cny": commission_cny,
                "stamp_duty_cny": stamp_duty_cny,
                "transfer_fee_cny": other_fee_cny,
                "total_fee_cny": fees,
                "fee_source": "system_standard_estimate_confirmed",
                "fee_policy_version": MANUAL_FEE_POLICY_VERSION,
                "cash_delta_cny": cash_delta,
                "cash_balance_cny": new_cash,
                "closed_episode_id": closed_episode_id,
                "post_exit_review_id": review_id,
                "automatic_order": False,
                "gate_exception": gate_exception,
                "research_template_code": check.get("research_template_code"),
                "research_observation_run_id": check.get("research_observation_run_id"),
                "model_trial_plan_id": check.get("model_trial_plan_id"),
                "result_boundary": (
                    "这是人工确认的券商成交回报；费用由系统按版本化口径估算，"
                    "最终以券商交割单逐笔对账为准，不是系统订单。"
                ),
            }

    def fee_quote(
        self,
        *,
        pretrade_check_id: UUID,
        execution_price: Decimal,
    ) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            check = connection.execute(
                "select * from manual_pretrade_check where id=%s",
                (pretrade_check_id,),
            ).fetchone()
            if check is None or check["account_id"] != ACCOUNT_ID:
                raise ManualTradingError("预交易门禁记录不存在")
            if not bool(check["allowed"]):
                raise ManualTradingError("预交易门禁未通过，不能计算成交费用")
            return _manual_fee_quote(
                side=str(check["side"]),
                shares=int(check["requested_share_quantity"]),
                execution_price=execution_price,
            )

    def _allocate_sale_and_review(
        self,
        *,
        connection: Any,
        actor: str,
        sell_fill_id: UUID,
        ts_code: str,
        trade_date_value: date,
        shares: int,
    ) -> tuple[UUID | None, UUID | None]:
        lots = connection.execute(
            """
            select * from manual_position_lot
            where account_id=%s and ts_code=%s
              and remaining_share_quantity > 0
              and acquired_trade_date < %s
            order by acquired_trade_date, created_at
            for update
            """,
            (ACCOUNT_ID, ts_code, trade_date_value),
        ).fetchall()
        remaining = shares
        cycle_id: UUID | None = None
        for lot in lots:
            if remaining <= 0:
                break
            cycle_id = lot["position_cycle_id"]
            allocated = min(remaining, int(lot["remaining_share_quantity"]))
            allocated_cost = _money(
                Decimal(lot["cost_basis_cny"])
                * Decimal(allocated)
                / Decimal(lot["original_share_quantity"])
            )
            connection.execute(
                """
                insert into manual_trade_lot_allocation(
                    sell_fill_id, position_lot_id, allocated_share_quantity,
                    allocated_cost_basis_cny
                ) values (%s, %s, %s, %s)
                """,
                (sell_fill_id, lot["id"], allocated, allocated_cost),
            )
            connection.execute(
                """
                update manual_position_lot
                set remaining_share_quantity=remaining_share_quantity-%s,
                    updated_at=clock_timestamp()
                where id=%s
                """,
                (allocated, lot["id"]),
            )
            remaining -= allocated
        if remaining:
            raise ManualTradingError("T+1持仓分配不足，卖出成交无法入账")
        open_after = connection.execute(
            """
            select count(*) as count from manual_position_lot
            where account_id=%s and ts_code=%s and remaining_share_quantity > 0
            """,
            (ACCOUNT_ID, ts_code),
        ).fetchone()
        if int(open_after["count"]) > 0 or cycle_id is None:
            return None, None

        aggregate = connection.execute(
            """
            select min(l.acquired_trade_date) as opened_trade_date,
                   sum(l.original_share_quantity) as total_shares,
                   sum(l.cost_basis_cny) as cost_basis,
                   sum(a.allocated_share_quantity) as allocated_shares,
                   sum(
                       (f.gross_amount_cny - f.commission_cny -
                        f.stamp_duty_cny - f.other_fee_cny)
                       * a.allocated_share_quantity / f.share_quantity
                   ) as net_proceeds
            from manual_position_lot l
            join manual_trade_lot_allocation a on a.position_lot_id=l.id
            join manual_trade_fill f on f.id=a.sell_fill_id
            where l.position_cycle_id=%s
            """,
            (cycle_id,),
        ).fetchone()
        cost_basis = _money(Decimal(aggregate["cost_basis"]))
        net_proceeds = _money(Decimal(aggregate["net_proceeds"]))
        pnl = _money(net_proceeds - cost_basis)
        realized_return = (net_proceeds / cost_basis - Decimal("1")).quantize(
            Decimal("0.000000000001"), rounding=ROUND_HALF_UP
        )
        episode_id = uuid4()
        connection.execute(
            """
            insert into manual_closed_episode(
                id, account_id, ts_code, opened_trade_date, closed_trade_date,
                total_share_quantity, cost_basis_cny, net_proceeds_cny,
                realized_pnl_cny, realized_return, close_fill_id
            ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                episode_id,
                ACCOUNT_ID,
                ts_code,
                aggregate["opened_trade_date"],
                trade_date_value,
                aggregate["total_shares"],
                cost_basis,
                net_proceeds,
                pnl,
                realized_return,
                sell_fill_id,
            ),
        )
        review_id = self._create_post_exit_review(connection, episode_id, cycle_id, actor)
        return episode_id, review_id

    def _create_post_exit_review(
        self, connection: Any, episode_id: UUID, cycle_id: UUID, actor: str
    ) -> UUID:
        episode = connection.execute(
            "select * from manual_closed_episode where id=%s",
            (episode_id,),
        ).fetchone()
        binding = connection.execute(
            """
            select * from manual_strategy_binding
            where account_id=%s and activation_status='active_observation'
            """,
            (ACCOUNT_ID,),
        ).fetchone()
        bars = connection.execute(
            """
            select trade_date, high, low, close
            from daily_bar
            where ts_code=%s and trade_date between %s and %s
              and quality_status='valid'
            order by trade_date
            """,
            (episode["ts_code"], episode["opened_trade_date"], episode["closed_trade_date"]),
        ).fetchall()
        fills = connection.execute(
            """
            select f.side, f.trade_date, f.share_quantity, f.execution_price,
                   f.gross_amount_cny, f.commission_cny, f.stamp_duty_cny,
                   f.other_fee_cny
            from manual_trade_fill f
            where f.id in (
                select buy_fill_id from manual_position_lot where position_cycle_id=%s
                union
                select a.sell_fill_id from manual_trade_lot_allocation a
                join manual_position_lot l on l.id=a.position_lot_id
                where l.position_cycle_id=%s
            )
            order by f.executed_at
            """,
            (cycle_id, cycle_id),
        ).fetchall()
        buy_fills = [item for item in fills if item["side"] == "BUY"]
        sell_fills = [item for item in fills if item["side"] == "SELL"]
        buy_shares = sum((Decimal(item["share_quantity"]) for item in buy_fills), Decimal("0"))
        sell_shares = sum((Decimal(item["share_quantity"]) for item in sell_fills), Decimal("0"))
        avg_buy = (
            sum(
                (
                    Decimal(item["execution_price"]) * Decimal(item["share_quantity"])
                    for item in buy_fills
                ),
                Decimal("0"),
            )
            / buy_shares
        )
        avg_sell = (
            sum(
                (
                    Decimal(item["execution_price"]) * Decimal(item["share_quantity"])
                    for item in sell_fills
                ),
                Decimal("0"),
            )
            / sell_shares
        )
        price_return = avg_sell / avg_buy - Decimal("1")
        minimum_low = min((Decimal(item["low"]) for item in bars), default=avg_buy)
        maximum_high = max((Decimal(item["high"]) for item in bars), default=avg_buy)
        mae = minimum_low / avg_buy - Decimal("1")
        mfe = maximum_high / avg_buy - Decimal("1")
        benchmark_rows = connection.execute(
            """
            select trade_date, avg(pct_change / 100.0) as daily_return
            from daily_bar
            where trade_date between %s and %s and quality_status='valid'
              and pct_change is not null
            group by trade_date order by trade_date
            """,
            (episode["opened_trade_date"], episode["closed_trade_date"]),
        ).fetchall()
        benchmark_value = Decimal("1")
        for item in benchmark_rows:
            benchmark_value *= Decimal("1") + Decimal(item["daily_return"])
        benchmark_return = benchmark_value - Decimal("1")
        score_rows = connection.execute(
            """
            select distinct on (trade_date) trade_date, model_version, model_score,
                   signal_available_date, calculation_run_id
            from daily_linear_factor_score
            where ts_code=%s and trade_date in (%s, %s)
              and signal_available_date <= trade_date
            order by trade_date, calculated_at desc
            """,
            (episode["ts_code"], episode["opened_trade_date"], episode["closed_trade_date"]),
        ).fetchall()
        fees = sum(
            (
                Decimal(item["commission_cny"])
                + Decimal(item["stamp_duty_cny"])
                + Decimal(item["other_fee_cny"])
                for item in fills
            ),
            Decimal("0"),
        )
        metrics = {
            "actual_realized_pnl_cny": str(episode["realized_pnl_cny"]),
            "actual_realized_return": str(episode["realized_return"]),
            "price_only_return": str(price_return),
            "execution_and_fee_drag": str(Decimal(episode["realized_return"]) - price_return),
            "total_fee_cny": str(_money(fees)),
            "holding_calendar_days": (
                episode["closed_trade_date"] - episode["opened_trade_date"]
            ).days,
            "observed_trade_days": len(bars),
            "maximum_favorable_excursion": str(mfe),
            "maximum_adverse_excursion": str(mae),
            "internal_equal_weight_proxy_return": str(benchmark_return),
            "active_return_vs_internal_proxy": str(
                Decimal(episode["realized_return"]) - benchmark_return
            ),
            "average_buy_price": str(avg_buy),
            "average_sell_price": str(avg_sell),
            "frozen_strategy_replay": "same_episode_point_in_time_replay_completed",
            "factor_score_observations": _json_safe([dict(item) for item in score_rows]),
        }
        lineage = {
            "account_id": str(ACCOUNT_ID),
            "episode_id": str(episode_id),
            "position_cycle_id": str(cycle_id),
            "strategy_binding_id": str(binding["id"]),
            "strategy_fingerprint": binding["frozen_fingerprint"],
            "bar_source_table": "daily_bar",
            "factor_source_table": "daily_linear_factor_score",
            "benchmark_kind": "internal_equal_weight_proxy_non_official",
            "created_by": actor,
        }
        review_id = uuid4()
        connection.execute(
            """
            insert into manual_post_exit_review(
                id, episode_id, trigger_mode, status, review_version,
                frozen_strategy_binding_id, metrics, lineage, completed_at
            ) values (%s, %s, 'automatic', 'completed', %s, %s, %s, %s, clock_timestamp())
            """,
            (
                review_id,
                episode_id,
                "manual-post-exit-review-v1.0",
                binding["id"],
                Jsonb(metrics),
                Jsonb(lineage),
            ),
        )
        return review_id

    def record_cash_flow(
        self,
        *,
        actor: str,
        flow_type: str,
        occurred_at: datetime,
        amount_cny: Decimal,
        external_reference: str,
        note: str | None,
    ) -> dict[str, Any]:
        if flow_type not in {"DEPOSIT", "WITHDRAWAL"}:
            raise ManualTradingError("资金流水类型无效")
        if amount_cny <= 0:
            raise ManualTradingError("充值或取现金额必须大于0")
        external_reference = external_reference.strip()
        if not external_reference:
            raise ManualTradingError("资金流水外部编号不能为空")
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=SHANGHAI_TZ)
        occurred_at = occurred_at.astimezone(SHANGHAI_TZ)
        if occurred_at > datetime.now(SHANGHAI_TZ) + timedelta(minutes=5):
            raise ManualTradingError("资金流水时间不能晚于当前时间")
        amount = _money(amount_cny)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            account = connection.execute(
                "select * from manual_trading_account where id=%s for update",
                (ACCOUNT_ID,),
            ).fetchone()
            if account is None:
                raise ManualTradingError("人工实操账户尚未初始化")
            if account["lifecycle_status"] not in {"initialized", "active"}:
                raise ManualTradingError("人工实操账户当前不可登记资金流水")
            before = Decimal(account["cash_balance_cny"])
            after = before + amount if flow_type == "DEPOSIT" else before - amount
            after = _money(after)
            if after < 0:
                raise ManualTradingError("取现金额超过当前可用现金")
            flow_id = uuid4()
            connection.execute(
                """
                insert into manual_account_cash_flow(
                    id, account_id, flow_type, occurred_at, amount_cny,
                    cash_balance_before_cny, cash_balance_after_cny,
                    external_reference, note, created_by
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    flow_id,
                    ACCOUNT_ID,
                    flow_type,
                    occurred_at,
                    amount,
                    before,
                    after,
                    external_reference,
                    (note or "").strip() or None,
                    actor,
                ),
            )
            connection.execute(
                """
                update manual_trading_account
                set cash_balance_cny=%s, lifecycle_status='active',
                    updated_at=clock_timestamp()
                where id=%s
                """,
                (after, ACCOUNT_ID),
            )
            connection.commit()
        return {
            "flow_id": flow_id,
            "flow_type": flow_type,
            "occurred_at": occurred_at,
            "amount_cny": amount,
            "cash_balance_before_cny": before,
            "cash_balance_after_cny": after,
            "performance_treatment": "external_cash_flow_excluded_from_pnl",
        }

    def fills(self, limit: int = 100) -> list[dict[str, Any]]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            rows = connection.execute(
                """
                select f.*, m.name from manual_trade_fill f
                join security_master m on m.ts_code=f.ts_code
                where f.account_id=%s
                order by f.executed_at desc limit %s
                """,
                (ACCOUNT_ID, limit),
            ).fetchall()
            return [_json_safe(dict(item)) for item in rows]

    def record_broker_statement_line(
        self,
        *,
        actor: str,
        broker_reference: str,
        ts_code: str,
        side: str,
        executed_at: datetime,
        share_quantity: int,
        execution_price: Decimal,
        commission_cny: Decimal,
        stamp_duty_cny: Decimal,
        other_fee_cny: Decimal,
    ) -> dict[str, Any]:
        reference = broker_reference.strip()
        if not reference:
            raise ManualTradingError("券商成交编号不能为空")
        if executed_at.tzinfo is None:
            executed_at = executed_at.replace(tzinfo=SHANGHAI_TZ)
        executed_at = executed_at.astimezone(SHANGHAI_TZ)
        if side not in {"BUY", "SELL"}:
            raise ManualTradingError("券商对账方向无效")
        if share_quantity <= 0 or execution_price <= 0:
            raise ManualTradingError("券商对账数量和价格必须大于0")
        if min(commission_cny, stamp_duty_cny, other_fee_cny) < 0:
            raise ManualTradingError("券商对账费用不得为负数")
        gross = _money(execution_price * Decimal(share_quantity))
        payload = {
            "broker_reference": reference,
            "ts_code": ts_code,
            "side": side,
            "executed_at": executed_at.isoformat(),
            "share_quantity": share_quantity,
            "execution_price": str(execution_price),
            "commission_cny": str(commission_cny),
            "stamp_duty_cny": str(stamp_duty_cny),
            "other_fee_cny": str(other_fee_cny),
        }
        with open_database(self.store) as connection:
            apply_migrations(connection)
            duplicate = connection.execute(
                """
                select 1 from manual_broker_statement_line
                where account_id=%s and broker_reference=%s
                """,
                (ACCOUNT_ID, reference),
            ).fetchone()
            if duplicate:
                raise ManualTradingError("该券商成交编号已经登记对账")
            statement_id = uuid4()
            connection.execute(
                """
                insert into manual_broker_statement_line(
                    id, account_id, broker_reference, ts_code, side,
                    trade_date, executed_at, share_quantity, execution_price,
                    gross_amount_cny, commission_cny, stamp_duty_cny,
                    other_fee_cny, source_fingerprint, created_by
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    statement_id,
                    ACCOUNT_ID,
                    reference,
                    ts_code,
                    side,
                    executed_at.date(),
                    executed_at,
                    share_quantity,
                    execution_price,
                    gross,
                    _money(commission_cny),
                    _money(stamp_duty_cny),
                    _money(other_fee_cny),
                    _fingerprint(payload),
                    actor,
                ),
            )
            fill = connection.execute(
                """
                select * from manual_trade_fill
                where account_id=%s and broker_reference=%s
                """,
                (ACCOUNT_ID, reference),
            ).fetchone()
            differences: dict[str, Any] = {}
            if fill is not None:
                comparisons = {
                    "ts_code": (str(fill["ts_code"]), ts_code),
                    "side": (str(fill["side"]), side),
                    "trade_date": (str(fill["trade_date"]), str(executed_at.date())),
                    "share_quantity": (
                        int(fill["share_quantity"]),
                        share_quantity,
                    ),
                    "execution_price": (
                        str(fill["execution_price"]),
                        str(execution_price),
                    ),
                    "commission_cny": (
                        str(fill["commission_cny"]),
                        str(_money(commission_cny)),
                    ),
                    "stamp_duty_cny": (
                        str(fill["stamp_duty_cny"]),
                        str(_money(stamp_duty_cny)),
                    ),
                    "other_fee_cny": (
                        str(fill["other_fee_cny"]),
                        str(_money(other_fee_cny)),
                    ),
                }
                differences = {
                    field: {"manual_fill": pair[0], "broker_statement": pair[1]}
                    for field, pair in comparisons.items()
                    if pair[0] != pair[1]
                }
                time_delta = abs((fill["executed_at"] - executed_at).total_seconds())
                if time_delta > 1:
                    differences["executed_at"] = {
                        "manual_fill": fill["executed_at"].isoformat(),
                        "broker_statement": executed_at.isoformat(),
                        "delta_seconds": time_delta,
                    }
            status = (
                "unmatched"
                if fill is None
                else "mismatch"
                if differences
                else "exact_match"
            )
            reconciliation_id = uuid4()
            connection.execute(
                """
                insert into manual_broker_fill_reconciliation(
                    id, account_id, statement_line_id, fill_id,
                    reconciliation_status, differences, reconciled_by,
                    automatic_order
                ) values (%s, %s, %s, %s, %s, %s, %s, false)
                """,
                (
                    reconciliation_id,
                    ACCOUNT_ID,
                    statement_id,
                    fill["id"] if fill is not None else None,
                    status,
                    Jsonb(differences),
                    actor,
                ),
            )
            connection.commit()
        return {
            "reconciliation_id": reconciliation_id,
            "statement_line_id": statement_id,
            "fill_id": fill["id"] if fill is not None else None,
            "broker_reference": reference,
            "reconciliation_status": status,
            "differences": differences,
            "automatic_order": False,
            "result_boundary": (
                "仅核对人工录入成交与外部券商成交单；"
                "不连接券商、不查询资产，也不创建或提交订单。"
            ),
        }

    def broker_reconciliation_overview(self, limit: int = 100) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            counts = connection.execute(
                """
                select count(*) as statement_line_count,
                       count(*) filter (
                           where reconciliation_status='exact_match'
                       ) as exact_match_count,
                       count(*) filter (
                           where reconciliation_status='mismatch'
                       ) as mismatch_count,
                       count(*) filter (
                           where reconciliation_status='unmatched'
                       ) as unmatched_count
                from manual_broker_fill_reconciliation
                where account_id=%s
                """,
                (ACCOUNT_ID,),
            ).fetchone()
            rows = connection.execute(
                """
                select reconciliation.id, statement.broker_reference,
                       statement.ts_code, security.name, statement.side,
                       statement.trade_date, statement.executed_at,
                       statement.share_quantity, statement.execution_price,
                       reconciliation.fill_id,
                       reconciliation.reconciliation_status,
                       reconciliation.differences,
                       reconciliation.reconciled_at
                from manual_broker_fill_reconciliation reconciliation
                join manual_broker_statement_line statement
                  on statement.id=reconciliation.statement_line_id
                join security_master security on security.ts_code=statement.ts_code
                where reconciliation.account_id=%s
                order by reconciliation.reconciled_at desc
                limit %s
                """,
                (ACCOUNT_ID, limit),
            ).fetchall()
        values = dict(counts or {})
        return {
            "statement_line_count": int(values.get("statement_line_count") or 0),
            "exact_match_count": int(values.get("exact_match_count") or 0),
            "mismatch_count": int(values.get("mismatch_count") or 0),
            "unmatched_count": int(values.get("unmatched_count") or 0),
            "items": [_json_safe(dict(item)) for item in rows],
            "result_boundary": (
                "只有真实成交发生后才登记券商成交单；当前空状态不得用模拟成交填充。"
            ),
        }

    def reviews(self, limit: int = 100) -> list[dict[str, Any]]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            rows = connection.execute(
                """
                select r.*, e.ts_code, m.name, e.opened_trade_date,
                       e.closed_trade_date, e.realized_pnl_cny, e.realized_return
                from manual_post_exit_review r
                join manual_closed_episode e on e.id=r.episode_id
                join security_master m on m.ts_code=e.ts_code
                where e.account_id=%s
                order by r.started_at desc limit %s
                """,
                (ACCOUNT_ID, limit),
            ).fetchall()
            return [_json_safe(dict(item)) for item in rows]
