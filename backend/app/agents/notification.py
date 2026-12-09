"""Notification Agent: creates deduplicated, preference-aware persistent notifications."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from app.models.schemas import NotificationKind
from app.security import utc_iso
from app.storage.base import Repository


@dataclass(frozen=True)
class NotificationInput:
    user_id: str
    kind: NotificationKind
    title: str
    body: str
    report_id: str
    org_id: str = "org-default"
    dedupe_key: Optional[str] = None
    respect_preferences: bool = True


@dataclass(frozen=True)
class NotificationOutput:
    created: bool
    notification: Optional[dict] = None
    skipped_reason: Optional[str] = None


class NotificationAgent:
    """Delivers persistent in-app notifications respecting user alert preferences."""

    name = "Notification Agent"

    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def run(self, payload: NotificationInput) -> NotificationOutput:
        if payload.respect_preferences:
            prefs = self.repo.get_settings(payload.user_id)
            if payload.kind == "match" and not prefs.get("matchAlerts", True):
                return NotificationOutput(created=False, skipped_reason="User disabled match alerts.")
            if payload.kind == "recovery" and not prefs.get("recoveryAlerts", True):
                return NotificationOutput(created=False, skipped_reason="User disabled recovery alerts.")

        record = {
            "id": f"notif-{uuid.uuid4().hex[:12]}",
            "org_id": payload.org_id,
            "user_id": payload.user_id,
            "kind": payload.kind,
            "title": payload.title[:160],
            "body": payload.body[:500],
            "report_id": payload.report_id,
            "dedupe_key": payload.dedupe_key,
            "at": utc_iso(),
            "read": False,
        }
        saved = self.repo.create_notification(record)
        return NotificationOutput(created=True, notification=saved)
