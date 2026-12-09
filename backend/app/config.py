"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for ReclaimAI production and development."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "ReclaimAI"
    environment: Literal["development", "test", "production"] = "development"
    port: int = 8000
    host: str = "0.0.0.0"
    log_format: Literal["json", "text"] = "json"
    log_level: str = "INFO"

    # Multi-organization & Privacy Policy
    default_org_id: str = "org-default"
    default_org_name: str = "ReclaimAI Campus"
    default_retention_days: int = 90
    privacy_policy_version: str = "2026-12"
    retention_cron_secret: str = ""

    # Security & Auth
    secret_key: str = Field(
        default="dev-only-ephemeral-secret-change-in-production-32chars",
        min_length=16,
    )
    session_cookie_name: str = "reclaim_session"
    session_ttl_seconds: int = 60 * 60 * 24 * 7  # 7 days
    cookie_secure: bool = False  # Set True in production HTTPS
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_mode: Literal["local", "firebase"] = "local"
    allow_local_dev_accounts: bool = True
    admin_emails: str = ""
    cors_allowed_origins: str = ""
    trusted_origins: str = "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173"
    force_hsts: bool = False

    # Firebase Auth (production)
    firebase_project_id: str = ""
    firebase_web_api_key: str = ""
    firebase_auth_domain: str = ""

    # Persistence
    storage_backend: Literal["sqlite", "firestore"] = "sqlite"
    sqlite_path: str = "./data/reclaim.db"
    firestore_project_id: str = ""
    firestore_collection_prefix: str = "reclaim_"

    # Media Storage
    media_backend: Literal["local", "gcs"] = "local"
    local_media_dir: str = "./data/uploads"
    gcs_bucket_name: str = ""
    max_upload_bytes: int = 5 * 1024 * 1024
    max_image_dimension: int = 4096
    normalized_image_max_dimension: int = 1600

    # Gemini AI & Cost Controls
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: float = 15.0
    gemini_max_retries: int = 2
    daily_ai_quota_per_user: int = 25
    daily_ai_quota_global: int = 1000

    # Matching Engine Weights (must sum to 1.0)
    weight_visual: float = 0.35
    weight_description: float = 0.30
    weight_location: float = 0.20
    weight_timestamp: float = 0.15
    match_min_score: float = 38.0
    match_candidate_limit: int = 50
    match_date_window_days: int = 60

    # Handover & Rate Limiting
    handover_code_ttl_hours: int = 72
    handover_max_attempts: int = 5
    rate_limit_backend: Literal["memory", "database"] = "memory"
    rate_limit_window_seconds: int = 60
    rate_limit_default_rpm: int = 120
    rate_limit_auth_rpm: int = 20
    rate_limit_mutation_rpm: int = 40

    # Frontend static assets
    frontend_dist_dir: str = "../frontend/dist"

    @property
    def admin_email_set(self) -> set[str]:
        return {
            e.strip().lower()
            for e in self.admin_emails.split(",")
            if e.strip()
        }

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def trusted_origins_set(self) -> set[str]:
        return {o.strip().rstrip("/") for o in self.trusted_origins.split(",") if o.strip()}

    @property
    def resolved_frontend_dist(self) -> Path:
        p = Path(self.frontend_dist_dir)
        if not p.is_absolute():
            base = Path(__file__).resolve().parent.parent
            p = (base / p).resolve()
        return p


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings with safe Vercel serverless defaults."""
    s = Settings()
    if os.environ.get("VERCEL") == "1":
        updates: dict[str, object] = {}
        if s.sqlite_path == "./data/reclaim.db":
            updates["sqlite_path"] = "/tmp/reclaim.db"
        if s.local_media_dir == "./data/uploads":
            updates["local_media_dir"] = "/tmp/uploads"
        if "COOKIE_SECURE" not in os.environ:
            updates["cookie_secure"] = True
        if updates:
            s = s.model_copy(update=updates)
    return s
