from datetime import date
from uuid import uuid4

from app.industry_history_service import IndustryHistorySyncService
from app.migrations import migration_directory


def test_historical_industry_schema_uses_explicit_half_open_intervals() -> None:
    migration = (
        migration_directory() / "0042_historical_industry_membership.sql"
    ).read_text("utf-8")

    assert "security_industry_membership" in migration
    assert "valid_to_exclusive" in migration
    assert "industry_neutral_rank_ic" in migration


def test_industry_member_normalization_maps_alias_and_rejects_invalid_rows() -> None:
    batch_id = uuid4()
    rows = [
        {
            "ts_code": "OLD.SZ",
            "l1_code": "801010.SI",
            "l1_name": "Agriculture",
            "in_date": "20200102",
            "out_date": "20210104",
            "is_new": "N",
        },
        {
            "ts_code": "UNKNOWN.SZ",
            "l1_code": "801010.SI",
            "l1_name": "Agriculture",
            "in_date": "bad-date",
            "is_new": "Y",
        },
    ]

    normalized, rejected = IndustryHistorySyncService._normalize_members(
        rows,
        {"NEW.SZ"},
        {"OLD.SZ": "NEW.SZ"},
        batch_id,
    )

    assert rejected == 1
    assert len(normalized) == 1
    assert normalized[0][1] == "NEW.SZ"
    assert normalized[0][8] == date(2020, 1, 2)
    assert normalized[0][9] == date(2021, 1, 4)
