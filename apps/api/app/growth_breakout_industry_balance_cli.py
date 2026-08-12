from __future__ import annotations

import argparse
import json
from typing import Any

from .growth_breakout_industry_balance_service import (
    GrowthBreakoutIndustryBalanceService,
)


def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the pre-registered equal-industry-weight study."
    )
    parser.add_argument("--latest", action="store_true")
    args = parser.parse_args()
    service = GrowthBreakoutIndustryBalanceService()
    result = service.latest() if args.latest else service.run()
    print(json.dumps(result, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
