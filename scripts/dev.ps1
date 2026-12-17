# ATLAS Local Development Launcher
# Starts FastAPI backend (127.0.0.1:8000) and Vite React frontend (127.0.0.1:5173) in separate PowerShell windows.

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend virtual environment not found at $VenvPython. Run Phase 01 setup first."
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Error "Frontend dependencies not found. Run 'npm install' inside $FrontendDir first."
}

$BackendCmd = "Set-Location '$BackendDir'; & '$VenvPython' -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"
$FrontendCmd = "Set-Location '$FrontendDir'; npm run dev -- --host 127.0.0.1 --port 5173"

Write-Host "Starting ATLAS backend at http://127.0.0.1:8000 ..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", $BackendCmd

Write-Host "Starting ATLAS frontend at http://127.0.0.1:5173 ..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", $FrontendCmd

