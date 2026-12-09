"""Durable, request-bound WorkflowOrchestrator coordinating all six ReclaimAI agents."""

from __future__ import annotations

import time
import uuid
from typing import Any, Optional

from app.agents.fraud import FraudDetectionAgent, FraudRiskInput
from app.agents.intake import IntakeAgent, IntakeInput, IntakeOutput
from app.agents.matching import MatchingDetectiveAgent, MatchingInput
from app.agents.notification import NotificationAgent, NotificationInput
from app.agents.recovery import (
    RecoveryApproveInput,
    RecoveryCoordinationAgent,
    RecoveryInitInput,
    RecoveryRedeemInput,
)
from app.agents.verification import (
    OwnershipVerificationAgent,
    VerificationEvalInput,
    VerificationPrepInput,
)
from app.agents.vision import VisionInput, VisionIntelligenceAgent
from app.config import Settings
from app.models.schemas import RECOVERY_STEPS
from app.observability import OperationalMetrics
from app.security import redact_sensitive, utc_iso
from app.services.gemini_client import GeminiService
from app.storage.base import Repository
from app.storage.media import MediaStorage, ProcessedImage


class WorkflowOrchestrator:
    """Coordinates the six cooperating agents with tenant isolation, moderation holds, and audit logs."""

    def __init__(
        self,
        repo: Repository,
        media: MediaStorage,
        settings: Settings,
        metrics: Optional[OperationalMetrics] = None,
    ) -> None:
        self.repo = repo
        self.media = media
        self.settings = settings
        self.metrics = metrics
        self.gemini = GeminiService(settings, repo, metrics=metrics)
        self.intake_agent = IntakeAgent(repo)
        self.vision_agent = VisionIntelligenceAgent(self.gemini)
        self.matching_agent = MatchingDetectiveAgent(repo, settings)
        self.verification_agent = OwnershipVerificationAgent(self.gemini)
        self.fraud_agent = FraudDetectionAgent()
        self.notification_agent = NotificationAgent(repo)
        self.recovery_agent = RecoveryCoordinationAgent(repo, settings)

    def _start_exec(
        self,
        workflow_id: str,
        org_id: str,
        owner_user_id: str,
        agent: str,
        task: str,
    ) -> tuple[str, float]:
        exec_id = f"exec-{uuid.uuid4().hex[:12]}"
        self.repo.create_execution(
            {
                "id": exec_id,
                "org_id": org_id,
                "workflow_id": workflow_id,
                "owner_user_id": owner_user_id,
                "agent": agent,
                "status": "running",
                "task": redact_sensitive(task)[:200],
                "started_at": utc_iso(),
                "duration_ms": None,
                "retry_status": "No retry",
                "progress": 10,
                "metadata": {},
            }
        )
        return exec_id, time.perf_counter()

    def _finish_exec(
        self,
        exec_id: str,
        t0: float,
        *,
        status: str,
        task: Optional[str] = None,
        retry_status: str = "No retry",
        progress: int = 100,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        duration_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        updates: dict[str, Any] = {
            "status": status,
            "duration_ms": duration_ms,
            "retry_status": retry_status,
            "progress": progress,
            "metadata": metadata or {},
        }
        if task is not None:
            updates["task"] = redact_sensitive(task)[:200]
        self.repo.update_execution(exec_id, updates)

    def _upsert_workflow(
        self,
        workflow_id: str,
        org_id: str,
        owner_user_id: str,
        kind: str,
        status: str,
        step: str,
        progress: int,
        error_message: Optional[str] = None,
    ) -> None:
        now = utc_iso()
        existing = self.repo.get_workflow(workflow_id)
        self.repo.upsert_workflow(
            {
                "id": workflow_id,
                "org_id": org_id,
                "owner_user_id": owner_user_id,
                "kind": kind,
                "status": status,
                "current_step": step,
                "progress": progress,
                "error_message": error_message,
                "created_at": existing["created_at"] if existing else now,
                "updated_at": now,
            }
        )

    async def run_image_analysis(
        self,
        *,
        org_id: str,
        user_id: str,
        processed: ProcessedImage,
    ) -> dict[str, Any]:
        analysis_id = f"ana-{uuid.uuid4().hex[:12]}"
        workflow_id = f"wf-vision-{analysis_id}"
        now = utc_iso()

        self._upsert_workflow(workflow_id, org_id, user_id, "image_analysis", "running", "Vision analysis", 25)
        self.repo.create_analysis(
            {
                "id": analysis_id,
                "org_id": org_id,
                "user_id": user_id,
                "status": "processing",
                "image_hash": processed.content_hash,
                "suggestions": None,
                "visual_features": {
                    "dhash": processed.dhash,
                    "color_histogram": processed.color_histogram,
                },
                "message": "Extracting item characteristics from uploaded photo.",
                "created_at": now,
                "updated_at": now,
            }
        )

        exec_id, t0 = self._start_exec(
            workflow_id,
            org_id,
            user_id,
            self.vision_agent.name,
            "Analyze uploaded item image via Gemini multimodal AI",
        )
        vision_out = await self.vision_agent.run(
            VisionInput(
                image_bytes=processed.content,
                mime_type=processed.mime_type,
                image_hash=processed.content_hash,
                dhash=processed.dhash,
                color_histogram=processed.color_histogram,
                width=processed.width,
                height=processed.height,
                user_id=user_id,
                run_gemini=True,
            )
        )

        if not vision_out.ok or not vision_out.ai_attributes:
            self._finish_exec(
                exec_id,
                t0,
                status="failed",
                retry_status=vision_out.retry_status,
                progress=100,
                metadata={"error": redact_sensitive(vision_out.message)},
            )
            self._upsert_workflow(
                workflow_id,
                org_id,
                user_id,
                "image_analysis",
                "failed",
                "Vision analysis failed",
                100,
                vision_out.message,
            )
            return self.repo.update_analysis(
                analysis_id,
                {
                    "status": "failed",
                    "message": vision_out.message,
                    "updated_at": utc_iso(),
                },
            )

        attrs = vision_out.ai_attributes
        suggestions = {
            "name": attrs.get("name"),
            "category": attrs.get("category"),
            "colour": attrs.get("colour"),
            "brand": attrs.get("brand"),
            "description": attrs.get("description"),
        }
        self._finish_exec(
            exec_id,
            t0,
            status="succeeded",
            retry_status=vision_out.retry_status,
            progress=100,
            metadata={"cached": vision_out.cached},
        )
        self._upsert_workflow(workflow_id, org_id, user_id, "image_analysis", "succeeded", "Completed", 100)
        return self.repo.update_analysis(
            analysis_id,
            {
                "status": "completed",
                "suggestions": suggestions,
                "message": vision_out.message,
                "updated_at": utc_iso(),
            },
        )

    def _run_matching_and_notifications(
        self,
        *,
        workflow_id: str,
        org_id: str,
        actor_user_id: str,
        report: dict[str, Any],
    ) -> dict[str, Any]:
        self._upsert_workflow(workflow_id, org_id, actor_user_id, "report_intake", "running", "Candidate matching", 65)
        exec_match, t_match = self._start_exec(
            workflow_id,
            org_id,
            actor_user_id,
            self.matching_agent.name,
            f"Compare {report['name']} against active {('found' if report['kind'] == 'lost' else 'lost')} reports",
        )
        match_out = self.matching_agent.run(MatchingInput(report=report))
        self._finish_exec(
            exec_match,
            t_match,
            status="succeeded",
            task=f"Evaluated {match_out.candidates_scanned} candidates; found {len(match_out.matches_created)} match(es)",
            progress=100,
            metadata={"matches": [m["id"] for m in match_out.matches_created]},
        )

        if match_out.matches_created:
            tl = list(report["timeline"])
            tl.append({"label": RECOVERY_STEPS[1], "at": utc_iso()})
            report = self.repo.update_report(
                report["id"],
                {"status": "matched", "timeline": tl, "updated_at": utc_iso()},
            )

            self._upsert_workflow(workflow_id, org_id, actor_user_id, "report_intake", "running", "Notifications", 85)
            exec_notif, t_notif = self._start_exec(
                workflow_id,
                org_id,
                actor_user_id,
                self.notification_agent.name,
                f"Dispatch match alerts for {len(match_out.matches_created)} match(es)",
            )
            sent_count = 0
            for m in match_out.matches_created:
                lost_rep = self.repo.get_report(m["lost_id"])
                found_rep = self.repo.get_report(m["found_id"])
                if not lost_rep or not found_rep:
                    continue

                self.recovery_agent.ensure_for_match(RecoveryInitInput(match=m, lost_report=lost_rep))
                counterpart = found_rep if report["id"] == lost_rep["id"] else lost_rep
                if counterpart["status"] == "open":
                    ctl = list(counterpart["timeline"])
                    ctl.append({"label": RECOVERY_STEPS[1], "at": utc_iso()})
                    self.repo.update_report(
                        counterpart["id"],
                        {"status": "matched", "timeline": ctl, "updated_at": utc_iso()},
                    )

                res_lost = self.notification_agent.run(
                    NotificationInput(
                        org_id=org_id,
                        user_id=lost_rep["user_id"],
                        kind="match",
                        title=f"Possible match for {lost_rep['name']}",
                        body=f"A {m['strength']} similarity match ({int(round(m['score']))}/100) was detected near {found_rep['campus']}. Verify ownership to proceed.",
                        report_id=lost_rep["id"],
                        dedupe_key=f"match:{m['id']}:lost",
                    )
                )
                if res_lost.created:
                    sent_count += 1
                if found_rep["user_id"] != lost_rep["user_id"]:
                    res_found = self.notification_agent.run(
                        NotificationInput(
                            org_id=org_id,
                            user_id=found_rep["user_id"],
                            kind="match",
                            title=f"Potential owner match for {found_rep['name']}",
                            body=f"A lost report matched your found submission ({int(round(m['score']))}/100 similarity).",
                            report_id=found_rep["id"],
                            dedupe_key=f"match:{m['id']}:found",
                        )
                    )
                    if res_found.created:
                        sent_count += 1

            self._finish_exec(
                exec_notif,
                t_notif,
                status="succeeded",
                task=f"Delivered {sent_count} match notification(s)",
            )
        return report

    async def run_report_submission(
        self,
        *,
        org_id: str,
        user_id: str,
        intake_input: IntakeInput,
        processed_image: Optional[ProcessedImage] = None,
        processed_proof: Optional[ProcessedImage] = None,
    ) -> tuple[IntakeOutput, Optional[dict[str, Any]]]:
        report_id = f"rep-{uuid.uuid4().hex[:12]}"
        workflow_id = f"wf-case-{report_id}"
        self._upsert_workflow(workflow_id, org_id, user_id, "report_intake", "running", "Intake validation", 15)

        exec_in, t_in = self._start_exec(
            workflow_id,
            org_id,
            user_id,
            self.intake_agent.name,
            f"Validate and normalize {intake_input.kind} report",
        )
        intake_out = self.intake_agent.run(intake_input)
        if not intake_out.valid:
            self._finish_exec(
                exec_in,
                t_in,
                status="failed",
                progress=100,
                metadata={"errors": intake_out.errors},
            )
            self._upsert_workflow(
                workflow_id, org_id, user_id, "report_intake", "failed", "Intake failed", 100, "; ".join(intake_out.errors)
            )
            return intake_out, None

        self._finish_exec(
            exec_in,
            t_in,
            status="succeeded",
            task=f"Structured {intake_out.normalized['kind']} report: {intake_out.normalized['name']}",
            metadata={"duplicate_of": intake_out.duplicate_of_id, "flagged": intake_out.is_flagged},
        )

        image_key: Optional[str] = None
        image_hash: Optional[str] = None
        proof_key: Optional[str] = None
        visual_features: Optional[dict[str, Any]] = None
        ai_attributes: Optional[dict[str, Any]] = None

        if processed_image is not None:
            image_key = f"reports/{org_id}/{report_id}/photo{processed_image.extension}"
            image_hash = processed_image.content_hash
            self.media.put_object(image_key, processed_image.content, processed_image.mime_type)

            self._upsert_workflow(workflow_id, org_id, user_id, "report_intake", "running", "Vision intelligence", 40)
            exec_vis, t_vis = self._start_exec(
                workflow_id,
                org_id,
                user_id,
                self.vision_agent.name,
                f"Extract visual signature for {intake_out.normalized['name']}",
            )
            vision_out = await self.vision_agent.run(
                VisionInput(
                    image_bytes=processed_image.content,
                    mime_type=processed_image.mime_type,
                    image_hash=processed_image.content_hash,
                    dhash=processed_image.dhash,
                    color_histogram=processed_image.color_histogram,
                    width=processed_image.width,
                    height=processed_image.height,
                    user_id=user_id,
                    run_gemini=bool(self.settings.gemini_api_key),
                )
            )
            visual_features = vision_out.visual_features
            ai_attributes = vision_out.ai_attributes
            self._finish_exec(
                exec_vis,
                t_vis,
                status="succeeded" if vision_out.ok else "failed",
                retry_status=vision_out.retry_status,
                progress=100,
                metadata={"cached": vision_out.cached, "has_ai_attrs": bool(ai_attributes)},
            )

        if processed_proof is not None:
            proof_key = f"proofs/{org_id}/reports/{report_id}{processed_proof.extension}"
            self.media.put_object(proof_key, processed_proof.content, processed_proof.mime_type)

        now = utc_iso()
        timeline = [{"label": RECOVERY_STEPS[0], "at": now}]
        if intake_out.duplicate_of_id:
            timeline.append({"label": "Duplicate check flagged for reviewer awareness", "at": now})
        if intake_out.is_flagged:
            timeline.append({"label": "Held for human moderation review", "at": now})
            if self.metrics:
                self.metrics.record_fraud_flag()

        report_record = {
            "id": report_id,
            "user_id": user_id,
            **intake_out.normalized,
            "name_norm": intake_out.name_norm,
            "image_key": image_key,
            "image_hash": image_hash,
            "proof_key": proof_key,
            "visual_features": visual_features,
            "ai_attributes": ai_attributes,
            "status": "under_moderation" if intake_out.is_flagged else "open",
            "duplicate_of_id": intake_out.duplicate_of_id,
            "fraud_score": intake_out.fraud_score,
            "is_flagged": intake_out.is_flagged,
            "flag_reason": intake_out.flag_reason,
            "moderation_status": "flagged" if intake_out.is_flagged else "clear",
            "created_at": now,
            "updated_at": now,
            "timeline": timeline,
        }
        saved_report = self.repo.create_report(report_record)

        if intake_out.is_flagged:
            self.notification_agent.run(
                NotificationInput(
                    org_id=org_id,
                    user_id=user_id,
                    kind="verification",
                    title=f"Report queued for moderation · {saved_report['name']}",
                    body="Your report triggered automated safety checks and is pending moderator review before matching.",
                    report_id=saved_report["id"],
                    dedupe_key=f"mod-hold:{saved_report['id']}",
                    respect_preferences=False,
                )
            )
            self._upsert_workflow(
                workflow_id, org_id, user_id, "report_intake", "succeeded", "Awaiting moderation", 60
            )
            return intake_out, saved_report

        saved_report = self._run_matching_and_notifications(
            workflow_id=workflow_id,
            org_id=org_id,
            actor_user_id=user_id,
            report=saved_report,
        )
        self._upsert_workflow(workflow_id, org_id, user_id, "report_intake", "succeeded", "Workflow complete", 100)
        return intake_out, saved_report

    def moderate_report(
        self,
        *,
        report: dict[str, Any],
        action: str,
        expected_updated_at: str,
        moderator_id: str,
    ) -> dict[str, Any]:
        """Human moderator approves a flagged report (resuming matching) or removes it."""
        now = utc_iso()
        org_id = report.get("org_id", "org-default")
        if action == "approve_report":
            tl = list(report["timeline"])
            tl.append({"label": f"Moderation approved by {moderator_id}", "at": now})
            updated = self.repo.update_report(
                report["id"],
                {
                    "status": "open",
                    "is_flagged": False,
                    "moderation_status": "approved",
                    "timeline": tl,
                    "updated_at": now,
                },
                expected_updated_at=expected_updated_at,
            )
            updated = self._run_matching_and_notifications(
                workflow_id=f"wf-case-{report['id']}",
                org_id=org_id,
                actor_user_id=report["user_id"],
                report=updated,
            )
            self.repo.append_audit_log(
                {
                    "id": f"aud-{uuid.uuid4().hex[:12]}",
                    "org_id": org_id,
                    "actor_id": moderator_id,
                    "action": "report_moderation_approved",
                    "target_type": "report",
                    "target_id": report["id"],
                    "details": {},
                    "at": now,
                }
            )
            return updated

        if action in ("remove_report", "archive"):
            tl = list(report["timeline"])
            label = f"Removed by moderator {moderator_id}" if action == "remove_report" else f"Archived by administrator {moderator_id}"
            tl.append({"label": label, "at": now})
            updated = self.repo.update_report(
                report["id"],
                {
                    "status": "archived",
                    "is_flagged": False,
                    "moderation_status": "removed" if action == "remove_report" else report.get("moderation_status", "clear"),
                    "timeline": tl,
                    "updated_at": now,
                },
                expected_updated_at=expected_updated_at,
            )
            self.repo.append_audit_log(
                {
                    "id": f"aud-{uuid.uuid4().hex[:12]}",
                    "org_id": org_id,
                    "actor_id": moderator_id,
                    "action": f"report_{action}",
                    "target_type": "report",
                    "target_id": report["id"],
                    "details": {},
                    "at": now,
                }
            )
            return updated
        raise ValueError(f"Unsupported report moderation action: {action}")

    async def start_claim(self, *, match: dict[str, Any], claimant_id: str) -> dict[str, Any]:
        lost = self.repo.get_report(match["lost_id"])
        found = self.repo.get_report(match["found_id"])
        if not lost or not found:
            raise KeyError("Linked reports not found")

        org_id = match.get("org_id", lost.get("org_id", "org-default"))
        workflow_id = f"wf-claim-{match['id']}"
        self._upsert_workflow(workflow_id, org_id, claimant_id, "verification", "running", "Prepare questions", 30)
        exec_id, t0 = self._start_exec(
            workflow_id,
            org_id,
            claimant_id,
            self.verification_agent.name,
            f"Generate private verification questions for {lost['name']}",
        )
        prep = await self.verification_agent.prepare_questions(
            VerificationPrepInput(lost_report=lost, found_report=found)
        )
        now = utc_iso()
        claim = self.repo.create_or_get_claim(
            {
                "id": f"claim-{uuid.uuid4().hex[:12]}",
                "org_id": org_id,
                "match_id": match["id"],
                "lost_id": lost["id"],
                "found_id": found["id"],
                "claimant_id": claimant_id,
                "item_name": lost["name"],
                "status": "pending",
                "questions": prep.questions,
                "private_reference": prep.private_reference,
                "is_suspicious": False,
                "suspicion_reason": "",
                "created_at": now,
                "updated_at": now,
                "history": [{"label": "Ownership verification started", "at": now}],
            }
        )
        self._finish_exec(
            exec_id,
            t0,
            status="succeeded",
            retry_status=prep.retry_status,
            task=f"Prepared {len(claim['questions'])} private verification questions",
        )
        self._upsert_workflow(workflow_id, org_id, claimant_id, "verification", "succeeded", "Awaiting claimant answers", 60)
        return claim

    async def submit_claim(
        self,
        *,
        claim: dict[str, Any],
        answers: dict[str, str],
        processed_proof: Optional[ProcessedImage] = None,
    ) -> dict[str, Any]:
        lost = self.repo.get_report(claim["lost_id"])
        found = self.repo.get_report(claim["found_id"])
        if not lost or not found:
            raise KeyError("Linked reports not found")

        org_id = claim.get("org_id", lost.get("org_id", "org-default"))
        workflow_id = f"wf-claim-{claim['match_id']}"
        self._upsert_workflow(workflow_id, org_id, claim["claimant_id"], "verification", "running", "Evaluate evidence", 75)

        proof_key = claim.get("proof_key")
        if processed_proof is not None:
            proof_key = f"proofs/{org_id}/claims/{claim['id']}{processed_proof.extension}"
            self.media.put_object(proof_key, processed_proof.content, processed_proof.mime_type)

        prior_claims, _ = self.repo.list_claims(
            org_id=org_id,
            user_id=claim["claimant_id"],
            page=1,
            page_size=100,
        )
        fraud_exec, t_fraud = self._start_exec(
            workflow_id,
            org_id,
            claim["claimant_id"],
            self.fraud_agent.name,
            f"Assess fraud risk signals for {claim['item_name']}",
        )
        fraud_out = self.fraud_agent.evaluate(
            FraudRiskInput(
                org_id=org_id,
                claimant_id=claim["claimant_id"],
                claim=claim,
                lost_report=lost,
                found_report=found,
                answers=answers,
                has_proof=bool(proof_key),
                prior_claims=prior_claims,
            )
        )
        self._finish_exec(
            fraud_exec,
            t_fraud,
            status="succeeded",
            task=fraud_out.summary,
            metadata={"riskScore": fraud_out.risk_score, "riskLevel": fraud_out.risk_level},
        )

        exec_id, t0 = self._start_exec(
            workflow_id,
            org_id,
            claim["claimant_id"],
            self.verification_agent.name,
            f"Evaluate submitted evidence for {claim['item_name']}",
        )
        eval_out = await self.verification_agent.evaluate_submission(
            VerificationEvalInput(
                lost_report=lost,
                found_report=found,
                answers=answers,
                has_proof=bool(proof_key),
            )
        )

        now = utc_iso()
        attempt_count = int(claim.get("attempt_count", 0)) + 1
        max_attempts = int(claim.get("max_attempts", 3))
        combined_answers = {**(claim.get("answers") or {}), **answers}

        # Check adaptive verification vs suspicious escalation vs standard review submission:
        # Prompt injection or high-risk behavioral fraud routes directly to under_review.
        # Genuine borderline insufficient responses (non-injection, missing private clue overlap, no proof)
        # trigger adaptive follow-up questions until attempt_count hits max_attempts.
        has_prompt_injection = any("prompt-injection" in f.lower() for f in eval_out.flags) or any(
            ind.get("signal") == "suspicious_prompt_injection" for ind in fraud_out.indicators
        )
        has_generic_short = any("vague or non-specific" in f.lower() for f in eval_out.flags)

        questions_next = list(claim.get("questions", []))
        adaptive_notice: Optional[str] = None
        is_suspicious = eval_out.is_suspicious or fraud_out.risk_level == "high"
        suspicion_reasons = [eval_out.suspicion_reason] if eval_out.suspicion_reason else []
        if fraud_out.indicators:
            suspicion_reasons.append(fraud_out.summary)

        if (
            not has_prompt_injection
            and not has_generic_short
            and fraud_out.risk_level != "high"
            and eval_out.insufficient_evidence
            and attempt_count < max_attempts
        ):
            new_status = "needs_more_info"
            questions_next = self.verification_agent.generate_followup_questions(
                found_report=found,
                attempt_number=attempt_count,
            )
            adaptive_notice = (
                f"Additional ownership evidence requested (round {attempt_count} of {max_attempts - 1}). "
                "Your previous answers did not confirm hidden identifying characteristics."
            )
            is_suspicious = False
        elif attempt_count >= max_attempts and eval_out.insufficient_evidence:
            new_status = "under_review"
            is_suspicious = True
            suspicion_reasons.append("Maximum verification attempts reached without sufficient private proof.")
        else:
            new_status = "under_review" if is_suspicious else "submitted"

        history = list(claim.get("history", []))
        history.append({"label": f"Verification answers submitted (attempt {attempt_count})", "at": now})
        if new_status == "needs_more_info":
            history.append({"label": "Adaptive follow-up questions generated", "at": now})
        elif is_suspicious:
            history.append({"label": "Flagged for enhanced reviewer inspection", "at": now})

        updated_claim = self.repo.update_claim(
            claim["id"],
            {
                "status": new_status,
                "questions": questions_next,
                "answers": combined_answers,
                "proof_key": proof_key,
                "attempt_count": attempt_count,
                "max_attempts": max_attempts,
                "evaluation": {
                    "recommendation": eval_out.recommendation,
                    "confidence": eval_out.confidence,
                    "summary": eval_out.summary,
                    "flags": eval_out.flags,
                    "fraud_risk_score": fraud_out.risk_score,
                    "fraud_risk_level": fraud_out.risk_level,
                    "fraud_indicators": fraud_out.indicators,
                    "adaptive_notice": adaptive_notice,
                },
                "is_suspicious": is_suspicious,
                "suspicion_reason": "; ".join(r for r in suspicion_reasons if r),
                "updated_at": now,
                "history": history,
            },
            expected_updated_at=claim["updated_at"],
            allowed_statuses=("pending", "needs_more_info"),
        )
        self._finish_exec(
            exec_id,
            t0,
            status="succeeded",
            retry_status=eval_out.retry_status,
            task=f"Evaluated claim ({new_status} · risk {fraud_out.risk_level})",
            metadata={"suspicious": is_suspicious, "attempt": attempt_count},
        )

        self.repo.update_match(claim["match_id"], {"status": "under_review", "updated_at": now})
        if new_status != "needs_more_info":
            self.recovery_agent.mark_verification_submitted(claim["match_id"], now)

        self.notification_agent.run(
            NotificationInput(
                org_id=org_id,
                user_id=claim["claimant_id"],
                kind="verification",
                title=(
                    "More verification details requested"
                    if new_status == "needs_more_info"
                    else "Ownership verification submitted"
                ),
                body=(
                    f"Please answer the follow-up verification questions for {claim['item_name']}."
                    if new_status == "needs_more_info"
                    else f"Your verification answers for {claim['item_name']} are awaiting administrator review."
                ),
                report_id=claim["lost_id"],
                dedupe_key=f"claim-sub:{claim['id']}:{attempt_count}",
            )
        )
        self._upsert_workflow(
            workflow_id,
            org_id,
            claim["claimant_id"],
            "verification",
            "succeeded",
            "Awaiting follow-up answers" if new_status == "needs_more_info" else "Submitted for review",
            70 if new_status == "needs_more_info" else 90,
        )
        return updated_claim

    def admin_decide_claim(
        self,
        *,
        claim: dict[str, Any],
        action: str,
        expected_updated_at: str,
        reviewer_id: str,
    ) -> dict[str, Any]:
        org_id = claim.get("org_id", "org-default")
        workflow_id = f"wf-claim-{claim['match_id']}"
        now = utc_iso()

        if action == "under_review":
            hist = list(claim["history"])
            hist.append({"label": f"Moved to review by {reviewer_id}", "at": now})
            updated = self.repo.update_claim(
                claim["id"],
                {"status": "under_review", "updated_at": now, "history": hist},
                expected_updated_at=expected_updated_at,
                allowed_statuses=("submitted",),
            )
            self.repo.append_audit_log(
                {
                    "id": f"aud-{uuid.uuid4().hex[:12]}",
                    "org_id": org_id,
                    "actor_id": reviewer_id,
                    "action": "claim_under_review",
                    "target_type": "claim",
                    "target_id": claim["id"],
                    "details": {},
                    "at": now,
                }
            )
            return updated

        if action == "clear_flag":
            hist = list(claim["history"])
            hist.append({"label": f"Suspicious flag cleared by {reviewer_id}", "at": now})
            return self.repo.update_claim(
                claim["id"],
                {"is_suspicious": False, "suspicion_reason": "", "updated_at": now, "history": hist},
                expected_updated_at=expected_updated_at,
            )

        if action == "reject":
            hist = list(claim["history"])
            hist.append({"label": f"Claim rejected by {reviewer_id}", "at": now})
            updated = self.repo.update_claim(
                claim["id"],
                {"status": "rejected", "updated_at": now, "history": hist},
                expected_updated_at=expected_updated_at,
                allowed_statuses=("pending", "submitted", "under_review"),
            )
            self.notification_agent.run(
                NotificationInput(
                    org_id=org_id,
                    user_id=claim["claimant_id"],
                    kind="verification",
                    title=f"Claim update for {claim['item_name']}",
                    body="Your ownership claim was not approved. Contact support if you have additional proof.",
                    report_id=claim["lost_id"],
                    dedupe_key=f"claim-rej:{claim['id']}:{now}",
                )
            )
            self.repo.append_audit_log(
                {
                    "id": f"aud-{uuid.uuid4().hex[:12]}",
                    "org_id": org_id,
                    "actor_id": reviewer_id,
                    "action": "claim_rejected",
                    "target_type": "claim",
                    "target_id": claim["id"],
                    "details": {},
                    "at": now,
                }
            )
            return updated

        if action == "approve":
            exec_rec, t_rec = self._start_exec(
                workflow_id,
                org_id,
                claim["claimant_id"],
                self.recovery_agent.name,
                f"Approve claim and issue single-use handover code for {claim['item_name']}",
            )
            out = self.recovery_agent.approve_and_issue_handover(
                RecoveryApproveInput(
                    claim_id=claim["id"],
                    expected_updated_at=expected_updated_at,
                    reviewer_id=reviewer_id,
                )
            )
            # Record positive feedback outcome on the match for Feedback Intelligence
            try:
                self.repo.update_match(
                    claim["match_id"],
                    {"feedback_outcome": "confirmed", "feedback_note": "Approved claim recovery", "updated_at": utc_iso()},
                )
            except Exception:
                pass
            self._finish_exec(
                exec_rec,
                t_rec,
                status="succeeded",
                task=f"Issued single-use handover code for recovery {out.recovery['id']}",
            )
            self.notification_agent.run(
                NotificationInput(
                    org_id=org_id,
                    user_id=claim["claimant_id"],
                    kind="recovery",
                    title=f"Claim approved · Handover ready for {claim['item_name']}",
                    body="Your ownership claim was approved. View Recovery Tracking for your single-use collection code.",
                    report_id=claim["lost_id"],
                    dedupe_key=f"claim-app:{claim['id']}",
                )
            )
            for rej_uid in out.rejected_claimants:
                self.notification_agent.run(
                    NotificationInput(
                        org_id=org_id,
                        user_id=rej_uid,
                        kind="verification",
                        title=f"Claim closed for {claim['item_name']}",
                        body="Another claim for this item was verified and approved.",
                        report_id=claim["lost_id"],
                        dedupe_key=f"claim-comp:{claim['found_id']}:{rej_uid}",
                    )
                )
            self.repo.append_audit_log(
                {
                    "id": f"aud-{uuid.uuid4().hex[:12]}",
                    "org_id": org_id,
                    "actor_id": reviewer_id,
                    "action": "claim_approved",
                    "target_type": "claim",
                    "target_id": claim["id"],
                    "details": {"recovery_id": out.recovery["id"]},
                    "at": now,
                }
            )
            self._upsert_workflow(workflow_id, org_id, claim["claimant_id"], "verification", "succeeded", "Handover ready", 100)
            assert out.claim is not None
            return out.claim

        raise ValueError(f"Unsupported claim action: {action}")

    def redeem_handover(
        self,
        *,
        recovery: dict[str, Any],
        code: str,
        redeemer_id: str,
        expected_updated_at: Optional[str] = None,
    ) -> dict[str, Any]:
        org_id = recovery.get("org_id", "org-default")
        workflow_id = f"wf-claim-{recovery['match_id']}"
        exec_id, t0 = self._start_exec(
            workflow_id,
            org_id,
            recovery["claimant_id"],
            self.recovery_agent.name,
            f"Validate handover code and complete return for {recovery['item_name']}",
        )
        try:
            updated = self.recovery_agent.redeem_code(
                RecoveryRedeemInput(
                    recovery_id=recovery["id"],
                    code=code,
                    redeemer_id=redeemer_id,
                    expected_updated_at=expected_updated_at,
                )
            )
        except Exception as exc:
            self._finish_exec(
                exec_id,
                t0,
                status="failed",
                task=f"Handover verification failed: {exc}",
            )
            raise

        self._finish_exec(
            exec_id,
            t0,
            status="succeeded",
            task=f"Completed verified handover for {recovery['item_name']}",
        )
        now = utc_iso()
        self.notification_agent.run(
            NotificationInput(
                org_id=org_id,
                user_id=recovery["claimant_id"],
                kind="recovery",
                title=f"Item returned · {recovery['item_name']}",
                body="Your item handover has been confirmed and the case is complete.",
                report_id=recovery["lost_id"],
                dedupe_key=f"rec-done:{recovery['id']}:claimant",
            )
        )
        if recovery["finder_id"] != recovery["claimant_id"]:
            self.notification_agent.run(
                NotificationInput(
                    org_id=org_id,
                    user_id=recovery["finder_id"],
                    kind="recovery",
                    title=f"Item returned · {recovery['item_name']}",
                    body="Thank you! The item you found has been verified and returned to its owner.",
                    report_id=recovery["found_id"],
                    dedupe_key=f"rec-done:{recovery['id']}:finder",
                )
            )
        self.repo.append_audit_log(
            {
                "id": f"aud-{uuid.uuid4().hex[:12]}",
                "org_id": org_id,
                "actor_id": redeemer_id,
                "action": "handover_redeemed",
                "target_type": "recovery",
                "target_id": recovery["id"],
                "details": {},
                "at": now,
            }
        )
        return updated
