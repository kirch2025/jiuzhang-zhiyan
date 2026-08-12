from __future__ import annotations

import argparse
import json
from typing import Any
from uuid import UUID

from .fundamental_factor_candidate_service import (
    FundamentalFactorCandidateService,
)


def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Standardize governed fundamental candidates and run their isolated "
            "cost-aware research backtest."
        )
    )
    parser.add_argument("--source-research-run-id", type=UUID)
    parser.add_argument("--latest", action="store_true")
    args = parser.parse_args()
    service = FundamentalFactorCandidateService()
    result = (
        service.latest()
        if args.latest
        else service.run(args.source_research_run_id)
    )
    print(json.dumps(result, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
