"""Authentication, authorization, IDOR, CSRF, rate-limit, and security header tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import rate_limiter, validate_return_to
from tests.conftest import login_as


def test_unauthenticated_boundaries(client: TestClient) -> None:
    for method, path in [
        ("GET", "/api/auth/me"),
        ("GET", "/api/dashboard"),
        ("GET", "/api/reports?scope=mine"),
        ("GET", "/api/matches"),
        ("GET", "/api/claims"),
        ("GET", "/api/notifications"),
        ("GET", "/api/recoveries"),
        ("GET", "/api/agents/summary"),
        ("GET", "/api/admin/statistics"),
    ]:
        r = client.request(method, path)
        assert r.status_code == 401, f"{path} returned {r.status_code}"
        assert r.json()["error"]["code"] == "unauthenticated"


def test_security_headers_and_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("cache-control") == "no-store"
    assert "content-security-policy" in r.headers


def test_return_to_redirect_validation() -> None:
    assert validate_return_to("/app/matches?page=2") == "/app/matches?page=2"
    assert validate_return_to("/admin/claims") == "/admin/claims"
    assert validate_return_to("//evil.example") == "/app"
    assert validate_return_to("https://evil.example/app") == "/app"
    assert validate_return_to("/\\evil.example") == "/app"
    assert validate_return_to("/%2f%2fevil.example") == "/app"
    assert validate_return_to("/app\r\nSet-Cookie: x=1") == "/app"


def test_csrf_and_origin_enforcement(member_client: TestClient) -> None:
    # Missing X-Reclaim-Request header
    r = member_client.patch("/api/settings", json={"matchAlerts": False, "recoveryAlerts": True})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "csrf_header_missing"

    # Untrusted cross-origin header
    r2 = member_client.patch(
        "/api/settings",
        json={"matchAlerts": False, "recoveryAlerts": True},
        headers={"X-Reclaim-Request": "1", "Origin": "https://attacker.example"},
    )
    assert r2.status_code == 403
    assert r2.json()["error"]["code"] == "origin_forbidden"

    # Valid same-origin header works
    r3 = member_client.patch(
        "/api/settings",
        json={"matchAlerts": False, "recoveryAlerts": True},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r3.status_code == 200
    assert r3.json() == {"matchAlerts": False, "recoveryAlerts": True}


def test_logout_invalidates_server_session(app) -> None:
    with TestClient(app) as c:
        login_as(c, "avery@reclaim.local", "ReclaimMember#2026")
        cookie_val = c.cookies.get("reclaim_session")
        assert cookie_val
        assert c.get("/api/auth/me").status_code == 200

        out = c.post("/api/auth/logout", headers={"X-Reclaim-Request": "1"})
        assert out.status_code == 204
        assert c.get("/api/auth/me").status_code == 401

        # Replaying old cookie after logout must fail
        c.cookies.set("reclaim_session", cookie_val)
        assert c.get("/api/auth/me").status_code == 401


def test_privilege_escalation_and_idor_blocked(
    member_client: TestClient,
    finder_client: TestClient,
) -> None:
    # Member cannot access admin endpoints
    assert member_client.get("/api/admin/statistics").status_code == 403
    assert member_client.get("/api/admin/claims").status_code == 403
    assert (
        member_client.post(
            "/api/admin/reports/rep-1/actions",
            json={"action": "archive", "expectedUpdatedAt": "2026-01-01T00:00:00Z"},
            headers={"X-Reclaim-Request": "1"},
        ).status_code
        == 403
    )

    # Registration cannot escalate role to admin
    reg = member_client.post(
        "/api/auth/register",
        data={"name": "New Member", "email": "new@reclaim.local", "password": "StrongPassword#1", "role": "admin"},
        headers={"X-Reclaim-Request": "1"},
    )
    assert reg.status_code == 201
    assert reg.json()["role"] == "user"

    # Finder creates a report with private proof; member cannot access unrelated private report or proof
    rep = finder_client.post(
        "/api/reports/found",
        data={
            "name": "Isolated silver ring",
            "category": "Accessories",
            "description": "Plain band ring found near gym.",
            "campus": "South campus",
            "date": "2026-10-15",
            "features": "Engraved XYZ-99",
        },
        headers={"X-Reclaim-Request": "1"},
    )
    assert rep.status_code == 201
    rep_id = rep.json()["id"]

    # Member has no match/notification linking this report, so GET /reports/{id} is forbidden
    assert member_client.get(f"/api/reports/{rep_id}").status_code == 403


def test_login_form_flow_and_rate_limiting(tmp_path) -> None:
    rate_limiter.reset()
    cfg = Settings(
        environment="test",
        secret_key="rate-limit-test-secret-key-32-chars-minimum",
        sqlite_path=str(tmp_path / "rl.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        rate_limit_default_rpm=50,
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        page = c.get("/api/auth/login?returnTo=/app")
        assert page.status_code == 200
        assert "Sign in to ReclaimAI" in page.text

        # Exhaust rate limit on local auth endpoint (limit=20)
        for _ in range(20):
            r = c.post(
                "/api/auth/local",
                json={"email": "avery@reclaim.local", "password": "wrong-password"},
                headers={"X-Reclaim-Request": "1"},
            )
            assert r.status_code == 401
        blocked = c.post(
            "/api/auth/local",
            json={"email": "avery@reclaim.local", "password": "wrong-password"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers
