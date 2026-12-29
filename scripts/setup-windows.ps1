# Bootstrap TNS Surveillance on a fresh Windows 10/11 host.
# Run from the repository root:
#   powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Root "viseron"))) {
  $Root = (Get-Location).Path
}
Set-Location $Root

Write-Host "==> Repo root: $Root"

# Checks the project documents before every commit
if ((Test-Path (Join-Path $Root ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
  git config core.hooksPath .githooks
}

$PyLauncher = "py"
$PyArgs = @("-3.12")
try {
  & $PyLauncher @PyArgs --version | Out-Null
} catch {
  $PyLauncher = "python"
  $PyArgs = @()
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
  Write-Host "==> Creating .venv"
  & $PyLauncher @PyArgs -m venv .venv
}

$Pip = Join-Path $Root ".venv\Scripts\pip.exe"
& $VenvPython -m pip install --upgrade pip wheel
& $Pip install -r (Join-Path $Root "viseron\requirements.txt")
& $Pip install -r (Join-Path $Root "viseron\requirements_native.txt")

Write-Host "==> Downloading the free AI models (280 MB, once)"
& $VenvPython (Join-Path $Root "scripts\fetch_ai_models.py")

$ConfigBin = Join-Path $env:LOCALAPPDATA "TNS\config\bin"
$Go2rtc = Join-Path $ConfigBin "go2rtc.exe"
if (-not (Test-Path $Go2rtc)) {
  Write-Host "==> Downloading go2rtc.exe → $Go2rtc"
  New-Item -ItemType Directory -Force -Path $ConfigBin | Out-Null
  $Url = "https://github.com/AlexxIT/go2rtc/releases/latest/download/go2rtc_win64.zip"
  $Zip = Join-Path $env:TEMP "go2rtc_win64.zip"
  Invoke-WebRequest -Uri $Url -OutFile $Zip
  Expand-Archive -Path $Zip -DestinationPath $ConfigBin -Force
  Remove-Item $Zip -Force -ErrorAction SilentlyContinue
  if (-not (Test-Path $Go2rtc)) {
    $Found = Get-ChildItem -Path $ConfigBin -Filter "go2rtc*.exe" -Recurse | Select-Object -First 1
    if ($Found) {
      Copy-Item $Found.FullName $Go2rtc -Force
    }
  }
} else {
  Write-Host "==> go2rtc already present at $Go2rtc"
}

$Npm = Get-Command npm -ErrorAction SilentlyContinue
if ($Npm) {
  Write-Host "==> Building frontend"
  Push-Location (Join-Path $Root "viseron\frontend")
  try {
    npm ci
    npm run build
  } finally {
    Pop-Location
  }
} else {
  Write-Host "!! npm not found — install Node.js 20/22 LTS, then:"
  Write-Host "   cd viseron\frontend; npm ci; npm run build"
}

Write-Host ""
Write-Host "Setup complete."
Write-Host ""
Write-Host "Required host tools (if missing): FFmpeg on PATH, PostgreSQL 16, Node.js 20/22."
Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. npm run dev"
Write-Host "  2. Open http://localhost:8888"
Write-Host "  3. Add cameras/NVRs and choose a recording folder in Settings → Recording & Storage"
Write-Host "     (do not copy another machine's config.yaml)"
Write-Host ""
Write-Host "Config:  %LOCALAPPDATA%\TNS\config"
Write-Host "Data:    %LOCALAPPDATA%\TNS\data"
Write-Host "Ports:   UI 8888 | go2rtc 1984 / 8554 | managed Postgres 55432"
Write-Host ""
Write-Host "See .gsd/WINDOWS_GUIDE.md for full details."
