"""Persistent in-app notification endpoints."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies import (
    enforce_csrf,
    get_current_user,
    get_repo,
    to_notification_out,
)
from app.models.schemas import MarkReadRequest, NotificationOut, PageOut, UserOut
from app.storage.base import Repository

router = APIRouter(tags=["notifications"])


@router.get("/notifications/unread-count")
def unread_count(
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> dict[str, int]:
    return {"unread": repo.count_unread_notifications(user.id)}


@router.get("/notifications", response_model=PageOut)
def list_notifications(
    read: Optional[str] = Query(default=""),
    page: int = Query(default=1, ge=1, le=500),
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> PageOut:
    read_filter: Optional[bool] = None
    if read == "true":
        read_filter = True
    elif read == "false":
        read_filter = False
    page_size = 12
    rows, total = repo.list_notifications(
        user_id=user.id,
        read=read_filter,
        page=page,
        page_size=page_size,
    )
    return PageOut(
        items=[to_notification_out(n).model_dump() for n in rows],
        total=total,
        page=page,
        pageSize=page_size,
    )


@router.post(
    "/notifications/{notification_id}/read",
    response_model=NotificationOut,
    dependencies=[Depends(enforce_csrf)],
)
def mark_notification_read(
    notification_id: str,
    payload: MarkReadRequest,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> NotificationOut:
    note = repo.get_notification(notification_id)
    if not note:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Notification not found."},
        )
    if note["user_id"] != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Access denied."},
        )
    updated = repo.update_notification(notification_id, {"read": payload.read})
    return to_notification_out(updated)
