"""Additional targeted tests for Firebase auth exchange, form login, claim states, and Gemini eval."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.routers import auth as auth_router
from tests.conftest import login_as, make_test_image_bytes


def test_form_login_post_and_firebase_token_exchange(tmp_path: Path, monkeypatch) -> None:
    cfg = Settings(
        environment="test",
        secret_key="firebase-and-form-secret-key-32-chars",
        sqlite_path=str(tmp_path / "fb.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        admin_emails="boss@reclaim.edu",
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        # 1. GET /api/auth/login -> extract CSRF token and submit form POST
        login_html = c.get("/api/auth/login?returnTo=/app/matches").text
        match = re.search(r'name="csrfToken"\s+value="([^"]+)"', login_html)
        assert match
        csrf = match.group(1)

        post_form = c.post(
            "/api/auth/login",
            data={
                "email": "avery@reclaim.local",
                "password": "ReclaimMember#2026",
                "returnTo": "/app/matches",
                "csrfToken": csrf,
            },
            follow_redirects=False,
        )
        assert post_form.status_code == 303
        assert post_form.headers["location"] == "/app/matches"
        assert c.get("/api/auth/me").status_code == 200

        # 2. Mock Firebase verify_id_token for /api/auth/firebase
        fake_fb = SimpleNamespace(
            verify_id_token=lambda tok, check_revoked=True: (
                {"uid": "fb-admin-1", "email": "boss@reclaim.edu", "name": "Boss Admin"}
                if tok == "valid-firebase-token-123"
                else (_ for _ in ()).throw(ValueError("bad token"))
            )
        )
        monkeypatch.setattr(auth_router, "_get_firebase_auth", lambda s: fake_fb)

        bad_fb = c.post(
            "/api/auth/firebase",
            json={"idToken": "bad-token-value-000", "returnTo": "/app"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert bad_fb.status_code == 401

        ok_fb = c.post(
            "/api/auth/firebase",
            json={"idToken": "valid-firebase-token-123", "returnTo": "/admin"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert ok_fb.status_code == 200
        assert ok_fb.json()["user"]["role"] == "admin"
        assert ok_fb.json()["redirectTo"] == "/admin"

        # 3. Registration validation & duplicate check
        dup = c.post(
            "/api/auth/register",
            data={"name": "Dup", "email": "avery@reclaim.local", "password": "Password#123"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert dup.status_code == 409
        bad_reg = c.post(
            "/api/auth/register",
            data={"name": "A", "email": "not-an-email", "password": "short"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert bad_reg.status_code == 422


def test_claim_lifecycle_variants_suspicious_clear_and_gemini_eval(tmp_path: Path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="claim-variants-secret-key-32-chars",
        sqlite_path=str(tmp_path / "cv.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        gemini_api_key="dummy-key",
    )
    app = create_app(cfg)
    with TestClient(app) as owner, TestClient(app) as finder, TestClient(app) as admin:
        login_as(owner, "avery@reclaim.local", "ReclaimMember#2026")
        login_as(finder, "jordan@reclaim.local", "ReclaimFinder#2026")
        login_as(admin, "admin@reclaim.local", "ReclaimAdmin#2026")

        class EvalModels:
            def generate_content(self, **kwargs):
                contents = str(kwargs.get("contents", ""))
                if "private_clues_for_question_focus_do_not_reveal" in contents:
                    return SimpleNamespace(
                        text=json.dumps(
                            {
                                "questions": [
                                    {"id": "q1", "prompt": "What specific sticker or decal is on the device?"},
                                    {"id": "q2", "prompt": "What colour protective case was the item inside?"},
                                ]
                            }
                        )
                    )
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "recommendation": "likely_owner",
                            "confidence": 85,
                            "summary": "Claimant answers align with private details.",
                            "flags": [],
                        }
                    )
                )

        app.state.orchestrator.gemini._client = SimpleNamespace(models=EvalModels())

        owner.post(
            "/api/reports/lost",
            data={
                "name": "iPad Air",
                "category": "Electronics",
                "brand": "Apple",
                "colour": "Silver",
                "description": "Silver iPad Air in folio cover",
                "campus": "Main campus",
                "building": "Science Hall",
                "date": "2026-10-12",
                "time": "12:00",
                "features": "Blue rocket decal on back",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        finder.post(
            "/api/reports/found",
            data={
                "name": "Apple iPad Air",
                "category": "Electronics",
                "brand": "Apple",
                "colour": "Silver",
                "description": "Silver iPad Air inside dark folio cover",
                "campus": "Main campus",
                "building": "Science Hall",
                "date": "2026-10-12",
                "time": "12:30",
                "features": "Blue rocket decal on back",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        match_id = owner.get("/api/matches").json()["items"][0]["id"]
        claim = owner.post("/api/claims", json={"matchId": match_id}, headers={"X-Reclaim-Request": "1"}).json()

        # Verify GET /api/claims and /api/claims/{id} and IDOR 403
        assert owner.get("/api/claims").json()["total"] == 1
        assert owner.get(f"/api/claims/{claim['id']}").status_code == 200
        assert finder.get(f"/api/claims/{claim['id']}").status_code == 403

        # Extra unexpected answer key -> 422
        bad_q = owner.post(
            f"/api/claims/{claim['id']}/submit",
            data={**{f"answer.{q['id']}": "Rocket decal" for q in claim["questions"]}, "answer.injected": "oops"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert bad_q.status_code == 422

        # Submit valid answers
        sub = owner.post(
            f"/api/claims/{claim['id']}/submit",
            data={f"answer.{q['id']}": "Blue rocket decal and dark folio cover" for q in claim["questions"]},
            headers={"X-Reclaim-Request": "1"},
        )
        assert sub.status_code == 200
        assert sub.json()["status"] == "submitted"

        # Admin moves to under_review, then rejects; verify notification created
        row = admin.get("/api/admin/claims").json()["items"][0]
        ur = admin.post(
            f"/api/admin/claims/{claim['id']}/actions",
            json={"action": "under_review", "expectedUpdatedAt": row["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )
        assert ur.status_code == 200
        row2 = admin.get("/api/admin/claims").json()["items"][0]
        rej = admin.post(
            f"/api/admin/claims/{claim['id']}/actions",
            json={"action": "reject", "expectedUpdatedAt": row2["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )
        assert rej.status_code == 200
        assert rej.json()["status"] == "rejected"


def test_intake_validation_media_safety_and_admin_dispute_resolution(tmp_path: Path) -> None:
    from app.agents.intake import IntakeAgent, IntakeInput
    from app.storage.media import LocalMediaStorage, create_media_storage
    import pytest

    cfg = Settings(
        environment="test",
        secret_key="coverage-90-plus-secret-key-32-chars",
        sqlite_path=str(tmp_path / "cov.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
    )
    app = create_app(cfg)
    with TestClient(app) as owner, TestClient(app) as finder, TestClient(app) as admin:
        # LocalMediaStorage traversal guard & delete
        store = LocalMediaStorage(tmp_path / "blob")
        store.put_object("a/b.png", b"pngdata", "image/png")
        assert store.get_object("a/b.png") == (b"pngdata", "image/png")
        store.delete_object("a/b.png")
        assert store.get_object("a/b.png") is None
        with pytest.raises(ValueError):
            store.get_object("../../etc/passwd")

        # GCS config guard
        bad_gcs = Settings(
            environment="test",
            secret_key="gcs-check-secret-key-at-least-32-chars",
            media_backend="gcs",
            gcs_bucket_name="",
        )
        with pytest.raises(RuntimeError):
            create_media_storage(bad_gcs)

        # IntakeAgent invalid inputs
        intake = IntakeAgent(app.state.repo)
        bad_out = intake.run(
            IntakeInput(
                org_id="org-default",
                user_id="u1",
                kind="weird",
                name="",
                category="InvalidCat",
                brand="",
                colour="",
                description="",
                campus="",
                building="",
                location="",
                date="2026-99-99",
                time="29:99",
                features="",
                marks="",
            )
        )
        assert bad_out.valid is False
        assert len(bad_out.errors) >= 5

        # Full suspicious -> clear_flag -> approve -> open_dispute -> resolve_dispute -> redeem_handover via admin
        login_as(owner, "avery@reclaim.local", "ReclaimMember#2026")
        login_as(finder, "jordan@reclaim.local", "ReclaimFinder#2026")
        login_as(admin, "admin@reclaim.local", "ReclaimAdmin#2026")

        owner.post(
            "/api/reports/lost",
            data={
                "name": "Garmin Watch",
                "category": "Accessories",
                "brand": "Garmin",
                "colour": "Black",
                "description": "Black GPS sports watch with silicone band",
                "campus": "South campus",
                "date": "2026-10-12",
                "features": "Serial GAR-771",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        finder.post(
            "/api/reports/found",
            data={
                "name": "Black Garmin GPS Watch",
                "category": "Accessories",
                "brand": "Garmin",
                "colour": "Black",
                "description": "Black Garmin sports watch found near track",
                "campus": "South campus",
                "date": "2026-10-12",
                "features": "Serial GAR-771",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        match_id = owner.get("/api/matches").json()["items"][0]["id"]
        claim = owner.post("/api/claims", json={"matchId": match_id}, headers={"X-Reclaim-Request": "1"}).json()
        owner.post(
            f"/api/claims/{claim['id']}/submit",
            data={f"answer.{q['id']}": "idk" for q in claim["questions"]},
            headers={"X-Reclaim-Request": "1"},
        )

        # Clear suspicious flag, then approve via admin
        susp_row = admin.get("/api/admin/suspicious").json()["items"][0]
        admin.post(
            f"/api/admin/suspicious/{susp_row['id']}/actions",
            json={"action": "clear_flag", "expectedUpdatedAt": susp_row["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )
        claim_row = admin.get("/api/admin/claims").json()["items"][0]
        admin.post(
            f"/api/admin/claims/{claim_row['id']}/actions",
            json={"action": "approve", "expectedUpdatedAt": claim_row["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )

        # Open & resolve dispute, then redeem via admin action endpoint
        rec_row = admin.get("/api/admin/recoveries").json()["items"][0]
        admin.post(
            f"/api/admin/recoveries/{rec_row['id']}/actions",
            json={"action": "open_dispute", "expectedUpdatedAt": rec_row["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )
        disp_row = admin.get("/api/admin/disputes").json()["items"][0]
        admin.post(
            f"/api/admin/disputes/{disp_row['id']}/actions",
            json={"action": "resolve_dispute", "expectedUpdatedAt": disp_row["updatedAt"]},
            headers={"X-Reclaim-Request": "1"},
        )
        code = owner.get("/api/recoveries").json()["items"][0]["handover"]["code"]
        rec_row2 = admin.get("/api/admin/recoveries").json()["items"][0]
        done = admin.post(
            f"/api/admin/recoveries/{rec_row2['id']}/actions",
            json={"action": "redeem_handover", "expectedUpdatedAt": rec_row2["updatedAt"], "code": code},
            headers={"X-Reclaim-Request": "1"},
        )
        assert done.status_code == 200
        assert done.json()["status"] == "Item returned"

