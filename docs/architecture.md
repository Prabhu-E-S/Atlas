# ATLAS Architecture

> This document reflects what currently exists in the repository, alongside the planned boundary principles.

## Current State (Phase 02)
- **Frontend (`frontend/`):** Responsive dark-mode application shell using flat, solid surfaces (`#131416` Obsidian Black / `#17181B` / `#1D1E22` Charcoal Gray / `#27292E` Slate Surface, `#10B981` & `#6EE7B7` Emerald/Mint accents, `#F57C31` Tangerine Orange, `#FFFFFF` high-contrast runtime card, zero CSS gradients) on `http://127.0.0.1:5173`.
  - **Routing (`src/app/`):** History-based router and keyboard-accessible sidebar navigation across `Overview`, `Ask ATLAS`, `Projects`, `Tasks`, `Inbox`, `Calendar`, `Research`, `Activity`, and `Settings`, plus `Ctrl+K` view-jump command bar.
  - **Single Typed API Client (`src/services/api.ts`):** Calls `VITE_API_BASE_URL` with request timeouts, `AbortController` cancellation, and normalized `ApiClientError` handling.
  - **System Status & Truthful Views (`src/features/system/`, `src/features/placeholders/`):** Live `Overview` bento dashboard and `Settings & System Diagnostics` backed by `/api/v1/system/status` with loading, recoverable error, and retry states; unimplemented Phase 03–15 views display honest "Not Implemented Yet" states with zero fabricated metrics.
- **Backend (`backend/`):** FastAPI application on `http://127.0.0.1:8000` exposing:
  - Phase 01 health checks: `GET /health/live` and `GET /health/ready`.
  - Versioned `/api/v1` router (`app/api/v1/router.py`) with `GET /api/v1/system/status` (`app/api/v1/system.py`) reporting non-sensitive version, local service reachability, and capability availability.
  - Standardized error envelope (`app/core/errors.py`): `{ code, message, request_id, field_errors? }` with `X-Request-ID` correlation and zero stack-trace leakage.
- **CORS:** Restricted to `FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default) without wildcard credentials.

## Local Deployment Shape (Loopback Only)
- React/Vite UI: `http://127.0.0.1:5173`
- FastAPI Backend: `http://127.0.0.1:8000`
- PostgreSQL (Phase 04+): `127.0.0.1:5432`
- Ollama (Phase 03+): `http://127.0.0.1:11434`
- Local Data Directory: `D:\Projects\Atlas\data` (gitignored)
