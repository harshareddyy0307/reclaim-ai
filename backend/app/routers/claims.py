"""Ownership claim creation, inspection, and private answer submission endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.config import Settings
from app.dependencies import (
    assert_same_org,
    enforce_csrf,
    enforce_rate_limit,
    get_app_settings,
    get_current_user,
    get_orchestrator,
    get_repo,
    to_claim_out,
)
from app.models.schemas import CreateClaimRequest, OwnershipClaimOut, PageOut, UserOut
from app.services.orchestrator import WorkflowOrchestrator
from app.storage.base import ConflictError, Repository
from app.storage.media import (
    ImageValidationError,
    ProcessedImage,
    read_upload_bounded,
    validate_and_sanitize_image,
)

router = APIRouter(tags=["claims"])


@router.post(
    "/claims",
    response_model=OwnershipClaimOut,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("create_claim", 20))],
)
async def create_claim(
    payload: CreateClaimRequest,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
) -> OwnershipClaimOut:
    match = repo.get_match(payload.matchId)
    if not match:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Match not found."},
        )
    assert_same_org(match, user)
    # Only the lost-item reporter (or admin testing) may initiate an ownership claim on this match
    if match["lost_user_id"] != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the lost-item reporter can verify ownership for this match."},
        )
    if match["status"] == "closed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "match_closed", "message": "This match has already been resolved."},
        )
    claim = await orchestrator.start_claim(match=match, claimant_id=user.id)
    return to_claim_out(claim)


@router.get("/claims", response_model=PageOut)
def list_claims(
    page: int = Query(default=1, ge=1, le=500),
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> PageOut:
    page_size = 12
    rows, total = repo.list_claims(org_id=user.orgId, user_id=user.id, page=page, page_size=page_size)
    return PageOut(
        items=[to_claim_out(c).model_dump() for c in rows],
        total=total,
        page=page,
        pageSize=page_size,
    )


@router.get("/claims/{claim_id}", response_model=OwnershipClaimOut)
def get_claim(
    claim_id: str,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> OwnershipClaimOut:
    claim = repo.get_claim(claim_id)
    if not claim:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Claim not found."},
        )
    assert_same_org(claim, user)
    if claim["claimant_id"] != user.id and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Access to this claim is restricted."},
        )
    return to_claim_out(claim)


@router.post(
    "/claims/{claim_id}/submit",
    response_model=OwnershipClaimOut,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("submit_claim", 20))],
)
async def submit_claim(
    claim_id: str,
    request: Request,
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
) -> OwnershipClaimOut:
    claim = repo.get_claim(claim_id)
    if not claim:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Claim not found."},
        )
    assert_same_org(claim, user)
    if claim["claimant_id"] != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "You cannot submit answers for another member's claim."},
        )
    if claim["status"] not in ("pending", "needs_more_info"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "already_submitted", "message": "This claim has already been submitted."},
        )
    if int(claim.get("attempt_count", 0)) >= int(claim.get("max_attempts", 3)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "verification_locked",
                "message": "Maximum verification attempts exceeded. A human administrator must review this claim.",
            },
        )

    form = await request.form()
    expected_ids = [q["id"] for q in claim.get("questions", [])]
    answers: dict[str, str] = {}
    for qid in expected_ids:
        raw_ans = form.get(f"answer.{qid}")
        val = str(raw_ans).strip() if raw_ans is not None else ""
        if not val:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": "validation_failed", "message": "Answer every verification question."},
            )
        if len(val) > 2000:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": "validation_failed", "message": "Answers must be 2,000 characters or fewer."},
            )
        answers[qid] = val

    # Reject unexpected answer keys outside active question set
    extra_answer_keys = [
        k for k in form.keys() if k.startswith("answer.") and k[len("answer.") :] not in expected_ids
    ]
    if extra_answer_keys:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_question_set", "message": "Submitted question IDs do not match active set."},
        )

    processed_proof: Optional[ProcessedImage] = None
    proof_field = form.get("proof")
    if proof_field is not None and hasattr(proof_field, "read"):
        try:
            raw_proof = await read_upload_bounded(proof_field, settings.max_upload_bytes)
            if raw_proof:
                processed_proof = validate_and_sanitize_image(
                    raw_proof,
                    max_bytes=settings.max_upload_bytes,
                    max_dimension=settings.max_image_dimension,
                    normalized_max_dimension=settings.normalized_image_max_dimension,
                )
        except ImageValidationError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            ) from exc

    try:
        updated = await orchestrator.submit_claim(
            claim=claim,
            answers=answers,
            processed_proof=processed_proof,
        )
    except ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "conflict", "message": exc.message},
        ) from exc

    return to_claim_out(updated)
