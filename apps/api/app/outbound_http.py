import os
from typing import Any

import httpx


def governed_http_client_options(
    transport: httpx.BaseTransport | None,
) -> dict[str, Any]:
    """Use the managed outbound proxy without weakening TLS or test transports."""

    if transport is not None:
        return {"transport": transport}
    proxy = os.getenv("JIUZHANG_OUTBOUND_PROXY", "").strip()
    return {"proxy": proxy} if proxy else {}
