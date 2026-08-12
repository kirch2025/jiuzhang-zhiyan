from __future__ import annotations

import argparse
import json

from .fundamental_factor_current_service import FundamentalFactorCurrentService


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build or inspect the unified-cutoff fundamental candidate snapshot."
    )
    parser.add_argument("--latest", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    service = FundamentalFactorCurrentService()
    result = service.latest() if args.latest else service.run(force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
