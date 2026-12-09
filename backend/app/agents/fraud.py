"""Intelligent Fraud Detection Agent evaluating multi-signal behavioral risk."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from app.security import detect_prompt_injection, utc_now


@dataclass(frozen=True)
class FraudRiskInput:
    org_id: str
    claimant_id: str
    claim: dict[str, Any]
    lost_report: dict[str, Any]
    found_report: dict[str, Any]
    answers: dict[str, str]
    has_proof: bool
    prior_claims: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class FraudIndicator:
    signal: str
    severity: str
    score_delta: int
    detail: str


@dataclass(frozen=True)
class FraudAssessment:
    risk_score: int
    risk_level: str
    indicators: list[dict[str, Any]]
    requires_adaptive_verification: bool
    requires_human_review: bool
    summary: str


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


class FraudDetectionAgent:
    """Evaluates behavioral, frequency, consistency, and security fraud signals.

    Important invariant: never auto-rejects legitimate users solely on heuristic or
    AI scores; suspicious or high-risk claims are routed to authorized human review.
    """

    name = "Fraud Detection Agent"

    def evaluate(self, payload: FraudRiskInput) -> FraudAssessment:
        indicators: list[FraudIndicator] = []
        now = utc_now()
        clean_answers = " ".join(str(v).strip() for v in payload.answers.values())
        ans_lower = clean_answers.lower()

        others = [c for c in payload.prior_claims if c.get("id") != payload.claim.get("id")]

        # 1. Repeated ownership attempts (prior rejected or repeat claims on same found item)
        same_item_claims = [c for c in others if c.get("found_id") == payload.found_report.get("id")]
        rejected_history = [c for c in others if c.get("status") == "rejected"]
        if same_item_claims or len(rejected_history) >= 2:
            indicators.append(
                FraudIndicator(
                    signal="repeated_ownership_attempts",
                    severity="high" if same_item_claims else "medium",
                    score_delta=30 if same_item_claims else 18,
                    detail=(
                        f"Claimant has {len(same_item_claims)} prior claim(s) targeting this found item "
                        f"and {len(rejected_history)} prior rejected claim(s)."
                    ),
                )
            )

        # 2. Unusual claim frequency (burst of recent claims within 24h)
        recent_24h = [
            c
            for c in others
            if (dt := _parse_iso(c.get("created_at", ""))) is not None and (now - dt) <= timedelta(hours=24)
        ]
        if len(recent_24h) >= 3:
            indicators.append(
                FraudIndicator(
                    signal="unusual_claim_frequency",
                    severity="high",
                    score_delta=25,
                    detail=f"Submitted {len(recent_24h) + 1} claims within a 24-hour window.",
                )
            )

        # 3. Duplicate claims across recent history
        dup_item_names = [
            c
            for c in others
            if c.get("item_name", "").strip().lower() == payload.claim.get("item_name", "").strip().lower()
            and c.get("status") in ("pending", "needs_more_info", "submitted", "under_review")
        ]
        if dup_item_names:
            indicators.append(
                FraudIndicator(
                    signal="duplicate_claim_pattern",
                    severity="medium",
                    score_delta=20,
                    detail=f"Found {len(dup_item_names)} active claim(s) with identical item description.",
                )
            )

        # 4. Multiple unrelated belongings claimed concurrently
        active_claims = [c for c in [*others, payload.claim] if c.get("status") in ("pending", "needs_more_info", "submitted", "under_review")]
        distinct_items = {c.get("found_id") for c in active_claims if c.get("found_id")}
        if len(distinct_items) >= 3:
            indicators.append(
                FraudIndicator(
                    signal="multiple_unrelated_belongings",
                    severity="high",
                    score_delta=24,
                    detail=f"Claimant is simultaneously pursuing {len(distinct_items)} distinct found items.",
                )
            )

        # 5. Contradictory ownership evidence against lost/found descriptors
        contradictions: list[str] = []
        lost_brand = (payload.lost_report.get("brand") or "").strip().lower()
        found_brand = (payload.found_report.get("brand") or "").strip().lower()
        for tok in ("apple", "samsung", "sony", "dell", "hp", "fossil", "nike", "casio"):
            if tok in ans_lower and lost_brand and tok != lost_brand and tok not in found_brand:
                contradictions.append(f"Mentions brand '{tok}' differing from reported '{lost_brand}'.")
        found_clues = " ".join(
            filter(None, [payload.found_report.get("private_features", ""), payload.found_report.get("private_marks", "")])
        )
        clue_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", found_clues.lower())}
        ans_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", ans_lower)}
        if clue_tokens and not (clue_tokens & ans_tokens) and not payload.has_proof:
            contradictions.append("Submitted answers omit all private identifying characteristics recorded by finder.")
        if contradictions:
            indicators.append(
                FraudIndicator(
                    signal="contradictory_or_missing_evidence",
                    severity="medium",
                    score_delta=20,
                    detail=" ".join(contradictions),
                )
            )

        # 6. Suspicious verification behavior (prompt injection / verbatim copying / non-specific)
        if any(detect_prompt_injection(str(v)) for v in payload.answers.values()):
            indicators.append(
                FraudIndicator(
                    signal="suspicious_prompt_injection",
                    severity="high",
                    score_delta=45,
                    detail="Verification response contains instruction-override or prompt-injection text.",
                )
            )
        public_desc = (payload.found_report.get("description") or "").strip().lower()
        if public_desc and len(public_desc) > 20 and public_desc in ans_lower:
            indicators.append(
                FraudIndicator(
                    signal="verbatim_public_echo",
                    severity="medium",
                    score_delta=20,
                    detail="Answers copy the public report description without private ownership facts.",
                )
            )

        risk_score = min(100, sum(ind.score_delta for ind in indicators))
        if risk_score >= 45:
            risk_level = "high"
        elif risk_score >= 20:
            risk_level = "medium"
        else:
            risk_level = "low"

        # Adaptive verification only triggers when medium uncertainty exists without overt malice
        has_injection = any(i.signal == "suspicious_prompt_injection" for i in indicators)
        requires_adaptive = (not has_injection) and (risk_level == "medium" or (bool(clue_tokens) and not (clue_tokens & ans_tokens) and not payload.has_proof))
        requires_human_review = risk_level in ("medium", "high") or len(indicators) > 0

        summary = (
            "No anomalous fraud patterns detected."
            if not indicators
            else f"{len(indicators)} risk indicator(s) flagged ({risk_level} risk score {risk_score}/100) for authorized human review."
        )

        return FraudAssessment(
            risk_score=risk_score,
            risk_level=risk_level,
            indicators=[
                {
                    "signal": i.signal,
                    "severity": i.severity,
                    "detail": i.detail,
                }
                for i in indicators
            ],
            requires_adaptive_verification=requires_adaptive,
            requires_human_review=requires_human_review,
            summary=summary,
        )
