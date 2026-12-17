# ATLAS Architecture

> This document reflects what currently exists in the repository, alongside the planned boundary principles.

## Current State (Phase 03)
- **Frontend (`frontend/`):** Responsive dark-mode application shell using flat, solid surfaces (`#1D1E22` Charcoal Gray outer panels, `#0B0C0E` black frame gaps, `#131416` Obsidian Black cards, `#1B1C20` inset surfaces, `#27292E` Slate Surface, `#FFFFFF` high-contrast runtime card, `#10B981` & `#6EE7B7` Emerald/Mint accents, `#F57C31` Tangerine Orange, zero CSS gradients) on `http://127.0.0.1:5173`.
  - **Routing (`src/app/`):** History-based router and keyboard-accessible sidebar navigation across `Overview`, `Ask ATLAS`, `Projects`, `Tasks`, `Inbox`, `Calendar`, `Research`, `Activity`, and `Settings`, plus `Ctrl+K` view-jump command bar.
  - **Single Typed API Client (`src/services/api.ts`):** Calls `VITE_API_BASE_URL` with request timeouts, `AbortController` cancellation, SSE frame buffering (`streamChatMessage`), and normalized `ApiClientError` handling. Never contacts Ollama directly.
  - **Ask ATLAS Chat (`src/features/chat/AskAtlasView.tsx`):** Session-only local model chat UI displaying live model readiness, streaming tokens incrementally, supporting Stop cancellation, and surfacing errors without fabricating history or executing tools.
  - **System Status & Truthful Views (`src/features/system/`, `src/features/placeholders/`):** Live `Overview` bento dashboard and `Settings` diagnostics backed by `/api/v1/system/status`; unimplemented Phase 04–15 views display honest "Not Implemented Yet" states.
- **Backend (`backend/`):** FastAPI application on `http://127.0.0.1:8000` exposing:
  - Health checks: `GET /health/live` and `GET /health/ready` (reports live Ollama reachability without crashing).
  - Versioned `/api/v1` router (`app/api/v1/router.py`):
    - `GET /api/v1/system/status` (`app/api/v1/system.py`) reporting non-sensitive version, local service reachability, and capability availability.
    - `GET /api/v1/chat/capabilities` and `POST /api/v1/chat` (`app/api/v1/chat.py`) supporting JSON completions and SSE streaming (`message_start`, `token`, `message_end`, `error`).
  - **Model Runtime Boundary (`app/services/model_service.py`, `app/integrations/ollama/client.py`):** Provider-neutral `ModelService` backed by a loopback-only `OllamaClient` (`http://127.0.0.1:11434`), single-slot concurrency protection (`429 model_busy`), input/output caps, and clean stream cancellation.
  - Standardized error envelope (`app/core/errors.py`): `{ code, message, request_id, field_errors? }` with `X-Request-ID` correlation and zero stack-trace leakage.
- **CORS:** Restricted to `FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default) without wildcard credentials.

## Local Deployment Shape (Loopback Only)
- React/Vite UI: `http://127.0.0.1:5173`
- FastAPI Backend: `http://127.0.0.1:8000`
- Ollama API (Phase 03+): `http://127.0.0.1:11434` (`qwen3:4b-instruct`)
- PostgreSQL (Phase 04+): `127.0.0.1:5432`
- Local Data Directory: `D:\Projects\Atlas\data` (gitignored)
