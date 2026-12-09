"""Multi-agent orchestration, duplicate detection, notification preferences, and execution history tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import make_test_image_bytes


def test_automatic_agent_orchestration_and_execution_history(
    member_client: TestClient,
    finder_client: TestClient,
) -> None:
    img = make_test_image_bytes((40, 40, 140))

    # 1. Member reports lost headphones
    r_lost = member_client.post(
        "/api/reports/lost",
        data={
            "name": "Sony WH-1000XM5 Headphones",
            "category": "Electronics",
            "brand": "Sony",
            "colour": "Blue",
            "description": "Over-ear wireless headphones in fabric case",
            "campus": "Main campus",
            "building": "Student Union",
            "location": "Coffee lounge",
            "date": "2026-10-12",
            "time": "14:00",
            "features": "Small sticker inside left earcup",
        },
        files={"image": ("hp_lost.png", img, "image/png")},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r_lost.status_code == 201

    # 2. Finder reports matching found headphones -> triggers Intake, Vision, Matching, Notification, Recovery
    r_found = finder_client.post(
        "/api/reports/found",
        data={
            "name": "Sony wireless headphones",
            "category": "Electronics",
            "brand": "Sony",
            "colour": "Blue",
            "description": "Blue Sony over-ear headphones inside carrying case",
            "campus": "Main campus",
            "building": "Student Union",
            "location": "Lounge table",
            "date": "2026-10-12",
            "time": "14:40",
            "features": "Sticker inside left cup",
        },
        files={"image": ("hp_found.png", img, "image/png")},
        headers={"X-Reclaim-Request": "1"},
    )
    assert r_found.status_code == 201
    assert r_found.json()["status"] == "matched"

    # Member sees match, unread notification, dashboard counts, and agent execution history
    matches = member_client.get("/api/matches").json()
    assert matches["total"] == 1
    assert matches["items"][0]["strength"] == "strong"

    unread = member_client.get("/api/notifications/unread-count").json()
    assert unread["unread"] >= 1

    notes = member_client.get("/api/notifications?read=false").json()
    assert notes["total"] >= 1
    note_id = notes["items"][0]["id"]
    mark = member_client.post(
        f"/api/notifications/{note_id}/read",
        json={"read": True},
        headers={"X-Reclaim-Request": "1"},
    )
    assert mark.status_code == 200
    assert mark.json()["read"] is True

    dash = member_client.get("/api/dashboard").json()
    assert dash["statistics"]["potentialMatches"] == 1

    # Agent summary & executions
    summary = finder_client.get("/api/agents/summary").json()
    assert len(summary["workflowIds"]) >= 1
    wf_id = summary["workflowIds"][0]
    wf_summary = finder_client.get(f"/api/agents/summary?workflowId={wf_id}").json()
    assert wf_summary["progress"] == 100

    execs = finder_client.get(f"/api/agents/executions?workflowId={wf_id}").json()
    assert execs["total"] >= 3
    agent_set = {e["agent"] for e in execs["items"]}
    assert {"Intake Agent", "Vision Intelligence Agent", "Matching Detective Agent", "Notification Agent"}.issubset(agent_set)


def test_duplicate_report_flagging_and_notification_preferences(
    member_client: TestClient,
    finder_client: TestClient,
) -> None:
    # Turn off match alerts
    pref = member_client.patch(
        "/api/settings",
        json={"matchAlerts": False, "recoveryAlerts": True},
        headers={"X-Reclaim-Request": "1"},
    )
    assert pref.status_code == 200

    payload = {
        "name": "Silver House Key",
        "category": "Keys",
        "brand": "Kwikset",
        "colour": "Silver",
        "description": "Single silver key on green lanyard",
        "campus": "East campus",
        "date": "2026-10-14",
    }
    r1 = member_client.post("/api/reports/lost", data=payload, headers={"X-Reclaim-Request": "1"})
    assert r1.status_code == 201
    # Submitting a second identical report without idempotency key flags duplicate awareness in timeline
    r2 = member_client.post("/api/reports/lost", data=payload, headers={"X-Reclaim-Request": "1"})
    assert r2.status_code == 201
    assert any("Duplicate" in ev["label"] for ev in r2.json()["timeline"])

    # Finder submits matching key; member should have 0 match notifications due to matchAlerts=False
    rf = finder_client.post("/api/reports/found", data=payload, headers={"X-Reclaim-Request": "1"})
    assert rf.status_code == 201
    assert member_client.get("/api/notifications/unread-count").json()["unread"] == 0
