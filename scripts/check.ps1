# ATLAS Verification Script
# Runs backend unit tests, linter, frontend TypeScript check, and frontend build.

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$VenvRuff = Join-Path $BackendDir ".venv\Scripts\ruff.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend virtual environment not found at $VenvPython."
}

Write-Host "=== [1/4] Backend tests (pytest) ==="
Push-Location $BackendDir
try {
    & $VenvPython -m pytest -v
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [2/4] Backend lint (ruff) ==="
    & $VenvRuff check .
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}

Write-Host "`n=== [3/4] Frontend typecheck (tsc) ==="
Push-Location $FrontendDir
try {
    npx tsc --noEmit
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [4/4] Frontend build (vite) ==="
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}

Write-Host "`nAll Phase 01 checks passed."

