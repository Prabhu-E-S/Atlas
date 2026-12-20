# ATLAS Operations & Environment Record

## Observed Windows Environment (Verified 2026-12-17)
- **OS:** Windows (Active workspace: `D:\Projects\Atlas`)
- **Disk Space:** `D:` 45.09 GB free (79.05 GB used); `C:` 23.28 GB free (208.25 GB used)
- **Git:** `2.52.0.windows.1`
- **Python (Backend venv):** `3.12.10` via `py -3.12` (system default `python` is `3.14.0`; backend explicitly uses `3.12.10`)
- **Node.js / npm:** `v24.15.0` / `11.12.1`
- **PostgreSQL:** `PostgreSQL Server 18` installed (`C:\Program Files\PostgreSQL\18`), service `postgresql-x64-18` running on port `5432` (`pg_isready` confirmed connections on `127.0.0.1:5432`; note `postgresql.conf` currently listens on `0.0.0.0`/`::` — set `listen_addresses = 'localhost'` to restrict strictly to loopback; `pg_trgm` available, `pgvector` not installed so ATLAS uses documented `local_exact_scan` vector fallback)
- **Ollama:** `0.40.23` running at `http://127.0.0.1:11434` with `qwen3:4b-instruct` (`Q4_K_M`, 2.5 GB disk, ~3.2 GB RAM on CPU; ~5.4–6.7 tok/s, ~27s cold load) and `nomic-embed-text` (274 MB, `768`-dim embeddings via `/api/embed`)

## PostgreSQL Setup, Migrations & Backup (Phase 04)
1. **Create dedicated local role & database** (run in `psql` as your PostgreSQL superuser; choose a strong local password and never commit it):
   ```sql
   CREATE ROLE atlas WITH LOGIN PASSWORD '<CHOOSE_LOCAL_PASSWORD>';
   CREATE DATABASE atlas OWNER atlas;
   REVOKE ALL ON DATABASE atlas FROM PUBLIC;
   ```
   *(Optional loopback hardening in `C:\Program Files\PostgreSQL\18\data\postgresql.conf`: set `listen_addresses = 'localhost'` and restart service `postgresql-x64-18`.)*
2. **Configure `.env`** (copy `.env.example` to `.env` and update `DATABASE_URL`):
   ```ini
   DATABASE_URL=postgresql+psycopg://atlas:<CHOOSE_LOCAL_PASSWORD>@127.0.0.1:5432/atlas
   ```
3. **Run Alembic migrations:**
   ```powershell
   cd backend
   .\.venv\Scripts\alembic.exe upgrade head
   ```
4. **Backup & Restore:**
   ```powershell
   # Backup to gitignored data/backups/
   .\scripts\backup.ps1

   # Restore into a clean local database
   & "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" --clean --if-exists --no-owner --dbname="postgresql://atlas:<PASSWORD>@127.0.0.1:5432/atlas" "D:\Projects\Atlas\data\backups\atlas_backup_<TIMESTAMP>.dump"
   ```

## Operating Commands (PowerShell)
- **Start both backend & frontend:** `.\scripts\dev.ps1`
- **Run full verification suite (pytest, ruff, vitest, tsc, vite build):** `.\scripts\check.ps1`
- **Frontend unit tests only:**
  ```powershell
  cd frontend
  npm test
  ```
- **Backend tests only:**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -v
  ```
- **Backend lint only:**
  ```powershell
  cd backend
  .\.venv\Scripts\ruff.exe check .
  ```
- **Frontend build & typecheck:**
  ```powershell
  cd frontend
  npx tsc --noEmit
  npm run build
  ```


## Phase 13 - Proactive intelligence and scheduling

APScheduler 3.11.3 drives a 10-second local poll. PostgreSQL is the source of truth
for scheduled_jobs, job_runs (including briefing/deadline results), and scheduler_leases.
A global atomic lease serializes work across workers; a unique occurrence key deduplicates
runs. The lease expires after 600 seconds; each handler has a 240-second timeout.
Interrupted runs become visible errors rather than silently repeating.

Settings exposes seven explicit job types: GitHub/Gmail/Calendar read-only sync,
daily briefing, weekly review, deadline scan, and integration health check.
No schedules are created automatically. Configure cron and timezone (Asia/Kolkata by
default), pause/resume, run now, edit, and inspect/retry safe failures. Numeric cron
weekdays follow APScheduler: Monday=0; named weekdays avoid ambiguity.
Overview and Activity show persistent run history, evidence references and notifications.
Briefings use bounded actual tasks/events/source records. Weekly reviews use a seven-day
source window; daily uses one day. Deadline scans exclude completed/cancelled tasks,
exclude cancelled/past events, and report timed-event overlaps.

Missed occurrences coalesce into one catch-up run on startup. Pausing does not cancel
an already executing sync; pending runs are skipped. Resume calculates a future occurrence.
Transient safe failures retry at most three attempts, with 60/120-second backoff;
rate limits use a conservative one-hour cooldown. No external writes, arbitrary code,
serialized callable jobs, desktop push provider, or background cloud monitoring.
SCHEDULER_ENABLED=false stops automatic dispatch. Queued work waits until re-enabled.
Results contain private summaries in the local database, never application logs.

Run `backend/.venv/Scripts/alembic.exe upgrade head` from backend before starting the
updated application. Migration 0010_scheduling adds the three tables. Existing Phase 12
data is retained. This version must run with the completed 0010 schema (not an earlier
unapplied draft). The scheduled-results display is capped at the 50 most recent runs;
older history remains in the database. Desktop toast notifications are deferred.
