"""Health and readiness endpoints for Cloud Run."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.config import Settings
from app.dependencies import get_app_settings, get_repo
from app.security import utc_iso
from app.storage.base import Repository

router = APIRouter(tags=["health"])


@router.get("/health")
def health(
    response: Response,
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> dict:
    db_ok = repo.ping()
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ok" if db_ok else "degraded",
        "service": settings.app_name,
        "environment": settings.environment,
        "storage": settings.storage_backend,
        "media": settings.media_backend,
        "timestamp": utc_iso(),
    }
