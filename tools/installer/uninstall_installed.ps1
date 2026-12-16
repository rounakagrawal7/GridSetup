# Uninstall GRID from the current user profile. This script is copied to the
# installed app root as uninstall.ps1 and registered in Add/Remove Programs.
param(
    [switch]$Quiet
)

$ErrorActionPreference = "Continue"
$installDir = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Path)).Path.TrimEnd("\")

function Stop-GridProcesses {
    $escaped = [Regex]::Escape($installDir)
    $targets = @(Get-CimInstance Win32_Process | Where-Object {
        $cmd = [string]$_.CommandLine
        $exe = [string]$_.ExecutablePath
        $fromHere = ($cmd -match $escaped) -or ($exe -and ($exe -match $escaped))
        if (-not $fromHere) { return $false }
        return ($_.Name -in @("python.exe", "pythonw.exe") -or $_.Name -like "GRID*.exe" -or $_.Name -like "desktopApp*.exe")
    })
    foreach ($proc in $targets) {
        try {
            Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop
        } catch {
        }
    }
    if ($targets.Count -gt 0) { Start-Sleep -Milliseconds 600 }
}

Stop-GridProcesses

$startup = [Environment]::GetFolderPath("Startup")
foreach ($name in @("GRID Tray.lnk", "GRID Life.lnk")) {
    $path = Join-Path $startup $name
    if (Test-Path $path) { Remove-Item $path -Force -ErrorAction SilentlyContinue }
}

$shortcuts = @(
    (Join-Path ([Environment]::GetFolderPath("Programs")) "GRID.lnk"),
    (Join-Path ([Environment]::GetFolderPath("DesktopDirectory")) "GRID.lnk")
)
foreach ($path in $shortcuts) {
    if (Test-Path $path) { Remove-Item $path -Force -ErrorAction SilentlyContinue }
}

try {
    Remove-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\GRID" -Recurse -Force -ErrorAction SilentlyContinue
} catch {
}

if (-not $Quiet) {
    $answer = Read-Host "Remove GRID local settings, memory and logs too? (Y/N)"
    if ($answer -match "^[Yy]") {
        $parent = Split-Path -Parent $installDir
        try {
            if ((Split-Path -Leaf $parent) -eq "GRID") {
                Remove-Item $parent -Recurse -Force -ErrorAction SilentlyContinue
            } else {
                Remove-Item $installDir -Recurse -Force -ErrorAction SilentlyContinue
            }
        } catch {
        }
    } else {
        # Keep user data but remove the app payload.
        Get-ChildItem -LiteralPath $installDir -Force -ErrorAction SilentlyContinue | Where-Object {
            $_.Name -notin @("config.json", "run", "refs", "logs", "memory.json", "grid_data.duckdb", "grid_data.duckdb.wal")
        } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host "Kept local GRID data in $installDir" -ForegroundColor Yellow
    }
} else {
    $parent = Split-Path -Parent $installDir
    try {
        if ((Split-Path -Leaf $parent) -eq "GRID") {
            Remove-Item $parent -Recurse -Force -ErrorAction SilentlyContinue
        } else {
            Remove-Item $installDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    } catch {
    }
}

if (-not $Quiet) {
    Write-Host "GRID has been uninstalled." -ForegroundColor Green
}
