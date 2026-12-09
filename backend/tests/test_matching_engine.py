"""Multimodal matching engine tests: strong, weak, contradictory, unrelated, missing-image."""

from __future__ import annotations

from app.config import Settings
from app.services.matching import evaluate_match
from app.storage.media import validate_and_sanitize_image
from tests.conftest import make_test_image_bytes


def _settings() -> Settings:
    return Settings(environment="test", secret_key="matching-test-secret-key-at-least-32-chars")


def _base_report(kind: str, **overrides) -> dict:
    base = {
        "id": f"rep-{kind}",
        "kind": kind,
        "name": "Leather bifold wallet",
        "category": "Accessories",
        "brand": "Fossil",
        "colour": "Brown",
        "description": "Dark brown leather bifold wallet with stitched edges",
        "campus": "North campus",
        "building": "Library",
        "location": "Second floor desk",
        "date": "2026-10-12",
        "time": "10:00",
        "visual_features": None,
        "ai_attributes": None,
    }
    base.update(overrides)
    return base


def test_strong_multimodal_match() -> None:
    p1 = validate_and_sanitize_image(make_test_image_bytes((92, 54, 34), stripe_color=(140, 90, 50)))
    p2 = validate_and_sanitize_image(make_test_image_bytes((94, 56, 36), stripe_color=(142, 92, 52)))
    vf1 = {"dhash": p1.dhash, "color_histogram": p1.color_histogram}
    vf2 = {"dhash": p2.dhash, "color_histogram": p2.color_histogram}

    lost = _base_report("lost", visual_features=vf1)
    found = _base_report(
        "found",
        name="Brown leather wallet",
        time="10:45",
        location="Library front desk",
        visual_features=vf2,
    )
    res = evaluate_match(lost, found, _settings())
    assert res.compatible is True
    assert res.strength == "strong"
    assert res.score >= 80
    assert res.metrics["image"] >= 85
    assert res.missing_evidence == []


def test_missing_image_redistributes_weights_proportionally() -> None:
    lost = _base_report("lost", visual_features=None)
    found = _base_report("found", name="Brown leather wallet", time="10:40", visual_features=None)
    res = evaluate_match(lost, found, _settings())

    assert res.compatible is True
    assert res.metrics["image"] == 0.0
    assert any("redistributed" in m.lower() for m in res.missing_evidence)
    # Without image (35% weight), remaining 65% weights normalize cleanly:
    expected = round(
        (res.metrics["description"] * (0.30 / 0.65))
        + (res.metrics["location"] * (0.20 / 0.65))
        + (res.metrics["timestamp"] * (0.15 / 0.65)),
        1,
    )
    assert abs(res.score - expected) <= 0.2


def test_unrelated_and_incompatible_reports_filtered() -> None:
    lost = _base_report("lost", category="Electronics", name="Silver MacBook Pro", brand="Apple", colour="Silver")
    found = _base_report("found", category="Keys", name="Brass dorm key", brand="Yale", colour="Gold")
    res = evaluate_match(lost, found, _settings())
    assert res.compatible is False
    assert res.score == 0.0


def test_contradictory_evidence_penalized_or_rejected() -> None:
    # Different campus + different brand + different colour + found 10 days before lost
    lost = _base_report(
        "lost",
        brand="Apple",
        colour="Black",
        campus="North campus",
        building="Engineering Hall",
        date="2026-10-20",
    )
    found = _base_report(
        "found",
        brand="Samsung",
        colour="Yellow",
        campus="Medical Plaza",
        building="Clinic",
        date="2026-10-05",
    )
    res = evaluate_match(lost, found, _settings())
    assert res.compatible is False


def test_weak_match_scenario() -> None:
    # Same category & campus, vague mismatched details, 20 days later
    lost = _base_report(
        "lost",
        name="Sports bag",
        category="Bags",
        brand="Nike",
        colour="Black",
        description="Large gym duffel bag",
        building="Sports Complex",
        location="",
        date="2026-10-01",
        time="",
    )
    found = _base_report(
        "found",
        name="Tote bag",
        category="Bags",
        brand="Unspecified",
        colour="Navy",
        description="Canvas tote bag",
        building="Arts Center",
        location="",
        date="2026-10-22",
        time="",
    )
    res = evaluate_match(lost, found, _settings())
    assert res.score < 55
