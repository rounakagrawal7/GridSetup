# Remove the per-user GRID launchers installed by install_launchers.ps1.
$ErrorActionPreference = "Stop"
$bin = Join-Path $env:LOCALAPPDATA "GRID\bin"

if (Test-Path $bin) {
    Remove-Item -Recurse -Force $bin
    Write-Host "Removed: $bin" -ForegroundColor Green
}

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($null -ne $userPath) {
    $parts = @($userPath -split ";" | Where-Object { $_.Trim() -and $_.TrimEnd("\") -ine $bin.TrimEnd("\") })
    [Environment]::SetEnvironmentVariable("Path", ($parts -join ";"), "User")
    Write-Host "Removed GRID from user PATH" -ForegroundColor Green
}

$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath("Desktop"), [Environment]::GetFolderPath("Programs"))) {
    $link = Join-Path $folder "GRID TUI.lnk"
    if (Test-Path $link) {
        Remove-Item -Force $link
        Write-Host "Removed: $link" -ForegroundColor Green
    }
}
Write-Host "Launchers removed. The GRID folder itself was not changed."
