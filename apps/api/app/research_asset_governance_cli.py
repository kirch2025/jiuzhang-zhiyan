from __future__ import annotations

import argparse
import json

from .research_asset_governance_service import ResearchAssetGovernanceService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect the unified, reference-only research asset registry."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=80,
        help="Maximum number of research assets to return (1-200).",
    )
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="Return registry counts and release pointers without the asset list.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = ResearchAssetGovernanceService().overview(limit=args.limit)
    if args.summary_only:
        result.pop("assets", None)
    print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
