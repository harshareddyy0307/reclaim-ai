"""Parameterized, multi-tenant SQLite repository with atomic transactions and retention support."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from app.security import utc_iso
from app.storage.base import ConflictError


class SQLiteRepository:
    """Thread-safe multi-tenant SQLite implementation of Repository."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA busy_timeout = 5000")
            if db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def ping(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def _ensure_column(self, table: str, column: str, col_def: str) -> None:
        cols = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")

    def init_schema(self) -> None:
        ddl = """
        CREATE TABLE IF NOT EXISTS organizations (
            id TEXT PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            retention_days INTEGER NOT NULL DEFAULT 90,
            privacy_policy_version TEXT NOT NULL DEFAULT '2026-12',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS locations (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            campus TEXT NOT NULL,
            building TEXT NOT NULL DEFAULT '',
            desk_instructions TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_locations_org ON locations(org_id, active, campus);

        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            role TEXT NOT NULL CHECK(role IN ('user', 'admin')),
            password_hash TEXT,
            auth_provider TEXT NOT NULL DEFAULT 'local',
            privacy_consent_version TEXT,
            privacy_consent_at TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS user_settings (
            user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            match_alerts INTEGER NOT NULL DEFAULT 1,
            recovery_alerts INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS idempotency_keys (
            user_id TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            idem_key TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            response_json TEXT NOT NULL,
            status_code INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, endpoint, idem_key)
        );

        CREATE TABLE IF NOT EXISTS ai_cache (
            cache_key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS image_analyses (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            image_hash TEXT,
            suggestions_json TEXT,
            visual_features_json TEXT,
            message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('lost', 'found')),
            name TEXT NOT NULL,
            name_norm TEXT NOT NULL,
            category TEXT NOT NULL,
            brand TEXT NOT NULL,
            colour TEXT NOT NULL,
            description TEXT NOT NULL,
            campus TEXT NOT NULL,
            building TEXT NOT NULL,
            location TEXT NOT NULL,
            date TEXT NOT NULL,
            time TEXT NOT NULL,
            image_key TEXT,
            image_hash TEXT,
            proof_key TEXT,
            private_features TEXT NOT NULL DEFAULT '',
            private_marks TEXT NOT NULL DEFAULT '',
            visual_features_json TEXT,
            ai_attributes_json TEXT,
            status TEXT NOT NULL,
            duplicate_of_id TEXT,
            fraud_score REAL NOT NULL DEFAULT 0,
            is_flagged INTEGER NOT NULL DEFAULT 0,
            flag_reason TEXT NOT NULL DEFAULT '',
            moderation_status TEXT NOT NULL DEFAULT 'clear',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            timeline_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS matches (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            lost_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
            found_id TEXT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
            lost_user_id TEXT NOT NULL,
            found_user_id TEXT NOT NULL,
            category TEXT NOT NULL,
            score REAL NOT NULL,
            strength TEXT NOT NULL,
            status TEXT NOT NULL,
            metrics_json TEXT NOT NULL,
            explanation_json TEXT NOT NULL,
            feedback_outcome TEXT,
            feedback_note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(lost_id, found_id)
        );

        CREATE TABLE IF NOT EXISTS claims (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
            lost_id TEXT NOT NULL,
            found_id TEXT NOT NULL,
            claimant_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            item_name TEXT NOT NULL,
            status TEXT NOT NULL,
            questions_json TEXT NOT NULL,
            private_reference_json TEXT NOT NULL,
            answers_json TEXT,
            proof_key TEXT,
            evaluation_json TEXT,
            is_suspicious INTEGER NOT NULL DEFAULT 0,
            suspicion_reason TEXT NOT NULL DEFAULT '',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            history_json TEXT NOT NULL,
            UNIQUE(match_id, claimant_id)
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            report_id TEXT NOT NULL,
            dedupe_key TEXT,
            at TEXT NOT NULL,
            read INTEGER NOT NULL DEFAULT 0
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_notif_dedupe ON notifications(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, at DESC);

        CREATE TABLE IF NOT EXISTS recoveries (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            match_id TEXT NOT NULL UNIQUE REFERENCES matches(id) ON DELETE CASCADE,
            claim_id TEXT,
            lost_id TEXT NOT NULL,
            found_id TEXT NOT NULL,
            claimant_id TEXT NOT NULL,
            finder_id TEXT NOT NULL,
            item_name TEXT NOT NULL,
            collection_status TEXT NOT NULL,
            events_json TEXT NOT NULL,
            handover_instructions TEXT,
            handover_code_hash TEXT,
            handover_code_enc TEXT,
            handover_expires_at TEXT,
            handover_attempts INTEGER NOT NULL DEFAULT 0,
            handover_redeemed_at TEXT,
            dispute_status TEXT NOT NULL DEFAULT 'none',
            dispute_reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS workflows (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            owner_user_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            current_step TEXT NOT NULL,
            progress INTEGER NOT NULL,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS agent_executions (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            workflow_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL,
            agent TEXT NOT NULL,
            status TEXT NOT NULL,
            task TEXT NOT NULL,
            started_at TEXT NOT NULL,
            duration_ms INTEGER,
            retry_status TEXT NOT NULL,
            progress INTEGER NOT NULL,
            metadata_json TEXT
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL DEFAULT 'org-default',
            actor_id TEXT NOT NULL,
            action TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            details_json TEXT NOT NULL,
            at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS daily_ai_quotas (
            date_str TEXT NOT NULL,
            scope_key TEXT NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (date_str, scope_key)
        );

        CREATE TABLE IF NOT EXISTS rate_limit_buckets (
            bucket_key TEXT NOT NULL,
            window_slot INTEGER NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            expires_at INTEGER NOT NULL,
            PRIMARY KEY (bucket_key, window_slot)
        );
        """
        with self._lock:
            self._conn.executescript(ddl)
            # Safe additive migrations for pre-existing local DBs
            self._ensure_column("users", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("users", "privacy_consent_version", "TEXT")
            self._ensure_column("users", "privacy_consent_at", "TEXT")
            self._ensure_column("image_analyses", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("reports", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("reports", "fraud_score", "REAL NOT NULL DEFAULT 0")
            self._ensure_column("reports", "is_flagged", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column("reports", "flag_reason", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column("reports", "moderation_status", "TEXT NOT NULL DEFAULT 'clear'")
            self._ensure_column("matches", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("matches", "feedback_outcome", "TEXT")
            self._ensure_column("matches", "feedback_note", "TEXT")
            self._ensure_column("claims", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("claims", "attempt_count", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column("claims", "max_attempts", "INTEGER NOT NULL DEFAULT 3")
            self._ensure_column("notifications", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("recoveries", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("workflows", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("agent_executions", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")
            self._ensure_column("audit_logs", "org_id", "TEXT NOT NULL DEFAULT 'org-default'")

            self._conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_users_org ON users(org_id);
                CREATE INDEX IF NOT EXISTS idx_reports_org_kind_status_cat ON reports(org_id, kind, status, category, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_reports_user ON reports(org_id, user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_reports_dup ON reports(org_id, user_id, kind, name_norm, date);
                CREATE INDEX IF NOT EXISTS idx_matches_users ON matches(org_id, lost_user_id, found_user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_matches_reports ON matches(org_id, lost_id, found_id);
                CREATE INDEX IF NOT EXISTS idx_notif_user_report ON notifications(org_id, user_id, report_id);
                CREATE INDEX IF NOT EXISTS idx_claims_claimant ON claims(org_id, claimant_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_claims_status ON claims(org_id, status, is_suspicious, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_recoveries_users ON recoveries(org_id, claimant_id, finder_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_exec_workflow ON agent_executions(org_id, workflow_id, started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_exec_agent ON agent_executions(org_id, agent, started_at DESC);
                """
            )

    # --- Organizations & Locations ---

    @staticmethod
    def _row_to_org(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        return dict(row) if row else None

    def ensure_organization(self, org: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            existing = self.get_organization(org["id"])
            if existing:
                return existing
            self._conn.execute(
                """
                INSERT INTO organizations (id, slug, name, retention_days, privacy_policy_version, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    org["id"],
                    org["slug"],
                    org["name"],
                    int(org.get("retention_days", 90)),
                    org.get("privacy_policy_version", "2026-12"),
                    org.get("created_at") or utc_iso(),
                ),
            )
            return self.get_organization(org["id"])  # type: ignore[return-value]

    def get_organization(self, org_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
            return self._row_to_org(row)

    def get_organization_by_slug(self, slug: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM organizations WHERE lower(slug) = ?",
                (slug.strip().lower(),),
            ).fetchone()
            return self._row_to_org(row)

    def list_organizations(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM organizations ORDER BY name ASC").fetchall()
            return [dict(r) for r in rows]

    def update_organization(self, org_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = self.get_organization(org_id)
            if not cur:
                raise KeyError(org_id)
            self._conn.execute(
                """
                UPDATE organizations SET name = ?, retention_days = ? WHERE id = ?
                """,
                (
                    updates.get("name", cur["name"]),
                    int(updates.get("retention_days", cur["retention_days"])),
                    org_id,
                ),
            )
            return self.get_organization(org_id)  # type: ignore[return-value]

    @staticmethod
    def _row_to_location(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        d = dict(row)
        d["active"] = bool(d["active"])
        return d

    def create_location(self, loc: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO locations (id, org_id, campus, building, desk_instructions, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    loc["id"],
                    loc["org_id"],
                    loc["campus"],
                    loc.get("building", ""),
                    loc.get("desk_instructions", ""),
                    int(bool(loc.get("active", True))),
                    loc.get("created_at") or utc_iso(),
                ),
            )
            return self.get_location(loc["id"])  # type: ignore[return-value]

    def get_location(self, loc_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM locations WHERE id = ?", (loc_id,)).fetchone()
            return self._row_to_location(row)

    def list_locations(self, org_id: str, active_only: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            if active_only:
                rows = self._conn.execute(
                    "SELECT * FROM locations WHERE org_id = ? AND active = 1 ORDER BY campus ASC, building ASC",
                    (org_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM locations WHERE org_id = ? ORDER BY active DESC, campus ASC, building ASC",
                    (org_id,),
                ).fetchall()
            return [self._row_to_location(r) for r in rows if r]

    def update_location(self, loc_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = self.get_location(loc_id)
            if not cur:
                raise KeyError(loc_id)
            self._conn.execute(
                """
                UPDATE locations SET campus = ?, building = ?, desk_instructions = ?, active = ?
                WHERE id = ?
                """,
                (
                    updates.get("campus", cur["campus"]),
                    updates.get("building", cur["building"]),
                    updates.get("desk_instructions", cur["desk_instructions"]),
                    int(bool(updates.get("active", cur["active"]))),
                    loc_id,
                ),
            )
            return self.get_location(loc_id)  # type: ignore[return-value]

    # --- Users, Consent, Deletion & Sessions ---

    @staticmethod
    def _row_to_user(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return dict(row)

    def get_user(self, user_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(row)

    def get_user_by_email(self, email: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE lower(email) = ?", (email.strip().lower(),)).fetchone()
            return self._row_to_user(row)

    def upsert_user(self, user: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO users (
                    id, org_id, name, email, role, password_hash, auth_provider,
                    privacy_consent_version, privacy_consent_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    org_id = excluded.org_id,
                    name = excluded.name,
                    email = excluded.email,
                    role = excluded.role,
                    password_hash = COALESCE(excluded.password_hash, users.password_hash),
                    auth_provider = excluded.auth_provider,
                    privacy_consent_version = COALESCE(excluded.privacy_consent_version, users.privacy_consent_version),
                    privacy_consent_at = COALESCE(excluded.privacy_consent_at, users.privacy_consent_at)
                """,
                (
                    user["id"],
                    user.get("org_id", "org-default"),
                    user["name"],
                    user["email"].strip().lower(),
                    user["role"],
                    user.get("password_hash"),
                    user.get("auth_provider", "local"),
                    user.get("privacy_consent_version"),
                    user.get("privacy_consent_at"),
                    user.get("created_at") or utc_iso(),
                ),
            )
            return self.get_user(user["id"])  # type: ignore[return-value]

    def update_user_consent(self, user_id: str, version: str, consented_at: str) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                "UPDATE users SET privacy_consent_version = ?, privacy_consent_at = ? WHERE id = ?",
                (version, consented_at, user_id),
            )
            return self.get_user(user_id)  # type: ignore[return-value]

    def export_user_data(self, user_id: str, org_id: str) -> dict[str, Any]:
        with self._lock:
            user = self.get_user(user_id)
            reports, _ = self.list_reports(
                scope="mine",
                org_id=org_id,
                user_id=user_id,
                page=1,
                page_size=500,
                include_archived=True,
                include_flagged=True,
            )
            claims, _ = self.list_claims(org_id=org_id, user_id=user_id, page=1, page_size=500)
            notes, _ = self.list_notifications(user_id=user_id, page=1, page_size=500)
            settings = self.get_settings(user_id)
            return {
                "exportedAt": utc_iso(),
                "account": {
                    "id": user["id"],
                    "orgId": user.get("org_id", org_id),
                    "name": user["name"],
                    "email": user["email"],
                    "role": user["role"],
                    "privacyConsentVersion": user.get("privacy_consent_version"),
                    "privacyConsentAt": user.get("privacy_consent_at"),
                    "createdAt": user.get("created_at"),
                }
                if user
                else None,
                "settings": settings,
                "reports": [
                    {
                        "id": r["id"],
                        "kind": r["kind"],
                        "name": r["name"],
                        "category": r["category"],
                        "campus": r["campus"],
                        "date": r["date"],
                        "status": r["status"],
                        "createdAt": r["created_at"],
                    }
                    for r in reports
                ],
                "claims": [
                    {
                        "id": c["id"],
                        "matchId": c["match_id"],
                        "itemName": c["item_name"],
                        "status": c["status"],
                        "updatedAt": c["updated_at"],
                    }
                    for c in claims
                ],
                "notifications": [
                    {
                        "id": n["id"],
                        "kind": n["kind"],
                        "title": n["title"],
                        "body": n["body"],
                        "at": n["at"],
                        "read": n["read"],
                    }
                    for n in notes
                ],
            }

    def delete_user_account_data(self, user_id: str, org_id: str, deleted_at: str) -> list[str]:
        """Atomically delete or scrub user PII and return orphaned media keys for removal."""
        media_keys: list[str] = []
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                rep_rows = self._conn.execute(
                    "SELECT id, image_key, proof_key FROM reports WHERE user_id = ? AND org_id = ?",
                    (user_id, org_id),
                ).fetchall()
                for rr in rep_rows:
                    if rr["image_key"]:
                        media_keys.append(rr["image_key"])
                    if rr["proof_key"]:
                        media_keys.append(rr["proof_key"])

                claim_rows = self._conn.execute(
                    "SELECT id, proof_key FROM claims WHERE claimant_id = ? AND org_id = ?",
                    (user_id, org_id),
                ).fetchall()
                for cr in claim_rows:
                    if cr["proof_key"]:
                        media_keys.append(cr["proof_key"])

                # Scrub claimant/finder PII from recoveries referencing this user
                self._conn.execute(
                    """
                    UPDATE recoveries SET
                        handover_code_enc = NULL,
                        handover_instructions = 'Account deleted by participant'
                    WHERE org_id = ? AND (claimant_id = ? OR finder_id = ?)
                    """,
                    (org_id, user_id, user_id),
                )
                self._conn.execute(
                    "UPDATE recoveries SET claimant_id = 'deleted-user' WHERE org_id = ? AND claimant_id = ?",
                    (org_id, user_id),
                )
                self._conn.execute(
                    "UPDATE recoveries SET finder_id = 'deleted-user' WHERE org_id = ? AND finder_id = ?",
                    (org_id, user_id),
                )
                self._conn.execute("DELETE FROM idempotency_keys WHERE user_id = ?", (user_id,))
                self._conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
                self._conn.execute("DELETE FROM notifications WHERE user_id = ?", (user_id,))
                self._conn.execute("DELETE FROM claims WHERE claimant_id = ? AND org_id = ?", (user_id, org_id))
                self._conn.execute("DELETE FROM reports WHERE user_id = ? AND org_id = ?", (user_id, org_id))
                self._conn.execute("DELETE FROM image_analyses WHERE user_id = ?", (user_id,))
                self._conn.execute("DELETE FROM user_settings WHERE user_id = ?", (user_id,))
                self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
                self._conn.execute(
                    """
                    INSERT INTO audit_logs (id, org_id, actor_id, action, target_type, target_id, details_json, at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"aud-{uuid.uuid4().hex[:12]}",
                        org_id,
                        "privacy-workflow",
                        "user_account_deleted",
                        "user",
                        "redacted",
                        json.dumps({"media_objects_queued": len(media_keys)}),
                        deleted_at,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return media_keys

    def create_session(self, session: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                (session["token_hash"], session["user_id"], session["expires_at"], session["created_at"]),
            )

    def get_session(self, token_hash: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
            return dict(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def get_settings(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM user_settings WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return {"matchAlerts": True, "recoveryAlerts": True}
            return {
                "matchAlerts": bool(row["match_alerts"]),
                "recoveryAlerts": bool(row["recovery_alerts"]),
            }

    def save_settings(self, user_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO user_settings (user_id, match_alerts, recovery_alerts)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    match_alerts = excluded.match_alerts,
                    recovery_alerts = excluded.recovery_alerts
                """,
                (user_id, int(bool(settings["matchAlerts"])), int(bool(settings["recoveryAlerts"]))),
            )
            return self.get_settings(user_id)

    def get_idempotency(self, user_id: str, endpoint: str, key: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM idempotency_keys WHERE user_id = ? AND endpoint = ? AND idem_key = ?",
                (user_id, endpoint, key),
            ).fetchone()
            return dict(row) if row else None

    def save_idempotency(
        self,
        user_id: str,
        endpoint: str,
        key: str,
        payload_hash: str,
        response_json: str,
        status_code: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO idempotency_keys
                (user_id, endpoint, idem_key, payload_hash, response_json, status_code, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, endpoint, key, payload_hash, response_json, status_code, utc_iso()),
            )

    def get_ai_cache(self, cache_key: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT value_json FROM ai_cache WHERE cache_key = ?", (cache_key,)).fetchone()
            return json.loads(row["value_json"]) if row else None

    def save_ai_cache(self, cache_key: str, value: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO ai_cache (cache_key, value_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET value_json = excluded.value_json
                """,
                (cache_key, json.dumps(value), utc_iso()),
            )

    def create_analysis(self, record: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO image_analyses
                (id, org_id, user_id, status, image_hash, suggestions_json, visual_features_json, message, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["id"],
                    record.get("org_id", "org-default"),
                    record["user_id"],
                    record["status"],
                    record.get("image_hash"),
                    json.dumps(record["suggestions"]) if record.get("suggestions") is not None else None,
                    json.dumps(record["visual_features"]) if record.get("visual_features") is not None else None,
                    record.get("message"),
                    record["created_at"],
                    record["updated_at"],
                ),
            )
            return self.get_analysis(record["id"])  # type: ignore[return-value]

    def update_analysis(self, analysis_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cur = self.get_analysis(analysis_id)
            if not cur:
                raise KeyError(analysis_id)
            suggestions = updates.get("suggestions", cur.get("suggestions"))
            visual_features = updates.get("visual_features", cur.get("visual_features"))
            self._conn.execute(
                """
                UPDATE image_analyses SET
                    status = ?,
                    suggestions_json = ?,
                    visual_features_json = ?,
                    message = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    updates.get("status", cur["status"]),
                    json.dumps(suggestions) if suggestions is not None else None,
                    json.dumps(visual_features) if visual_features is not None else None,
                    updates.get("message", cur.get("message")),
                    updates.get("updated_at", utc_iso()),
                    analysis_id,
                ),
            )
            return self.get_analysis(analysis_id)  # type: ignore[return-value]

    def get_analysis(self, analysis_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM image_analyses WHERE id = ?", (analysis_id,)).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "org_id": row["org_id"],
                "user_id": row["user_id"],
                "status": row["status"],
                "image_hash": row["image_hash"],
                "suggestions": json.loads(row["suggestions_json"]) if row["suggestions_json"] else None,
                "visual_features": json.loads(row["visual_features_json"]) if row["visual_features_json"] else None,
                "message": row["message"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

    @staticmethod
    def _row_to_report(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return {
            "id": row["id"],
            "org_id": row["org_id"],
            "user_id": row["user_id"],
            "kind": row["kind"],
            "name": row["name"],
            "name_norm": row["name_norm"],
            "category": row["category"],
            "brand": row["brand"],
            "colour": row["colour"],
            "description": row["description"],
            "campus": row["campus"],
            "building": row["building"],
            "location": row["location"],
            "date": row["date"],
            "time": row["time"],
            "image_key": row["image_key"],
            "image_hash": row["image_hash"],
            "proof_key": row["proof_key"],
            "private_features": row["private_features"],
            "private_marks": row["private_marks"],
            "visual_features": json.loads(row["visual_features_json"]) if row["visual_features_json"] else None,
            "ai_attributes": json.loads(row["ai_attributes_json"]) if row["ai_attributes_json"] else None,
            "status": row["status"],
            "duplicate_of_id": row["duplicate_of_id"],
            "fraud_score": float(row["fraud_score"]),
            "is_flagged": bool(row["is_flagged"]),
            "flag_reason": row["flag_reason"],
            "moderation_status": row["moderation_status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "timeline": json.loads(row["timeline_json"]),
        }

    def create_report(self, report: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO reports (
                    id, org_id, user_id, kind, name, name_norm, category, brand, colour,
                    description, campus, building, location, date, time,
                    image_key, image_hash, proof_key, private_features, private_marks,
                    visual_features_json, ai_attributes_json, status, duplicate_of_id,
                    fraud_score, is_flagged, flag_reason, moderation_status,
                    created_at, updated_at, timeline_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report["id"],
                    report.get("org_id", "org-default"),
                    report["user_id"],
                    report["kind"],
                    report["name"],
                    report["name_norm"],
                    report["category"],
                    report["brand"],
                    report["colour"],
                    report["description"],
                    report["campus"],
                    report["building"],
                    report["location"],
                    report["date"],
                    report["time"],
                    report.get("image_key"),
                    report.get("image_hash"),
                    report.get("proof_key"),
                    report.get("private_features", ""),
                    report.get("private_marks", ""),
                    json.dumps(report["visual_features"]) if report.get("visual_features") is not None else None,
                    json.dumps(report["ai_attributes"]) if report.get("ai_attributes") is not None else None,
                    report["status"],
                    report.get("duplicate_of_id"),
                    float(report.get("fraud_score", 0.0)),
                    int(bool(report.get("is_flagged", False))),
                    report.get("flag_reason", ""),
                    report.get("moderation_status", "clear"),
                    report["created_at"],
                    report["updated_at"],
                    json.dumps(report.get("timeline", [])),
                ),
            )
            return self.get_report(report["id"])  # type: ignore[return-value]

    def get_report(self, report_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            return self._row_to_report(row)

    def update_report(
        self,
        report_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.get_report(report_id)
                if not cur:
                    raise KeyError(report_id)
                if expected_updated_at is not None and cur["updated_at"] != expected_updated_at:
                    raise ConflictError("Report changed. Refresh and retry.")
                new_updated = updates.get("updated_at", utc_iso())
                timeline = updates.get("timeline", cur["timeline"])
                visual = updates.get("visual_features", cur.get("visual_features"))
                ai_attr = updates.get("ai_attributes", cur.get("ai_attributes"))
                self._conn.execute(
                    """
                    UPDATE reports SET
                        status = ?,
                        is_flagged = ?,
                        flag_reason = ?,
                        moderation_status = ?,
                        timeline_json = ?,
                        visual_features_json = ?,
                        ai_attributes_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        updates.get("status", cur["status"]),
                        int(bool(updates.get("is_flagged", cur.get("is_flagged", False)))),
                        updates.get("flag_reason", cur.get("flag_reason", "")),
                        updates.get("moderation_status", cur.get("moderation_status", "clear")),
                        json.dumps(timeline),
                        json.dumps(visual) if visual is not None else None,
                        json.dumps(ai_attr) if ai_attr is not None else None,
                        new_updated,
                        report_id,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_report(report_id)  # type: ignore[return-value]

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
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("org_id = ?")
            params.append(org_id)
        if scope == "mine":
            clauses.append("user_id = ?")
            params.append(user_id)
        else:
            if not include_archived:
                clauses.append("status != 'archived'")
            if not include_flagged:
                clauses.append("is_flagged = 0 AND moderation_status != 'removed'")
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        if category:
            clauses.append("category = ?")
            params.append(category)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if q:
            like = f"%{q.strip().lower()}%"
            clauses.append(
                "(lower(name) LIKE ? OR lower(campus) LIKE ? OR lower(building) LIKE ? OR lower(location) LIKE ? OR lower(id) LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = max(0, (page - 1) * page_size)
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM reports {where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM reports {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            return [self._row_to_report(r) for r in rows if r], int(total)

    def list_match_candidates(
        self,
        *,
        org_id: str,
        target_kind: str,
        category: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM reports
                WHERE org_id = ?
                  AND kind = ?
                  AND status IN ('open', 'matched')
                  AND is_flagged = 0
                  AND moderation_status != 'removed'
                  AND (category = ? OR category = 'Other' OR ? = 'Other')
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (org_id, target_kind, category, category, limit),
            ).fetchall()
            return [self._row_to_report(r) for r in rows if r]

    def find_user_duplicate_reports(
        self,
        org_id: str,
        user_id: str,
        kind: str,
        name_norm: str,
        date: str,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM reports
                WHERE org_id = ? AND user_id = ? AND kind = ? AND name_norm = ? AND date = ? AND status != 'archived'
                ORDER BY created_at DESC LIMIT 5
                """,
                (org_id, user_id, kind, name_norm, date),
            ).fetchall()
            return [self._row_to_report(r) for r in rows if r]

    @staticmethod
    def _row_to_match(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return {
            "id": row["id"],
            "org_id": row["org_id"],
            "lost_id": row["lost_id"],
            "found_id": row["found_id"],
            "lost_user_id": row["lost_user_id"],
            "found_user_id": row["found_user_id"],
            "category": row["category"],
            "score": float(row["score"]),
            "strength": row["strength"],
            "status": row["status"],
            "metrics": json.loads(row["metrics_json"]),
            "explanation": json.loads(row["explanation_json"]),
            "feedback_outcome": row["feedback_outcome"] if "feedback_outcome" in row.keys() else None,
            "feedback_note": row["feedback_note"] if "feedback_note" in row.keys() else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def upsert_match(self, match: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO matches (
                    id, org_id, lost_id, found_id, lost_user_id, found_user_id, category,
                    score, strength, status, metrics_json, explanation_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(lost_id, found_id) DO UPDATE SET
                    score = excluded.score,
                    strength = excluded.strength,
                    metrics_json = excluded.metrics_json,
                    explanation_json = excluded.explanation_json,
                    updated_at = excluded.updated_at
                """,
                (
                    match["id"],
                    match.get("org_id", "org-default"),
                    match["lost_id"],
                    match["found_id"],
                    match["lost_user_id"],
                    match["found_user_id"],
                    match["category"],
                    match["score"],
                    match["strength"],
                    match["status"],
                    json.dumps(match["metrics"]),
                    json.dumps(match["explanation"]),
                    match["created_at"],
                    match["updated_at"],
                ),
            )
            row = self._conn.execute(
                "SELECT * FROM matches WHERE lost_id = ? AND found_id = ?",
                (match["lost_id"], match["found_id"]),
            ).fetchone()
            return self._row_to_match(row)  # type: ignore[return-value]

    def get_match(self, match_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
            return self._row_to_match(row)

    def update_match(
        self,
        match_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.get_match(match_id)
                if not cur:
                    raise KeyError(match_id)
                if expected_updated_at is not None and cur["updated_at"] != expected_updated_at:
                    raise ConflictError("Match changed. Refresh and retry.")
                self._conn.execute(
                    "UPDATE matches SET status = ?, feedback_outcome = ?, feedback_note = ?, updated_at = ? WHERE id = ?",
                    (
                        updates.get("status", cur["status"]),
                        updates.get("feedback_outcome", cur.get("feedback_outcome")),
                        updates.get("feedback_note", cur.get("feedback_note")),
                        updates.get("updated_at", utc_iso()),
                        match_id,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_match(match_id)  # type: ignore[return-value]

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
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("m.org_id = ?")
            params.append(org_id)
        if user_id is not None:
            clauses.append("(m.lost_user_id = ? OR m.found_user_id = ?)")
            params.extend([user_id, user_id])
        if strength:
            clauses.append("m.strength = ?")
            params.append(strength)
        if category:
            clauses.append("m.category = ?")
            params.append(category)
        if status:
            clauses.append("m.status = ?")
            params.append(status)
        if date:
            clauses.append("substr(m.created_at, 1, 10) = ?")
            params.append(date)
        if q:
            like = f"%{q.strip().lower()}%"
            clauses.append("(lower(m.id) LIKE ? OR lower(l.name) LIKE ? OR lower(f.name) LIKE ?)")
            params.extend([like, like, like])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = max(0, (page - 1) * page_size)
        with self._lock:
            total = self._conn.execute(
                f"""
                SELECT COUNT(*) FROM matches m
                JOIN reports l ON l.id = m.lost_id
                JOIN reports f ON f.id = m.found_id
                {where_sql}
                """,
                params,
            ).fetchone()[0]
            rows = self._conn.execute(
                f"""
                SELECT m.* FROM matches m
                JOIN reports l ON l.id = m.lost_id
                JOIN reports f ON f.id = m.found_id
                {where_sql}
                ORDER BY m.score DESC, m.created_at DESC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
            return [self._row_to_match(r) for r in rows if r], int(total)

    @staticmethod
    def _row_to_claim(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return {
            "id": row["id"],
            "org_id": row["org_id"],
            "match_id": row["match_id"],
            "lost_id": row["lost_id"],
            "found_id": row["found_id"],
            "claimant_id": row["claimant_id"],
            "item_name": row["item_name"],
            "status": row["status"],
            "questions": json.loads(row["questions_json"]),
            "private_reference": json.loads(row["private_reference_json"]),
            "answers": json.loads(row["answers_json"]) if row["answers_json"] else None,
            "proof_key": row["proof_key"],
            "evaluation": json.loads(row["evaluation_json"]) if row["evaluation_json"] else None,
            "is_suspicious": bool(row["is_suspicious"]),
            "suspicion_reason": row["suspicion_reason"],
            "attempt_count": int(row["attempt_count"]) if "attempt_count" in row.keys() else 0,
            "max_attempts": int(row["max_attempts"]) if "max_attempts" in row.keys() else 3,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "history": json.loads(row["history_json"]),
        }

    def create_or_get_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM claims WHERE match_id = ? AND claimant_id = ?",
                (claim["match_id"], claim["claimant_id"]),
            ).fetchone()
            if row:
                return self._row_to_claim(row)  # type: ignore[return-value]
            self._conn.execute(
                """
                INSERT INTO claims (
                    id, org_id, match_id, lost_id, found_id, claimant_id, item_name,
                    status, questions_json, private_reference_json, answers_json,
                    proof_key, evaluation_json, is_suspicious, suspicion_reason,
                    created_at, updated_at, history_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    claim["id"],
                    claim.get("org_id", "org-default"),
                    claim["match_id"],
                    claim["lost_id"],
                    claim["found_id"],
                    claim["claimant_id"],
                    claim["item_name"],
                    claim["status"],
                    json.dumps(claim["questions"]),
                    json.dumps(claim["private_reference"]),
                    None,
                    None,
                    None,
                    int(bool(claim.get("is_suspicious", False))),
                    claim.get("suspicion_reason", ""),
                    claim["created_at"],
                    claim["updated_at"],
                    json.dumps(claim.get("history", [])),
                ),
            )
            return self.get_claim(claim["id"])  # type: ignore[return-value]

    def get_claim(self, claim_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
            return self._row_to_claim(row)

    def update_claim(
        self,
        claim_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
        allowed_statuses: Optional[tuple[str, ...]] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.get_claim(claim_id)
                if not cur:
                    raise KeyError(claim_id)
                if expected_updated_at is not None and cur["updated_at"] != expected_updated_at:
                    raise ConflictError("Claim changed. Refresh and retry.")
                if allowed_statuses is not None and cur["status"] not in allowed_statuses:
                    raise ConflictError(f"Invalid transition from status '{cur['status']}'.")
                self._conn.execute(
                    """
                    UPDATE claims SET
                        status = ?,
                        questions_json = ?,
                        answers_json = ?,
                        proof_key = ?,
                        evaluation_json = ?,
                        is_suspicious = ?,
                        suspicion_reason = ?,
                        attempt_count = ?,
                        max_attempts = ?,
                        updated_at = ?,
                        history_json = ?
                    WHERE id = ?
                    """,
                    (
                        updates.get("status", cur["status"]),
                        json.dumps(updates.get("questions", cur["questions"])),
                        json.dumps(updates["answers"]) if "answers" in updates and updates["answers"] is not None else (
                            json.dumps(cur["answers"]) if cur["answers"] is not None else None
                        ),
                        updates.get("proof_key", cur.get("proof_key")),
                        json.dumps(updates["evaluation"]) if "evaluation" in updates and updates["evaluation"] is not None else (
                            json.dumps(cur["evaluation"]) if cur.get("evaluation") is not None else None
                        ),
                        int(bool(updates.get("is_suspicious", cur["is_suspicious"]))),
                        updates.get("suspicion_reason", cur["suspicion_reason"]),
                        int(updates.get("attempt_count", cur.get("attempt_count", 0))),
                        int(updates.get("max_attempts", cur.get("max_attempts", 3))),
                        updates.get("updated_at", utc_iso()),
                        json.dumps(updates.get("history", cur["history"])),
                        claim_id,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_claim(claim_id)  # type: ignore[return-value]

    def approve_claim_atomic(
        self,
        claim_id: str,
        expected_updated_at: str,
        approved_at: str,
        reviewer_id: str,
        recovery: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.get_claim(claim_id)
                if not cur:
                    raise KeyError(claim_id)
                if cur["updated_at"] != expected_updated_at:
                    raise ConflictError("Claim record changed. Refresh and retry.")
                if cur["status"] not in ("submitted", "under_review"):
                    raise ConflictError(f"Claim cannot be approved from status '{cur['status']}'.")

                existing_approved = self._conn.execute(
                    "SELECT id FROM claims WHERE (found_id = ? OR lost_id = ?) AND status = 'approved' AND id != ?",
                    (cur["found_id"], cur["lost_id"], claim_id),
                ).fetchone()
                if existing_approved:
                    raise ConflictError("Another claim for this item has already been approved.")

                history = list(cur["history"])
                history.append({"label": f"Claim approved by reviewer {reviewer_id}", "at": approved_at})

                self._conn.execute(
                    "UPDATE claims SET status = 'approved', is_suspicious = 0, updated_at = ?, history_json = ? WHERE id = ?",
                    (approved_at, json.dumps(history), claim_id),
                )

                competing = self._conn.execute(
                    "SELECT id, claimant_id, history_json FROM claims WHERE found_id = ? AND id != ? AND status IN ('pending', 'needs_more_info', 'submitted', 'under_review')",
                    (cur["found_id"], claim_id),
                ).fetchall()
                rejected_claimants: list[str] = []
                for comp in competing:
                    comp_hist = json.loads(comp["history_json"])
                    comp_hist.append({"label": "Closed: another verified claim approved", "at": approved_at})
                    self._conn.execute(
                        "UPDATE claims SET status = 'rejected', updated_at = ?, history_json = ? WHERE id = ?",
                        (approved_at, json.dumps(comp_hist), comp["id"]),
                    )
                    rejected_claimants.append(comp["claimant_id"])

                self._conn.execute(
                    "UPDATE matches SET status = 'closed', updated_at = ? WHERE id = ?",
                    (approved_at, cur["match_id"]),
                )
                for rep_id in (cur["lost_id"], cur["found_id"]):
                    rep = self.get_report(rep_id)
                    if rep:
                        tl = list(rep["timeline"])
                        tl.append({"label": "Ownership approved · Handover ready", "at": approved_at})
                        self._conn.execute(
                            "UPDATE reports SET status = 'recovery_pending', timeline_json = ?, updated_at = ? WHERE id = ?",
                            (json.dumps(tl), approved_at, rep_id),
                        )

                existing_rec = self._conn.execute(
                    "SELECT id FROM recoveries WHERE match_id = ?",
                    (recovery["match_id"],),
                ).fetchone()
                if existing_rec:
                    self._conn.execute(
                        """
                        UPDATE recoveries SET
                            claim_id = ?, claimant_id = ?, collection_status = ?, events_json = ?,
                            handover_instructions = ?, handover_code_hash = ?, handover_code_enc = ?,
                            handover_expires_at = ?, handover_attempts = 0, handover_redeemed_at = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            claim_id,
                            recovery["claimant_id"],
                            recovery["collection_status"],
                            json.dumps(recovery["events"]),
                            recovery["handover_instructions"],
                            recovery["handover_code_hash"],
                            recovery["handover_code_enc"],
                            recovery["handover_expires_at"],
                            approved_at,
                            existing_rec["id"],
                        ),
                    )
                    rec_id = existing_rec["id"]
                else:
                    rec_id = recovery["id"]
                    self._conn.execute(
                        """
                        INSERT INTO recoveries (
                            id, org_id, match_id, claim_id, lost_id, found_id, claimant_id, finder_id,
                            item_name, collection_status, events_json, handover_instructions,
                            handover_code_hash, handover_code_enc, handover_expires_at,
                            handover_attempts, handover_redeemed_at, dispute_status, dispute_reason,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, 'none', '', ?, ?)
                        """,
                        (
                            rec_id,
                            recovery.get("org_id", cur.get("org_id", "org-default")),
                            recovery["match_id"],
                            claim_id,
                            recovery["lost_id"],
                            recovery["found_id"],
                            recovery["claimant_id"],
                            recovery["finder_id"],
                            recovery["item_name"],
                            recovery["collection_status"],
                            json.dumps(recovery["events"]),
                            recovery["handover_instructions"],
                            recovery["handover_code_hash"],
                            recovery["handover_code_enc"],
                            recovery["handover_expires_at"],
                            recovery["created_at"],
                            approved_at,
                        ),
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return (
                self.get_claim(claim_id),  # type: ignore[return-value]
                self.get_recovery(rec_id),  # type: ignore[return-value]
                rejected_claimants,
            )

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
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("org_id = ?")
            params.append(org_id)
        if user_id is not None:
            clauses.append("claimant_id = ?")
            params.append(user_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if suspicious_only:
            clauses.append("is_suspicious = 1")
        if q:
            like = f"%{q.strip().lower()}%"
            clauses.append("(lower(item_name) LIKE ? OR lower(id) LIKE ?)")
            params.extend([like, like])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = max(0, (page - 1) * page_size)
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM claims {where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM claims {where_sql} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            return [self._row_to_claim(r) for r in rows if r], int(total)

    @staticmethod
    def _row_to_notification(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return {
            "id": row["id"],
            "org_id": row["org_id"],
            "user_id": row["user_id"],
            "kind": row["kind"],
            "title": row["title"],
            "body": row["body"],
            "report_id": row["report_id"],
            "dedupe_key": row["dedupe_key"],
            "at": row["at"],
            "read": bool(row["read"]),
        }

    def create_notification(self, notification: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if notification.get("dedupe_key"):
                existing = self._conn.execute(
                    "SELECT * FROM notifications WHERE user_id = ? AND dedupe_key = ?",
                    (notification["user_id"], notification["dedupe_key"]),
                ).fetchone()
                if existing:
                    return self._row_to_notification(existing)  # type: ignore[return-value]
            self._conn.execute(
                """
                INSERT INTO notifications (id, org_id, user_id, kind, title, body, report_id, dedupe_key, at, read)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    notification["id"],
                    notification.get("org_id", "org-default"),
                    notification["user_id"],
                    notification["kind"],
                    notification["title"],
                    notification["body"],
                    notification["report_id"],
                    notification.get("dedupe_key"),
                    notification["at"],
                    int(bool(notification.get("read", False))),
                ),
            )
            return self.get_notification(notification["id"])  # type: ignore[return-value]

    def get_notification(self, notification_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
            return self._row_to_notification(row)

    def update_notification(self, notification_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                "UPDATE notifications SET read = ? WHERE id = ?",
                (int(bool(updates["read"])), notification_id),
            )
            return self.get_notification(notification_id)  # type: ignore[return-value]

    def list_notifications(
        self,
        *,
        user_id: str,
        read: Optional[bool] = None,
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if read is not None:
            clauses.append("read = ?")
            params.append(int(read))
        where_sql = "WHERE " + " AND ".join(clauses)
        offset = max(0, (page - 1) * page_size)
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM notifications {where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM notifications {where_sql} ORDER BY at DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            return [self._row_to_notification(r) for r in rows if r], int(total)

    def count_unread_notifications(self, user_id: str) -> int:
        with self._lock:
            val = self._conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read = 0",
                (user_id,),
            ).fetchone()[0]
            return int(val)

    @staticmethod
    def _row_to_recovery(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return {
            "id": row["id"],
            "org_id": row["org_id"],
            "match_id": row["match_id"],
            "claim_id": row["claim_id"],
            "lost_id": row["lost_id"],
            "found_id": row["found_id"],
            "claimant_id": row["claimant_id"],
            "finder_id": row["finder_id"],
            "item_name": row["item_name"],
            "collection_status": row["collection_status"],
            "events": json.loads(row["events_json"]),
            "handover_instructions": row["handover_instructions"],
            "handover_code_hash": row["handover_code_hash"],
            "handover_code_enc": row["handover_code_enc"],
            "handover_expires_at": row["handover_expires_at"],
            "handover_attempts": int(row["handover_attempts"]),
            "handover_redeemed_at": row["handover_redeemed_at"],
            "dispute_status": row["dispute_status"],
            "dispute_reason": row["dispute_reason"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_recovery(self, recovery: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            existing = self.get_recovery_by_match(recovery["match_id"])
            if existing:
                return existing
            self._conn.execute(
                """
                INSERT INTO recoveries (
                    id, org_id, match_id, claim_id, lost_id, found_id, claimant_id, finder_id,
                    item_name, collection_status, events_json, handover_instructions,
                    handover_code_hash, handover_code_enc, handover_expires_at,
                    handover_attempts, handover_redeemed_at, dispute_status, dispute_reason,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    recovery["id"],
                    recovery.get("org_id", "org-default"),
                    recovery["match_id"],
                    recovery.get("claim_id"),
                    recovery["lost_id"],
                    recovery["found_id"],
                    recovery["claimant_id"],
                    recovery["finder_id"],
                    recovery["item_name"],
                    recovery["collection_status"],
                    json.dumps(recovery.get("events", [])),
                    recovery.get("handover_instructions"),
                    recovery.get("handover_code_hash"),
                    recovery.get("handover_code_enc"),
                    recovery.get("handover_expires_at"),
                    int(recovery.get("handover_attempts", 0)),
                    recovery.get("handover_redeemed_at"),
                    recovery.get("dispute_status", "none"),
                    recovery.get("dispute_reason", ""),
                    recovery["created_at"],
                    recovery["updated_at"],
                ),
            )
            return self.get_recovery(recovery["id"])  # type: ignore[return-value]

    def get_recovery(self, recovery_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM recoveries WHERE id = ?", (recovery_id,)).fetchone()
            return self._row_to_recovery(row)

    def get_recovery_by_match(self, match_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM recoveries WHERE match_id = ?", (match_id,)).fetchone()
            return self._row_to_recovery(row)

    def update_recovery(
        self,
        recovery_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.get_recovery(recovery_id)
                if not cur:
                    raise KeyError(recovery_id)
                if expected_updated_at is not None and cur["updated_at"] != expected_updated_at:
                    raise ConflictError("Recovery record changed. Refresh and retry.")
                self._conn.execute(
                    """
                    UPDATE recoveries SET
                        collection_status = ?,
                        events_json = ?,
                        handover_instructions = ?,
                        handover_code_hash = ?,
                        handover_code_enc = ?,
                        handover_expires_at = ?,
                        handover_attempts = ?,
                        handover_redeemed_at = ?,
                        dispute_status = ?,
                        dispute_reason = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        updates.get("collection_status", cur["collection_status"]),
                        json.dumps(updates.get("events", cur["events"])),
                        updates.get("handover_instructions", cur.get("handover_instructions")),
                        updates.get("handover_code_hash", cur.get("handover_code_hash")),
                        updates.get("handover_code_enc", cur.get("handover_code_enc")),
                        updates.get("handover_expires_at", cur.get("handover_expires_at")),
                        int(updates.get("handover_attempts", cur.get("handover_attempts", 0))),
                        updates.get("handover_redeemed_at", cur.get("handover_redeemed_at")),
                        updates.get("dispute_status", cur.get("dispute_status", "none")),
                        updates.get("dispute_reason", cur.get("dispute_reason", "")),
                        updates.get("updated_at", utc_iso()),
                        recovery_id,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_recovery(recovery_id)  # type: ignore[return-value]

    def redeem_handover_atomic(
        self,
        recovery_id: str,
        redeemed_at: str,
        redeemer_id: str,
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.get_recovery(recovery_id)
                if not cur:
                    raise KeyError(recovery_id)
                if expected_updated_at is not None and cur["updated_at"] != expected_updated_at:
                    raise ConflictError("Recovery record changed. Refresh and retry.")
                if cur["handover_redeemed_at"] is not None or cur["collection_status"] == "Item returned":
                    raise ConflictError("Handover code has already been redeemed.")
                if cur["collection_status"] != "Handover ready":
                    raise ConflictError("Recovery is not in a handover-ready state.")

                events = list(cur["events"])
                if not any(e.get("label") == "Item returned" for e in events):
                    events.append({"label": "Item returned", "at": redeemed_at})

                self._conn.execute(
                    """
                    UPDATE recoveries SET
                        collection_status = 'Item returned',
                        events_json = ?,
                        handover_code_enc = NULL,
                        handover_redeemed_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(events), redeemed_at, redeemed_at, recovery_id),
                )
                for rep_id in (cur["lost_id"], cur["found_id"]):
                    rep = self.get_report(rep_id)
                    if rep:
                        tl = list(rep["timeline"])
                        tl.append({"label": f"Item returned · Verified by {redeemer_id}", "at": redeemed_at})
                        self._conn.execute(
                            "UPDATE reports SET status = 'returned', timeline_json = ?, updated_at = ? WHERE id = ?",
                            (json.dumps(tl), redeemed_at, rep_id),
                        )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            return self.get_recovery(recovery_id)  # type: ignore[return-value]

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
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("org_id = ?")
            params.append(org_id)
        if user_id is not None:
            clauses.append("(claimant_id = ? OR finder_id = ?)")
            params.extend([user_id, user_id])
        if status:
            clauses.append("collection_status = ?")
            params.append(status)
        if dispute_only:
            clauses.append("dispute_status != 'none'")
        if dispute_status:
            clauses.append("dispute_status = ?")
            params.append(dispute_status)
        if q:
            like = f"%{q.strip().lower()}%"
            clauses.append("(lower(item_name) LIKE ? OR lower(id) LIKE ?)")
            params.extend([like, like])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = max(0, (page - 1) * page_size)
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM recoveries {where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM recoveries {where_sql} ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            return [self._row_to_recovery(r) for r in rows if r], int(total)

    def upsert_workflow(self, workflow: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO workflows (id, org_id, owner_user_id, kind, status, current_step, progress, error_message, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    current_step = excluded.current_step,
                    progress = excluded.progress,
                    error_message = excluded.error_message,
                    updated_at = excluded.updated_at
                """,
                (
                    workflow["id"],
                    workflow.get("org_id", "org-default"),
                    workflow["owner_user_id"],
                    workflow["kind"],
                    workflow["status"],
                    workflow["current_step"],
                    int(workflow["progress"]),
                    workflow.get("error_message"),
                    workflow["created_at"],
                    workflow["updated_at"],
                ),
            )
            return self.get_workflow(workflow["id"])  # type: ignore[return-value]

    def get_workflow(self, workflow_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
            return dict(row) if row else None

    @staticmethod
    def _row_to_execution(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
        if not row:
            return None
        return {
            "id": row["id"],
            "org_id": row["org_id"],
            "workflow_id": row["workflow_id"],
            "owner_user_id": row["owner_user_id"],
            "agent": row["agent"],
            "status": row["status"],
            "task": row["task"],
            "started_at": row["started_at"],
            "duration_ms": row["duration_ms"],
            "retry_status": row["retry_status"],
            "progress": int(row["progress"]),
            "metadata": json.loads(row["metadata_json"]) if row["metadata_json"] else {},
        }

    def create_execution(self, execution: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO agent_executions (
                    id, org_id, workflow_id, owner_user_id, agent, status, task,
                    started_at, duration_ms, retry_status, progress, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    execution["id"],
                    execution.get("org_id", "org-default"),
                    execution["workflow_id"],
                    execution["owner_user_id"],
                    execution["agent"],
                    execution["status"],
                    execution["task"],
                    execution["started_at"],
                    execution.get("duration_ms"),
                    execution.get("retry_status", "No retry"),
                    int(execution.get("progress", 0)),
                    json.dumps(execution.get("metadata", {})),
                ),
            )
            row = self._conn.execute("SELECT * FROM agent_executions WHERE id = ?", (execution["id"],)).fetchone()
            return self._row_to_execution(row)  # type: ignore[return-value]

    def update_execution(self, execution_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM agent_executions WHERE id = ?", (execution_id,)).fetchone()
            if not row:
                raise KeyError(execution_id)
            cur = self._row_to_execution(row)
            assert cur is not None
            self._conn.execute(
                """
                UPDATE agent_executions SET
                    status = ?,
                    task = ?,
                    duration_ms = ?,
                    retry_status = ?,
                    progress = ?,
                    metadata_json = ?
                WHERE id = ?
                """,
                (
                    updates.get("status", cur["status"]),
                    updates.get("task", cur["task"]),
                    updates.get("duration_ms", cur.get("duration_ms")),
                    updates.get("retry_status", cur["retry_status"]),
                    int(updates.get("progress", cur["progress"])),
                    json.dumps(updates.get("metadata", cur.get("metadata", {}))),
                    execution_id,
                ),
            )
            updated = self._conn.execute("SELECT * FROM agent_executions WHERE id = ?", (execution_id,)).fetchone()
            return self._row_to_execution(updated)  # type: ignore[return-value]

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
    ) -> tuple[list[dict[str, Any]], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("org_id = ?")
            params.append(org_id)
        if user_id is not None:
            clauses.append("owner_user_id = ?")
            params.append(user_id)
        if agent:
            clauses.append("agent = ?")
            params.append(agent)
        if workflow_id:
            clauses.append("workflow_id = ?")
            params.append(workflow_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if q:
            like = f"%{q.strip().lower()}%"
            clauses.append("(lower(task) LIKE ? OR lower(id) LIKE ? OR lower(workflow_id) LIKE ?)")
            params.extend([like, like, like])
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        offset = max(0, (page - 1) * page_size)
        with self._lock:
            total = self._conn.execute(f"SELECT COUNT(*) FROM agent_executions {where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM agent_executions {where_sql} ORDER BY started_at DESC, rowid DESC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
            return [self._row_to_execution(r) for r in rows if r], int(total)

    def list_workflow_ids(self, org_id: Optional[str] = None, user_id: Optional[str] = None) -> list[str]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("org_id = ?")
            params.append(org_id)
        if user_id is not None:
            clauses.append("owner_user_id = ?")
            params.append(user_id)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT DISTINCT workflow_id FROM agent_executions {where_sql} ORDER BY started_at DESC LIMIT 50",
                params,
            ).fetchall()
            return [r["workflow_id"] for r in rows]

    def summarize_executions(
        self,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        workflow_id: str = "",
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if org_id is not None:
            clauses.append("org_id = ?")
            params.append(org_id)
        if user_id is not None:
            clauses.append("owner_user_id = ?")
            params.append(user_id)
        if workflow_id:
            clauses.append("workflow_id = ?")
            params.append(workflow_id)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM agent_executions {where_sql} ORDER BY started_at DESC, rowid DESC",
                params,
            ).fetchall()
            return [self._row_to_execution(r) for r in rows if r]

    def append_audit_log(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO audit_logs (id, org_id, actor_id, action, target_type, target_id, details_json, at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["id"],
                    entry.get("org_id", "org-default"),
                    entry["actor_id"],
                    entry["action"],
                    entry["target_type"],
                    entry["target_id"],
                    json.dumps(entry.get("details", {})),
                    entry["at"],
                ),
            )

    def get_user_dashboard_counts(self, org_id: str, user_id: str) -> dict[str, int]:
        with self._lock:
            active_reports = self._conn.execute(
                "SELECT COUNT(*) FROM reports WHERE org_id = ? AND user_id = ? AND status IN ('open', 'matched', 'recovery_pending', 'under_moderation')",
                (org_id, user_id),
            ).fetchone()[0]
            potential_matches = self._conn.execute(
                "SELECT COUNT(*) FROM matches WHERE org_id = ? AND (lost_user_id = ? OR found_user_id = ?) AND status != 'closed'",
                (org_id, user_id, user_id),
            ).fetchone()[0]
            pending_verification = self._conn.execute(
                "SELECT COUNT(*) FROM claims WHERE org_id = ? AND claimant_id = ? AND status IN ('pending', 'needs_more_info', 'submitted', 'under_review')",
                (org_id, user_id),
            ).fetchone()[0]
            recovered_items = self._conn.execute(
                "SELECT COUNT(*) FROM recoveries WHERE org_id = ? AND (claimant_id = ? OR finder_id = ?) AND collection_status = 'Item returned'",
                (org_id, user_id, user_id),
            ).fetchone()[0]
            return {
                "activeReports": int(active_reports),
                "potentialMatches": int(potential_matches),
                "pendingVerification": int(pending_verification),
                "recoveredItems": int(recovered_items),
            }

    def get_admin_statistics(self, org_id: str) -> dict[str, Any]:
        with self._lock:
            reports_count = self._conn.execute("SELECT COUNT(*) FROM reports WHERE org_id = ?", (org_id,)).fetchone()[0]
            open_claims = self._conn.execute(
                "SELECT COUNT(*) FROM claims WHERE org_id = ? AND status IN ('pending', 'needs_more_info', 'submitted', 'under_review')",
                (org_id,),
            ).fetchone()[0]
            awaiting_recovery = self._conn.execute(
                "SELECT COUNT(*) FROM recoveries WHERE org_id = ? AND collection_status != 'Item returned'",
                (org_id,),
            ).fetchone()[0]
            returned_recs = self._conn.execute(
                "SELECT r.created_at, r.handover_redeemed_at, rep.created_at as lost_created_at FROM recoveries r LEFT JOIN reports rep ON rep.id = r.lost_id WHERE r.org_id = ? AND r.collection_status = 'Item returned'",
                (org_id,),
            ).fetchall()
            total_recs = self._conn.execute(
                "SELECT COUNT(*) FROM recoveries WHERE org_id = ?",
                (org_id,),
            ).fetchone()[0]
            disputes = self._conn.execute(
                "SELECT COUNT(*) FROM recoveries WHERE org_id = ? AND dispute_status != 'none'",
                (org_id,),
            ).fetchone()[0]
            cat_rows = self._conn.execute(
                "SELECT category, COUNT(*) as cnt FROM reports WHERE org_id = ? GROUP BY category ORDER BY cnt DESC, category ASC",
                (org_id,),
            ).fetchall()
            total_matches = self._conn.execute("SELECT COUNT(*) FROM matches WHERE org_id = ?", (org_id,)).fetchone()[0]
            accepted_matches = self._conn.execute(
                "SELECT COUNT(DISTINCT match_id) FROM claims WHERE org_id = ? AND status IN ('submitted', 'under_review', 'approved', 'needs_more_info')",
                (org_id,),
            ).fetchone()[0]
            avg_ms_row = self._conn.execute(
                "SELECT AVG(duration_ms) as avg_ms FROM agent_executions WHERE org_id = ? AND duration_ms IS NOT NULL",
                (org_id,),
            ).fetchone()
            heat_rows = self._conn.execute(
                """
                SELECT campus, COALESCE(NULLIF(building, ''), 'General') as bld,
                    COUNT(*) as total_reports,
                    SUM(CASE WHEN kind = 'lost' THEN 1 ELSE 0 END) as lost_cnt,
                    SUM(CASE WHEN kind = 'found' THEN 1 ELSE 0 END) as found_cnt,
                    SUM(CASE WHEN status = 'returned' THEN 1 ELSE 0 END) as ret_cnt
                FROM reports
                WHERE org_id = ? AND status != 'archived'
                GROUP BY campus, bld
                ORDER BY total_reports DESC, campus ASC
                LIMIT 12
                """,
                (org_id,),
            ).fetchall()

            durations_h: list[float] = []
            for rr in returned_recs:
                start_s = rr["lost_created_at"] or rr["created_at"]
                end_s = rr["handover_redeemed_at"]
                if start_s and end_s:
                    try:
                        t0 = datetime.fromisoformat(start_s.replace("Z", "+00:00"))
                        t1 = datetime.fromisoformat(end_s.replace("Z", "+00:00"))
                        durations_h.append(max(0.0, (t1 - t0).total_seconds() / 3600.0))
                    except Exception:
                        pass

            recovery_rate = round((len(returned_recs) / total_recs) * 100.0, 1) if total_recs else 0.0
            avg_recovery_hours = round(sum(durations_h) / len(durations_h), 2) if durations_h else None
            match_acceptance_rate = round((accepted_matches / total_matches) * 100.0, 1) if total_matches else 0.0
            avg_agent_ms = int(round(avg_ms_row["avg_ms"])) if avg_ms_row and avg_ms_row["avg_ms"] is not None else None

            return {
                "reports": int(reports_count),
                "openClaims": int(open_claims),
                "awaitingRecovery": int(awaiting_recovery),
                "disputes": int(disputes),
                "byCategory": [{"label": r["category"], "count": int(r["cnt"])} for r in cat_rows],
                "recoveryRatePercent": recovery_rate,
                "avgRecoveryHours": avg_recovery_hours,
                "matchAcceptanceRatePercent": match_acceptance_rate,
                "avgAgentProcessingMs": avg_agent_ms,
                "locationHeatmap": [
                    {
                        "campus": hr["campus"],
                        "building": hr["bld"],
                        "totalReports": int(hr["total_reports"]),
                        "lostCount": int(hr["lost_cnt"] or 0),
                        "foundCount": int(hr["found_cnt"] or 0),
                        "returnedCount": int(hr["ret_cnt"] or 0),
                    }
                    for hr in heat_rows
                ],
            }

    def user_has_report_access(self, org_id: str, user_id: str, report_id: str) -> bool:
        """Check via indexed lookup whether user participates in a match or notification for this report."""
        with self._lock:
            match_hit = self._conn.execute(
                """
                SELECT 1 FROM matches
                WHERE org_id = ? AND (lost_id = ? OR found_id = ?) AND (lost_user_id = ? OR found_user_id = ?)
                LIMIT 1
                """,
                (org_id, report_id, report_id, user_id, user_id),
            ).fetchone()
            if match_hit is not None:
                return True
            notif_hit = self._conn.execute(
                """
                SELECT 1 FROM notifications
                WHERE org_id = ? AND user_id = ? AND report_id = ?
                LIMIT 1
                """,
                (org_id, user_id, report_id),
            ).fetchone()
            return notif_hit is not None

    def consume_ai_quota(self, date_str: str, user_id: str, per_user_limit: int, global_limit: int) -> tuple[bool, str]:
        """Atomically enforce persistent daily global and per-user AI budgets."""
        user_scope = f"user:{user_id}"
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                g_row = self._conn.execute(
                    "SELECT count FROM daily_ai_quotas WHERE date_str = ? AND scope_key = '__global__'",
                    (date_str,),
                ).fetchone()
                g_cnt = int(g_row["count"]) if g_row else 0
                if g_cnt >= global_limit:
                    self._conn.execute("ROLLBACK")
                    return False, "Global daily AI processing budget reached. Enter item details manually."

                u_row = self._conn.execute(
                    "SELECT count FROM daily_ai_quotas WHERE date_str = ? AND scope_key = ?",
                    (date_str, user_scope),
                ).fetchone()
                u_cnt = int(u_row["count"]) if u_row else 0
                if u_cnt >= per_user_limit:
                    self._conn.execute("ROLLBACK")
                    return False, "Daily per-user AI analysis quota reached. Enter item details manually."

                self._conn.execute(
                    """
                    INSERT INTO daily_ai_quotas (date_str, scope_key, count) VALUES (?, '__global__', 1)
                    ON CONFLICT(date_str, scope_key) DO UPDATE SET count = count + 1
                    """,
                    (date_str,),
                )
                self._conn.execute(
                    """
                    INSERT INTO daily_ai_quotas (date_str, scope_key, count) VALUES (?, ?, 1)
                    ON CONFLICT(date_str, scope_key) DO UPDATE SET count = count + 1
                    """,
                    (date_str, user_scope),
                )
                self._conn.execute("COMMIT")
                return True, ""
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def check_rate_limit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Atomically enforce fixed-window rate limits in SQLite across worker processes."""
        if limit <= 0:
            return False, max(1, window_seconds)
        win = max(1, int(window_seconds))
        now_ts = int(time.time())
        slot = now_ts // win
        exp_ts = (slot + 1) * win
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute("DELETE FROM rate_limit_buckets WHERE expires_at < ?", (now_ts,))
                row = self._conn.execute(
                    "SELECT count FROM rate_limit_buckets WHERE bucket_key = ? AND window_slot = ?",
                    (key, slot),
                ).fetchone()
                cur = int(row["count"]) if row else 0
                if cur >= limit:
                    retry_after = max(1, exp_ts - now_ts)
                    self._conn.execute("COMMIT")
                    return False, retry_after
                self._conn.execute(
                    """
                    INSERT INTO rate_limit_buckets (bucket_key, window_slot, count, expires_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(bucket_key, window_slot) DO UPDATE SET count = count + 1
                    """,
                    (key, slot, exp_ts),
                )
                self._conn.execute("COMMIT")
                return True, 0
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def run_retention_sweep(self, org_id: str, retention_days: int, now_iso: str) -> tuple[dict[str, int], list[str]]:
        """Enforce organization data retention policy and return summary + media keys to purge."""
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        cutoff_iso = utc_iso(now_dt - timedelta(days=retention_days))
        media_keys: list[str] = []
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                cur_sess = self._conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso,))
                purged_sessions = cur_sess.rowcount

                # Archive stale open/matched reports older than retention_days
                cur_arch = self._conn.execute(
                    """
                    UPDATE reports SET status = 'archived', updated_at = ?
                    WHERE org_id = ? AND status IN ('open', 'matched', 'under_moderation') AND created_at < ?
                    """,
                    (now_iso, org_id, cutoff_iso),
                )
                archived_reports = cur_arch.rowcount

                # Scrub private proof keys from archived/returned reports past retention_days
                stale_proofs = self._conn.execute(
                    """
                    SELECT id, proof_key FROM reports
                    WHERE org_id = ? AND status IN ('archived', 'returned') AND updated_at < ? AND proof_key IS NOT NULL
                    """,
                    (org_id, cutoff_iso),
                ).fetchall()
                for row in stale_proofs:
                    media_keys.append(row["proof_key"])
                    self._conn.execute(
                        "UPDATE reports SET proof_key = NULL, private_features = '', private_marks = '' WHERE id = ?",
                        (row["id"],),
                    )

                # Scrub expired handover encrypted codes
                self._conn.execute(
                    """
                    UPDATE recoveries SET handover_code_enc = NULL, collection_status = 'Handover expired'
                    WHERE org_id = ? AND collection_status = 'Handover ready' AND handover_expires_at < ?
                    """,
                    (org_id, now_iso),
                )

                cur_notif = self._conn.execute(
                    "DELETE FROM notifications WHERE org_id = ? AND read = 1 AND at < ?",
                    (org_id, cutoff_iso),
                )
                purged_notifications = cur_notif.rowcount

                cur_cache = self._conn.execute("DELETE FROM ai_cache WHERE created_at < ?", (cutoff_iso,))
                purged_cache = cur_cache.rowcount

                self._conn.execute(
                    """
                    INSERT INTO audit_logs (id, org_id, actor_id, action, target_type, target_id, details_json, at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"aud-{uuid.uuid4().hex[:12]}",
                        org_id,
                        "retention-worker",
                        "retention_sweep",
                        "organization",
                        org_id,
                        json.dumps({"retention_days": retention_days, "archived_reports": archived_reports}),
                        now_iso,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return (
            {
                "purgedSessions": int(purged_sessions),
                "archivedReports": int(archived_reports),
                "scrubbedMedia": len(media_keys),
                "purgedNotifications": int(purged_notifications),
                "purgedAiCache": int(purged_cache),
            },
            media_keys,
        )
