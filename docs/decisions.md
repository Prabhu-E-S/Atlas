# ATLAS Architectural Decisions

## ADR-001: Zero-Cost Local-First Baseline (Phase 01)
- **Decision:** Run ATLAS exclusively on the local Windows machine using `127.0.0.1` loopback bindings with ₹0 required spend. No Docker, cloud databases, or paid LLM APIs.
- **Rationale:** Ensures privacy, predictable zero-cost operation, and keeps complexity focused on the core application.

## ADR-002: Python 3.12 Backend Environment (Phase 01)
- **Decision:** Pin the backend virtual environment (`backend/.venv`) to Python 3.12 (`py -3.12`, observed `3.12.10`) rather than the system default Python 3.14.
- **Rationale:** Matches handbook baseline and avoids pre-release wheel compatibility issues with AI/database libraries introduced in later phases.

## ADR-003: TypeScript React + Vite Frontend (Phase 01)
- **Decision:** Scaffold the frontend using Vite + React + TypeScript (`react-ts`) without extra UI frameworks or dashboard boilerplate.
- **Rationale:** Supports typed API contracts planned in Phase 02 (`frontend/src/services/api.ts`) while keeping Phase 01 minimal and free of placeholder charts/metrics.

## ADR-004: Equa-Inspired Bento Dashboard Palette & Truthful UI (Phase 02)
- **Decision:** Implement the ATLAS Phase 02 dashboard shell using the Equa dark-mode palette (`#131416`, `#1D1E22`, `#27292E`, `#FFFFFF`, `#10B981`, `#6EE7B7`, `#F57C31`) and bento geometry, paired with `@phosphor-icons/react` direct icon imports and zero fabricated data.
- **Rationale:** Delivers a crisp, accessible desktop control-panel layout while strictly obeying `AGENTS.md` Rule 9 (no invented repository, email, memory, or agent counts before real integrations exist).

## ADR-005: Versioned `/api/v1` Error Envelope & Single Typed Frontend Client (Phase 02)
- **Decision:** Standardize backend HTTP/validation/domain/unexpected errors via `app/core/errors.py` (`{ code, message, request_id, field_errors }`, catching `StarletteHTTPException` as well as `RequestValidationError` and `AtlasAPIError`) and route all browser requests through `frontend/src/services/api.ts` with timeout and `AbortController` support.
- **Rationale:** Prevents stack-trace leakage, preserves correlation IDs across layers, and provides uniform loading/offline/retry handling in React.

## ADR-006: Local `qwen3:4b-instruct` via Loopback Ollama & Single-Slot Concurrency (Phase 03)
- **Decision:** Connect `ModelService` exclusively to local Ollama (`http://127.0.0.1:11434`, rejecting non-loopback endpoints) using `qwen3:4b-instruct` (`Q4_K_M`, 4.0B params, 2.5 GB disk, ~3.2 GB RAM), with `model_max_concurrent_requests=1`, `ollama_timeout_seconds=120`, and `tool_execution_enabled=False`.
- **Empirical Benchmark (2026-12-17 on this Windows laptop, 15.7 GB RAM, CPU runner):**
  - Cold model load: `27.36s` (warm loads: `0.01–0.02s`).
  - Throughput: `5.4–6.7 tokens/s` (`100% CPU` allocation via `llamacpp`, `4096` context).
  - Everyday Q&A & Long Input (~120 log lines): coherent answers (`34.55s` cold, `49.79s` long prompt eval).
  - Structured JSON schema output (`format`): passed (`{"count": 3, "status": "completed"}`).
  - Tool-call-like prompt (`tools`): emitted valid `tool_calls` JSON (`get_project_status`), though model output remains untrusted and no tools execute until Phase 07/08 harness validation.
- **Rationale:** Running on CPU with ~3.2 GB footprint makes single-concurrency enforcement and generous 120s timeout essential to protect system responsiveness and avoid overlapping generation failures. Unknown/unbenchmarked models default to `verified=False` with structured/tool support disabled until tested.

## ADR-007: SQLAlchemy 2.x, Alembic Migrations & Incomplete-Turn Safety (Phase 04)
- **Decision:** Use dialect-neutral SQLAlchemy 2.x types (`Uuid(as_uuid=True)`, `DateTime(timezone=True)`, `JSON`) with explicit `CheckConstraint`s on `messages.role` and `messages.status`, managed through Alembic (`backend/alembic/`) and `DatabaseManager` / `ConversationRepository` / `ConversationService`.
- **Rationale:** Ensures `conversations` and `messages` map natively to PostgreSQL `UUID`/`TIMESTAMPTZ` in production while enabling deterministic Alembic upgrade/downgrade and restart tests in automated CI without requiring hardcoded local superuser credentials. Interrupted or disconnected SSE streams save partial text as `status="incomplete"` (or `"error"`) rather than falsely marking them `"completed"`.

## ADR-008: Typed Knowledge Graph & Bounded Provenance Package (Phase 05)
- **Decision:** Represent structured domain records across dedicated tables (`projects`, `people`, `tasks`, `decisions`, `calendar_events`, `source_records`, `relationships`, `evidence_links` via Alembic revision `0002_knowledge_evidence`) managed through `KnowledgeRepository` and `ContextService`, exposing only Pydantic DTOs (`ContextPackage` containing typed `EntityReference`, `RelationshipReference`, `EvidenceReference`, and `ContextWarning` entries) rather than raw ORM objects.
- **Rationale:** Separating core entities from an untyped JSON blob enables relational integrity, controlled `ALLOWED_RELATIONSHIP_SHAPES` validation (rejecting self-loops and unsupported predicates), explicit contradiction/staleness warnings, non-destructive decision superseding (`superseded` history preservation), and rejection of secret-bearing metadata keys before facts enter model prompts or UI inspectors.

## ADR-009: Local Document Pipeline, Ollama `nomic-embed-text`, and Explicit `local_exact_scan` Fallback (Phase 06)
- **Decision:** Parse user-selected PDF (`PyMuPDF`), DOCX (`python-docx`), Markdown, and UTF-8 TXT files safely inside configured storage/import boundaries (`DATA_DIR/documents` and allowlisted `DOCUMENT_IMPORT_ROOTS`), store extracted files on local disk (never PostgreSQL `bytea` or `frontend/`), index chunk coordinates (`documents`, `document_versions`, `document_chunks`, `chunk_embeddings` in Alembic revision `0003_documents_rag`), generate `768`-dimension dense vectors locally via Ollama `/api/embed` using `nomic-embed-text`, and execute exact cosine + lexical scoring (`local_exact_scan`) in PostgreSQL without requiring `pgvector`.
- **Rationale:** Inspection of local PostgreSQL `18.4` (`x86_64-windows`) confirmed `pg_trgm` is available while the `vector` (`pgvector`) extension is not installed, and Ollama `0.40.23` rejects `/api/embed` (`HTTP 501`) on completion-only `qwen3:4b-instruct`. Separating chat (`qwen3:4b-instruct`) from embedding (`nomic-embed-text`) while explicitly tracking `embedding_model`, `embedding_dimension`, `vector_backend="local_exact_scan"`, and `"lexical_only"` fallback mode when embeddings are absent keeps RAG 100% local, zero-cost, transparent, and testable.

## ADR-010: Frozen Tool Registry, Server-Side Policy, and Payload-Hash Approvals (Phase 07)
- **Decision:** Enforce all tool invocation through an ATLAS-owned `ToolExecutionService` backed by a startup-frozen `ToolRegistry`, strict `extra="forbid"` Pydantic input validation, independent server-side `evaluate_tool_policy`, `ExecutionBudget` call/runtime/output caps, `AuditRecorder` secret/content redaction (`approvals`, `tool_executions`, `audit_events` in Alembic revision `0004_agent_harness`), and single-use approvals bound to canonical SHA-256 `payload_hash` (`tool_name` + sorted JSON arguments).
- **Rationale:** Model outputs and retrieved documents remain untrusted data; freezing the registry prevents dynamic runtime tool injection, payload-hash binding prevents post-approval argument tampering, external mutations stay disabled (`HARNESS_EXTERNAL_WRITES_ENABLED=false`) by default, and retries are restricted strictly to idempotent `read_only` tools so failed or timed-out writes never repeat blindly.

## ADR-011: Windows-Safe PostgreSQL LangGraph Checkpointer and Split Approval Interrupt Nodes (Phase 08)
- **Decision:** Implement LangGraph persistence via `AsyncBridgePostgresSaver` (subclassing synchronous `PostgresSaver` and dispatching async checkpoint calls through `asyncio.to_thread(...)` over a `psycopg_pool.ConnectionPool` configured with `autocommit=True`, `prepare_threshold=0`, and `row_factory=dict_row`), keeping `InMemorySaver` strictly for SQLite/unit tests; bind graph state to a bounded `AgentWorkflowState` `TypedDict` (IDs, summaries, tool metadata, bounded messages/events, never ORM models or full document bodies); and separate `prepare_approval` (which records a pending harness approval row) from `wait_for_approval` (pure `langgraph.types.interrupt()` + resume payload parsing).
- **Rationale:** Synchronous `PostgresSaver` raises `NotImplementedError` on `ainvoke`/`astream`, whereas native `AsyncPostgresPool` struggles under Windows `ProactorEventLoop`. Wrapping `PostgresSaver` with `asyncio.to_thread(...)` persists checkpoints cleanly to local PostgreSQL 18 on Windows without changing Alembic transactions. Splitting `prepare_approval` from `wait_for_approval` accounts for LangGraph resuming an interrupted node from its top — preventing duplicate approval rows or repeated completed tool calls while keeping every tool invocation gated by Phase 07's `ToolExecutionService` and policy engine.

## ADR-012: Sequential Specialist Supervisor, Role-Scoped Allow-Lists, and Unresolved Conflict Preservation (Phase 09)
- **Decision:** Define four role-scoped `AgentSpec` agents (`project_agent`, `research_agent`, `planning_agent`, `communication_agent`) sharing the single local `ModelService` and startup-frozen `ToolRegistry`, each restricted to narrow `ContextPackage` entity/source filters and mutually isolated read-only harness tools (`read_project_status`, `search_research_documents`, `query_planning_schedule`, `read_communication_records`); execute delegated specialists **sequentially** inside `supervisor_step` -> `aggregate_results` with hard limits (`workflow_max_delegated_agents=3`, `workflow_max_delegation_depth=1`, `workflow_max_context_chars=12000`, `workflow_timeout_seconds=240.0`); and surface opposing cross-source claims as explicit `AgentDisagreement(resolution_status="unresolved")` records persisted in `agent_runs` (`0006_specialized_agents`).
- **Rationale:** Local hardware (6 GB VRAM / single Ollama request concurrency) cannot safely serve parallel LLM calls per agent without thrashing or timing out (`90s` proved too short under sequential multi-agent generation + synthesis, validated against live local Ollama). Strict per-agent `allowed_tool_names` + `load_narrow_agent_context` prevent prompt injection from one untrusted source (e.g., emails) from reaching unrelated tools/context, while deterministic disagreement detection guarantees conflicting sources are reported side-by-side with exact `evidence_refs` rather than averaged into false certainty.

## ADR-013: Read-Only Fine-Grained GitHub PAT in OS Credential Store with Repository Allow-List and Incremental Hash Deduplication (Phase 10)
- **Decision:** Store GitHub fine-grained personal access tokens in Windows Credential Manager via `keyring` (`CredentialStore`, with gitignored restricted file fallback inside `data_dir/.secrets/` and hermetic `InMemoryCredentialBackend` in unit tests), store only symbolic `credential_ref` and connection metadata in PostgreSQL (`integration_connections`, `github_repositories`, `integration_sync_runs`, `external_object_map` in `0007_github_integration`), default newly discovered repositories to `is_selected=False`, enforce allow-list selection in both sync endpoints and harness tools (`403 github_repo_not_allowlisted`), and deduplicate/skip unchanged GitHub objects via `provider + object_type + external_id` unique mappings + SHA-256 `content_hash` + `updated_at` cursors.
- **Rationale:** Never placing PATs in `.env`, database JSON blobs, model prompts, or browser storage eliminates credential exfiltration paths. Requiring explicit per-repository selection avoids pulling arbitrary private repositories, supporting multiple repositories per ATLAS `Project` captures real multi-repo teams cleanly, and content-hash deduplication keeps incremental re-syncs idempotent without growing duplicate `source_records`.

## ADR-014: Read-Only Google OAuth PKCE in OS Credential Store and Evidence-Linked `ProposedTask` Staging (Phase 11)
- **Decision:** Implement Google connectivity strictly via an installed-app / loopback (`http://127.0.0.1` or `http://localhost`) OAuth 2.0 S256 PKCE flow enforcing only `gmail.readonly`, `calendar.readonly`, and `userinfo.email` (failing fast with `403 google_scope_forbidden` on any write/send/modify/full scope and exposing zero Google write/send endpoints); store both OAuth client credentials and access/refresh tokens exclusively in `CredentialStore` (Windows Credential Manager); stage action items extracted from emails inside `proposed_tasks` (`0008_google_integration`) bound to `source_record_id` and verbatim `evidence_excerpt`, requiring explicit user confirmation to promote into canonical `Task(status='todo')` + `EvidenceLink` + `AuditEvent`; handle incremental cursors (`historyId` `404` fallback and Google Calendar `syncToken` `410` fallback without forbidden `timeMin`/`timeMax` combinations); and register 4 read-only harness tools (`search_email_metadata`, `get_email_message_detail`, `list_calendar_events`, `find_schedule_windows`) isolated strictly to `CommunicationAgent` and `PlanningAgent`.
- **Rationale:** Separating staged `ProposedTask` rows from canonical `tasks` ensures untrusted email content can never autonomously pollute the user's commitment store or trigger side effects. Validating loopback redirect URIs and read-only scopes both at request start and token exchange prevents accidental privilege escalation, while documenting Google Cloud Testing-mode 7-day refresh token expiration and test-user setup keeps local zero-cost onboarding honest.

## ADR-015: Controlled Multi-Step `ActionPlan` Execution, Edit-Invalidated Payload-Hash Approvals, and `outcome_unknown` Reconciliation (Phase 12)
- **Decision:** Introduce durable `ActionPlanRow`, `ActionStepRow`, and `LocalActionArtifactRow` models (`0009_action_plans`), schema-validated planning (`ActionPlannerService`), and sequential harness-mediated execution (`ActionExecutionService`) registering 4 local-only reversible tools (`create_local_task`, `update_local_task_status`, `save_local_note`, `prepare_unsent_draft`, bringing the startup-frozen `ToolRegistry` to 18 tools) while keeping external mutations (`HARNESS_EXTERNAL_WRITES_ENABLED=false`) and v1 destructive actions (`HARNESS_DESTRUCTIVE_WRITES_ENABLED=false`) disabled by default; require explicit approval whenever `untrusted_input_present=True` even when local auto-writes are configured; bind every approval to canonical `payload_hash` and invalidate prior approvals automatically whenever step arguments change via `PATCH /api/v1/action-plans/{plan_id}/steps/{step_id}`; transition timed-out or crash-interrupted write steps to `outcome_unknown` blocking blind retries until resolved via `/reconcile`; and surface per-step target/account/effect/expiration/hash Approval Cards in UI.
- **Rationale:** Separating planning (`ActionPlannerService`) from execution (`ToolExecutionService`) guarantees no LLM output can invent tools, alter permissions from untrusted text, or reuse stale approvals after payload edits, while `outcome_unknown` reconciliation and non-rollback cancellation notices prevent double-writes and hidden partial side effects.


## ADR-016: Database-owned schedules and allow-listed local dispatch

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

## ADR-017: Local Origin/CSRF Guard, Secret-Redacting Logging, and Loopback Restore Verification (Phase 14)
- **Decision:** Enforce loopback-only bind hosts in non-test environments (`is_loopback_host`), add `LocalSecurityMiddleware` (`backend/app/core/security.py`) validating `Origin`/`Referer` and blocking `Sec-Fetch-Site: cross-site` on state-changing HTTP methods (`POST`/`PUT`/`PATCH`/`DELETE`) while attaching `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on `/api/v1/*`; attach `RedactingLogFilter` (`backend/app/core/logging.py`) across root/ATLAS/Uvicorn loggers to scrub GitHub PATs, Google OAuth tokens, Bearer headers, and PostgreSQL credentials; reject symlinks explicitly before `.resolve()` in `_resolve_allowed_local_file`; and provide `scripts/restore.ps1` enforcing loopback targets alongside `docs/security/threat-model.md` and `docs/operations.md` recovery procedures.
- **Rationale:** A single-user local web app still faces CSRF from untrusted browser tabs, symlink escapes inside local import roots, and accidental secret/PII leakage into terminal/application logs. Enforcing these checks server-side in middleware, logging filters, and path validation keeps ATLAS safe without external dependencies or paid tooling.

## ADR-018: ATLAS v1.0.0 Release Scope, Global Search Merging, and Known Limitations (Phase 15)
- **Decision:** Ship ATLAS `v1.0.0` (`phase-15`) with a unified `/api/v1/search` endpoint querying structured PostgreSQL entities (`Project`, `Task`, `Decision`, `CalendarEvent`, synced `SourceRecord`s) and local document retrieval (`RetrievalService`) separately before merging provenance-labeled hits with explicit disconnected/stale source warnings; expose non-secret `/api/v1/system/diagnostics` with remediation hints; provide `scripts/start.ps1` for production-like loopback execution; and defer optional MCP servers, desktop toast providers, and external write mutations beyond `v1.0.0`.
- **Rationale:** Merging structured and RAG results transparently preserves source provenance and prevents silent omissions when optional integrations are disconnected, while deferring external mutations and speculative MCP servers keeps the v1 security surface bounded and auditable.
