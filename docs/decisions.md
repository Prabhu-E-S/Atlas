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

