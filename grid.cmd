@echo off
setlocal
set "GRID_HOME=%~dp0"
if not defined GRID_WORKDIR set "GRID_WORKDIR=%CD%"
cd /d "%GRID_HOME%"
if exist "%GRID_HOME%.venv\Scripts\python.exe" (
    set "GRID_PY=%GRID_HOME%.venv\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo GRID: Python was not found. Create .venv first or install Python.
        exit /b 1
    )
    set "GRID_PY=python"
)
"%GRID_PY%" "%GRID_HOME%grid_tui.py" %*
exit /b %ERRORLEVEL%
