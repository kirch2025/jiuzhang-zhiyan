from datetime import date
from decimal import Decimal

from app.security_radar_service import _dimension, _fixed_range, _percentile


def test_research_radar_percentile_direction_is_explicit() -> None:
    values = [Decimal("1"), Decimal("2"), Decimal("3"), Decimal("4")]

    assert _percentile(Decimal("3"), values, higher_is_better=True) == Decimal("75.0")
    assert _percentile(Decimal("3"), values, higher_is_better=False) == Decimal("25.0")


def test_research_radar_requires_sixty_percent_evidence() -> None:
    state = _dimension(
        code="financial",
        label="财务",
        as_of=date(2026, 7, 31),
        inputs=[
            {
                "code": "ready",
                "label": "可用",
                "value": Decimal("1"),
                "score": Decimal("80"),
                "weight": Decimal("0.50"),
                "available": True,
            },
            {
                "code": "missing",
                "label": "缺失",
                "value": None,
                "score": None,
                "weight": Decimal("0.50"),
                "available": False,
            },
        ],
        target_tab="financial",
        summary="test",
        limitations=[],
    )

    assert state["score"] is None
    assert state["evidence_completeness"] == Decimal("50.0")
    assert state["status"] == "unavailable"


def test_shareholder_fixed_range_is_bounded() -> None:
    assert _fixed_range(
        Decimal("-0.20"),
        lower=Decimal("-0.10"),
        upper=Decimal("0.10"),
        higher_is_better=False,
    ) == Decimal("100.0")
