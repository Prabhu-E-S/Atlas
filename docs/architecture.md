# ATLAS Architecture

> This document reflects what currently exists in the repository, alongside the planned boundary principles.

## Current State (Phase 04)
- **Frontend (`frontend/`):** Responsive dark-mode application shell using flat, solid surfaces (`#1D1E22` Charcoal Gray outer panels, `#0B0C0E` black frame gaps, `#131416` Obsidian Black cards, `#1B1C20` inset surfaces, `#27292E` Slate Surface, `#FFFFFF` high-contrast runtime card, `#10B981` & `#6EE7B7` Emerald/Mint accents, `#F57C31` Tangerine Orange, zero CSS gradients) on `http://127.0.0.1:5173`.
  - **Routing (`src/app/`):** History-based router and keyboard-accessible sidebar navigation across `Overview`, `Ask ATLAS`, `Projects`, `Tasks`, `Inbox`, `Calendar`, `Research`, `Activity`, and `Settings`, plus `Ctrl+K` view-jump command bar.
  - **Single Typed API Client (`src/services/api.ts`):** Calls `VITE_API_BASE_URL` with request timeouts, `AbortController` cancellation, SSE frame buffering (`streamChatMessage`), conversation pagination (`fetchConversations`, `fetchConversationDetail`), and normalized `ApiClientError` handling.
  - **Ask ATLAS Chat (`src/features/chat/AskAtlasView.tsx`):** Persistent conversation history sidebar + live streaming chat workspace (`Send`, `Stop`, `New Chat`, `Load more`, and honest `Database not active` fallback when unconfigured).
  - **System Status & Truthful Views (`src/features/system/`, `src/features/placeholders/`):** Live `Overview` bento dashboard and `Settings` diagnostics backed by `/api/v1/system/status`; unimplemented Phase 05–15 views display honest "Not Implemented Yet" states.
- **Backend (`backend/`):** FastAPI application on `http://127.0.0.1:8000` exposing:
  - Health checks & Lifespan: `GET /health/live` and `GET /health/ready` (reports live Ollama and PostgreSQL/schema readiness without crashing).
  - Versioned `/api/v1` router (`app/api/v1/router.py`):
    - `GET /api/v1/system/status` (`app/api/v1/system.py`) reporting non-sensitive version, local service reachability, and capability availability.
    - `GET /api/v1/chat/capabilities` and `POST /api/v1/chat` (`app/api/v1/chat.py`) supporting persistent user/assistant turns, SSE streaming, and incomplete/disconnect protection.
    - `GET /api/v1/conversations`, `POST /api/v1/conversations`, and `GET /api/v1/conversations/{id}` (`app/api/v1/conversations.py`) with bounded pagination.
  - **Domain Services & Data Layer:**
    - `ModelService` (`app/services/model_service.py`) + loopback-only `OllamaClient` (`app/integrations/ollama/client.py`).
    - `DatabaseManager` (`app/database/engine.py`), SQLAlchemy 2.x `Conversation` & `Message` models (`app/database/models/conversations.py`), Alembic migrations (`backend/alembic/`), `ConversationRepository` (`app/repositories/conversations.py`), and `ConversationService` (`app/services/conversation_service.py`).
  - Standardized error envelope (`app/core/errors.py`): `{ code, message, request_id, field_errors? }` with `X-Request-ID` correlation and zero stack-trace leakage.
- **CORS:** Restricted to `FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default) without wildcard credentials.

## Local Deployment Shape (Loopback Only)
- React/Vite UI: `http://127.0.0.1:5173`
- FastAPI Backend: `http://127.0.0.1:8000`
- Ollama API: `http://127.0.0.1:11434` (`qwen3:4b-instruct`)
- PostgreSQL: `127.0.0.1:5432`
- Local Data Directory: `D:\Projects\Atlas\data` (gitignored; backups in `data/backups/`)
