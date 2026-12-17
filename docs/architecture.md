# ATLAS Architecture

> This document reflects what currently exists in the repository, alongside the planned boundary principles.

## Current State (Phase 01)
- **Frontend (`frontend/`):** Minimal Vite + React + TypeScript shell running on `http://127.0.0.1:5173`. Displays product identity (`ATLAS`), a minimal navigation shell, and a live backend availability indicator querying `GET /health/live`.
- **Backend (`backend/`):** Minimal FastAPI application running on `http://127.0.0.1:8000` with environment-driven settings (`app/core/config.py`) and health endpoints:
  - `GET /health/live` — returns process liveness without leaking secrets or configuration details.
  - `GET /health/ready` — safely reports deferred optional services (`database` in Phase 04, `ollama` in Phase 03) without crashing startup.
- **CORS:** Restricted to `FRONTEND_ORIGIN` (`http://127.0.0.1:5173` by default).

## Local Deployment Shape (Loopback Only)
- React/Vite UI: `http://127.0.0.1:5173`
- FastAPI Backend: `http://127.0.0.1:8000`
- PostgreSQL (Phase 04+): `127.0.0.1:5432`
- Ollama (Phase 03+): `http://127.0.0.1:11434`
- Local Data Directory: `D:\Projects\Atlas\data` (gitignored)

