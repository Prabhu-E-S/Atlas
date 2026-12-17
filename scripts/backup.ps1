# ATLAS Local PostgreSQL Backup Script
# Creates a custom-format PostgreSQL dump inside gitignored data/backups/.
# Never commit backup files or database dumps to Git.

param(
    [string]$DatabaseUrl = $env:DATABASE_URL,
    [string]$OutputDir = (Join-Path (Split-Path -Parent $PSScriptRoot) "data\backups"),
    [string]$PgBinDir = "C:\Program Files\PostgreSQL\18\bin"
)

$ErrorActionPreference = "Stop"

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

# Normalize SQLAlchemy driver prefix (postgresql+psycopg:// -> postgresql://) for pg_dump
$PgUri = $DatabaseUrl -replace "^postgresql\+[^:]+://", "postgresql://"

$PgDump = Join-Path $PgBinDir "pg_dump.exe"
if (-not (Test-Path $PgDump)) {
    $cmd = Get-Command pg_dump -ErrorAction SilentlyContinue
    if ($cmd) {
        $PgDump = $cmd.Source
    } else {
        Write-Error "pg_dump.exe not found in $PgBinDir or PATH."
    }
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupFile = Join-Path $OutputDir "atlas_backup_$Timestamp.dump"

Write-Host "Creating local PostgreSQL backup at $BackupFile ..."
& $PgDump --format=custom --no-owner --no-acl --file="$BackupFile" "$PgUri"
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Backup complete: $BackupFile"
Write-Host "To restore into a clean local database:"
Write-Host "  `"$PgBinDir\pg_restore.exe`" --clean --if-exists --no-owner --dbname=`"<LIBPQ_DATABASE_URL>`" `"$BackupFile`""
