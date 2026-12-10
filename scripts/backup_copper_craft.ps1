<#
.SYNOPSIS
    Backup Copper Craft SQLite database and uploaded media files on Windows.
.USAGE
    .\scripts\backup_copper_craft.ps1 -BackupDir "D:\Backups\CopperCraft"
#>
param(
    [string]$BackupDir = ".\backups",
    [int]$RetainDays = 14
)

$ErrorActionPreference = "Stop"
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$ProjectRoot = Split-Path $PSScriptRoot -Parent
$EnvPath = Join-Path $ProjectRoot ".env"
$EnvVars = @{}
if (Test-Path $EnvPath) {
    Get-Content $EnvPath | ForEach-Object {
        if ($_ -match "^\s*([^#][^=]+)=(.*)$") {
            $EnvVars[$matches[1].Trim()] = $matches[2].Trim()
        }
    }
}

$SqliteRelOrAbs = if ($EnvVars["SQLITE_DB_PATH"]) { $EnvVars["SQLITE_DB_PATH"] } else { "db.sqlite3" }
if ([System.IO.Path]::IsPathRooted($SqliteRelOrAbs)) {
    $SqlitePath = $SqliteRelOrAbs
}
else {
    $SqlitePath = Join-Path $ProjectRoot $SqliteRelOrAbs
}

$BackupDbFile = Join-Path $BackupDir "copper_craft_${Timestamp}.sqlite3"
$MediaZip = Join-Path $BackupDir "media_${Timestamp}.zip"
$MediaDir = Join-Path $ProjectRoot "media"

# 1. Copy SQLite database snapshot
if (-not (Test-Path $SqlitePath)) {
    throw "Missing SQLite database file at $SqlitePath"
}
Copy-Item -Path $SqlitePath -Destination $BackupDbFile -Force

# 2. Compress uploaded media directory
if (Test-Path $MediaDir) {
    Compress-Archive -Path "$MediaDir\*" -DestinationPath $MediaZip -Force
}

# 3. Prune backups older than RetainDays
$Cutoff = (Get-Date).AddDays(-$RetainDays)
Get-ChildItem -Path $BackupDir -File | Where-Object { $_.LastWriteTime -lt $Cutoff } | Remove-Item -Force

Write-Output "Backup completed: $BackupDbFile and $MediaZip"
