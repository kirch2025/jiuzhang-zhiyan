from typing import Any


class DataSourceError(RuntimeError):
    """Raised when a provider cannot return a valid contractual response."""


RawRow = dict[str, Any]
