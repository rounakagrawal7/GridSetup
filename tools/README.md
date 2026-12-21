# GRID developer tools

These are optional Windows helpers for testing and memory maintenance. They are
not required to run GRID.

| File | Purpose |
|---|---|
| `backfill_profile.py` | Build `grid_persona.md` from previous chats plus a few environment facts. Pauses the resident while it runs. |
| `pilot_session.py` | Drive a real GRID chat inside a ConPTY and write raw/clean/event logs. |
| `run_pilot.ps1` | Visible Windows Terminal launcher for `pilot_session.py`. |
| `boot_watch.py` | One-reboot visible-window and process logger for diagnosing startup popups. |
| `life_monitor.py` | Poll a running host Life session, stop it at a cycle limit, and save the feed plus goals/diary to `logs/`. |
| `check_secrets.py` | Fail CI when a tracked file contains a credential-shaped value; keeps the test-fixture allowlist small. |
| `bench_load.py` | Run deterministic local load benchmarks (prompt build, command catalog, gateway status, tool parse, memory search, optional cold import) against generous JSON latency budgets. Use `--json` for machine-readable output or `--no-cold` to skip the subprocess import. |

Install the optional dependencies for the pilot and boot watcher:

```powershell
.\.venv\Scripts\python.exe -m pip install psutil pywinpty
```

Examples:

```powershell
# Rebuild the user profile from previous conversations
.\.venv\Scripts\python.exe tools\backfill_profile.py

# Drive a scripted 15-message chat session (visible)
Start-Process wt.exe -ArgumentList @('powershell','-NoExit','-File', (Resolve-Path .\tools\run_pilot.ps1))

# One-reboot window/process logger
.\.venv\Scripts\python.exe tools\boot_watch.py --duration 300

# Watch a running host Life session and stop at cycle 10
.\.venv\Scripts\python.exe tools\life_monitor.py --max-cycles 10 --interval 15

# Scan tracked files for credential-shaped values
.\.venv\Scripts\python.exe tools\check_secrets.py

# Run the deterministic local load benchmarks (add --json for raw metrics)
.\.venv\Scripts\python.exe tools\bench_load.py
```

Logs are written under `logs/`, which is gitignored.
