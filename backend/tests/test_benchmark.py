"""Performance benchmark tests for matching engine and API endpoints."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient


def test_matching_and_api_latency_benchmark(
    member_client: TestClient,
    finder_client: TestClient,
) -> None:
    # Seed 30 found reports in Electronics
    for i in range(30):
        resp = finder_client.post(
            "/api/reports/found",
            data={
                "name": f"Electronics device #{i}",
                "category": "Electronics",
                "brand": "Sony" if i % 5 == 0 else "Generic",
                "colour": "Black",
                "description": f"Device found in lecture hall {i}",
                "campus": "North campus",
                "building": "Engineering",
                "date": "2026-10-12",
            },
            headers={"X-Reclaim-Request": "1"},
        )
        assert resp.status_code == 201

    # Measure lost report submission + bounded candidate matching across 30 items
    t0 = time.perf_counter()
    lost = member_client.post(
        "/api/reports/lost",
        data={
            "name": "Electronics device #0",
            "category": "Electronics",
            "brand": "Sony",
            "colour": "Black",
            "description": "Device found in lecture hall 0",
            "campus": "North campus",
            "building": "Engineering",
            "date": "2026-10-12",
        },
        headers={"X-Reclaim-Request": "1"},
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert lost.status_code == 201
    assert elapsed_ms < 2000, f"Bounded matching + intake took {elapsed_ms:.1f}ms"

    # Measure read endpoints latency
    t1 = time.perf_counter()
    m_resp = member_client.get("/api/matches")
    read_ms = (time.perf_counter() - t1) * 1000
    assert m_resp.status_code == 200
    assert m_resp.json()["total"] >= 1
    assert read_ms < 500, f"GET /api/matches took {read_ms:.1f}ms"
