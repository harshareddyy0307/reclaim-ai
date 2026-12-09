"""Health, readiness, and operational metrics endpoints for Cloud Run."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.config import Settings
from app.dependencies import get_app_settings, get_media, get_metrics, get_repo, require_admin
from app.models.schemas import MetricsOut, UserOut
from app.observability import OperationalMetrics
from app.security import utc_iso
from app.storage.base import Repository
from app.storage.media import MediaStorage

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


@router.get("/ready")
def readiness(
    response: Response,
    repo: Repository = Depends(get_repo),
    media: MediaStorage = Depends(get_media),
) -> dict:
    db_ok = repo.ping()
    media_ok = media is not None
    if not (db_ok and media_ok):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"ready": bool(db_ok and media_ok), "db": db_ok, "media": media_ok}


@router.get("/admin/metrics", response_model=MetricsOut)
def admin_metrics(
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
    media: MediaStorage = Depends(get_media),
    metrics: OperationalMetrics = Depends(get_metrics),
) -> MetricsOut:
    snap = metrics.snapshot()
    return MetricsOut(
        **snap,
        dbOk=repo.ping(),
        mediaOk=media is not None,
    )
