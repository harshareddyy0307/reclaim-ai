"""Report creation, idempotency, privacy projection, and secure media tests."""

from __future__ import annotations

import io
import json

from fastapi.testclient import TestClient
from PIL import Image

from tests.conftest import make_test_image_bytes


def test_report_creation_idempotency_and_privacy_projection(
    member_client: TestClient,
    finder_client: TestClient,
    admin_client: TestClient,
) -> None:
    photo = make_test_image_bytes((100, 60, 35), fmt="JPEG")
    proof = make_test_image_bytes((20, 120, 80), fmt="PNG")
    headers = {"X-Reclaim-Request": "1", "Idempotency-Key": "idem-lost-1"}
    form = {
        "name": "Leather bifold wallet",
        "category": "Accessories",
        "brand": "Fossil",
        "colour": "Brown",
        "description": "Brown leather wallet with stitched edges",
        "campus": "North campus",
        "building": "Library",
        "location": "Reading room",
        "date": "2026-10-12",
        "time": "10:15",
        "features": "SECRET_CARD_LAST4_9876",
        "marks": "SECRET_SCRATCH_INSIDE_FLAP",
    }

    r1 = member_client.post(
        "/api/reports/lost",
        data=form,
        files={
            "image": ("wallet.jpg", photo, "image/jpeg"),
            "proof": ("receipt.png", proof, "image/png"),
        },
        headers=headers,
    )
    assert r1.status_code == 201, r1.text
    created = r1.json()
    assert created["imageUrl"] == f"/api/media/reports/{created['id']}"

    # Idempotent replay returns exact same ID
    r2 = member_client.post(
        "/api/reports/lost",
        data=form,
        files={
            "image": ("wallet.jpg", photo, "image/jpeg"),
            "proof": ("receipt.png", proof, "image/png"),
        },
        headers=headers,
    )
    assert r2.status_code == 201
    assert r2.json()["id"] == created["id"]

    # Reusing same key with modified payload returns 409
    r_conflict = member_client.post(
        "/api/reports/lost",
        data={**form, "name": "Different wallet name"},
        headers=headers,
    )
    assert r_conflict.status_code == 409

    # Private features/marks/proof NEVER leak in public list or detail endpoints
    public_list = finder_client.get("/api/reports?scope=public&q=wallet")
    assert public_list.status_code == 200
    dumped = json.dumps(public_list.json())
    assert "SECRET_CARD_LAST4_9876" not in dumped
    assert "SECRET_SCRATCH_INSIDE_FLAP" not in dumped

    detail = member_client.get(f"/api/reports/{created['id']}")
    assert detail.status_code == 200
    assert "SECRET_CARD_LAST4_9876" not in json.dumps(detail.json())

    # Public photo is accessible, private proof is restricted to owner/admin
    assert member_client.get(created["imageUrl"]).status_code == 200
    assert member_client.get(f"/api/media/proofs/report/{created['id']}").status_code == 200
    assert admin_client.get(f"/api/media/proofs/report/{created['id']}").status_code == 200
    assert finder_client.get(f"/api/media/proofs/report/{created['id']}").status_code == 403


def test_malicious_and_invalid_image_uploads_rejected(member_client: TestClient) -> None:
    # 1. SVG payload disguised as image/jpeg
    r_svg = member_client.post(
        "/api/images/analyze",
        files={"image": ("evil.jpg", b"<svg onload=alert(1)></svg>", "image/jpeg")},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r_svg.status_code == 422

    # 2. Empty file
    r_empty = member_client.post(
        "/api/images/analyze",
        files={"image": ("empty.png", b"", "image/png")},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r_empty.status_code == 422

    # 3. Oversized (> 5 MiB)
    r_big = member_client.post(
        "/api/images/analyze",
        files={"image": ("huge.png", b"\x89PNG\r\n\x1a\n" + (b"0" * (5 * 1024 * 1024 + 10)), "image/png")},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r_big.status_code == 413


def test_exif_metadata_stripped_and_image_resized(member_client: TestClient) -> None:
    img = Image.new("RGB", (2400, 1800), (60, 90, 120))
    exif = Image.Exif()
    exif[271] = "SecretCameraMake"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)

    r = member_client.post(
        "/api/reports/found",
        data={
            "name": "Blue backpack",
            "category": "Bags",
            "description": "Large blue backpack",
            "campus": "Main campus",
            "date": "2026-10-12",
        },
        files={"image": ("bag.jpg", buf.getvalue(), "image/jpeg")},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r.status_code == 201
    photo_resp = member_client.get(r.json()["imageUrl"])
    assert photo_resp.status_code == 200
    assert b"SecretCameraMake" not in photo_resp.content
    stored = Image.open(io.BytesIO(photo_resp.content))
    assert max(stored.size) <= 1600
