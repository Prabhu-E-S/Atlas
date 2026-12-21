# ATLAS Local PostgreSQL Restore Script
# Restores a custom-format backup created by scripts/backup.ps1 into a local loopback PostgreSQL database.
# Never target a remote/non-loopback host or commit dumps to Git.

param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$DatabaseUrl = $env:DATABASE_URL,
    [string]$PgBinDir = "C:\Program Files\PostgreSQL\18\bin"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $BackupFile)) {
    Write-Error "Backup file not found: $BackupFile"
}

if (-not $DatabaseUrl) {
    $envFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
    if (Test-Path $envFile) {
        $line = Get-Content $envFile | Where-Object { $_ -match "^DATABASE_URL=" } | Select-Object -First 1
        if ($line) {
            $DatabaseUrl = ($line -replace "^DATABASE_URL=", "").Trim().Trim('"').Trim("'")
        }
    }
}

if (-not $DatabaseUrl) {
    Write-Error "DATABASE_URL is not set. Configure .env or pass -DatabaseUrl."
}

$PgUri = $DatabaseUrl -replace "^postgresql\+[^:]+://", "postgresql://"

try {
    $parsed = [System.Uri]$PgUri
    if ($parsed.Host -notin @("127.0.0.1", "localhost", "::1")) {
        Write-Error "Refusing to restore into non-loopback host '$($parsed.Host)'."
    }
} catch {
    Write-Error "Invalid PostgreSQL URI format."
}

$PgRestore = Join-Path $PgBinDir "pg_restore.exe"
if (-not (Test-Path $PgRestore)) {
    $cmd = Get-Command pg_restore -ErrorAction SilentlyContinue
    if ($cmd) {
        $PgRestore = $cmd.Source
    } else {
        Write-Error "pg_restore.exe not found in $PgBinDir or PATH."
    }
}

Write-Host "Restoring local PostgreSQL backup from $BackupFile ..."
& $PgRestore --clean --if-exists --no-owner --no-acl --dbname="$PgUri" "$BackupFile"
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$Psql = Join-Path $PgBinDir "psql.exe"
if (Test-Path $Psql) {
    $tableCount = & $Psql "$PgUri" -t -A -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
    Write-Host "Restore complete. Public schema table count: $tableCount"
} else {
    Write-Host "Restore complete."
}
