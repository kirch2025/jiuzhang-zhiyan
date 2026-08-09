from datetime import date
from pathlib import Path

from app.shareholder_structure_service import (
    INSTITUTION_RULE_VERSION,
    _is_identifiable_institution,
)


def test_institution_classification_is_explicit_and_excludes_nominee_account() -> None:
    assert INSTITUTION_RULE_VERSION == "jz-holder-name-rule-v1"
    assert _is_identifiable_institution("全国社保基金一一七组合") is True
    assert _is_identifiable_institution("中国人寿保险股份有限公司") is True
    assert _is_identifiable_institution("香港中央结算有限公司") is False
    assert _is_identifiable_institution("张三") is False


def test_shareholder_service_queries_enforce_historical_announcement_boundary() -> None:
    source = (Path(__file__).parents[1] / "app" / "shareholder_structure_service.py").read_text(
        "utf-8"
    )
    assert "announcement_date<=%s" in source
    assert "report_period<=%s" in source
    assert "limit 12" in source
    assert '"production_weight": ZERO' in source
    assert date(2026, 8, 3).isoformat() not in source
