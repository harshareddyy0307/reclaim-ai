"""Comprehensive tests for FirestoreRepository, GCSMediaStorage, organizations, auth, privacy, and quotas."""

from __future__ import annotations

import copy
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.observability import OperationalMetrics
from app.security import hash_password, rate_limiter, utc_iso, utc_now
from app.storage.base import ConflictError
from app.storage.firestore_repo import FirestoreRepository, create_repository
from app.storage.media import GCSMediaStorage, create_media_storage
from tests.conftest import login_as, make_test_image_bytes


class _FakeDocSnapshot:
    def __init__(self, ref: "_FakeDocRef", data: Optional[dict[str, Any]]) -> None:
        self.reference = ref
        self.id = ref.id
        self._data = copy.deepcopy(data) if data is not None else None

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> Optional[dict[str, Any]]:
        return copy.deepcopy(self._data)


class _FakeDocRef:
    def __init__(self, col: "_FakeCollection", doc_id: str) -> None:
        self._col = col
        self.id = doc_id

    def get(self, transaction: Optional["_FakeTransaction"] = None) -> _FakeDocSnapshot:
        if transaction is not None:
            transaction.assert_can_read()
        return _FakeDocSnapshot(self, self._col._docs.get(self.id))

    def set(self, payload: dict[str, Any], merge: bool = False) -> None:
        if merge and self.id in self._col._docs:
            merged = {**self._col._docs[self.id], **copy.deepcopy(payload)}
            self._col._docs[self.id] = merged
        else:
            self._col._docs[self.id] = copy.deepcopy(payload)

    def delete(self) -> None:
        self._col._docs.pop(self.id, None)


class _FakeQuery:
    def __init__(
        self,
        col: "_FakeCollection",
        filters: Optional[list[tuple[str, str, Any]]] = None,
        max_items: Optional[int] = None,
    ) -> None:
        self._col = col
        self._filters = filters or []
        self._max_items = max_items

    def where(self, field: str, op: str, value: Any) -> "_FakeQuery":
        return _FakeQuery(self._col, [*self._filters, (field, op, value)], self._max_items)

    def limit(self, count: int) -> "_FakeQuery":
        return _FakeQuery(self._col, self._filters, count)

    def stream(self) -> list[_FakeDocSnapshot]:
        out: list[_FakeDocSnapshot] = []
        for doc_id, data in list(self._col._docs.items()):
            matched = True
            for field, op, value in self._filters:
                actual = data.get(field)
                if op == "==":
                    if actual != value:
                        matched = False
                        break
                elif op == "<":
                    if actual is None or not (actual < value):
                        matched = False
                        break
                else:
                    raise ValueError(f"Unsupported filter op: {op}")
            if matched:
                out.append(_FakeDocSnapshot(_FakeDocRef(self._col, doc_id), data))
                if self._max_items is not None and len(out) >= self._max_items:
                    break
        return out


class _FakeCollection:
    def __init__(self, name: str) -> None:
        self.name = name
        self._docs: dict[str, dict[str, Any]] = {}

    def document(self, doc_id: str) -> _FakeDocRef:
        return _FakeDocRef(self, doc_id)

    def where(self, field: str, op: str, value: Any) -> _FakeQuery:
        return _FakeQuery(self, [(field, op, value)])

    def limit(self, count: int) -> _FakeQuery:
        return _FakeQuery(self, [], count)


class _FakeTransaction:
    def __init__(self) -> None:
        self._read_only = False
        self._max_attempts = 3
        self._id: Optional[bytes] = None
        self._wrote = False
        self._pending: list[tuple[str, _FakeDocRef, Any]] = []

    def _clean_up(self) -> None:
        self._wrote = False
        self._pending.clear()

    def _begin(self, retry_id: Optional[bytes] = None) -> None:
        self._id = retry_id or b"tx-1"
        self._wrote = False
        self._pending.clear()

    def assert_can_read(self) -> None:
        if self._wrote:
            raise ValueError("Firestore transactions require all reads to be executed before all writes.")

    def set(self, ref: _FakeDocRef, payload: dict[str, Any]) -> None:
        self._wrote = True
        self._pending.append(("set", ref, copy.deepcopy(payload)))

    def _commit(self) -> None:
        for op, ref, payload in self._pending:
            if op == "set":
                ref.set(payload)
        self._pending.clear()

    def _rollback(self) -> None:
        self._pending.clear()


class _FakeFirestoreDB:
    def __init__(self) -> None:
        self._cols: dict[str, _FakeCollection] = {}

    def collection(self, name: str) -> _FakeCollection:
        return self._cols.setdefault(name, _FakeCollection(name))

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction()


def test_firestore_repository_full_lifecycle_and_transactions(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_db = _FakeFirestoreDB()
    monkeypatch.setattr("app.storage.firestore_repo.firestore.Client", lambda project=None: fake_db)

    cfg = Settings(
        environment="test",
        secret_key="firestore-unit-test-secret-key-32chars",
        storage_backend="firestore",
        firestore_project_id="demo-proj",
    )
    repo = create_repository(cfg)
    assert isinstance(repo, FirestoreRepository)
    assert repo.ping() is True

    # Orgs & locations
    org = repo.get_organization_by_slug("default")
    assert org is not None and org["id"] == "org-default"
    assert len(repo.list_organizations()) == 1
    updated_org = repo.update_organization("org-default", {"name": "Reclaim Uni", "retention_days": 45})
    assert updated_org["name"] == "Reclaim Uni"
    assert updated_org["retention_days"] == 45

    loc = repo.create_location(
        {"id": "loc-1", "org_id": "org-default", "campus": "North campus", "building": "Library"}
    )
    assert repo.get_location("loc-1")["campus"] == "North campus"
    assert len(repo.list_locations("org-default")) == 1
    assert repo.update_location("loc-1", {"active": False})["active"] is False
    assert repo.list_locations("org-default", active_only=True) == []

    # Users, settings, sessions, idempotency, AI cache & analyses
    u1 = repo.upsert_user(
        {"id": "u-lost", "org_id": "org-default", "name": "Owner", "email": "owner@edu", "role": "user"}
    )
    u2 = repo.upsert_user(
        {"id": "u-finder", "org_id": "org-default", "name": "Finder", "email": "finder@edu", "role": "user"}
    )
    u3 = repo.upsert_user(
        {"id": "u-comp", "org_id": "org-default", "name": "Other", "email": "other@edu", "role": "user"}
    )
    assert repo.get_user_by_email("OWNER@EDU")["id"] == "u-lost"
    repo.update_user_consent("u-lost", "2026-12", utc_iso())
    repo.create_session({"token_hash": "th-1", "user_id": "u-lost", "expires_at": "2020-01-01T00:00:00Z"})
    assert repo.get_session("th-1")["user_id"] == "u-lost"
    repo.delete_session("th-1")
    assert repo.get_session("th-1") is None
    assert repo.save_settings("u-lost", {"matchAlerts": False, "recoveryAlerts": True})["matchAlerts"] is False

    repo.save_idempotency("u-lost", "/reports/lost", "k1", "ph1", '{"id":"r1"}', 201)
    assert repo.get_idempotency("u-lost", "/reports/lost", "k1")["status_code"] == 201
    repo.save_ai_cache("ck-1", {"category": "Electronics"})
    assert repo.get_ai_cache("ck-1") == {"category": "Electronics"}
    repo.create_analysis({"id": "ana-1", "user_id": "u-lost", "status": "queued", "updated_at": utc_iso()})
    assert repo.update_analysis("ana-1", {"status": "completed"})["status"] == "completed"
    assert repo.get_analysis("ana-1")["status"] == "completed"

    # Reports, matches, notifications & O(1) user_has_report_access
    now = utc_iso()
    lost_rep = repo.create_report(
        {
            "id": "rep-lost",
            "org_id": "org-default",
            "user_id": "u-lost",
            "kind": "lost",
            "name": "Silver Keychain",
            "name_norm": "silver keychain",
            "category": "Keys",
            "campus": "North campus",
            "date": "2026-10-10",
            "status": "open",
            "created_at": now,
            "updated_at": now,
            "timeline": [{"label": "Submitted", "at": now}],
        }
    )
    found_rep = repo.create_report(
        {
            "id": "rep-found",
            "org_id": "org-default",
            "user_id": "u-finder",
            "kind": "found",
            "name": "Silver Keychain",
            "name_norm": "silver keychain",
            "category": "Keys",
            "campus": "North campus",
            "date": "2026-10-10",
            "status": "open",
            "proof_key": "proofs/found-1.png",
            "created_at": now,
            "updated_at": now,
            "timeline": [{"label": "Submitted", "at": now}],
        }
    )
    assert repo.find_user_duplicate_reports("org-default", "u-lost", "lost", "silver keychain", "2026-10-10")
    assert len(repo.list_match_candidates(org_id="org-default", target_kind="found", category="Keys")) == 1
    assert repo.update_report("rep-lost", {"status": "matched"}, expected_updated_at=now)["status"] == "matched"
    with pytest.raises(ConflictError):
        repo.update_report("rep-lost", {"status": "open"}, expected_updated_at="stale")

    match = repo.upsert_match(
        {
            "id": "m-1",
            "org_id": "org-default",
            "lost_id": lost_rep["id"],
            "found_id": found_rep["id"],
            "lost_user_id": u1["id"],
            "found_user_id": u2["id"],
            "category": "Keys",
            "score": 88.0,
            "strength": "strong",
            "status": "open",
            "metrics": {"image": 80, "description": 90, "location": 100, "timestamp": 100},
            "explanation": {"summary": "Strong", "matchedSignals": [], "missingEvidence": []},
            "created_at": now,
            "updated_at": now,
        }
    )
    repo.upsert_match({**match, "score": 91.0})
    assert repo.get_match("m-1")["score"] == 91.0
    assert repo.user_has_report_access("org-default", "u-lost", "rep-found") is True
    assert repo.user_has_report_access("org-default", "u-comp", "rep-found") is False

    repo.create_notification(
        {
            "id": "n-1",
            "org_id": "org-default",
            "user_id": "u-comp",
            "kind": "match",
            "title": "Match notice",
            "body": "Check report",
            "report_id": "rep-found",
            "dedupe_key": "d-1",
            "at": "2020-01-01T00:00:00Z",
            "read": True,
        }
    )
    assert repo.user_has_report_access("org-default", "u-comp", "rep-found") is True
    assert repo.count_unread_notifications("u-comp") == 0

    # Claims + strict transactional approve_claim_atomic (including competing needs_more_info closure)
    c1 = repo.create_or_get_claim(
        {
            "id": "c-1",
            "org_id": "org-default",
            "match_id": "m-1",
            "lost_id": "rep-lost",
            "found_id": "rep-found",
            "claimant_id": "u-lost",
            "item_name": "Silver Keychain",
            "status": "submitted",
            "history": [],
            "created_at": now,
            "updated_at": now,
        }
    )
    repo.create_or_get_claim(
        {
            "id": "c-2",
            "org_id": "org-default",
            "match_id": "m-2",
            "lost_id": "rep-lost",
            "found_id": "rep-found",
            "claimant_id": "u-comp",
            "item_name": "Silver Keychain",
            "status": "needs_more_info",
            "history": [],
            "created_at": now,
            "updated_at": now,
        }
    )
    approved_claim, rec, rejected_ids = repo.approve_claim_atomic(
        claim_id=c1["id"],
        expected_updated_at=now,
        approved_at=now,
        reviewer_id="admin-1",
        recovery={
            "id": "rec-1",
            "org_id": "org-default",
            "match_id": "m-1",
            "lost_id": "rep-lost",
            "found_id": "rep-found",
            "claimant_id": "u-lost",
            "finder_id": "u-finder",
            "item_name": "Silver Keychain",
            "collection_status": "Handover ready",
            "events": [{"label": "Handover ready", "at": now}],
            "handover_instructions": "Desk A",
            "handover_code_hash": "hash",
            "handover_code_enc": "enc",
            "handover_expires_at": "2099-01-01T00:00:00Z",
            "created_at": now,
        },
    )
    assert approved_claim["status"] == "approved"
    assert rec["collection_status"] == "Handover ready"
    assert rejected_ids == ["u-comp"]
    assert repo.get_claim("c-2")["status"] == "rejected"

    # Update recovery & transactional redeem_handover_atomic (reads before writes verified)
    repo.update_recovery("rec-1", {"dispute_status": "open"}, expected_updated_at=now)
    _, total_disp = repo.list_recoveries(org_id="org-default", dispute_only=True, dispute_status="open")
    assert total_disp == 1
    _, total_res = repo.list_recoveries(org_id="org-default", dispute_only=True, dispute_status="resolved")
    assert total_res == 0
    repo.update_recovery("rec-1", {"dispute_status": "resolved", "collection_status": "Handover ready", "updated_at": now})
    redeemed = repo.redeem_handover_atomic("rec-1", utc_iso(), "admin-1")
    assert redeemed["collection_status"] == "Item returned"
    assert repo.get_report("rep-lost")["status"] == "returned"

    # Workflows, executions, quotas, rate limit, dashboard, stats
    repo.upsert_workflow({"id": "wf-1", "org_id": "org-default", "status": "completed"})
    assert repo.get_workflow("wf-1")["status"] == "completed"
    repo.create_execution({"id": "ex-1", "org_id": "org-default", "workflow_id": "wf-1", "owner_user_id": "u-lost", "agent": "Matching Agent", "status": "completed", "started_at": now})
    assert repo.list_workflow_ids(org_id="org-default") == ["wf-1"]
    assert len(repo.summarize_executions(org_id="org-default")) == 1

    ok1, _ = repo.consume_ai_quota("2026-12-09", "u-lost", per_user_limit=1, global_limit=5)
    ok2, msg2 = repo.consume_ai_quota("2026-12-09", "u-lost", per_user_limit=1, global_limit=5)
    assert ok1 is True and ok2 is False and "Daily per-user" in msg2

    assert repo.check_rate_limit("k", 2, 60)[0] is True
    assert repo.check_rate_limit("k", 2, 60)[0] is True
    assert repo.check_rate_limit("k", 2, 60)[0] is False

    dash = repo.get_user_dashboard_counts("org-default", "u-lost")
    assert dash["recoveredItems"] == 1
    stats = repo.get_admin_statistics("org-default")
    assert stats["reports"] == 2

    # Export, GDPR delete & retention sweep
    exported = repo.export_user_data("u-lost", "org-default")
    assert exported["account"]["email"] == "owner@edu"
    deleted_media = repo.delete_user_account_data("u-comp", "org-default", utc_iso())
    assert isinstance(deleted_media, list)

    repo.save_ai_cache("old-ck", {"a": 1})
    fake_db.collection("reclaim_ai_cache")._docs["old-ck"]["created_at"] = "2020-01-01T00:00:00Z"
    fake_db.collection("reclaim_reports")._docs["rep-found"]["updated_at"] = "2020-01-01T00:00:00Z"
    sweep_counts, scrubbed_keys = repo.run_retention_sweep("org-default", 30, utc_iso())
    assert sweep_counts["scrubbedMedia"] == 1
    assert sweep_counts["purgedAiCache"] == 1
    assert scrubbed_keys == ["proofs/found-1.png"]


def test_gcs_media_storage_with_mock_client(monkeypatch: pytest.MonkeyPatch) -> None:
    blobs: dict[str, tuple[bytes, str]] = {}

    class _FakeBlob:
        def __init__(self, name: str) -> None:
            self.name = name
            self.content_type: Optional[str] = None

        def upload_from_string(self, content: bytes, content_type: str = "") -> None:
            blobs[self.name] = (content, content_type)
            self.content_type = content_type

        def exists(self) -> bool:
            return self.name in blobs

        def reload(self) -> None:
            if self.name in blobs:
                self.content_type = blobs[self.name][1]

        def download_as_bytes(self) -> bytes:
            return blobs[self.name][0]

        def delete(self) -> None:
            blobs.pop(self.name, None)

    class _FakeBucket:
        def blob(self, name: str) -> _FakeBlob:
            return _FakeBlob(name)

    class _FakeStorageClient:
        def __init__(self, project: Optional[str] = None) -> None:
            self.project = project

        def bucket(self, name: str) -> _FakeBucket:
            return _FakeBucket()

    import google.cloud.storage as gcs_mod

    monkeypatch.setattr(gcs_mod, "Client", _FakeStorageClient)

    cfg = Settings(environment="test", secret_key="gcs-test-secret-key-32chars-minimum", media_backend="gcs", gcs_bucket_name="my-bucket")
    store = create_media_storage(cfg)
    assert isinstance(store, GCSMediaStorage)
    store.put_object("/reports/a.png", b"png-data", "image/png")
    assert store.get_object("reports/a.png") == (b"png-data", "image/png")
    store.delete_object("reports/a.png")
    assert store.get_object("reports/a.png") is None

    bad_cfg = Settings(environment="test", secret_key="gcs-test-secret-key-32chars-minimum", media_backend="gcs", gcs_bucket_name="")
    with pytest.raises(RuntimeError):
        create_media_storage(bad_cfg)


def test_organizations_firebase_auth_privacy_and_db_quotas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rate_limiter.reset()
    cfg = Settings(
        environment="test",
        secret_key="coverage-hardening-secret-key-32chars",
        sqlite_path=str(tmp_path / "cov.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        rate_limit_backend="database",
        daily_ai_quota_per_user=2,
        daily_ai_quota_global=5,
    )
    app = create_app(cfg)
    with TestClient(app) as member, TestClient(app) as admin:
        login_as(member, "avery@reclaim.local", "ReclaimMember#2026")
        login_as(admin, "admin@reclaim.local", "ReclaimAdmin#2026")

        # Organizations & Locations CRUD + 404 checks
        assert member.get("/api/orgs/missing-org/locations").status_code == 404
        locs_pub = member.get("/api/orgs/org-default/locations?activeOnly=false").json()
        assert len(locs_pub) >= 1

        org_info = admin.get("/api/admin/organization")
        assert org_info.status_code == 200
        patched_org = admin.patch(
            "/api/admin/organization",
            json={"name": "Reclaim Campus Updated", "retentionDays": 60},
            headers={"X-Reclaim-Request": "1"},
        )
        assert patched_org.status_code == 200
        assert patched_org.json()["retentionDays"] == 60

        created_loc = admin.post(
            "/api/admin/locations",
            json={"campus": "East", "building": "Annex", "deskInstructions": "Desk 2"},
            headers={"X-Reclaim-Request": "1"},
        ).json()
        assert admin.patch(
            "/api/admin/locations/nonexistent",
            json={"active": False},
            headers={"X-Reclaim-Request": "1"},
        ).status_code == 404
        upd_loc = admin.patch(
            f"/api/admin/locations/{created_loc['id']}",
            json={"campus": "East Wing", "building": "Annex B", "deskInstructions": "Desk 3", "active": False},
            headers={"X-Reclaim-Request": "1"},
        )
        assert upd_loc.status_code == 200
        assert upd_loc.json()["active"] is False
        assert any(l["id"] == created_loc["id"] for l in admin.get("/api/admin/locations").json())

        # Database-backed rate limiter verified on live endpoint
        allowed, _ = app.state.repo.check_rate_limit("db-rl-test", 2, 60)
        assert allowed is True
        app.state.repo.check_rate_limit("db-rl-test", 2, 60)
        blocked, retry = app.state.repo.check_rate_limit("db-rl-test", 2, 60)
        assert blocked is False and retry >= 1

        # Persistent AI quotas survive fresh OperationalMetrics instances (multi-container / restart proof)
        m1 = OperationalMetrics()
        m2 = OperationalMetrics()
        ok_q1, _ = m1.consume_ai_quota("u-quota", per_user_limit=2, global_limit=5, repo=app.state.repo)
        ok_q2, _ = m2.consume_ai_quota("u-quota", per_user_limit=2, global_limit=5, repo=app.state.repo)
        ok_q3, msg_q3 = m2.consume_ai_quota("u-quota", per_user_limit=2, global_limit=5, repo=app.state.repo)
        assert ok_q1 is True and ok_q2 is True and ok_q3 is False
        assert "Daily per-user AI analysis quota reached" in msg_q3

        # Retention sweep also removes actual media proof objects from LocalMediaStorage
        img = make_test_image_bytes((40, 80, 120))
        rep = member.post(
            "/api/reports/lost",
            data={"name": "Old Camera", "category": "Electronics", "description": "Compact camera", "campus": "North campus", "date": "2026-01-01"},
            files={"proof": ("p.png", img, "image/png")},
            headers={"X-Reclaim-Request": "1"},
        ).json()
        db_rep = app.state.repo.get_report(rep["id"])
        old_iso = utc_iso(utc_now() - timedelta(days=90))
        app.state.repo.update_report(rep["id"], {"status": "archived", "updated_at": old_iso})
        with app.state.repo._lock:
            app.state.repo._conn.execute("UPDATE reports SET updated_at = ? WHERE id = ?", (old_iso, rep["id"]))
        sweep = admin.post("/api/admin/retention/run", headers={"X-Reclaim-Request": "1"})
        assert sweep.status_code == 200
        assert sweep.json()["scrubbedMedia"] >= 1
        assert app.state.media.get_object(db_rep["proof_key"]) is None

        # Privacy negative branches
        assert member.post("/api/privacy/consent", json={"accepted": False, "version": "2026-12"}, headers={"X-Reclaim-Request": "1"}).status_code == 422
        assert member.post("/api/privacy/delete-account", json={"confirmation": "NOPE"}, headers={"X-Reclaim-Request": "1"}).status_code == 422
        assert member.post(
            "/api/privacy/delete-account",
            json={"confirmation": "DELETE", "password": "WrongPassword!"},
            headers={"X-Reclaim-Request": "1"},
        ).status_code == 401


def test_firebase_login_csp_nonce_and_exchange_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rate_limiter.reset()
    cfg = Settings(
        environment="test",
        secret_key="firebase-csp-nonce-secret-key-32chars",
        sqlite_path=str(tmp_path / "fb.db"),
        local_media_dir=str(tmp_path / "media"),
        frontend_dist_dir=str(tmp_path / "no_dist"),
        auth_mode="firebase",
        firebase_project_id="reclaim-demo",
        firebase_web_api_key="AIzaFakePublicWebKeyForTestOnly1234",
    )
    app = create_app(cfg)
    with TestClient(app) as c:
        login_html = c.get("/api/auth/login?returnTo=/app/matches")
        assert login_html.status_code == 200
        csp = login_html.headers["content-security-policy"]
        assert "nonce-" in csp
        assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
        assert re.search(r'<script type="module" nonce="[A-Za-z0-9_-]+">', login_html.text)

        # Registration blocked in firebase mode
        assert (
            c.post(
                "/api/auth/register",
                data={"name": "User", "email": "u@example.com", "password": "StrongPassword#1"},
                headers={"X-Reclaim-Request": "1"},
            ).status_code
            == 403
        )

        # Mock Firebase token verification branches
        fake_fb = SimpleNamespace(
            verify_id_token=lambda tok, check_revoked=True: (
                {"uid": "fb-uid-1", "email": "fbmember@example.com", "name": "FB Member"}
                if tok == "valid-firebase-id-token-001"
                else (
                    {"uid": "", "email": ""}
                    if tok == "incomplete-firebase-id-token-002"
                    else (_ for _ in ()).throw(ValueError("bad token"))
                )
            )
        )
        monkeypatch.setattr("app.routers.auth._get_firebase_auth", lambda _s: fake_fb)

        bad = c.post(
            "/api/auth/firebase",
            json={"idToken": "invalid-firebase-id-token-003", "returnTo": "/app"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert bad.status_code == 401
        inc = c.post(
            "/api/auth/firebase",
            json={"idToken": "incomplete-firebase-id-token-002", "returnTo": "/app"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert inc.status_code == 401
        ok = c.post(
            "/api/auth/firebase",
            json={"idToken": "valid-firebase-id-token-001", "returnTo": "/app/matches"},
            headers={"X-Reclaim-Request": "1"},
        )
        assert ok.status_code == 200
        assert ok.json()["user"]["email"] == "fbmember@example.com"
        assert ok.json()["redirectTo"] == "/app/matches"
