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

