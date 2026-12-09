"""Pytest fixtures providing isolated SQLite, local media, and FastAPI TestClient instances."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.config import Settings
from app.main import create_app
from app.security import rate_limiter


def make_test_image_bytes(
    color: tuple[int, int, int] = (90, 52, 32),
    fmt: str = "PNG",
    size: tuple[int, int] = (128, 128),
    stripe_color: tuple[int, int, int] | None = None,
) -> bytes:
    """Create a valid in-memory image with deterministic visual structure."""
    img = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(img)
    accent = stripe_color or (min(255, color[0] + 40), min(255, color[1] + 40), min(255, color[2] + 40))
    draw.rectangle([16, 24, size[0] - 16, size[1] - 24], outline=accent, width=4)
    draw.line([16, size[1] // 2, size[0] - 16, size[1] // 2], fill=accent, width=3)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        secret_key="pytest-secret-key-at-least-32-chars-long",
        sqlite_path=str(tmp_path / "test_reclaim.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        cookie_secure=False,
        allow_local_dev_accounts=True,
        gemini_api_key="",
        rate_limit_default_rpm=500,
        rate_limit_auth_rpm=100,
        rate_limit_mutation_rpm=200,
    )


@pytest.fixture(autouse=True)
def _clean_rate_limiter() -> None:
    rate_limiter.reset()


@pytest.fixture()
def app(test_settings: Settings):
    rate_limiter.reset()
    application = create_app(test_settings)
    with TestClient(application) as client:
        application.state._test_client = client
        yield application


@pytest.fixture()
def client(app) -> Generator[TestClient, None, None]:
    yield app.state._test_client


def login_as(client: TestClient, email: str, password: str) -> dict:
    resp = client.post(
        "/api/auth/local",
        json={"email": email, "password": password, "returnTo": "/app"},
        headers={"X-Reclaim-Request": "1"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture()
def member_client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        login_as(c, "avery@reclaim.local", "ReclaimMember#2026")
        yield c


@pytest.fixture()
def finder_client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        login_as(c, "jordan@reclaim.local", "ReclaimFinder#2026")
        yield c


@pytest.fixture()
def admin_client(app) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        login_as(c, "admin@reclaim.local", "ReclaimAdmin#2026")
        yield c
