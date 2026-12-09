"""Abstract persistence repository interface for multi-tenant SQLite and Firestore."""

from __future__ import annotations

from typing import Any, Optional, Protocol


class ConflictError(Exception):
    """Raised on optimistic concurrency conflict or duplicate state transition."""

    def __init__(self, message: str = "Record changed. Refresh and retry.") -> None:
        super().__init__(message)
        self.message = message


class Repository(Protocol):
    """Unified multi-tenant persistence interface for SQLite and Firestore."""

    def init_schema(self) -> None: ...
    def ping(self) -> bool: ...

    # Organizations & Locations
    def ensure_organization(self, org: dict[str, Any]) -> dict[str, Any]: ...
    def get_organization(self, org_id: str) -> Optional[dict[str, Any]]: ...
    def get_organization_by_slug(self, slug: str) -> Optional[dict[str, Any]]: ...
    def list_organizations(self) -> list[dict[str, Any]]: ...
    def update_organization(self, org_id: str, updates: dict[str, Any]) -> dict[str, Any]: ...
    def create_location(self, loc: dict[str, Any]) -> dict[str, Any]: ...
    def get_location(self, loc_id: str) -> Optional[dict[str, Any]]: ...
    def list_locations(self, org_id: str, active_only: bool = True) -> list[dict[str, Any]]: ...
    def update_location(self, loc_id: str, updates: dict[str, Any]) -> dict[str, Any]: ...

    # Users, Consent, Deletion & Sessions
    def get_user(self, user_id: str) -> Optional[dict[str, Any]]: ...
    def get_user_by_email(self, email: str) -> Optional[dict[str, Any]]: ...
    def upsert_user(self, user: dict[str, Any]) -> dict[str, Any]: ...
    def update_user_consent(self, user_id: str, version: str, consented_at: str) -> dict[str, Any]: ...
    def export_user_data(self, user_id: str, org_id: str) -> dict[str, Any]: ...
    def delete_user_account_data(self, user_id: str, org_id: str, deleted_at: str) -> list[str]: ...
    def create_session(self, session: dict[str, Any]) -> None: ...
    def get_session(self, token_hash: str) -> Optional[dict[str, Any]]: ...
    def delete_session(self, token_hash: str) -> None: ...

    # Settings
    def get_settings(self, user_id: str) -> dict[str, Any]: ...
    def save_settings(self, user_id: str, settings: dict[str, Any]) -> dict[str, Any]: ...

    # Idempotency
    def get_idempotency(self, user_id: str, endpoint: str, key: str) -> Optional[dict[str, Any]]: ...
    def save_idempotency(
        self,
        user_id: str,
        endpoint: str,
        key: str,
        payload_hash: str,
        response_json: str,
        status_code: int,
    ) -> None: ...

    # Image Analysis & AI Cache
    def get_ai_cache(self, cache_key: str) -> Optional[dict[str, Any]]: ...
    def save_ai_cache(self, cache_key: str, value: dict[str, Any]) -> None: ...
    def create_analysis(self, record: dict[str, Any]) -> dict[str, Any]: ...
    def update_analysis(self, analysis_id: str, updates: dict[str, Any]) -> dict[str, Any]: ...
    def get_analysis(self, analysis_id: str) -> Optional[dict[str, Any]]: ...

    # Reports (tenant-isolated)
    def create_report(self, report: dict[str, Any]) -> dict[str, Any]: ...
    def get_report(self, report_id: str) -> Optional[dict[str, Any]]: ...
    def update_report(
        self,
        report_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]: ...
    def list_reports(
        self,
        *,
        scope: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        kind: str = "",
        category: str = "",
        q: str = "",
        status: str = "",
        page: int = 1,
        page_size: int = 12,
        include_archived: bool = False,
        include_flagged: bool = False,
    ) -> tuple[list[dict[str, Any]], int]: ...
    def list_match_candidates(
        self,
        *,
        org_id: str,
        target_kind: str,
        category: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]: ...
    def find_user_duplicate_reports(
        self,
        org_id: str,
        user_id: str,
        kind: str,
        name_norm: str,
        date: str,
    ) -> list[dict[str, Any]]: ...

    # Matches (tenant-isolated)
    def upsert_match(self, match: dict[str, Any]) -> dict[str, Any]: ...
    def get_match(self, match_id: str) -> Optional[dict[str, Any]]: ...
    def update_match(
        self,
        match_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]: ...
    def list_matches(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        strength: str = "",
        category: str = "",
        date: str = "",
        status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]: ...

    # Claims (atomic & tenant-isolated)
    def create_or_get_claim(self, claim: dict[str, Any]) -> dict[str, Any]: ...
    def get_claim(self, claim_id: str) -> Optional[dict[str, Any]]: ...
    def update_claim(
        self,
        claim_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
        allowed_statuses: Optional[tuple[str, ...]] = None,
    ) -> dict[str, Any]: ...
    def approve_claim_atomic(
        self,
        claim_id: str,
        expected_updated_at: str,
        approved_at: str,
        reviewer_id: str,
        recovery: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], list[str]]: ...
    def list_claims(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        status: str = "",
        suspicious_only: bool = False,
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]: ...

    # Notifications
    def create_notification(self, notification: dict[str, Any]) -> dict[str, Any]: ...
    def get_notification(self, notification_id: str) -> Optional[dict[str, Any]]: ...
    def update_notification(self, notification_id: str, updates: dict[str, Any]) -> dict[str, Any]: ...
    def list_notifications(
        self,
        *,
        user_id: str,
        read: Optional[bool] = None,
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]: ...
    def count_unread_notifications(self, user_id: str) -> int: ...

    # Recoveries
    def create_recovery(self, recovery: dict[str, Any]) -> dict[str, Any]: ...
    def get_recovery(self, recovery_id: str) -> Optional[dict[str, Any]]: ...
    def get_recovery_by_match(self, match_id: str) -> Optional[dict[str, Any]]: ...
    def update_recovery(
        self,
        recovery_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]: ...
    def redeem_handover_atomic(
        self,
        recovery_id: str,
        redeemed_at: str,
        redeemer_id: str,
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]: ...
    def list_recoveries(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        status: str = "",
        dispute_only: bool = False,
        dispute_status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]: ...

    # Workflows & Agent Executions
    def upsert_workflow(self, workflow: dict[str, Any]) -> dict[str, Any]: ...
    def get_workflow(self, workflow_id: str) -> Optional[dict[str, Any]]: ...
    def create_execution(self, execution: dict[str, Any]) -> dict[str, Any]: ...
    def update_execution(self, execution_id: str, updates: dict[str, Any]) -> dict[str, Any]: ...
    def list_executions(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        agent: str = "",
        workflow_id: str = "",
        status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]: ...
    def list_workflow_ids(self, org_id: Optional[str] = None, user_id: Optional[str] = None) -> list[str]: ...
    def summarize_executions(
        self,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        workflow_id: str = "",
    ) -> list[dict[str, Any]]: ...

    # Audit, Retention & Stats
    def append_audit_log(self, entry: dict[str, Any]) -> None: ...
    def user_has_report_access(self, org_id: str, user_id: str, report_id: str) -> bool: ...
    def consume_ai_quota(self, date_str: str, user_id: str, per_user_limit: int, global_limit: int) -> tuple[bool, str]: ...
    def check_rate_limit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]: ...
    def get_user_dashboard_counts(self, org_id: str, user_id: str) -> dict[str, int]: ...
    def get_admin_statistics(self, org_id: str) -> dict[str, Any]: ...
    def run_retention_sweep(self, org_id: str, retention_days: int, now_iso: str) -> tuple[dict[str, int], list[str]]: ...
