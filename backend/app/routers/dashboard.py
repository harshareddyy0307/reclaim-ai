"""Member dashboard and notification settings endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.dependencies import (
    enforce_csrf,
    get_current_user,
    get_repo,
    to_notification_out,
    to_public_report,
)
from app.models.schemas import (
    DashboardOut,
    DashboardStatistics,
    EventEntry,
    SettingsModel,
    UserOut,
)
from app.storage.base import Repository

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=DashboardOut)
def get_dashboard(
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> DashboardOut:
    counts = repo.get_user_dashboard_counts(user.orgId, user.id)
    my_reports, _ = repo.list_reports(scope="mine", org_id=user.orgId, user_id=user.id, page=1, page_size=20)
    notes, _ = repo.list_notifications(user_id=user.id, page=1, page_size=10)

    activity: list[EventEntry] = []
    for rep in my_reports:
        for ev in rep.get("timeline", []):
            activity.append(EventEntry(label=f"{rep['name']} · {ev['label']}", at=ev["at"]))
    activity.sort(key=lambda e: e.at, reverse=True)

    return DashboardOut(
        statistics=DashboardStatistics(**counts),
        activity=activity[:12],
        notifications=[to_notification_out(n) for n in notes if n["kind"] == "match"][:6],
        reports=[to_public_report(r) for r in my_reports],
    )


@router.get("/settings", response_model=SettingsModel)
def get_user_settings(
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> SettingsModel:
    return SettingsModel(**repo.get_settings(user.id))


@router.patch("/settings", response_model=SettingsModel, dependencies=[Depends(enforce_csrf)])
def update_user_settings(
    payload: SettingsModel,
    user: UserOut = Depends(get_current_user),
    repo: Repository = Depends(get_repo),
) -> SettingsModel:
    saved = repo.save_settings(user.id, payload.model_dump())
    return SettingsModel(**saved)
