"""Load test using a representative multi-organization dataset (120 reports + concurrent workload)."""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import hash_password, utc_iso
from tests.conftest import login_as


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil((pct / 100.0) * len(sorted_vals))) - 1))
    return sorted_vals[idx]


def test_representative_dataset_load_and_pagination(tmp_path: Path) -> None:
    cfg = Settings(
        environment="test",
        secret_key="load-test-representative-secret-32-chars",
        sqlite_path=str(tmp_path / "load.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        rate_limit_default_rpm=5000,
        rate_limit_mutation_rpm=5000,
        rate_limit_auth_rpm=500,
    )
    app = create_app(cfg)
    categories = ["Accessories", "Bags", "Clothing", "Documents", "Electronics", "Keys", "Other"]
    campuses = ["North campus", "Main campus", "South campus", "West campus"]

    with TestClient(app) as seed_owner, TestClient(app) as seed_finder, TestClient(app) as admin:
        app.state.repo.ensure_organization(
            {
                "id": "org-second",
                "slug": "second",
                "name": "Second Campus",
                "retention_days": 90,
                "privacy_policy_version": "2026-12",
                "created_at": utc_iso(),
            }
        )
        app.state.repo.upsert_user(
            {
                "id": "u-second",
                "org_id": "org-second",
                "name": "Second User",
                "email": "u2@second.edu",
                "role": "user",
                "password_hash": hash_password("SecondPass#2026"),
                "created_at": utc_iso(),
            }
        )
        login_as(seed_owner, "avery@reclaim.local", "ReclaimMember#2026")
        login_as(seed_finder, "jordan@reclaim.local", "ReclaimFinder#2026")
        login_as(admin, "admin@reclaim.local", "ReclaimAdmin#2026")

        # Seed 100 reports in default org + 20 in second org directly via repo + API burst
        now = utc_iso()
        for i in range(100):
            kind = "found" if i % 2 == 0 else "lost"
            cat = categories[i % len(categories)]
            camp = campuses[i % len(campuses)]
            app.state.repo.create_report(
                {
                    "id": f"rep-load-{i}",
                    "org_id": "org-default",
                    "user_id": "user-jordan" if kind == "found" else "user-avery",
                    "kind": kind,
                    "name": f"{cat} item #{i}",
                    "name_norm": f"{cat.lower()} item {i}",
                    "category": cat,
                    "brand": "Sony" if i % 4 == 0 else "Generic",
                    "colour": "Black" if i % 3 == 0 else "Blue",
                    "description": f"Representative {cat.lower()} item #{i} near {camp}",
                    "campus": camp,
                    "building": "Main Building",
                    "location": f"Floor {i % 4 + 1}",
                    "date": "2026-10-12",
                    "time": "10:30",
                    "status": "open",
                    "created_at": now,
                    "updated_at": now,
                    "timeline": [{"label": "Report submitted", "at": now}],
                }
            )
        for i in range(20):
            app.state.repo.create_report(
                {
                    "id": f"rep-org2-{i}",
                    "org_id": "org-second",
                    "user_id": "u-second",
                    "kind": "found",
                    "name": f"Org2 item #{i}",
                    "name_norm": f"org2 item {i}",
                    "category": "Electronics",
                    "brand": "Apple",
                    "colour": "Silver",
                    "description": "Second org item",
                    "campus": "Second",
                    "building": "A",
                    "location": "Lobby",
                    "date": "2026-10-12",
                    "time": "09:00",
                    "status": "open",
                    "created_at": now,
                    "updated_at": now,
                    "timeline": [{"label": "Report submitted", "at": now}],
                }
            )

        # Verify deterministic pagination across 100 items in default org
        p1 = seed_owner.get("/api/reports?scope=public&page=1").json()
        p9 = seed_owner.get("/api/reports?scope=public&page=9").json()
        assert p1["total"] == 100
        assert len(p1["items"]) == 12
        assert len(p9["items"]) == 4

        # Concurrent mixed read + write load test (40 operations across 8 worker threads)
        latencies_ms: list[float] = []

        def _worker(idx: int) -> int:
            c = TestClient(app)
            if idx % 4 == 0:
                login_as(c, "avery@reclaim.local", "ReclaimMember#2026")
                t0 = time.perf_counter()
                r = c.post(
                    "/api/reports/lost",
                    data={
                        "name": f"Electronics item #{idx}",
                        "category": "Electronics",
                        "brand": "Sony",
                        "colour": "Black",
                        "description": "Representative electronics item near North campus",
                        "campus": "North campus",
                        "date": "2026-10-12",
                    },
                    headers={"X-Reclaim-Request": "1"},
                )
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                return r.status_code
            elif idx % 4 == 1:
                login_as(c, "admin@reclaim.local", "ReclaimAdmin#2026")
                t0 = time.perf_counter()
                r = c.get("/api/admin/reports?page=1")
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                return r.status_code
            else:
                t0 = time.perf_counter()
                r = c.get(f"/api/reports?scope=public&page={(idx % 5) + 1}")
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                return r.status_code

        t_start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(_worker, range(40)))
        wall_s = time.perf_counter() - t_start

        assert all(s in (200, 201) for s in statuses), statuses
        sorted_lat = sorted(latencies_ms)
        p50 = _percentile(sorted_lat, 50)
        p95 = _percentile(sorted_lat, 95)
        p99 = _percentile(sorted_lat, 99)
        rps = len(statuses) / max(0.001, wall_s)
        print(
            f"LOAD_TEST: 40 concurrent ops over 120 seeded reports -> "
            f"p50={p50:.2f}ms p95={p95:.2f}ms p99={p99:.2f}ms throughput={rps:.1f} req/s"
        )
        assert p95 < 1000.0
