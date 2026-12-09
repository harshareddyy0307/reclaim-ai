# ReclaimAI — Requirements Traceability Matrix

| Requirement | Implementation Location | Verification Evidence |
| --- | --- | --- |
| User authentication (Firebase Auth + local sessions) | `backend/app/routers/auth.py`, `backend/app/security.py`, `backend/app/dependencies.py` | `test_auth_security.py`, `test_coverage_paths.py::test_form_login_post_and_firebase_token_exchange`, `e2e_fullstack.mjs` |
| Server-enforced `user` and `admin` roles | `backend/app/dependencies.py` (`require_admin`), `backend/app/routers/auth.py` | `test_privilege_escalation_and_idor_blocked`, `e2e_fullstack.mjs` |
| Lost & found item reporting + idempotency | `backend/app/routers/reports.py`, `backend/app/agents/intake.py` | `test_report_creation_idempotency_and_privacy_projection`, `frontend.test.tsx`, `e2e_fullstack.mjs` |
| Private image storage, resizing & EXIF stripping | `backend/app/storage/media.py`, `backend/app/routers/media.py` | `test_malicious_and_invalid_image_uploads_rejected`, `test_exif_metadata_stripped_and_image_resized` |
| AI image attribute extraction & caching | `backend/app/services/gemini_client.py`, `backend/app/agents/vision.py` | `test_gemini_vision_success_caching_and_prompt_injection_resilience`, `test_gemini_invalid_schema_and_timeout_recovery` |
| Multimodal matching (35/30/20/15 weights, redistribution, pre-filter) | `backend/app/services/matching.py`, `backend/app/agents/matching.py` | `test_matching_engine.py` (5 scenarios) |
| Six cooperating agents + durable orchestrator | `backend/app/agents/*.py`, `backend/app/services/orchestrator.py` | `test_agents_orchestrator.py`, `e2e_fullstack.mjs` |
| Persistent notifications & preferences | `backend/app/agents/notification.py`, `backend/app/routers/notifications.py`, `backend/app/routers/dashboard.py` | `test_duplicate_report_flagging_and_notification_preferences`, `e2e_fullstack.mjs` |
| Ownership verification without answer leaks | `backend/app/agents/verification.py`, `backend/app/routers/claims.py` | `test_full_claim_approval_and_single_use_handover_lifecycle`, `test_verification_question_leak_filter` |
| Fraud / prompt-injection claim flagging | `backend/app/agents/verification.py`, `backend/app/security.py` | `test_fraudulent_and_prompt_injection_claim_flagged_suspicious` |
| Atomic claim approval & concurrent safety | `backend/app/storage/sqlite_repo.py`, `backend/app/storage/firestore_repo.py`, `backend/app/agents/recovery.py` | `test_concurrent_claim_approvals_enforces_optimistic_lock` |
| Single-use expiring handover codes & replay prevention | `backend/app/agents/recovery.py`, `backend/app/routers/recoveries.py`, `frontend/src/pages/Admin.tsx` | `test_full_claim_approval_and_single_use_handover_lifecycle`, `test_expired_handover_code_and_rotation_and_disputes`, `e2e_fullstack.mjs` |
| Admin review sections, disputes & analytics | `backend/app/routers/admin.py`, `frontend/src/pages/Admin.tsx` | `test_all_admin_sections_and_match_detail`, `e2e_fullstack.mjs` |
| OWASP security (CSRF, Origin, headers, rate limit, IDOR) | `backend/app/security.py`, `backend/app/main.py`, `backend/app/dependencies.py` | `test_auth_security.py` |
| Accessibility (WCAG A/AA, contrast, reduced motion, 320px) | `frontend/src/**/*.tsx`, `frontend/src/*.css` | `frontend.test.tsx`, `browser.mjs` (16 audits), `e2e_fullstack.mjs` (11 audits) |
| Cloud Run single-service packaging & documentation | `Dockerfile`, `.dockerignore`, `.env.example`, `DEPLOYMENT.md`, `DEMO_SCRIPT.md`, `PRODUCTION_READINESS_REPORT.md` | Verified `frontend/dist` SPA serving and `/api/ready` |
| Multi-organization architecture & tenant isolation | `backend/app/dependencies.py` (`assert_same_org`), `backend/app/routers/organizations.py`, `backend/app/storage/*.py` | `test_production_features.py` (tenant boundaries + org discovery) |
| Organization admins & venue location management | `backend/app/routers/organizations.py`, `frontend/src/pages/Admin.tsx` (`LocationsAndPolicy`), `Workspace.tsx` | `test_production_features.py`, `e2e_fullstack.mjs` (`/admin/locations`) |
| Privacy consent, data export, retention & deletion | `backend/app/routers/privacy.py`, `backend/app/routers/organizations.py`, `frontend/src/pages/Settings.tsx` | `test_production_features.py`, `e2e_fullstack.mjs` (`/app/settings`) |
| Fraudulent report detection & human moderation | `backend/app/agents/intake.py`, `backend/app/routers/admin.py` (`approve_report`, `remove_report`) | `test_production_features.py` |
| Observability, structured logs & AI cost quotas | `backend/app/observability.py`, `backend/app/routers/health.py` (`/api/ready`, `/api/admin/metrics`), `backend/app/services/orchestrator.py` | `test_production_features.py` |
| Database backup & integrity restore | `backend/scripts/backup_sqlite.py`, `DEPLOYMENT.md` (Firestore PITR & GCS lifecycle) | `test_production_features.py::test_sqlite_backup_and_restore_integrity` |
| Load testing with representative dataset | `backend/tests/test_load_representative.py` | 40 concurrent ops over 120 reports (`p50=23.50ms`, `p95=501.62ms`, `p99=538.48ms`, `43.8 req/s`) |
