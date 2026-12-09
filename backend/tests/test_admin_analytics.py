"""Admin sections, match inspection, media error paths, and SPA serving tests."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import login_as, make_test_image_bytes


def test_all_admin_sections_and_match_detail(
    member_client: TestClient,
    finder_client: TestClient,
    admin_client: TestClient,
) -> None:
    img = make_test_image_bytes((70, 50, 30))
    rl = member_client.post(
        "/api/reports/lost",
        data={
            "name": "Canvas backpack",
            "category": "Bags",
            "brand": "Herschel",
            "colour": "Olive",
            "description": "Olive canvas backpack with leather straps",
            "campus": "West campus",
            "building": "Arts Hall",
            "date": "2026-10-12",
            "time": "11:00",
        },
        files={"image": ("bag1.png", img, "image/png")},
        headers={"X-Reclaim-Request": "1"},
    ).json()

    rf = finder_client.post(
        "/api/reports/found",
        data={
            "name": "Olive canvas backpack",
            "category": "Bags",
            "brand": "Herschel",
            "colour": "Olive",
            "description": "Olive backpack with leather buckle straps",
            "campus": "West campus",
            "building": "Arts Hall",
            "date": "2026-10-12",
            "time": "11:30",
        },
        files={"image": ("bag2.png", img, "image/png")},
        headers={"X-Reclaim-Request": "1"},
    ).json()

    matches = member_client.get("/api/matches?strength=strong&category=Bags").json()
    assert matches["total"] == 1
    match_id = matches["items"][0]["id"]
    match_detail = member_client.get(f"/api/matches/{match_id}").json()
    assert match_detail["id"] == match_id

    # Admin browse all sections + details
    for section in ("reports", "matches", "claims", "suspicious", "recoveries", "disputes", "executions"):
        listing = admin_client.get(f"/api/admin/{section}")
        assert listing.status_code == 200, section
        data = listing.json()
        assert "statuses" in data
        if data["items"]:
            rec_id = data["items"][0]["id"]
            det = admin_client.get(f"/api/admin/{section}/{rec_id}")
            assert det.status_code == 200, f"{section}/{rec_id}"

    # Unknown section returns 404
    assert admin_client.get("/api/admin/unknown_section").status_code == 404

    # Admin archives an open report with optimistic concurrency check
    rep_rows = admin_client.get(f"/api/admin/reports?q={rl['id']}").json()["items"]
    assert len(rep_rows) == 1
    # Stale timestamp returns 409
    stale = admin_client.post(
        f"/api/admin/reports/{rl['id']}/actions",
        json={"action": "archive", "expectedUpdatedAt": "1999-01-01T00:00:00Z"},
        headers={"X-Reclaim-Request": "1"},
    )
    assert stale.status_code == 409

    archived = admin_client.post(
        f"/api/admin/reports/{rl['id']}/actions",
        json={"action": "archive", "expectedUpdatedAt": rep_rows[0]["updatedAt"]},
        headers={"X-Reclaim-Request": "1"},
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"

    # Archived report photo becomes inaccessible to public/unrelated users
    assert finder_client.get(f"/api/media/reports/{rl['id']}").status_code == 403
    assert member_client.get(f"/api/media/reports/{rl['id']}").status_code == 200
    assert finder_client.get(f"/api/media/reports/{rf['id']}").status_code == 200

    # Admin closes match
    m_row = admin_client.get("/api/admin/matches").json()["items"][0]
    closed = admin_client.post(
        f"/api/admin/matches/{m_row['id']}/actions",
        json={"action": "close", "expectedUpdatedAt": m_row["updatedAt"]},
        headers={"X-Reclaim-Request": "1"},
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    # Stats endpoint
    stats = admin_client.get("/api/admin/statistics").json()
    assert stats["reports"] >= 2
    assert len(stats["byCategory"]) >= 1


def test_claim_workflow_edge_cases_and_spa_serving(tmp_path: Path) -> None:
    # Prepare minimal fake dist directory to test SPA static serving + 404 API isolation
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "media").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>ReclaimAI SPA</body></html>", encoding="utf-8")
    (dist / "assets" / "app-abc123.js").write_text("console.log('ok');", encoding="utf-8")

    cfg = Settings(
        environment="test",
        secret_key="spa-and-edge-secret-key-at-least-32-chars",
        sqlite_path=str(tmp_path / "spa.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(dist),
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        login_as(c, "avery@reclaim.local", "ReclaimMember#2026")

        # SPA routes return index.html
        spa_resp = c.get("/app/matches")
        assert spa_resp.status_code == 200
        assert "ReclaimAI SPA" in spa_resp.text

        # Hashed asset gets immutable cache header
        asset_resp = c.get("/assets/app-abc123.js")
        assert asset_resp.status_code == 200
        assert "immutable" in asset_resp.headers.get("cache-control", "")

        # Unknown /api/* route returns 404 JSON, NEVER SPA HTML
        api_404 = c.get("/api/nonexistent/route")
        assert api_404.status_code == 404
        assert api_404.headers.get("content-type", "").startswith("application/json")

        # Claim edge cases: 404 on missing match / missing claim
        assert (
            c.post("/api/claims", json={"matchId": "missing"}, headers={"X-Reclaim-Request": "1"}).status_code == 404
        )
        assert c.get("/api/claims/missing").status_code == 404
        assert c.get("/api/matches/missing").status_code == 404
        assert c.get("/api/reports/missing").status_code == 404
        assert c.get("/api/images/analyze/missing").status_code == 404
        assert c.get("/api/media/proofs/badkind/123").status_code == 404
