"""Tests for multi-tenant isolation, privacy/deletion, retention, moderation, AI quotas, and backups."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import hash_password, utc_iso, utc_now
from scripts.backup_sqlite import backup_database, restore_database
from tests.conftest import login_as, make_test_image_bytes


def test_multi_organization_strict_tenant_isolation_and_locations(tmp_path: Path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="multi-org-isolation-secret-key-32chars",
        sqlite_path=str(tmp_path / "org.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
    )
    app = create_app(cfg)
    with TestClient(app) as org_a_user, TestClient(app) as org_b_user, TestClient(app) as org_b_admin, TestClient(app) as org_a_admin:
        # Provision second organization & its member + admin
        app.state.repo.ensure_organization(
            {
                "id": "org-beta",
                "slug": "beta",
                "name": "Beta University",
                "retention_days": 60,
                "privacy_policy_version": "2026-12",
                "created_at": utc_iso(),
            }
        )
        app.state.repo.upsert_user(
            {
                "id": "user-beta-1",
                "org_id": "org-beta",
                "name": "Beta Member",
                "email": "member@beta.edu",
                "role": "user",
                "password_hash": hash_password("BetaPass#2026"),
                "created_at": utc_iso(),
            }
        )
        app.state.repo.upsert_user(
            {
                "id": "admin-beta-1",
                "org_id": "org-beta",
                "name": "Beta Admin",
                "email": "admin@beta.edu",
                "role": "admin",
                "password_hash": hash_password("BetaAdmin#2026"),
                "created_at": utc_iso(),
            }
        )

        login_as(org_a_user, "avery@reclaim.local", "ReclaimMember#2026")
        login_as(org_a_admin, "admin@reclaim.local", "ReclaimAdmin#2026")
        login_as(org_b_user, "member@beta.edu", "BetaPass#2026")
        login_as(org_b_admin, "admin@beta.edu", "BetaAdmin#2026")

        # Public orgs & admin location CRUD
        orgs = org_a_user.get("/api/orgs").json()
        assert {o["id"] for o in orgs} >= {"org-default", "org-beta"}
        loc_add = org_b_admin.post(
            "/api/admin/locations",
            json={"campus": "Beta North", "building": "Center", "deskInstructions": "Desk A"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert loc_add.status_code == 201
        loc_id = loc_add.json()["id"]
        assert org_a_admin.patch(
            f"/api/admin/locations/{loc_id}",
            json={"active": False},
            headers={"X-Reclaim-Request": "1"},
        ).status_code == 403

        # Org A submits lost wallet; Org B submits identical found wallet -> MUST NOT match across tenants!
        img = make_test_image_bytes((85, 50, 30))
        rep_a = org_a_user.post(
            "/api/reports/lost",
            data={
                "name": "Leather wallet",
                "category": "Accessories",
                "brand": "Fossil",
                "colour": "Brown",
                "description": "Brown stitched leather wallet",
                "campus": "Main",
                "date": "2026-10-12",
            },
            files={"image": ("wa.png", img, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert rep_a.status_code == 201

        rep_b = org_b_user.post(
            "/api/reports/found",
            data={
                "name": "Leather wallet",
                "category": "Accessories",
                "brand": "Fossil",
                "colour": "Brown",
                "description": "Brown stitched leather wallet",
                "campus": "Main",
                "date": "2026-10-12",
            },
            files={"image": ("wb.png", img, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert rep_b.status_code == 201

        assert org_a_user.get("/api/matches").json()["total"] == 0
        assert org_b_user.get("/api/matches").json()["total"] == 0

        # Org B user & Org B admin CANNOT read Org A's report, media, or admin records
        rep_a_id = rep_a.json()["id"]
        assert org_b_user.get(f"/api/reports/{rep_a_id}").status_code == 403
        assert org_b_admin.get(f"/api/reports/{rep_a_id}").status_code == 403
        assert org_b_admin.get(f"/api/admin/reports/{rep_a_id}").status_code == 403
        assert org_b_user.get(rep_a.json()["imageUrl"]).status_code == 403
        assert org_b_admin.get("/api/admin/statistics").json()["reports"] == 1


def test_privacy_consent_export_deletion_and_retention(tmp_path: Path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="privacy-and-retention-secret-key-32chars",
        sqlite_path=str(tmp_path / "priv.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
    )
    app = create_app(cfg)
    with TestClient(app) as c, TestClient(app) as admin:
        login_as(admin, "admin@reclaim.local", "ReclaimAdmin#2026")
        reg = c.post(
            "/api/auth/register",
            data={"name": "Priya Nair", "email": "priya@reclaim.local", "password": "StrongPassword#9"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert reg.status_code == 201

        # Consent status & update
        st = c.get("/api/privacy/status").json()
        assert st["consentedVersion"] == "2026-12"
        rec_con = c.post(
            "/api/privacy/consent",
            json={"accepted": True, "version": "2026-12"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert rec_con.status_code == 200

        # Upload a report with photo + proof
        rep = c.post(
            "/api/reports/lost",
            data={
                "name": "Silver laptop sleeve",
                "category": "Bags",
                "description": "Padded grey laptop sleeve",
                "campus": "North campus",
                "date": "2026-10-12",
                "features": "PII_PRIVATE_MARK",
            },
            files={
                "image": ("s.png", make_test_image_bytes((120, 120, 120)), "image/png"),
                "proof": ("p.png", make_test_image_bytes((20, 20, 20)), "image/png"),
            },
            headers={"X-Reclaim-Request": "1"},
        )
        assert rep.status_code == 201
        rep_id = rep.json()["id"]
        db_rep = app.state.repo.get_report(rep_id)
        assert db_rep is not None
        img_key = db_rep["image_key"]
        proof_key = db_rep["proof_key"]
        assert app.state.media.get_object(img_key) is not None
        assert app.state.media.get_object(proof_key) is not None

        # Export personal data
        exported = c.get("/api/privacy/export").json()
        assert exported["account"]["email"] == "priya@reclaim.local"
        assert len(exported["reports"]) == 1

        # Delete account & verify PII + stored media deleted and session invalidated
        del_resp = c.post(
            "/api/privacy/delete-account",
            json={"confirmation": "DELETE"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert del_resp.status_code == 204
        assert c.get("/api/auth/me").status_code == 401
        assert app.state.repo.get_report(rep_id) is None
        assert app.state.media.get_object(img_key) is None
        assert app.state.media.get_object(proof_key) is None

        # Retention sweep archives old reports & scrubs old proofs
        old_iso = utc_iso(utc_now() - timedelta(days=120))
        app.state.repo.create_report(
            {
                "id": "rep-old-1",
                "org_id": "org-default",
                "user_id": "user-avery",
                "kind": "lost",
                "name": "Old Umbrella",
                "name_norm": "old umbrella",
                "category": "Other",
                "brand": "Unspecified",
                "colour": "Black",
                "description": "Black umbrella",
                "campus": "North campus",
                "building": "",
                "location": "",
                "date": "2026-01-01",
                "time": "",
                "status": "open",
                "created_at": old_iso,
                "updated_at": old_iso,
                "timeline": [{"label": "Report submitted", "at": old_iso}],
            }
        )
        sweep = admin.post("/api/admin/retention/run", headers={"X-Reclaim-Request": "1"})
        assert sweep.status_code == 200
        assert sweep.json()["archivedReports"] >= 1
        assert app.state.repo.get_report("rep-old-1")["status"] == "archived"


def test_fraud_report_moderation_and_ai_cost_quotas(tmp_path: Path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="fraud-and-quota-secret-key-32-chars",
        sqlite_path=str(tmp_path / "mod.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        gemini_api_key="dummy-key",
        daily_ai_quota_per_user=1,
        daily_ai_quota_global=2,
    )
    app = create_app(cfg)
    with TestClient(app) as owner, TestClient(app) as finder, TestClient(app) as admin:
        login_as(owner, "avery@reclaim.local", "ReclaimMember#2026")
        login_as(finder, "jordan@reclaim.local", "ReclaimFinder#2026")
        login_as(admin, "admin@reclaim.local", "ReclaimAdmin#2026")

        # 1. Phishing URL in found report triggers fraud moderation hold
        flagged = finder.post(
            "/api/reports/found",
            data={
                "name": "Gold Watch",
                "category": "Accessories",
                "description": "Found watch, send money at https://scam.example/claim",
                "campus": "Main campus",
                "date": "2026-10-12",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        assert flagged.status_code == 201
        assert flagged.json()["status"] == "under_moderation"

        # Held from public browse
        pub = owner.get("/api/reports?scope=public&q=Gold").json()
        assert pub["total"] == 0

        # Owner submits matching lost watch -> no match created while found report is flagged
        owner.post(
            "/api/reports/lost",
            data={
                "name": "Gold Watch",
                "category": "Accessories",
                "description": "Lost gold watch near main campus",
                "campus": "Main campus",
                "date": "2026-10-12",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        assert owner.get("/api/matches").json()["total"] == 0

        # Human moderator approves the held report -> matching runs automatically!
        row = admin.get("/api/admin/reports?status=under_moderation").json()["items"][0]
        app_res = admin.post(
            f"/api/admin/reports/{row['id']}/actions",
            json={"action": "approve_report", "expectedUpdatedAt": row["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )
        assert app_res.status_code == 200
        assert owner.get("/api/matches").json()["total"] == 1

        # 2. AI cost-control quota: 1st call succeeds, cache hit is free, 2nd distinct uncached call blocked
        class OkModels:
            def generate_content(self, **kwargs):
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "name": "Watch",
                            "category": "Accessories",
                            "colour": "Gold",
                            "brand": "Seiko",
                            "description": "Gold analog wristwatch",
                            "visual_tags": ["gold", "watch"],
                            "confidence_notes": "Clear",
                        }
                    )
                )

        app.state.orchestrator.gemini._client = SimpleNamespace(models=OkModels())
        img1 = make_test_image_bytes((200, 180, 60))
        img2 = make_test_image_bytes((30, 180, 200))

        a1 = owner.post(
            "/api/images/analyze",
            files={"image": ("w1.png", img1, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert a1.json()["status"] == "completed"

        # Cache hit bypasses quota
        a1_cached = owner.post(
            "/api/images/analyze",
            files={"image": ("w1_copy.png", img1, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert a1_cached.json()["status"] == "completed"

        # Second unique image hits per-user daily quota=1
        a2 = owner.post(
            "/api/images/analyze",
            files={"image": ("w2.png", img2, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert a2.json()["status"] == "failed"
        assert "quota" in a2.json()["message"].lower()

        # Check operational readiness & metrics
        assert admin.get("/api/ready").json()["ready"] is True
        metrics = admin.get("/api/admin/metrics").json()
        assert metrics["aiCacheHits"] >= 1
        assert metrics["fraudFlaggedTotal"] >= 1


def test_sqlite_backup_and_restore_integrity(tmp_path: Path) -> None:
    db_path = tmp_path / "live.db"
    bak_path = tmp_path / "backups" / "live.bak.db"
    restored_path = tmp_path / "restored.db"

    cfg = Settings(
        environment="test",
        secret_key="backup-restore-secret-key-at-least-32-chars",
        sqlite_path=str(db_path),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        login_as(c, "avery@reclaim.local", "ReclaimMember#2026")
        c.post(
            "/api/reports/lost",
            data={
                "name": "Backup verification item",
                "category": "Other",
                "description": "Verifying hot backup",
                "campus": "North campus",
                "date": "2026-10-12",
            },
            headers={"X-Reclaim-Request": "1"},
        )

    digest = backup_database(db_path, bak_path)
    assert len(digest) == 64
    restore_database(bak_path, restored_path)
    assert restored_path.is_file()
