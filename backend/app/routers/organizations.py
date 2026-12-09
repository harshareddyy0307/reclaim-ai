"""Multi-organization discovery and venue location management endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.config import Settings
from app.dependencies import (
    enforce_csrf,
    get_app_settings,
    get_current_user,
    get_media,
    get_metrics,
    get_repo,
    require_admin,
)
from app.models.schemas import (
    CreateLocationRequest,
    OrganizationOut,
    RetentionSweepOut,
    UpdateLocationRequest,
    UpdateOrganizationRequest,
    UserOut,
    VenueLocationOut,
)
from app.observability import OperationalMetrics
from app.security import sanitize_text, utc_iso
from app.storage.base import Repository
from app.storage.media import MediaStorage

router = APIRouter(tags=["organizations"])


@router.get("/orgs", response_model=list[OrganizationOut])
def list_organizations(repo: Repository = Depends(get_repo)) -> list[OrganizationOut]:
    """List active organizations for workspace selection and registration."""
    return [
        OrganizationOut(
            id=o["id"],
            slug=o["slug"],
            name=o["name"],
            retentionDays=int(o.get("retention_days", 90)),
            privacyPolicyVersion=o.get("privacy_policy_version", "2026-12"),
        )
        for o in repo.list_organizations()
    ]


@router.get("/orgs/{org_id}/locations", response_model=list[VenueLocationOut])
def list_org_locations(
    org_id: str,
    activeOnly: bool = Query(default=True),
    repo: Repository = Depends(get_repo),
) -> list[VenueLocationOut]:
    org = repo.get_organization(org_id)
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Organization not found."},
        )
    return [
        VenueLocationOut(
            id=loc["id"],
            orgId=loc["org_id"],
            campus=loc["campus"],
            building=loc.get("building", ""),
            deskInstructions=loc.get("desk_instructions", ""),
            active=bool(loc.get("active", True)),
            createdAt=loc["created_at"],
        )
        for loc in repo.list_locations(org_id, active_only=activeOnly)
    ]


@router.get("/admin/organization", response_model=OrganizationOut)
def get_admin_organization(
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> OrganizationOut:
    org = repo.get_organization(admin.orgId)
    if not org:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Organization not found."})
    return OrganizationOut(
        id=org["id"],
        slug=org["slug"],
        name=org["name"],
        retentionDays=int(org.get("retention_days", 90)),
        privacyPolicyVersion=org.get("privacy_policy_version", "2026-12"),
    )


@router.patch(
    "/admin/organization",
    response_model=OrganizationOut,
    dependencies=[Depends(enforce_csrf)],
)
def update_admin_organization(
    payload: UpdateOrganizationRequest,
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> OrganizationOut:
    updates = {}
    if payload.name is not None:
        updates["name"] = sanitize_text(payload.name, 140)
    if payload.retentionDays is not None:
        updates["retention_days"] = payload.retentionDays
    org = repo.update_organization(admin.orgId, updates)
    repo.append_audit_log(
        {
            "id": f"aud-{uuid.uuid4().hex[:12]}",
            "org_id": admin.orgId,
            "actor_id": admin.id,
            "action": "organization_updated",
            "target_type": "organization",
            "target_id": admin.orgId,
            "details": updates,
            "at": utc_iso(),
        }
    )
    return OrganizationOut(
        id=org["id"],
        slug=org["slug"],
        name=org["name"],
        retentionDays=int(org.get("retention_days", 90)),
        privacyPolicyVersion=org.get("privacy_policy_version", "2026-12"),
    )


@router.get("/admin/locations", response_model=list[VenueLocationOut])
def list_admin_locations(
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> list[VenueLocationOut]:
    return [
        VenueLocationOut(
            id=loc["id"],
            orgId=loc["org_id"],
            campus=loc["campus"],
            building=loc.get("building", ""),
            deskInstructions=loc.get("desk_instructions", ""),
            active=bool(loc.get("active", True)),
            createdAt=loc["created_at"],
        )
        for loc in repo.list_locations(admin.orgId, active_only=False)
    ]


@router.post(
    "/admin/locations",
    response_model=VenueLocationOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_csrf)],
)
def create_admin_location(
    payload: CreateLocationRequest,
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> VenueLocationOut:
    loc = repo.create_location(
        {
            "id": f"loc-{uuid.uuid4().hex[:10]}",
            "org_id": admin.orgId,
            "campus": sanitize_text(payload.campus, 140),
            "building": sanitize_text(payload.building, 140),
            "desk_instructions": sanitize_text(payload.deskInstructions, 300),
            "active": True,
            "created_at": utc_iso(),
        }
    )
    return VenueLocationOut(
        id=loc["id"],
        orgId=loc["org_id"],
        campus=loc["campus"],
        building=loc.get("building", ""),
        deskInstructions=loc.get("desk_instructions", ""),
        active=bool(loc.get("active", True)),
        createdAt=loc["created_at"],
    )


@router.patch(
    "/admin/locations/{loc_id}",
    response_model=VenueLocationOut,
    dependencies=[Depends(enforce_csrf)],
)
def update_admin_location(
    loc_id: str,
    payload: UpdateLocationRequest,
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> VenueLocationOut:
    existing = repo.get_location(loc_id)
    if not existing:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Location not found."})
    if existing["org_id"] != admin.orgId:
        raise HTTPException(
            status_code=403,
            detail={"code": "cross_tenant_forbidden", "message": "Cannot modify another organization's location."},
        )
    updates = {}
    if payload.campus is not None:
        updates["campus"] = sanitize_text(payload.campus, 140)
    if payload.building is not None:
        updates["building"] = sanitize_text(payload.building, 140)
    if payload.deskInstructions is not None:
        updates["desk_instructions"] = sanitize_text(payload.deskInstructions, 300)
    if payload.active is not None:
        updates["active"] = payload.active
    loc = repo.update_location(loc_id, updates)
    return VenueLocationOut(
        id=loc["id"],
        orgId=loc["org_id"],
        campus=loc["campus"],
        building=loc.get("building", ""),
        deskInstructions=loc.get("desk_instructions", ""),
        active=bool(loc.get("active", True)),
        createdAt=loc["created_at"],
    )


@router.post(
    "/admin/retention/run",
    response_model=RetentionSweepOut,
    dependencies=[Depends(enforce_csrf)],
)
def run_retention_sweep(
    admin: UserOut = Depends(require_admin),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    media: MediaStorage = Depends(get_media),
    metrics: OperationalMetrics = Depends(get_metrics),
) -> RetentionSweepOut:
    """Enforce the organization's retention policy and purge expired records & media."""
    org = repo.get_organization(admin.orgId)
    retention_days = int(org.get("retention_days", settings.default_retention_days)) if org else settings.default_retention_days
    now_iso = utc_iso()
    counts, media_keys = repo.run_retention_sweep(admin.orgId, retention_days, now_iso)
    for key in media_keys:
        media.delete_object(key)
    metrics.record_retention_sweep()
    return RetentionSweepOut(orgId=admin.orgId, ranAt=now_iso, **counts)
