# ReclaimAI — Google Cloud Run Deployment Guide

## Architecture Summary

ReclaimAI deploys as a **single container service** on Google Cloud Run:
- **Frontend**: Compiled React + Vite + TypeScript static bundle served by FastAPI (`frontend/dist`), with immutable caching on `/assets/*` and SPA fallback for `/`, `/browse`, `/signin`, `/app/*`, and `/admin/*`.
- **Backend**: Python FastAPI (`/api/*`), Pydantic v2 schemas, 6-agent orchestrator, Google Gemini multimodal AI (`google-genai`), and OWASP security middleware.
- **Production Persistence**: Google Cloud Firestore (`STORAGE_BACKEND=firestore`) and private Google Cloud Storage bucket (`MEDIA_BACKEND=gcs`). Cloud Run's ephemeral filesystem is never used for persistent operational state.
- **Production Authentication**: Firebase Authentication (`AUTH_MODE=firebase`) verified server-side via `firebase-admin` and exchanged for `HttpOnly`, `Secure`, `SameSite=Lax` server-backed session cookies.

---

## Prerequisites

1. **Google Cloud Project** with an active, open billing account.
2. **Enabled APIs**:
   ```bash
   gcloud services enable \
     run.googleapis.com \
     artifactregistry.googleapis.com \
     cloudbuild.googleapis.com \
     firestore.googleapis.com \
     storage.googleapis.com \
     secretmanager.googleapis.com \
     identitytoolkit.googleapis.com
   ```
3. **Firestore Database** in Native mode (`(default)` database).
4. **Private GCS Bucket** (uniform bucket-level access, public access prevention enforced):
   ```bash
   gcloud storage buckets create gs://PROJECT_ID-reclaim-media \
     --location=us-central1 \
     --uniform-bucket-level-access \
     --public-access-prevention
   ```
5. **Least-Privilege Service Account** (`reclaim-run-sa`):
   ```bash
   gcloud iam service-accounts create reclaim-run-sa \
     --display-name="ReclaimAI Cloud Run Service Account"

   gcloud projects add-iam-policy-binding PROJECT_ID \
     --member="serviceAccount:reclaim-run-sa@PROJECT_ID.iam.gserviceaccount.com" \
     --role="roles/datastore.user"

   gcloud storage buckets add-iam-policy-binding gs://PROJECT_ID-reclaim-media \
     --member="serviceAccount:reclaim-run-sa@PROJECT_ID.iam.gserviceaccount.com" \
     --role="roles/storage.objectUser"

   gcloud projects add-iam-policy-binding PROJECT_ID \
     --member="serviceAccount:reclaim-run-sa@PROJECT_ID.iam.gserviceaccount.com" \
     --role="roles/secretmanager.secretAccessor"
   ```
6. **Secrets in Secret Manager**:
   - `reclaim-secret-key`: cryptographically random 32+ byte string (`openssl rand -hex 32`).
   - `reclaim-gemini-api-key`: Google Gemini API key.

---

## Build and Deploy to Cloud Run

1. **Build container image via Cloud Build** (no local Docker daemon required):
   ```bash
   gcloud builds submit --tag gcr.io/PROJECT_ID/reclaimai:latest .
   ```
2. **Deploy to Cloud Run**:
   ```bash
   gcloud run deploy reclaimai \
     --image gcr.io/PROJECT_ID/reclaimai:latest \
     --region us-central1 \
     --platform managed \
     --allow-unauthenticated \
     --service-account reclaim-run-sa@PROJECT_ID.iam.gserviceaccount.com \
     --port 8080 \
     --memory 1Gi \
     --cpu 1 \
     --min-instances 0 \
     --max-instances 5 \
     --set-env-vars "ENVIRONMENT=production,COOKIE_SECURE=true,FORCE_HSTS=true,AUTH_MODE=firebase,ALLOW_LOCAL_DEV_ACCOUNTS=false,STORAGE_BACKEND=firestore,MEDIA_BACKEND=gcs,GCS_BUCKET_NAME=PROJECT_ID-reclaim-media,FIRESTORE_PROJECT_ID=PROJECT_ID,FIREBASE_PROJECT_ID=PROJECT_ID,GEMINI_MODEL=gemini-2.5-flash" \
     --set-secrets "SECRET_KEY=reclaim-secret-key:latest,GEMINI_API_KEY=reclaim-gemini-api-key:latest"
   ```
3. **Update `TRUSTED_ORIGINS` and `FIREBASE_WEB_API_KEY` / `ADMIN_EMAILS`**:
   After the Cloud Run URL (`https://reclaimai-xxxxx-uc.a.run.app`) is assigned, update `TRUSTED_ORIGINS` to include that exact HTTPS origin and set `ADMIN_EMAILS` for designated administrators.

---

- **Cost Controls & Scaling Guardrails**:
  - Cloud Run bounds: `--min-instances 0 --max-instances 5 --concurrency 80 --cpu 1 --memory 1Gi`.
  - Gemini AI budgets: `DAILY_AI_QUOTA_PER_USER=25`, `DAILY_AI_QUOTA_GLOBAL=1000`, plus free SHA-256 content-hash cache hits (`ai_cache`) and Pillow image resizing (`<= 1600px`).
  - GCS Object Lifecycle: configure a 90-day transition/deletion rule on `gs://PROJECT_ID-reclaim-media` matching `retentionDays`.
  - Firestore TTL: configure Firestore TTL policies on `reclaim_sessions.expires_at` and `reclaim_ai_cache.created_at`.

## Database Backup and Recovery

- **SQLite (Local / Single-Node)**: Use [backend/scripts/backup_sqlite.py](backend/scripts/backup_sqlite.py):
  ```bash
  python backend/scripts/backup_sqlite.py backup --db backend/data/reclaim.db --out backups/reclaim.db
  python backend/scripts/backup_sqlite.py restore --backup backups/reclaim.db --target backend/data/reclaim.db
  ```
  The script uses SQLite's online `Connection.backup()` API, writes a `.sha256` manifest, and verifies `PRAGMA integrity_check` before restoring.
- **Production Firestore & GCS**:
  - Enable Firestore Point-in-Time Recovery (PITR) and scheduled daily exports:
    ```bash
    gcloud firestore databases update --type=firestore-native --enable-pitr
    gcloud firestore export gs://PROJECT_ID-reclaim-backups/firestore/$(date +%Y%m%d)
    ```
  - Enable GCS bucket object versioning (`gcloud storage buckets update gs://PROJECT_ID-reclaim-media --versioning`) for accidental-deletion recovery.

---

## Post-Deployment Verification (Smoke Tests)

1. `curl -i https://SERVICE_URL/api/health` -> expect `200 OK` with `"status":"ok"`, `"storage":"firestore"`, `"media":"gcs"`.
2. `curl -i https://SERVICE_URL/api/auth/me` -> expect `401 Unauthorized` with JSON error envelope.
3. Open `https://SERVICE_URL/` in Chrome, sign in with two member accounts and one admin account, and verify:
   - Lost + Found report submission with photos
   - Gemini Vision attribute extraction
   - Match creation, notifications, ownership verification, admin approval, and single-use handover redemption.

---

## Environment Deployment Status in This Workspace

- **Cloud SDK**: `gcloud` is installed and authenticated (`harshareddyy0307@gmail.com`).
- **Missing Prerequisites / Blockers Observed**:
  1. `gcloud billing accounts list` reports `OPEN: False` on billing account `0137AF-84C936-7A5D54` (billing is closed/inactive).
  2. No default `gcloud` project is configured (`(unset)`).
  3. No local Docker daemon is installed (`docker` CLI not present in PATH), and Firebase/Gemini API keys are not provisioned in local `.env`.
- Because billing is closed (`OPEN: False`), live Cloud Run provisioning (`gcloud builds submit`, `gcloud run deploy`, Firestore, GCS) could not be executed in this environment. All Cloud Run artifacts (`Dockerfile`, `.dockerignore`, `.env.example`, `/api/health`, `PORT`/`0.0.0.0` binding, Firestore & GCS adapters) are implemented and ready.
