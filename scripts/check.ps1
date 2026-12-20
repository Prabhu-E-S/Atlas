# ATLAS Verification Script
# Runs backend unit tests, linter, frontend TypeScript check, and frontend build.

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$VenvRuff = Join-Path $BackendDir ".venv\Scripts\ruff.exe"
# Keep Windows document-test paths below MAX_PATH, with a fresh isolated directory.
$TestRunsRoot = Join-Path $RepoRoot "data\test-runs"
New-Item -ItemType Directory -Force -Path $TestRunsRoot | Out-Null
$TestTempDir = Join-Path $TestRunsRoot ([guid]::NewGuid().ToString("N"))

if (-not (Test-Path $VenvPython)) {
    Write-Error "Backend virtual environment not found at $VenvPython."
}

Write-Host "=== [1/5] Backend tests (pytest) ==="
Push-Location $BackendDir
try {
    & $VenvPython -m pytest -v --basetemp=$TestTempDir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [2/5] Backend lint (ruff) ==="
    & $VenvRuff check .
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}

Write-Host "`n=== [3/5] Frontend tests (vitest) ==="
Push-Location $FrontendDir
try {
    npm test
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [4/5] Frontend typecheck (tsc) ==="
    npx tsc --noEmit
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [5/5] Frontend build (vite) ==="
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    Pop-Location
}

Write-Host "`nAll checks passed."

