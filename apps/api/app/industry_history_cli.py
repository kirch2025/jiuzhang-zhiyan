from __future__ import annotations

import argparse
import json
from typing import Any

from .industry_history_service import IndustryHistorySyncService


def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize point-in-time SW2021 industry membership."
    )
    parser.add_argument("--latest", action="store_true")
    args = parser.parse_args()
    service = IndustryHistorySyncService()
    result = service.latest() if args.latest else service.sync()
    print(json.dumps(result, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
