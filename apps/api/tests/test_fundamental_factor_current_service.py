from decimal import Decimal

from app.fundamental_factor_current_service import (
    FundamentalFactorCurrentService,
)
from app.migrations import migration_directory


class _SummaryConnection:
    def __init__(self) -> None:
        self.insert_count = 0

    def execute(self, statement: str, _parameters: object = None) -> object:
        if "group by factor_code" in statement:
            return _Rows(
                [
                    {
                        "factor_code": "earnings_improvement_composite_pit",
                        "sample_count": 80,
                        "selected_count": 50,
                        "pit_violations": 0,
                        "lineage_gaps": 0,
                    },
                    {
                        "factor_code": "profit_growth_acceleration_pit",
                        "sample_count": 80,
                        "selected_count": 0,
                        "pit_violations": 0,
                        "lineage_gaps": 0,
                    },
                ]
            )
        self.insert_count += 1
        return _Rows([])


class _Rows:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def fetchall(self) -> list[dict[str, object]]:
        return self.rows


def test_current_snapshot_contract_is_read_only_and_point_in_time() -> None:
    migration = (
        migration_directory() / "0090_fundamental_candidate_current_snapshot.sql"
    ).read_text("utf-8")
    source = (
        migration_directory().parent
        / "app"
        / "fundamental_factor_current_service.py"
    ).read_text("utf-8")

    assert "production_scoring_changed = false" in migration
    assert "automatic_execution_allowed = false" in migration
    assert "report_known_at <= snapshot_date" in migration
    assert "prior_report_known_at <= snapshot_date" in migration
    assert "observation_selected" in migration
    assert "profit_not_required" not in source
    assert "production_scoring_changed" in source
    assert "automatic_execution" in source


def test_current_readiness_depends_on_coverage_lineage_and_top50_not_profit() -> None:
    connection = _SummaryConnection()

    summaries = FundamentalFactorCurrentService._summarize(
        connection,  # type: ignore[arg-type]
        "00000000-0000-0000-0000-000000000001",  # type: ignore[arg-type]
        100,
    )

    assert connection.insert_count == 2
    assert all(item["readiness_status"] == "ready" for item in summaries)
    assert all(item["coverage_ratio"] == str(Decimal("0.8")) for item in summaries)
    composite = next(
        item
        for item in summaries
        if item["factor_code"] == "earnings_improvement_composite_pit"
    )
    assert composite["selected_count"] == 50
    assert "net_return" not in composite
