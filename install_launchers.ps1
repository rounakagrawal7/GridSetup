# Install the per-user GRID launchers.
# Creates a `grid` / `grid-tui` command and desktop + Start Menu shortcuts.
param(
    [switch]$NoPath,
    [switch]$NoShortcut,
    [switch]$NoStartMenu
)

$ErrorActionPreference = "Stop"
$here = (Resolve-Path (Split-Path -Parent $MyInvocation.MyCommand.Path)).Path
$tui = Join-Path $here "grid_tui.py"
if (-not (Test-Path $tui)) {
    Write-Host "grid_tui.py not found in $here" -ForegroundColor Red
    exit 1
}

$python = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Write-Host "Python not found. Create .venv first or install Python." -ForegroundColor Red
        exit 1
    }
    $python = $cmd.Source
}

$bin = Join-Path $env:LOCALAPPDATA "GRID\bin"
New-Item -ItemType Directory -Force -Path $bin | Out-Null

$shim = @"
@echo off
call "$here\grid.cmd" %*
exit /b %ERRORLEVEL%
"@
foreach ($name in @("grid.cmd", "grid-tui.cmd")) {
    $path = Join-Path $bin $name
    [System.IO.File]::WriteAllText($path, $shim + "`r`n", [System.Text.Encoding]::ASCII)
    Write-Host "Installed command: $path" -ForegroundColor Green
}

if (-not $NoPath) {
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($null -eq $userPath) { $userPath = "" }
    $parts = @($userPath -split ";" | Where-Object { $_.Trim() })
    $already = $parts | Where-Object { $_.TrimEnd("\") -ieq $bin.TrimEnd("\") }
    if (-not $already) {
        $newPath = (($parts + $bin) -join ";")
        [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        Write-Host "Added to user PATH: $bin" -ForegroundColor Green
    } else {
        Write-Host "Already on user PATH: $bin" -ForegroundColor DarkGray
    }
    $processPath = [Environment]::GetEnvironmentVariable("Path", "Process")
    if (($processPath -split ";" | Where-Object { $_.TrimEnd("\") -ieq $bin.TrimEnd("\") }).Count -eq 0) {
        $env:Path = "$bin;$env:Path"
    }
    $existing = Get-Command "grid" -ErrorAction SilentlyContinue
    if ($existing -and $existing.Source -notlike "$bin*") {
        Write-Host "Warning: another 'grid' command is already on PATH: $($existing.Source)" -ForegroundColor Yellow
        Write-Host "The newly installed command is at $bin\grid.cmd" -ForegroundColor Yellow
    }
}

if (-not $NoShortcut) {
    $wt = Get-Command "wt.exe" -ErrorAction SilentlyContinue
    if ($wt) {
        $target = $wt.Source
        $arguments = "-d `"$here`" --title `"GRID TUI`" `"$python`" grid_tui.py"
    } else {
        $target = (Get-Command "powershell.exe").Source
        $arguments = "-NoExit -Command `"& '$python' '$tui'`""
    }
    $icon = Join-Path $env:SystemRoot "System32\WindowsTerminal.exe"
    if (-not (Test-Path $icon)) {
        $icon = Join-Path $env:SystemRoot "System32\shell32.dll"
    }

    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath("Desktop")
    $desktopLink = Join-Path $desktop "GRID TUI.lnk"
    $shortcut = $shell.CreateShortcut($desktopLink)
    $shortcut.TargetPath = $target
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $here
    $shortcut.Description = "GRID terminal workspace"
    $shortcut.IconLocation = "$icon,0"
    $shortcut.Save()
    Write-Host "Installed shortcut: $desktopLink" -ForegroundColor Green

    if (-not $NoStartMenu) {
        $programs = [Environment]::GetFolderPath("Programs")
        $startLink = Join-Path $programs "GRID TUI.lnk"
        $shortcut = $shell.CreateShortcut($startLink)
        $shortcut.TargetPath = $target
        $shortcut.Arguments = $arguments
        $shortcut.WorkingDirectory = $here
        $shortcut.Description = "GRID terminal workspace"
        $shortcut.IconLocation = "$icon,0"
        $shortcut.Save()
        Write-Host "Installed shortcut: $startLink" -ForegroundColor Green
    }
}

Write-Host ""
Write-Host "Open a new terminal and run: grid" -ForegroundColor Cyan
Write-Host "Alias: grid-tui" -ForegroundColor Cyan
Write-Host "Arguments pass through, for example: grid --connect" -ForegroundColor DarkGray
