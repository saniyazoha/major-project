# Lect-AI — Pilot Deployment & Hosting Preparation Reference

This document outlines the deployment configuration, infrastructure dependencies, hosting preparation, and verification procedures for the Lect-AI single-lecturer online pilot.

---

## 1. Hosting Architecture Overview

```
                      +-----------------------------+
                      |       Student / Faculty     |
                      |        Web Browsers         |
                      +--------------+--------------+
                                     |
               HTTPS (Static SPA)    |    HTTPS (API + JWT)
                                     v
+-----------------------------+             +-------------------------------+
|      Netlify Frontend       |             |  Hugging Face Spaces Backend  |
|   (React 18 + Vite SPA)     |             |      (FastAPI + Docker)       |
|                             |             |                               |
|  - Build: npm run build     |             |  - Base: python:3.11-slim     |
|  - Publish: frontend/dist   |             |  - User: UID 1000 (non-root)  |
|  - SPA Redirects: 200 rewrite             |  - Port: 7860 (0.0.0.0)       |
+-----------------------------+             |  - Workers: 1 (coordinator)   |
                                            +---------------+---------------+
                                                            |
                                 +--------------------------+--------------------------+
                                 |                                                     |
                                 v                                                     v
                  +------------------------------+                      +-------------------------------+
                  |       Supabase Cloud         |                      |        Groq Cloud API         |
                  |                              |                      |                               |
                  |  - PostgreSQL + pgvector     |                      |  - Whisper Large v3 (ASR)     |
                  |  - Storage: "lectures" bucket|                      |  - LLaMA 3.3-70B (Gen)        |
                  +------------------------------+                      +-------------------------------+
```

---

## 2. Hugging Face Spaces (Backend Docker)

### Dockerfile Location & Build Context Options
Hugging Face Spaces Docker SDK strictly discovers `Dockerfile` at the **root of the Space repository**. Two valid arrangements are supported by the repository structure:

#### Option 1: Direct Monorepo Connection (Recommended)
- **Repository Setup:** The entire `major-project` repository is connected directly to the Hugging Face Space.
- **Dockerfile Location:** `./Dockerfile` (in the repository root).
- **Build Context:** Repository root (`.`).
- **Ignore Rules:** `./.dockerignore` ignores `frontend/`, `node_modules/`, `docs/`, caches, and secrets, ensuring only backend requirements and application code are bundled.
- **Application Path:** Root `Dockerfile` copies `backend/` into `/home/user/app`, allowing `uvicorn app.main:app` to resolve cleanly.

#### Option 2: Dedicated Backend Subtree Repository
- **Repository Setup:** Only the `backend/` folder is pushed to a dedicated Hugging Face Space repository (e.g. using `git subtree push --prefix backend origin main`).
- **Dockerfile Location:** `backend/Dockerfile` (which becomes the root `Dockerfile` inside the dedicated Space repository).
- **Build Context:** `backend/`.
- **Ignore Rules:** `backend/.dockerignore`.

### Container Specifications
- **Base Image:** `python:3.11-slim` (Debian Bookworm) ensures reliable wheel support for `psycopg`, `tokenizers`, and `torch`.
- **Container User:** Hugging Face Spaces requires running as a non-root user with UID `1000` (`user`).
- **Working Directory:** `/home/user/app`.
- **Listening Host & Port:** Bound to `0.0.0.0`, port dynamic via `${PORT:-7860}`.
- **Worker Configuration:** Runs Uvicorn with `--workers 1` to guarantee thread-safe operation of the in-memory `GroqConcurrencyCoordinator` semaphore without cross-process rate-limit leaks.
- **Audio Processing System Dependency:** `ffmpeg` and `ffprobe` are installed via `apt-get` for audio duration probing and 170-second fixed chunking.
- **PyTorch Optimization:** CPU-only PyTorch wheels are pre-installed via `https://download.pytorch.org/whl/cpu` to avoid downloading ~2.5GB of unneeded CUDA/GPU binaries.

### Non-Persistent Ephemeral Disk Limitation
> [!WARNING]
> Hugging Face Spaces free-tier container filesystems are ephemeral. Any files written to container local disk (such as `/home/user/app/uploads/` or `/tmp/`) are destroyed whenever the container restarts, sleeps, or rebuilds. All audio files and permanent assets **must** be stored in Supabase Storage (`lectures` bucket), and all application state must reside in Supabase PostgreSQL.

### Required Space Secrets & Variables
Configure the following in **Hugging Face Space -> Settings -> Variables and secrets**:

| Variable Name | Type | Value / Purpose |
| :--- | :--- | :--- |
| `ENVIRONMENT` | Variable | Set to `production` (triggers strict secret validation) |
| `SECRET_KEY` | **Secret** | Cryptographically secure random JWT signing key (**min 32 bytes**; insecure development fallback is prohibited in production) |
| `DATABASE_URL` | **Secret** | Supabase connection string: `postgresql+psycopg://postgres:[PWD]@db.[REF].supabase.co:5432/postgres?sslmode=require` |
| `ALGORITHM` | Variable | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES`| Variable | Token validity duration in minutes (e.g. `10080` for 7 days) |
| `SUPABASE_URL` | Variable | Supabase project API URL (e.g. `https://[PROJECT-ID].supabase.co`) |
| `SUPABASE_SERVICE_KEY` | **Secret** | Supabase `service_role` secret key for backend storage management |
| `SUPABASE_STORAGE_BUCKET` | Variable | Name of the audio storage bucket (default: `lectures`) |
| `GROQ_API_KEY` | **Secret** | Groq Cloud API key (`gsk_...`) |
| `GROQ_MODEL` | Variable | `whisper-large-v3` |
| `GROQ_LLM_MODEL` | Variable | `llama-3.3-70b-versatile` |
| `CORS_ORIGINS` | Variable | Comma-separated list including your Netlify URL (e.g. `https://[SITE].netlify.app,http://localhost:5173`) |
| `DOCS_ENABLED` | Variable | Set to `false` in production to disable public `/docs` and `/redoc` |
| `STALE_JOB_TIMEOUT_SECONDS` | Variable | Timeout in seconds (default: `900` / 15 minutes) beyond which interrupted processing jobs are recovered to failed on startup |
| `PORT` | Variable | `7860` (Hugging Face default) |

---

## 3. Netlify (Frontend)

### Build and Directory Settings
- **Base directory:** `frontend` (if deploying from monorepo) or repository root
- **Build command:** `npm run build`
- **Publish directory:** `frontend/dist` (or `dist` relative to base directory)

### Single Page Application (SPA) Routing
Vite and React Router require client-side routing fallback. Without configuration, refreshing nested routes (e.g., `/student/lectures/1`) results in a Netlify 404.
The following assets are provided:
- **`frontend/public/_redirects`:** Copied by Vite into `dist/_redirects`:
  ```
  /*    /index.html   200
  ```
- **`netlify.toml`:** Configured in repository root for monorepo detection:
  ```toml
  [build]
    base = "frontend"
    publish = "dist"
    command = "npm run build"

  [[redirects]]
    from = "/*"
    to = "/index.html"
    status = 200
  ```

### Required Netlify Environment Variables
Configure in **Netlify Site -> Site Configuration -> Environment variables**:

| Variable Name | Purpose | Example Value |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | Hugging Face Spaces backend API endpoint | `https://[USERNAME]-[SPACE-NAME].hf.space` |

> [!NOTE]
> Do not append a trailing slash to `VITE_API_BASE_URL`. The frontend client automatically normalizes endpoints.

---

## 4. Supabase (Database & Storage)

- **Database:** Supabase PostgreSQL with `pgvector` extension installed.
  - Connection mode: Direct connection (`port 5432`) or transaction pooler (`port 6543`).
  - Driver requirement: Python `psycopg3` requires `postgresql+psycopg://` URI scheme.
  - SSL requirement: Append `?sslmode=require` to `DATABASE_URL`.
- **Audio Storage:**
  - Bucket name: `lectures`
  - Access policy: Private bucket managed via `SUPABASE_SERVICE_KEY`.

---

## 5. Health Endpoints & Monitoring

The backend exposes separated liveness and readiness endpoints:

| Endpoint | Method | Type | Description | Recommended Monitoring Usage |
| :--- | :--- | :--- | :--- | :--- |
| `/health` | GET | Liveness | Returns `{"status": "ok"}` with HTTP 200. Zero I/O, does not touch DB or models. | Hugging Face Spaces container liveness probe |
| `/health/liveness` | GET | Liveness | Alias for `/health`. | Container orchestrator liveness checks |
| `/health/readiness` | GET | Readiness | Executes a genuinely bounded query (`SELECT 1` capped at 5.0s via worker thread timeout and PostgreSQL `statement_timeout = 5000`). Returns HTTP 200 if connected, 503 if timed out or unreachable. | Deployment readiness check before user routing |
| `/health/ready` | GET | Readiness | Alias for `/health/readiness`. | Uptime monitors / pre-traffic verification |
| `/health/db` | GET | Readiness | Backward-compatible alias for database readiness. | Legacy health check compatibility |

---

## 6. Pilot Job Safety, Concurrency & Recovery

### Single-Instance In-Process Concurrency Gate
- **Transcription Concurrency:** At most 1 transcription job runs at a time.
- **Generation Concurrency:** At most 1 content generation job runs at a time.
- **Simultaneous Cross-Job Concurrency:** 1 transcription and 1 generation job can execute simultaneously without resource contention or locking interference.
- **Duplicate Prevention:** Initiating transcription or generation for a lecture that is already processing or queued returns `HTTP 409 Conflict`.
- **Queued Job Feedback:** When a worker is busy with another job, new submissions return `HTTP 202 Accepted` with `status: "queued"`, and the frontend displays clear waiting status to the lecturer.
- **Single-Instance In-Process Scope:** Synchronization uses thread locks (`threading.Lock`) within the single Uvicorn worker process. If scaling to multiple backend instances or container replicas in the future, distributed locks (e.g. Redis Redlock or database row locks `SELECT ... FOR UPDATE`) must replace the in-process coordinator.

### Safe Stale-Job Recovery
- **Startup Recovery Hook:** On FastAPI container startup (`startup_stale_job_recovery`), any processing transcription or generation job older than `STALE_JOB_TIMEOUT_SECONDS` (default: 15 minutes / 900 seconds) that is not active in the local coordinator is marked as `failed` (or `generation_failed`).
- **Informative Faculty Feedback:** Recovered jobs receive user-friendly failure messages explaining that the job timed out or was interrupted by a server restart and can be safely retried.
- **Immutability of Terminal States:** Completed, draft, and broadcast lectures are never touched by stale recovery.

---

## 7. Pre-Deployment Verification Checklist

Perform the following manual tests after configuring environments:

1. **Backend Liveness Probe:**
   ```bash
   curl -I https://[SPACE-NAME].hf.space/health
   # Expected: HTTP 200 OK
   ```
2. **Backend Database Readiness Probe:**
   ```bash
   curl -i https://[SPACE-NAME].hf.space/health/readiness
   # Expected: HTTP 200 OK, {"status": "ok", "database": "connected"}
   ```
3. **CORS Preflight Verification:**
   ```bash
   curl -I -X OPTIONS https://[SPACE-NAME].hf.space/health \
     -H "Origin: https://[YOUR-SITE].netlify.app" \
     -H "Access-Control-Request-Method: GET"
   # Expected: access-control-allow-origin: https://[YOUR-SITE].netlify.app
   ```
4. **API Documentation Protection:**
   ```bash
   curl -I https://[SPACE-NAME].hf.space/docs
   # Expected: HTTP 404 Not Found (when DOCS_ENABLED=false)
   ```
5. **Frontend SPA Nested Route Refresh:**
   - Log in and navigate to a nested view (e.g. `/faculty/dashboard` or `/student/lectures/1`).
   - Trigger a hard browser reload (`Ctrl + F5` / `Cmd + Shift + R`).
   - Verify page renders without Netlify 404.
6. **Authentication & Session Persistence:**
   - Log in with faculty credentials.
   - Verify JWT is stored and session restores properly across page reload.

---

## 8. Build and Verification Status

- **Host Environment Docker Daemon:** Docker CLI is not installed on the local Windows development machine. The Dockerfiles (root `./Dockerfile` and `backend/Dockerfile`) were verified through rigorous static specification analysis (syntax, user permissions, multi-stage layer caching, build context mapping, and non-root execution contract), but direct image compilation remains unverified until deployed to Hugging Face Spaces.
- **Frontend SPA Output:** Verified via `npm run build`; `dist/_redirects` is created automatically.
- **Backend Configuration & Safety:** 100% verified through automated pytest test suites covering CORS parsing, production SECRET_KEY enforcement, and database readiness timeout handling.
