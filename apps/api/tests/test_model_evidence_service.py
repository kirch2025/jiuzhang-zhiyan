from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.model_evidence_schemas import UnifiedModelEvidenceState
from app.model_evidence_service import UnifiedModelEvidenceService


class Result:
    def __init__(self, *, one: dict[str, object] | None = None, many=None) -> None:
        self.one = one
        self.many = many or []

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many


class Connection:
    def __init__(self) -> None:
        self.run_id = uuid4()
        self.batch_id = uuid4()
        self.stability_id = uuid4()

    def execute(self, query: str, _params=None) -> Result:
        normalized = " ".join(query.split())
        if "from model_research_track" in normalized:
            return Result(
                many=[
                    {
                        "algorithm_code": "lightgbm_lambdarank",
                        "algorithm_name": "LightGBM LambdaRank 20日",
                        "role": "challenger",
                        "research_status": "research_ready",
                    },
                    {
                        "algorithm_code": "linear_factor",
                        "algorithm_name": "线性多因子基线",
                        "role": "champion",
                        "research_status": "active_baseline",
                    },
                    {
                        "algorithm_code": "xgboost_ranker",
                        "algorithm_name": "XGBoost Ranker",
                        "role": "challenger",
                        "research_status": "research_ready",
                    },
                ]
            )
        if "from model_research_run" in normalized:
            return Result(
                one={
                    "id": self.run_id,
                    "status": "succeeded",
                    "assessment": "promising",
                    "data_cutoff": date(2026, 8, 11),
                }
            )
        if "from model_research_model_result" in normalized:
            return Result(
                many=[
                    {
                        "algorithm_code": "lightgbm_lambdarank",
                        "model_version": "lgb-v1.3",
                        "status": "succeeded",
                        "verdict": "promising",
                        "metrics": {
                            "test": {"mean_top_bottom_spread": Decimal("-0.004")}
                        },
                    },
                    {
                        "algorithm_code": "xgboost_ranker",
                        "model_version": "xgb-v1.3",
                        "status": "succeeded",
                        "verdict": "promising",
                        "metrics": {"test": {"mean_top_bottom_spread": Decimal("0.02")}},
                    },
                ]
            )
        if "from model_research_artifact" in normalized:
            return Result(
                many=[
                    {
                        "algorithm_code": "lightgbm_lambdarank",
                        "model_version": "lgb-v1.3",
                        "lifecycle_status": "research_candidate",
                    },
                    {
                        "algorithm_code": "xgboost_ranker",
                        "model_version": "xgb-v1.3",
                        "lifecycle_status": "research_candidate",
                    },
                ]
            )
        if "from model_research_inference_run" in normalized:
            return Result(
                one={
                    "status": "succeeded",
                    "factor_trade_date": date(2026, 8, 11),
                    "coverage_ratio": Decimal("1"),
                }
            )
        if "from production_release_pointer" in normalized:
            return Result(one=None)
        if "from linear_factor_model_run" in normalized:
            return Result(
                one={
                    "model_version": "linear-v1",
                    "status": "succeeded",
                    "governance_status": "rejected",
                    "validation_gate_passed": False,
                }
            )
        if "from backtest_model_comparison_batch" in normalized:
            return Result(
                one={
                    "id": self.batch_id,
                    "evaluation_start": date(2025, 11, 14),
                    "evaluation_end": date(2026, 5, 15),
                    "status": "succeeded",
                    "comparison_version": "fair-v1",
                }
            )
        if "from backtest_model_comparison_item" in normalized:
            return Result(
                many=[
                    {
                        "signal_source": "lightgbm_lambdarank",
                        "total_return": Decimal("-0.02"),
                        "benchmark_return": Decimal("0.10"),
                        "active_return": Decimal("-0.12"),
                        "maximum_drawdown": Decimal("-0.08"),
                        "turnover": Decimal("14.48"),
                        "transaction_cost_cny": Decimal("14339.31"),
                        "point_in_time_violation_count": 0,
                        "accounting_identity_break_count": 0,
                    }
                ]
            )
        if "from backtest_model_stability_batch" in normalized:
            return Result(
                one={
                    "id": self.stability_id,
                    "source_research_model_run_id": self.run_id,
                    "stability_version": "stability-v1",
                    "training_end": date(2025, 9, 9),
                    "evaluation_start": date(2025, 10, 16),
                    "evaluation_end": date(2026, 7, 1),
                    "window_count": 2,
                    "succeeded_window_count": 2,
                    "assessment": "mixed",
                    "summary": {
                        "integrity_ready": True,
                        "same_cost_and_tradeability_required": True,
                        "model_summary": [
                            {
                                "signal_source": "linear_factor",
                                "median_turnover": "13.04",
                            },
                            {
                                "signal_source": "lightgbm_lambdarank",
                                "positive_active_ratio": "0.5",
                                "median_active_return": "0.028",
                                "beat_linear_ratio": "1",
                                "worst_maximum_drawdown": "-0.075",
                                "median_turnover": "9.61",
                            },
                        ],
                    },
                    "completed_at": date(2026, 8, 9),
                }
            )
        raise AssertionError(normalized)


def test_unified_model_evidence_separates_research_economics_and_release() -> None:
    state = UnifiedModelEvidenceService._snapshot(Connection())
    validated = UnifiedModelEvidenceState.model_validate(state)

    assert validated.execution_status == "ready"
    assert validated.data_evidence_status == "ready"
    assert validated.statistical_evidence_status == "promising"
    assert validated.economic_evidence_status == "not_proven"
    assert validated.release_status == "not_released"
    assert validated.confidence == "medium"
    assert validated.primary_model.declared_role == "primary"
    assert validated.primary_model.registry_role == "challenger"
    assert validated.primary_model.active_for_ranking is False
    assert "成本后经济效果尚未证明" in validated.summary
    assert validated.promotion_gate.status == "observing"
    assert validated.promotion_gate.eligible_for_manual_release is False
    assert validated.promotion_gate.succeeded_window_count == 2
    spread = next(
        item
        for item in validated.promotion_gate.criteria
        if item.key == "historical_replay_semantics"
    )
    assert spread.status == "passed"


def test_positive_economic_evidence_requires_positive_total_and_active_return() -> None:
    assert (
        UnifiedModelEvidenceService._economic_status(
            [
                {
                    "signal_source": "lightgbm_lambdarank",
                    "total_return": Decimal("0.01"),
                    "active_return": Decimal("0.02"),
                }
            ]
        )
        == "positive"
    )
    assert (
        UnifiedModelEvidenceService._economic_status(
            [
                {
                    "signal_source": "lightgbm_lambdarank",
                    "total_return": Decimal("-0.01"),
                    "active_return": Decimal("0.02"),
                }
            ]
        )
        == "not_proven"
    )


def test_promotion_gate_requires_current_three_window_evidence() -> None:
    run_id = uuid4()
    gate = UnifiedModelEvidenceService._promotion_gate(
        latest_run={"id": run_id},
        primary_result={
            "metrics": {"test": {"mean_top_bottom_spread": "0.01"}}
        },
        stability={
            "id": uuid4(),
            "source_research_model_run_id": run_id,
            "stability_version": "v1",
            "window_count": 3,
            "succeeded_window_count": 3,
            "summary": {
                "integrity_ready": True,
                "same_cost_and_tradeability_required": True,
                "model_summary": [
                    {"signal_source": "linear_factor", "median_turnover": "12"},
                    {
                        "signal_source": "lightgbm_lambdarank",
                        "positive_active_ratio": "0.666667",
                        "median_active_return": "0.01",
                        "beat_linear_ratio": "0.666667",
                        "worst_maximum_drawdown": "-0.10",
                        "median_turnover": "11",
                    },
                ],
            },
        },
    )

    assert gate["status"] == "eligible"
    assert gate["eligible_for_manual_release"] is True
