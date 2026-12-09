"""Authorized private media serving endpoints (report item photos and private proofs)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.dependencies import assert_same_org, get_current_user, get_media, get_optional_user, get_repo
from app.models.schemas import UserOut
from app.storage.base import Repository
from app.storage.media import MediaStorage

router = APIRouter(prefix="/media", tags=["media"])


@router.get("/reports/{report_id}")
def get_report_photo(
    report_id: str,
    user: Optional[UserOut] = Depends(get_optional_user),
    repo: Repository = Depends(get_repo),
    media: MediaStorage = Depends(get_media),
) -> Response:
    """Serve sanitized public report item photos (never private proofs, never archived to strangers)."""
    report = repo.get_report(report_id)
    if not report or not report.get("image_key"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Image not found."},
        )
    if report["status"] in ("archived", "under_moderation") or report.get("is_flagged"):
        if user is None or user.orgId != report.get("org_id", "org-default") or (user.role != "admin" and report["user_id"] != user.id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "forbidden", "message": "Access denied."},
            )
    elif user is not None and user.orgId != report.get("org_id", "org-default"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "cross_tenant_forbidden", "message": "Access denied across organizations."},
        )
    obj = media.get_object(report["image_key"])
    if not obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Image unavailable."},
        )
    content, mime = obj
    return Response(
        content=content,
        media_type=mime,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )


@router.get("/proofs/{entity_kind}/{entity_id}")
def get_private_proof(
    entity_kind: str,
    entity_id: str,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
    media: MediaStorage = Depends(get_media),
) -> Response:
    """Serve private ownership proof strictly to uploader or administrator."""
    if entity_kind == "report":
        rec = repo.get_report(entity_id)
        owner_id = rec["user_id"] if rec else None
        key = rec.get("proof_key") if rec else None
    elif entity_kind == "claim":
        rec = repo.get_claim(entity_id)
        owner_id = rec["claimant_id"] if rec else None
        key = rec.get("proof_key") if rec else None
    else:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Invalid proof target."})

    if not rec or not key:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Proof not found."})
    assert_same_org(rec, user)
    if user.role != "admin" and user.id != owner_id:
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "Private proof access denied."})

    obj = media.get_object(key)
    if not obj:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Proof unavailable."})
    content, mime = obj
    return Response(
        content=content,
        media_type=mime,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
