param(
    [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot)
)
$ErrorActionPreference = 'Stop'
$AndroidRoot = Join-Path $ProjectRoot 'android'
if (-not (Test-Path (Join-Path $AndroidRoot 'settings.gradle.kts'))) {
    throw "Android project not found: $AndroidRoot"
}

if (-not $env:ANDROID_HOME -and -not $env:ANDROID_SDK_ROOT) {
    $candidateSdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
    if (Test-Path $candidateSdk) {
        $env:ANDROID_HOME = $candidateSdk
        $env:ANDROID_SDK_ROOT = $candidateSdk
    }
}

$gradleExe = $null
$cmd = Get-Command gradle -ErrorAction SilentlyContinue
if ($cmd) { $gradleExe = $cmd.Source }
if (-not $gradleExe -and $env:GRADLE_HOME) {
    $candidate = Join-Path $env:GRADLE_HOME 'bin\gradle.bat'
    if (Test-Path $candidate) { $gradleExe = $candidate }
}
if (-not $gradleExe) {
    $wrapperCache = Join-Path $env:USERPROFILE '.gradle\wrapper\dists'
    if (Test-Path $wrapperCache) {
        $found = Get-ChildItem $wrapperCache -Filter 'gradle.bat' -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found) { $gradleExe = $found.FullName }
    }
}
if (-not $gradleExe) {
    $studioCandidates = @(
        "$env:ProgramFiles\Android\Android Studio\plugins\gradle\lib\gradle\bin\gradle.bat",
        "$env:ProgramFiles\Android\Android Studio\jbr\bin\java.exe"
    )
    $known = $studioCandidates | Where-Object { Test-Path $_ }
    if ($known.Count -gt 0 -and (Get-Command studio64.exe -ErrorAction SilentlyContinue)) {
        Write-Host 'Android Studio найден. Открой папку android в Android Studio и выполни Build > Build Bundle(s) / APK(s) > Build APK(s).' -ForegroundColor Yellow
    }
    throw 'Gradle executable not found. Открой android\ в Android Studio (Gradle Sync), затем повтори этот скрипт. APK не создан.'
}

if (-not $env:ANDROID_HOME -and -not $env:ANDROID_SDK_ROOT) {
    throw 'Android SDK not found. Проверь Android Studio > SDK Manager; APK не создан.'
}

Push-Location $AndroidRoot
try {
    & $gradleExe --no-daemon --console=plain assembleDebug
    if ($LASTEXITCODE -ne 0) { throw "Gradle failed with exit code $LASTEXITCODE" }
    $apk = Join-Path $AndroidRoot 'app\build\outputs\apk\debug\app-debug.apk'
    if (-not (Test-Path $apk)) { throw "Build reported success but APK not found: $apk" }
    $dist = Join-Path $ProjectRoot 'dist'
    New-Item -ItemType Directory -Path $dist -Force | Out-Null
    $target = Join-Path $dist 'PulseStation-debug.apk'
    Copy-Item -LiteralPath $apk -Destination $target -Force
    Write-Host "APK built: $target" -ForegroundColor Green
    Get-Item $target | Select-Object FullName,Length,LastWriteTime
} finally { Pop-Location }
