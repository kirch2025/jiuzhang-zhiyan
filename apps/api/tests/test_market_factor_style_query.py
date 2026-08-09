from typing import Any

from app.data_repository import DataRepository


class _Cursor:
    def fetchall(self) -> list[dict[str, Any]]:
        return []


class _Connection:
    def __init__(self) -> None:
        self.sql = ""

    def execute(self, sql: str, params: object = None) -> _Cursor:
        self.sql = sql
        return _Cursor()


def test_market_factor_style_uses_bounded_common_cutoff_query() -> None:
    connection = _Connection()

    trade_date, rows = DataRepository(connection).market_factor_style()

    normalized = " ".join(connection.sql.lower().split())
    assert trade_date is None
    assert rows == []
    assert "select least(" in normalized
    assert "where exists" not in normalized
