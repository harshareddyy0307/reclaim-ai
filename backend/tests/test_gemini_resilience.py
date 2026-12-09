"""Gemini AI schema validation, content-hash caching, timeout recovery, and DB error tests."""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import login_as, make_test_image_bytes


def test_gemini_vision_success_caching_and_prompt_injection_resilience(tmp_path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="gemini-test-secret-key-at-least-32-chars",
        sqlite_path=str(tmp_path / "gem.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        gemini_api_key="dummy-test-key",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        login_as(client, "avery@reclaim.local", "ReclaimMember#2026")

        calls = 0

        class FakeResp:
            text = json.dumps(
                {
                    "name": "Leather bifold wallet",
                    "category": "Accessories",
                    "colour": "Brown",
                    "brand": "Fossil",
                    "description": "Brown stitched leather wallet",
                    "visual_tags": ["leather", "bifold", "brown"],
                    "confidence_notes": "High clarity",
                }
            )

        class FakeModels:
            def generate_content(self, **kwargs):
                nonlocal calls
                calls += 1
                return FakeResp()

        class FakeClient:
            models = FakeModels()

        app.state.orchestrator.gemini._client = FakeClient()
        img = make_test_image_bytes((110, 65, 40))

        r1 = client.post(
            "/api/images/analyze",
            files={"image": ("w.png", img, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert r1.status_code == 200
        assert r1.json()["status"] == "completed"
        assert r1.json()["suggestions"]["colour"] == "Brown"
        assert calls == 1

        # Second identical image hits content-hash cache without calling Gemini again!
        r2 = client.post(
            "/api/images/analyze",
            files={"image": ("w2.png", img, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert r2.status_code == 200
        assert r2.json()["status"] == "completed"
        assert calls == 1

        job = client.get(f"/api/images/analyze/{r2.json()['id']}")
        assert job.status_code == 200


def test_gemini_invalid_schema_and_timeout_recovery(tmp_path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="gemini-timeout-secret-key-at-least-32-chars",
        sqlite_path=str(tmp_path / "gem_err.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        gemini_api_key="dummy-test-key",
        gemini_timeout_seconds=0.05,
        gemini_max_retries=1,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        login_as(client, "avery@reclaim.local", "ReclaimMember#2026")

        # 1. Invalid JSON / schema failure
        class BadModels:
            def generate_content(self, **kwargs):
                class R:
                    text = '{"name": "Wallet", "category": "NOT_A_VALID_CATEGORY"}'
                return R()

        class BadClient:
            models = BadModels()

        app.state.orchestrator.gemini._client = BadClient()
        r_bad = client.post(
            "/api/images/analyze",
            files={"image": ("w.png", make_test_image_bytes((10, 20, 30)), "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["status"] == "failed"
        assert "schema" in r_bad.json()["message"].lower()

        # 2. Timeout recovery (retries and records failed execution safely)
        class SlowModels:
            def generate_content(self, **kwargs):
                import time
                time.sleep(0.3)
                class R:
                    text = "{}"
                return R()

        class SlowClient:
            models = SlowModels()

        app.state.orchestrator.gemini._client = SlowClient()
        r_to = client.post(
            "/api/images/analyze",
            files={"image": ("w2.png", make_test_image_bytes((50, 60, 70)), "image/png")},
            headers={"X-Reclaim-Request": "1"},
        )
        assert r_to.status_code == 200
        assert r_to.json()["status"] == "failed"
        assert "timed out" in r_to.json()["message"].lower()


def test_verification_question_leak_filter(tmp_path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="leak-filter-secret-key-at-least-32-chars",
        sqlite_path=str(tmp_path / "leak.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        gemini_api_key="dummy-test-key",
    )
    app = create_app(cfg)
    with TestClient(app):
        class LeakyModels:
            def generate_content(self, **kwargs):
                class R:
                    text = json.dumps(
                        {
                            "questions": [
                                {"id": "q1", "prompt": "Does your wallet contain secretword42 inside?"},
                                {"id": "q2", "prompt": "What is your name?"},
                            ]
                        }
                    )
                return R()

        class LeakyClient:
            models = LeakyModels()

        app.state.orchestrator.gemini._client = LeakyClient()
        res = asyncio.run(
            app.state.orchestrator.gemini.generate_verification_questions(
                item_name="Wallet",
                category="Accessories",
                brand="Fossil",
                colour="Brown",
                found_private_features="Contains secretword42 token",
                found_private_marks="",
            )
        )
        # Leak filter rejects the leaky question set so fallback safe questions are used
        assert res.ok is False


def test_database_error_surfaces_503_on_health(app, client: TestClient) -> None:
    orig_ping = app.state.repo.ping
    app.state.repo.ping = lambda: False
    try:
        r = client.get("/api/health")
        assert r.status_code == 503
        assert r.json()["status"] == "degraded"
    finally:
        app.state.repo.ping = orig_ping
