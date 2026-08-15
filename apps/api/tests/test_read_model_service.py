from datetime import date
from decimal import Decimal
from typing import Any

from app.data_repository import DataRepository
from app.read_model_service import OperationalReadModelService, ReadModelRepository


class _Result:
    def __init__(self, row: dict[str, Any] | None = None) -> None:
        self.row = row

    def fetchone(self) -> dict[str, Any] | None:
        return self.row


class _Connection:
    def __init__(self, rows: list[dict[str, Any] | None]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, tuple[Any, ...] | None]] = []

    def execute(
        self,
        statement: str,
        parameters: tuple[Any, ...] | None = None,
    ) -> _Result:
        self.calls.append((statement, parameters))
        row = self.rows.pop(0) if self.rows else None
        return _Result(row)


def test_read_model_repository_returns_only_fresh_payload() -> None:
    connection = _Connection([{"payload": {"security_count": 5532}}])

    payload = ReadModelRepository(connection).load(
        "data-overview-v3",
        max_age_seconds=900,
    )

    assert payload == {"security_count": 5532}
    assert connection.calls[0][1] == ("data-overview-v3", 900)


def test_read_model_repository_serializes_dates_and_decimals() -> None:
    connection = _Connection([])

    ReadModelRepository(connection).save(
        "test-model-v1",
        {"trade_date": date(2026, 8, 13), "ratio": Decimal("0.1250")},
        data_as_of=date(2026, 8, 13),
        refresh_duration_ms=Decimal("12.50"),
    )

    parameters = connection.calls[0][1]
    assert parameters is not None
    assert parameters[0] == "test-model-v1"
    assert parameters[1] == date(2026, 8, 13)
    assert parameters[4] == Decimal("12.50")


def test_data_overview_uses_snapshot_without_scanning_sources() -> None:
    class _Snapshots:
        def load(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            return {"security_count": 5532}

    class _SourceRepository:
        def overview(self) -> dict[str, Any]:
            raise AssertionError("fresh read model must avoid an exact source scan")

    service = object.__new__(OperationalReadModelService)
    service.snapshots = _Snapshots()
    service.repository = _SourceRepository()

    assert service.data_overview() == {"security_count": 5532}


def test_data_overview_contract_separates_expected_coverage_and_sources() -> None:
    connection = _Connection([{}])

    DataRepository(connection).overview()

    statement = connection.calls[0][0]
    assert "latest_expected_stock_count" in statement
    assert "latest_daily_stock_count" in statement
    assert "latest_traded_stock_count" in statement
    assert "latest_suspended_stock_count" in statement
    assert "latest_unclassified_nontrading_stock_count" in statement
    assert "latest_daily_sources" in statement
