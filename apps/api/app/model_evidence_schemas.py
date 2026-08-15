from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ModelEvidenceItem(BaseModel):
    algorithm_code: str
    algorithm_name: str
    declared_role: Literal["primary", "auxiliary", "baseline"]
    registry_role: Literal["champion", "challenger"]
    research_status: Literal["active_baseline", "research_ready", "paused"]
    latest_verdict: str | None = None
    artifact_status: str | None = None
    model_version: str | None = None
    active_for_ranking: bool = False


class ModelComparisonEvidenceItem(BaseModel):
    signal_source: str
    total_return: Decimal | None = None
    benchmark_return: Decimal | None = None
    active_return: Decimal | None = None
    maximum_drawdown: Decimal | None = None
    turnover: Decimal | None = None
    transaction_cost_cny: Decimal | None = None
    point_in_time_violation_count: int = 0
    accounting_identity_break_count: int = 0


class ModelComparisonEvidence(BaseModel):
    batch_id: UUID | None = None
    evaluation_start: date | None = None
    evaluation_end: date | None = None
    comparison_version: str | None = None
    status: str | None = None
    items: list[ModelComparisonEvidenceItem] = Field(default_factory=list)


class ModelPromotionCriterion(BaseModel):
    key: str
    label: str
    status: Literal["passed", "failed", "insufficient"]
    observed: str | int | bool | Decimal | None = None
    threshold: str
    detail: str


class ModelPromotionGate(BaseModel):
    status: Literal["eligible", "observing", "not_eligible"]
    eligible_for_manual_release: bool
    stability_batch_id: UUID | None = None
    stability_version: str | None = None
    window_count: int = 0
    succeeded_window_count: int = 0
    current_model_run_matched: bool = False
    criteria: list[ModelPromotionCriterion] = Field(default_factory=list)
    next_action: str


class UnifiedModelEvidenceState(BaseModel):
    generated_at: datetime
    evidence_cutoff: date | None = None
    factor_trade_date: date | None = None
    execution_status: Literal["ready", "running", "failed", "unavailable"]
    data_evidence_status: Literal["ready", "blocked", "unknown"]
    statistical_evidence_status: Literal["promising", "mixed", "weak", "unknown"]
    economic_evidence_status: Literal["positive", "not_proven", "unknown"]
    release_status: Literal["released", "not_released"]
    confidence: Literal["high", "medium", "low"]
    summary: str
    primary_model: ModelEvidenceItem
    auxiliary_models: list[ModelEvidenceItem]
    comparison: ModelComparisonEvidence
    promotion_gate: ModelPromotionGate
    automatic_model_replacement_allowed: Literal[False] = False
    automatic_execution_allowed: Literal[False] = False
    usage_boundary: str


class ModelFridayFreezeState(BaseModel):
    id: UUID
    model_run_id: UUID
    inference_run_id: UUID
    algorithm_code: str
    model_version: str
    artifact_checksum: str
    data_cutoff: date
    factor_trade_date: date
    signal_available_date: date
    parameters: dict[str, Any]
    split_contract: dict[str, Any]
    input_fingerprint: str
    evidence_fingerprint: str
    freeze_reason: str
    frozen_at: datetime


class ModelFridayGateState(BaseModel):
    id: UUID
    status: Literal["eligible", "observing", "not_eligible"]
    passed_count: int
    failed_count: int
    insufficient_count: int
    criteria: list[ModelPromotionCriterion]
    next_action: str
    evidence_fingerprint: str
    captured_at: datetime


class ModelFridayPoolState(BaseModel):
    id: UUID
    screener_run_id: UUID
    as_of_date: date
    factor_trade_date: date
    signal_available_date: date
    policy_version: str
    strict_overlap_count: int
    strict_eligible_count: int
    candidate_count: int
    target_count: int
    top30_evidence: dict[str, Any]
    selection_policy: dict[str, Any]
    data_quality: dict[str, Any]
    evidence_fingerprint: str
    created_at: datetime


class ModelFridayConsensusItem(BaseModel):
    pool_id: UUID
    consensus_rank: int
    ts_code: str
    name: str
    industry: str | None = None
    lightgbm_rank: int
    lightgbm_percentile: Decimal
    xgboost_rank: int
    xgboost_percentile: Decimal
    linear_rank: int
    linear_percentile: Decimal
    linear_score: float
    consensus_score: Decimal
    strict_top30_overlap: bool
    tradeability_eligible: bool
    restriction_reasons: list[Any]
    evidence: dict[str, Any]


class ModelFridayActionState(BaseModel):
    freeze: ModelFridayFreezeState
    gate: ModelFridayGateState
    pool: ModelFridayPoolState
    items: list[ModelFridayConsensusItem]
    ai_review: dict[str, Any] | None = None
    automatic_execution_allowed: Literal[False] = False
    boundary: str


class ModelFridayAiReviewQueued(BaseModel):
    job_id: UUID
    pool_id: UUID
    status: Literal["queued", "running"]


class ModelV15ImprovementState(BaseModel):
    clocks: dict[str, Any]
    current_gate: dict[str, Any]
    experiment: dict[str, Any] | None = None
    v14_review_plan: dict[str, Any] | None = None
    top30_disagreement: dict[str, Any] | None = None
    v14_attribution: dict[str, Any] | None = None
    v14_horizon_comparison: dict[str, Any] | None = None
    automatic_execution_allowed: Literal[False] = False
    boundary: str


class ModelMondayFreezeState(BaseModel):
    acceptance: dict[str, Any]
    freeze: dict[str, Any]
    items: list[dict[str, Any]]
    boundary: str


class ModelV14ForwardTrialState(BaseModel):
    plan: dict[str, Any]
    shadow: dict[str, Any]
    micro_pilot: dict[str, Any]
    automatic_execution_allowed: Literal[False] = False
    boundary: str
