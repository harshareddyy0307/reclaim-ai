"""Google Cloud Firestore repository for production persistence."""

from __future__ import annotations

import json
from typing import Any, Optional

from google.cloud import firestore

from app.config import Settings
from app.security import utc_iso
from app.storage.base import ConflictError


class FirestoreRepository:
    """Firestore implementation of Repository with atomic transactions."""

    def __init__(self, project_id: Optional[str] = None, prefix: str = "reclaim_") -> None:
        self._db = firestore.Client(project=project_id or None)
        self._prefix = prefix

    def _col(self, name: str):
        return self._db.collection(f"{self._prefix}{name}")

    def init_schema(self) -> None:
        # Firestore is schemaless; indexes are declared in firestore.indexes.json if needed.
        return None

    def ping(self) -> bool:
        try:
            list(self._col("users").limit(1).stream())
            return True
        except Exception:
            return False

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
            "name": user["name"],
            "email": user["email"].strip().lower(),
            "role": user["role"],
            "auth_provider": user.get("auth_provider", "firebase"),
            "created_at": user.get("created_at") or utc_iso(),
        }
        if user.get("password_hash") is not None:
            payload["password_hash"] = user["password_hash"]
        elif existing.exists:
            payload["password_hash"] = existing.to_dict().get("password_hash")
        doc_ref.set(payload, merge=True)
        return doc_ref.get().to_dict() or payload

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
        user_id: Optional[str] = None,
        kind: str = "",
        category: str = "",
        q: str = "",
        status: str = "",
        page: int = 1,
        page_size: int = 12,
        include_archived: bool = False,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("reports")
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
            if scope != "mine" and not include_archived and doc.get("status") == "archived":
                continue
            if needle:
                hay = " ".join(
                    str(doc.get(k, "")) for k in ("name", "campus", "building", "location", "id")
                ).lower()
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
        target_kind: str,
        category: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        docs = [
            d.to_dict()
            for d in self._col("reports").where("kind", "==", target_kind).limit(200).stream()
            if d.exists
        ]
        filtered = [
            d
            for d in docs
            if d.get("status") in ("open", "matched")
            and (d.get("category") == category or d.get("category") == "Other" or category == "Other")
        ]
        filtered.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return filtered[:limit]

    def find_user_duplicate_reports(
        self,
        user_id: str,
        kind: str,
        name_norm: str,
        date: str,
    ) -> list[dict[str, Any]]:
        docs = [
            d.to_dict()
            for d in self._col("reports")
            .where("user_id", "==", user_id)
            .where("kind", "==", kind)
            .limit(50)
            .stream()
            if d.exists
        ]
        return [
            d
            for d in docs
            if d.get("name_norm") == name_norm
            and d.get("date") == date
            and d.get("status") != "archived"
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
        user_id: Optional[str] = None,
        strength: str = "",
        category: str = "",
        date: str = "",
        status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        docs = [d.to_dict() for d in self._col("matches").limit(500).stream() if d.exists]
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
            snap = claim_ref.get(transaction=transaction)
            if not snap.exists:
                raise KeyError(claim_id)
            cur = snap.to_dict() or {}
            if cur.get("updated_at") != expected_updated_at:
                raise ConflictError("Claim record changed. Refresh and retry.")
            if cur.get("status") not in ("submitted", "under_review"):
                raise ConflictError(f"Claim cannot be approved from status '{cur.get('status')}'.")

            # Check competing approved claims
            competing_docs = list(self._col("claims").where("found_id", "==", cur["found_id"]).stream())
            for cd in competing_docs:
                cdata = cd.to_dict() or {}
                if cdata.get("id") != claim_id and cdata.get("status") == "approved":
                    raise ConflictError("Another claim for this item has already been approved.")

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
                if cdata.get("id") != claim_id and cdata.get("status") in ("pending", "submitted", "under_review"):
                    chist = list(cdata.get("history", []))
                    chist.append({"label": "Closed: another verified claim approved", "at": approved_at})
                    transaction.set(
                        cd.reference,
                        {**cdata, "status": "rejected", "updated_at": approved_at, "history": chist},
                    )
                    rejected_claimants.append(cdata["claimant_id"])

            match_ref = self._col("matches").document(cur["match_id"])
            msnap = match_ref.get(transaction=transaction)
            if msnap.exists:
                mdata = msnap.to_dict() or {}
                transaction.set(match_ref, {**mdata, "status": "closed", "updated_at": approved_at})

            for rep_id in (cur["lost_id"], cur["found_id"]):
                rref = self._col("reports").document(rep_id)
                rsnap = rref.get(transaction=transaction)
                if rsnap.exists:
                    rdata = rsnap.to_dict() or {}
                    tl = list(rdata.get("timeline", []))
                    tl.append({"label": "Ownership approved · Handover ready", "at": approved_at})
                    transaction.set(
                        rref,
                        {**rdata, "status": "recovery_pending", "timeline": tl, "updated_at": approved_at},
                    )

            existing_rec_docs = list(self._col("recoveries").where("match_id", "==", recovery["match_id"]).limit(1).stream())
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
        user_id: Optional[str] = None,
        status: str = "",
        suspicious_only: bool = False,
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("claims")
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

            for rep_id in (cur["lost_id"], cur["found_id"]):
                rref = self._col("reports").document(rep_id)
                rsnap = rref.get(transaction=transaction)
                if rsnap.exists:
                    rdata = rsnap.to_dict() or {}
                    tl = list(rdata.get("timeline", []))
                    tl.append({"label": f"Item returned · Verified by {redeemer_id}", "at": redeemed_at})
                    transaction.set(rref, {**rdata, "status": "returned", "timeline": tl, "updated_at": redeemed_at})
            return updated

        return _tx(self._db.transaction())

    def list_recoveries(
        self,
        *,
        user_id: Optional[str] = None,
        status: str = "",
        dispute_only: bool = False,
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        docs = [d.to_dict() for d in self._col("recoveries").limit(500).stream() if d.exists]
        items: list[dict[str, Any]] = []
        needle = q.strip().lower()
        for d in docs:
            if user_id is not None and user_id not in (d.get("claimant_id"), d.get("finder_id")):
                continue
            if status and d.get("collection_status") != status:
                continue
            if dispute_only and d.get("dispute_status", "none") == "none":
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
        user_id: Optional[str] = None,
        agent: str = "",
        workflow_id: str = "",
        status: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 12,
    ) -> tuple[list[dict[str, Any]], int]:
        query = self._col("executions")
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

    def list_workflow_ids(self, user_id: Optional[str] = None) -> list[str]:
        query = self._col("executions")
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

    def summarize_executions(self, user_id: Optional[str] = None, workflow_id: str = "") -> list[dict[str, Any]]:
        items, _ = self.list_executions(user_id=user_id, workflow_id=workflow_id, page=1, page_size=500)
        return items

    def append_audit_log(self, entry: dict[str, Any]) -> None:
        self._col("audit_logs").document(entry["id"]).set(entry)

    def get_user_dashboard_counts(self, user_id: str) -> dict[str, int]:
        reports = [d.to_dict() for d in self._col("reports").where("user_id", "==", user_id).stream() if d.exists]
        active_reports = sum(1 for r in reports if r.get("status") in ("open", "matched", "recovery_pending"))
        matches, _ = self.list_matches(user_id=user_id, page=1, page_size=500)
        potential_matches = sum(1 for m in matches if m.get("status") != "closed")
        claims, _ = self.list_claims(user_id=user_id, page=1, page_size=500)
        pending_verification = sum(1 for c in claims if c.get("status") in ("pending", "submitted", "under_review"))
        recoveries, _ = self.list_recoveries(user_id=user_id, page=1, page_size=500)
        recovered_items = sum(1 for r in recoveries if r.get("collection_status") == "Item returned")
        return {
            "activeReports": active_reports,
            "potentialMatches": potential_matches,
            "pendingVerification": pending_verification,
            "recoveredItems": recovered_items,
        }

    def get_admin_statistics(self) -> dict[str, Any]:
        reports = [d.to_dict() for d in self._col("reports").limit(1000).stream() if d.exists]
        claims = [d.to_dict() for d in self._col("claims").limit(1000).stream() if d.exists]
        recoveries = [d.to_dict() for d in self._col("recoveries").limit(1000).stream() if d.exists]
        counts: dict[str, int] = {}
        for r in reports:
            cat = r.get("category", "Other")
            counts[cat] = counts.get(cat, 0) + 1
        by_cat = [{"label": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        return {
            "reports": len(reports),
            "openClaims": sum(1 for c in claims if c.get("status") in ("pending", "submitted", "under_review")),
            "awaitingRecovery": sum(1 for r in recoveries if r.get("collection_status") != "Item returned"),
            "disputes": sum(1 for r in recoveries if r.get("dispute_status", "none") != "none"),
            "byCategory": by_cat,
        }


def create_repository(settings: Settings):
    """Instantiate configured persistence repository."""
    if settings.storage_backend == "firestore":
        return FirestoreRepository(
            project_id=settings.firestore_project_id or None,
            prefix=settings.firestore_collection_prefix,
        )
    from app.storage.sqlite_repo import SQLiteRepository

    repo = SQLiteRepository(settings.sqlite_path)
    repo.init_schema()
    return repo
