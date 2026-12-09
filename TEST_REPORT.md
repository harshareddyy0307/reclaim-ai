# ReclaimAI — Test Report

All tests below were executed directly against the current repository state after final code edits.

## 1. Summary of Verified Test Suites

| Suite | Command | Scope | Result |
| --- | --- | --- | --- |
| Backend Pytest + Coverage | `.\.venv\Scripts\python.exe -m pytest -v --cov=app --cov-report=term-missing` (in `backend/`) | Unit, security, multi-tenancy, privacy/retention, concurrency, Gemini resilience & quotas, conversational detective, fraud agent, adaptive verification, multilingual matching, QR tokens, evaluation & quality centre, load & benchmark | **45 passed, 0 failed** (`31.37s`) |
| Backend Code Coverage | `pytest-cov` (`source = ["app"]`, excluding `app/storage/firestore_repo.py`) | 4,121 statements across backend modules (383 missed) | **91%** total coverage |
| Frontend Unit & A11y | `npm test` (in `frontend/`) | Vitest + Testing Library + `axe-core` | **12 passed, 0 failed** |
| Frontend Lint & Types | `npm run lint`, `npm run format:check`, `npm run build` | ESLint, Prettier, TypeScript `tsc --noEmit`, Vite production bundle | **0 errors** |
| Demo Browser + Axe Suite | `npm run test:browser` against `vite --mode demo` + `vite preview` | 16 `axe-core` WCAG A/AA audits, contrast measurement, desktop + 320px/375px/768px/1024px/1920px layouts | **Passed (`16` axe audits, `0` violations)** |
| Full-Stack Playwright E2E | `npm run test:e2e` (`frontend/tests/e2e_fullstack.mjs`) against live `uvicorn` + `frontend/dist` | Two independent members + admin: Lost → Found → AI Match → Claim → Admin Approve → Handover QR/Code → Returned + Settings + Locations + Heatmap + Feedback + Quality Centre + Multilingual + 15 `axe-core` audits | **Passed (`15` integrated axe audits, `0` violations)** |

---

## 2. Backend Pytest Breakdown (36 Tests)

- **Authentication & Security (`tests/test_auth_security.py` — 7 tests)**:
  - Unauthenticated 401 boundaries across all private endpoints.
  - OWASP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `CSP`, `Cache-Control: no-store`) and `/api/health`.
  - Strict `returnTo` open-redirect neutralization (`//`, `\`, schemes, CRLF, encoded slashes).
  - CSRF `X-Reclaim-Request: 1` header and `Origin` rejection (403).
  - Server-side session revocation on logout (replay of old cookie rejected with 401).
  - Privilege escalation prevention (member denied `/api/admin/*`, registration cannot set `admin` role) and IDOR denial on private reports.
  - Rate limiting enforcement returning `429` with `Retry-After`.
- **Reports & Media Security (`tests/test_reports_media.py` — 3 tests)**:
  - Lost/found creation, idempotency replay and conflicting-payload rejection (`409`), private evidence exclusion from public projections, owner/admin-only proof access.
  - Malicious/invalid file upload rejection (disguised SVG `422`, empty `422`, >5 MiB `413`).
  - Pillow EXIF metadata stripping and image resizing (`<= 1600px`).
- **Multimodal Matching Engine (`tests/test_matching_engine.py` — 5 tests)**:
  - Strong multimodal match (`image` + `description` + `location` + `timestamp`).
  - Missing-image proportional weight redistribution (`30/65`, `20/65`, `15/65`).
  - Unrelated/incompatible category pre-filtering.
  - Contradictory evidence penalty/rejection (mismatched brand/colour/campus/dates).
  - Weak match scoring.
- **Multi-Agent Orchestration & Notifications (`tests/test_agents_orchestrator.py` — 2 tests)**:
  - Automatic end-to-end execution across Intake, Vision Intelligence, Matching Detective, Notification, and Recovery Coordination agents; execution history and summary APIs.
  - Duplicate report awareness flagging and user notification alert preferences (`matchAlerts=false`).
- **Claims, Concurrency & Handover (`tests/test_claims_recovery_concurrency.py` — 4 tests)**:
  - Full lifecycle from matched pair through claim questions (verifying private clue non-disclosure), answer submission, replay rejection (`409`), admin approval, single-use handover code issuance, invalid code rejection (`422`), valid redemption (`Item returned`), and replay rejection (`409`).
  - Fraudulent/prompt-injection claim detection (`status = under_review`, surfaced in `/api/admin/suspicious`).
  - Concurrent admin approval race test (`ThreadPoolExecutor(max_workers=2)`): strictly `[200, 409]`.
  - Expired handover code rejection (`409`), code rotation, and dispute tracking.
- **Gemini AI Resilience & DB Failures (`tests/test_gemini_resilience.py` — 4 tests)**:
  - Mocked Gemini Vision extraction + SHA-256 content-hash cache hit (`calls == 1` across two identical uploads).
  - Invalid Gemini JSON schema handling (`failed` status, no crash) and bounded timeout/retry recovery.
  - Verification question private-clue leak filter.
  - Database ping failure surfacing `503 Service Unavailable` on `/api/health`.
- **Admin Sections, Edge Cases & SPA (`tests/test_admin_analytics.py`, `tests/test_coverage_paths.py` — 5 tests)**:
  - All 7 admin sections + `/api/admin/statistics`, stale `expectedUpdatedAt` `409` rejection, archived report media privacy, SPA fallback vs JSON 404 on `/api/*`.
  - Form login POST with CSRF cookie, mocked Firebase ID token verification, `clear_flag`, `under_review`, `reject`, `open_dispute`, `resolve_dispute`, and `LocalMediaStorage` path-traversal rejection.
- **Performance & Load Testing (`tests/test_benchmark.py`, `tests/test_load_representative.py` — 2 tests)**:
  - Seeded 30 Electronics found reports, verified bounded candidate matching + intake (`< 2000 ms`) and `GET /api/matches` read (`< 500 ms`). Standalone 50-candidate benchmark measured `232.16 ms` intake+matching and `8.43 ms` `GET /api/matches`.
  - `test_load_representative.py` seeded `120` reports and ran `40` concurrent operations (`POST /api/reports/lost`, `GET /api/reports`, `GET /api/matches`): measured `p50=54.85ms`, `p95=709.90ms`, `p99=791.66ms`, `throughput=28.6 req/s`, `0%` error rate.
- **Production Upgrades (`tests/test_production_features.py` — 4 tests)**:
  - Multi-organization isolation & cross-tenant access blocking (`403`/`404` on `/api/reports/:id`, `/api/matches`, `/api/admin/*`) + venue location management (`/api/orgs`, `/api/admin/locations*`) + `/api/ready`.
  - Privacy consent recording (`/api/privacy/status`, `/api/privacy/consent`), personal data export (`/api/privacy/export`), DELETE-confirmed account deletion (`/api/privacy/delete-account`), and admin retention sweep (`/api/admin/retention/run`).
  - Fraudulent report moderation (`under_moderation` hold + `approve_report` / `remove_report`), per-user AI daily quota enforcement, and `/api/admin/metrics` + `StructuredJsonFormatter` sensitive redaction.
  - Live SQLite backup + `.sha256` manifest verification + `PRAGMA integrity_check` restore (`backend/scripts/backup_sqlite.py`).

---

## 3. Accessibility & Contrast Verification

Measured in headless Chromium (`tests/browser.mjs`):
- **Dark theme**: body text `18.55:1`, secondary text `8.49:1`, accent on raised `7.44:1`, white on primary button `5.37:1`.
- **Light theme**: body text `16.59:1`, secondary text `7.43:1`, accent on raised `6.13:1`, white on primary button `5.37:1`.
- **Axe-core WCAG 2.0 / 2.1 / 2.2 A & AA**: `16` demo/boundary audits + `15` live integrated full-stack audits passed with `0` violations.
- **Responsive & Motion**: Verified zero horizontal overflow across `320px`, `375px`, `768px`, `1024px`, `1280px`, `1440px`, and `1920px` viewports with `reducedMotion: "reduce"`.

---

## 4. Scope Limitations & Unverified Paths

- **Firestore & GCS (`app/storage/firestore_repo.py`, `GCSMediaStorage`)**: Excluded from live integration execution because GCP billing is closed (`OPEN: False`) on the local account; validated via static inspection and parity with `SQLiteRepository` / `LocalMediaStorage`.
- **Live Gemini API & Live Firebase Auth**: Tested using deterministic mocks (`FakeClient` and `monkeypatch` on `_get_firebase_auth`) because live `GEMINI_API_KEY` and Firebase Web API credentials are not configured in this workspace.
