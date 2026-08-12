from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

_HISTOGRAM_EDGES = (
    Decimal("-0.20"),
    Decimal("-0.15"),
    Decimal("-0.10"),
    Decimal("-0.05"),
    Decimal("0"),
    Decimal("0.05"),
    Decimal("0.10"),
    Decimal("0.15"),
    Decimal("0.20"),
)


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def _mean(values: Iterable[Any]) -> Decimal | None:
    available = [value for raw in values if (value := _decimal(raw)) is not None]
    if not available:
        return None
    return sum(available, Decimal(0)) / Decimal(len(available))


def _average_ranks(values: list[Decimal]) -> list[Decimal]:
    ranked = sorted(enumerate(values), key=lambda pair: pair[1])
    result = [Decimal(0)] * len(values)
    cursor = 0
    while cursor < len(ranked):
        end = cursor + 1
        while end < len(ranked) and ranked[end][1] == ranked[cursor][1]:
            end += 1
        average_rank = (Decimal(cursor + 1) + Decimal(end)) / Decimal(2)
        for index, _ in ranked[cursor:end]:
            result[index] = average_rank
        cursor = end
    return result


def _correlation(left: list[Decimal], right: list[Decimal]) -> Decimal | None:
    if len(left) < 2 or len(left) != len(right):
        return None
    left_mean = _mean(left)
    right_mean = _mean(right)
    if left_mean is None or right_mean is None:
        return None
    covariance = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right, strict=True)
    )
    left_variance = sum((value - left_mean) ** 2 for value in left)
    right_variance = sum((value - right_mean) ** 2 for value in right)
    if left_variance == 0 or right_variance == 0:
        return None
    return covariance / (left_variance * right_variance).sqrt()


def _period_item(period: str, rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    valid_rank_ic = [value for row in rows if (value := _decimal(row.get("rank_ic"))) is not None]
    return {
        "period": period,
        "period_start": min(row["trade_date"] for row in rows),
        "period_end": max(row["trade_date"] for row in rows),
        "observation_count": len(rows),
        "mean_ic": _mean(row.get("ic") for row in rows),
        "mean_rank_ic": _mean(row.get("rank_ic") for row in rows),
        "positive_rank_ic_ratio": (
            Decimal(sum(value > 0 for value in valid_rank_ic)) / Decimal(len(valid_rank_ic))
            if valid_rank_ic
            else None
        ),
        "mean_long_short_return": _mean(row.get("long_short_return") for row in rows),
    }


def _periods(
    rows: Sequence[Mapping[str, Any]],
    *,
    quarterly: bool,
) -> list[dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        trade_date = row["trade_date"]
        period = (
            f"{trade_date.year}-Q{((trade_date.month - 1) // 3) + 1}"
            if quarterly
            else str(trade_date.year)
        )
        grouped[period].append(row)
    return [_period_item(period, grouped[period]) for period in sorted(grouped)]


def _histogram(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    values = [value for row in rows if (value := _decimal(row.get("rank_ic"))) is not None]
    labels = [
        "< -0.20",
        "-0.20~-0.15",
        "-0.15~-0.10",
        "-0.10~-0.05",
        "-0.05~0",
        "0~0.05",
        "0.05~0.10",
        "0.10~0.15",
        "0.15~0.20",
        "≥ 0.20",
    ]
    counts = [0] * len(labels)
    for value in values:
        bucket = 0
        while bucket < len(_HISTOGRAM_EDGES) and value >= _HISTOGRAM_EDGES[bucket]:
            bucket += 1
        counts[bucket] += 1

    total = Decimal(len(values))
    items: list[dict[str, Any]] = []
    for index, label in enumerate(labels):
        items.append(
            {
                "label": label,
                "lower_bound": None if index == 0 else _HISTOGRAM_EDGES[index - 1],
                "upper_bound": (None if index == len(labels) - 1 else _HISTOGRAM_EDGES[index]),
                "observation_count": counts[index],
                "share": Decimal(counts[index]) / total if total else Decimal(0),
            }
        )
    return items


def build_factor_diagnostics(
    *,
    factor_code: str,
    factor_name: str,
    prior_direction: str,
    horizon_days: int,
    as_of: date,
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    ordered_rows = sorted(rows, key=lambda row: row["trade_date"])
    quintile_values = [
        _mean(row.get(f"q{quantile}_return") for row in ordered_rows) for quantile in range(1, 6)
    ]
    available_quintiles = [
        (Decimal(index), value)
        for index, value in enumerate(quintile_values, start=1)
        if value is not None
    ]
    monotonicity_correlation = _correlation(
        [item[0] for item in available_quintiles],
        _average_ranks([item[1] for item in available_quintiles]),
    )
    if monotonicity_correlation is None:
        monotonicity_state = "unavailable"
    elif monotonicity_correlation >= Decimal("0.8"):
        monotonicity_state = "increasing"
    elif monotonicity_correlation <= Decimal("-0.8"):
        monotonicity_state = "decreasing"
    else:
        monotonicity_state = "mixed"

    return {
        "factor_code": factor_code,
        "factor_name": factor_name,
        "prior_direction": prior_direction,
        "horizon_days": horizon_days,
        "as_of": as_of,
        "calculation_version": "factor-diagnostics-v1.0",
        "diagnostic_mode": "daily_factor",
        "observation_unit": "trading_day",
        "supported_horizons": [5, 10, 20],
        "candidate_evidence": None,
        "factor_trade_date_start": (ordered_rows[0]["trade_date"] if ordered_rows else None),
        "factor_trade_date_end": (ordered_rows[-1]["trade_date"] if ordered_rows else None),
        "evaluation_available_date_end": (
            max(row["evaluation_available_date"] for row in ordered_rows) if ordered_rows else None
        ),
        "observation_count": len(ordered_rows),
        "quintiles": [
            {"quantile": index, "mean_forward_return": value}
            for index, value in enumerate(quintile_values, start=1)
        ],
        "monotonicity_correlation": monotonicity_correlation,
        "monotonicity_state": monotonicity_state,
        "yearly": _periods(ordered_rows, quarterly=False),
        "quarterly": _periods(ordered_rows, quarterly=True),
        "ic_distribution": _histogram(ordered_rows),
        "evidence_boundary": (
            "仅使用结果可用日不晚于as_of的历史未来收益标签；分组收益存在重叠持有期，"
            "不得直接复合为组合净值，也不代表未来表现。"
        ),
    }


def build_candidate_factor_diagnostics(
    *,
    factor_code: str,
    factor_name: str,
    prior_direction: str,
    as_of: date,
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    observation_periods = int(
        evidence.get("available_periods")
        or evidence.get("observation_periods")
        or 0
    )
    evidence_status = str(evidence.get("evidence_status") or "not_ready")
    reasons = [str(reason) for reason in (evidence.get("reasons") or [])]
    return {
        "factor_code": factor_code,
        "factor_name": factor_name,
        "prior_direction": prior_direction,
        "horizon_days": 20,
        "as_of": as_of,
        "calculation_version": "pit-candidate-diagnostics-v1.0",
        "diagnostic_mode": "pit_candidate",
        "observation_unit": "month_end",
        "supported_horizons": [20],
        "factor_trade_date_start": evidence.get("factor_trade_date_start"),
        "factor_trade_date_end": evidence.get("factor_trade_date_end"),
        "evaluation_available_date_end": evidence.get(
            "evaluation_available_date_end"
        ),
        "observation_count": observation_periods,
        "quintiles": [],
        "monotonicity_correlation": None,
        "monotonicity_state": "unavailable",
        "yearly": [],
        "quarterly": [],
        "ic_distribution": [],
        "candidate_evidence": {
            "research_frequency": "monthly",
            "lifecycle_status": str(
                evidence.get("lifecycle_status") or "standardized_candidate"
            ),
            "candidate_version": str(evidence.get("candidate_version") or ""),
            "preprocessing_version": str(
                evidence.get("preprocessing_contract") or ""
            ),
            "backtest_version": (
                str(evidence["backtest_version"])
                if evidence.get("backtest_version") is not None
                else None
            ),
            "standardized_snapshot_count": int(
                evidence.get("standardized_snapshot_count") or 0
            ),
            "observation_periods": observation_periods,
            "gross_compound_return": _decimal(
                evidence.get("gross_compound_return")
            ),
            "net_compound_return": _decimal(evidence.get("net_compound_return")),
            "maximum_drawdown": _decimal(evidence.get("maximum_drawdown")),
            "average_turnover": _decimal(evidence.get("average_turnover")),
            "total_transaction_cost_cny": _decimal(
                evidence.get("total_transaction_cost_cny")
            ),
            "positive_net_period_ratio": _decimal(
                evidence.get("positive_net_period_ratio")
            ),
            "point_in_time_violation_count": int(
                evidence.get("point_in_time_violation_count") or 0
            ),
            "lineage_gap_count": int(evidence.get("lineage_gap_count") or 0),
            "evidence_status": evidence_status,
            "reasons": reasons,
            "production_weight": _decimal(evidence.get("production_weight"))
            or Decimal(0),
            "production_ranking_enabled": bool(
                evidence.get("production_ranking_enabled")
            ),
            "automatic_execution_allowed": bool(
                evidence.get("automatic_execution_allowed")
            ),
        },
        "evidence_boundary": (
            "PIT候选仅展示月末横截面Top50独立成本回测证据；当前尚未生成"
            "通用日频RankIC、五分组单调性或IC分布，不得以空图替代，也不改变"
            "LightGBM、智能选股排名或自动交易边界。"
        ),
    }
