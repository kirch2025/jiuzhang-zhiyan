from datetime import date
from typing import Any


def evaluate_order(
    snapshot: dict[str, Any],
    *,
    side: str,
    trade_date: date,
    acquired_trade_date: date | None,
) -> tuple[bool, list[str]]:
    normalized_side = side.upper()
    reasons: list[str] = []
    if normalized_side == "BUY":
        if not bool(snapshot["can_buy_at_open"]):
            reasons.extend(str(item) for item in snapshot["restriction_reasons"])
            if not reasons:
                reasons.append("buy_not_allowed_at_open")
    elif normalized_side == "SELL":
        if not bool(snapshot["can_sell_at_open"]):
            reasons.extend(str(item) for item in snapshot["restriction_reasons"])
            if not reasons:
                reasons.append("sell_not_allowed_at_open")
        if acquired_trade_date is None:
            reasons.append("position_acquired_date_required")
        elif acquired_trade_date >= trade_date:
            reasons.append("t_plus_one_sell_blocked")
    else:
        reasons.append("unsupported_order_side")
    return not reasons, list(dict.fromkeys(reasons))
