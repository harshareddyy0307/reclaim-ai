"""Organization-scoped administrator review, moderation, statistics, and dispute management."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.config import Settings
from app.dependencies import (
    assert_same_org,
    enforce_csrf,
    enforce_rate_limit,
    get_app_settings,
    get_metrics,
    get_orchestrator,
    get_repo,
    require_admin,
)
from app.models.schemas import (
    AdminActionItem,
    AdminActionRequest,
    AdminDetailField,
    AdminDetailOut,
    AdminRecordOut,
    AdminStatisticsOut,
    EventEntry,
    MatchFeedbackRequest,
    UserOut,
)
from app.observability import OperationalMetrics
from app.security import redact_sensitive, sanitize_text, utc_iso, utc_now
from app.services.evaluation import compute_feedback_intelligence
from app.services.orchestrator import WorkflowOrchestrator
from app.services.quality_centre import build_quality_report
from app.storage.base import ConflictError, Repository

router = APIRouter(prefix="/admin", tags=["admin"])

_SECTION_STATUSES: dict[str, list[str]] = {
    "reports": ["open", "under_moderation", "matched", "recovery_pending", "returned", "archived"],
    "matches": ["open", "under_review", "closed"],
    "claims": ["pending", "needs_more_info", "submitted", "under_review", "approved", "rejected"],
    "suspicious": ["pending", "needs_more_info", "submitted", "under_review", "approved", "rejected"],
    "recoveries": [
        "Awaiting verification",
        "Verification under review",
        "Handover ready",
        "Handover expired",
        "Item returned",
        "Disputed",
    ],
    "disputes": ["open", "resolved"],
    "executions": ["queued", "running", "succeeded", "failed"],
}


def _validate_section(section: str) -> None:
    if section not in _SECTION_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Unknown administration section."},
        )


def _report_actions(r: dict[str, Any]) -> list[AdminActionItem]:
    if r["status"] == "under_moderation" or r.get("is_flagged"):
        return [
            AdminActionItem(id="approve_report", label="Approve report"),
            AdminActionItem(id="remove_report", label="Remove report"),
        ]
    if r["status"] in ("open", "matched"):
        return [AdminActionItem(id="archive", label="Archive report")]
    return []


def _claim_actions(c: dict[str, Any], suspicious_view: bool = False) -> list[AdminActionItem]:
    if suspicious_view:
        acts: list[AdminActionItem] = []
        if c.get("is_suspicious"):
            acts.append(AdminActionItem(id="clear_flag", label="Clear flag"))
        if c["status"] in ("pending", "needs_more_info", "submitted", "under_review"):
            acts.append(AdminActionItem(id="reject", label="Reject claim"))
        return acts
    if c["status"] == "submitted":
        return [
            AdminActionItem(id="under_review", label="Mark under review"),
            AdminActionItem(id="approve", label="Approve claim"),
            AdminActionItem(id="reject", label="Reject claim"),
        ]
    if c["status"] == "under_review":
        return [
            AdminActionItem(id="approve", label="Approve claim"),
            AdminActionItem(id="reject", label="Reject claim"),
        ]
    if c["status"] == "needs_more_info":
        return [
            AdminActionItem(id="approve", label="Approve claim"),
            AdminActionItem(id="reject", label="Reject claim"),
        ]
    if c["status"] == "pending":
        return [AdminActionItem(id="reject", label="Reject claim")]
    return []


def _recovery_actions(r: dict[str, Any]) -> list[AdminActionItem]:
    st = r["collection_status"]
    if st == "Handover ready":
        return [
            AdminActionItem(id="redeem_handover", label="Verify handover code"),
            AdminActionItem(id="rotate_code", label="Rotate code"),
            AdminActionItem(id="open_dispute", label="Flag dispute"),
        ]
    if st == "Handover expired":
        return [
            AdminActionItem(id="rotate_code", label="Issue fresh code"),
            AdminActionItem(id="open_dispute", label="Flag dispute"),
        ]
    if st in ("Awaiting verification", "Verification under review"):
        return [AdminActionItem(id="open_dispute", label="Flag dispute")]
    return []


@router.get("/statistics", response_model=AdminStatisticsOut)
def get_admin_statistics(
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> AdminStatisticsOut:
    return AdminStatisticsOut(**repo.get_admin_statistics(admin.orgId))


@router.get("/feedback-intelligence")
def get_feedback_intelligence(
    admin: UserOut = Depends(require_admin),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
) -> dict[str, Any]:
    """Return measured match/claim outcome analytics and synthetic benchmark comparisons."""
    return compute_feedback_intelligence(repo, admin.orgId, settings)


@router.post(
    "/matches/{match_id}/feedback",
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("admin_action", 40))],
)
def record_match_feedback(
    match_id: str,
    payload: MatchFeedbackRequest,
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> dict[str, Any]:
    m = repo.get_match(match_id)
    if not m:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Match not found."})
    assert_same_org(m, admin)
    updated = repo.update_match(
        match_id,
        {
            "feedback_outcome": payload.outcome,
            "feedback_note": sanitize_text(payload.note or "", 300),
            "updated_at": utc_iso(),
        },
    )
    return {"id": updated["id"], "feedbackOutcome": updated.get("feedback_outcome")}


@router.get("/quality-centre")
def get_quality_centre(
    admin: UserOut = Depends(require_admin),
    settings: Settings = Depends(get_app_settings),
    repo: Repository = Depends(get_repo),
    metrics: OperationalMetrics = Depends(get_metrics),
) -> dict[str, Any]:
    """Admin-only Engineering Quality Centre aggregating verified metrics and live telemetry."""
    return build_quality_report(settings=settings, repo=repo, metrics=metrics, org_id=admin.orgId)


@router.get("/{section}")
def list_admin_section(
    section: str,
    q: str = Query(default="", max_length=140),
    status_filter: str = Query(default="", alias="status"),
    kind: str = Query(default=""),
    page: int = Query(default=1, ge=1, le=500),
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> dict[str, Any]:
    _validate_section(section)
    page_size = 12
    items: list[dict[str, Any]] = []
    total = 0

    if section == "reports":
        rows, total = repo.list_reports(
            scope="public",
            org_id=admin.orgId,
            kind=kind,
            q=q,
            status=status_filter,
            page=page,
            page_size=page_size,
            include_archived=True,
            include_flagged=True,
        )
        for r in rows:
            cat_label = f"{r['kind']} · Flagged" if r.get("is_flagged") else r["kind"]
            items.append(
                AdminRecordOut(
                    id=r["id"],
                    title=r["name"],
                    category=cat_label,
                    status=r["status"],
                    updatedAt=r["updated_at"],
                    actions=_report_actions(r),
                ).model_dump()
            )
    elif section == "matches":
        rows, total = repo.list_matches(
            org_id=admin.orgId,
            status=status_filter,
            q=q,
            page=page,
            page_size=page_size,
        )
        for m in rows:
            lost = repo.get_report(m["lost_id"])
            acts = [AdminActionItem(id="close", label="Close match")] if m["status"] != "closed" else []
            items.append(
                AdminRecordOut(
                    id=m["id"],
                    title=f"{lost['name'] if lost else m['lost_id']} ({int(round(m['score']))}/100)",
                    category=m["category"],
                    status=m["status"],
                    updatedAt=m["updated_at"],
                    actions=acts,
                ).model_dump()
            )
    elif section in ("claims", "suspicious"):
        rows, total = repo.list_claims(
            org_id=admin.orgId,
            status=status_filter,
            suspicious_only=(section == "suspicious"),
            q=q,
            page=page,
            page_size=page_size,
        )
        for c in rows:
            items.append(
                AdminRecordOut(
                    id=c["id"],
                    title=c["item_name"],
                    category="Suspicious" if c.get("is_suspicious") else "Claim",
                    status=c["status"],
                    updatedAt=c["updated_at"],
                    actions=_claim_actions(c, suspicious_view=(section == "suspicious")),
                ).model_dump()
            )
    elif section == "recoveries":
        rows, total = repo.list_recoveries(
            org_id=admin.orgId,
            status=status_filter,
            q=q,
            page=page,
            page_size=page_size,
        )
        for r in rows:
            items.append(
                AdminRecordOut(
                    id=r["id"],
                    title=r["item_name"],
                    category="Recovery",
                    status=r["collection_status"],
                    updatedAt=r["updated_at"],
                    actions=_recovery_actions(r),
                ).model_dump()
            )
    elif section == "disputes":
        rows, total = repo.list_recoveries(
            org_id=admin.orgId,
            dispute_only=True,
            dispute_status=status_filter,
            q=q,
            page=page,
            page_size=page_size,
        )
        for r in rows:
            acts = (
                [AdminActionItem(id="resolve_dispute", label="Resolve dispute")]
                if r.get("dispute_status") == "open"
                else []
            )
            items.append(
                AdminRecordOut(
                    id=r["id"],
                    title=r["item_name"],
                    category="Dispute",
                    status=r.get("dispute_status", "open"),
                    updatedAt=r["updated_at"],
                    actions=acts,
                ).model_dump()
            )
    elif section == "executions":
        rows, total = repo.list_executions(
            org_id=admin.orgId,
            status=status_filter,
            q=q,
            page=page,
            page_size=page_size,
        )
        for e in rows:
            items.append(
                AdminRecordOut(
                    id=e["id"],
                    title=redact_sensitive(e["task"]),
                    category=e["agent"],
                    status=e["status"],
                    updatedAt=e["started_at"],
                    actions=[],
                ).model_dump()
            )

    return {
        "items": items,
        "total": total,
        "page": page,
        "pageSize": page_size,
        "statuses": _SECTION_STATUSES[section],
    }


@router.get("/{section}/{record_id}", response_model=AdminDetailOut)
def get_admin_detail(
    section: str,
    record_id: str,
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
) -> AdminDetailOut:
    _validate_section(section)

    if section == "reports":
        r = repo.get_report(record_id)
        if not r:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Report not found."})
        assert_same_org(r, admin)
        return AdminDetailOut(
            id=r["id"],
            title=r["name"],
            category=r["kind"],
            status=r["status"],
            updatedAt=r["updated_at"],
            actions=_report_actions(r),
            summary=r["description"],
            details=[
                AdminDetailField(label="Category", value=r["category"]),
                AdminDetailField(label="Location", value=f"{r['campus']} · {r['building'] or 'Unspecified'}"),
                AdminDetailField(label="Reported date", value=f"{r['date']} {r['time']}".strip()),
                AdminDetailField(label="Duplicate flag", value=r.get("duplicate_of_id") or "None"),
                AdminDetailField(
                    label="Moderation status",
                    value=f"{r.get('moderation_status', 'clear')} (score {int(round(r.get('fraud_score', 0)))}; {r.get('flag_reason') or 'none'})",
                ),
            ],
            history=[EventEntry(label=e["label"], at=e["at"]) for e in r.get("timeline", [])],
        )

    if section == "matches":
        m = repo.get_match(record_id)
        if not m:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Match not found."})
        assert_same_org(m, admin)
        lost = repo.get_report(m["lost_id"])
        found = repo.get_report(m["found_id"])
        acts = [AdminActionItem(id="close", label="Close match")] if m["status"] != "closed" else []
        details = [
            AdminDetailField(label="Heuristic score", value=f"{m['score']} / 100 ({m['strength']})"),
            AdminDetailField(label="Lost report", value=lost["name"] if lost else m["lost_id"]),
            AdminDetailField(label="Found report", value=found["name"] if found else m["found_id"]),
        ]
        for rsn in m["explanation"].get("reasons", []):
            details.append(AdminDetailField(label="Matching evidence", value=rsn))
        return AdminDetailOut(
            id=m["id"],
            title=lost["name"] if lost else m["id"],
            category=m["category"],
            status=m["status"],
            updatedAt=m["updated_at"],
            actions=acts,
            summary=f"Match between {m['lost_id']} and {m['found_id']}",
            details=details,
            history=[EventEntry(label=f"Match {m['status']}", at=m["updated_at"])],
        )

    if section in ("claims", "suspicious"):
        c = repo.get_claim(record_id)
        if not c:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Claim not found."})
        assert_same_org(c, admin)
        ev = c.get("evaluation") or {}
        fraud_indicators = ev.get("fraud_indicators") or []
        details = [
            AdminDetailField(label="Match ID", value=c["match_id"]),
            AdminDetailField(label="AI recommendation", value=str(ev.get("recommendation", "Pending submission"))),
            AdminDetailField(
                label="Fraud risk score",
                value=f"{ev.get('fraud_risk_score', 0)}/100 ({ev.get('fraud_risk_level', 'low')})",
            ),
            AdminDetailField(
                label="Verification attempts",
                value=f"{c.get('attempt_count', 0)} of {c.get('max_attempts', 3)}",
            ),
            AdminDetailField(label="Suspicious flag", value=c.get("suspicion_reason") or "None"),
            AdminDetailField(label="Supporting proof", value="Uploaded (private)" if c.get("proof_key") else "None"),
        ]
        for ind in fraud_indicators:
            details.append(
                AdminDetailField(
                    label=f"Risk indicator ({ind.get('severity', 'medium')})",
                    value=str(ind.get("detail", "")),
                )
            )
        if c.get("answers"):
            seen_qids: set[str] = set()
            for q in c.get("questions", []):
                qid = q["id"]
                seen_qids.add(qid)
                if qid in c["answers"]:
                    details.append(AdminDetailField(label=f"Claimant answer ({qid})", value=c["answers"][qid]))
            for qid, ans_val in c["answers"].items():
                if qid not in seen_qids:
                    details.append(AdminDetailField(label=f"Claimant answer ({qid})", value=str(ans_val)))
        return AdminDetailOut(
            id=c["id"],
            title=c["item_name"],
            category="Suspicious" if c.get("is_suspicious") else "Claim",
            status=c["status"],
            updatedAt=c["updated_at"],
            actions=_claim_actions(c, suspicious_view=(section == "suspicious")),
            summary=str(ev.get("summary") or f"Ownership claim status: {c['status']}"),
            details=details,
            history=[EventEntry(label=e["label"], at=e["at"]) for e in c.get("history", [])],
        )

    if section in ("recoveries", "disputes"):
        r = repo.get_recovery(record_id)
        if not r:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Recovery not found."})
        assert_same_org(r, admin)
        dispute_acts = (
            [AdminActionItem(id="resolve_dispute", label="Resolve dispute")]
            if section == "disputes" and r.get("dispute_status") == "open"
            else []
        )
        return AdminDetailOut(
            id=r["id"],
            title=r["item_name"],
            category="Dispute" if section == "disputes" else "Recovery",
            status=r.get("dispute_status", "none") if section == "disputes" else r["collection_status"],
            updatedAt=r["updated_at"],
            actions=_recovery_actions(r) if section == "recoveries" else dispute_acts,
            summary=r.get("dispute_reason") or f"Collection status: {r['collection_status']}",
            details=[
                AdminDetailField(label="Collection status", value=r["collection_status"]),
                AdminDetailField(label="Dispute status", value=r.get("dispute_status", "none")),
                AdminDetailField(label="Handover attempts", value=str(r.get("handover_attempts", 0))),
                AdminDetailField(label="Code expires", value=r.get("handover_expires_at") or "Not issued"),
            ],
            history=[EventEntry(label=e["label"], at=e["at"]) for e in r.get("events", [])],
        )

    rows, _ = repo.list_executions(org_id=admin.orgId, q=record_id, page=1, page_size=5)
    e = next((x for x in rows if x["id"] == record_id), None)
    if not e:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Execution log not found."})
    return AdminDetailOut(
        id=e["id"],
        title=redact_sensitive(e["task"]),
        category=e["agent"],
        status=e["status"],
        updatedAt=e["started_at"],
        actions=[],
        summary=redact_sensitive(e["task"]),
        details=[
            AdminDetailField(label="Workflow", value=e["workflow_id"]),
            AdminDetailField(label="Duration", value=f"{e['duration_ms']} ms" if e["duration_ms"] is not None else "Running"),
            AdminDetailField(label="Retry status", value=e["retry_status"]),
            AdminDetailField(label="Progress", value=f"{e['progress']}%"),
        ],
        history=[EventEntry(label=f"Status: {e['status']}", at=e["started_at"])],
    )


@router.post(
    "/{section}/{record_id}/actions",
    dependencies=[Depends(enforce_csrf), Depends(enforce_rate_limit("admin_action", 40))],
)
def perform_admin_action(
    section: str,
    record_id: str,
    payload: AdminActionRequest,
    admin: UserOut = Depends(require_admin),
    repo: Repository = Depends(get_repo),
    orchestrator: WorkflowOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    _validate_section(section)
    now = utc_iso()

    try:
        if section == "reports":
            rep = repo.get_report(record_id)
            if not rep:
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Report not found."})
            assert_same_org(rep, admin)
            if payload.action in ("approve_report", "remove_report"):
                updated = orchestrator.moderate_report(
                    report=rep,
                    action=payload.action,
                    expected_updated_at=payload.expectedUpdatedAt,
                    moderator_id=admin.id,
                )
                return {"status": updated["status"]}
            if payload.action != "archive" or rep["status"] in ("archived", "returned"):
                raise ConflictError("Report cannot be archived in its current status.")
            updated = orchestrator.moderate_report(
                report=rep,
                action="archive",
                expected_updated_at=payload.expectedUpdatedAt,
                moderator_id=admin.id,
            )
            return {"status": updated["status"]}

        if section == "matches":
            m = repo.get_match(record_id)
            if not m:
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Match not found."})
            assert_same_org(m, admin)
            if payload.action != "close" or m["status"] == "closed":
                raise ConflictError("Match cannot be closed.")
            updated = repo.update_match(
                record_id,
                {"status": "closed", "feedback_outcome": "rejected", "feedback_note": sanitize_text(payload.note or "Closed by administrator", 300), "updated_at": now},
                expected_updated_at=payload.expectedUpdatedAt,
            )
            return {"status": updated["status"]}

        if section in ("claims", "suspicious"):
            claim = repo.get_claim(record_id)
            if not claim:
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Claim not found."})
            assert_same_org(claim, admin)
            updated = orchestrator.admin_decide_claim(
                claim=claim,
                action=payload.action,
                expected_updated_at=payload.expectedUpdatedAt,
                reviewer_id=admin.id,
            )
            return {"status": updated["status"]}

        if section in ("recoveries", "disputes"):
            rec = repo.get_recovery(record_id)
            if not rec:
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Recovery not found."})
            assert_same_org(rec, admin)
            if payload.action == "redeem_handover":
                if not payload.code:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail={"code": "code_required", "message": "Enter the handover collection code."},
                    )
                updated = orchestrator.redeem_handover(
                    recovery=rec,
                    code=payload.code,
                    redeemer_id=admin.id,
                    expected_updated_at=payload.expectedUpdatedAt,
                )
                return {"status": updated["collection_status"]}
            if payload.action == "rotate_code":
                updated = orchestrator.recovery_agent.rotate_code(record_id, payload.expectedUpdatedAt)
                return {"status": updated["collection_status"]}
            if payload.action == "open_dispute":
                reason = sanitize_text(payload.note or "Flagged for administrative dispute review.", 400)
                updated = repo.update_recovery(
                    record_id,
                    {
                        "collection_status": "Disputed",
                        "dispute_status": "open",
                        "dispute_reason": reason,
                        "updated_at": now,
                    },
                    expected_updated_at=payload.expectedUpdatedAt,
                )
                return {"status": updated["collection_status"]}
            if payload.action == "resolve_dispute":
                restored_status = "Awaiting verification"
                if rec.get("handover_redeemed_at"):
                    restored_status = "Item returned"
                elif rec.get("handover_code_hash"):
                    exp_raw = rec.get("handover_expires_at")
                    is_expired = False
                    if exp_raw:
                        try:
                            exp_dt = datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
                            is_expired = utc_now() > exp_dt
                        except Exception:
                            is_expired = False
                    restored_status = "Handover expired" if is_expired else "Handover ready"
                updated = repo.update_recovery(
                    record_id,
                    {
                        "dispute_status": "resolved",
                        "collection_status": restored_status,
                        "updated_at": now,
                    },
                    expected_updated_at=payload.expectedUpdatedAt,
                )
                return {"status": updated["dispute_status"]}
            raise ConflictError("Unsupported recovery action.")

        raise ConflictError("Section is read-only.")
    except ConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "conflict", "message": exc.message},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "validation_failed", "message": str(exc)},
        ) from exc
