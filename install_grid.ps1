# One-command Windows setup for GRID.
# Creates .venv, installs dependencies, creates config.json if missing,
# installs the per-user `grid` command and shortcuts, then optionally launches.
param(
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"
$here = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Path)).Path
Set-Location $here

$python = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    $system = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $system) {
        Write-Host "Python 3.10+ was not found on PATH." -ForegroundColor Red
        exit 1
    }
    Write-Host "Creating .venv..." -ForegroundColor Cyan
    & $system.Source -m venv .venv
}

Write-Host "Installing Python dependencies..." -ForegroundColor Cyan
& $python -m pip install --upgrade pip
& (Join-Path $here ".venv\Scripts\pip.exe") install -r requirements.txt

if (-not (Test-Path (Join-Path $here "config.json"))) {
    Copy-Item (Join-Path $here "config.example.json") (Join-Path $here "config.json")
    Write-Host "Created config.json" -ForegroundColor Green
}

Write-Host "Installing the grid command and shortcuts..." -ForegroundColor Cyan
& powershell -ExecutionPolicy Bypass -File (Join-Path $here "install_launchers.ps1")

Write-Host ""
Write-Host "GRID is ready. Run: grid" -ForegroundColor Green
Write-Host "GRID starts only when you open it (no login autostart by default)." -ForegroundColor DarkGray
Write-Host "Optional background Life+tray at login: .\install_autostart.ps1" -ForegroundColor DarkGray
if (-not $NoLaunch) {
    & (Join-Path $here "grid.cmd")
}
