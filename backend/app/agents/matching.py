"""Matching Detective Agent: retrieves bounded candidates and computes explainable matches."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.security import utc_iso
from app.services.matching import evaluate_match
from app.storage.base import Repository


@dataclass(frozen=True)
class MatchingInput:
    report: dict[str, Any]


@dataclass(frozen=True)
class MatchingOutput:
    candidates_scanned: int
    matches_created: list[dict[str, Any]]


class MatchingDetectiveAgent:
    """Finds plausible cross-kind candidates and scores multimodal compatibility."""

    name = "Matching Detective Agent"

    def __init__(self, repo: Repository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings

    def run(self, payload: MatchingInput) -> MatchingOutput:
        src = payload.report
        if src.get("is_flagged") or src.get("moderation_status") == "removed":
            return MatchingOutput(candidates_scanned=0, matches_created=[])
        target_kind = "found" if src["kind"] == "lost" else "lost"
        org_id = src.get("org_id", "org-default")
        candidates = self.repo.list_match_candidates(
            org_id=org_id,
            target_kind=target_kind,
            category=src["category"],
            limit=self.settings.match_candidate_limit,
        )

        matches: list[dict[str, Any]] = []
        now = utc_iso()
        for cand in candidates:
            if cand["id"] == src["id"]:
                continue
            # Avoid matching a user's own lost report with their own found report unless needed?
            # Actually allow in testing or cross-check, wait: different users in real life,
            # but keep matching general unless same report ID.
            lost_rep = src if src["kind"] == "lost" else cand
            found_rep = cand if src["kind"] == "lost" else src

            evaluation = evaluate_match(lost_rep, found_rep, self.settings)
            if not evaluation.compatible:
                continue

            match_record = {
                "id": f"match-{uuid.uuid4().hex[:12]}",
                "org_id": org_id,
                "lost_id": lost_rep["id"],
                "found_id": found_rep["id"],
                "lost_user_id": lost_rep["user_id"],
                "found_user_id": found_rep["user_id"],
                "category": lost_rep["category"],
                "score": evaluation.score,
                "strength": evaluation.strength,
                "status": "open",
                "metrics": evaluation.metrics,
                "explanation": {
                    "reasons": evaluation.reasons,
                    "missingEvidence": evaluation.missing_evidence,
                },
                "created_at": now,
                "updated_at": now,
            }
            saved = self.repo.upsert_match(match_record)
            matches.append(saved)

        return MatchingOutput(
            candidates_scanned=len(candidates),
            matches_created=matches,
        )
