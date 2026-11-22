# Lect-AI / SABHA — Production Deployment & Operations Guide

This guide details the deployment architecture, configuration audit, infrastructure setup, backup policy, and step-by-step operator checklist for the Lect-AI (SABHA) single-lecturer online pilot.

> [!IMPORTANT]
> **Operator Notice:** This document is an operational deployment specification. Changes to production systems, database migrations, third-party secrets, and deployment actions must be executed manually by the project owner following the checklist below. No live deployments, database modifications, or secret creations have been performed automatically.

---

## 1. Hosting Architecture Overview

```
                      +-----------------------------+
                      |       Student / Faculty     |
                      |        Web Browsers         |
                      +--------------+--------------+
                                     |
               HTTPS (Static SPA)    |    HTTPS (REST API + JWT)
                                     v
+-----------------------------+             +-------------------------------+
|      Netlify Frontend       |             |  Hugging Face Spaces Backend  |
|   (React 18 + Vite SPA)     |             |      (FastAPI + Docker)       |
|                             |             |                               |
|  - Build: npm run build     |             |  - Base: python:3.11-slim     |
|  - Publish: frontend/dist   |             |  - User: UID 1000 (non-root)  |
|  - SPA Redirect: 200 rewrite|             |  - Port: 7860 (0.0.0.0)       |
|  - API Base: VITE_API_BASE_ |             |  - Workers: 1 (coordinator)   |
|    URL (no trailing slash)  |             |  - FFmpeg audio pipeline      |
+-----------------------------+             +---------------+---------------+
                                                            |
                                 +--------------------------+--------------------------+
                                 |                                                     |
                                 v                                                     v
                  +------------------------------+                      +-------------------------------+
                  |       Supabase Cloud         |                      |        Groq Cloud API         |
                  |                              |                      |                               |
                  |  - PostgreSQL + pgvector     |                      |  - Whisper Large v3 (ASR)     |
                  |  - Private "lectures" bucket |                      |  - GPT-OSS 120B / 20B (Gen)   |
                  |  - Row-Level Security (RLS)  |                      |  - GPT-OSS 20B (Ask AI)       |
                  +------------------------------+                      +-------------------------------+
```

---

## 2. Infrastructure Targets & Constraints

### 2.1 Backend: Hugging Face Spaces (Docker)
- **Base Image:** `python:3.11-slim` (Debian Bookworm) for compatibility with `psycopg3`, `tokenizers`, and `torch`.
- **Process User:** Dedicated non-root user `user` with UID `1000`. Root access is disabled.
- **Network Interface & Port:** Bound to `0.0.0.0`, port dynamic via `${PORT:-7860}` (default: `7860`).
- **Worker Configuration:** Uvicorn runs with `--workers 1` to ensure thread-safe operation of the in-memory concurrency coordinators (`GroqConcurrencyCoordinator`, `JobRecoveryCoordinator`) without inter-process locking contention.
- **Audio Preprocessing Engine:** System-level `ffmpeg` and `ffprobe` are installed via `apt-get` for format conversion (mono, 16 kHz, 32 kbps MP3) and 170-second chunking.
- **PyTorch Optimization:** CPU-only wheels (`--extra-index-url https://download.pytorch.org/whl/cpu`) minimize container image size.
- **Ephemeral Filesystem Notice:** Free-tier Hugging Face Spaces have ephemeral local filesystems. All files written to `/home/user/app/uploads/` or `/tmp/` are lost when the container restarts or rebuilds. All permanent audio files must reside in Supabase Storage, and all application state must reside in Supabase PostgreSQL.

### 2.2 Frontend: Netlify
- **Platform:** Netlify Static Web Hosting.
- **Monorepo Settings:** Base directory: `frontend`, Build command: `npm run build`, Publish directory: `dist`.
- **SPA Routing:** `frontend/public/_redirects` contains `/* /index.html 200` to prevent 404s on browser reloads of nested routes.
- **Headers:** `netlify.toml` sets strict security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`).

### 2.3 Database & Storage: Supabase Cloud
- **PostgreSQL Database:** Supabase managed PostgreSQL instance with `pgvector` extension enabled.
- **Audio Storage:** Private `lectures` storage bucket accessed exclusively via backend service role credentials (`SUPABASE_SERVICE_KEY`). Public access is blocked.

---

## 3. Environment Variables & Secret Configuration Audit

The following table documents all production environment variables, their sensitivity, allowed formats, and default behaviors:

| Variable Name | Required | Sensitivity | Default / Example | Purpose & Operational Notes |
| :--- | :--- | :--- | :--- | :--- |
| `ENVIRONMENT` | Yes | Non-secret | `production` | Enables production security checks (e.g., disallows default `SECRET_KEY`). |
| `SECRET_KEY` | Yes | **CRITICAL SECRET** | *(None - Generate)* | JWT HMAC-SHA256 signing key. Must be cryptographically random and $\ge 32$ characters. Insecure development defaults are blocked at startup. |
| `DATABASE_URL` | Yes | **CRITICAL SECRET** | `postgresql+psycopg://...` | Connection URI to Supabase PostgreSQL. Must use `postgresql+psycopg://` scheme and include `?sslmode=require`. |
| `SUPABASE_URL` | Yes | Non-secret | `https://[REF].supabase.co` | Base URL of the Supabase project. |
| `SUPABASE_SERVICE_KEY` | Yes | **CRITICAL SECRET** | `eyJ...` | Supabase `service_role` secret key. Bypasses RLS to manage lecture audio objects in private storage bucket. |
| `SUPABASE_KEY` | Optional | **CRITICAL SECRET** | `eyJ...` | Supported operator alias for `SUPABASE_SERVICE_KEY`. Automatically mapped if `SUPABASE_SERVICE_KEY` is not set. |
| `SUPABASE_STORAGE_BUCKET` | Optional | Non-secret | `lectures` | Name of the private Supabase Storage bucket for audio uploads. |
| `GROQ_API_KEY` | Yes | **CRITICAL SECRET** | `gsk_...` | Groq Cloud API key for transcription (Whisper), lecture notes generation, and Ask AI. |
| `GROQ_MODEL` | Optional | Non-secret | `whisper-large-v3` | Groq Whisper model ID for lecture audio transcription. |
| `GROQ_LLM_MODEL` | Optional | Non-secret | `openai/gpt-oss-120b` | Primary Groq LLM model for lecture content generation. |
| `GROQ_LLM_MODELS_FALLBACK`| Optional | Non-secret | `openai/gpt-oss-120b,openai/gpt-oss-20b` | Comma-separated fallback chain for lecture content generation. |
| `GROQ_ASK_AI_MODEL` | Optional | Non-secret | `openai/gpt-oss-20b` | Dedicated LLM model for student Ask AI questions, isolated from lecture generation quotas. |
| `ASK_AI_DAILY_STUDENT_LIMIT`| Optional | Non-secret | `15` | Maximum daily questions per student (resets at midnight UTC). |
| `STALE_JOB_TIMEOUT_SECONDS` | Optional | Non-secret | `300` | Inactivity threshold (5 minutes / 300 seconds) beyond which interrupted jobs are recovered to failed state on startup. |
| `MAX_UPLOAD_SIZE_BYTES` | Optional | Non-secret | `47185920` | Maximum upload size (45 MB), checked on frontend and backend. |
| `TARGET_AUDIO_SAMPLE_RATE` | Optional | Non-secret | `16000` | Audio preprocessing target sample rate (16 kHz mono). |
| `TARGET_AUDIO_CHANNELS` | Optional | Non-secret | `1` | Audio preprocessing channels (mono). |
| `TARGET_AUDIO_BITRATE` | Optional | Non-secret | `32k` | Audio preprocessing bitrate (32 kbps MP3). |
| `ENABLE_NOTE_EMBEDDINGS` | Optional | Non-secret | `false` | Disables redundant note embedding generation during pilot to preserve quota. |
| `CORS_ORIGINS` | Yes | Non-secret | `https://[SITE].netlify.app` | Comma-separated allowed frontend origins. Wildcard `*` is prohibited in production. Trailing slashes are automatically stripped. |
| `DOCS_ENABLED` | Optional | Non-secret | `false` | Disables `/docs`, `/redoc`, and `/openapi.json` endpoints in production. |
| `PORT` | Optional | Non-secret | `7860` | Container listening port (Hugging Face default). |
| `VITE_API_BASE_URL` | Yes (Frontend) | Non-secret | `https://[SPACE].hf.space` | Backend URL for the frontend Vite build. **Do not include trailing slash**. |

---

## 4. Database Backup & Disaster Recovery Policy

To safeguard pilot data against unexpected schema corruption or service disruptions, adhere to the following PostgreSQL backup policy:

### 4.1 Backup Specifications
- **Frequency:** Weekly automated or scheduled manual backup, plus an immediate backup prior to running any database migration.
- **Format:** Custom PostgreSQL archive format (`-Fc`), enabling parallel restore, compression, and selective object restoration.
- **Storage Location:** Off-site, private encrypted storage (e.g. AWS S3 with KMS encryption or local encrypted backup drive) outside the source repository.
- **Retention:** Retain weekly snapshots for 4 weeks; retain monthly snapshots for 3 months.
- **Credentials Protection:** Never commit `.dump` or `.sql` files to git. Never pass database passwords directly in shell commands where they are saved to shell history (`.bash_history`).

### 4.2 Backup Procedure (Using Environment Variable)
Execute in a secure terminal session:
```bash
# Set password temporarily without persisting to history
read -s -p "Enter Supabase DB Password: " DB_PASS
export PGPASSWORD="$DB_PASS"

# Generate compressed custom-format dump
pg_dump -h db.[PROJECT-REF].supabase.co \
        -U postgres \
        -p 5432 \
        -d postgres \
        -Fc \
        -f "sabha_backup_$(date +%Y%m%d_%H%M%S).dump"

# Clear password from environment
unset PGPASSWORD
unset DB_PASS
```

### 4.3 Disaster Recovery / Restore Procedure
To restore from backup to a staging or recovery database:
```bash
read -s -p "Enter Target DB Password: " DB_PASS
export PGPASSWORD="$DB_PASS"

# Perform clean restoration
pg_restore -h db.[TARGET-REF].supabase.co \
           -U postgres \
           -p 5432 \
           -d postgres \
           --clean \
           --if-exists \
           --no-owner \
           "sabha_backup_YYYYMMDD_HHMMSS.dump"

unset PGPASSWORD
unset DB_PASS
```

---

## 5. Safe Manual Alembic Migration Procedure

The database schema is managed via Alembic migrations. The migration state must be verified and executed manually before routing production traffic.

- **Current Migration Head:** `012_add_concept_edges_table`
- **Migration Count:** 12 revisions (`001_initial_phase1_tables` through `012_add_concept_edges_table`).
- **Zero Pending Migrations:** No uncommitted migrations exist. All required tables (`concept_edges`, `lecture_chunks`, `transcripts`, `users`, `lectures`, etc.) are defined.

### Step-by-Step Migration Execution
1. **[MANUAL ACTION - OPERATOR REQUIRED] Create a Pre-Migration Backup:**
   Execute a `pg_dump` as specified in Section 4.2 before applying any migrations.
2. **[MANUAL ACTION - OPERATOR REQUIRED] Prepare Environment:**
   In your local terminal or administrative shell:
   ```bash
   cd major-project/backend
   read -s -p "Enter Production DATABASE_URL: " PROD_DB_URL
   export DATABASE_URL="$PROD_DB_URL"
   ```
3. **[MANUAL ACTION - OPERATOR REQUIRED] Inspect Current Migration Level:**
   ```bash
   alembic current
   ```
4. **[MANUAL ACTION - OPERATOR REQUIRED] Apply Migrations to Head:**
   ```bash
   alembic upgrade head
   ```
5. **[MANUAL ACTION - OPERATOR REQUIRED] Verify Migration State:**
   ```bash
   alembic current
   # Expected output: 012_add_concept_edges_table (head)
   ```
6. **[MANUAL ACTION - OPERATOR REQUIRED] Clear Connection Secret:**
   ```bash
   unset DATABASE_URL
   unset PROD_DB_URL
   ```

---

## 6. Ordered 10-Step Production Deployment Checklist

Follow this sequential checklist to deploy and verify the single-lecturer pilot:

### Step 1: Supabase Cloud Verification & Backup
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify Supabase PostgreSQL project is active with the `pgvector` extension enabled (`CREATE EXTENSION IF NOT EXISTS vector;`).
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify private bucket `lectures` exists under **Storage** with public access disabled.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Execute a baseline `pg_dump` backup of the existing database following Section 4.2.

### Step 2: Safe Alembic Migration to Head
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Follow Section 5 to apply migrations against Supabase.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Confirm `alembic current` matches `012_add_concept_edges_table (head)`.

### Step 3: Hugging Face Space Creation & Docker Setup
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** In Hugging Face, create a new Space:
  - Space Name: `lect-ai-api` (or preferred name)
  - SDK: **Docker** (Blank)
  - Hardware: **CPU Basic** (2 vCPU, 16GB RAM)
  - Visibility: Public (backend API must be accessible to browser clients)
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Connect git repository or push the repository root containing `./Dockerfile`. Ensure UID 1000 and port 7860 contracts are respected.

### Step 4: Backend Secrets & Configuration in Hugging Face
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** In Space Settings -> **Variables and secrets**, configure all required variables:
  - `ENVIRONMENT` = `production`
  - `SECRET_KEY` = `[Generate 64-char random string: openssl rand -hex 32]` (Secret)
  - `DATABASE_URL` = `postgresql+psycopg://postgres:[PWD]@db.[REF].supabase.co:5432/postgres?sslmode=require` (Secret)
  - `SUPABASE_URL` = `https://[REF].supabase.co`
  - `SUPABASE_SERVICE_KEY` = `[Supabase Service Role Key]` (Secret)
  - `SUPABASE_STORAGE_BUCKET` = `lectures`
  - `GROQ_API_KEY` = `gsk_...` (Secret)
  - `GROQ_MODEL` = `whisper-large-v3`
  - `GROQ_LLM_MODEL` = `openai/gpt-oss-120b`
  - `GROQ_LLM_MODELS_FALLBACK` = `openai/gpt-oss-120b,openai/gpt-oss-20b`
  - `GROQ_ASK_AI_MODEL` = `openai/gpt-oss-20b`
  - `ASK_AI_DAILY_STUDENT_LIMIT` = `15`
  - `STALE_JOB_TIMEOUT_SECONDS` = `300`
  - `MAX_UPLOAD_SIZE_BYTES` = `47185920`
  - `ENABLE_NOTE_EMBEDDINGS` = `false`
  - `DOCS_ENABLED` = `false`
  - `PORT` = `7860`
  - `CORS_ORIGINS` = `https://[YOUR-SITE].netlify.app` (Set temporarily or finalize after Step 5)

### Step 5: Netlify Frontend Site Creation & Configuration
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** In Netlify, create a new site from git:
  - Base directory: `frontend`
  - Build command: `npm run build`
  - Publish directory: `dist`
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Configure Netlify environment variable:
  - `VITE_API_BASE_URL` = `https://[USERNAME]-[SPACE-NAME].hf.space` (without trailing slash)
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Deploy the frontend site and note the assigned production domain (e.g. `https://lect-ai-pilot.netlify.app`).

### Step 6: CORS Origin Finalization
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** In Hugging Face Space Settings, update `CORS_ORIGINS` with the exact Netlify domain:
  ```
  CORS_ORIGINS=https://lect-ai-pilot.netlify.app
  ```
  *(Note: Hugging Face automatically restarts the Space when secrets/variables change).*

### Step 7: Backend Health & Readiness Probes
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify backend liveness:
  ```bash
  curl -i https://[SPACE-NAME].hf.space/health
  # Expected: HTTP 200 OK {"status": "ok"}
  ```
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify database readiness:
  ```bash
  curl -i https://[SPACE-NAME].hf.space/health/readiness
  # Expected: HTTP 200 OK {"status": "ok", "database": "connected"}
  ```
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify Swagger documentation is disabled:
  ```bash
  curl -i https://[SPACE-NAME].hf.space/docs
  # Expected: HTTP 404 Not Found
  ```

### Step 8: Frontend Authentication & API Verification
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Open the Netlify URL in a browser.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Log in with the pilot lecturer account.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Refresh the page on a nested route (e.g. `/faculty/dashboard`) to verify SPA client-side routing.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify that the lecturer dashboard loads subjects and batches from the backend without CORS or authentication errors in the browser console.

### Step 9: Audio Upload, Transcription & Generation Smoke Test
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Upload a short sample lecture audio file ($\le 10$ MB).
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Verify processing progress indicators update in real time.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Confirm transcript generation and note generation complete successfully.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Test student Ask AI question and verify response generation within quota limit.

### Step 10: Pilot Monitoring & Weekly Maintenance Schedule
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Check container logs on Hugging Face Spaces for any unhandled exceptions or rate-limiting warnings.
- [ ] **[MANUAL ACTION - OPERATOR REQUIRED]** Add recurring calendar reminder for weekly off-site `pg_dump` backup.

---

## 7. Common Deployment Failures & Troubleshooting Guide

### 7.1 Cold Boot Timeouts & Container Restarts
- **Symptom:** Initial request after idle period returns `HTTP 504 Gateway Timeout` or takes 45–60 seconds.
- **Cause:** Free Hugging Face Spaces sleep after inactivity. The container takes 30–50 seconds to initialize Python runtime, import PyTorch, and connect to database.
- **Remedy:** This is normal behavior for free-tier Spaces. The frontend client has built-in retry handling for initial cold boots. If sub-second startup is required, upgrade the Space to persistent hardware.

### 7.2 CORS Origin Mismatch
- **Symptom:** Browser console logs: `Access to XMLHttpRequest at '...' from origin '...' has been blocked by CORS policy`.
- **Cause:** `CORS_ORIGINS` in Hugging Face does not match the Netlify URL exactly (e.g., mismatched protocol `http://` vs `https://`, mismatched subdomain, or trailing slash difference).
- **Remedy:** Ensure `CORS_ORIGINS` contains the exact scheme and domain shown in the browser address bar (e.g. `https://lect-ai-pilot.netlify.app`). The backend automatically strips trailing slashes, but origins must match protocol and host exactly.

### 7.3 Ephemeral Local Disk Data Loss
- **Symptom:** Audio file uploaded prior to restart returns 404 when requested by lecturer.
- **Cause:** Audio was saved to container local filesystem (`/home/user/app/uploads/`) rather than Supabase Storage.
- **Remedy:** Verify `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` are valid. When properly configured, `StorageService` uploads all audio files directly to the private Supabase `lectures` bucket. Local disk is only used as a transient buffer during FFmpeg conversion and is removed immediately.

### 7.4 Groq Rate Limits (HTTP 429) & Fallback Escalation
- **Symptom:** Lecture content generation fails or logs `429 Too Many Requests`.
- **Cause:** Groq per-minute or per-day token quota reached on primary model (`openai/gpt-oss-120b`).
- **Remedy:** The backend includes automatic fallback. If `openai/gpt-oss-120b` hits rate limits or validation failures, it escalates to `openai/gpt-oss-20b`. If all models are exhausted, the job status reflects rate limiting, and the lecturer can retry once the quota resets.

### 7.5 Supabase RLS / Service Key Errors
- **Symptom:** Audio upload fails with `403 Forbidden` or `new row violates row-level security policy`.
- **Cause:** `SUPABASE_SERVICE_KEY` was configured with the public `anon` key instead of the administrative `service_role` key.
- **Remedy:** In Supabase Dashboard -> **Project Settings** -> **API**, copy the secret `service_role` key (never expose this to the frontend) and paste it into Hugging Face Spaces secrets as `SUPABASE_SERVICE_KEY`.

### 7.6 Alembic Migration Locks / Version Conflicts
- **Symptom:** Running `alembic upgrade head` hangs indefinitely or fails with `Table already exists`.
- **Cause:** Previous migration was interrupted or tables were created manually without updating the `alembic_version` table.
- **Remedy:** Inspect `alembic_version` in Supabase:
  ```sql
  SELECT version_num FROM alembic_version;
  ```
  If the database already matches a specific migration state, use `alembic stamp <revision>` to align Alembic tracking without executing duplicate DDL commands.

---

## 8. Verification & Test Audit Summary

- **Docker Specification Audit:** Root `./Dockerfile` and `backend/Dockerfile` verified for Debian Bookworm non-root user UID 1000, port dynamic `${PORT:-7860}`, single-worker Uvicorn startup, and CPU-only PyTorch optimization.
- **Frontend SPA Routing:** Monorepo `netlify.toml` and `frontend/public/_redirects` verified to rewrite `/*` to `/index.html 200`.
- **Backend Test Suite:** 485 tests passed across the complete backend test suite, validating job recovery, Ask AI isolation, Groq fallback chains, audio safety chunking, and database health probes.
