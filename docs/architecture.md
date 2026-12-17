# ATLAS Architecture

> This document reflects what currently exists in the repository, alongside the planned boundary principles.

## Current State (Phase 07)
- **Frontend (`frontend/`):** Responsive dark-mode application shell using flat, solid surfaces (`#1D1E22` Charcoal Gray outer panels, `#0B0C0E` black frame gaps, `#131416` Obsidian Black cards, `#1B1C20` inset surfaces, `#27292E` Slate Surface, `#FFFFFF` high-contrast runtime card, `#10B981` & `#6EE7B7` Emerald/Mint accents, `#F57C31` Tangerine Orange, zero CSS gradients) on `http://127.0.0.1:5173`.
  - **Routing (`src/app/`):** History-based router and keyboard-accessible sidebar navigation across `Overview`, `Ask ATLAS`, `Projects`, `Tasks`, `Inbox`, `Calendar`, `Research`, `Activity`, and `Settings`, plus `Ctrl+K` view-jump command bar.
  - **Single Typed API Client (`src/services/api.ts`):** Calls `VITE_API_BASE_URL` with request timeouts, `AbortController` cancellation, SSE frame buffering (`streamChatMessage` + RAG citations), conversation pagination/deletion (`fetchConversations`, `fetchConversationDetail`, `deleteConversation`), Phase 05 project/task/decision/context helpers, Phase 06 document/search/ask helpers (`fetchDocumentCapabilities`, `fetchDocuments`, `uploadDocument`, `importLocalPath`, `fetchDocumentDetail`, `reindexDocument`, `deleteDocument`, `searchDocuments`, `askDocuments`), and normalized `ApiClientError` handling.
  - **Ask ATLAS Chat (`src/features/chat/AskAtlasView.tsx`):** Persistent conversation history sidebar (with hover delete button cascading database removal), optional `Use Documents` RAG grounding toggle with inline source pills, and live streaming chat workspace (`Send`, `Stop`, `New Chat`, `Load more`, and honest `Database not active` fallback when unconfigured).
  - **Research & Local Documents (`src/features/research/ResearchView.tsx`):** Upload or allowlisted local path ingestion for PDF, DOCX, Markdown, and TXT, document library with version replacement/re-index/delete controls, filtered hybrid search & cited Q&A separating generated model synthesis from verbatim excerpts, and a chunk preview inspector.
  - **Projects, Tasks & Evidence (`src/features/projects/`, `src/features/tasks/`):** Database-backed `ProjectsView` (linked tasks, active/superseded/conflicting decisions, inline creation) and `TasksView` (`all`/`open`/`conflicting`/`done` filters, task creation, status toggling) paired with a shared `EvidencePanel` displaying source records, observed timestamps, `source fact` vs `derived` tags, and context warnings.
  - **System Status & Truthful Views (`src/features/system/`, `src/features/placeholders/`):** Live `Overview` bento dashboard (showing live project, task, indexed document, and pending approval counts when capabilities are available and honest empty states otherwise) and `Settings` diagnostics backed by `/api/v1/system/status` + Agent Harness tools, approval queue (`Approve` / `Reject`), and recent redacted audit events; unimplemented Phase 08–15 views (`Inbox`, `Calendar`, `Activity`) display honest "Not Implemented Yet" states.
- **Backend (`backend/`):** FastAPI application on `http://127.0.0.1:8000` exposing:
  - Health checks & Lifespan: `GET /health/live` and `GET /health/ready` (reports live Ollama and PostgreSQL/schema readiness without crashing).
  - Versioned `/api/v1` router (`app/api/v1/router.py`):
    - `GET /api/v1/system/status` (`app/api/v1/system.py`) reporting non-sensitive version, local service reachability, and capability availability.
    - `GET /api/v1/chat/capabilities` and `POST /api/v1/chat` (`app/api/v1/chat.py`) supporting persistent user/assistant turns, SSE streaming, and incomplete/disconnect protection.
    - `GET /api/v1/conversations`, `POST /api/v1/conversations`, `GET /api/v1/conversations/{id}`, and `DELETE /api/v1/conversations/{id}` (`app/api/v1/conversations.py`) with bounded pagination and cascading message deletion.
    - `GET /api/v1/projects`, `POST /api/v1/projects`, and `GET /api/v1/projects/{project_id}/context` (`app/api/v1/projects.py`).
    - `GET /api/v1/tasks`, `POST /api/v1/tasks`, and `PATCH /api/v1/tasks/{task_id}` (`app/api/v1/tasks.py`).
    - `/api/v1/context` routes (`app/api/v1/context.py`) for decisions (including superseding), people, calendar events, typed relationships, conflict reporting, and source lookup.
    - `/api/v1/documents` routes (`app/api/v1/documents.py`) for capabilities, upload, allowlisted path import, paginated inspection, re-indexing, deletion, hybrid retrieval (`POST /search`), and cited Q&A (`POST /ask`), plus `use_documents` RAG support in `/api/v1/chat`.
    - `/api/v1/approvals` routes (`app/api/v1/approvals.py`) for pending approval queue, explicit approve/reject decisions, allow-listed tool inspection (`/tools`), redacted audits (`/audit`), and controlled test execution (`/test-execute`).
  - **Domain Services & Data Layer:**
    - `ModelService` (`app/services/model_service.py`) + loopback-only `OllamaClient` (`app/integrations/ollama/client.py`).
    - `DatabaseManager` (`app/database/engine.py`), SQLAlchemy 2.x conversation models (`app/database/models/conversations.py`), knowledge/provenance models (`app/database/models/knowledge.py`, `evidence.py`), document/chunk/embedding models (`app/database/models/documents.py`), runtime harness models (`app/database/models/runtime.py`), Alembic migrations (`backend/alembic/`, head `0004_agent_harness`), repositories (`conversations.py`, `knowledge.py`, `documents.py`), services (`conversation_service.py`, `context_service.py`, `document_service.py`), RAG modules (`app/documents/parsers/`, `chunking.py`, `embedding_service.py`, `retrieval_service.py`), and ATLAS agent harness (`app/harness/`).
  - Standardized error envelope (`app/core/errors.py`): `{ code, message, request_id, field_errors? }` with `X-Request-ID` correlation and zero stack-trace leakage.
- **CORS:** Restricted to `FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default) without wildcard credentials.

## Local Deployment Shape (Loopback Only)
- React/Vite UI: `http://127.0.0.1:5173`
- FastAPI Backend: `http://127.0.0.1:8000`
- Ollama API: `http://127.0.0.1:11434` (`qwen3:4b-instruct`, `nomic-embed-text`)
- PostgreSQL: `127.0.0.1:5432` (exact-scan vector fallback in `chunk_embeddings`)
- Local Data Directory: `D:\Projects\Atlas\data` (gitignored; backups in `data/backups/`, uploaded files in `data/documents/`, allowlisted imports in `data/imports/`)
