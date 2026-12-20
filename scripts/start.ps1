# ATLAS Production-Like Local Launcher (Phase 15)
# Runs FastAPI without hot-reload and serves the production Vite build on loopback 127.0.0.1.

param(
    [switch]$Rebuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$DistDir = Join-Path $FrontendDir "dist"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend virtual environment not found at $VenvPython. Follow README setup first."
}

if ($Rebuild -or -not (Test-Path $DistDir)) {
    Write-Host "Building ATLAS frontend production bundle ..."
    Push-Location $FrontendDir
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    finally {
        Pop-Location
    }
}

$BackendCmd = "Set-Location '$BackendDir'; & '$VenvPython' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
$FrontendCmd = "Set-Location '$FrontendDir'; npm run preview -- --host 127.0.0.1 --port 5173"

Write-Host "Starting ATLAS v1 backend (production-like loopback) at http://127.0.0.1:8000 ..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", $BackendCmd

Write-Host "Starting ATLAS v1 frontend preview at http://127.0.0.1:5173 ..."
Start-Process powershell -ArgumentList "-NoExit", "-Command", $FrontendCmd
