"""Multi-tenant Google Cloud Firestore repository for production persistence."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from google.cloud import firestore

from app.config import Settings
from app.security import utc_iso
from app.storage.base import ConflictError


class FirestoreRepository:
    """Firestore implementation of Repository with tenant isolation and atomic transactions."""

    def __init__(self, project_id: Optional[str] = None, prefix: str = "reclaim_") -> None:
        self._db = firestore.Client(project=project_id or None)
        self._prefix = prefix

    def _col(self, name: str):
        return self._db.collection(f"{self._prefix}{name}")

    def init_schema(self) -> None:
        return None

    def ping(self) -> bool:
        try:
            list(self._col("organizations").limit(1).stream())
            return True
        except Exception:
            return False

    # --- Organizations & Locations ---

    def ensure_organization(self, org: dict[str, Any]) -> dict[str, Any]:
        ref = self._col("organizations").document(org["id"])
        snap = ref.get()
        if snap.exists:
            return snap.to_dict() or org
        payload = {
            "id": org["id"],
            "slug": org["slug"],
            "name": org["name"],
            "retention_days": int(org.get("retention_days", 90)),
            "privacy_policy_version": org.get("privacy_policy_version", "2026-12"),
            "created_at": org.get("created_at") or utc_iso(),
        }
        ref.set(payload)
        return payload

    def get_organization(self, org_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("organizations").document(org_id).get()
        return snap.to_dict() if snap.exists else None

    def get_organization_by_slug(self, slug: str) -> Optional[dict[str, Any]]:
        docs = list(self._col("organizations").where("slug", "==", slug.strip().lower()).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def list_organizations(self) -> list[dict[str, Any]]:
        docs = [d.to_dict() for d in self._col("organizations").limit(100).stream() if d.exists]
        docs.sort(key=lambda x: str(x.get("name", "")))
        return docs

    def update_organization(self, org_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        ref = self._col("organizations").document(org_id)
        snap = ref.get()
        if not snap.exists:
            raise KeyError(org_id)
        cur = snap.to_dict() or {}
        merged = {
            **cur,
            "name": updates.get("name", cur.get("name")),
            "retention_days": int(updates.get("retention_days", cur.get("retention_days", 90))),
        }
        ref.set(merged)
        return merged

    def create_location(self, loc: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "id": loc["id"],
            "org_id": loc["org_id"],
            "campus": loc["campus"],
            "building": loc.get("building", ""),
            "desk_instructions": loc.get("desk_instructions", ""),
            "active": bool(loc.get("active", True)),
            "created_at": loc.get("created_at") or utc_iso(),
        }
        self._col("locations").document(loc["id"]).set(payload)
        return payload

    def get_location(self, loc_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("locations").document(loc_id).get()
        return snap.to_dict() if snap.exists else None

    def list_locations(self, org_id: str, active_only: bool = True) -> list[dict[str, Any]]:
        docs = [
            d.to_dict()
            for d in self._col("locations").where("org_id", "==", org_id).limit(200).stream()
            if d.exists
        ]
        if active_only:
            docs = [d for d in docs if d.get("active", True)]
        docs.sort(key=lambda x: (not bool(x.get("active", True)), str(x.get("campus", "")), str(x.get("building", ""))))
        return docs

    def update_location(self, loc_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        ref = self._col("locations").document(loc_id)
        snap = ref.get()
        if not snap.exists:
            raise KeyError(loc_id)
        cur = snap.to_dict() or {}
        merged = {**cur, **updates}
        ref.set(merged)
        return merged

    # --- Users, Consent, Deletion & Sessions ---

    def get_user(self, user_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("users").document(user_id).get()
        return snap.to_dict() if snap.exists else None

    def get_user_by_email(self, email: str) -> Optional[dict[str, Any]]:
        norm = email.strip().lower()
        docs = list(self._col("users").where("email", "==", norm).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def upsert_user(self, user: dict[str, Any]) -> dict[str, Any]:
        doc_ref = self._col("users").document(user["id"])
        existing = doc_ref.get()
        payload = {
            "id": user["id"],
            "org_id": user.get("org_id", "org-default"),
            "name": user["name"],
            "email": user["email"].strip().lower(),
            "role": user["role"],
            "auth_provider": user.get("auth_provider", "firebase"),
            "privacy_consent_version": user.get("privacy_consent_version"),
            "privacy_consent_at": user.get("privacy_consent_at"),
            "created_at": user.get("created_at") or utc_iso(),
        }
        if user.get("password_hash") is not None:
            payload["password_hash"] = user["password_hash"]
        elif existing.exists:
            ex = existing.to_dict() or {}
            payload["password_hash"] = ex.get("password_hash")
            payload["privacy_consent_version"] = payload["privacy_consent_version"] or ex.get("privacy_consent_version")
            payload["privacy_consent_at"] = payload["privacy_consent_at"] or ex.get("privacy_consent_at")
        doc_ref.set(payload, merge=True)
        return doc_ref.get().to_dict() or payload

    def update_user_consent(self, user_id: str, version: str, consented_at: str) -> dict[str, Any]:
        ref = self._col("users").document(user_id)
        ref.set({"privacy_consent_version": version, "privacy_consent_at": consented_at}, merge=True)
        return ref.get().to_dict() or {}

    def export_user_data(self, user_id: str, org_id: str) -> dict[str, Any]:
        user = self.get_user(user_id)
        reports, _ = self.list_reports(
            scope="mine", org_id=org_id, user_id=user_id, page=1, page_size=500, include_archived=True, include_flagged=True
        )
        claims, _ = self.list_claims(org_id=org_id, user_id=user_id, page=1, page_size=500)
        notes, _ = self.list_notifications(user_id=user_id, page=1, page_size=500)
        return {
            "exportedAt": utc_iso(),
            "account": {
                "id": user["id"],
                "orgId": user.get("org_id", org_id),
                "name": user["name"],
                "email": user["email"],
                "role": user["role"],
                "privacyConsentVersion": user.get("privacy_consent_version"),
                "privacyConsentAt": user.get("privacy_consent_at"),
                "createdAt": user.get("created_at"),
            }
            if user
            else None,
            "settings": self.get_settings(user_id),
            "reports": [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "name": r["name"],
                    "category": r["category"],
                    "campus": r["campus"],
                    "date": r["date"],
                    "status": r["status"],
                    "createdAt": r["created_at"],
                }
                for r in reports
            ],
            "claims": [
                {"id": c["id"], "matchId": c["match_id"], "itemName": c["item_name"], "status": c["status"], "updatedAt": c["updated_at"]}
                for c in claims
            ],
            "notifications": [
                {"id": n["id"], "kind": n["kind"], "title": n["title"], "body": n["body"], "at": n["at"], "read": n["read"]}
                for n in notes
            ],
        }

    def delete_user_account_data(self, user_id: str, org_id: str, deleted_at: str) -> list[str]:
        media_keys: list[str] = []
        for doc in self._col("reports").where("user_id", "==", user_id).where("org_id", "==", org_id).stream():
            d = doc.to_dict() or {}
            if d.get("image_key"):
                media_keys.append(d["image_key"])
            if d.get("proof_key"):
                media_keys.append(d["proof_key"])
            doc.reference.delete()
        for doc in self._col("claims").where("claimant_id", "==", user_id).where("org_id", "==", org_id).stream():
            d = doc.to_dict() or {}
            if d.get("proof_key"):
                media_keys.append(d["proof_key"])
            doc.reference.delete()
        for doc in self._col("recoveries").where("org_id", "==", org_id).where("claimant_id", "==", user_id).stream():
            doc.reference.set(
                {
                    "claimant_id": "deleted-user",
                    "handover_code_enc": None,
                    "handover_instructions": "Account deleted by participant",
                },
                merge=True,
            )
        for doc in self._col("recoveries").where("org_id", "==", org_id).where("finder_id", "==", user_id).stream():
            doc.reference.set(
                {
                    "finder_id": "deleted-user",
                    "handover_code_enc": None,
                    "handover_instructions": "Account deleted by participant",
                },
                merge=True,
            )
        for doc in self._col("idempotency").where("user_id", "==", user_id).stream():
            doc.reference.delete()
        for doc in self._col("analyses").where("user_id", "==", user_id).stream():
            doc.reference.delete()
        for doc in self._col("notifications").where("user_id", "==", user_id).stream():
            doc.reference.delete()
        for doc in self._col("sessions").where("user_id", "==", user_id).stream():
            doc.reference.delete()
        self._col("settings").document(user_id).delete()
        self._col("users").document(user_id).delete()
        self.append_audit_log(
            {
                "id": f"aud-{uuid.uuid4().hex[:12]}",
                "org_id": org_id,
                "actor_id": "privacy-workflow",
                "action": "user_account_deleted",
                "target_type": "user",
                "target_id": "redacted",
                "details": {"media_objects_queued": len(media_keys)},
                "at": deleted_at,
            }
        )
        return media_keys

    def create_session(self, session: dict[str, Any]) -> None:
        self._col("sessions").document(session["token_hash"]).set(session)

    def get_session(self, token_hash: str) -> Optional[dict[str, Any]]:
        snap = self._col("sessions").document(token_hash).get()
        return snap.to_dict() if snap.exists else None

    def delete_session(self, token_hash: str) -> None:
        self._col("sessions").document(token_hash).delete()

    def get_settings(self, user_id: str) -> dict[str, Any]:
        snap = self._col("settings").document(user_id).get()
        if not snap.exists:
            return {"matchAlerts": True, "recoveryAlerts": True}
        data = snap.to_dict() or {}
        return {
            "matchAlerts": bool(data.get("matchAlerts", True)),
            "recoveryAlerts": bool(data.get("recoveryAlerts", True)),
        }

    def save_settings(self, user_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "matchAlerts": bool(settings["matchAlerts"]),
            "recoveryAlerts": bool(settings["recoveryAlerts"]),
        }
        self._col("settings").document(user_id).set(payload)
        return payload

    def get_idempotency(self, user_id: str, endpoint: str, key: str) -> Optional[dict[str, Any]]:
        doc_id = f"{user_id}:{endpoint.strip('/').replace('/', '_')}:{key}"
        snap = self._col("idempotency").document(doc_id).get()
        return snap.to_dict() if snap.exists else None

    def save_idempotency(
        self,
        user_id: str,
        endpoint: str,
        key: str,
        payload_hash: str,
        response_json: str,
        status_code: int,
    ) -> None:
        doc_id = f"{user_id}:{endpoint.strip('/').replace('/', '_')}:{key}"
        self._col("idempotency").document(doc_id).set(
            {
                "user_id": user_id,
                "endpoint": endpoint,
                "idem_key": key,
                "payload_hash": payload_hash,
                "response_json": response_json,
                "status_code": status_code,
                "created_at": utc_iso(),
            }
        )

    def get_ai_cache(self, cache_key: str) -> Optional[dict[str, Any]]:
        snap = self._col("ai_cache").document(cache_key).get()
        if not snap.exists:
            return None
        return (snap.to_dict() or {}).get("value")

    def save_ai_cache(self, cache_key: str, value: dict[str, Any]) -> None:
        self._col("ai_cache").document(cache_key).set({"value": value, "created_at": utc_iso()})

    def create_analysis(self, record: dict[str, Any]) -> dict[str, Any]:
        self._col("analyses").document(record["id"]).set(record)
        return record

    def update_analysis(self, analysis_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        ref = self._col("analyses").document(analysis_id)
        updates = {**updates, "updated_at": updates.get("updated_at", utc_iso())}
        ref.set(updates, merge=True)
        return ref.get().to_dict() or updates

    def get_analysis(self, analysis_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("analyses").document(analysis_id).get()
        return snap.to_dict() if snap.exists else None

    def create_report(self, report: dict[str, Any]) -> dict[str, Any]:
        self._col("reports").document(report["id"]).set(report)
        return report

    def get_report(self, report_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("reports").document(report_id).get()
        return snap.to_dict() if snap.exists else None

    def update_report(
        self,
        report_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        ref = self._col("reports").document(report_id)

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> dict[str, Any]:
            snap = ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(report_id)
            cur = snap.to_dict() or {}
            if expected_updated_at is not None and cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Report changed. Refresh and retry.")
            merged = {**cur, **updates, "updated_at": updates.get("updated_at", utc_iso())}
            transaction.set(ref, merged)
            return merged

        return _tx(self._db.transaction())

    def list_reports(
        self,
        *,
        scope: str,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        kind: str = "",
        category: str = "",
        q: str = "",
        status: str = "",
        page: int = 1,
        page_size: int = 12,
        include_archived: bool = False,
        include_flagged: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("reports")
        if org_id is not None:
            query = query.where("org_id", "==", org_id)
        if scope == "mine" and user_id:
            query = query.where("user_id", "==", user_id)
        if kind:
            query = query.where("kind", "==", kind)
        if category:
            query = query.where("category", "==", category)
        if status:
            query = query.where("status", "==", status)
        docs = [d.to_dict() for d in query.limit(500).stream() if d.exists]
        items: list[dict[str, Any]] = []
        needle = q.strip().lower()
        for doc in docs:
            if scope != "mine":
                if not include_archived and doc.get("status") == "archived":
                    continue
                if not include_flagged and (doc.get("is_flagged") or doc.get("moderation_status") == "removed"):
                    continue
            if needle:
                hay = " ".join(str(doc.get(k, "")) for k in ("name", "campus", "building", "location", "id")).lower()
                if needle not in hay:
                    continue
            items.append(doc)
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        total = len(items)
        start = max(0, (page - 1) * page_size)
        return items[start : start + page_size], total

    def list_match_candidates(
        self,
        *,
        org_id: str,
        target_kind: str,
        category: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        docs = [
            d.to_dict()
            for d in self._col("reports")
            .where("org_id", "==", org_id)
            .where("kind", "==", target_kind)
            .limit(200)
            .stream()
            if d.exists
        ]
        filtered = [
            d
            for d in docs
            if d.get("status") in ("open", "matched")
            and not d.get("is_flagged")
            and d.get("moderation_status", "clear") != "removed"
            and (d.get("category") == category or d.get("category") == "Other" or category == "Other")
        ]
        filtered.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return filtered[:limit]

    def find_user_duplicate_reports(
        self,
        org_id: str,
        user_id: str,
        kind: str,
        name_norm: str,
        date: str,
    ) -> list[dict[str, Any]]:
        docs = [
            d.to_dict()
            for d in self._col("reports")
            .where("org_id", "==", org_id)
            .where("user_id", "==", user_id)
            .where("kind", "==", kind)
            .limit(50)
            .stream()
            if d.exists
        ]
        return [
            d
            for d in docs
            if d.get("name_norm") == name_norm and d.get("date") == date and d.get("status") != "archived"
        ][:5]

    def upsert_match(self, match: dict[str, Any]) -> dict[str, Any]:
        existing = list(
            self._col("matches")
            .where("lost_id", "==", match["lost_id"])
            .where("found_id", "==", match["found_id"])
            .limit(1)
            .stream()
        )
        if existing:
            ref = existing[0].reference
            cur = existing[0].to_dict() or {}
            updated = {
                **cur,
                "score": match["score"],
                "strength": match["strength"],
                "metrics": match["metrics"],
                "explanation": match["explanation"],
                "updated_at": match["updated_at"],
            }
            ref.set(updated)
            return updated
        self._col("matches").document(match["id"]).set(match)
        return match

    def get_match(self, match_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("matches").document(match_id).get()
        return snap.to_dict() if snap.exists else None

    def update_match(
        self,
        match_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        ref = self._col("matches").document(match_id)

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> dict[str, Any]:
            snap = ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(match_id)
            cur = snap.to_dict() or {}
            if expected_updated_at is not None and cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Match changed. Refresh and retry.")
            merged = {**cur, **updates, "updated_at": updates.get("updated_at", utc_iso())}
            transaction.set(ref, merged)
            return merged

        return _tx(self._db.transaction())

    def list_matches(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        strength: str = "",
        category: str = "",
        date: str = "",
        status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("matches")
        if org_id is not None:
            query = query.where("org_id", "==", org_id)
        docs = [d.to_dict() for d in query.limit(500).stream() if d.exists]
        items: list[dict[str, Any]] = []
        needle = q.strip().lower()
        for d in docs:
            if user_id is not None and user_id not in (d.get("lost_user_id"), d.get("found_user_id")):
                continue
            if strength and d.get("strength") != strength:
                continue
            if category and d.get("category") != category:
                continue
            if status and d.get("status") != status:
                continue
            if date and not str(d.get("created_at", "")).startswith(date):
                continue
            if needle and needle not in str(d.get("id", "")).lower():
                lost = self.get_report(d["lost_id"]) or {}
                found = self.get_report(d["found_id"]) or {}
                if needle not in (str(lost.get("name", "")) + " " + str(found.get("name", ""))).lower():
                    continue
            items.append(d)
        items.sort(key=lambda x: (float(x.get("score", 0)), x.get("created_at", "")), reverse=True)
        total = len(items)
        start = max(0, (page - 1) * page_size)
        return items[start : start + page_size], total

    def create_or_get_claim(self, claim: dict[str, Any]) -> dict[str, Any]:
        existing = list(
            self._col("claims")
            .where("match_id", "==", claim["match_id"])
            .where("claimant_id", "==", claim["claimant_id"])
            .limit(1)
            .stream()
        )
        if existing:
            return existing[0].to_dict() or claim
        self._col("claims").document(claim["id"]).set(claim)
        return claim

    def get_claim(self, claim_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("claims").document(claim_id).get()
        return snap.to_dict() if snap.exists else None

    def update_claim(
        self,
        claim_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
        allowed_statuses: Optional[tuple[str, ...]] = None,
    ) -> dict[str, Any]:
        ref = self._col("claims").document(claim_id)

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> dict[str, Any]:
            snap = ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(claim_id)
            cur = snap.to_dict() or {}
            if expected_updated_at is not None and cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Claim changed. Refresh and retry.")
            if allowed_statuses is not None and cur.get("status") not in allowed_statuses:
                raise ConflictError(f"Invalid transition from status '{cur.get('status')}'.")
            merged = {**cur, **updates, "updated_at": updates.get("updated_at", utc_iso())}
            transaction.set(ref, merged)
            return merged

        return _tx(self._db.transaction())

    def approve_claim_atomic(
        self,
        claim_id: str,
        expected_updated_at: str,
        approved_at: str,
        reviewer_id: str,
        recovery: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
        claim_ref = self._col("claims").document(claim_id)
        rec_ref = self._col("recoveries").document(recovery["id"])

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
            # Firestore transactions require ALL reads before ANY writes.
            snap = claim_ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(claim_id)
            cur = snap.to_dict() or {}
            if cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Claim record changed. Refresh and retry.")
            if cur.get("status") not in ("submitted", "under_review", "needs_more_info"):
                raise ConflictError(f"Claim cannot be approved from status '{cur.get('status')}'.")

            competing_docs = list(self._col("claims").where("found_id", "==", cur["found_id"]).stream())
            for cd in competing_docs:
                cdata = cd.to_dict() or {}
                if cdata.get("id") != claim_id and cdata.get("status") == "approved":
                    raise ConflictError("Another claim for this item has already been approved.")

            match_ref = self._col("matches").document(cur["match_id"])
            msnap = match_ref.get(transaction=transaction)
            report_snaps: list[tuple[Any, dict[str, Any]]] = []
            for rep_id in (cur["lost_id"], cur["found_id"]):
                rref = self._col("reports").document(rep_id)
                rsnap = rref.get(transaction=transaction)
                if rsnap.exists:
                    report_snaps.append((rref, rsnap.to_dict() or {}))
            existing_rec_docs = list(self._col("recoveries").where("match_id", "==", recovery["match_id"]).limit(1).stream())

            # All writes below
            history = list(cur.get("history", []))
            history.append({"label": f"Claim approved by reviewer {reviewer_id}", "at": approved_at})
            updated_claim = {
                **cur,
                "status": "approved",
                "is_suspicious": False,
                "updated_at": approved_at,
                "history": history,
            }
            transaction.set(claim_ref, updated_claim)

            rejected_claimants: list[str] = []
            for cd in competing_docs:
                cdata = cd.to_dict() or {}
                if cdata.get("id") != claim_id and cdata.get("status") in ("pending", "needs_more_info", "submitted", "under_review"):
                    chist = list(cdata.get("history", []))
                    chist.append({"label": "Closed: another verified claim approved", "at": approved_at})
                    transaction.set(
                        cd.reference,
                        {**cdata, "status": "rejected", "updated_at": approved_at, "history": chist},
                    )
                    rejected_claimants.append(cdata["claimant_id"])

            if msnap.exists:
                mdata = msnap.to_dict() or {}
                transaction.set(match_ref, {**mdata, "status": "closed", "updated_at": approved_at})

            for rref, rdata in report_snaps:
                tl = list(rdata.get("timeline", []))
                tl.append({"label": "Ownership approved · Handover ready", "at": approved_at})
                transaction.set(
                    rref,
                    {**rdata, "status": "recovery_pending", "timeline": tl, "updated_at": approved_at},
                )
            if existing_rec_docs:
                er_ref = existing_rec_docs[0].reference
                er_data = existing_rec_docs[0].to_dict() or {}
                rec_payload = {
                    **er_data,
                    "claim_id": claim_id,
                    "claimant_id": recovery["claimant_id"],
                    "collection_status": recovery["collection_status"],
                    "events": recovery["events"],
                    "handover_instructions": recovery["handover_instructions"],
                    "handover_code_hash": recovery["handover_code_hash"],
                    "handover_code_enc": recovery["handover_code_enc"],
                    "handover_expires_at": recovery["handover_expires_at"],
                    "handover_attempts": 0,
                    "handover_redeemed_at": None,
                    "updated_at": approved_at,
                }
                transaction.set(er_ref, rec_payload)
            else:
                rec_payload = {
                    **recovery,
                    "org_id": recovery.get("org_id", cur.get("org_id", "org-default")),
                    "claim_id": claim_id,
                    "handover_attempts": 0,
                    "handover_redeemed_at": None,
                    "dispute_status": "none",
                    "dispute_reason": "",
                    "updated_at": approved_at,
                }
                transaction.set(rec_ref, rec_payload)
            return updated_claim, rec_payload, rejected_claimants

        return _tx(self._db.transaction())

    def list_claims(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        status: str = "",
        suspicious_only: bool = False,
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("claims")
        if org_id is not None:
            query = query.where("org_id", "==", org_id)
        if user_id is not None:
            query = query.where("claimant_id", "==", user_id)
        if status:
            query = query.where("status", "==", status)
        docs = [d.to_dict() for d in query.limit(500).stream() if d.exists]
        items: list[dict[str, Any]] = []
        needle = q.strip().lower()
        for d in docs:
            if suspicious_only and not d.get("is_suspicious"):
                continue
            if needle and needle not in (str(d.get("item_name", "")) + " " + str(d.get("id", ""))).lower():
                continue
            items.append(d)
        items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        total = len(items)
        start = max(0, (page - 1) * page_size)
        return items[start : start + page_size], total

    def create_notification(self, notification: dict[str, Any]) -> dict[str, Any]:
        if notification.get("dedupe_key"):
            existing = list(
                self._col("notifications")
                .where("user_id", "==", notification["user_id"])
                .where("dedupe_key", "==", notification["dedupe_key"])
                .limit(1)
                .stream()
            )
            if existing:
                return existing[0].to_dict() or notification
        self._col("notifications").document(notification["id"]).set(notification)
        return notification

    def get_notification(self, notification_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("notifications").document(notification_id).get()
        return snap.to_dict() if snap.exists else None

    def update_notification(self, notification_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        ref = self._col("notifications").document(notification_id)
        ref.set({"read": bool(updates["read"])}, merge=True)
        return ref.get().to_dict() or {}

    def list_notifications(
        self,
        *,
        user_id: str,
        read: Optional[bool] = None,
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        docs = [
            d.to_dict()
            for d in self._col("notifications").where("user_id", "==", user_id).limit(500).stream()
            if d.exists
        ]
        if read is not None:
            docs = [d for d in docs if bool(d.get("read")) is read]
        docs.sort(key=lambda x: x.get("at", ""), reverse=True)
        total = len(docs)
        start = max(0, (page - 1) * page_size)
        return docs[start : start + page_size], total

    def count_unread_notifications(self, user_id: str) -> int:
        docs = self._col("notifications").where("user_id", "==", user_id).where("read", "==", False).stream()
        return sum(1 for _ in docs)

    def create_recovery(self, recovery: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_recovery_by_match(recovery["match_id"])
        if existing:
            return existing
        self._col("recoveries").document(recovery["id"]).set(recovery)
        return recovery

    def get_recovery(self, recovery_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("recoveries").document(recovery_id).get()
        return snap.to_dict() if snap.exists else None

    def get_recovery_by_match(self, match_id: str) -> Optional[dict[str, Any]]:
        docs = list(self._col("recoveries").where("match_id", "==", match_id).limit(1).stream())
        return docs[0].to_dict() if docs else None

    def update_recovery(
        self,
        recovery_id: str,
        updates: dict[str, Any],
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        ref = self._col("recoveries").document(recovery_id)

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> dict[str, Any]:
            snap = ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(recovery_id)
            cur = snap.to_dict() or {}
            if expected_updated_at is not None and cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Recovery record changed. Refresh and retry.")
            merged = {**cur, **updates, "updated_at": updates.get("updated_at", utc_iso())}
            transaction.set(ref, merged)
            return merged

        return _tx(self._db.transaction())

    def redeem_handover_atomic(
        self,
        recovery_id: str,
        redeemed_at: str,
        redeemer_id: str,
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        ref = self._col("recoveries").document(recovery_id)

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> dict[str, Any]:
            # All reads before any writes
            snap = ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(recovery_id)
            cur = snap.to_dict() or {}
            if expected_updated_at is not None and cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Recovery record changed. Refresh and retry.")
            if cur.get("handover_redeemed_at") is not None or cur.get("collection_status") == "Item returned":
                raise ConflictError("Handover code has already been redeemed.")
            if cur.get("collection_status") != "Handover ready":
                raise ConflictError("Recovery is not in a handover-ready state.")

            report_snaps: list[tuple[Any, dict[str, Any]]] = []
            for rep_id in (cur["lost_id"], cur["found_id"]):
                rref = self._col("reports").document(rep_id)
                rsnap = rref.get(transaction=transaction)
                if rsnap.exists:
                    report_snaps.append((rref, rsnap.to_dict() or {}))

            events = list(cur.get("events", []))
            if not any(e.get("label") == "Item returned" for e in events):
                events.append({"label": "Item returned", "at": redeemed_at})

            updated = {
                **cur,
                "collection_status": "Item returned",
                "events": events,
                "handover_code_enc": None,
                "handover_redeemed_at": redeemed_at,
                "updated_at": redeemed_at,
            }
            transaction.set(ref, updated)

            for rref, rdata in report_snaps:
                tl = list(rdata.get("timeline", []))
                tl.append({"label": f"Item returned · Verified by {redeemer_id}", "at": redeemed_at})
                transaction.set(rref, {**rdata, "status": "returned", "timeline": tl, "updated_at": redeemed_at})
            return updated

        return _tx(self._db.transaction())

    def list_recoveries(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        status: str = "",
        dispute_only: bool = False,
        dispute_status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("recoveries")
        if org_id is not None:
            query = query.where("org_id", "==", org_id)
        docs = [d.to_dict() for d in query.limit(500).stream() if d.exists]
        items: list[dict[str, Any]] = []
        needle = q.strip().lower()
        for d in docs:
            if user_id is not None and user_id not in (d.get("claimant_id"), d.get("finder_id")):
                continue
            if status and d.get("collection_status") != status:
                continue
            if dispute_only and d.get("dispute_status", "none") == "none":
                continue
            if dispute_status and d.get("dispute_status", "none") != dispute_status:
                continue
            if needle and needle not in (str(d.get("item_name", "")) + " " + str(d.get("id", ""))).lower():
                continue
            items.append(d)
        items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        total = len(items)
        start = max(0, (page - 1) * page_size)
        return items[start : start + page_size], total

    def upsert_workflow(self, workflow: dict[str, Any]) -> dict[str, Any]:
        self._col("workflows").document(workflow["id"]).set(workflow, merge=True)
        return workflow

    def get_workflow(self, workflow_id: str) -> Optional[dict[str, Any]]:
        snap = self._col("workflows").document(workflow_id).get()
        return snap.to_dict() if snap.exists else None

    def create_execution(self, execution: dict[str, Any]) -> dict[str, Any]:
        self._col("executions").document(execution["id"]).set(execution)
        return execution

    def update_execution(self, execution_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        ref = self._col("executions").document(execution_id)
        ref.set(updates, merge=True)
        return ref.get().to_dict() or updates

    def list_executions(
        self,
        *,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        agent: str = "",
        workflow_id: str = "",
        status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("executions")
        if org_id is not None:
            query = query.where("org_id", "==", org_id)
        if user_id is not None:
            query = query.where("owner_user_id", "==", user_id)
        if agent:
            query = query.where("agent", "==", agent)
        if workflow_id:
            query = query.where("workflow_id", "==", workflow_id)
        docs = [d.to_dict() for d in query.limit(500).stream() if d.exists]
        items: list[dict[str, Any]] = []
        needle = q.strip().lower()
        for d in docs:
            if status and d.get("status") != status:
                continue
            if needle and needle not in (str(d.get("task", "")) + " " + str(d.get("id", "")) + " " + str(d.get("workflow_id", ""))).lower():
                continue
            items.append(d)
        items.sort(key=lambda x: x.get("started_at", ""), reverse=True)
        total = len(items)
        start = max(0, (page - 1) * page_size)
        return items[start : start + page_size], total

    def list_workflow_ids(self, org_id: Optional[str] = None, user_id: Optional[str] = None) -> list[str]:
        query = self._col("executions")
        if org_id is not None:
            query = query.where("org_id", "==", org_id)
        if user_id is not None:
            query = query.where("owner_user_id", "==", user_id)
        docs = [d.to_dict() for d in query.limit(300).stream() if d.exists]
        docs.sort(key=lambda x: x.get("started_at", ""), reverse=True)
        seen: list[str] = []
        for d in docs:
            wf = d.get("workflow_id")
            if wf and wf not in seen:
                seen.append(wf)
        return seen[:50]

    def summarize_executions(
        self,
        org_id: Optional[str] = None,
        user_id: Optional[str] = None,
        workflow_id: str = "",
    ) -> list[dict[str, Any]]:
        items, _ = self.list_executions(org_id=org_id, user_id=user_id, workflow_id=workflow_id, page=1, page_size=500)
        return items

    def append_audit_log(self, entry: dict[str, Any]) -> None:
        self._col("audit_logs").document(entry["id"]).set(entry)

    def get_user_dashboard_counts(self, org_id: str, user_id: str) -> dict[str, int]:
        reports = [
            d.to_dict()
            for d in self._col("reports").where("org_id", "==", org_id).where("user_id", "==", user_id).stream()
            if d.exists
        ]
        active_reports = sum(
            1 for r in reports if r.get("status") in ("open", "matched", "recovery_pending", "under_moderation")
        )
        matches, _ = self.list_matches(org_id=org_id, user_id=user_id, page=1, page_size=500)
        potential_matches = sum(1 for m in matches if m.get("status") != "closed")
        claims, _ = self.list_claims(org_id=org_id, user_id=user_id, page=1, page_size=500)
        pending_verification = sum(
            1 for c in claims if c.get("status") in ("pending", "needs_more_info", "submitted", "under_review")
        )
        recoveries, _ = self.list_recoveries(org_id=org_id, user_id=user_id, page=1, page_size=500)
        recovered_items = sum(1 for r in recoveries if r.get("collection_status") == "Item returned")
        return {
            "activeReports": active_reports,
            "potentialMatches": potential_matches,
            "pendingVerification": pending_verification,
            "recoveredItems": recovered_items,
        }

    def get_admin_statistics(self, org_id: str) -> dict[str, Any]:
        reports = [d.to_dict() for d in self._col("reports").where("org_id", "==", org_id).limit(1000).stream() if d.exists]
        claims = [d.to_dict() for d in self._col("claims").where("org_id", "==", org_id).limit(1000).stream() if d.exists]
        matches = [d.to_dict() for d in self._col("matches").where("org_id", "==", org_id).limit(1000).stream() if d.exists]
        recoveries = [
            d.to_dict() for d in self._col("recoveries").where("org_id", "==", org_id).limit(1000).stream() if d.exists
        ]
        counts: dict[str, int] = {}
        heat: dict[tuple[str, str], dict[str, Any]] = {}
        for r in reports:
            cat = r.get("category", "Other")
            counts[cat] = counts.get(cat, 0) + 1
            if r.get("status") != "archived":
                key = (r.get("campus", "Campus"), r.get("building") or "General")
                cell = heat.setdefault(
                    key,
                    {"campus": key[0], "building": key[1], "totalReports": 0, "lostCount": 0, "foundCount": 0, "returnedCount": 0},
                )
                cell["totalReports"] += 1
                if r.get("kind") == "lost":
                    cell["lostCount"] += 1
                else:
                    cell["foundCount"] += 1
                if r.get("status") == "returned":
                    cell["returnedCount"] += 1
        by_cat = [{"label": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        returned = [r for r in recoveries if r.get("collection_status") == "Item returned"]
        rec_rate = round((len(returned) / len(recoveries)) * 100.0, 1) if recoveries else 0.0
        accepted_match_ids = {
            c.get("match_id") for c in claims if c.get("status") in ("submitted", "under_review", "approved", "needs_more_info")
        }
        match_rate = round((len(accepted_match_ids) / len(matches)) * 100.0, 1) if matches else 0.0
        heat_list = sorted(heat.values(), key=lambda x: (-x["totalReports"], x["campus"]))[:12]
        return {
            "reports": len(reports),
            "openClaims": sum(1 for c in claims if c.get("status") in ("pending", "needs_more_info", "submitted", "under_review")),
            "awaitingRecovery": sum(1 for r in recoveries if r.get("collection_status") != "Item returned"),
            "disputes": sum(1 for r in recoveries if r.get("dispute_status", "none") != "none"),
            "byCategory": by_cat,
            "recoveryRatePercent": rec_rate,
            "avgRecoveryHours": None,
            "matchAcceptanceRatePercent": match_rate,
            "avgAgentProcessingMs": None,
            "locationHeatmap": heat_list,
        }

    def user_has_report_access(self, org_id: str, user_id: str, report_id: str) -> bool:
        for field in ("lost_id", "found_id"):
            docs = (
                self._col("matches")
                .where("org_id", "==", org_id)
                .where(field, "==", report_id)
                .limit(20)
                .stream()
            )
            for doc in docs:
                d = doc.to_dict() or {}
                if user_id in (d.get("lost_user_id"), d.get("found_user_id")):
                    return True
        notifs = list(
            self._col("notifications")
            .where("org_id", "==", org_id)
            .where("user_id", "==", user_id)
            .where("report_id", "==", report_id)
            .limit(1)
            .stream()
        )
        return len(notifs) > 0

    def consume_ai_quota(self, date_str: str, user_id: str, per_user_limit: int, global_limit: int) -> tuple[bool, str]:
        g_ref = self._col("daily_ai_quotas").document(f"{date_str}:__global__")
        u_ref = self._col("daily_ai_quotas").document(f"{date_str}:user:{user_id}")

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> tuple[bool, str]:
            g_snap = g_ref.get(transaction=transaction)
            u_snap = u_ref.get(transaction=transaction)
            g_cnt = int((g_snap.to_dict() or {}).get("count", 0)) if g_snap.exists else 0
            u_cnt = int((u_snap.to_dict() or {}).get("count", 0)) if u_snap.exists else 0
            if g_cnt >= global_limit:
                return False, "Global daily AI processing budget reached. Enter item details manually."
            if u_cnt >= per_user_limit:
                return False, "Daily per-user AI analysis quota reached. Enter item details manually."
            transaction.set(g_ref, {"date_str": date_str, "scope_key": "__global__", "count": g_cnt + 1})
            transaction.set(u_ref, {"date_str": date_str, "scope_key": f"user:{user_id}", "count": u_cnt + 1})
            return True, ""

        return _tx(self._db.transaction())

    def check_rate_limit(self, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        if limit <= 0:
            return False, max(1, window_seconds)
        win = max(1, int(window_seconds))
        now_ts = int(time.time())
        slot = now_ts // win
        exp_ts = (slot + 1) * win
        safe_key = key.replace("/", "_")
        ref = self._col("rate_limit_buckets").document(f"{safe_key}:{slot}")

        @firestore.transactional
        def _tx(transaction: firestore.Transaction) -> tuple[bool, int]:
            snap = ref.get(transaction=transaction)
            cur = int((snap.to_dict() or {}).get("count", 0)) if snap.exists else 0
            if cur >= limit:
                return False, max(1, exp_ts - now_ts)
            transaction.set(ref, {"bucket_key": key, "window_slot": slot, "count": cur + 1, "expires_at": exp_ts})
            return True, 0

        return _tx(self._db.transaction())

    def run_retention_sweep(self, org_id: str, retention_days: int, now_iso: str) -> tuple[dict[str, int], list[str]]:
        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        cutoff_iso = utc_iso(now_dt - timedelta(days=retention_days))
        media_keys: list[str] = []
        purged_sessions = 0
        for doc in self._col("sessions").where("expires_at", "<", now_iso).limit(500).stream():
            doc.reference.delete()
            purged_sessions += 1
        archived_reports = 0
        for doc in self._col("reports").where("org_id", "==", org_id).limit(500).stream():
            d = doc.to_dict() or {}
            if d.get("status") in ("open", "matched", "under_moderation") and d.get("created_at", "") < cutoff_iso:
                doc.reference.set({"status": "archived", "updated_at": now_iso}, merge=True)
                archived_reports += 1
            elif d.get("status") in ("archived", "returned") and d.get("updated_at", "") < cutoff_iso and d.get("proof_key"):
                media_keys.append(d["proof_key"])
                doc.reference.set({"proof_key": None, "private_features": "", "private_marks": ""}, merge=True)
        for doc in self._col("recoveries").where("org_id", "==", org_id).where("collection_status", "==", "Handover ready").limit(500).stream():
            d = doc.to_dict() or {}
            if d.get("handover_expires_at") and d["handover_expires_at"] < now_iso:
                doc.reference.set({"handover_code_enc": None, "collection_status": "Handover expired"}, merge=True)
        purged_notifications = 0
        for doc in self._col("notifications").where("org_id", "==", org_id).where("read", "==", True).limit(500).stream():
            d = doc.to_dict() or {}
            if d.get("at", "") < cutoff_iso:
                doc.reference.delete()
                purged_notifications += 1
        purged_cache = 0
        for doc in self._col("ai_cache").where("created_at", "<", cutoff_iso).limit(500).stream():
            doc.reference.delete()
            purged_cache += 1
        return (
            {
                "purgedSessions": purged_sessions,
                "archivedReports": archived_reports,
                "scrubbedMedia": len(media_keys),
                "purgedNotifications": purged_notifications,
                "purgedAiCache": purged_cache,
            },
            media_keys,
        )


def create_repository(settings: Settings):
    """Instantiate configured persistence repository and ensure default organization exists."""
    if settings.storage_backend == "firestore":
        repo = FirestoreRepository(
            project_id=settings.firestore_project_id or None,
            prefix=settings.firestore_collection_prefix,
        )
    else:
        from app.storage.sqlite_repo import SQLiteRepository

        repo = SQLiteRepository(settings.sqlite_path)
    repo.init_schema()
    repo.ensure_organization(
        {
            "id": settings.default_org_id,
            "slug": "default",
            "name": settings.default_org_name,
            "retention_days": settings.default_retention_days,
            "privacy_policy_version": settings.privacy_policy_version,
            "created_at": utc_iso(),
        }
    )
    return repo
