"""Intake Agent: validates, normalizes, detects duplicates, and scores fraudulent report signals."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as dt_date
from typing import Optional

from app.models.schemas import VALID_CATEGORIES
from app.security import detect_prompt_injection, sanitize_text
from app.storage.base import Repository

_URL_OR_SCAM_RE = re.compile(
    r"(?:https?://|bit\.ly/|tinyurl\.com/|t\.me/|wa\.me/|telegram|whatsapp\s+me|send\s+money|wire\s+transfer|crypto|gift\s*card)",
    re.I,
)
_REPEAT_CHARS_RE = re.compile(r"(.)\1{6,}")


@dataclass(frozen=True)
class IntakeInput:
    org_id: str
    user_id: str
    kind: str
    name: str
    category: str
    brand: str
    colour: str
    description: str
    campus: str
    building: str
    location: str
    date: str
    time: str
    features: str
    marks: str


@dataclass(frozen=True)
class IntakeOutput:
    valid: bool
    normalized: dict[str, str]
    name_norm: str
    duplicate_of_id: Optional[str] = None
    fraud_score: float = 0.0
    is_flagged: bool = False
    flag_reason: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class IntakeAgent:
    """Validates, normalizes, and moderates lost/found reports."""

    name = "Intake Agent"

    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def run(self, payload: IntakeInput) -> IntakeOutput:
        errors: list[str] = []
        warnings: list[str] = []
        flag_reasons: list[str] = []
        fraud_score = 0.0

        kind = payload.kind.strip().lower()
        if kind not in ("lost", "found"):
            errors.append("Report kind must be lost or found.")

        item_name = sanitize_text(payload.name, 140)
        category = payload.category.strip()
        brand = sanitize_text(payload.brand, 140) or "Unspecified"
        colour = sanitize_text(payload.colour, 140) or "Unspecified"
        description = sanitize_text(payload.description, 2000)
        campus = sanitize_text(payload.campus, 140)
        building = sanitize_text(payload.building, 140)
        location = sanitize_text(payload.location, 140)
        date_val = payload.date.strip()
        time_val = payload.time.strip()
        features = sanitize_text(payload.features, 2000)
        marks = sanitize_text(payload.marks, 2000)

        if not item_name:
            errors.append("Item name is required.")
        if category not in VALID_CATEGORIES:
            errors.append("Choose a valid category.")
        if not description:
            errors.append("Description is required.")
        if not campus:
            errors.append("Campus or venue is required.")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_val):
            errors.append("Date must use YYYY-MM-DD format.")
        else:
            try:
                dt_date.fromisoformat(date_val)
            except ValueError:
                errors.append("Enter a valid calendar date.")

        if time_val and not re.match(r"^\d{2}:\d{2}$", time_val):
            errors.append("Time must use HH:mm format.")
        elif time_val:
            hh, mm = map(int, time_val.split(":"))
            if not (0 <= hh <= 23 and 0 <= mm <= 59):
                errors.append("Time must be a valid 24-hour clock value.")

        for field_label, val in (
            ("description", description),
            ("features", features),
            ("marks", marks),
        ):
            if detect_prompt_injection(val):
                warnings.append(f"Untrusted instruction-like text neutralized in {field_label}.")
                fraud_score += 50.0
                flag_reasons.append(f"Prompt-injection text in {field_label}")

        combined_public = f"{item_name} {description} {campus} {location}"
        if _URL_OR_SCAM_RE.search(combined_public):
            fraud_score += 50.0
            flag_reasons.append("Suspicious external link or payment solicitation")

        if description and (_REPEAT_CHARS_RE.search(description) or len(description) < 4):
            fraud_score += 40.0
            flag_reasons.append("Low-quality or repetitive spam content")

        name_norm = re.sub(r"[^a-z0-9]+", " ", item_name.lower()).strip()
        duplicate_of_id: Optional[str] = None
        if not errors:
            dups = self.repo.find_user_duplicate_reports(
                payload.org_id, payload.user_id, kind, name_norm, date_val
            )
            if dups:
                duplicate_of_id = dups[0]["id"]
                warnings.append(f"Potential duplicate of existing report {duplicate_of_id}.")
                if len(dups) >= 2:
                    fraud_score += 40.0
                    flag_reasons.append("Repeated duplicate submission burst")

        fraud_score = min(100.0, fraud_score)
        is_flagged = fraud_score >= 40.0

        return IntakeOutput(
            valid=len(errors) == 0,
            normalized={
                "org_id": payload.org_id,
                "kind": kind,
                "name": item_name,
                "category": category,
                "brand": brand,
                "colour": colour,
                "description": description,
                "campus": campus,
                "building": building,
                "location": location,
                "date": date_val,
                "time": time_val,
                "private_features": features,
                "private_marks": marks,
            },
            name_norm=name_norm,
            duplicate_of_id=duplicate_of_id,
            fraud_score=fraud_score,
            is_flagged=is_flagged,
            flag_reason="; ".join(dict.fromkeys(flag_reasons)),
            warnings=warnings,
            errors=errors,
        )
