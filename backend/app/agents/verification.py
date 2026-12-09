"""Ownership Verification Agent: generates private questions and flags suspicious claims."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.security import detect_prompt_injection, sanitize_text
from app.services.gemini_client import GeminiService

_GENERIC_ANSWERS = {
    "yes", "no", "idk", "i don't know", "mine", "my item", "it's mine", "give it to me", "n/a", "none", "unknown",
}


@dataclass(frozen=True)
class VerificationPrepInput:
    lost_report: dict[str, Any]
    found_report: dict[str, Any]


@dataclass(frozen=True)
class VerificationPrepOutput:
    questions: list[dict[str, str]]
    private_reference: dict[str, str]
    retry_status: str


@dataclass(frozen=True)
class VerificationEvalInput:
    lost_report: dict[str, Any]
    found_report: dict[str, Any]
    answers: dict[str, str]
    has_proof: bool


@dataclass(frozen=True)
class VerificationEvalOutput:
    recommendation: str
    confidence: int
    is_suspicious: bool
    suspicion_reason: str
    summary: str
    retry_status: str
    insufficient_evidence: bool = False
    flags: list[str] = field(default_factory=list)


class OwnershipVerificationAgent:
    """Generates private verification prompts and evaluates submitted claim evidence."""

    name = "Ownership Verification Agent"

    def __init__(self, gemini: GeminiService) -> None:
        self.gemini = gemini

    async def prepare_questions(self, payload: VerificationPrepInput) -> VerificationPrepOutput:
        found = payload.found_report
        res = await self.gemini.generate_verification_questions(
            item_name=found.get("name", "item"),
            category=found.get("category", "Other"),
            brand=found.get("brand", "Unspecified"),
            colour=found.get("colour", "Unspecified"),
            found_private_features=found.get("private_features", ""),
            found_private_marks=found.get("private_marks", ""),
        )

        if res.ok and res.data and res.data.get("questions"):
            questions = res.data["questions"]
            retry_status = res.retry_status
        else:
            category = found.get("category", "Other")
            questions = [
                {
                    "id": "feature",
                    "prompt": "Describe any private identifying marks, scratches, stickers, or engravings on this item.",
                },
                {
                    "id": "contents",
                    "prompt": (
                        "What specific contents, accessories, or linked items were inside or attached to it?"
                        if category in ("Bags", "Accessories", "Keys", "Electronics")
                        else "Describe a specific detail about this item that was not listed in the public report."
                    ),
                },
                {
                    "id": "context",
                    "prompt": "Where exactly and around what time did you last have possession of this item?",
                },
            ]
            retry_status = res.retry_status

        private_reference = {
            "found_features": found.get("private_features", ""),
            "found_marks": found.get("private_marks", ""),
            "lost_features": payload.lost_report.get("private_features", ""),
            "lost_marks": payload.lost_report.get("private_marks", ""),
        }
        return VerificationPrepOutput(
            questions=questions,
            private_reference=private_reference,
            retry_status=retry_status,
        )

    def generate_followup_questions(
        self,
        *,
        found_report: dict[str, Any],
        attempt_number: int,
    ) -> list[dict[str, str]]:
        """Generate adaptive follow-up questions without revealing confidential characteristics."""
        clue_tokens = {
            w.lower()
            for w in (
                (found_report.get("private_features") or "") + " " + (found_report.get("private_marks") or "")
            ).split()
            if len(w) >= 5
        }
        candidates = [
            {
                "id": f"fup{attempt_number}_1",
                "prompt": "Provide a concrete identifying mark, serial prefix, wallpaper, receipt, or unique content.",
            },
            {
                "id": f"fup{attempt_number}_2",
                "prompt": "State the approximate purchase timeframe, protective cover style, or secondary item attached.",
            },
        ]
        safe: list[dict[str, str]] = []
        for q in candidates:
            if not any(tok in q["prompt"].lower() for tok in clue_tokens):
                safe.append(q)
        return safe or candidates

    async def evaluate_submission(self, payload: VerificationEvalInput) -> VerificationEvalOutput:
        flags: list[str] = []
        clean_answers = {k: sanitize_text(v, 2000) for k, v in payload.answers.items()}

        # 1. Deterministic security & fraud heuristics
        all_answer_text = " ".join(clean_answers.values()).strip()
        if any(detect_prompt_injection(ans) for ans in clean_answers.values()):
            flags.append("Prompt-injection attempt detected in claimant response.")

        for ans in clean_answers.values():
            norm = re.sub(r"\s+", " ", ans.lower().strip())
            if norm in _GENERIC_ANSWERS or len(norm) < 4:
                flags.append("Vague or non-specific answer provided.")
                break

        public_desc = (payload.found_report.get("description") or "").strip().lower()
        if public_desc and len(public_desc) > 20 and public_desc in all_answer_text.lower():
            flags.append("Answer repeats public report description verbatim without private detail.")

        # Token overlap with private found clues (when found report supplied private clues)
        found_clues = " ".join(
            filter(
                None,
                [
                    payload.found_report.get("private_features", ""),
                    payload.found_report.get("private_marks", ""),
                ],
            )
        )
        clue_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", found_clues.lower())}
        ans_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", all_answer_text.lower())}
        overlap_ratio = (len(clue_tokens & ans_tokens) / len(clue_tokens)) if clue_tokens else 0.5

        if clue_tokens and overlap_ratio == 0.0 and not payload.has_proof:
            flags.append("Answers do not match recorded private characteristics of the found item.")

        # 2. Optional Gemini semantic evaluation (advisory only, never auto-approves)
        gemini_res = await self.gemini.evaluate_claim_evidence(
            item_name=payload.found_report.get("name", "item"),
            found_private_features=payload.found_report.get("private_features", ""),
            found_private_marks=payload.found_report.get("private_marks", ""),
            lost_private_features=payload.lost_report.get("private_features", ""),
            lost_private_marks=payload.lost_report.get("private_marks", ""),
            answers=clean_answers,
        )

        if gemini_res.ok and gemini_res.data:
            g_rec = gemini_res.data["recommendation"]
            g_conf = int(gemini_res.data["confidence"])
            g_flags = list(gemini_res.data.get("flags", []))
            flags.extend(g_flags)
            is_suspicious = bool(flags) or g_rec == "suspicious"
            recommendation = "suspicious" if is_suspicious else g_rec
            confidence = max(0, min(100, g_conf - (25 if flags else 0)))
            summary = sanitize_text(gemini_res.data["summary"], 450)
            retry_status = gemini_res.retry_status
        else:
            is_suspicious = len(flags) > 0
            if is_suspicious:
                recommendation = "suspicious"
                confidence = 20
                summary = "Claim flagged for close administrative inspection due to suspicious or insufficient answers."
            elif overlap_ratio >= 0.4 or payload.has_proof:
                recommendation = "likely_owner"
                confidence = 78 if payload.has_proof else 70
                summary = "Claimant provided specific details consistent with private report evidence; awaiting admin review."
            else:
                recommendation = "needs_review"
                confidence = 52
                summary = "Claimant submitted answers; administrator comparison against private clues required."
            retry_status = gemini_res.retry_status

        dedup_flags = list(dict.fromkeys(flags))
        insufficient = bool(clue_tokens and overlap_ratio == 0.0 and not payload.has_proof)
        return VerificationEvalOutput(
            recommendation=recommendation,
            confidence=confidence,
            is_suspicious=is_suspicious,
            suspicion_reason="; ".join(dedup_flags),
            summary=summary,
            retry_status=retry_status,
            insufficient_evidence=insufficient,
            flags=dedup_flags,
        )
