import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx

from .config_store import EncryptedBootstrapStore
from .data_repository import DataRepository
from .data_sources.base import DataSourceError
from .database import open_database
from .market_index_service import MarketIndexService
from .market_research_context import (
    enrich_factor_percentiles,
    index_correlations,
    verified_dividend_events,
)
from .migrations import apply_migrations
from .schemas import (
    SecurityAnalysisState,
    SecurityDeepAnalysisPayload,
    StrategyAnalysisPayload,
    StrategyEvidenceReference,
)
from .security_technical_service import build_security_technical_position
from .strategy_ai_service import (
    FORBIDDEN_RECOMMENDATION,
    StrategyAiError,
    StrategyAiService,
    _evidence_hash,
    _json_safe,
)

STANDARD_PROMPT_VERSION = "jz-security-analysis-v2.0.0"
DEEP_PROMPT_VERSION = "jz-security-deep-research-v2.0.0"

_INDEX_SERVICE = MarketIndexService()

SOURCE_NAMES = {
    "security_profile": "PostgreSQL · security_master / daily_basic_metric",
    "price_and_volume": "PostgreSQL · daily_bar（截至研究时点的结构化摘要）",
    "capital_and_orderbook": (
        "PostgreSQL · security_moneyflow_daily / security_margin_daily；盘口未归档"
    ),
    "peer_and_index": (
        "PostgreSQL · daily_bar / index_constituent_weight + TDX index daily"
    ),
    "factor_portrait": "PostgreSQL · daily_factor_snapshot / daily_factor_processed",
    "tradeability_snapshot": "PostgreSQL · daily_tradeability_snapshot",
    "technical_position": ("PostgreSQL · daily_factor_snapshot / daily_bar · BOLL(20,2)"),
    "events_and_data": (
        "PostgreSQL · dividend_event / disclosure_schedule / share_float / dragon_tiger"
    ),
}


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _pct_change(current: Decimal | None, previous: Decimal | None) -> str | None:
    if current is None or previous is None or previous == Decimal("0"):
        return None
    return str(((current / previous - Decimal("1")) * 100).quantize(Decimal("0.01")))


def _series_summary(bars: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(bars, key=lambda row: row["trade_date"])
    closes = [_decimal(row.get("close")) for row in ordered]
    valid_closes = [value for value in closes if value is not None]
    latest = valid_closes[-1] if valid_closes else None

    drawdown: Decimal | None = None
    peak: Decimal | None = None
    for close in valid_closes[-60:]:
        peak = close if peak is None or close > peak else peak
        if peak != 0:
            candidate = (close / peak - Decimal("1")) * 100
            drawdown = candidate if drawdown is None or candidate < drawdown else drawdown

    returns: list[Decimal] = []
    recent_closes = valid_closes[-21:]
    for previous, current in zip(recent_closes, recent_closes[1:], strict=False):
        if previous != 0:
            returns.append(current / previous - Decimal("1"))
    volatility = None
    if len(returns) >= 2:
        mean = sum(returns, Decimal("0")) / Decimal(len(returns))
        variance = sum(((item - mean) ** 2 for item in returns), Decimal("0")) / Decimal(
            len(returns) - 1
        )
        volatility = (variance.sqrt() * Decimal("252").sqrt() * 100).quantize(
            Decimal("0.01")
        )

    amounts = [_decimal(row.get("amount")) for row in ordered]
    valid_amounts = [value for value in amounts if value is not None]
    average_5 = (
        sum(valid_amounts[-5:], Decimal("0")) / Decimal(min(5, len(valid_amounts)))
        if valid_amounts
        else None
    )
    average_20 = (
        sum(valid_amounts[-20:], Decimal("0")) / Decimal(min(20, len(valid_amounts)))
        if valid_amounts
        else None
    )
    amount_ratio = None
    if average_5 is not None and average_20 is not None and average_20 != Decimal("0"):
        amount_ratio = str((average_5 / average_20).quantize(Decimal("0.0001")))
    return {
        "sample_count": len(ordered),
        "start_date": ordered[0]["trade_date"] if ordered else None,
        "end_date": ordered[-1]["trade_date"] if ordered else None,
        "latest_close": str(latest) if latest is not None else None,
        "return_20d_pct": _pct_change(
            latest, valid_closes[-20] if len(valid_closes) >= 20 else None
        ),
        "return_60d_pct": _pct_change(
            latest, valid_closes[-60] if len(valid_closes) >= 60 else None
        ),
        "max_drawdown_60d_pct": (
            str(drawdown.quantize(Decimal("0.01"))) if drawdown is not None else None
        ),
        "realized_volatility_20d_annualized_pct": (
            str(volatility) if volatility is not None else None
        ),
        "average_amount_5d_to_20d_ratio": amount_ratio,
        "recent_bars": _json_safe(ordered[-10:]),
    }


def _sum_field(rows: list[dict[str, Any]], field: str, count: int) -> str | None:
    values = [_decimal(row.get(field)) for row in rows[:count]]
    available = [value for value in values if value is not None]
    return str(sum(available, Decimal("0"))) if available else None


def _direction(value: Decimal | None, threshold: Decimal) -> str:
    if value is None:
        return "unknown"
    if value > threshold:
        return "positive"
    if value < -threshold:
        return "negative"
    return "neutral"


def _build_deep_adjudication(
    datasets: dict[str, Any],
    coverage: list[dict[str, Any]],
) -> dict[str, Any]:
    coverage_by_key = {item["key"]: item for item in coverage}
    price = datasets["price_and_volume"]
    capital = datasets["capital_and_orderbook"]
    peer = datasets["peer_and_index"]
    factors = datasets["factor_portrait"]
    technical = datasets["technical_position"]
    events = datasets["events_and_data"]
    tradeability = datasets["tradeability_snapshot"]

    return_20d = _decimal(price.get("return_20d_pct"))
    price_direction = _direction(return_20d, Decimal("2"))
    price_strength = (
        "strong"
        if return_20d is not None and abs(return_20d) >= Decimal("8")
        else "moderate"
        if return_20d is not None and abs(return_20d) >= Decimal("3")
        else "weak"
        if return_20d is not None
        else "unknown"
    )

    net_5d = _decimal(capital["moneyflow"].get("net_amount_5d"))
    net_20d = _decimal(capital["moneyflow"].get("net_amount_20d"))
    capital_direction = "unknown"
    capital_state = "资金证据不足"
    if net_5d is not None and net_20d is not None:
        if net_5d > 0 and net_20d > 0:
            capital_direction, capital_state = "positive", "5日与20日资金净流入同向"
        elif net_5d < 0 and net_20d < 0:
            capital_direction, capital_state = "negative", "5日与20日资金净流出同向"
        else:
            capital_direction, capital_state = "mixed", "5日与20日资金方向分化"

    linkage = peer.get("industry_linkage") or {}
    excess = _decimal(linkage.get("selected_excess_return"))
    peer_direction = _direction(excess, Decimal("0.5"))
    factor_percentiles = factors.get("percentiles") or []
    extreme_factor_count = sum(
        1
        for item in factor_percentiles
        if (_decimal(item.get("cross_section_percentile")) or Decimal("50"))
        >= Decimal("80")
        or (_decimal(item.get("cross_section_percentile")) or Decimal("50"))
        <= Decimal("20")
    )
    event_count = sum(
        len(events.get(key) or [])
        for key in (
            "dividends",
            "disclosures",
            "share_float",
            "dragon_tiger",
            "dragon_tiger_seats",
        )
    )

    raw_dimensions: list[dict[str, Any]] = [
        {
            "key": "price_and_volume",
            "label": "走势与成交",
            "direction": price_direction,
            "state": (
                "近20日上行"
                if price_direction == "positive"
                else "近20日下行"
                if price_direction == "negative"
                else "近20日震荡"
                if price_direction == "neutral"
                else "样本不足"
            ),
            "strength": price_strength,
            "signals": {
                "return_20d_pct": price.get("return_20d_pct"),
                "return_60d_pct": price.get("return_60d_pct"),
                "max_drawdown_60d_pct": price.get("max_drawdown_60d_pct"),
                "amount_ratio_5d_20d": price.get("average_amount_5d_to_20d_ratio"),
            },
        },
        {
            "key": "capital_and_orderbook",
            "label": "资金与盘口",
            "direction": capital_direction,
            "state": capital_state,
            "strength": (
                "moderate" if net_5d is not None and net_20d is not None else "unknown"
            ),
            "signals": {
                "moneyflow_net_5d": capital["moneyflow"].get("net_amount_5d"),
                "moneyflow_net_20d": capital["moneyflow"].get("net_amount_20d"),
                "margin_status": capital["margin"].get("status"),
                "order_book_status": capital["order_book"].get("status"),
            },
        },
        {
            "key": "peer_and_index",
            "label": "同业与指数",
            "direction": peer_direction,
            "state": (
                "跑赢同行"
                if peer_direction == "positive"
                else "跑输同行"
                if peer_direction == "negative"
                else "接近同行"
                if peer_direction == "neutral"
                else "同业证据不足"
            ),
            "strength": (
                "strong"
                if excess is not None and abs(excess) >= Decimal("2")
                else "moderate"
                if excess is not None and abs(excess) >= Decimal("0.5")
                else "weak"
                if excess is not None
                else "unknown"
            ),
            "signals": {
                "industry": linkage.get("industry"),
                "selected_excess_return": linkage.get("selected_excess_return"),
                "selected_rank": linkage.get("selected_rank"),
                "industry_count": linkage.get("security_count"),
                "index_correlation_count": len(peer.get("index_correlations") or []),
                "index_weight_count": len(peer.get("index_weights") or []),
            },
        },
        {
            "key": "factor_portrait",
            "label": "因子画像",
            "direction": "neutral",
            "state": f"{extreme_factor_count}个因子处于横截面极端分位",
            "strength": "moderate" if factor_percentiles else "unknown",
            "signals": {"percentiles": factor_percentiles},
        },
        {
            "key": "technical_position",
            "label": "技术位置",
            "direction": "neutral",
            "state": (
                f"{technical.get('position_state', '未知')} · "
                f"{technical.get('bandwidth_state', '未知')}"
            ),
            "strength": "moderate" if technical.get("status") == "ready" else "unknown",
            "signals": {
                "percent_b": technical.get("percent_b"),
                "bandwidth_percentile_252": technical.get("bandwidth_percentile_252"),
                "bandwidth_change_rate_5d": technical.get("bandwidth_change_rate_5d"),
            },
        },
        {
            "key": "events_and_data",
            "label": "事件与数据",
            "direction": "neutral",
            "state": f"{event_count}条已验收事件证据" if event_count else "无已验收事件记录",
            "strength": "weak" if event_count else "unknown",
            "signals": {
                "verified_event_count": event_count,
                "absence_is_not_no_event": True,
            },
        },
    ]

    directional = [
        item
        for item in raw_dimensions
        if item["direction"] in {"positive", "negative"}
    ]
    positive_count = sum(item["direction"] == "positive" for item in directional)
    negative_count = sum(item["direction"] == "negative" for item in directional)
    baseline = (
        "positive"
        if positive_count > negative_count
        else "negative"
        if negative_count > positive_count
        else "mixed"
    )
    support_count = max(positive_count, negative_count)
    conflicts: list[dict[str, Any]] = []
    if price_direction in {"positive", "negative"} and capital_direction in {
        "positive",
        "negative",
    } and price_direction != capital_direction:
        conflicts.append(
            {
                "text": "价格趋势与资金净流向方向相反",
                "evidence_keys": ["price_and_volume", "capital_and_orderbook"],
            }
        )
    if price_direction in {"positive", "negative"} and peer_direction in {
        "positive",
        "negative",
    } and price_direction != peer_direction:
        conflicts.append(
            {
                "text": "个股价格趋势与相对同行表现方向不一致",
                "evidence_keys": ["price_and_volume", "peer_and_index"],
            }
        )
    percent_b = _decimal(technical.get("percent_b"))
    bandwidth_percentile = _decimal(technical.get("bandwidth_percentile_252"))
    if price_direction == "positive" and (
        (percent_b is not None and percent_b >= Decimal("1"))
        or (bandwidth_percentile is not None and bandwidth_percentile >= Decimal("90"))
    ):
        conflicts.append(
            {
                "text": "价格上行与技术位置或带宽高分位并存，延续与波动风险需要同时验证",
                "evidence_keys": ["price_and_volume", "technical_position"],
            }
        )

    available_count = sum(item["status"] == "available" for item in coverage)
    mandatory_keys = {
        "price_and_volume",
        "peer_and_index",
        "factor_portrait",
        "technical_position",
    }
    mandatory_ready = all(
        coverage_by_key[key]["status"] != "unavailable" for key in mandatory_keys
    ) and tradeability.get("eligible_for_research") is True
    mode_status = "ready" if mandatory_ready and available_count >= 4 else "evidence_diagnostic"
    confidence = (
        "high"
        if mode_status == "ready" and available_count >= 5 and not conflicts
        else "medium"
        if mandatory_ready and available_count >= 4
        else "low"
    )
    for item in raw_dimensions:
        direction = item["direction"]
        item["role"] = (
            "support"
            if baseline in {"positive", "negative"} and direction == baseline
            else "conflict"
            if baseline in {"positive", "negative"}
            and direction in {"positive", "negative"}
            and direction != baseline
            else "neutral"
            if direction != "unknown"
            else "unknown"
        )
        item["availability"] = coverage_by_key[item["key"]]["status"]
        item["data_cutoff"] = coverage_by_key[item["key"]].get("data_cutoff")

    return {
        "mode_status": mode_status,
        "confidence_ceiling": confidence,
        "overall_direction": baseline,
        "consensus_label": (
            f"{support_count}/{len(directional)}个方向维度同向 · 六维完整{available_count}/6"
            if directional
            else f"方向证据不足 · 六维完整{available_count}/6"
        ),
        "dimensions": raw_dimensions,
        "objective_conflicts": conflicts,
        "gate": {
            "mandatory_ready": mandatory_ready,
            "tradeability_eligible": tradeability.get("eligible_for_research"),
            "available_dimension_count": available_count,
            "minimum_available_dimensions": 4,
        },
    }


class SecurityAiService(StrategyAiService):
    """Generate a controlled MiMo explanation for one security evidence snapshot."""

    def __init__(
        self,
        store: EncryptedBootstrapStore,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(store, transport)

    def collect_security_evidence(
        self,
        ts_code: str,
        analysis_mode: Literal["standard", "deep"] = "standard",
    ) -> dict[str, Any]:
        with open_database(self.store) as connection:
            apply_migrations(connection)
            repository = DataRepository(connection)
            profile = repository.security_research_profile(ts_code)
            if profile is None:
                raise StrategyAiError("证券主数据不存在")
            bars = repository.daily_series(
                ts_code,
                None,
                profile.get("trade_date"),
                90,
            )
            cutoff = profile.get("trade_date")
            linkage = repository.security_industry_linkage(ts_code)
            percentile_rows = repository.security_factor_percentiles(ts_code)
            market_evidence = (
                repository.security_market_evidence(ts_code, cutoff, 30)
                if cutoff is not None
                else {
                    "moneyflow": [],
                    "margin": [],
                    "index_weights": [],
                    "disclosures": [],
                    "share_float": [],
                    "dragon_tiger": [],
                    "dragon_tiger_seats": [],
                }
            )
            dividends = (
                repository.dividend_events(ts_code, cutoff, 12)
                if cutoff is not None
                else []
            )
            technical = (
                build_security_technical_position(
                    ts_code,
                    cutoff,
                    repository.security_bollinger_rows(ts_code, cutoff),
                )
                if cutoff is not None
                else None
            )

        try:
            correlations = index_correlations(bars, _INDEX_SERVICE.snapshot())
            correlation_status = "available"
            correlation_message = "个股与通达信指数按共同交易日日收益计算相关性。"
        except DataSourceError:
            correlations = []
            correlation_status = "unavailable"
            correlation_message = "通达信指数序列当前不可用，未使用替代或缓存数值。"

        safe_profile = _json_safe(profile)
        profile_fields = {
            key: value
            for key, value in safe_profile.items()
            if key
            not in {
                "momentum_20",
                "reversal_5",
                "volatility_20",
                "liquidity_20",
                "size_log_mv",
                "momentum_20_exposure",
                "reversal_5_exposure",
                "volatility_20_exposure",
                "liquidity_20_exposure",
                "size_log_mv_exposure",
                "factor_trade_date",
                "signal_available_date",
                "observed_tradeable",
                "factor_version",
                "preprocessing_version",
                "factor_quality_status",
                "tradeability_trade_date",
                "st_status_known",
                "is_st",
                "price_limit_known",
                "close_at_up_limit",
                "close_at_down_limit",
                "eligible_for_research",
                "restriction_reasons",
            }
        }
        factor_fields = {
            key: safe_profile.get(key)
            for key in (
                "factor_trade_date",
                "signal_available_date",
                "momentum_20",
                "reversal_5",
                "volatility_20",
                "liquidity_20",
                "size_log_mv",
                "momentum_20_exposure",
                "reversal_5_exposure",
                "volatility_20_exposure",
                "liquidity_20_exposure",
                "size_log_mv_exposure",
                "observed_tradeable",
                "factor_version",
                "preprocessing_version",
                "factor_quality_status",
            )
        }
        factor_fields["percentiles"] = enrich_factor_percentiles(percentile_rows)
        tradeability_fields = {
            key: safe_profile.get(key)
            for key in (
                "tradeability_trade_date",
                "st_status_known",
                "is_st",
                "price_limit_known",
                "close_at_up_limit",
                "close_at_down_limit",
                "eligible_for_research",
                "restriction_reasons",
            )
        }
        safe_moneyflow = _json_safe(market_evidence["moneyflow"])
        safe_margin = _json_safe(market_evidence["margin"])
        latest_moneyflow = safe_moneyflow[0] if safe_moneyflow else {}
        latest_margin = safe_margin[0] if safe_margin else {}
        capital_summary = {
            "moneyflow": {
                "status": "available" if safe_moneyflow else "unavailable",
                "latest": latest_moneyflow,
                "net_amount_5d": _sum_field(safe_moneyflow, "net_mf_amount", 5),
                "net_amount_20d": _sum_field(safe_moneyflow, "net_mf_amount", 20),
                "recent_records": safe_moneyflow[:10],
                "availability_scope": "post_close",
            },
            "margin": {
                "status": "available" if safe_margin else "unavailable",
                "latest": latest_margin,
                "financing_buy_5d": _sum_field(safe_margin, "financing_buy", 5),
                "financing_repay_5d": _sum_field(safe_margin, "financing_repay", 5),
                "recent_records": safe_margin[:10],
                "availability_scope": "next_morning",
            },
            "order_book": {
                "status": "unavailable",
                "reason": "通达信接收器尚未归档收盘买卖五档与委托量快照。",
            },
        }
        events = {
            "dividends": verified_dividend_events(dividends),
            "disclosures": _json_safe(market_evidence["disclosures"][:12]),
            "share_float": _json_safe(market_evidence["share_float"][:12]),
            "dragon_tiger": _json_safe(market_evidence["dragon_tiger"][:12]),
            "dragon_tiger_seats": _json_safe(market_evidence["dragon_tiger_seats"][:20]),
            "pledge_snapshots": _json_safe(market_evidence["pledge"][:8]),
            "repurchase": _json_safe(market_evidence["repurchase"][:12]),
            "holder_trades": _json_safe(market_evidence["holder_trades"][:12]),
            "known_at_boundary": "仅纳入研究截止日已知且通过质量门禁的记录。",
        }
        datasets = {
            "security_profile": profile_fields,
            "price_and_volume": _series_summary(bars),
            "capital_and_orderbook": capital_summary,
            "peer_and_index": {
                "industry_linkage": _json_safe(linkage),
                "index_correlations": _json_safe(correlations),
                "index_correlation_status": correlation_status,
                "index_correlation_message": correlation_message,
                "index_weights": _json_safe(market_evidence["index_weights"]),
                "concept_memberships": _json_safe(market_evidence["concepts"]),
                "index_contribution_status": "unavailable",
                "index_contribution_reason": "指数贡献度尚未通过联合口径验收。",
            },
            "factor_portrait": factor_fields,
            "tradeability_snapshot": tradeability_fields,
            "technical_position": (
                _json_safe(technical.model_dump(mode="json"))
                if technical is not None
                else {
                    "status": "unavailable",
                    "unavailable_reason": "证券尚无有效研究档案截止日",
                }
            ),
            "events_and_data": events,
        }
        cutoff = safe_profile.get("trade_date")
        event_count = sum(
            len(events[key])
            for key in (
                "dividends",
                "disclosures",
                "share_float",
                "dragon_tiger",
                "dragon_tiger_seats",
                "pledge_snapshots",
                "repurchase",
                "holder_trades",
            )
        )
        capital_sources = int(bool(safe_moneyflow)) + int(bool(safe_margin))
        peer_sources = int(bool(linkage)) + int(bool(correlations)) + int(
            bool(market_evidence["index_weights"])
        )
        coverage: list[dict[str, Any]] = [
            {
                "key": "price_and_volume",
                "label": "走势与成交",
                "status": "available" if len(bars) >= 60 else "partial",
                "data_cutoff": str(cutoff) if cutoff else None,
                "detail": f"{len(bars)}个交易日，模型读取统计摘要与最近10日记录",
            },
            {
                "key": "capital_and_orderbook",
                "label": "资金与盘口",
                "status": (
                    "available"
                    if capital_sources == 2
                    else "partial"
                    if capital_sources
                    else "unavailable"
                ),
                "data_cutoff": str(
                    (safe_margin or safe_moneyflow or [{}])[0].get("trade_date") or cutoff
                )
                if cutoff
                else None,
                "detail": f"资金分档{len(safe_moneyflow)}日、两融{len(safe_margin)}日；盘口未归档",
            },
            {
                "key": "peer_and_index",
                "label": "同业与指数",
                "status": (
                    "available"
                    if peer_sources >= 2
                    else "partial"
                    if peer_sources
                    else "unavailable"
                ),
                "data_cutoff": str(cutoff) if cutoff else None,
                "detail": (
                    f"同业{'已接入' if linkage else '缺失'}、"
                    f"指数相关{len(correlations)}项、"
                    f"权重{len(market_evidence['index_weights'])}项"
                ),
            },
            {
                "key": "factor_portrait",
                "label": "因子画像",
                "status": "available" if len(percentile_rows) >= 5 else "partial",
                "data_cutoff": str(safe_profile.get("factor_trade_date") or cutoff),
                "detail": f"{len(percentile_rows)}个因子具备横截面与历史分位",
            },
            {
                "key": "technical_position",
                "label": "技术位置",
                "status": (
                    "available"
                    if technical is not None and technical.status == "ready"
                    else "unavailable"
                ),
                "data_cutoff": str(cutoff) if cutoff else None,
                "detail": "BOLL(20,2)、%B、带宽及历史分位",
            },
            {
                "key": "events_and_data",
                "label": "事件与数据",
                "status": "available" if event_count else "partial",
                "data_cutoff": str(cutoff) if cutoff else None,
                "detail": f"已验收事件记录{event_count}条；无记录不等于无事件",
            },
        ]
        coverage_by_key = {item["key"]: item for item in coverage}
        references = [
            StrategyEvidenceReference(
                key=key,
                source=source,
                data_cutoff=coverage_by_key.get(key, {}).get("data_cutoff")
                or (str(cutoff) if cutoff else None),
            ).model_dump(mode="json")
            for key, source in SOURCE_NAMES.items()
        ]
        deep_adjudication = (
            _build_deep_adjudication(datasets, coverage)
            if analysis_mode == "deep"
            else None
        )
        safe_evidence = _json_safe({
            "ts_code": ts_code,
            "analysis_mode": analysis_mode,
            "data_cutoff": cutoff,
            "datasets": datasets,
            "references": references,
            "evidence_coverage": coverage,
            "deep_adjudication": deep_adjudication,
            "guardrails": [
                "不得生成买卖、加减仓、目标价或收益承诺",
                "不得把因子暴露解释为确定性预测",
                "当前行业字段不是历史时点行业分类",
                "事实、假设、风险和研究建议必须分开",
                "每项判断必须引用当前证据键",
                "不得输出或保存模型内部思维链，只输出可审计的研究摘要",
            ],
        })
        if not isinstance(safe_evidence, dict):
            raise StrategyAiError("个股研究证据快照序列化失败")
        return safe_evidence

    def latest_security(
        self,
        ts_code: str,
        analysis_mode: Literal["standard", "deep"] = "standard",
    ) -> SecurityAnalysisState | None:
        evidence = self.collect_security_evidence(ts_code, analysis_mode)
        current_hash = _evidence_hash(evidence)
        with open_database(self.store) as connection:
            apply_migrations(connection)
            row = connection.execute(
                """
                select *
                from security_ai_analysis
                where ts_code=%s and analysis_mode=%s and status='succeeded'
                  and (%s='standard' or prompt_version=%s)
                order by requested_at desc
                limit 1
                """,
                (ts_code, analysis_mode, analysis_mode, DEEP_PROMPT_VERSION),
            ).fetchone()
        if row is None:
            return None
        return self._security_state(
            row,
            stale=str(row["evidence_hash"]) != current_hash,
        )

    def generate_security(
        self,
        ts_code: str,
        *,
        analysis_mode: Literal["standard", "deep"],
        regenerate: bool,
    ) -> SecurityAnalysisState:
        evidence = self.collect_security_evidence(ts_code, analysis_mode)
        evidence_hash = _evidence_hash(evidence)
        config = self.store.raw_ai_model()
        if config is None:
            raise StrategyAiError("小米MiMo尚未配置")

        with open_database(self.store) as connection:
            apply_migrations(connection)
            if not regenerate:
                existing = connection.execute(
                    """
                    select *
                    from security_ai_analysis
                    where ts_code=%s and analysis_mode=%s and evidence_hash=%s
                      and status='succeeded'
                      and (%s='standard' or prompt_version=%s)
                    order by requested_at desc
                    limit 1
                    """,
                    (
                        ts_code,
                        analysis_mode,
                        evidence_hash,
                        analysis_mode,
                        DEEP_PROMPT_VERSION,
                    ),
                ).fetchone()
                if existing is not None:
                    return self._security_state(existing, stale=False)

            analysis_id = uuid4()
            connection.execute(
                """
                insert into security_ai_analysis(
                    id, ts_code, status, evidence_hash, evidence_snapshot,
                    provider, model_id, prompt_version, analysis_mode
                )
                values (%s, %s, 'running', %s, %s::jsonb, 'mimo', %s, %s, %s)
                """,
                (
                    analysis_id,
                    ts_code,
                    evidence_hash,
                    json.dumps(evidence, ensure_ascii=False),
                    config["model"],
                    (
                        DEEP_PROMPT_VERSION
                        if analysis_mode == "deep"
                        else STANDARD_PROMPT_VERSION
                    ),
                    analysis_mode,
                ),
            )
            connection.commit()

        try:
            analysis = self._call_security_mimo(config, evidence, analysis_mode)
        except Exception as exc:
            self._mark_security_failed(analysis_id, exc)
            if isinstance(exc, StrategyAiError):
                raise
            raise StrategyAiError("MiMo个股研究解读生成失败") from exc

        with open_database(self.store) as connection:
            row = connection.execute(
                """
                update security_ai_analysis
                set status='succeeded', analysis_result=%s::jsonb,
                    completed_at=clock_timestamp()
                where id=%s
                returning *
                """,
                (
                    json.dumps(analysis.model_dump(mode="json"), ensure_ascii=False),
                    analysis_id,
                ),
            ).fetchone()
            connection.commit()
        if row is None:
            raise StrategyAiError("个股AI解读审计记录保存失败")
        return self._security_state(row, stale=False)

    def _call_security_mimo(
        self,
        config: dict[str, Any],
        evidence: dict[str, Any],
        analysis_mode: Literal["standard", "deep"],
    ) -> SecurityDeepAnalysisPayload | StrategyAnalysisPayload:
        payload: dict[str, Any] = {
            "model": config["model"],
            "temperature": 0.2,
            "max_tokens": 2400 if analysis_mode == "deep" else 1600,
            "messages": [
                {"role": "system", "content": self._system_prompt(analysis_mode)},
                {
                    "role": "user",
                    "content": "请分析以下冻结证据快照，只输出JSON对象。\n"
                    + json.dumps(evidence, ensure_ascii=False),
                },
            ],
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "api-key": config["api_key"],
            "Content-Type": "application/json",
        }
        endpoint = f"{str(config['base_url']).rstrip('/')}/chat/completions"
        with httpx.Client(
            transport=self.transport,
            timeout=httpx.Timeout(80.0 if analysis_mode == "deep" else 50.0, connect=10.0),
        ) as client:
            response = client.post(endpoint, headers=headers, json=payload)
            if response.status_code == 400:
                payload.pop("response_format")
                response = client.post(endpoint, headers=headers, json=payload)
            response.raise_for_status()
            body = response.json()
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise StrategyAiError("MiMo响应缺少有效正文") from exc
        if not isinstance(content, str):
            raise StrategyAiError("MiMo响应正文格式无效")
        if analysis_mode == "deep":
            return self._parse_deep_analysis(content, evidence)
        analysis = self._parse_analysis(content, set(evidence["datasets"]))
        return self._bounded_analysis(analysis, analysis_mode)

    @staticmethod
    def _parse_deep_analysis(
        content: str,
        evidence: dict[str, Any],
    ) -> SecurityDeepAnalysisPayload:
        clean = content.strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```(?:json)?\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        try:
            analysis = SecurityDeepAnalysisPayload.model_validate_json(clean)
        except ValueError as exc:
            raise StrategyAiError("MiMo未返回符合深度综合研判契约的结构化结果") from exc

        allowed_keys = set(evidence["datasets"])
        adjudication = evidence.get("deep_adjudication") or {}
        adjudicated_dimensions = {
            item["key"]: item for item in adjudication.get("dimensions", [])
        }
        expected_keys = {
            "price_and_volume",
            "capital_and_orderbook",
            "peer_and_index",
            "factor_portrait",
            "technical_position",
            "events_and_data",
        }
        returned_keys = {item.key for item in analysis.dimensions}
        if returned_keys != expected_keys:
            raise StrategyAiError("MiMo深度综合研判未完整覆盖六维证据")

        for dimension in analysis.dimensions:
            source = adjudicated_dimensions.get(dimension.key, {})
            dimension.label = str(source.get("label") or dimension.label)[:40]
            dimension.state = str(source.get("state") or dimension.state)[:80]
            source_strength = source.get("strength")
            if source_strength in {"strong", "moderate", "weak", "unknown"}:
                dimension.strength = source_strength
            source_role = source.get("role")
            if source_role in {"support", "conflict", "neutral", "unknown"}:
                dimension.role = source_role
            availability = source.get("availability")
            dimension.freshness = (
                "unavailable"
                if availability == "unavailable"
                else "lagged"
                if dimension.key in {"capital_and_orderbook", "events_and_data"}
                else "current"
            )
            dimension.summary = dimension.summary[:180]
            dimension.evidence_keys = [dimension.key]

        insight_fields = ("logic_chain", "conflicts", "risks", "next_checks", "limitations")
        for field in insight_fields:
            verified = []
            for item in getattr(analysis, field):
                item.evidence_keys = list(
                    dict.fromkeys(key for key in item.evidence_keys if key in allowed_keys)
                )
                minimum_keys = 2 if field in {"logic_chain", "conflicts"} else 1
                if len(item.evidence_keys) < minimum_keys:
                    continue
                if FORBIDDEN_RECOMMENDATION.search(item.text):
                    continue
                item.text = item.text[:180]
                verified.append(item)
            setattr(analysis, field, verified)

        if len(analysis.logic_chain) < 2:
            raise StrategyAiError("MiMo深度综合研判缺少跨维度核心逻辑链")
        for scenario in analysis.scenarios:
            scenario.evidence_keys = list(
                dict.fromkeys(key for key in scenario.evidence_keys if key in allowed_keys)
            )
            if len(scenario.evidence_keys) < 2:
                raise StrategyAiError("MiMo情景推演缺少跨维度证据")
            scenario.trigger = scenario.trigger[:160]
            scenario.confirmation = scenario.confirmation[:160]
            scenario.invalidation = scenario.invalidation[:160]
            if any(
                FORBIDDEN_RECOMMENDATION.search(text)
                for text in (scenario.trigger, scenario.confirmation, scenario.invalidation)
            ):
                raise StrategyAiError("MiMo情景推演越过研究边界")

        confidence_ceiling = adjudication.get("confidence_ceiling", "low")
        confidence_rank = {"low": 0, "medium": 1, "high": 2}
        if confidence_rank[analysis.confidence] > confidence_rank.get(confidence_ceiling, 0):
            analysis.confidence = confidence_ceiling
        analysis.consensus_label = str(adjudication.get("consensus_label") or "方向证据不足")[:80]
        analysis.summary = analysis.summary[:160]
        analysis.overall_state = analysis.overall_state[:60]
        analysis.key_conflict = analysis.key_conflict[:180]
        analysis.invalidation_condition = analysis.invalidation_condition[:180]
        return SecurityAiService._bound_deep_analysis(analysis)

    @staticmethod
    def _bound_deep_analysis(
        analysis: SecurityDeepAnalysisPayload,
    ) -> SecurityDeepAnalysisPayload:
        texts = [
            analysis.summary,
            analysis.overall_state,
            analysis.consensus_label,
            analysis.key_conflict,
            analysis.invalidation_condition,
            *(item.summary for item in analysis.dimensions),
            *(item.text for item in analysis.logic_chain),
            *(item.text for item in analysis.conflicts),
            *(scenario.trigger for scenario in analysis.scenarios),
            *(scenario.confirmation for scenario in analysis.scenarios),
            *(scenario.invalidation for scenario in analysis.scenarios),
            *(item.text for item in analysis.risks),
            *(item.text for item in analysis.next_checks),
            *(item.text for item in analysis.limitations),
        ]
        if sum(len(text) for text in texts) <= 1600:
            return analysis
        overflow = sum(len(text) for text in texts) - 1600
        shrinkable = [item for item in texts if len(item) > 60]
        while overflow > 0 and shrinkable:
            longest = max(shrinkable, key=len)
            longest_index = texts.index(longest)
            texts[longest_index] = longest[:-1]
            overflow -= 1
            shrinkable = [item for item in texts if len(item) > 60]

        cursor = 0
        analysis.summary, cursor = texts[cursor], cursor + 1
        analysis.overall_state, cursor = texts[cursor], cursor + 1
        analysis.consensus_label, cursor = texts[cursor], cursor + 1
        analysis.key_conflict, cursor = texts[cursor], cursor + 1
        analysis.invalidation_condition, cursor = texts[cursor], cursor + 1
        for dimension in analysis.dimensions:
            dimension.summary, cursor = texts[cursor], cursor + 1
        for field in ("logic_chain", "conflicts"):
            for item in getattr(analysis, field):
                item.text, cursor = texts[cursor], cursor + 1
        for scenario in analysis.scenarios:
            scenario.trigger, cursor = texts[cursor], cursor + 1
        for scenario in analysis.scenarios:
            scenario.confirmation, cursor = texts[cursor], cursor + 1
        for scenario in analysis.scenarios:
            scenario.invalidation, cursor = texts[cursor], cursor + 1
        for field in ("risks", "next_checks", "limitations"):
            for item in getattr(analysis, field):
                item.text, cursor = texts[cursor], cursor + 1
        return analysis

    @staticmethod
    def _bounded_analysis(
        analysis: StrategyAnalysisPayload,
        analysis_mode: Literal["standard", "deep"],
    ) -> StrategyAnalysisPayload:
        fields = ("facts", "anomalies", "hypotheses", "risks", "recommendations", "limitations")
        counts = (5, 4, 3, 5, 5, 4) if analysis_mode == "deep" else (4, 3, 3, 4, 4, 3)
        analysis.summary = analysis.summary[:180 if analysis_mode == "deep" else 260]
        for field, count in zip(fields, counts, strict=True):
            items = []
            for item in getattr(analysis, field)[:count]:
                if FORBIDDEN_RECOMMENDATION.search(item.text):
                    continue
                item.text = item.text[:180 if analysis_mode == "deep" else 130]
                items.append(item)
            setattr(analysis, field, items)

        hard_limit = 1800 if analysis_mode == "deep" else 1000
        texts = [analysis.summary] + [
            item.text
            for field in fields
            for item in getattr(analysis, field)
        ]
        while sum(len(text) for text in texts) > hard_limit:
            longest_index = max(range(len(texts)), key=lambda index: len(texts[index]))
            if len(texts[longest_index]) <= 60:
                break
            texts[longest_index] = texts[longest_index][:-1]
        analysis.summary = texts[0]
        cursor = 1
        for field in fields:
            for item in getattr(analysis, field):
                item.text = texts[cursor]
                cursor += 1
        return analysis

    @staticmethod
    def _system_prompt(
        analysis_mode: Literal["standard", "deep"] = "standard",
    ) -> str:
        common = (
            "你是九章智研的受控个股量化研究解释器。"
            "你只能依据输入的PostgreSQL与通达信冻结证据，"
            "不得补充新闻、财务事实、行情或其他未提供的数据。"
            "因子暴露只是历史横截面研究变量，不代表确定性预测。"
            "布林带和%B只描述历史价格位置与波动状态，不代表估值、反转或突破方向。"
            "每个条目必须在evidence_keys中引用输入datasets的键。"
            "不得给出买卖、加减仓、目标价、收益承诺或交易指令。"
            "不得输出内部思维链，只输出可审计的研究摘要。"
        )
        if analysis_mode == "deep":
            return common + (
                "这是深度综合研判模式，不得按六个栏目逐项复述原始事实。"
                "必须优先读取deep_adjudication，解释跨维度的印证、矛盾、条件与失效边界。"
                "logic_chain和conflicts中的每条内容必须引用至少两个不同证据键。"
                "输出严格JSON，字段为mode、summary、overall_state、confidence、"
                "consensus_label、key_conflict、invalidation_condition、dimensions、"
                "logic_chain、conflicts、scenarios、risks、next_checks、limitations。"
                "mode固定为deep；dimensions必须恰好覆盖六个证据维度，每项包含key、label、"
                "state、strength、role、freshness、summary、evidence_keys。"
                "scenarios必须恰好包含偏强情景、中性情景、偏弱情景，每项包含name、trigger、"
                "confirmation、invalidation、evidence_keys，且至少引用两个证据键。"
                "因子与技术位置只能作为条件性证据，不能单独形成方向预测。"
                "若mode_status为evidence_diagnostic，必须将confidence设为low并明确证据不足。"
                "全文控制在900至1400个汉字附近，避免重复数字和泛泛表述。"
            )
        return common + (
            "这是标准解读模式。事实、异常、研究假设、风险和后续研究建议必须分开。"
            "输出严格为JSON，字段为summary、facts、anomalies、hypotheses、risks、"
            "recommendations、limitations。除summary外每个字段是对象数组，对象只含"
            "text和evidence_keys。summary不超过220个汉字，全文控制在500至800个汉字附近。"
        )

    def _security_state(
        self,
        row: dict[str, Any],
        *,
        stale: bool,
    ) -> SecurityAnalysisState:
        evidence = _json_safe(row["evidence_snapshot"])
        raw_analysis = _json_safe(row["analysis_result"])
        analysis = (
            SecurityDeepAnalysisPayload.model_validate(raw_analysis)
            if isinstance(raw_analysis, dict) and raw_analysis.get("mode") == "deep"
            else StrategyAnalysisPayload.model_validate(raw_analysis)
        )
        return SecurityAnalysisState(
            id=row["id"],
            ts_code=row["ts_code"],
            status="succeeded",
            evidence_hash=str(row["evidence_hash"]),
            provider="mimo",
            analysis_mode=row.get("analysis_mode") or evidence.get("analysis_mode", "standard"),
            model_id=row["model_id"],
            prompt_version=row["prompt_version"],
            data_cutoff=evidence.get("data_cutoff"),
            generated_at=row["completed_at"] or row["requested_at"],
            stale=stale,
            analysis=analysis,
            references=[
                StrategyEvidenceReference.model_validate(item)
                for item in evidence.get("references", [])
            ],
            evidence_coverage=evidence.get("evidence_coverage", []),
        )

    def _mark_security_failed(self, analysis_id: UUID, exc: Exception) -> None:
        try:
            with open_database(self.store) as connection:
                connection.execute(
                    """
                    update security_ai_analysis
                    set status='failed', error_message=%s,
                        completed_at=clock_timestamp()
                    where id=%s
                    """,
                    (str(exc)[:2000], analysis_id),
                )
                connection.commit()
        except Exception:
            return
