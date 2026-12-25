# ATLAS — Local-First Personal Intelligence & Controlled Execution Workspace

**ATLAS** (`v1.0.0`) is a **zero-cost (₹0), local-first AI personal intelligence workspace** built for Windows. Unlike simple RAG wrappers or autonomous scripts, ATLAS separates **untrusted external content**, **structured provenance memory**, **workflow orchestration**, and **server-enforced tool execution** behind explicit cryptographic approvals.

Every service runs strictly on local loopback (`127.0.0.1`) using **FastAPI**, **PostgreSQL 18**, **LangGraph**, **Ollama**, and **React 19 + TypeScript**, with zero paid cloud dependencies or remote telemetry.

---

## Architecture Overview

```mermaid
flowchart LR
    UI["React 19 + TypeScript UI\n127.0.0.1:5173"] -->|Origin & CSRF Guarded /api/v1| API["FastAPI Backend\n127.0.0.1:8000"]
    API --> LG["LangGraph StateGraph + Supervisor\n(4 Role-Scoped Agents)"]
    LG --> Harness["Agent Harness & Policy Engine\n(18 Allow-Listed Tools, SHA-256 Approvals)"]
    API --> Harness
    API --> Sched["APScheduler 3.11.3\n(Atomic PG Lease & Briefings)"]
    Harness --> DB[("PostgreSQL 18\n10 Alembic Migrations")]
    API --> DB
    API --> Ollama["Local Ollama Runtime\n127.0.0.1:11434"]
    API --> Ext["Read-Only Adapters\nGitHub PAT | Google OAuth PKCE"]
    Ext --> Creds["Windows Credential Manager\n(keyring)"]
```

---

## Core Features & Working Functionality

### 1. Local AI Inference & Persistent Chat (`Ask ATLAS`)
- **Loopback Ollama Integration:** Streams responses via SSE (`/api/v1/chat`) using local `qwen3:4b-instruct` with configurable timeouts (`120s`), single-slot concurrency locking (`429 model_busy` protection), and cooperative `Stop` cancellation.
- **Persistent Conversation History:** Full turn history stored in PostgreSQL (`conversations`, `messages`) with paginated loading and cascading deletion directly from the sidebar.
- **Incomplete-Turn Safety:** Disconnected or interrupted streams persist partial responses with explicit `incomplete` / `error` status rather than falsely marking turns completed.

### 2. Structured Context & Provenance Engine (`Projects`, `Tasks`)
- **Typed Knowledge Graph:** Models **Projects**, **Tasks**, **Decisions**, **People**, **Calendar Events**, **Source Records**, typed **Relationships**, and **Evidence Links** in PostgreSQL rather than untyped JSON blobs.
- **Provenance & Contradiction Tracking:** Every fact tracks its `source_record_id` and `observed_at` timestamp. Conflicting decisions and superseded history remain queryable rather than overwritten silently.

### 3. Local Document Ingestion & Hybrid RAG (`Research`)
- **Safe Document Parsing:** Supports **PDF** (`PyMuPDF`), **DOCX** (`python-docx`), **Markdown**, and **UTF-8 TXT** via multipart upload or allow-listed local folder import (`DOCUMENT_IMPORT_ROOTS` / `data/imports/`).
- **Path & Symlink Hardening:** Enforces file size limits (`10 MB` default), canonical path traversal checks, and explicit symlink rejection before reading disk files.
- **Local Hybrid Retrieval:** Generates `768`-dimension dense embeddings locally via Ollama `nomic-embed-text` and combines cosine similarity + lexical scoring (`local_exact_scan` in PostgreSQL, automatically falling back to `lexical_only` mode when embeddings are unavailable). Ask queries support both `Research` Q&A and `Use Documents` grounding in `Ask ATLAS` with inline chunk citations.

### 4. Multi-Agent LangGraph Orchestration (`Activity`)
- **Durable Workflow Execution:** Runs a persistent `StateGraph` backed by `AsyncBridgePostgresSaver` (Windows `ProactorEventLoop`-compatible PostgreSQL checkpointing) supporting live SSE progress streaming (`node_transition`, `agent_started`, `tool_completed`, `workflow_paused`).
- **Sequential Role-Scoped Supervisor:** Routes tasks sequentially across 4 isolated specialists (`project_agent`, `research_agent`, `planning_agent`, `communication_agent`) with bounded delegation depth, narrow `ContextPackage` isolation, per-agent tool allow-lists, and explicit **`UnresolvedDisagreement`** surfacing when sources conflict.
- **Human-in-the-Loop Interrupts:** Pauses cleanly via `langgraph.types.interrupt()` before gated actions and resumes across server restarts without repeating completed nodes.

### 5. Permission-Enforced Harness & Controlled Task Execution (`Tasks`, `Settings`)
- **Startup-Frozen Tool Registry (`18` Tools):** Combines `14` read-only tools across workspace, documents, GitHub, Gmail, and Calendar with `4` idempotent local-only write tools (`create_local_task`, `update_local_task_status`, `save_local_note`, `prepare_unsent_draft`).
- **Strict Policy & Untrusted Input Isolation:** Classifies every operation into `read_only`, `local_reversible`, `external_write`, or `destructive`. External mutations (`HARNESS_EXTERNAL_WRITES_ENABLED=false`) and v1 destructive actions (`HARNESS_DESTRUCTIVE_WRITES_ENABLED=false`) remain disabled by default. Flagging `untrusted_input_present=True` enforces manual review even if `HARNESS_LOCAL_WRITES_AUTO_ALLOWED=true`.
- **Cryptographic Payload-Hash Approvals:** Approval cards display the exact target, account, expected side effect, requested permission, expiration, and canonical SHA-256 **`payload_hash`**. Editing any step argument (`PATCH`) invalidates prior approvals automatically and logs an audit event.
- **Crash Recovery & Plan Cancellation:** Interrupted `running` steps or timed-out external writes transition to `outcome_unknown` and block blind retries until reconciled (`/reconcile`); cancelling a plan stops pending steps and surfaces explicit non-rollback warnings for already completed local work.

### 6. Read-Only External Integrations (`Inbox`, `Calendar`, `Projects`, `Settings`)
- **GitHub (Fine-Grained PAT):** Token stored strictly in **Windows Credential Manager** via `keyring` (never persisted in PostgreSQL, `.env`, or frontend state). Supports explicit repository allow-listing (`403 github_repo_not_allowlisted` if unselected), many-to-one ATLAS Project linking, incremental sync with `content_hash` deduplication, and 4 read-only `ProjectAgent` tools.
- **Gmail & Google Calendar (OAuth 2.0 PKCE):** Loopback installed-app OAuth (`S256` PKCE) strictly enforcing read-only scopes (`gmail.readonly`, `calendar.readonly`, `userinfo.email`) and rejecting mutation scopes (`403 google_scope_forbidden`). Syncs **Primary Inbox** emails (unread prioritized, deletion/category pruning supported), extracts evidence-linked **`ProposedTask`** candidates requiring explicit human confirmation into `Tasks`, and normalizes Calendar timezones, all-day events, `RRULE` recurrences, and overlap conflicts.

### 7. Proactive Local Scheduling & Global Search (`Overview`, `Ctrl+K`)
- **Durable Local Scheduler:** `APScheduler 3.11.3` dispatches across PostgreSQL (`scheduled_jobs`, `job_runs`, `scheduler_leases`) with an atomic worker lease, unique occurrence deduplication, startup misfire coalescing, bounded retries (max 3 attempts), and `1`-hour rate-limit cooldowns.
- **Evidence-Backed Briefings & Deadline Scans:** Generates daily briefings, `7`-day weekly reviews, and timezone-aware (`Asia/Kolkata` default) deadline/conflict scans surfaced in `Overview` and `Activity`—while communicating honestly that scheduling runs only while ATLAS is running locally.
- **Unified Global Search (`/api/v1/search`):** `Ctrl+K` command bar queries structured entities and document chunks separately, merging ranked results with `source_type` filters, provenance links, timestamps, and disconnected-integration warnings.

### 8. Security, Privacy & Reliability Controls
- **Threat Model & Hardening:** Documented in [docs/security/threat-model.md](./docs/security/threat-model.md). Enforces loopback-only server binding in non-test modes, `LocalSecurityMiddleware` origin/`Referer`/`Sec-Fetch-Site` CSRF blocking on state-changing routes (`403`), and defensive headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`).
- **Log Redaction:** `RedactingLogFilter` scrubs GitHub PATs, Google OAuth tokens, Bearer headers, and PostgreSQL credentials while bounding log lengths.
- **Diagnostics & Recovery:** `GET /api/v1/system/diagnostics` and **Settings -> v1 Runtime & Policy Diagnostics** report component health with remediation steps, backed by PowerShell PostgreSQL backup/restore scripts (`scripts/backup.ps1`, `scripts/restore.ps1`).

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, TypeScript (~5.7), Vite 6, Vitest 5 + Testing Library, `@phosphor-icons/react` |
| **Backend API** | Python 3.12, FastAPI, Pydantic Settings, Uvicorn, HTTPX |
| **Orchestration & Scheduling** | LangGraph (`langgraph-checkpoint-postgres`), APScheduler 3.11.3, custom ATLAS Agent Harness |
| **Database & Storage** | PostgreSQL 18, SQLAlchemy 2.x (`psycopg` 3 + `psycopg-pool`), Alembic (`0001`–`0010`), `keyring` |
| **Local AI & Documents** | Ollama (`qwen3:4b-instruct`, `nomic-embed-text`), PyMuPDF, `python-docx` |

---

## UI Views (`frontend/src/app/routes.ts`)

| Group | View | Route | Purpose |
|---|---|---|---|
| **MAIN** | **Overview** | `/` | Bento dashboard with live counts, briefing highlights, scheduled job results, and service status |
| **MAIN** | **Ask ATLAS** | `/ask` | Streaming local AI chat, conversation history management, and optional RAG citations |
| **MAIN** | **Projects** | `/projects` | Project workspace linking tasks, active/superseded/conflicting decisions, GitHub activity, and evidence |
| **MAIN** | **Tasks** | `/tasks` | Task commitments, evidence inspector, and controlled `ActionPlan` / Approval Cards panel |
| **WORKSPACE** | **Inbox** | `/inbox` | Read-only Gmail Primary Inbox triage, project linking, and `ProposedTask` confirmation |
| **WORKSPACE** | **Calendar** | `/calendar` | Chronological schedule with timezone preservation, `RRULE` tags, all-day badges, and overlap conflicts |
| **WORKSPACE** | **Research** | `/research` | Local PDF/DOCX/MD/TXT library, hybrid search, cited synthesis, and chunk preview |
| **SYSTEM** | **Activity** | `/activity` | LangGraph workflow runner, SSE event timeline, approval resume controls, and scheduler history |
| **SYSTEM** | **Settings** | `/settings` | System readiness, harness tool/approval audit logs, GitHub/Google integrations, schedules, and v1 diagnostics |

---

## Repository Structure

```text
Atlas/
├── backend/
│   ├── alembic/versions/          # 10 migrations (0001_conversations -> 0010_create_scheduling)
│   ├── app/
│   │   ├── agents/                # 4 role-scoped agents (project, research, planning, communication)
│   │   ├── api/v1/                # 14 versioned REST/SSE routers (system, search, chat, action_plans, ...)
│   │   ├── core/                  # Config, error envelopes, LocalSecurityMiddleware, RedactingLogFilter
│   │   ├── database/models/       # SQLAlchemy 2.x models across all domains
│   │   ├── documents/             # File parsers, chunker, Ollama embeddings, hybrid retrieval
│   │   ├── harness/               # Frozen ToolRegistry, policy engine, SHA-256 approvals, audit, 18 tools
│   │   ├── integrations/          # Windows Credential Store, read-only GitHub, Google PKCE, Gmail, Calendar
│   │   ├── scheduler/             # APScheduler engine and allow-listed local job handlers
│   │   ├── services/              # ActionPlanner, ActionExecution, GlobalSearch, Briefing, Deadlines, Context
│   │   └── workflows/             # LangGraph StateGraph, supervisor, and AsyncBridgePostgresSaver
│   └── tests/                     # Automated unit, API, evaluation, security, scheduling, and E2E suites
├── frontend/
│   └── src/
│       ├── app/                   # Shell, Ctrl+K global search bar, history router
│       ├── features/              # Views for Overview, Ask ATLAS, Projects, Tasks, Approvals, Inbox, Calendar, Research, Activity, Scheduling, Settings
│       └── services/              # Typed HTTP + SSE client (api.ts)
├── docs/                          # Architecture, ADRs (ADR-001..018), Roadmap, Operations, Threat Model
└── scripts/                       # dev.ps1, start.ps1, check.ps1, backup.ps1, restore.ps1
```

---

## Prerequisites & Fresh Setup (Windows)

### Prerequisites
- **Python 3.12** (`py -3.12`)
- **Node.js & npm** (compatible with Vite 6)
- **PostgreSQL 18** (`127.0.0.1:5432`)
- **Ollama** (`127.0.0.1:11434`)

### Installation
1. **Copy environment templates** (defaults bind strictly to loopback):
   ```powershell
   Copy-Item .env.example .env
   Copy-Item frontend\.env.example frontend\.env
   ```
2. **Create Python 3.12 backend environment:**
   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   ```
3. **Install frontend dependencies:**
   ```powershell
   cd ..\frontend
   npm install
   ```
4. **Configure PostgreSQL 18 & apply all 10 migrations** (see [docs/operations.md](./docs/operations.md) for SQL setup):
   ```powershell
   cd ..\backend
   .\.venv\Scripts\alembic.exe upgrade head
   ```
5. **Pull required local Ollama models:**
   ```powershell
   ollama pull qwen3:4b-instruct
   ollama pull nomic-embed-text
   ```

---

## Running & Operations (PowerShell)

| Command | Purpose |
|---|---|
| `.\scripts\dev.ps1` | Starts FastAPI (`127.0.0.1:8000 --reload`) and Vite dev server (`127.0.0.1:5173`) |
| `.\scripts\start.ps1 -Rebuild` | Builds production frontend bundle and launches non-reload backend + Vite preview on `127.0.0.1` |
| `.\scripts\check.ps1` | Runs full verification: `pytest`, `ruff check .`, `vitest`, `tsc --noEmit`, and `vite build` |
| `.\scripts\backup.ps1` | Creates a custom-format PostgreSQL dump inside gitignored `data/backups/` |
| `.\scripts\restore.ps1 -BackupFile "<path>"` | Restores a backup dump strictly into a loopback PostgreSQL database and reports table count |

---

## Verified Quality Gates
Observed from the latest `.\scripts\check.ps1` run:
- **Backend Tests (`pytest`):** `79 passed` (covering API contracts, LangGraph interrupts/recovery, multi-agent isolation & evaluations, GitHub/Google read-only adapters, Phase 12 action approvals/cancellations, Phase 13 scheduler leases/misfires/rate-limits, Phase 14 security/CSRF/path-traversal/log-redaction, and Phase 15 cross-source E2E smoke tests).
- **Backend Lint (`ruff check .`):** `All checks passed!`
- **Frontend Tests (`vitest run`):** `22 passed` across `3` test suites (`api.test.ts`, `SchedulingPanel.test.tsx`, `App.test.tsx`).
- **Frontend Typecheck & Production Build:** `tsc --noEmit` and `vite build` clean (`0` errors).

### GitHub Pre-Merge CI & Open-Source Security ([ci.yml](./.github/workflows/ci.yml), [security.yml](./.github/workflows/security.yml))
Every pull request and push triggers least-privilege (`contents: read`) automated checks:
1. **`Backend Lint & Test Suite`**: runs `ruff check .` and `pytest -v` (`79` unit, security, evaluation, and E2E tests).
2. **`PostgreSQL 18 Migration & Smoke Test`**: provisions `postgres:18` and verifies `alembic upgrade head -> downgrade base -> upgrade head` plus live FastAPI + `ActionPlan` + Global Search endpoints.
3. **`Frontend Typecheck, Test & Build`**: runs `npm ci`, `npm test`, `npx tsc --noEmit`, and `npm run build`.
4. **`Secret & Hygiene Check`**: verifies `.env`, `data/`, database `.dump`/key files, and raw credential prefixes are never tracked or committed.
5. **`CodeQL SAST` & `Dependency Vulnerability Audit`** (`security.yml` + [dependabot.yml](./.github/dependabot.yml)): runs CodeQL static security analysis (`python` + `javascript-typescript`), `pip-audit`, and `npm audit --omit=dev --audit-level=high` on PRs and weekly schedules.

---

## Known Limitations (v1.0.0)
- **Single-User Local Execution:** Scheduled checks and briefings execute only while the local machine and ATLAS processes are awake (`127.0.0.1` loopback; no 24/7 background cloud service or remote push).
- **Read-Only External Integrations:** GitHub, Gmail, and Google Calendar connectors are strictly read-only in v1 (`HARNESS_EXTERNAL_WRITES_ENABLED=false`, `HARNESS_DESTRUCTIVE_WRITES_ENABLED=false`); outbound email/PR drafts remain unsent local review artifacts.
- **Exact-Scan Vector Fallback:** Windows PostgreSQL 18 uses `local_exact_scan` cosine + lexical retrieval in `chunk_embeddings` because `pgvector` is not required/installed on Windows by default.
- **Deferred Post-v1 Scope:** Local MCP servers, OS desktop toast notifications, and local voice interfaces are deferred beyond `v1.0.0`.

---

## Further Documentation

- [CONTRIBUTING.md](./CONTRIBUTING.md) — Local setup, issue/PR template usage, and contribution workflow
- [AI_POLICY.md](./AI_POLICY.md) — Rules for AI assisted contributions
- [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) — Community behavior
- [Issue Templates](./.github/ISSUE_TEMPLATE/) — Structured forms (`bug_report.yml`, `feature_request.yml`, `documentation.yml`) and Markdown contributor template ([issue_template.md](./.github/ISSUE_TEMPLATE/issue_template.md))
- [Pull Request Template](./.github/PULL_REQUEST_TEMPLATE.md) — Required checklist for submitting PRs
- [docs/pull-request-guide.md](./docs/pull-request-guide.md) — Pull request expectations
- [docs/contributor-issues.md](./docs/contributor-issues.md) — Suggested issues by experience level
- [docs/maintainer-guide.md](./docs/maintainer-guide.md) — Triage, review, and releases
- [SUPPORT.md](./SUPPORT.md) — Where to get help
- [AGENTS.md](./AGENTS.md) — Permanent repository engineering and safety rules
- [docs/architecture.md](./docs/architecture.md) — Detailed subsystem, endpoint, and service layout
- [docs/decisions.md](./docs/decisions.md) — Architectural Decision Records (`ADR-001` through `ADR-018`)
- [docs/operations.md](./docs/operations.md) — Database setup, backup/restore, credential rotation, and degraded-mode recovery
- [docs/roadmap.md](./docs/roadmap.md) — 15-phase implementation status
- [docs/security/threat-model.md](./docs/security/threat-model.md) — Trust boundaries, attack vectors, and residual risks

## License and fonts

ATLAS is distributed under the [Apache License 2.0](LICENSE). Third party components retain their own licenses.

The interface uses [Inter](https://github.com/rsms/inter), distributed under the [SIL Open Font License](frontend/public/licenses/Inter-OFL.txt). It is bundled locally and requires no paid font subscription.
