"""Recovery Coordination Agent: manages approved claims, handover codes, and return audits."""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.config import Settings
from app.models.schemas import RECOVERY_STEPS
from app.security import (
    encrypt_handover_code,
    generate_handover_code,
    hash_handover_code,
    utc_iso,
    utc_now,
)
from app.storage.base import ConflictError, Repository


def build_qr_payload(recovery_id: str, raw_code: str, expires_at: str, secret_key: str) -> str:
    """Create an HMAC-authenticated single-use handover QR token."""
    msg = f"{recovery_id}:{raw_code.upper()}:{expires_at}".encode("utf-8")
    sig = hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:16]
    return f"RECLAIM1.{recovery_id}.{raw_code.upper()}.{sig}"


def parse_and_verify_qr_or_code(raw_input: str, recovery_id: str, expires_at: str, secret_key: str) -> Optional[str]:
    """Verify signed QR payload or return clean manual code; None if QR signature/target is invalid."""
    clean = (raw_input or "").strip()
    if not clean.startswith("RECLAIM1."):
        return clean
    parts = clean.split(".")
    if len(parts) != 4:
        return None
    _, qr_rec_id, qr_code, qr_sig = parts
    if qr_rec_id != recovery_id:
        return None
    expected_msg = f"{qr_rec_id}:{qr_code.upper()}:{expires_at}".encode("utf-8")
    expected_sig = hmac.new(secret_key.encode("utf-8"), expected_msg, hashlib.sha256).hexdigest()[:16]
    if not hmac.compare_digest(qr_sig.lower(), expected_sig):
        return None
    return qr_code.upper()


@dataclass(frozen=True)
class RecoveryInitInput:
    match: dict[str, Any]
    lost_report: dict[str, Any]


@dataclass(frozen=True)
class RecoveryApproveInput:
    claim_id: str
    expected_updated_at: str
    reviewer_id: str
    instructions: str = "Present your single-use collection code and photo ID at the campus Lost & Found desk."


@dataclass(frozen=True)
class RecoveryRedeemInput:
    recovery_id: str
    code: str
    redeemer_id: str
    expected_updated_at: Optional[str] = None


@dataclass(frozen=True)
class RecoveryOutput:
    recovery: dict[str, Any]
    claim: Optional[dict[str, Any]] = None
    rejected_claimants: tuple[str, ...] = ()


class RecoveryCoordinationAgent:
    """Coordinates recovery timelines, single-use handover codes, and redemption verification."""

    name = "Recovery Coordination Agent"

    def __init__(self, repo: Repository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings

    def ensure_for_match(self, payload: RecoveryInitInput) -> dict[str, Any]:
        """Idempotently create a recovery tracker when a match is identified."""
        now = utc_iso()
        events = [
            {"label": RECOVERY_STEPS[0], "at": payload.lost_report["created_at"]},
            {"label": RECOVERY_STEPS[1], "at": payload.match["created_at"]},
        ]
        record = {
            "id": f"rec-{uuid.uuid4().hex[:12]}",
            "org_id": payload.match.get("org_id", payload.lost_report.get("org_id", "org-default")),
            "match_id": payload.match["id"],
            "claim_id": None,
            "lost_id": payload.match["lost_id"],
            "found_id": payload.match["found_id"],
            "claimant_id": payload.match["lost_user_id"],
            "finder_id": payload.match["found_user_id"],
            "item_name": payload.lost_report["name"],
            "collection_status": "Awaiting verification",
            "events": events,
            "created_at": now,
            "updated_at": now,
        }
        return self.repo.create_recovery(record)

    def mark_verification_submitted(self, match_id: str, submitted_at: str) -> Optional[dict[str, Any]]:
        rec = self.repo.get_recovery_by_match(match_id)
        if not rec:
            return None
        events = list(rec["events"])
        if not any(e["label"] == RECOVERY_STEPS[2] for e in events):
            events.append({"label": RECOVERY_STEPS[2], "at": submitted_at})
        return self.repo.update_recovery(
            rec["id"],
            {
                "collection_status": "Verification under review",
                "events": events,
                "updated_at": submitted_at,
            },
        )

    def approve_and_issue_handover(self, payload: RecoveryApproveInput) -> RecoveryOutput:
        claim = self.repo.get_claim(payload.claim_id)
        if not claim:
            raise KeyError(payload.claim_id)
        match = self.repo.get_match(claim["match_id"])
        if not match:
            raise KeyError(claim["match_id"])
        lost = self.repo.get_report(claim["lost_id"])
        if not lost:
            raise KeyError(claim["lost_id"])

        now_dt = utc_now()
        approved_at = utc_iso(now_dt)
        expires_at = utc_iso(now_dt + timedelta(hours=self.settings.handover_code_ttl_hours))
        raw_code = generate_handover_code()
        code_hash = hash_handover_code(raw_code, self.settings.secret_key)
        code_enc = encrypt_handover_code(raw_code, self.settings.secret_key)

        existing_rec = self.repo.get_recovery_by_match(match["id"])
        events = list(existing_rec["events"]) if existing_rec else [
            {"label": RECOVERY_STEPS[0], "at": lost["created_at"]},
            {"label": RECOVERY_STEPS[1], "at": match["created_at"]},
        ]
        if not any(e["label"] == RECOVERY_STEPS[2] for e in events):
            events.append({"label": RECOVERY_STEPS[2], "at": claim["updated_at"]})
        if not any(e["label"] == RECOVERY_STEPS[3] for e in events):
            events.append({"label": RECOVERY_STEPS[3], "at": approved_at})
        if not any(e["label"] == RECOVERY_STEPS[4] for e in events):
            events.append({"label": RECOVERY_STEPS[4], "at": approved_at})

        recovery_payload = {
            "id": existing_rec["id"] if existing_rec else f"rec-{uuid.uuid4().hex[:12]}",
            "org_id": claim.get("org_id", match.get("org_id", "org-default")),
            "match_id": match["id"],
            "lost_id": claim["lost_id"],
            "found_id": claim["found_id"],
            "claimant_id": claim["claimant_id"],
            "finder_id": match["found_user_id"],
            "item_name": lost["name"],
            "collection_status": "Handover ready",
            "events": events,
            "handover_instructions": payload.instructions,
            "handover_code_hash": code_hash,
            "handover_code_enc": code_enc,
            "handover_expires_at": expires_at,
            "created_at": existing_rec["created_at"] if existing_rec else approved_at,
        }

        updated_claim, updated_recovery, rejected = self.repo.approve_claim_atomic(
            claim_id=payload.claim_id,
            expected_updated_at=payload.expected_updated_at,
            approved_at=approved_at,
            reviewer_id=payload.reviewer_id,
            recovery=recovery_payload,
        )
        return RecoveryOutput(
            recovery=updated_recovery,
            claim=updated_claim,
            rejected_claimants=tuple(rejected),
        )

    def redeem_code(self, payload: RecoveryRedeemInput) -> dict[str, Any]:
        rec = self.repo.get_recovery(payload.recovery_id)
        if not rec:
            raise KeyError(payload.recovery_id)
        if rec["handover_redeemed_at"] is not None or rec["collection_status"] == "Item returned":
            raise ConflictError("Handover code has already been redeemed.")
        if rec["collection_status"] != "Handover ready":
            raise ConflictError("Recovery is not ready for handover.")
        if rec.get("handover_attempts", 0) >= self.settings.handover_max_attempts:
            raise ConflictError("Handover code locked after too many invalid attempts. Request code rotation.")

        expires_at = rec.get("handover_expires_at")
        if expires_at:
            exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            if utc_now() > exp_dt:
                self.repo.update_recovery(
                    rec["id"],
                    {"collection_status": "Handover expired", "handover_code_enc": None},
                )
                raise ConflictError("Handover code has expired. Request a fresh code from an administrator.")

        parsed_code = parse_and_verify_qr_or_code(payload.code, rec["id"], expires_at or "", self.settings.secret_key)
        submitted_hash = hash_handover_code(parsed_code, self.settings.secret_key) if parsed_code else ""
        expected_hash = rec.get("handover_code_hash") or ""
        if not parsed_code or not expected_hash or not hmac.compare_digest(submitted_hash, expected_hash):
            attempts = rec.get("handover_attempts", 0) + 1
            # Preserve updated_at on failed attempt counters so an admin can correct a typo in the active dialog
            self.repo.update_recovery(
                rec["id"],
                {"handover_attempts": attempts, "updated_at": rec["updated_at"]},
            )
            raise ValueError("Invalid handover collection code or QR token.")

        redeemed = self.repo.redeem_handover_atomic(
            recovery_id=rec["id"],
            redeemed_at=utc_iso(),
            redeemer_id=payload.redeemer_id,
            expected_updated_at=payload.expected_updated_at,
        )
        return redeemed

    def rotate_code(self, recovery_id: str, expected_updated_at: str) -> dict[str, Any]:
        rec = self.repo.get_recovery(recovery_id)
        if not rec:
            raise KeyError(recovery_id)
        if rec["collection_status"] == "Item returned":
            raise ConflictError("Item has already been returned.")
        if rec["collection_status"] not in ("Handover ready", "Handover expired"):
            raise ConflictError("Cannot issue a handover code before claim approval.")
        now_dt = utc_now()
        raw_code = generate_handover_code()
        return self.repo.update_recovery(
            recovery_id,
            {
                "collection_status": "Handover ready",
                "handover_code_hash": hash_handover_code(raw_code, self.settings.secret_key),
                "handover_code_enc": encrypt_handover_code(raw_code, self.settings.secret_key),
                "handover_expires_at": utc_iso(now_dt + timedelta(hours=self.settings.handover_code_ttl_hours)),
                "handover_attempts": 0,
                "updated_at": utc_iso(now_dt),
            },
            expected_updated_at=expected_updated_at,
        )
