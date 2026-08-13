from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID


def governed_json_value(value: Any) -> Any:
    """Convert governed persistence payloads without losing Decimal precision."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Enum):
        return governed_json_value(value.value)
    if isinstance(value, Mapping):
        return {str(key): governed_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [governed_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [governed_json_value(item) for item in sorted(value, key=str)]
    raise TypeError(f"Unsupported governed JSON value: {type(value).__name__}")
