# ReclaimAI — The Lost & Found Detective

An AI-powered, multi-organization Lost & Found platform that connects lost-item reports with found-item submissions by analyzing images, descriptions, timestamps, and locations through a coordinated multi-agent workflow.

---

## Chosen Vertical

**The Lost & Found Detective** (Multi-Organization Campus & Venue Property Recovery Assistant)

## Problem Statement

Campus and enterprise Lost & Found desks rely on fragmented spreadsheets, manual matching, and unverified collection claims. Legitimate owners struggle to locate lost belongings across venues and languages, while administrators lack automated fraud screening, private ownership verification, and secure single-use handover tracking.

## Approach, Logic & Proposed Solution

ReclaimAI provides a single-deployable FastAPI + React/TypeScript web application powered by Google Gemini multimodal AI, deterministic fallback intelligence, strict tenant isolation, explainable multimodal scoring (`35%` visual similarity, `30%` description similarity, `20%` location compatibility, `15%` timestamp compatibility, redistributed proportionally when images are absent), adaptive ownership verification, fraud risk scoring, and cryptographically signed QR/manual handover codes. High similarity or AI scores never auto-approve ownership; authorized human review is always enforced before item handover.

## Assumptions Made

- **Human-in-the-Loop Verification**: Heuristic match scores and AI evaluations assist decision-making and never grant autonomous claim approval or item release.
- **Tenant Boundary**: Users, reports, matches, claims, notifications, recoveries, and admin views are scoped strictly by organization (`org_id`).
- **Production Infrastructure**: Local/dev runs use SQLite + local private media storage; multi-instance serverless deployments (Vercel / Cloud Run) assume external Firestore, Google Cloud Storage, Firebase Authentication, and a live `GEMINI_API_KEY` are configured via server-side environment variables.
- **Synthetic Evaluation Scope**: The 10-pair synthetic benchmark validates deterministic matching logic and edge-case regressions rather than claiming generalization over unseen live distributions.

---

## Key Features

- **Conversational AI Detective**: Natural-language reporting assistant with confirmed-timezone relative date resolution (`yesterday`, `2 days ago`, etc.), multilingual input, follow-up questions for missing details, prompt-injection defense, and mandatory user confirmation before report creation.
- **Vision Intelligence & Multimodal Matching**: Gemini multimodal attribute extraction cached by SHA-256 content hash, combined with perceptual `dHash` + 64-bin colour histogram + text/location/timestamp scoring (`35% / 30% / 20% / 15%`) with proportional weight redistribution when photos are absent.
- **Cooperating Multi-Agent Workflow**:
  - `Intake Agent`: Validation, normalization, duplicate flagging, and fraud moderation holds.
  - `Vision Intelligence Agent`: Multimodal attribute extraction and reusable visual feature computation.
  - `Matching Detective Agent`: Bounded candidate retrieval, explainable scoring, and cross-lingual matching.
  - `Fraud Detection Agent`: Multi-signal risk scoring (repeated attempts, claim bursts, contradictory evidence, multiple unrelated items, prompt injection) routing high-risk claims to human review.
  - `Ownership Verification Agent`: Private verification questions without leaking secret clues, adaptive follow-up rounds (`needs_more_info`), and attempt caps.
  - `Notification Agent`: Deduplicated persistent in-app alerts honoring user preferences.
  - `Recovery Coordination Agent`: Atomic claim approvals, HMAC-signed single-use QR handover tokens + manual `XXXX-XXXX-XXXX` codes, expiry, rotation, and dispute tracking.
- **Multilingual Accessibility**: Supports English (`en`), Telugu (`te`), and Hindi (`hi`) with keyboard-accessible language switching, cross-lingual matching normalization (preserving original descriptions verbatim), and optional browser speech-to-text with a full text alternative.
- **Multi-Organization Administration & Privacy**: Organization-scoped admins, venue location management, policy consent tracking, personal JSON data export, `DELETE`-confirmed account/media deletion, and configurable retention sweeps.
- **Campus Analytics, Feedback Intelligence & Quality Centre**: Real DB-aggregated KPIs, privacy-safe aggregated location heatmap, labelled synthetic evaluation (`precision`, `recall`, `F1`, confusion matrix), and an admin-only Engineering Quality Centre.

---

## Technology Stack

- **Backend**: Python 3.12+, FastAPI, Pydantic v2, Google GenAI SDK (`google-genai`), Pillow, `cryptography`, Uvicorn
- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS, Lucide Icons, custom zero-dependency ISO-18004 SVG QR renderer
- **Persistence & Media**:
  - Production: Google Cloud Firestore (`FirestoreRepository`) + Google Cloud Storage (`GCSMediaStorage`) + Firebase Authentication
  - Development / Testing: SQLite (`SQLiteRepository` with WAL & online backup) + local private media directory (`LocalMediaStorage`)
- **Testing & QA**: Pytest, `pytest-cov`, Vitest, Testing Library, Playwright, `axe-core`, ESLint, Prettier

---

## System Architecture

```text
Browser (React SPA · WCAG 2.2 AA · En/Te/Hi)
   │ HTTPS / Cookies (HttpOnly, SameSite=Lax) + X-Reclaim-Request CSRF
   ▼
FastAPI Single Service (0.0.0.0:${PORT:-8080})
   ├── Security & Telemetry Middleware (Headers, CSP, JSON Logging, X-Request-ID)
   ├── Auth & RBAC (Firebase Auth / Local Scrypt + Server-Enforced Roles & Org Isolation)
   ├── WorkflowOrchestrator (Request-Bound Idempotent Execution)
   │     ├── IntakeAgent & FraudDetectionAgent
   │     ├── VisionIntelligenceAgent (Gemini Vision + SHA-256 AI Cache + dHash/Histogram)
   │     ├── MatchingDetectiveAgent (35/30/20/15 + Multilingual Normalization)
   │     ├── OwnershipVerificationAgent (Leak Filter + Adaptive Rounds)
   │     ├── NotificationAgent (Persistent Deduplicated Alerts)
   │     └── RecoveryCoordinationAgent (Atomic Approval + HMAC QR / Single-Use Codes)
   └── Pluggable Persistence (SQLiteRepository / FirestoreRepository, Local / GCS Media)
```

---

## Installation Instructions

### Prerequisites

- Python `3.12+`
- Node.js `20+` (`24` in Docker) and `npm`

### Setup

```bash
# 1. Clone repository
git clone https://github.com/harshareddyy0307/reclaim-ai.git
cd reclaim-ai

# 2. Backend virtual environment & dependencies
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate
pip install -r backend/requirements-lock.txt

# 3. Frontend dependencies & production build
cd frontend
npm ci
npm run build
cd ..
```

---

## Environment Variable Requirements

Copy `.env.example` to `.env` (never commit `.env` or service account keys). Key variables:

| Variable | Description | Default / Example |
| --- | --- | --- |
| `ENVIRONMENT` | `development`, `test`, or `production` | `development` |
| `PORT` | HTTP port bound on `0.0.0.0` (injected by Cloud Run) | `8080` (`8000` local) |
| `SECRET_KEY` | Signing & handover-code encryption secret (32+ chars in prod) | Set via Secret Manager |
| `AUTH_MODE` | `local` (dev/tests) or `firebase` (production) | `local` |
| `STORAGE_BACKEND` | `sqlite` or `firestore` | `sqlite` |
| `MEDIA_BACKEND` | `local` or `gcs` | `local` |
| `GEMINI_API_KEY` | Google Gemini API key (triggers deterministic fallback if empty) | Set via Secret Manager |
| `FIREBASE_PROJECT_ID` | Firebase Auth project ID (`AUTH_MODE=firebase`) | — |
| `GCS_BUCKET_NAME` | Private GCS bucket (`MEDIA_BACKEND=gcs`) | — |

See [.env.example](.env.example) for the full configuration reference.

---

## Running Locally

```powershell
# Ensure frontend/dist is built (npm run build inside frontend/)
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**.

Seeded development accounts (when `SEED_LOCAL_ACCOUNTS=true` in `AUTH_MODE=local`):
- **Member**: `avery@reclaim.local` / `ReclaimMember#2026`
- **Admin**: `admin@reclaim.local` / `ReclaimAdmin#2026`

---

## Testing Instructions

```bash
# Backend unit, security, concurrency, load & AI resilience tests + coverage
cd backend
../.venv/Scripts/python.exe -m pytest -v --cov=app --cov-report=term-missing

# Frontend lint, format, TypeScript check, Vitest unit tests & production build
cd ../frontend
npm run lint
npm run format:check
npm test
npm run build

# Playwright demo browser & WCAG accessibility suite (16 axe-core audits)
npm run test:browser

# Live full-stack E2E suite (start uvicorn on 127.0.0.1:8000 first)
npm run test:e2e
```

---

## Security Measures

- Server-backed `HttpOnly`, `SameSite=Lax` (`Secure` in production) opaque session cookies with HMAC-SHA256 hashed tokens and server-side revocation on logout.
- Strict CSRF defense (`X-Reclaim-Request: 1` + `Origin`/`Referer` enforcement + form double-submit CSRF tokens).
- Strict multi-organization (`org_id`) tenant isolation (`assert_same_org`), resource-level IDOR checks, and server-enforced `user` / `admin` RBAC.
- Magic-byte, Pillow decode, pixel-dimension, and EXIF-stripping sanitization on all uploads; private ownership proofs strictly restricted to uploader and org admin.
- Prompt-injection detection, untrusted-input framing, strict Pydantic validation on Gemini outputs, and leak-filtered verification questions (expected answers are never exposed to the client).
- Cryptographically random (`secrets.choice`) single-use handover codes + HMAC-SHA256 QR tokens (`RECLAIM1.*`), expiring, attempt-limited, and scrubbed upon atomic redemption.

---

## Accessibility Features

- Semantic landmarks, native `<dialog>` modals, visible `:focus-visible` outlines, skip navigation links, and `aria-live` / `role="alert"` announcements.
- Accessible `<meter>` / `<progress>` indicators and text-backed aggregated campus heatmap table.
- High-contrast dark and light themes (`18.55:1` dark body, `16.59:1` light body, `5.37:1` primary button), `@media (prefers-reduced-motion: reduce)`, and zero horizontal overflow down to `320px`.
- Keyboard-accessible English / Telugu / Hindi language switching and optional speech-to-text dictation with complete text-based fallback.

---

## Vercel Automatic Deployment (GitHub Integration)

ReclaimAI is configured for zero-config Vercel Git deployment via [vercel.json](vercel.json), [api/index.py](api/index.py), and root [requirements.txt](requirements.txt):

- **Production Branch**: `main`
- **Root Directory**: `./` (project root)
- **Framework Preset**: `Other` (uses [vercel.json](vercel.json))
- **Install Command**: `cd frontend && npm ci`
- **Build Command**: `cd frontend && npm run build`
- **Output Directory**: `frontend/dist`
- **Rewrites**: `/api/(.*)` routes to `/api/index` (Python FastAPI); all SPA routes rewrite to `/index.html` for refresh & deep-link support.
- **Required Server-Side Vercel Environment Variables**:
  - `ENVIRONMENT=production`
  - `COOKIE_SECURE=true`
  - `SECRET_KEY` (32+ random characters)
  - `GEMINI_API_KEY` (Google Gemini API key)
  - `STORAGE_BACKEND=firestore`, `FIRESTORE_PROJECT_ID`, and `GOOGLE_APPLICATION_CREDENTIALS_JSON` / service account configuration (or external persistent DB — do not rely on Vercel `/tmp` for persistent data)
  - `MEDIA_BACKEND=gcs`, `GCS_BUCKET_NAME`
  - `AUTH_MODE=firebase`, `FIREBASE_PROJECT_ID`, `FIREBASE_WEB_API_KEY`, `FIREBASE_AUTH_DOMAIN`, `ALLOW_LOCAL_DEV_ACCOUNTS=false`

---

## Google Cloud Run Deployment Instructions

The multi-stage [Dockerfile](Dockerfile) builds `frontend/dist` and serves it alongside FastAPI on `0.0.0.0:${PORT:-8080}` as a non-root user.

```bash
# 1. Build and push container image via Cloud Build
gcloud builds submit --tag gcr.io/YOUR_PROJECT_ID/reclaimai

# 2. Deploy to Cloud Run with Secret Manager secrets & least-privilege service account
gcloud run deploy reclaimai \
  --image gcr.io/YOUR_PROJECT_ID/reclaimai \
  --region us-central1 \
  --allow-unauthenticated \
  --service-account reclaimai-runtime@YOUR_PROJECT_ID.iam.gserviceaccount.com \
  --set-env-vars ENVIRONMENT=production,AUTH_MODE=firebase,STORAGE_BACKEND=firestore,MEDIA_BACKEND=gcs,COOKIE_SECURE=true,ALLOW_LOCAL_DEV_ACCOUNTS=false,GCS_BUCKET_NAME=YOUR_PRIVATE_BUCKET,FIREBASE_PROJECT_ID=YOUR_PROJECT_ID,FIRESTORE_PROJECT_ID=YOUR_PROJECT_ID \
  --set-secrets SECRET_KEY=reclaimai-secret-key:latest,GEMINI_API_KEY=reclaimai-gemini-key:latest
```

External production dependencies:
- **Firestore (Native Mode)** with Point-in-Time Recovery (PITR) for persistent multi-tenant records.
- **Google Cloud Storage** private bucket (`uniform bucket-level access`) with object versioning and retention lifecycle rules.
- **Firebase Authentication** + **Google Secret Manager**.

See [DEPLOYMENT.md](DEPLOYMENT.md), [AUDIT_REPORT.md](AUDIT_REPORT.md), and [TEST_REPORT.md](TEST_REPORT.md) for detailed runbooks and verification evidence.
