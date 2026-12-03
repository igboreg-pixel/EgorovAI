param([string]$EgorovRoot = 'D:\EgorovAI')
$ErrorActionPreference = 'Stop'
$PackageRoot = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path $EgorovRoot)) { throw "Egorov AI root not found: $EgorovRoot" }
$Destination = Join-Path $EgorovRoot 'games\pulse-station'

if (Test-Path $Destination) {
    $backupName = 'pulse-station-before-v0.1-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
    $backup = Join-Path $EgorovRoot ('backups\' + $backupName)
    New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
    Copy-Item -LiteralPath $Destination -Destination $backup -Recurse -ErrorAction Stop
    Write-Host "Existing game folder backed up to: $backup" -ForegroundColor Yellow
}

New-Item -ItemType Directory -Path $Destination -Force | Out-Null
foreach ($folder in @('web','android','docs','agents','scripts','dist')) {
    $source = Join-Path $PackageRoot $folder
    if (Test-Path -LiteralPath $source) {
        $target = Join-Path $Destination $folder
        if (Test-Path -LiteralPath $target) {
            Remove-Item -LiteralPath $target -Recurse -Force
        }
        Copy-Item -LiteralPath $source -Destination $target -Recurse -Force
    }
}
foreach ($file in @('EGOROV_AI_TASK_008.md','README_RU.md','START_HERE_RU.md','START_GAME.bat')) {
    $source = Join-Path $PackageRoot $file
    if (Test-Path -LiteralPath $source) {
        Copy-Item -LiteralPath $source -Destination (Join-Path $Destination $file) -Force
    }
}
Write-Host 'Pulse Station installed:' -ForegroundColor Green
Write-Host $Destination -ForegroundColor Cyan
Write-Host 'The Egorov AI core, SQLite database, DeskPilot and other games were not touched.' -ForegroundColor Green
