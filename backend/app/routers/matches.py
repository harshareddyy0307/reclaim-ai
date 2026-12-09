"""Match listing and detail inspection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies import assert_same_org, get_current_user, get_repo, to_match_out
from app.models.schemas import MatchOut, PageOut, UserOut
from app.storage.base import Repository

router = APIRouter(tags=["matches"])


@router.get("/matches", response_model=PageOut)
def list_matches(
    strength: str = Query(default=""),
    category: str = Query(default=""),
    date: str = Query(default=""),
    status_filter: str = Query(default="", alias="status"),
    page: int = Query(default=1, ge=1, le=500),
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> PageOut:
    page_size = 12
    rows, total = repo.list_matches(
        org_id=user.orgId,
        user_id=user.id,
        strength=strength,
        category=category,
        date=date,
        status=status_filter,
        page=page,
        page_size=page_size,
    )
    return PageOut(
        items=[to_match_out(m, repo).model_dump() for m in rows],
        total=total,
        page=page,
        pageSize=page_size,
    )


@router.get("/matches/{match_id}", response_model=MatchOut)
def get_match(
    match_id: str,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> MatchOut:
    m = repo.get_match(match_id)
    if not m:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Match not found."},
        )
    assert_same_org(m, user)
    if user.role != "admin" and user.id not in (m["lost_user_id"], m["found_user_id"]):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "You do not have access to this match."},
        )
    return to_match_out(m, repo)
