# ATLAS Architecture

> This document reflects what currently exists in the repository, alongside the planned boundary principles.

## Current State (Phase 13)
- **Frontend (`frontend/`):** Responsive dark-mode application shell using flat, solid surfaces (`#1D1E22` Charcoal Gray outer panels, `#0B0C0E` black frame gaps, `#131416` Obsidian Black cards, `#1B1C20` inset surfaces, `#27292E` Slate Surface, `#FFFFFF` high-contrast runtime card, `#10B981` & `#6EE7B7` Emerald/Mint accents, `#F57C31` Tangerine Orange, zero CSS gradients) on `http://127.0.0.1:5173`.
  - **Routing (`src/app/`):** History-based router and keyboard-accessible sidebar navigation across `Overview`, `Ask ATLAS`, `Projects`, `Tasks`, `Inbox`, `Calendar`, `Research`, `Activity`, and `Settings`, plus `Ctrl+K` view-jump command bar (all 9 primary views implemented).
  - **Single Typed API Client (`src/services/api.ts`):** Calls `VITE_API_BASE_URL` with request timeouts, `AbortController` cancellation, SSE frame buffering (`streamChatMessage` + RAG citations, `streamWorkflowRun`), conversation pagination/deletion (`fetchConversations`, `fetchConversationDetail`, `deleteConversation`), Phase 05 project/task/decision/context helpers, Phase 06 document/search/ask helpers (`fetchDocumentCapabilities`, `fetchDocuments`, `uploadDocument`, `importLocalPath`, `fetchDocumentDetail`, `reindexDocument`, `deleteDocument`, `searchDocuments`, `askDocuments`), Phase 07 harness helpers (`fetchApprovals`, `decideApproval`, `fetchHarnessTools`, `fetchAuditEvents`), Phase 08 workflow helpers (`fetchWorkflowRuns`, `startWorkflowRun`, `resumeWorkflowRun`, `streamWorkflowRun`), Phase 10 read-only GitHub helpers (`fetchGitHubStatus`, `connectGitHubToken`, `disconnectGitHub`, `fetchGitHubRepositories`, `saveGitHubRepositorySelection`, `syncGitHubRepositories`, `fetchGitHubSyncRuns`, `fetchProjectGitHubActivity`), Phase 11 read-only Google OAuth PKCE / Gmail / Calendar / ProposedTask helpers (`fetchGoogleStatus`, `saveGoogleClientConfig`, `startGoogleOAuth`, `finishGoogleOAuthCallback`, `disconnectGoogle`, `syncGoogleSources`, `fetchGoogleMessages`, `linkGoogleEmailToProject`, `fetchProposedTasks`, `confirmProposedTask`, `dismissProposedTask`, `fetchGoogleCalendarEvents`, `linkGoogleEventToProject`), Phase 12 controlled action plan helpers (`fetchActionPlans`, `createActionPlan`, `fetchLocalArtifacts`, `editActionStep`, `decideActionStep`, `executeActionPlan`, `reconcileActionStep`, `cancelActionPlan`), and normalized `ApiClientError` handling.
  - **Ask ATLAS Chat (`src/features/chat/AskAtlasView.tsx`):** Persistent conversation history sidebar (with hover delete button cascading database removal), optional `Use Documents` RAG grounding toggle with inline source pills, and live streaming chat workspace (`Send`, `Stop`, `New Chat`, `Load more`, and honest `Database not active` fallback when unconfigured).
  - **Research & Local Documents (`src/features/research/ResearchView.tsx`):** Upload or allowlisted local path ingestion for PDF, DOCX, Markdown, and TXT, document library with version replacement/re-index/delete controls, filtered hybrid search & cited Q&A separating generated model synthesis from verbatim excerpts, and a chunk preview inspector.
  - **Projects, Tasks, Approval Cards & Evidence (`src/features/projects/`, `src/features/tasks/`, `src/features/approvals/`):** Database-backed `ProjectsView` (linked tasks, active/superseded/conflicting decisions, linked GitHub repositories/PRs/issues/commits with sync freshness, inline creation), `TasksView` (`all`/`open`/`conflicting`/`done` filters, task creation, status toggling) paired with a shared `EvidencePanel`, and `ActionPlanApprovalPanel` displaying per-step `target`, account, expected side effects, requested permission, approval expiration, canonical SHA-256 `payload_hash`, inline payload edit (with automatic approval invalidation), `Approve Step` / `Reject Step` / `Execute Ready Steps` / `Cancel Plan` (with non-rollback warnings) / `Reconcile Outcome` controls, and saved local notes / unsent drafts (`Unsent Review — Never Sent`).
  - **Activity & LangGraph Workflows (`src/features/activity/ActivityView.tsx`):** Live workflow prompt runner streaming `workflow_started`, `node_transition`, `agent_started`, `agent_completed`, `tool_started`, `tool_completed`, `approval_required`, `workflow_paused`, `workflow_completed`, and `workflow_failed` SSE events, persisted `AgentRun` history inspector, `Approve & Resume` / `Reject & Resume` controls for paused threads, per-agent findings with `evidence_refs` provenance tags, and an explicit `Unresolved Disagreements` panel.
  - **Inbox & Calendar (`src/features/inbox/InboxView.tsx`, `src/features/calendar/CalendarView.tsx`):** Bounded read-only Gmail triage showing untrusted-origin tags, search filtering, explainable project match suggestions, explicit project linking, and evidence-linked `ProposedTask` confirmation/dismissal (never sending email or auto-creating tasks); chronological Calendar schedule view preserving timezones, all-day spans, `RRULE` recurrence metadata, and overlap conflict alerts.
  - **System Status & Truthful Views (`src/features/system/`, `src/features/settings/integrations/`):** Live `Overview` bento dashboard (showing live project, task, indexed document, pending approval counts, GitHub sync summary, and Google Calendar/Inbox status when available) and `Settings` diagnostics backed by `/api/v1/system/status` + Agent Harness tools/approvals + `GitHubIntegrationPanel` + `GoogleIntegrationPanel` (PKCE OAuth client setup, strictly read-only authorization flow, Testing-mode 7-day token notice, incremental sync, and disconnect).
- **Backend (`backend/`):** FastAPI application on `http://127.0.0.1:8000` exposing:
  - Health checks & Lifespan: `GET /health/live` and `GET /health/ready` (reports live Ollama and PostgreSQL/schema readiness without crashing; disposes DB pools and LangGraph checkpointer pools cleanly on shutdown).
  - Versioned `/api/v1` router (`app/api/v1/router.py`):
    - `GET /api/v1/system/status` (`app/api/v1/system.py`) reporting non-sensitive version, local service reachability, and capability availability (`workflows`, `specialized_agents`, `integrations`, and Phase 12 `action_execution` active).
    - `GET /api/v1/chat/capabilities` and `POST /api/v1/chat` (`app/api/v1/chat.py`) supporting persistent user/assistant turns, SSE streaming, and incomplete/disconnect protection.
    - `GET /api/v1/conversations`, `POST /api/v1/conversations`, `GET /api/v1/conversations/{id}`, and `DELETE /api/v1/conversations/{id}` (`app/api/v1/conversations.py`) with bounded pagination and cascading message deletion.
    - `GET /api/v1/projects`, `POST /api/v1/projects`, and `GET /api/v1/projects/{project_id}/context` (`app/api/v1/projects.py`).
    - `GET /api/v1/tasks`, `POST /api/v1/tasks`, and `PATCH /api/v1/tasks/{task_id}` (`app/api/v1/tasks.py`).
    - `/api/v1/context` routes (`app/api/v1/context.py`) for decisions (including superseding), people, calendar events, typed relationships, conflict reporting, and source lookup.
    - `/api/v1/documents` routes (`app/api/v1/documents.py`) for capabilities, upload, allowlisted path import, paginated inspection, re-indexing, deletion, hybrid retrieval (`POST /search`), and cited Q&A (`POST /ask`), plus `use_documents` RAG support in `/api/v1/chat`.
    - `/api/v1/approvals` routes (`app/api/v1/approvals.py`) for pending approval queue, explicit approve/reject decisions, allow-listed tool inspection (`/tools`), redacted audits (`/audit`), and controlled test execution (`/test-execute`).
    - `/api/v1/workflows` routes (`app/api/v1/agent_runs.py`) for listing persisted workflow runs (`GET /runs`), inspecting a run (`GET /runs/{run_id}`), starting JSON or SSE-streamed LangGraph workflows (`POST /runs`), and resuming paused `interrupt()` approvals (`POST /runs/{run_id}/resume`).
    - `/api/v1/integrations/github` routes (`app/api/v1/github.py`) for status (`GET /status`), PAT validation (`POST /connect`, `POST /disconnect`), allow-list & project mapping (`GET /repositories`, `PUT /repositories/selection`), incremental sync (`POST /sync`, `GET /sync-runs`), and project-scoped GitHub activity (`GET /projects/{project_id}/activity`).
    - `/api/v1/integrations/google` routes (`app/api/v1/google.py`, strictly read-only with zero send/create/delete endpoints) for non-secret status (`GET /status`), client config (`POST /config`), PKCE OAuth start & loopback/code callback (`POST /oauth/start`, `GET|POST /oauth/callback`, `POST /disconnect`), incremental sync (`POST /sync`), synced Gmail messages & project linking (`GET /messages`, `PUT /messages/{id}/project`), candidate task proposals & explicit confirmation (`GET /proposed-tasks`, `POST /proposed-tasks/{id}/confirm`, `POST /proposed-tasks/{id}/dismiss`), and Calendar events & project linking (`GET /calendar/events`, `PUT /calendar/events/{id}/project`).
    - `/api/v1/action-plans` routes (`app/api/v1/action_plans.py`) for listing and creating validated multi-step `ActionPlan`s (`GET`, `POST`), editing step payloads with automatic `payload_hash` recomputation & approval invalidation (`PATCH /{plan_id}/steps/{step_id}`), exact-hash approval/rejection (`POST /{plan_id}/steps/{step_id}/decide`), controlled step execution through `ToolExecutionService` (`POST /{plan_id}/execute`), `outcome_unknown` reconciliation & crash recovery (`POST /{plan_id}/steps/{step_id}/reconcile`, `POST /recover`), plan cancellation with rollback warnings (`POST /{plan_id}/cancel`), and listing saved local notes and unsent drafts (`GET /artifacts`).
  - **Domain Services, LangGraph Orchestration & Data Layer:**
    - `ModelService` (`app/services/model_service.py`) + loopback-only `OllamaClient` (`app/integrations/ollama/client.py`).
    - `AgentWorkflowService` (`app/services/agent_workflow_service.py`) + LangGraph `StateGraph` (`app/workflows/graph.py`, `state.py`, `supervisor.py`, `nodes/intake.py`, `nodes/execution.py`, `nodes/compose.py`) + `AsyncBridgePostgresSaver` (`app/workflows/checkpointer.py`) + specialized role registry (`app/agents/`: `project_agent`, `research_agent`, `planning_agent`, `communication_agent`), routing all tool calls exclusively through `ToolExecutionService` (`app/harness/`).
    - Read-only GitHub adapter (`app/integrations/credentials.py`, `app/integrations/github/{client.py,normalizers.py,sync.py}`) + read-only Google OAuth PKCE / Gmail / Calendar adapters (`app/integrations/google/oauth.py`, `app/integrations/gmail/{client.py,normalizers.py,sync.py}`, `app/integrations/calendar/{client.py,normalizers.py,sync.py}`), `ActionExtractionService` (`app/services/action_extraction.py`), `ActionPlannerService` (`app/services/action_planner.py`), `ActionExecutionService` (`app/services/action_execution.py`), and 18 total allow-listed harness tools (14 read-only tools plus 4 local-only reversible Phase 12 tools in `app/harness/tools/local_task_tools.py`).
    - `DatabaseManager` (`app/database/engine.py`), SQLAlchemy 2.x models (`conversations.py`, `knowledge.py`, `evidence.py`, `documents.py`, `runtime.py`, `integrations.py`, `actions.py`), Alembic migrations (`backend/alembic/`, head `0010_scheduling`), repositories (`conversations.py`, `knowledge.py`, `documents.py`), services (`conversation_service.py`, `context_service.py`, `document_service.py`, `action_extraction.py`, `action_planner.py`, `action_execution.py`), RAG modules (`app/documents/`), and ATLAS agent harness (`app/harness/`).
  - Standardized error envelope (`app/core/errors.py`): `{ code, message, request_id, field_errors? }` with `X-Request-ID` correlation and zero stack-trace leakage.
- **CORS:** Restricted to `FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default) without wildcard credentials.

## Local Deployment Shape (Loopback Only)
- React/Vite UI: `http://127.0.0.1:5173`
- FastAPI Backend: `http://127.0.0.1:8000`
- Ollama API: `http://127.0.0.1:11434` (`qwen3:4b-instruct`, `nomic-embed-text`)
- PostgreSQL: `127.0.0.1:5432` (exact-scan vector fallback in `chunk_embeddings`)
- Local Data Directory: `D:\Projects\Atlas\data` (gitignored; backups in `data/backups/`, uploaded files in `data/documents/`, allowlisted imports in `data/imports/`)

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
