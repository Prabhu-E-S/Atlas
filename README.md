# ATLAS

**ATLAS** is a zero-cost, local-first personal intelligence workspace built for Windows.

## Current Status
- **Phase 13 (Proactive intelligence and scheduling):** Implemented; durable scheduler, evidence-backed briefings, deadline/conflict checks, schedule controls and run notifications. Local PostgreSQL migration `0010_scheduling` applied.
- **Phase 01 (Development environment and repository foundation):** Completed on branch `dev-prabhu`.
- **Phase 02 (Application shell: frontend and backend):** Implemented (uncommitted on `dev-prabhu`).
- **Phase 03 (Local AI inference):** Implemented (uncommitted on `dev-prabhu`) — provider-neutral `ModelService` backed by local Ollama (`http://127.0.0.1:11434`, `qwen3:4b-instruct`), `/api/v1/chat` SSE streaming & `/api/v1/chat/capabilities`, single-request concurrency limit, cancellation/timeouts, and `Ask ATLAS` streaming UI.
- **Phase 04 (Database and persistent conversations):** Completed on `dev-prabhu` — SQLAlchemy 2.x `Conversation` and `Message` models, Alembic migration (`0001_conversations`), `ConversationRepository` & `ConversationService`, `/api/v1/conversations` endpoints, persistent `Ask ATLAS` history sidebar, DB readiness checks, and `scripts/backup.ps1` (verified against local PostgreSQL 18).
- **Phase 05 (Structured context engine and provenance):** Implemented (uncommitted on `dev-prabhu`) — 8 knowledge & provenance tables (`projects`, `people`, `tasks`, `decisions`, `calendar_events`, `source_records`, `relationships`, `evidence_links`, Alembic migration `0002_knowledge_evidence`), `KnowledgeRepository` & `ContextService`, `/api/v1/projects`, `/api/v1/tasks`, and `/api/v1/context` endpoints, plus database-backed `Projects` & `Tasks` UI views with a Source & Evidence detail panel.
- **Phase 06 (Document ingestion and retrieval-augmented generation):** Implemented (uncommitted on `dev-prabhu`) — Safe local parsers (`PyMuPDF`, `python-docx`, UTF-8 Markdown/text), structural chunking with page/heading coordinates, Alembic migration `0003_documents_rag` (`documents`, `document_versions`, `document_chunks`, `chunk_embeddings`), loopback Ollama `nomic-embed-text` (`768` dims) embeddings with explicit PostgreSQL `local_exact_scan` vector fallback (since `pgvector` is not installed on local PostgreSQL 18 Windows), `/api/v1/documents/*` + cited `use_documents` support on `/api/v1/chat`, and the `Research` library/search/citation preview view.
- **Phase 07 (ATLAS agent harness):** Implemented (uncommitted on `dev-prabhu`) — Startup-frozen `ToolRegistry`, server-side permission policy (`read_only`, `local_write`, `external_write`, `destructive`), payload-hash bound `ApprovalService`, `ExecutionBudget` timeouts/caps/retry rules (`ToolExecutionService`), redacted `AuditRecorder` (`approvals`, `tool_executions`, `audit_events` in Alembic migration `0004_agent_harness`), `/api/v1/approvals/*` endpoints, and Settings harness/approval diagnostics.
- **Phase 08 (LangGraph orchestration):** Implemented (uncommitted on `dev-prabhu`) — Persistent `StateGraph` (`load_conversation`, `classify_request`, `load_context`, `plan`, conditional routing, `run_read_tool`, `prepare_approval`, `wait_for_approval` with `interrupt()`/resume, `execute_approved_action`, `compose_response`, `handle_failure`, `persist_result`), PostgreSQL checkpointer (`AsyncBridgePostgresSaver`), `agent_runs` table (`0005_langgraph_workflows`), `/api/v1/workflows/runs*` JSON + SSE endpoints, and `Activity` UI workflow runner, event timeline, and inline approval resume controls.
- **Phase 09 (Specialized agents):** Implemented (uncommitted on `dev-prabhu`) — Shared `AgentSpec` & `SpecializedAgentRunner`, 4 role-scoped agents (`ProjectAgent`, `ResearchAgent`, `PlanningAgent`, `CommunicationAgent`) sharing `ModelService` and strictly enforced allow-listed read-only tools via `ToolExecutionService`, sequential LangGraph supervisor (`supervisor_step` + `aggregate_results`) with hard delegation caps, explicit unresolved disagreement detection (`AgentDisagreement`), Alembic migration `0006_specialized_agents`, curated evaluation fixtures (`backend/tests/evaluations/`), and multi-agent conflict/provenance UI in `Activity`.
- **Phase 10 (GitHub integration):** Implemented (uncommitted on `dev-prabhu`) — Strictly read-only fine-grained PAT workflow backed by OS Credential Store (`keyring` / Windows Credential Manager, never stored in DB or frontend), rate-limit-aware `GitHubClient` (`Link` pagination, 401/403/404/429 handling, timeouts), normalized `SourceRecord` + `ExternalObjectMap` + `IntegrationSyncRun` tables (`0007_github_integration`), explicit repository allow-listing with many-to-one ATLAS Project links, 4 read-only harness tools (`list_repositories`, `get_repository_activity`, `list_open_issues`, `get_pull_request_summary`) wired to `ProjectAgent`, Settings GitHub allow-list/sync UI, and Project activity panel.
- **Phase 11 (Gmail and Google Calendar integration):** Implemented (uncommitted on `dev-prabhu`) — Installed-app / loopback PKCE S256 read-only Google OAuth flow (`gmail.readonly`, `calendar.readonly`, `userinfo.email` strictly enforced; write/send/modify scopes rejected and zero mutation endpoints exposed) with client config and tokens kept strictly in Windows Credential Manager (`CredentialStore`), incremental Gmail (`historyId` with `404` fallback) & Google Calendar (`syncToken` with `410` fallback, timezone/all-day/`RRULE` normalization, overlap conflict detection) adapters, evidence-linked `ProposedTask` queue (`0008_google_integration`) requiring explicit confirmation into `Task` + `EvidenceLink`, 4 read-only harness tools (`search_email_metadata`, `get_email_message_detail`, `list_calendar_events`, `find_schedule_windows`) wired to `CommunicationAgent` & `PlanningAgent`, Settings Google panel, and live `Inbox` & `Calendar` views.
- **Phase 12 (Controlled task execution):** Implemented (uncommitted on `dev-prabhu`) — Typed `ActionPlan` / `ActionStep` / `LocalActionArtifact` persistence (`0009_action_plans`), schema-validated `ActionPlannerService` & `ActionExecutionService` backed by the startup-frozen `ToolRegistry`, 4 idempotent local reversible harness tools (`create_local_task`, `update_local_task_status`, `save_local_note`, `prepare_unsent_draft` — 18 total allow-listed tools), external writes & v1 destructive actions locked off by default (`HARNESS_EXTERNAL_WRITES_ENABLED=false`, `HARNESS_DESTRUCTIVE_WRITES_ENABLED=false`), untrusted-input approval enforcement, canonical SHA-256 `payload_hash` binding with automatic approval invalidation on payload edits, crash/timeout `outcome_unknown` reconciliation (`/api/v1/action-plans/recover` and `/reconcile`), cancellation rollback notices, and interactive Approval Cards / Artifacts UI in `Tasks` and `Settings`.
- **Phase 14 (Security, privacy and reliability):** Implemented (uncommitted on `dev-prabhu`) — Threat model (`docs/security/threat-model.md`), loopback bind enforcement and `LocalSecurityMiddleware` origin/CSRF checks + security headers (`backend/app/core/security.py`), secret-redacting structured logging (`backend/app/core/logging.py`), symlink-safe document import validation, local backup/restore scripts (`scripts/backup.ps1`, `scripts/restore.ps1`), credential rotation & degraded-mode recovery runbook (`docs/operations.md`), and Phase 14 security test suite (`backend/tests/security/test_phase14_security.py`).
- **Phase 15 (ATLAS v1 release and operational polish):** Implemented (`v1.0.0`, uncommitted on `dev-prabhu`) — Unified cross-source global search (`/api/v1/search` + `Ctrl+K` provenance popover in `AppShell`), v1 runtime/policy/remediation diagnostics (`/api/v1/system/diagnostics` + Settings diagnostics panel), production-like local launcher (`scripts/start.ps1`), cross-source E2E smoke suite (`backend/tests/e2e/test_v1_e2e_smoke.py`), and complete v1 installation/known-limitations documentation.

## Prerequisites (Windows)
- Python 3.12 (`py -3.12`)
- Node.js & npm (compatible with Vite)
- Git
- PostgreSQL 18 (required starting Phase 04)
- Ollama (required starting Phase 03, with `qwen3:4b-instruct` for chat and `nomic-embed-text` for Phase 06 embeddings)

## Quick Setup (Fresh Windows Machine)
1. Copy the environment templates (optional in Phase 01, defaults bind to loopback):
   ```powershell
   Copy-Item .env.example .env
   Copy-Item frontend\.env.example frontend\.env
   ```
2. Set up the Python 3.12 backend virtual environment:
   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   ```
3. Install frontend dependencies:
   ```powershell
   cd ..\frontend
   npm install
   ```
4. Configure local PostgreSQL (required for persistent chat history in Phase 04+):
   - Create a dedicated local role (`atlas`) and database (`atlas`), set `DATABASE_URL` in `.env`, and run:
   ```powershell
   cd ..\backend
   .\.venv\Scripts\alembic.exe upgrade head
   ```
   See [docs/operations.md](./docs/operations.md) for the exact SQL, loopback binding check, and backup/restore commands.
5. Download required local Ollama models (`127.0.0.1:11434`):
   ```powershell
   ollama pull qwen3:4b-instruct
   ollama pull nomic-embed-text
   ```

## Running Locally
Start backend (`http://127.0.0.1:8000`) and frontend (`http://127.0.0.1:5173`) in development mode:
```powershell
.\scripts\dev.ps1
```
Or run the production-like local build (`uvicorn` without `--reload` + built Vite preview):
```powershell
.\scripts\start.ps1 -Rebuild
```
Or manually in two terminals:
- **Backend:**
  ```powershell
  cd backend
  .\.venv\Scripts\Activate.ps1
  python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
  ```
- **Frontend:**
  ```powershell
  cd frontend
  npm run dev -- --host 127.0.0.1 --port 5173
  ```

## Verification Checks
Run automated backend tests, linting, frontend typecheck, and production build:
```powershell
.\scripts\check.ps1
```

## Documentation
- [AGENTS.md](./AGENTS.md) — Repository engineering rules
- [docs/architecture.md](./docs/architecture.md) — Current system architecture
- [docs/roadmap.md](./docs/roadmap.md) — 15-phase implementation roadmap
- [docs/decisions.md](./docs/decisions.md) — Architectural decision records
- [docs/operations.md](./docs/operations.md) — Verified environment versions and operating commands
- [docs/security/threat-model.md](./docs/security/threat-model.md) — Phase 14 threat model and residual risks

## ATLAS v1.0.0 Known Limitations & Deferred Scope
- **Local-only runtime:** ATLAS runs only while the laptop/services are awake (`127.0.0.1` loopback); it does not perform 24/7 cloud monitoring or remote push notifications.
- **Read-only external integrations:** GitHub, Gmail, and Google Calendar adapters remain strictly read-only in v1; external mutations (`HARNESS_EXTERNAL_WRITES_ENABLED=false`) and destructive operations (`HARNESS_DESTRUCTIVE_WRITES_ENABLED=false`) are disabled by default.
- **Vector search fallback:** Local Windows PostgreSQL 18 uses exact-scan cosine + lexical scoring (`local_exact_scan`) because `pgvector` is not installed.
- **Optional post-v1 features (deferred):** Local MCP servers, OS desktop toast notifications, local voice, and automated git release tagging (`git tag -a v1.0.0 -m "ATLAS v1.0.0"` once committed).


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
