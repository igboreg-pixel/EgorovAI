[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$diagnostics = Join-Path $root 'manager\diagnostics'
New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
$reportPath = Join-Path $diagnostics 'environment-report.txt'

function Get-CommandInfo([string]$Name) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) {
        $source = if ($cmd.Source) { $cmd.Source } elseif ($cmd.Path) { $cmd.Path } else { $cmd.Definition }
        return "FOUND | $source"
    }
    return 'NOT FOUND'
}

$lines = New-Object System.Collections.Generic.List[string]
$lines.Add('EGOROV GAMES — ENVIRONMENT INVENTORY')
$lines.Add("Date: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')")
$lines.Add("Computer: $env:COMPUTERNAME")
$lines.Add("User profile: $env:USERPROFILE")
$lines.Add('')
$lines.Add('=== OS ===')
try {
    $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
    $lines.Add("Caption: $($os.Caption)")
    $lines.Add("Version: $($os.Version)")
    $lines.Add("Architecture: $($os.OSArchitecture)")
} catch {
    $lines.Add("OS query failed: $($_.Exception.Message)")
}
$lines.Add('')
$lines.Add('=== COMMANDS ===')
foreach ($name in @('codex','git','node','npm','python','py','pwsh','powershell','winget')) {
    $lines.Add("${name}: $(Get-CommandInfo $name)")
}
$lines.Add('')
$lines.Add('=== SELECTED APPLICATION PATHS ===')
$paths = @(
    "$env:ProgramFiles\GDevelop",
    "$env:LOCALAPPDATA\Programs\GDevelop",
    "$env:ProgramFiles\GDevelop\GDevelop.exe",
    "$env:LOCALAPPDATA\Programs\GDevelop\GDevelop.exe",
    "$env:ProgramFiles\Git\cmd\git.exe",
    "$env:LOCALAPPDATA\Programs\OpenAI\Codex\bin\codex.exe"
)
foreach ($path in $paths) {
    if (Test-Path -LiteralPath $path) { $lines.Add("FOUND: $path") }
    else { $lines.Add("NOT FOUND: $path") }
}
$lines.Add('')
$lines.Add('=== ENVIRONMENT VARIABLES (PATHS ONLY) ===')
foreach ($name in @('JAVA_HOME','ANDROID_HOME','ANDROID_SDK_ROOT')) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if ([string]::IsNullOrWhiteSpace($value)) { $value = '(not set)' }
    $lines.Add("${name}: $value")
}
$lines.Add('')
$lines.Add('=== SAFETY NOTE ===')
$lines.Add('This script is read-only: it does not install software, change PATH, edit the registry, or modify system settings.')
$lines | Set-Content -LiteralPath $reportPath -Encoding UTF8
Write-Host "Inventory completed: $reportPath" -ForegroundColor Green
Write-Host 'No software or system settings were changed.' -ForegroundColor Cyan
