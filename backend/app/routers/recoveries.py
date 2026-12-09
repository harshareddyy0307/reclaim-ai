"""Recovery tracking and secure handover code redemption endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.config import Settings
from app.dependencies import (
    assert_same_org,
    enforce_csrf,
    enforce_rate_limit,
    get_app_settings,
    get_current_user,
    get_orchestrator,
    get_repo,
    to_recovery_out,
)
from app.models.schemas import PageOut, RecoveryOut, RedeemHandoverRequest, UserOut
from app.services.orchestrator import WorkflowOrchestrator
from app.storage.base import ConflictError, Repository

router = APIRouter(tags=["recoveries"])


@router.get("/recoveries", response_model=PageOut)
def list_recoveries(
    page: int = Query(default=1, ge=1, le=500),
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> PageOut:
    page_size = 12
    rows, total = repo.list_recoveries(org_id=user.orgId, user_id=user.id, page=page, page_size=page_size)
    return PageOut(
        items=[to_recovery_out(r, user.id, settings).model_dump() for r in rows],
        total=total,
        page=page,
        pageSize=page_size,
    )


@router.post(
    "/recoveries/{recovery_id}/redeem",
    response_model=RecoveryOut,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("handover_redeem", 10))],
)
def redeem_handover_code(
    recovery_id: str,
    payload: RedeemHandoverRequest,
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
) -> RecoveryOut:
    """Validate and atomically redeem a single-use handover collection code."""
    rec = repo.get_recovery(recovery_id)
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Recovery record not found."},
        )
    assert_same_org(rec, user)
    # Only an administrator or the designated finder may verify and redeem the claimant's code
    if user.role != "admin" and rec["finder_id"] != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "forbidden",
                "message": "Only an administrator or item finder can verify collection codes.",
            },
        )
    try:
        updated = orchestrator.redeem_handover(
            recovery=rec,
            code=payload.code,
            redeemer_id=user.id,
            expected_updated_at=payload.expectedUpdatedAt,
        )
    except ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "handover_conflict", "message": exc.message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "invalid_handover_code", "message": str(exc)},
        ) from exc
    return to_recovery_out(updated, user.id, settings)
