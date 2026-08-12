from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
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


class ManualTradingError(RuntimeError):
    """Raised when a manual-account invariant or trade gate is violated."""


def _canonical(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(value: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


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

    def overview(self) -> dict[str, Any]:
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
                           (clock_timestamp() at time zone 'Asia/Shanghai')::date
                       )) as next_open_trade_date
                """,
                (START_TRADE_DATE,),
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
            action_items = self._research_actions(connection, positions)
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
                "initial_position_budget_cny": _money(INITIAL_CAPITAL * TOTAL_POSITION_LIMIT),
                "single_position_budget_cny": _money(INITIAL_CAPITAL * SINGLE_POSITION_LIMIT),
                **dict(counts),
                "result_boundary": "仅记录人工在外部券商完成的成交；系统不会创建、路由或提交订单。",
            }
            return cast(dict[str, Any], _json_safe(result))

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
    ) -> list[dict[str, Any]]:
        held_codes = [str(item["ts_code"]) for item in positions]
        candidates = connection.execute(
            """
            with latest_screener as (
                select id, factor_trade_date, signal_available_date
                from screener_evaluation_run
                where status='succeeded'
                order by factor_trade_date desc, completed_at desc
                limit 1
            ), ranked_score as (
                select score.ts_code, score.trade_date,
                       score.signal_available_date, score.model_score,
                       percent_rank() over (
                           order by score.model_score
                       ) * 100.0 as rating_score
                from daily_linear_factor_score score
                join latest_screener latest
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
            from latest_screener latest
            join screener_evaluation_result result on result.run_id=latest.id
            join security_master security on security.ts_code=result.ts_code
            join ranked_score score on score.ts_code=result.ts_code
            where score.rating_score >= 80
              and not (result.ts_code = any(%s::text[]))
            order by result.rank
            limit 5
            """,
            (held_codes,),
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
    ) -> dict[str, Any]:
        now = datetime.now(SHANGHAI_TZ)
        hard_blocks: list[str] = []
        warnings: list[str] = []
        decision_time = now.time().replace(tzinfo=None)
        if not (
            time(9, 40) <= decision_time <= time(10, 30)
            or time(13, 30) <= decision_time <= time(14, 30)
        ):
            warnings.append("当前不在建议观察窗口09:40-10:30或13:30-14:30")
        with open_database(self.store) as connection:
            apply_migrations(connection)
            account = connection.execute(
                "select * from manual_trading_account where id=%s for update",
                (ACCOUNT_ID,),
            ).fetchone()
            if account is None:
                raise ManualTradingError("人工实操账户尚未初始化")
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
            )
            if research_signal_snapshot:
                warnings.append(
                    "该证券来自行业龙头Top6观察池；研究血缘已冻结，仍需人工决定是否成交"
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
            if side == "BUY":
                if shares % BOARD_LOT != 0:
                    hard_blocks.append("买入数量必须为100股整数倍")
                current_security_cost = Decimal(
                    open_by_code.get(ts_code, {}).get("remaining_cost") or 0
                )
                total_cost = sum(
                    (Decimal(item["remaining_cost"] or 0) for item in open_rows),
                    Decimal("0"),
                )
                if current_security_cost + gross > INITIAL_CAPITAL * SINGLE_POSITION_LIMIT:
                    warnings.append("预计单券金额超过1万元建议阈值")
                if total_cost + gross > INITIAL_CAPITAL * TOTAL_POSITION_LIMIT:
                    warnings.append("预计总持仓成本超过4万元建议阈值")
                if ts_code not in open_by_code and len(open_rows) >= MAXIMUM_HOLDING_COUNT:
                    warnings.append("持仓证券数量将超过3只建议阈值")
                if gross > Decimal(account["cash_balance_cny"]):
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
                warnings.append("通达信优先的盘中快照不新鲜或不可用")
            if str(quote_snapshot.get("trade_date") or "") != str(trade_date_value):
                warnings.append("盘中行情日期与交易日不一致")
            if quote_snapshot.get("up_limit") is None or quote_snapshot.get("down_limit") is None:
                warnings.append("盘中涨跌停价格边界不完整")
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
                "advisory_single_position_cny": str(INITIAL_CAPITAL * SINGLE_POSITION_LIMIT),
                "advisory_total_position_cny": str(INITIAL_CAPITAL * TOTAL_POSITION_LIMIT),
                "advisory_holding_count": MAXIMUM_HOLDING_COUNT,
                "risk_controls_mode": "advisory",
                "board_lot_size": BOARD_LOT,
                "manual_limit_only": True,
                "automatic_order_allowed": False,
            }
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
            account_rules["market_regime_snapshot"] = market_regime
            connection.execute(
                """
                insert into manual_pretrade_check(
                    id, account_id, ts_code, side, trade_date,
                    requested_share_quantity, reference_price, allowed, reasons,
                    warnings, hard_block_reasons, acknowledgement_required,
                    account_rule_snapshot, tradeability_snapshot, quote_snapshot,
                    quant_rating_snapshot, research_template_code,
                    research_observation_run_id, research_signal_snapshot,
                    expires_at, created_by
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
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
                    Jsonb(_json_safe(research_signal_snapshot)),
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
                "research_template_code": research_template_code,
                "research_observation_run_id": research_observation_run_id,
                "research_signal_snapshot": research_signal_snapshot,
                "result_boundary": "门禁结果只用于人工决策，不会创建、路由或提交订单。",
            }

    @staticmethod
    def _research_signal_snapshot(
        *,
        connection: Any,
        ts_code: str,
        trade_date_value: date,
        research_template_code: str | None,
        research_observation_run_id: UUID | None,
    ) -> dict[str, Any]:
        if research_template_code is None and research_observation_run_id is None:
            return {}
        if research_template_code != "industry_leader":
            raise ManualTradingError("当前仅支持行业龙头观察池的人工绩效血缘")
        if research_observation_run_id is None:
            raise ManualTradingError("行业龙头人工核验缺少观察批次")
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
              and run.readiness_status='research_only'
              and run.signal_available_date<=%s
              and result.ts_code=%s
              and result.selected_for_observation=true
            """,
            (research_observation_run_id, trade_date_value, ts_code),
        ).fetchone()
        if row is None:
            raise ManualTradingError("证券不属于该时点可用的行业龙头Top6观察池")
        selected_per_industry = int((row.get("summary") or {}).get("selected_per_industry") or 0)
        if selected_per_industry != 6 or int(row["industry_rank"]) > 6:
            raise ManualTradingError("观察批次不是已确认的行业Top6口径")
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
        broker_reference: str | None,
        gate_exception_reason: str | None,
    ) -> dict[str, Any]:
        if executed_at.tzinfo is None:
            executed_at = executed_at.replace(tzinfo=SHANGHAI_TZ)
        local_executed = executed_at.astimezone(SHANGHAI_TZ)
        local_time = local_executed.time().replace(tzinfo=None)
        if not (
            time(9, 25) <= local_time <= time(11, 30) or time(13, 0) <= local_time <= time(15, 0)
        ):
            raise ManualTradingError("成交时间不在沪深市场可成交时段内")
        if execution_price <= 0:
            raise ManualTradingError("成交价格必须大于0")
        if not fee_quote_confirmed:
            raise ManualTradingError("请先确认系统自动计算的交易费用")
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
            gate_exception = bool(expired or warnings)
            if gate_exception and not (gate_exception_reason or "").strip():
                raise ManualTradingError("门禁存在预警或已过期，请填写人工确认原因")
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
                    research_signal_snapshot, created_by
                ) values (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, clock_timestamp(), %s, %s, %s, %s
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
                    broker_reference or None,
                    gate_exception,
                    (gate_exception_reason or "").strip() or None,
                    "system_standard_estimate_confirmed",
                    Jsonb(fee_quote["policy_snapshot"]),
                    fee_quote["quote_fingerprint"],
                    actor,
                    check.get("research_template_code"),
                    check.get("research_observation_run_id"),
                    Jsonb(_json_safe(check.get("research_signal_snapshot") or {})),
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
        external_reference: str | None,
        note: str | None,
    ) -> dict[str, Any]:
        if flow_type not in {"DEPOSIT", "WITHDRAWAL"}:
            raise ManualTradingError("资金流水类型无效")
        if amount_cny <= 0:
            raise ManualTradingError("充值或取现金额必须大于0")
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
                    (external_reference or "").strip() or None,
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
