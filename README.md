# ATLAS

**ATLAS** is a zero-cost, local-first personal intelligence workspace built for Windows.

## Current Status
- **Phase 01 (Development environment and repository foundation):** Completed on branch `dev-prabhu`.
- **Phase 02 (Application shell: frontend and backend):** Implemented — versioned `/api/v1/system/status` route, standardized error envelope, single typed frontend API client (`frontend/src/services/api.ts`), and responsive 9-route dark-mode dashboard shell with live status, loading/error/retry states, and honest unimplemented views.

## Prerequisites (Windows)
- Python 3.12 (`py -3.12`)
- Node.js & npm (compatible with Vite)
- Git
- PostgreSQL 18 (required starting Phase 04)
- Ollama (required starting Phase 03)

## Quick Setup (Fresh Windows Machine)
1. Copy the environment templates (optional in Phase 01, defaults bind to loopback):
   ```powershell
   Copy-Item .env.example .env
   Copy-Item frontend\.env.example frontend\.env
   ```
2. Set up the Python 3.12 backend virtual environment:
   ```powershell
   cd backend
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   ```
3. Install frontend dependencies:
   ```powershell
   cd ..\frontend
   npm install
   ```

## Running Locally
Start backend (`http://127.0.0.1:8000`) and frontend (`http://127.0.0.1:5173`) in separate PowerShell windows:
```powershell
.\scripts\dev.ps1
```
Or manually in two terminals:
- **Backend:**
  ```powershell
  cd backend
  .\.venv\Scripts\Activate.ps1
  python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
  ```
- **Frontend:**
  ```powershell
  cd frontend
  npm run dev -- --host 127.0.0.1 --port 5173
  ```

## Verification Checks
Run automated backend tests, linting, frontend typecheck, and production build:
```powershell
.\scripts\check.ps1
```

## Documentation
- [AGENTS.md](./AGENTS.md) — Repository engineering rules
- [docs/architecture.md](./docs/architecture.md) — Current system architecture
- [docs/roadmap.md](./docs/roadmap.md) — 15-phase implementation roadmap
- [docs/decisions.md](./docs/decisions.md) — Architectural decision records
- [docs/operations.md](./docs/operations.md) — Verified environment versions and operating commands

