"""FastAPI dependencies, serializers, and request-level security helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import Depends, HTTPException, Request, status

from app.agents.recovery import build_qr_payload
from app.config import Settings
from app.models.schemas import (
    EventEntry,
    HandoverOut,
    MatchExplanation,
    MatchMetrics,
    MatchOut,
    NotificationOut,
    OwnershipClaimOut,
    PublicReportOut,
    RecoveryOut,
    UserOut,
    VerificationQuestionOut,
)
from app.observability import OperationalMetrics
from app.security import (
    client_ip,
    decrypt_handover_code,
    hash_token,
    rate_limiter,
    utc_now,
    verify_csrf_and_origin,
)
from app.services.orchestrator import WorkflowOrchestrator
from app.storage.base import Repository
from app.storage.media import MediaStorage


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_repo(request: Request) -> Repository:
    return request.app.state.repo


def get_media(request: Request) -> MediaStorage:
    return request.app.state.media


def get_orchestrator(request: Request) -> WorkflowOrchestrator:
    return request.app.state.orchestrator


def get_metrics(request: Request) -> OperationalMetrics:
    return request.app.state.metrics


def assert_same_org(record: dict[str, Any], user: UserOut) -> None:
    """Enforce strict tenant boundary across organizations."""
    rec_org = record.get("org_id", "org-default")
    if rec_org != user.orgId:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "cross_tenant_forbidden", "message": "Access denied across organizations."},
        )


def enforce_csrf(request: Request, settings: Settings = Depends(get_app_settings)) -> None:
    verify_csrf_and_origin(request, settings)


def enforce_rate_limit(
    bucket: str,
    limit: Optional[int] = None,
    use_mutation_limit: bool = False,
    use_auth_limit: bool = False,
):
    def _dep(
        request: Request,
        settings: Settings = Depends(get_app_settings),
        repo: Repository = Depends(get_repo),
    ) -> None:
        if limit is not None:
            max_req = limit
        elif use_auth_limit:
            max_req = settings.rate_limit_auth_rpm
        elif use_mutation_limit:
            max_req = settings.rate_limit_mutation_rpm
        else:
            max_req = settings.rate_limit_default_rpm
        key = f"{bucket}:{client_ip(request)}"
        if settings.rate_limit_backend == "database" and hasattr(repo, "check_rate_limit"):
            allowed, retry_after = repo.check_rate_limit(key, max_req, settings.rate_limit_window_seconds)
        else:
            allowed, retry_after = rate_limiter.check(key, max_req, settings.rate_limit_window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "rate_limited",
                    "message": "Too many requests. Please wait and try again.",
                },
                headers={"Retry-After": str(retry_after)},
            )

    return _dep


def get_optional_user(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> Optional[UserOut]:
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        return None
    sess = repo.get_session(hash_token(raw_token, settings.secret_key))
    if not sess:
        return None
    try:
        exp = datetime.fromisoformat(sess["expires_at"].replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if utc_now() > exp:
            repo.delete_session(sess["token_hash"])
            return None
    except Exception:
        return None
    user = repo.get_user(sess["user_id"])
    if not user:
        return None
    org_id = user.get("org_id", settings.default_org_id)
    org = repo.get_organization(org_id)
    org_name = org["name"] if org else settings.default_org_name
    return UserOut(
        id=user["id"],
        name=user["name"],
        email=user["email"],
        role="admin" if user["role"] == "admin" else "user",
        orgId=org_id,
        orgName=org_name,
        privacyConsentVersion=user.get("privacy_consent_version"),
        privacyConsentAt=user.get("privacy_consent_at"),
    )


def get_current_user(
    user: Optional[UserOut] = Depends(get_optional_user),
) -> UserOut:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "unauthenticated", "message": "Sign in required."},
        )
    return user


def require_admin(
    user: UserOut = Depends(get_current_user),
) -> UserOut:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Administrator access required."},
        )
    return user


# --- Safe API Serializers (strip private evidence & secrets) ---


def to_public_report(report: dict[str, Any]) -> PublicReportOut:
    """Project a report record to safe public fields only."""
    image_url = f"/api/media/reports/{report['id']}" if report.get("image_key") else None
    return PublicReportOut(
        id=report["id"],
        kind=report["kind"],
        name=report["name"],
        category=report["category"],
        brand=report["brand"],
        colour=report["colour"],
        description=report["description"],
        campus=report["campus"],
        building=report["building"],
        location=report["location"],
        date=report["date"],
        time=report["time"],
        imageUrl=image_url,
        status=report["status"],
        createdAt=report["created_at"],
        timeline=[EventEntry(label=e["label"], at=e["at"]) for e in report.get("timeline", [])],
    )


def to_match_out(match: dict[str, Any], repo: Repository) -> MatchOut:
    lost = repo.get_report(match["lost_id"])
    found = repo.get_report(match["found_id"])
    if not lost or not found:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Linked report unavailable."})
    return MatchOut(
        id=match["id"],
        lost=to_public_report(lost),
        found=to_public_report(found),
        score=round(float(match["score"]), 1),
        strength=match["strength"],
        status=match["status"],
        createdAt=match["created_at"],
        metrics=MatchMetrics(**match["metrics"]),
        explanation=MatchExplanation(**match["explanation"]),
    )


def to_claim_out(claim: dict[str, Any]) -> OwnershipClaimOut:
    active = claim["status"] in ("pending", "needs_more_info")
    questions = (
        [VerificationQuestionOut(id=q["id"], prompt=q["prompt"]) for q in claim.get("questions", [])]
        if active
        else []
    )
    eval_meta = claim.get("evaluation") or {}
    return OwnershipClaimOut(
        id=claim["id"],
        matchId=claim["match_id"],
        itemName=claim["item_name"],
        status=claim["status"],
        questions=questions,
        attemptCount=int(claim.get("attempt_count", 0)),
        maxAttempts=int(claim.get("max_attempts", 3)),
        adaptiveNotice=eval_meta.get("adaptive_notice") if active else None,
        updatedAt=claim["updated_at"],
    )


def to_notification_out(note: dict[str, Any]) -> NotificationOut:
    return NotificationOut(
        id=note["id"],
        kind=note["kind"],
        title=note["title"],
        body=note["body"],
        reportId=note["report_id"],
        at=note["at"],
        read=bool(note["read"]),
    )


def to_recovery_out(rec: dict[str, Any], current_user_id: str, settings: Settings) -> RecoveryOut:
    handover: Optional[HandoverOut] = None
    if (
        rec["claimant_id"] == current_user_id
        and rec["collection_status"] == "Handover ready"
        and rec.get("handover_redeemed_at") is None
        and rec.get("handover_code_enc")
        and rec.get("handover_expires_at")
    ):
        try:
            exp = datetime.fromisoformat(rec["handover_expires_at"].replace("Z", "+00:00"))
            if utc_now() <= exp:
                raw_code = decrypt_handover_code(rec["handover_code_enc"], settings.secret_key)
                if raw_code:
                    handover = HandoverOut(
                        instructions=rec.get("handover_instructions")
                        or "Present this QR token or collection code and photo ID at the campus Lost & Found desk.",
                        code=raw_code,
                        qrPayload=build_qr_payload(rec["id"], raw_code, rec["handover_expires_at"], settings.secret_key),
                        expiresAt=rec["handover_expires_at"],
                    )
        except Exception:
            handover = None

    return RecoveryOut(
        id=rec["id"],
        itemName=rec["item_name"],
        collectionStatus=rec["collection_status"],
        events=[EventEntry(label=e["label"], at=e["at"]) for e in rec.get("events", [])],
        handover=handover,
    )
