"""Intake Agent: validates, normalizes, sanitizes, and checks duplicate reports."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as dt_date
from typing import Optional

from app.models.schemas import VALID_CATEGORIES
from app.security import detect_prompt_injection, sanitize_text
from app.storage.base import Repository


@dataclass(frozen=True)
class IntakeInput:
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
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class IntakeAgent:
    """Validates, normalizes, and prepares lost/found reports."""

    name = "Intake Agent"

    def __init__(self, repo: Repository) -> None:
        self.repo = repo

    def run(self, payload: IntakeInput) -> IntakeOutput:
        errors: list[str] = []
        warnings: list[str] = []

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

        name_norm = re.sub(r"[^a-z0-9]+", " ", item_name.lower()).strip()
        duplicate_of_id: Optional[str] = None
        if not errors:
            dups = self.repo.find_user_duplicate_reports(payload.user_id, kind, name_norm, date_val)
            if dups:
                duplicate_of_id = dups[0]["id"]
                warnings.append(f"Potential duplicate of existing report {duplicate_of_id}.")

        return IntakeOutput(
            valid=len(errors) == 0,
            normalized={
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
            warnings=warnings,
            errors=errors,
        )
