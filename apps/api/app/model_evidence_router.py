from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, status

from .auth_middleware import current_principal
from .config_store import EncryptedBootstrapStore
from .database import DatabaseUnavailableError
from .dependencies import get_store
from .migrations import MigrationError
from .model_evidence_schemas import (
    ModelFridayActionState,
    ModelFridayAiReviewQueued,
    ModelMondayFreezeState,
    ModelV14ForwardTrialState,
    ModelV15ImprovementState,
    UnifiedModelEvidenceState,
)
from .model_evidence_service import UnifiedModelEvidenceService
from .model_friday_action_service import (
    ModelFridayActionError,
    ModelFridayActionService,
)
from .model_monday_freeze_service import (
    ModelMondayFreezeError,
    ModelMondayFreezeService,
)
from .model_v14_forward_trial_service import (
    ModelV14ForwardTrialError,
    ModelV14ForwardTrialService,
)
from .model_v15_improvement_service import (
    ModelV15ImprovementError,
    ModelV15ImprovementService,
)

router = APIRouter()


@router.get(
    "/api/v1/research/model-v14-forward-trial",
    response_model=ModelV14ForwardTrialState | None,
)
def model_v14_forward_trial_latest(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelV14ForwardTrialState | None:
    try:
        state = ModelV14ForwardTrialService(store).latest()
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="V1.4前向试用计划暂不可用",
        ) from exc
    return ModelV14ForwardTrialState.model_validate(state) if state else None


@router.post(
    "/api/v1/research/model-v14-forward-trial/prepare",
    response_model=ModelV14ForwardTrialState,
)
def prepare_model_v14_forward_trial(
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelV14ForwardTrialState:
    principal = current_principal(request)
    try:
        state = ModelV14ForwardTrialService(store).prepare(
            created_by=principal.username
        )
    except ModelV14ForwardTrialError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="V1.4前向试用计划生成失败",
        ) from exc
    request.state.audit_target_id = str(state["plan"]["id"])
    request.state.audit_detail = {
        "shadow_strategy_code": state["shadow"]["strategy_code"],
        "micro_strategy_code": state["micro_pilot"]["strategy_code"],
        "automatic_execution_allowed": False,
        "formal_promotion_allowed": False,
    }
    return ModelV14ForwardTrialState.model_validate(state)


@router.get(
    "/api/v1/research/model-improvement-workbench",
    response_model=ModelV15ImprovementState,
)
def model_improvement_workbench(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelV15ImprovementState:
    try:
        state = ModelV15ImprovementService(store).state()
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="模型晋级工作台暂不可用",
        ) from exc
    return ModelV15ImprovementState.model_validate(state)


@router.post(
    "/api/v1/research/model-improvement-workbench/prepare",
    response_model=ModelV15ImprovementState,
    status_code=status.HTTP_202_ACCEPTED,
)
def prepare_model_v15_experiment(
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelV15ImprovementState:
    principal = current_principal(request)
    try:
        state = ModelV15ImprovementService(store).prepare(
            requested_by=principal.username
        )
    except ModelV15ImprovementError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="V1.5单变量实验准备失败",
        ) from exc
    experiment = state.get("experiment") or {}
    request.state.audit_target_id = str(experiment.get("id") or "")
    request.state.audit_detail = {
        "experiment_code": experiment.get("experiment_code"),
        "only_changed_variable": experiment.get("only_changed_variable"),
        "automatic_execution_allowed": False,
    }
    return ModelV15ImprovementState.model_validate(state)


@router.get(
    "/api/v1/research/model-monday-freeze",
    response_model=ModelMondayFreezeState | None,
)
def model_monday_freeze_latest(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelMondayFreezeState | None:
    try:
        state = ModelMondayFreezeService(store).state()
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="周一验收冻结快照暂不可用",
        ) from exc
    return ModelMondayFreezeState.model_validate(state) if state else None


@router.post(
    "/api/v1/research/model-monday-freeze/finalize",
    response_model=ModelMondayFreezeState,
)
def finalize_model_monday_freeze(
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelMondayFreezeState:
    principal = current_principal(request)
    try:
        state = ModelMondayFreezeService(store).finalize(created_by=principal.username)
    except ModelMondayFreezeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="周一验收与冻结失败",
        ) from exc
    request.state.audit_target_id = str(state["freeze"]["id"])
    request.state.audit_detail = {
        "decision": state["acceptance"]["decision"],
        "candidate_count": state["freeze"]["candidate_count"],
        "intraday_model_changes_allowed": False,
        "automatic_execution_allowed": False,
    }
    return ModelMondayFreezeState.model_validate(state)


@router.get(
    "/api/v1/research/model-evidence",
    response_model=UnifiedModelEvidenceState,
)
def unified_model_evidence(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> UnifiedModelEvidenceState:
    try:
        state = UnifiedModelEvidenceService(store).current()
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="三模型统一研究证据暂不可用",
        ) from exc
    return UnifiedModelEvidenceState.model_validate(state)


@router.get(
    "/api/v1/research/model-friday-action",
    response_model=ModelFridayActionState | None,
)
def model_friday_action_latest(
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelFridayActionState | None:
    try:
        state = ModelFridayActionService(store).latest()
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="周五收盘模型行动快照暂不可用",
        ) from exc
    return ModelFridayActionState.model_validate(state) if state else None


@router.post(
    "/api/v1/research/model-friday-action/prepare",
    response_model=ModelFridayActionState,
)
def model_friday_action_prepare(
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelFridayActionState:
    principal = current_principal(request)
    try:
        state = ModelFridayActionService(store).prepare(created_by=principal.username)
    except ModelFridayActionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="周五收盘模型行动快照生成失败",
        ) from exc
    return ModelFridayActionState.model_validate(state)


@router.post(
    "/api/v1/research/model-friday-action/ai-review",
    response_model=ModelFridayAiReviewQueued,
    status_code=status.HTTP_202_ACCEPTED,
)
def model_friday_action_ai_review(
    request: Request,
    store: Annotated[EncryptedBootstrapStore, Depends(get_store)],
) -> ModelFridayAiReviewQueued:
    principal = current_principal(request)
    try:
        queued = ModelFridayActionService(store).enqueue_review_latest()
    except ModelFridayActionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (DatabaseUnavailableError, MigrationError, psycopg.Error) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="周一观察池AI复核失败",
        ) from exc
    request.state.audit_target_id = str(queued["job_id"])
    request.state.audit_detail = {
        "pool_id": str(queued["pool_id"]),
        "trigger": "model_friday_ai_review",
        "requested_by": principal.username,
        "automatic_execution_allowed": False,
    }
    return ModelFridayAiReviewQueued.model_validate(queued)
