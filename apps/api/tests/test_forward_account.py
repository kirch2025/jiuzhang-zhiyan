from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid4

from app.broker_execution_service import (
    BrokerExecutionConfig,
    BrokerExecutionService,
    Position,
)


class Result:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows


class Cursor:
    def __init__(self, batches: dict[str, list[tuple[Any, ...]]]) -> None:
        self.batches = batches

    def executemany(
        self, statement: str, rows: list[tuple[Any, ...]]
    ) -> None:
        if "insert into broker_execution_daily" in statement:
            self.batches["daily"] = list(rows)
        elif "insert into broker_execution_position_daily" in statement:
            self.batches["positions"] = list(rows)
        elif "insert into broker_execution_order_audit" in statement:
            self.batches["orders"] = list(rows)
        elif "insert into broker_execution_corporate_action" in statement:
            self.batches["actions"] = list(rows)


class Connection:
    def __init__(self) -> None:
        self.batches: dict[str, list[tuple[Any, ...]]] = {}

    def execute(
        self, statement: str, parameters: tuple[Any, ...] = ()
    ) -> Result:
        del parameters
        if "from daily_bar" in statement:
            return Result(
                [
                    {
                        "ts_code": "000001.SZ",
                        "open": Decimal("5"),
                        "high": Decimal("6"),
                        "low": Decimal("5"),
                        "close": Decimal("6"),
                        "amount": Decimal("100000"),
                    }
                ]
            )
        return Result()

    def cursor(self) -> Cursor:
        return Cursor(self.batches)

    def commit(self) -> None:
        return None


def test_forward_ledger_continues_boundary_cash_positions_and_return() -> None:
    connection = Connection()
    service = BrokerExecutionService(database_config={})
    trade_date = date(2026, 7, 2)

    counts = service._build_ledger(
        connection=connection,
        run_id=uuid4(),
        calendar=[trade_date],
        source_orders={},
        terminal_episodes={},
        corporate_actions={},
        target_size=100,
        config=BrokerExecutionConfig(),
        initial_cash=Decimal("100.00"),
        initial_positions={
            "000001.SZ": Position(
                acquired_trade_date=date(2026, 7, 1),
                shares=10,
                last_observed_trade_date=date(2026, 7, 1),
                last_raw_close=Decimal("5"),
            )
        },
        previous_observable_nav=Decimal("150.00"),
        previous_stress_nav=Decimal("150.00"),
        previous_governed_nav=Decimal("150.00"),
    )

    daily = connection.batches["daily"][0]
    assert daily[2] == Decimal("100.00")
    assert daily[9] == Decimal("100.00")
    assert daily[12] == Decimal("60.00")
    assert daily[14] == Decimal("160.00")
    assert daily[17] == Decimal("0.066666666667")
    assert counts["daily_rows"] == 1
    assert counts["identity_breaks"] == 0
