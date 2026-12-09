"""Privacy consent, personal data export, and user account deletion endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.config import Settings
from app.dependencies import (
    enforce_csrf,
    enforce_rate_limit,
    get_app_settings,
    get_current_user,
    get_media,
    get_repo,
)
from app.models.schemas import ConsentRequest, DeleteAccountRequest, PrivacyStatusOut, UserOut
from app.security import utc_iso, verify_password
from app.storage.base import Repository
from app.storage.media import MediaStorage

router = APIRouter(prefix="/privacy", tags=["privacy"])


@router.get("/status", response_model=PrivacyStatusOut)
def get_privacy_status(
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> PrivacyStatusOut:
    org = repo.get_organization(user.orgId)
    return PrivacyStatusOut(
        policyVersion=(org or {}).get("privacy_policy_version", settings.privacy_policy_version),
        consentedVersion=user.privacyConsentVersion,
        consentedAt=user.privacyConsentAt,
        retentionDays=int((org or {}).get("retention_days", settings.default_retention_days)),
        orgId=user.orgId,
        orgName=user.orgName,
    )


@router.post(
    "/consent",
    response_model=PrivacyStatusOut,
    dependencies=[Depends(enforce_csrf)],
)
def record_privacy_consent(
    payload: ConsentRequest,
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> PrivacyStatusOut:
    if not payload.accepted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "consent_required", "message": "Accept the privacy notice to record consent."},
        )
    now = utc_iso()
    updated = repo.update_user_consent(user.id, payload.version, now)
    org = repo.get_organization(user.orgId)
    return PrivacyStatusOut(
        policyVersion=(org or {}).get("privacy_policy_version", settings.privacy_policy_version),
        consentedVersion=updated.get("privacy_consent_version"),
        consentedAt=updated.get("privacy_consent_at"),
        retentionDays=int((org or {}).get("retention_days", settings.default_retention_days)),
        orgId=user.orgId,
        orgName=user.orgName,
    )


@router.get("/export")
def export_personal_data(
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> dict:
    """Return a JSON export of the authenticated member's own personal records."""
    return repo.export_user_data(user.id, user.orgId)


@router.post(
    "/delete-account",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("privacy_delete", 5))],
)
def delete_my_account(
    payload: DeleteAccountRequest,
    user: UserOut = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    media: MediaStorage = Depends(get_media),
) -> Response:
    """Permanently delete user account, sessions, notifications, and private media."""
    if payload.confirmation.strip().upper() != "DELETE":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "confirmation_required", "message": "Type DELETE to confirm account deletion."},
        )
    db_user = repo.get_user(user.id)
    if db_user and db_user.get("password_hash") and payload.password is not None:
        if not verify_password(payload.password, db_user["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "invalid_credentials", "message": "Password verification failed."},
            )

    media_keys = repo.delete_user_account_data(user.id, user.orgId, utc_iso())
    for key in media_keys:
        media.delete_object(key)

    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(settings.session_cookie_name, path="/")
    return resp
