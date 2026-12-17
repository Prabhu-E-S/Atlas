# ATLAS Operations & Environment Record

## Observed Windows Environment (Verified 2026-12-17)
- **OS:** Windows (Active workspace: `D:\Projects\Atlas`)
- **Disk Space:** `D:` 45.09 GB free (79.05 GB used); `C:` 23.28 GB free (208.25 GB used)
- **Git:** `2.52.0.windows.1`
- **Python (Backend venv):** `3.12.10` via `py -3.12` (system default `python` is `3.14.0`; backend explicitly uses `3.12.10`)
- **Node.js / npm:** `v24.15.0` / `11.12.1`
- **PostgreSQL:** `PostgreSQL Server 18` installed (`C:\Program Files\PostgreSQL\18`), service `postgresql-x64-18` running (`psql` not on default `PATH`; DB schema deferred to Phase 04)
- **Ollama:** `0.40.23` running at `http://127.0.0.1:11434` with `qwen3:4b-instruct` (`Q4_K_M`, 2.5 GB disk, ~3.2 GB RAM on CPU; ~5.4–6.7 tok/s, ~27s cold load)

## Operating Commands (PowerShell)
- **Start both backend & frontend:** `.\scripts\dev.ps1`
- **Run full verification suite (pytest, ruff, vitest, tsc, vite build):** `.\scripts\check.ps1`
- **Frontend unit tests only:**
  ```powershell
  cd frontend
  npm test
  ```
- **Backend tests only:**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -v
  ```
- **Backend lint only:**
  ```powershell
  cd backend
  .\.venv\Scripts\ruff.exe check .
  ```
- **Frontend build & typecheck:**
  ```powershell
  cd frontend
  npx tsc --noEmit
  npm run build
  ```

