from __future__ import annotations

import json
from typing import Any

from .security_identity_service import SecurityIdentitySyncService


def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def main() -> int:
    result = SecurityIdentitySyncService().sync_bse_mapping()
    print(json.dumps(result, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
