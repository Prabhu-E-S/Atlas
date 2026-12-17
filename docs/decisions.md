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

