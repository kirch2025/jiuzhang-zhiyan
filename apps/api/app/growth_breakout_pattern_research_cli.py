from __future__ import annotations

import argparse
import json
from datetime import date
from typing import Any

from .growth_breakout_pattern_research_service import (
    GrowthBreakoutPatternResearchService,
)


def _date(value: str) -> date:
    return date.fromisoformat(value)


def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the isolated growth-breakout sparse-pattern event study."
    )
    parser.add_argument("--start-date", type=_date)
    parser.add_argument("--end-date", type=_date)
    parser.add_argument("--latest", action="store_true")
    args = parser.parse_args()

    service = GrowthBreakoutPatternResearchService()
    if args.latest:
        result = service.latest()
    elif args.start_date is not None and args.end_date is not None:
        result = service.run(args.start_date, args.end_date)
    else:
        parser.error("--start-date and --end-date are required unless --latest is used")
    print(json.dumps(result, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
