# Remove GRID from the current user's Startup folder and stop the optional
# background Life resident / tray processes for this GRID checkout.
# By default GRID does NOT start with Windows; this script restores that default.
param(
    [switch]$KeepRunning
)

$ErrorActionPreference = "Stop"
$startup = [Environment]::GetFolderPath("Startup")
foreach ($name in @("GRID Tray.lnk", "GRID Life.lnk")) {
    $shortcutPath = Join-Path $startup $name
    if (Test-Path $shortcutPath) {
        Remove-Item $shortcutPath -Force
        Write-Host "Removed: $shortcutPath" -ForegroundColor Green
    } else {
        Write-Host "$name was not installed." -ForegroundColor Yellow
    }
}

if (-not $KeepRunning) {
    $here = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Path)).Path.TrimEnd("\")
    $escaped = [Regex]::Escape($here)
    $stopped = 0
    $targets = @(Get-CimInstance Win32_Process | Where-Object {
        if ($_.Name -notin @("python.exe", "pythonw.exe")) { return $false }
        $cmd = [string]$_.CommandLine
        if (-not $cmd) { return $false }
        $fromHere = $cmd -match $escaped
        $isTray = ($cmd -match "(?i)grid_tray\.py") -and $fromHere
        $isResident = ($cmd -match "(?i)grid_agent\.py.*--resident") -and $fromHere
        return ($isTray -or $isResident)
    })
    foreach ($proc in $targets) {
        try {
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
            $stopped += 1
            Write-Host "Stopped background process: PID $($proc.ProcessId)" -ForegroundColor Green
        } catch {
            Write-Host "Could not stop PID $($proc.ProcessId): $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
    if ($stopped -eq 0) {
        Write-Host "No GRID resident/tray background processes were running." -ForegroundColor DarkGray
    }
}

Write-Host ""
Write-Host "GRID will now start only when you open Desktop, TUI or Web." -ForegroundColor Green
Write-Host "The API host started manually (--api) is not stopped by this script." -ForegroundColor DarkGray
