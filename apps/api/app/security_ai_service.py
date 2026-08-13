import json
import re
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx

from .config_store import EncryptedBootstrapStore
from .data_repository import DataRepository
from .data_sources.base import DataSourceError
from .database import open_database
from .market_index_service import MarketIndexService
from .market_regime_service import MarketRegimeError, build_market_regime
from .market_research_context import (
    build_quant_research_rating,
    enrich_factor_percentiles,
    index_correlations,
    verified_dividend_events,
)
from .migrations import apply_migrations
from .schemas import (
    SecurityAnalysisState,
    SecurityDeepAnalysisPayload,
    SecurityQuantitativeRating,
    StrategyAnalysisPayload,
    StrategyEvidenceReference,
)
from .security_chip_service import fetch_security_chip_state
from .security_technical_service import build_security_technical_position
from .strategy_ai_service import (
    FORBIDDEN_RECOMMENDATION,
    StrategyAiError,
    StrategyAiService,
    _evidence_hash,
    _json_safe,
)
from .trading_activity_service import load_trading_activity_contexts

STANDARD_PROMPT_VERSION = "jz-security-analysis-v2.1.0"
DEEP_PROMPT_VERSION = "jz-security-comprehensive-research-v3.0.0"
DEEP_MAX_OUTPUT_TOKENS = 7200
DEEP_REQUEST_TIMEOUT_SECONDS = 180.0
DEEP_NARRATIVE_CHAR_LIMIT = 3600
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

_RESEARCH_SENTENCE = re.compile(r"[^。！？!?；;\n]+(?:[。！？!?；;]+|$)")


def _strip_forbidden_research_sentences(text: str) -> str:
    """Remove only actionable sentences while preserving the remaining MiMo research."""
    clean = str(text or "").strip()
    if not clean or not FORBIDDEN_RECOMMENDATION.search(clean):
        return clean
    retained = [
        match.group(0).strip()
        for match in _RESEARCH_SENTENCE.finditer(clean)
        if not FORBIDDEN_RECOMMENDATION.search(match.group(0))
    ]
    return "".join(retained).strip()

_INDEX_SERVICE = MarketIndexService()

SOURCE_NAMES = {
    "security_profile": "PostgreSQL · security_master / daily_basic_metric",
    "price_and_volume": "PostgreSQL · daily_bar（截至研究时点的结构化摘要）",
    "capital_and_orderbook": (
        "PostgreSQL · security_moneyflow_daily / security_margin_daily；盘口未归档"
    ),
    "peer_and_index": ("PostgreSQL · daily_bar / index_constituent_weight + TDX index daily"),
    "factor_portrait": "PostgreSQL · daily_factor_snapshot / daily_factor_processed",
    "tradeability_snapshot": "PostgreSQL · daily_tradeability_snapshot",
    "technical_position": (
        "PostgreSQL复权日线技术指标、daily_basic换手与量比 + "
        "Tushare盘后筹码模型（可用时）"
    ),
    "events_and_data": (
        "PostgreSQL · dividend_event / disclosure_schedule / share_float / dragon_tiger"
    ),
    "market_regime": "PostgreSQL · 权威市场截面 / market-temperature-v1.0",
    "quant_research_rating": "PostgreSQL · 冻结20日量化评级模型与历史验证证据",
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
        volatility = (variance.sqrt() * Decimal("252").sqrt() * 100).quantize(Decimal("0.01"))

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


def _build_comprehensive_rating(
    rating: dict[str, Any],
    coverage: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    tradeability: dict[str, Any],
) -> dict[str, Any]:
    star_by_rating = {
        "strong_sell": 1,
        "sell": 2,
        "neutral": 3,
        "buy": 4,
        "strong_buy": 5,
    }
    label_by_star = {
        1: "极度看空 / 风险极高",
        2: "偏空 / 观望为主",
        3: "中性 / 震荡整理",
        4: "偏多 / 人工关注",
        5: "趋势高度一致 / 重点复核",
    }
    completeness_units = sum(
        Decimal("1")
        if item.get("status") == "available"
        else Decimal("0.5")
        if item.get("status") == "partial"
        else Decimal("0")
        for item in coverage
    )
    completeness = int(
        (
            completeness_units / Decimal(len(coverage)) * Decimal("100")
            if coverage
            else Decimal("0")
        ).quantize(Decimal("1"))
    )
    raw_rating = str(rating.get("rating") or "")
    stars = star_by_rating.get(raw_rating)
    cap_reasons: list[str] = []
    if stars is not None and completeness < 70 and stars > 3:
        stars = 3
        cap_reasons.append("结构化证据完整度低于70%，评级上限锁定为3星")
    if stars is not None and conflicts and stars > 4:
        stars = 4
        cap_reasons.append("关键量价或技术证据存在冲突，评级上限锁定为4星")

    confidence = str(rating.get("confidence") or "unavailable")
    if confidence not in {"high", "medium", "low", "unavailable"}:
        confidence = "unavailable"
    if stars is not None and completeness < 70:
        confidence = "low"
    elif stars is not None and conflicts and confidence == "high":
        confidence = "medium"

    eligible = tradeability.get("eligible_for_research")
    tradeability_status = (
        "research_only" if eligible is True else "blocked" if eligible is False else "unknown"
    )
    if tradeability_status == "blocked":
        cap_reasons.append("可交易性门禁阻断：星级仅保留为研究证据，不得据此执行")

    return {
        "status": "rated" if stars is not None else "insufficient",
        "stars": stars,
        "label": label_by_star[stars] if stars is not None else "证据不足，暂不评级",
        "base_label": str(rating.get("display_label") or "暂不评级"),
        "confidence": confidence if stars is not None else "unavailable",
        "data_completeness_pct": completeness,
        "tradeability_status": tradeability_status,
        "effective_date": rating.get("signal_available_date") or rating.get("factor_date"),
        "cap_reasons": cap_reasons,
        "methodology": (
            "以冻结20日量化研究评级为基准；数据完整度低于70%时最高3星，"
            "关键证据冲突时不得评为5星。MiMo只能解释，不能修改星级。"
        ),
        "boundary": (
            "星级是研究评级，不是收益承诺、自动交易信号或仓位建议；"
            "盘中行情只用于人工核验，收盘权威数据完成治理后才形成确认口径。"
        ),
    }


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
    market_regime = datasets.get("market_regime") or {}
    quant_rating = datasets.get("quant_research_rating") or {}
    resonance = technical.get("resonance") or {}
    resonance_direction = str(resonance.get("direction") or "")
    technical_direction = {
        "bullish": "positive",
        "bearish": "negative",
        "mixed": "mixed",
        "neutral": "neutral",
    }.get(resonance_direction, "unknown")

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
        if (_decimal(item.get("cross_section_percentile")) or Decimal("50")) >= Decimal("80")
        or (_decimal(item.get("cross_section_percentile")) or Decimal("50")) <= Decimal("20")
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
            "strength": ("moderate" if net_5d is not None and net_20d is not None else "unknown"),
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
            "direction": technical_direction,
            "state": (
                f"{resonance.get('label', '共振证据不足')} · "
                f"{technical.get('position_state', '未知')} · "
                f"{technical.get('bandwidth_state', '未知')}"
            ),
            "strength": "moderate" if technical.get("status") == "ready" else "unknown",
            "signals": {
                "percent_b": technical.get("percent_b"),
                "bandwidth_percentile_252": technical.get("bandwidth_percentile_252"),
                "bandwidth_change_rate_5d": technical.get("bandwidth_change_rate_5d"),
                "resonance": resonance,
                "chip_distribution": technical.get("chip_distribution"),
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

    directional = [item for item in raw_dimensions if item["direction"] in {"positive", "negative"}]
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
    if (
        price_direction in {"positive", "negative"}
        and capital_direction
        in {
            "positive",
            "negative",
        }
        and price_direction != capital_direction
    ):
        conflicts.append(
            {
                "text": "价格趋势与资金净流向方向相反",
                "evidence_keys": ["price_and_volume", "capital_and_orderbook"],
            }
        )
    if (
        price_direction in {"positive", "negative"}
        and peer_direction
        in {
            "positive",
            "negative",
        }
        and price_direction != peer_direction
    ):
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

    available_count = sum(
        coverage_by_key[item["key"]]["status"] == "available" for item in raw_dimensions
    )
    mandatory_keys = {
        "price_and_volume",
        "peer_and_index",
        "factor_portrait",
        "technical_position",
    }
    mandatory_ready = (
        all(coverage_by_key[key]["status"] != "unavailable" for key in mandatory_keys)
        and tradeability.get("eligible_for_research") is True
    )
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

    quantitative_rating = _build_comprehensive_rating(
        quant_rating,
        coverage,
        conflicts,
        tradeability,
    )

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
        "market_context": {
            "status": market_regime.get("calculation_status", "unavailable"),
            "trade_date": market_regime.get("trade_date"),
            "temperature_score": market_regime.get("temperature_score"),
            "temperature_label": market_regime.get("temperature_label"),
            "advancers": market_regime.get("advancers"),
            "decliners": market_regime.get("decliners"),
            "flat": market_regime.get("flat"),
            "median_pct_change": market_regime.get("median_pct_change"),
            "total_amount": market_regime.get("total_amount"),
            "policy_evidence_status": "unavailable",
            "policy_evidence_boundary": "当前证据快照未接入可追溯政策正文，不得推断政策导向。",
        },
        "quantitative_rating": quantitative_rating,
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
            rating_evidence = repository.security_quant_rating_evidence(
                ts_code,
                profile.get("factor_trade_date"),
            )
            market_regime_rows = repository.market_regime_rows(cutoff) if cutoff else []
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
                repository.dividend_events(ts_code, cutoff, 12) if cutoff is not None else []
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

        chip_distribution = (
            fetch_security_chip_state(self.store, ts_code, cutoff) if cutoff is not None else None
        )

        trading_activity_payload: dict[str, Any] = {
            "status": "unavailable",
            "unavailable_reason": "研究截止日尚无可计算的权威量比与换手率证据。",
        }
        latest_bar = max(bars, key=lambda row: row["trade_date"]) if bars else None
        if cutoff is not None and latest_bar is not None:
            activity_by_code = load_trading_activity_contexts(
                self.store,
                [
                    {
                        "ts_code": ts_code,
                        "trade_date": cutoff,
                        "volume": latest_bar.get("volume"),
                        "pct_change": latest_bar.get("pct_change"),
                    }
                ],
                session="closed",
                checked_at=datetime.combine(cutoff, time(15), tzinfo=SHANGHAI_TZ),
            )
            trading_activity_payload = _json_safe(
                activity_by_code.get(ts_code)
                or {
                    "status": "unavailable",
                    "unavailable_reason": "研究截止日尚无可计算的权威量比与换手率证据。",
                }
            )

        try:
            correlations = index_correlations(bars, _INDEX_SERVICE.snapshot())
            correlation_status = "available"
            correlation_message = "个股与通达信指数按共同交易日日收益计算相关性。"
        except DataSourceError:
            correlations = []
            correlation_status = "unavailable"
            correlation_message = "通达信指数序列当前不可用，未使用替代或缓存数值。"

        try:
            market_regime_payload = _json_safe(
                build_market_regime(market_regime_rows).model_dump(mode="json")
            )
        except MarketRegimeError:
            market_regime_payload = {
                "calculation_status": "unavailable",
                "trade_date": str(cutoff) if cutoff else None,
                "unavailable_reason": "研究截止日尚无通过质量门禁的市场截面。",
            }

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
        factor_percentiles = enrich_factor_percentiles(percentile_rows)
        factor_fields["percentiles"] = factor_percentiles
        quant_research_rating = build_quant_research_rating(
            profile,
            factor_percentiles,
            rating_evidence,
        )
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
        technical_payload = (
            _json_safe(technical.model_dump(mode="json")) if technical is not None else None
        )
        if technical_payload is not None:
            technical_payload["indicator_series"] = technical_payload.get("indicator_series", [])[
                -10:
            ]
        chip_payload = (
            _json_safe(chip_distribution.model_dump(mode="json"))
            if chip_distribution is not None
            else {"status": "unavailable"}
        )
        if chip_payload.get("status") == "ready":
            distribution = chip_payload.get("distribution") or []
            chip_payload["distribution_peaks"] = sorted(
                distribution,
                key=lambda item: Decimal(str(item.get("percent") or "0")),
                reverse=True,
            )[:10]
            chip_payload.pop("distribution", None)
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
                {
                    **technical_payload,
                    "chip_distribution": chip_payload,
                    "trading_activity": trading_activity_payload,
                }
                if technical_payload is not None
                else {
                    "status": "unavailable",
                    "unavailable_reason": "证券尚无有效研究档案截止日",
                    "chip_distribution": {"status": "unavailable"},
                    "trading_activity": trading_activity_payload,
                }
            ),
            "events_and_data": events,
            "market_regime": market_regime_payload,
            "quant_research_rating": _json_safe(quant_research_rating),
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
        peer_sources = (
            int(bool(linkage))
            + int(bool(correlations))
            + int(bool(market_evidence["index_weights"]))
        )
        chip_ready = bool(chip_distribution is not None and chip_distribution.status == "ready")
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
                "detail": (
                    "MA、BOLL、MACD、KDJ、RSI、五维共振；"
                    f"筹码模型{'可用' if chip_ready else '不可用'}"
                ),
            },
            {
                "key": "events_and_data",
                "label": "事件与数据",
                "status": "available" if event_count else "partial",
                "data_cutoff": str(cutoff) if cutoff else None,
                "detail": f"已验收事件记录{event_count}条；无记录不等于无事件",
            },
            {
                "key": "market_regime",
                "label": "市场大势",
                "status": (
                    "available"
                    if market_regime_payload.get("calculation_status") == "ready"
                    else "partial"
                    if market_regime_payload.get("calculation_status") == "partial"
                    else "unavailable"
                ),
                "data_cutoff": str(market_regime_payload.get("trade_date") or cutoff)
                if cutoff
                else None,
                "detail": (
                    f"市场温度{market_regime_payload.get('temperature_score') or '—'}，"
                    f"上涨{market_regime_payload.get('advancers') or '—'} / "
                    f"下跌{market_regime_payload.get('decliners') or '—'}；政策正文未接入"
                ),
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
            _build_deep_adjudication(datasets, coverage) if analysis_mode == "deep" else None
        )
        safe_evidence = _json_safe(
            {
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
            }
        )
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
                    (DEEP_PROMPT_VERSION if analysis_mode == "deep" else STANDARD_PROMPT_VERSION),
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
            # Deep research carries six dimensions, three scenarios, three report
            # sections and the server-locked rating envelope. Reserve enough room
            # for one complete JSON object even when the narrative reaches 3600 chars.
            "max_tokens": DEEP_MAX_OUTPUT_TOKENS if analysis_mode == "deep" else 1600,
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
        attempt_count = 2 if analysis_mode == "deep" else 1
        last_contract_error: StrategyAiError | None = None
        for attempt in range(attempt_count):
            attempt_payload = dict(payload)
            attempt_payload["messages"] = [dict(item) for item in payload["messages"]]
            if attempt:
                attempt_payload["temperature"] = 0.1
                attempt_payload["messages"].append(
                    {
                        "role": "user",
                        "content": (
                            "上一版未通过结构化契约验收。请重新生成单个完整JSON对象，"
                            "不要使用Markdown代码块，不得省略必填字段；严格保留六维、"
                            "三情景和三段report_sections，全文不得超过3600个汉字。"
                        ),
                    }
                )
            try:
                with httpx.Client(
                    transport=self.transport,
                    timeout=httpx.Timeout(
                        DEEP_REQUEST_TIMEOUT_SECONDS if analysis_mode == "deep" else 50.0,
                        connect=10.0,
                    ),
                ) as client:
                    response = client.post(endpoint, headers=headers, json=attempt_payload)
                    if response.status_code == 400:
                        attempt_payload.pop("response_format", None)
                        response = client.post(endpoint, headers=headers, json=attempt_payload)
                    response.raise_for_status()
                    body = response.json()
            except httpx.TimeoutException as exc:
                timeout_seconds = (
                    int(DEEP_REQUEST_TIMEOUT_SECONDS) if analysis_mode == "deep" else 50
                )
                raise StrategyAiError(
                    f"MiMo综合研判超过{timeout_seconds}秒未返回，未保存不完整文档"
                ) from exc
            except httpx.RequestError as exc:
                raise StrategyAiError(f"MiMo接口网络调用失败：{exc}") from exc
            except ValueError as exc:
                last_contract_error = StrategyAiError("MiMo响应不是有效JSON")
                if attempt + 1 < attempt_count:
                    continue
                raise last_contract_error from exc

            try:
                content = body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                last_contract_error = StrategyAiError("MiMo响应缺少有效正文")
                if attempt + 1 < attempt_count:
                    continue
                raise last_contract_error from exc
            if not isinstance(content, str):
                last_contract_error = StrategyAiError("MiMo响应正文格式无效")
                if attempt + 1 < attempt_count:
                    continue
                raise last_contract_error
            finish_reason = body.get("choices", [{}])[0].get("finish_reason")
            if analysis_mode == "deep" and finish_reason == "length":
                last_contract_error = StrategyAiError(
                    "MiMo综合研判响应被长度上限截断，未保存残缺文档"
                )
                if attempt + 1 < attempt_count:
                    continue
                raise last_contract_error
            if analysis_mode == "deep":
                try:
                    return self._parse_deep_analysis(content, evidence)
                except StrategyAiError as exc:
                    last_contract_error = exc
                    if attempt + 1 < attempt_count:
                        continue
                    raise
            analysis = self._parse_analysis(content, set(evidence["datasets"]))
            return self._bounded_analysis(analysis, analysis_mode)

        raise last_contract_error or StrategyAiError("MiMo综合研判未形成有效结果")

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
            raw_payload = json.loads(clean)
            if not isinstance(raw_payload, dict):
                raise ValueError("deep analysis must be a JSON object")
            raw_payload = SecurityAiService._normalize_deep_payload(raw_payload, evidence)
            analysis = SecurityDeepAnalysisPayload.model_validate(raw_payload)
        except (json.JSONDecodeError, ValueError) as exc:
            raise StrategyAiError("MiMo未返回符合深度综合研判契约的结构化结果") from exc

        allowed_keys = set(evidence["datasets"])
        adjudication = evidence.get("deep_adjudication") or {}
        adjudicated_dimensions = {item["key"]: item for item in adjudication.get("dimensions", [])}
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

        expected_section_keys = {"core_evidence", "market_context", "deep_reasoning"}
        returned_section_keys = {item.key for item in analysis.report_sections}
        if returned_section_keys != expected_section_keys:
            raise StrategyAiError("MiMo综合研判未完整覆盖三段解释与五星评级前置结构")
        for section in analysis.report_sections:
            section.evidence_keys = list(
                dict.fromkeys(key for key in section.evidence_keys if key in allowed_keys)
            )
            if not section.evidence_keys:
                raise StrategyAiError("MiMo综合研判段落缺少可审计证据")
            if section.key == "market_context" and "market_regime" not in section.evidence_keys:
                raise StrategyAiError("MiMo市场大势研判未引用权威市场状态")
            section.summary = (
                _strip_forbidden_research_sentences(section.summary)
                or (
                    "该段返回内容触及研究边界，越界语句已删除；"
                    "请以关联结构化证据与服务端量化评级为准。"
                )
            )[:520]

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
            dimension.summary = (
                _strip_forbidden_research_sentences(dimension.summary)
                or "该维度返回内容触及研究边界，越界语句已删除。"
            )[:180]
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
            scenario.trigger = (
                _strip_forbidden_research_sentences(scenario.trigger)
                or "该情景触发条件未形成可审计表述，需人工复核关联证据。"
            )[:160]
            scenario.confirmation = (
                _strip_forbidden_research_sentences(scenario.confirmation)
                or "该情景确认条件未形成可审计表述，需人工复核关联证据。"
            )[:160]
            scenario.invalidation = (
                _strip_forbidden_research_sentences(scenario.invalidation)
                or "该情景失效条件未形成可审计表述，需人工复核关联证据。"
            )[:160]

        confidence_ceiling = adjudication.get("confidence_ceiling", "low")
        confidence_rank = {"low": 0, "medium": 1, "high": 2}
        if confidence_rank[analysis.confidence] > confidence_rank.get(confidence_ceiling, 0):
            analysis.confidence = confidence_ceiling
        analysis.consensus_label = (
            _strip_forbidden_research_sentences(
                str(adjudication.get("consensus_label") or "方向证据不足")
            )
            or "方向证据不足"
        )[:80]
        analysis.summary = (
            _strip_forbidden_research_sentences(analysis.summary)
            or "模型返回部分内容触及研究边界，越界语句已删除；请以结构化证据与服务端评级为准。"
        )[:160]
        analysis.overall_state = (
            _strip_forbidden_research_sentences(analysis.overall_state)
            or "研究边界内状态待复核"
        )[:60]
        analysis.key_conflict = (
            _strip_forbidden_research_sentences(analysis.key_conflict)
            or "关键冲突需结合关联证据人工复核。"
        )[:180]
        analysis.invalidation_condition = (
            _strip_forbidden_research_sentences(analysis.invalidation_condition)
            or "失效条件需结合关联证据人工复核。"
        )[:180]
        analysis.quantitative_rating = SecurityQuantitativeRating.model_validate(
            adjudication.get("quantitative_rating")
            or {
                "status": "insufficient",
                "stars": None,
                "label": "证据不足，暂不评级",
                "base_label": "暂不评级",
                "confidence": "unavailable",
                "data_completeness_pct": 0,
                "tradeability_status": "unknown",
                "cap_reasons": ["冻结量化评级证据未形成"],
                "methodology": "五星评级只能由服务端冻结量化证据产生。",
                "boundary": "MiMo不能生成或修改评级。",
            }
        )
        return SecurityAiService._bound_deep_analysis(analysis)

    @staticmethod
    def _normalize_deep_payload(
        raw_payload: dict[str, Any],
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        """Repair harmless MiMo JSON shape drift without inventing research facts."""
        normalized = dict(raw_payload)
        allowed_keys = set(evidence.get("datasets") or {})
        adjudication = evidence.get("deep_adjudication") or {}
        adjudicated_dimensions = {
            str(item.get("key")): item
            for item in adjudication.get("dimensions", [])
            if isinstance(item, dict) and item.get("key")
        }

        for field, limit in (
            ("summary", 300),
            ("overall_state", 80),
            ("consensus_label", 80),
            ("key_conflict", 240),
            ("invalidation_condition", 240),
        ):
            value = normalized.get(field)
            if isinstance(value, str):
                normalized[field] = value[:limit]

        raw_dimensions = normalized.get("dimensions")
        if isinstance(raw_dimensions, list):
            repaired_dimensions: list[dict[str, Any]] = []
            for item in raw_dimensions:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("key") or "")
                source = adjudicated_dimensions.get(key, {})
                availability = source.get("availability")
                freshness = (
                    "unavailable"
                    if availability == "unavailable"
                    else "lagged"
                    if key in {"capital_and_orderbook", "events_and_data"}
                    else "current"
                )
                summary = str(item.get("summary") or "").strip()
                repaired_dimensions.append(
                    {
                        **item,
                        "label": str(source.get("label") or item.get("label") or key)[:40],
                        "state": str(source.get("state") or item.get("state") or "证据不足")[:80],
                        "strength": source.get("strength") or item.get("strength") or "unknown",
                        "role": source.get("role") or item.get("role") or "unknown",
                        "freshness": freshness,
                        "summary": summary[:240],
                        "evidence_keys": [key] if key in allowed_keys else [],
                    }
                )
            normalized["dimensions"] = repaired_dimensions

        def evidence_keys_from(text: str, supplied: Any) -> list[str]:
            keys: list[str] = []
            if isinstance(supplied, list):
                keys.extend(str(key) for key in supplied if str(key) in allowed_keys)
            keys.extend(key for key in sorted(allowed_keys) if key in text)
            return list(dict.fromkeys(keys))[:12]

        for field in ("logic_chain", "conflicts", "risks", "next_checks", "limitations"):
            raw_items = normalized.get(field)
            if not isinstance(raw_items, list):
                continue
            repaired_items: list[dict[str, Any]] = []
            for item in raw_items:
                if isinstance(item, str):
                    text = item.strip()
                    supplied_keys: Any = None
                elif isinstance(item, dict):
                    text = str(item.get("text") or "").strip()
                    supplied_keys = item.get("evidence_keys")
                else:
                    continue
                keys = evidence_keys_from(text, supplied_keys)
                if text and keys:
                    repaired_items.append({"text": text[:1000], "evidence_keys": keys})
            normalized[field] = repaired_items

        raw_scenarios = normalized.get("scenarios")
        if isinstance(raw_scenarios, list):
            for item in raw_scenarios:
                if not isinstance(item, dict):
                    continue
                scenario_text = " ".join(
                    str(item.get(field) or "")
                    for field in ("trigger", "confirmation", "invalidation")
                )
                item["evidence_keys"] = evidence_keys_from(
                    scenario_text,
                    item.get("evidence_keys"),
                )[:6]

        section_specs = {
            "core_evidence": (
                "基础数据与图形归纳",
                ["price_and_volume", "technical_position"],
            ),
            "market_context": (
                "当下市场大势结合",
                ["market_regime", "peer_and_index"],
            ),
            "deep_reasoning": (
                "深度研判与逻辑推演",
                ["price_and_volume", "capital_and_orderbook"],
            ),
        }
        raw_sections = normalized.get("report_sections")
        sections_by_key: dict[str, Any] = {}
        if isinstance(raw_sections, dict):
            sections_by_key = raw_sections
        elif isinstance(raw_sections, list):
            sections_by_key = {
                str(item.get("key")): item
                for item in raw_sections
                if isinstance(item, dict) and item.get("key")
            }
        normalized_dimensions = {
            str(item.get("key")): item
            for item in normalized.get("dimensions", [])
            if isinstance(item, dict) and item.get("key")
        }
        normalized_logic = [
            str(item.get("text") or "")
            for item in normalized.get("logic_chain", [])
            if isinstance(item, dict) and item.get("text")
        ]
        market_context = adjudication.get("market_context") or {}

        def joined_summary(parts: list[Any], limit: int = 600) -> str:
            text = "；".join(
                str(part).strip().rstrip("。；")
                for part in parts
                if part is not None and str(part).strip()
            )
            return f"{text}。"[:limit] if text else ""

        core_fallback = joined_summary(
            [
                normalized_dimensions.get("price_and_volume", {}).get("summary"),
                normalized_dimensions.get("technical_position", {}).get("summary"),
            ]
        )
        market_facts: list[str] = []
        if market_context.get("status") != "unavailable":
            if market_context.get("trade_date"):
                market_facts.append(f"市场状态日{market_context['trade_date']}")
            if market_context.get("temperature_score") is not None:
                market_facts.append(
                    "市场温度"
                    f"{market_context['temperature_score']}"
                    f"（{market_context.get('temperature_label') or '未标注'}）"
                )
            if market_context.get("advancers") is not None:
                market_facts.append(
                    f"{market_context['advancers']}涨、"
                    f"{market_context.get('decliners')}跌、"
                    f"{market_context.get('flat')}平"
                )
            if market_context.get("median_pct_change") is not None:
                market_facts.append(
                    f"全市场涨跌幅中位数{market_context['median_pct_change']}%"
                )
        else:
            market_facts.append("权威市场状态证据不可用")
        market_fallback = joined_summary(
            [
                *market_facts,
                normalized_dimensions.get("peer_and_index", {}).get("summary"),
                market_context.get("policy_evidence_boundary"),
            ]
        )
        reasoning_fallback = joined_summary(
            [
                normalized.get("key_conflict"),
                *normalized_logic[:2],
                normalized.get("invalidation_condition"),
            ]
        )
        fallback_by_key = {
            "core_evidence": core_fallback,
            "market_context": market_fallback,
            "deep_reasoning": reasoning_fallback,
        }
        repaired_sections: list[dict[str, Any]] = []
        for key, (title, evidence_keys) in section_specs.items():
            item = sections_by_key.get(key)
            if isinstance(item, str):
                summary = item.strip()
            elif isinstance(item, dict):
                summary = str(item.get("summary") or "").strip()
            else:
                summary = ""
            if not summary:
                summary = fallback_by_key[key]
            if summary:
                repaired_sections.append(
                    {
                        "key": key,
                        "title": title,
                        "summary": summary[:600],
                        "evidence_keys": [
                            evidence_key
                            for evidence_key in evidence_keys
                            if evidence_key in allowed_keys
                        ],
                    }
                )
        normalized["report_sections"] = repaired_sections
        normalized["quantitative_rating"] = adjudication.get("quantitative_rating")
        return normalized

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
            *(item.summary for item in analysis.report_sections),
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
        if sum(len(text) for text in texts) <= DEEP_NARRATIVE_CHAR_LIMIT:
            return analysis
        overflow = sum(len(text) for text in texts) - DEEP_NARRATIVE_CHAR_LIMIT
        protected_count = 5 + len(analysis.report_sections)

        def condensed(text: str, target: int) -> str:
            if len(text) <= target:
                return text
            sentence_ends = [
                index + 1
                for index, character in enumerate(text[:target])
                if character in "。！？"
            ]
            complete = [end for end in sentence_ends if end >= min(24, target)]
            if complete:
                return text[: complete[-1]]
            return text[: max(1, target - 1)].rstrip("，、；：: ") + "…"

        while overflow > 0:
            candidates = [
                index
                for index in range(protected_count, len(texts))
                if len(texts[index]) > 32
            ]
            if not candidates:
                candidates = [index for index, text in enumerate(texts) if len(text) > 32]
            if not candidates:
                break
            longest_index = max(candidates, key=lambda index: len(texts[index]))
            current = texts[longest_index]
            target = max(32, len(current) - min(overflow, max(8, len(current) - 32)))
            next_text = condensed(current, target)
            reduced = len(current) - len(next_text)
            if reduced <= 0:
                break
            texts[longest_index] = next_text
            overflow -= reduced

        cursor = 0
        analysis.summary, cursor = texts[cursor], cursor + 1
        analysis.overall_state, cursor = texts[cursor], cursor + 1
        analysis.consensus_label, cursor = texts[cursor], cursor + 1
        analysis.key_conflict, cursor = texts[cursor], cursor + 1
        analysis.invalidation_condition, cursor = texts[cursor], cursor + 1
        for section in analysis.report_sections:
            section.summary, cursor = texts[cursor], cursor + 1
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
        analysis.summary = analysis.summary[: 180 if analysis_mode == "deep" else 260]
        for field, count in zip(fields, counts, strict=True):
            items = []
            for item in getattr(analysis, field)[:count]:
                if FORBIDDEN_RECOMMENDATION.search(item.text):
                    continue
                item.text = item.text[: 180 if analysis_mode == "deep" else 130]
                items.append(item)
            setattr(analysis, field, items)

        hard_limit = 1800 if analysis_mode == "deep" else 1000
        texts = [analysis.summary] + [
            item.text for field in fields for item in getattr(analysis, field)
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
            "你只能依据输入中来自PostgreSQL、通达信或Tushare且标明来源、"
            "截止日和可用状态的结构化冻结证据，"
            "不得补充新闻、财务事实、行情或其他未提供的数据。"
            "因子暴露只是历史横截面研究变量，不代表确定性预测。"
            "MA、BOLL、MACD、KDJ和RSI只能解释为趋势、动量、位置与波动证据，"
            "不得把单一交叉、高低位或共振直接扩写为买卖结论。"
            "筹码分布是Tushare三角分布模型估算，不是账户级真实持仓。"
            "任何关键判断必须复述对应实际数值和数据截止日；字段为空时必须明确无法判断。"
            "每个条目必须在evidence_keys中引用输入datasets的键。"
            "不得给出买卖、加减仓、目标价、收益承诺或交易指令。"
            "不得输出内部思维链，只输出可审计的研究摘要。"
        )
        if analysis_mode == "deep":
            return common + (
                "这是唯一的个股综合研判模式，不得按六个栏目逐项复述原始事实。"
                "必须优先读取deep_adjudication，解释跨维度的印证、矛盾、条件与失效边界。"
                "report_sections必须恰好包含core_evidence、market_context、deep_reasoning三段。"
                "core_evidence只归纳最关键量价、MA/BOLL、MACD、KDJ、RSI和可用筹码证据；"
                "market_context必须引用market_regime，说明市场情绪、涨跌家数和行业相对表现。"
                "若policy_evidence_status为unavailable，必须明确未接入可追溯政策正文，不得推断政策导向。"
                "deep_reasoning要用通俗语言说明资金心理、核心矛盾和偏强/中性/偏弱演变条件。"
                "五星quantitative_rating由服务端规则锁定，模型不得输出、推测、修改或覆盖星级。"
                "前三段正文、逻辑链和情景中禁止出现买入、卖出、加仓、减仓、目标价、下单等词，"
                "即使是否定说明也不得出现；只能使用偏强、偏弱、中性、风险和人工复核等研究语言。"
                "logic_chain和conflicts中的每条内容必须引用至少两个不同证据键。"
                "输出严格JSON，字段为mode、summary、overall_state、confidence、"
                "consensus_label、key_conflict、invalidation_condition、dimensions、"
                "logic_chain、conflicts、scenarios、risks、next_checks、limitations、report_sections。"
                "mode固定为deep；dimensions必须恰好覆盖六个证据维度，每项包含key、label、"
                "state、strength、role、freshness、summary、evidence_keys。"
                "freshness只能使用current、lagged、unavailable；"
                "logic_chain、conflicts、risks、next_checks、limitations必须是对象数组，"
                "每项只含text和evidence_keys，不得输出为字符串数组；"
                "report_sections必须是对象数组，不得输出为键值映射。"
                "scenarios必须恰好包含偏强情景、中性情景、偏弱情景，每项包含name、trigger、"
                "confirmation、invalidation、evidence_keys，且至少引用两个证据键。"
                "因子与技术位置只能作为条件性证据，不能单独形成方向预测。"
                "若mode_status为evidence_diagnostic，必须将confidence设为low并明确证据不足。"
                "全文控制在1800至3600个汉字附近，最多3600字，避免重复数字和泛泛表述。"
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
