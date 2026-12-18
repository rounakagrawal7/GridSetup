<div align="center">

# GRID v3

### General Reconnaissance & Intelligence Dashboard

**A local-first AI agent with persistent Life, layered memory, human-approved skill evolution, a field reconnaissance toolkit, and four clients — Terminal, Desktop, Android and Web.**

[![CI](https://github.com/rounakagrawal7/GridSetup/actions/workflows/ci.yml/badge.svg)](https://github.com/rounakagrawal7/GridSetup/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE.md)
[![Tests](https://img.shields.io/badge/Tests-568%20passing-brightgreen.svg)](#validation)
[![Clients](https://img.shields.io/badge/Clients-TUI%20%7C%20Desktop%20%7C%20Android%20%7C%20Web-7F52FF.svg)](#clients)
[![AG-UI 1.0](https://img.shields.io/badge/AG--UI-1.0-00b894.svg)](docs/ADR-0002-kmp-agent-ui.md)
[![Local-first](https://img.shields.io/badge/Local--First-No%20account%20required-green.svg)](#security-and-privacy)

[Quick start](#quick-start) · [Clients](#clients) · [Capabilities](#capabilities) · [GRID Life](#grid-life) · [DNA](#dna-evolution) · [Security](#security-and-privacy) · [User manual](GRID_Tools_Test_Guide.docx)

</div>

---

| Web Command Deck | Compose Desktop |
|---|---|
| ![Web Command Deck](screenshots/web_command_deck.png) | ![Compose Desktop](screenshots/desktop_app.png) |
| **Terminal workspace (TUI)** | **Radio & SDR** |
| ![Terminal workspace (TUI)](screenshots/tui_workspace.png) | ![Radio & SDR](screenshots/radio_sdr.png) |
| **Satellite tracking** | **Microcontroller IoT** |
| ![Satellite tracking](screenshots/satellite.png) | ![Microcontroller](screenshots/microcontroller.png) |

> **New to GRID?** The **[GRID Tools Test Guide](GRID_Tools_Test_Guide.docx)** is the full manual with tool descriptions, command reference and examples.

> **Latest — Dec 19, 2026:** memory depth pass and Web/Desktop polish — every host chat turn (Desktop, Web, Android, host-connected TUI, gateway) now feeds `memory.md`, transcript indexing and the every-5-turn distillation; new transcript FTS5 search with LLM session summaries; a confidence-scored **user model**; reviewable **memory nudges** + duplicate consolidation; and a live **CONTEXT** meter in chat with **User model** and **Nudges** tabs in the Memory workspace. See [CHANGELOG.md](CHANGELOG.md) and the refreshed [Hermes / OpenClaw comparison & ecosystem research](docs/ECOSYSTEM_RESEARCH_2026-12-18.md).

---

## Table of contents

- [What is GRID?](#what-is-grid)
- [Highlights](#highlights)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Clients](#clients)
  - [Terminal workspace (TUI)](#terminal-workspace-tui)
  - [Web Command Deck](#web-command-deck)
  - [Desktop app](#desktop-app)
  - [Android companion](#android-companion)
  - [Classic terminal host](#classic-terminal-host)
- [GRID Life](#grid-life)
- [Layered memory](#layered-memory)
- [DNA evolution](#dna-evolution)
- [Capabilities](#capabilities)
- [Providers and models](#providers-and-models)
- [Security and privacy](#security-and-privacy)
- [Automation: subagents, browser, voice, skills and MCP](#automation-subagents-browser-voice-skills-and-mcp)
- [Local API and integrations](#local-api-and-integrations)
- [GRID vs Hermes vs OpenClaw](#grid-vs-hermes-vs-openclaw)
- [Validation](#validation)
- [Repository guide](#repository-guide)
- [Documentation](#documentation)
- [License](#license)

---

## What is GRID?

**GRID is a local-first AI agent for one operator.** It runs on your machine, talks to a local model (Ollama or LM Studio) or a cloud model (OpenRouter or OpenAI), remembers you across sessions, keeps its own goals and diary, and carries a purpose-built toolkit for reconnaissance, field hardware, media, automation and development.

One Python host owns the runtime, the database and the tool policy. Every client attaches to that same host:

| Surface | Launch | Best for |
|---|---|---|
| **Web Command Deck** | Host `--api`, open `http://127.0.0.1:8771/` | Visual command deck, animated 3D avatar, Life / DNA / Canvas / Memory / Settings workspaces, attachments, voice dictation, chat console, phone/tablet browser |
| **Terminal workspace (TUI)** | `grid` / `.\grid.cmd` / `./grid.sh` | Full keyboard control, tabs for Chat / Life / DNA / Tools, local or host mode |
| **Compose Desktop** | `.\gradlew.bat :desktopApp:run` | Native desktop app with embedded Web Command Deck + 3D avatar, messaging-style composer, approvals, provider setup, threads, Life/DNA/Tools screens |
| **Android companion** | `.\gradlew.bat :androidApp:assembleDebug` | Chat, Life controls and DNA review over your LAN |
| **Classic terminal host** | `python grid_agent.py` | Lightweight CLI, `--api` host, `--resident`, `--autopilot` |

What makes GRID different from a general chat wrapper:

- **GRID Life** — a persistent agent layer with identity, goals, commitments, heartbeat, quiet hours, iLog and a first-person diary.
- **Layered memory** - user profile, confidence-scored user model, DuckDB atoms and scenarios, searchable transcript FTS5 with session summaries, offloaded refs, provenance, tombstones, memory nudges with duplicate consolidation, hybrid semantic + keyword recall and a live context-window breakdown.
- **DNA evolution** — a human-approved skill pipeline where GRID and OpenCode stage, test, diff and propose new skills; nothing is adopted without your decision.
- **Field toolkit** — 89 tools in a default checkout covering OSINT, network recon, authorized passive REA, SDR/radio, satellites, microcontrollers, computer vision, flight/weather, documents, browser automation and more.
- **Safe-by-default security** — network allowlist, fail-closed Docker shell sandbox, permission modes, approval gates, redacted audit log, scoped DNA token, and cookie/CSP-protected web sessions.
- **Your choice of brain** — Ollama, LM Studio, OpenRouter or OpenAI, switchable without restarting the host from TUI, Desktop, Android or Web.

---

## Highlights

- **Launch-on-demand by default** — GRID adds no Windows Startup shortcuts and no tray icon during setup; it starts only when you open Desktop, TUI or Web. Closing Desktop stops the local host if Desktop started it, and the optional background Life resident + tray are opt-in via `install_autostart.ps1` (undo with `uninstall_autostart.ps1`).
- **Standalone Windows installer + auto-update** ? `tools/build_installer.py` builds a self-extracting `GRID-Setup-<version>.exe` (bundled private Python runtime, Compose Desktop `GRID.exe`, web Command Deck, skills, uninstaller, per-user install to `%LOCALAPPDATA%\GRID\app`). Optional tray/Life autostart checkboxes are unchecked by default. `.github/workflows/release.yml` builds and publishes the installer on `v*` tags; Settings ? **GRID updates** checks GitHub Releases, downloads with SHA-256 digest verification and starts the installer; CLI: `--check-update`, `--update`, `--version`.
- **Messaging gateway + scheduled delivery** ? optional Telegram long polling, Slack and Discord webhooks, and a generic JSON webhook with fail-closed callback auth and sender/channel allowlists. Scheduled prompts run on host timers with friendly times (`in 10m`, `daily 09:00`, `weekly monday 09:00`, `every 2h`) and deliver replies through a configured channel or stay local; manage from Settings or `/schedule ...` / `/gateway ...`.
- **Voice mode + wake word** ? optional continuous conversation in the Web Command Deck (and its Desktop embedded panel): live transcript, waveform and avatar energy, auto-send, auto-speak, configurable wake phrase (`Hey GRID`), browser speech recognition with a local host-STT chunk fallback. Voice mode is off by default.
- **Game-like polish + cinematic demo mode** ? optional WebAudio sound cues (send/reply/wake/cinematic, muteable), smooth transitions, a richer fullscreen Core scene (reactor rings, energy particles, light beams, drifting camera), speaking/lip-sync energy reactions and a cinematic overlay (`Cinematic` button or `C` in chat, `Esc` to exit).
- **Persistent Life loop** — start with an optional focus, pause/resume, stop; live activity feed, status, goals and diary.
- **Four first-class clients + classic CLI** — TUI, Compose Desktop, Android and a React/Vite Web Command Deck served same-origin by the host.
- **Animated Web avatar** — rigged 3D character with six looping state animations (`Idle`, `Thinking`, `Tool`, `Approval`, `Speaking`, `Error`) generated with local Kimodo text-to-motion and retargeted to the 23-bone GRID rig, Meshopt-compressed to ~0.92 MB and lazy-loaded.
- **Provider and model routing everywhere** — provider status, base URL, cloud API key entry, model search and one-click switching, including a dedicated provider modal in the web app.
- **Workspace Canvas** — a pannable, zoomable, host-persisted spatial board in the Web Command Deck: sticky notes plus pinned threads, current-session artifacts, REA reports, DNA generations, subagent runs and memory refs, with drag-to-move, color cycling, inline editing, Fit/Reset views and keyboard delete.
- **Attachments and media in web chat** — attach up to 5 files at once via picker, drag-and-drop or paste: text/code files are inlined, while images, video, audio and documents upload to `refs/uploads/` on the host and are referenced by path for GRID's analysis tools. User bubbles show attachment chips.
- **Microphone / STT dictation** — click the mic in the web composer for live browser speech recognition, or use optional local host STT (`faster-whisper` or `whisper` CLI) which records audio and transcribes it locally through `/api/v1/stt/transcribe` with no cloud fallback.
- **Layered memory with governance** — forget with tombstones, edit with provenance, hybrid recall, and full output search through SQLite FTS5 refs.
- **DNA Level 2 rooms** — live SSE transcripts, `@grid` / `@opencode` mentions, Level 2 proposals with tests, diffs, Request changes, Approve/Reject and generation records.
- **Subagents, browser automation, local TTS, Agent Skills, MCP client/server, OpenCode bridge.**
- **Extensive verification** - 568 Python tests, Kotlin client tests, 51/51 routing evals, desktop compile, Android debug APK and a Playwright-verified web client.
- **Runs offline** — web bundle is prebuilt in `web/dist`; no Node.js needed to use the Web Command Deck.

---

## How it works

```text
 TUI (Textual)     Compose Desktop     Android app     Web Command Deck
       │                  │                  │                 │
       └─────────── in-process or AG-UI 1.0 over HTTP + SSE ───┘
                                  │
                    Python host (grid_agent.py)
        orchestrator · tool registry · permission policy · Life · DNA
                                  │
             Ollama / LM Studio / OpenRouter / OpenAI
                                  │
        DuckDB (memory, logs, DNA refs) + optional PocketBase mirror
```

**State lives beside the clone** (all gitignored):

| Path | What it holds |
|---|---|
| `config.json` | Provider, model, permissions, security, Life, API keys |
| `grid_data.duckdb` | Memory tables, tool logs, cache, scans, subagent runs, DNA refs |
| `memory.md` | Raw conversation transcript |
| `grid_persona.md` | Durable user profile / persona |
| `refs/` | Offloaded tool outputs, Life notes, DNA rooms/staging, voice, browser, REA reports |
| `run/` | `api_token`, `dna_token`, API threads, theme state |
| `logs/` | Redacted audit log, resident logs |
| `pb_data/` | Optional PocketBase mirror data |

Only **one GRID process can own `grid_data.duckdb` at a time**. Run the host with `--api` and connect the TUI with `grid --connect`, or start the API host from inside the TUI with `/host start`.

---

## Requirements

| Requirement | Needed for |
|---|---|
| **Python 3.10+** | Core host, TUI and CLI |
| **Ollama** (recommended) or **LM Studio / OpenRouter / OpenAI** | Model backend. Tool-capable models need at least a 16k context; GRID sets `num_ctx=16384` for Ollama |
| **Docker** *(optional)* | Fail-closed shell sandbox; without it shell commands are blocked in the default `auto` mode |
| **Java 21** | Building/running Compose Desktop and Android clients |
| **Android SDK** | Building the Android companion |
| **Playwright** or system Chrome/Edge *(optional)* | Browser automation tool |
| **faster-whisper** or **whisper** CLI *(optional)* | Local host speech-to-text for web microphone dictation; without it, Chrome/Edge use built-in browser dictation |
| **Tesseract OCR** *(optional)* | Image text extraction (`winget install UB-Mannheim.TesseractOCR`) |
| **Node 22.23.4+ and Chrome-family browser** *(optional)* | Full REA backend (`rea-agents`); a native fallback works without it |
| **pystray** *(optional)* | System tray launcher |

> Users do **not** need Node.js to run the Web Command Deck — the built bundle ships in `web/dist/`.

---

## Quick start

### 1. Start a model provider

Local-first with Ollama:

```powershell
ollama serve
ollama pull gemma4:e2b
```

You can also use LM Studio, OpenRouter or OpenAI — pick the provider on first launch or with `/provider`.

### 2. Clone and run the one-command installer

**Windows (PowerShell):**

```powershell
git clone https://github.com/rounakagrawal7/GridSetup.git
cd GridSetup
powershell -ExecutionPolicy Bypass -File .\install_grid.ps1
```

**Linux / macOS:**

```sh
git clone https://github.com/rounakagrawal7/GridSetup.git
cd GridSetup
./install_grid.sh
```

The installer creates `.venv`, installs dependencies, creates `config.json`, and installs a per-user `grid` command plus shortcuts. Add `-NoLaunch` / `--no-launch` if you only want setup.

### 2b. Standalone Windows installer (no Python required)

When an installer asset is attached to a [GitHub Release](https://github.com/rounakagrawal7/GridSetup/releases) (the Release workflow builds `GRID-Setup-<version>.exe` on `v*` tags and can be run manually from the Actions tab), download it, run it and open **GRID** from the Start Menu/Desktop shortcut. The installer is per-user (no admin) into `%LOCALAPPDATA%\GRID\app`, bundles a private Python runtime, the Compose Desktop `GRID.exe`, `web/dist`, skills, the latest memory modules and docs plus an uninstaller, and preserves local config/memory on update. Optional tray-at-sign-in and background-Life checkboxes are **off by default**.

```powershell
# Build locally (downloads embeddable Python + pip wheels, compiles bootstrapper with csc.exe)
python tools\build_installer.py --build-desktop
# Fast smoke build / installer self-extract check
python tools\build_installer.py --skip-runtime --skip-desktop --output dist\GRID-Setup-smoke.exe
dist\GRID-Setup-smoke.exe --extract-only $env:TEMP\grid-smoke
# Check / install updates from the CLI
.\grid_agent.py --check-update
.\grid_agent.py --update
```

`--version`, `--check-update` and `--update` flags are supported by `grid_agent.py`; the updater only trusts GitHub release hosts (or the configured `updates.api_url`) and verifies the release asset's SHA-256 digest when GitHub publishes one.

### 3. Launch

```powershell
.\grid.cmd
# or, after the launcher is installed:
grid
```

```sh
./grid.sh
```

On first launch choose your provider and model. From then on you land in the four-tab terminal workspace.

### Manual setup (no installer)

```powershell
# 1. Isolated environment
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt

# 2. Config
Copy-Item config.example.json config.json

# 3. Verify Python, imports, config, Ollama, model and tools
.\.venv\Scripts\python.exe grid_agent.py --check

# 4. Launch TUI
.\.venv\Scripts\python.exe grid_tui.py
```

On Linux/macOS use `.venv/bin/python` and `.venv/bin/pip`.

### Useful host flags

| Flag | What it does |
|---|---|
| `--check` | Verify Python, imports, config, Ollama, model and tool registry; exits without starting anything |
| `--no-input` | Use `config.json` without prompting for backend/model |
| `--no-banner` | Skip the Matrix intro banner |
| `--install-missing` | Install optional Python packages (RTL-SDR, MiniGrid, UPnP, MarkItDown, etc.) |
| `--api` | Run the AG-UI HTTP/SSE host (needed for Web/Desktop/Android clients) |
| `--resident` | Run always-on GRID Life resident |
| `--autopilot [goal]` | Classic foreground autopilot |
| `--connect [url]` | TUI attaches to a running host instead of opening DuckDB |
| `--version` | Print the GRID version and exit |
| `--check-update` | Check GitHub Releases for a newer GRID installer and exit |
| `--update` | Check, download and start the latest GRID installer |

**Troubleshooting**

- If the model claims it has no tools, make sure Ollama is running and the model supports at least a 16k context (`GRID sets num_ctx=16384`).
- Switch models in TUI with `/model` or `/model <name>`; a unique substring works (`/model 12b`).
- If startup fails with `Cannot open grid_data.duckdb ... used by another process`, another client owns the database. Close it or use `--connect`.
- The default stream timeout is 900 seconds (`stream_timeout_seconds`); local reasoning is off by default (`"think": true` enables it).

### Launchers, editable install and portable bundle

```powershell
# Per-user `grid` command + Desktop/Start Menu shortcuts
powershell -ExecutionPolicy Bypass -File .\install_launchers.ps1
# Remove later with .\uninstall_launchers.ps1
```

```sh
./install_launchers.sh    # ~/.local/bin + desktop entry
```

```powershell
# Editable Python install: exposes grid, grid-tui, grid-agent
.\.venv\Scripts\pip.exe install -e .

# Portable source bundle for sharing without local state
.\.venv\Scripts\python.exe tools\build_bundle.py
# → dist/GRID-3.2.0.zip (tracked files only; no config/refs/run/logs)
```

---

## Clients

### Terminal workspace (TUI)

`grid_tui.py` is a four-tab Textual workspace backed by the same runtime as the classic CLI.

```powershell
.\grid.cmd
# or
.\.venv\Scripts\python.exe grid_tui.py
```

| Tab | What it does |
|---|---|
| **Chat** | Streaming replies, tool activity, modal approvals, memory persistence, Markdown tables, attachments |
| **Life** | Start / Pause / Resume / Stop, Wake once, live feed, status, goals and diary |
| **DNA** | Rooms and transcripts, gap forms, Level 2 proposals with Approve / Reject / Request changes and diffs |
| **Tools** | Searchable registry browser, per-tool input, direct execution through the permission policy |

**Keyboard and commands**

| Key / command | Action |
|---|---|
| `Enter` | Send chat message |
| `Ctrl+P` | Filterable command palette |
| `Ctrl+1..4` | Switch Chat / Life / DNA / Tools |
| `Ctrl+B` | Toggle activity rail |
| `Ctrl+T` | Light / dark theme |
| `F1` | Help |
| `Ctrl+C` | Cancel run, stop Life, or quit when idle |
| `/chat`, `/life`, `/dna`, `/tools` | Switch tabs (Life/DNA have subcommands) |
| `/provider`, `/model` | Change provider / model |
| `/memory`, `/ref`, `/security`, `/subagents`, `/browser`, `/voice`, `/pair` | Local runtime commands |
| `/host start\|stop\|status` | In-process API host |
| `/cwd`, `/cd <dir>` | Show / change working directory |
| `/attach <path>` | Attach a text or image file to the next message |
| `/copy`, `/copy prompt` | Copy last response / last question |
| `/host` / `--connect` | Attach to a running host (threads, approvals, Life, DNA, model switching) |

- Type `/` for completion; **Tab** accepts, **Up/Down** walks history, subcommands complete too (`/life start`, `/provider ollama`).
- `--connect` defaults to `http://127.0.0.1:8771` and reads `run/api_token`. Use `--connect http://host:8771 --token <token>` for remote hosts.
- In host mode: `/threads`, `/thread <id>`, `/new` share threads with Desktop and Android.
- Local mode has full command parity — `/social`, `/ctf`, `/rea`, `/jobs`, `/persona`, `/pb` and more work without `--api`.
- `/host start` serves clients from inside the TUI without a second process.

---

### Web Command Deck

The Web Command Deck is a React + TypeScript + Vite UI served same-origin by `grid_api.py`.

```powershell
# Start the host
.\.venv\Scripts\python.exe grid_agent.py --api --no-input
```

Open **http://127.0.0.1:8771/**.

**Sign in:** enter the 6-digit pairing code from **Pair phone** in the desktop app, `/pair` on the host, or `.\pair.ps1`. Codes are valid for 15 minutes. The host exchanges the code for an `HttpOnly`, `SameSite=Strict` session cookie — the long-lived host token never enters browser storage. State-changing cookie requests validate the `Origin` header.

**What is inside**

- **Animated 3D avatar** — rigged 23-bone character, 116 skinned meshes, six looping state clips (`Idle`, `Thinking`, `Tool`, `Approval`, `Speaking`, `Error`) generated with local Kimodo text-to-motion, retargeted to the GRID rig and loop-blended, Meshopt-compressed to ~0.92 MB. The deck shows a half-body hero; **Fullscreen Core** (`F`, **Core**, or click the avatar) shows the full body on a reactor dais with live telemetry and an integrated chat console. The plasma orb remains for login/fallback.
- **Animation preview** — click the **Play** icon in the deck or **Preview anim** in fullscreen to cycle live → Idle → Thinking → Tool → Approval → Speaking → Error without sending a prompt.
- **Streaming chat** — Markdown, threads/replay, approval cards, `grid.ui` cards, artifacts, tool dock with quick runner, slash command palette, stop-run, token/latency chips.
- **Model & provider routing** — the sidebar **Provider // Switch** button and clickable deck brain chip open the **Model & provider** modal:
  - lists Ollama, LM Studio, OpenRouter and OpenAI with availability and key status (`ACTIVE`, `READY`, `KEY SAVED`, `KEY MISSING`, `UNAVAILABLE`);
  - edits base URL, accepts a cloud API key in a masked field (stored only on the host), loads and filters models;
  - switches provider via `POST /api/v1/provider`, or model within the current provider via `POST /api/v1/model`.
- **Workspaces** — topbar/sidebar tabs for **Chat**, **Life**, **DNA**, **Canvas**, **Memory** and **Settings** (persisted locally; `/life`, `/dna`, `/canvas`, `/memory` and `/settings` in chat jump directly):
  - **Life:** Start with optional focus, Pause/Resume, Stop, 2.5s live activity feed, Status / Goals / Diary tabs.
  - **DNA:** room create/archive/restore/delete, live SSE transcript with polling fallback, Send / Ask GRID, Record gap form, Propose skill form, proposal cards with Approve / Reject / Request changes, expandable files/preview/test output and colored diffs, generations history.
  - **Canvas:** host-persisted board (`run/canvas.json`) with pan/zoom/fit/reset, draggable colored cards, sticky notes with inline editing, and a **Pin from host** panel for threads (with **Open thread**), current-session artifacts, REA reports, DNA generations, subagent runs and memory refs; autosaves with a save indicator, supports deletion with confirmation and keyboard remove.
  - **Memory browser:** Profile / Atoms / Scenarios / Refs / Tombstones tabs with counts; hybrid keyword + semantic search with score bars and provenance chips; add durable profile facts; edit atoms in place; forget any item with an inline confirmation and tombstone; filter the stored memory.
  - **Settings:** Host / Brain / Voice quick cards (buttons open the provider and voice modals; includes dictation availability); Safe mode vs Trusted local security presets with confirmation before opening egress/shell; live Docker/sandbox status; network allow/deny rule editor with pattern filtering and remove buttons; write-only API key management with set/clear status (secrets never echoed back); local data and privacy summary.
- **Attachments and media in chat** — attach up to 5 files via the paperclip, drag-and-drop onto the composer or paste. Text/code files are read in-browser and inlined into the prompt; images, video, audio and documents upload to `refs/uploads/` on the host and the prompt points GRID's tools (`analyze_image`, `video_analyze`, `document_read`) at the saved path. Chips show thumbnails/icons with remove buttons, and sent messages display attachment chips on the user bubble.
- **Microphone dictation / STT** — the composer mic button starts voice input:
  - **Host STT (preferred when installed):** records with `MediaRecorder`, sends audio to `POST /api/v1/stt/transcribe` on your host, and transcribes locally with `faster-whisper` or the `whisper` CLI. Temp audio is deleted after transcription; nothing goes to a cloud STT service.
  - **Browser dictation fallback:** Chrome/Edge `SpeechRecognition` streams live interim words into a dictation bar and appends final text to the composer.
  - Dictation status, engine label, errors and install hints appear inline above the composer; Settings shows current dictation availability.
- **Voice controls** — device browser speech synthesis by default with voice/gender/rate/auto-speak settings, plus optional host `/voice` mode.
- **Responsive** — workspace tabs collapse to icons on mobile; DNA rooms become a slide-over drawer; Canvas palette becomes a bottom sheet; Life cards stack vertically.

- **Voice mode + wake word** ? two pill toggles above the composer: **Voice mode** listens continuously, auto-sends what you say and speaks GRID's reply even when auto-speak is off; **Wake word** waits for a configurable phrase (default `Hey GRID`) before listening for one command. While active, a live panel shows the phase (wake/listening/thinking/speaking), transcript, waveform and wake-phrase field and pauses capture while GRID speaks. Uses browser `SpeechRecognition` when available and falls back to chunked host STT (`/api/v1/stt/status|transcribe`) when not. Settings ? Voice contains the same toggles and interface sound toggle.
- **GRID updates + messaging gateway + schedules** ? Settings cards for checking/downloading/installing GitHub Releases updates; configuring Telegram/Slack/Discord/webhook channels (write-only secrets, allowlists, enable toggles, test send); and creating/running/pausing/resuming/removing scheduled prompts with delivery channel/recipient selection. `/schedule` and `/gateway` are also slash commands.
- **Cinematic mode + sound effects** ? `Cinematic` topbar button (`C` in chat) opens a full-screen demo scene around the 3D avatar with live captions, waveform, telemetry and `Esc` exit. Optional WebAudio cues (muteable in Voice settings) cover send/reply/wake/cinematic/toggle; interface controls use smooth transitions and the avatar reacts to voice energy while speaking.
- **Live voice waveform + avatar reactions** ? composer voice panel and cinematic overlay render a live 32/54-bar waveform; avatar aura/animation speed/scale react to microphone or speaking energy; fullscreen Core adds particle/beam/ring energy.

**Web development**

```powershell
cd web
npm ci
npm run build   # outputs to web/dist (tracked; served by the host)
npm run dev     # optional Vite dev server proxying /api to 127.0.0.1:8771
```

Relevant config under `web` in `config.json`: `session_ttl_seconds` (default 12h), `cookie_secure` (true behind HTTPS), optional `dist_dir` / `GRID_WEB_DIST`.

---

### Desktop app

The Compose Desktop client is the canonical desktop surface and can start the Python host itself. GRID is launch-on-demand: closing the Desktop window stops the local host if Desktop started it (an externally started host is left untouched).

```powershell
cd clients
.\gradlew.bat :desktopApp:run
```

On a fresh start, if the API is offline, click **Start GRID host** → choose provider → set base URL / API key → **Load** models → pick a model → start. Or run the host yourself:

```powershell
# terminal 1
.\.venv\Scripts\python.exe grid_agent.py --api --no-input

# terminal 2
cd clients
.\gradlew.bat :desktopApp:run
```

**Features**

- **Embedded Web Command Deck:** open the web deck inside the desktop window from the sidebar/header **Command Deck** button, `/deck` / `/canvas`, or with `.\gradlew.bat :desktopApp:run --args="--deck"`. The desktop exchanges its local host bearer token for a web session cookie (`POST /api/v1/web/session` with bearer auth), injects it into the embedded JCEF browser and loads the Command Deck same-origin — no pairing code is consumed. Includes **Refresh**, **Open in browser** and **Native chat** actions. First use downloads and caches the JCEF runtime under `%LOCALAPPDATA%\GRID\kcef-bundle` (~300 MB) unless running on a JetBrains Runtime with bundled JCEF.
- **Modern messaging-style UI:** rounded gradient chat panel, compact right/left bubbles with asymmetric corners, GRID badge on assistant replies, welcome/empty state with quick actions, and a pill-shaped composer with circular attach/send buttons, focus glow, inline attachment chip, slash-command palette and keyboard hints.
- Chat with streaming replies, tool cards, approval cards, REA artifact cards and copy buttons.
- **Change provider** / **Change model** dialogs that rebuild the backend without restarting the host and persist to `config.json`.
- Light/dark theme shared with the other desktop surfaces.
- File attach (text or image), **Thinking…** activity row with elapsed time, Stop button and `+commands · edits · thoughts · reads · tools` summary.
- Session token meter, per-reply duration/tokens, visible scrollbars.
- **Tools** tab for searching and running the registry with host-side approval.
- **Life** workspace and **DNA Room** with proposal review and `@grid` / `@opencode` mentions.
- Persisted threads with replay; closing the window or `/exit` saves memory and stops the local host if Desktop started it (an externally started host stays running); `/shutdown` stops the host and closes.
- **Pair phone** button for Android pairing; `/deck` and `/canvas` jump to the embedded Command Deck.

Build details: Java 21, Gradle foojay toolchain resolver, Android SDK via `clients/local.properties`.

---

### Android companion

The Android app is a LAN companion to the same host.

```powershell
cd clients
.\gradlew.bat :androidApp:assembleDebug
adb install -r androidApp\build\outputs\apk\debug\androidApp-debug.apk
```

**Pairing**

1. Start the host so it listens on the LAN by setting `api.host` to `0.0.0.0` in `config.json`.
2. In the desktop app click **Pair phone** (or run `.\pair.ps1` / `/pair` on the host). You get a 6-digit code valid for 15 minutes.
3. Open GRID on the phone. It discovers the host via UDP broadcast on port **8772** (or probes `10.0.2.2` on the emulator). Select it, enter the code and tap **Pair**.
4. The host token is stored encrypted with an Android Keystore AES/GCM key. Pair only on a trusted LAN; the development build allows cleartext HTTP.

**Features**

- Streaming chat, tool cards, approvals, artifacts and `grid.ui` tables/key-value cards.
- Header shows provider/model; tap it to open **Model & provider**.
- History replay, copy for every message, full-conversation copy, thinking/activity line.
- Command autocomplete and host command execution.
- **Life** screen: Start/Pause/Resume/Stop, live feed, Status/Goals/Diary.
- **DNA** rooms: live messages, Send / Ask GRID, gap cards, Level 2 proposal Approve/Reject with details, and background review notifications (WorkManager).
- Text file attachments; refresh on app resume.
- Deliberately out of scope: tools registry management, host lifecycle, theme editor and shell/terminal controls.

---

### Classic terminal host

```powershell
.\.venv\Scripts\python.exe grid_agent.py
# or with config.json and no wizard:
.\.venv\Scripts\python.exe grid_agent.py --no-input --no-banner
```

Useful modes:

```powershell
# API host for Web / Desktop / Android
.\.venv\Scripts\python.exe grid_agent.py --api --no-input

# Always-on Life resident (no UI)
.\.venv\Scripts\python.exe grid_agent.py --no-input --resident

# Foreground autopilot with an optional focus
.\.venv\Scripts\python.exe grid_agent.py --no-input --autopilot "Map my home network"
```

`grid_agent.py` remains the classic terminal and host; the TUI and clients are front-ends over the same runtime.

---

## GRID Life

GRID Life is the persistent-agent layer: it keeps its own clock, goals and history between conversations, all stored locally in the same DuckDB database.

| Capability | What it does |
|---|---|
| **Identity** | A named persona with voice, values and boundaries (shared with `/persona`), stored locally |
| **Goals & commitments** | Self-directed goals, one-shot or ongoing, plus promises with due dates |
| **Heartbeat** | Wakes on a timer, works through goals, rests during quiet hours |
| **iLog & diary** | Every action is logged; GRID writes a first-person diary entry after goals |
| **Messages** | Questions and updates wait for you instead of disappearing |
| **Controls** | Desktop Life workspace, Android Life screen, Web Life workspace and TUI Life tab |
| **Autonomy policy** | Normal work runs without prompts; deletion, disk/format and shutdown still ask |
| **Resident mode** | Optional opt-in always-on background process + tray; off by default — GRID starts only when you open it |

**Commands (classic / TUI)**

| Command | Action |
|---|---|
| `/life` | Start autopilot (stays awake) |
| `/life <task>` | Start autopilot focused on a one-shot goal |
| `/life pause` / `/life resume` | Stop or resume autonomous work |
| `/life diary [n]` | Read GRID's diary entries |
| `/life status`, `/life goals`, `/life log`, `/life identity` | Inspect Life state |
| **Esc twice** | Return from foreground autopilot to manual chat |

**How a session behaves**

- `/life` greets you in the current persona, states what it is about to work on, reports each cycle, and checks in every few cycles.
- A `/life <task>` goal is one-shot: it completes only when the final answer is usable (`GOAL_STATUS: DONE`); incomplete attempts are retried, then paused after three failures.
- After each completed or paused goal GRID writes a diary entry and uses recent entries in later context.
- Context packs are bounded: profile, recent chat, tool catalog, Moltbook history, latest DNA messages, recent Life events and environment. Local-only context is omitted for cloud backends unless `life.allow_cloud_context` is `true`.
- Internal notes, diaries and Life-mode writes are kept under `refs/life/` (gitignored).

**Resident and autostart**

GRID does **not** start with Windows by default, and no installer or launcher script adds Startup shortcuts. Open Desktop, TUI or Web when you want it; closing Desktop stops the local host it started.

The always-on Life resident + system tray are strictly **opt-in** (they keep background processes running and may use CPU/GPU):

```powershell
pip install pystray
.\install_autostart.ps1    # OPTIONAL: adds "GRID Life" (resident) + "GRID Tray" login shortcuts
.\uninstall_autostart.ps1  # removes both shortcuts and stops this checkout's resident/tray processes
```

The resident exposes a loopback-only control surface on `127.0.0.1:8770`:

```powershell
curl http://127.0.0.1:8770/health
curl http://127.0.0.1:8770/status
```

`POST /handoff` asks it to release DuckDB to an interactive app; `POST /pause` and `POST /resume` map to `/life pause|resume`. Logs go to `logs/resident-YYYYMMDD.log`. The resident denies non-read tools unless you configure `permissions`.

**Key `life` config options** (`config.example.json`):

```json
"life": {
  "heartbeat_minutes": 30,
  "quiet_hours": ["22:00", "08:00"],
  "brief_time": "09:00",
  "max_actions_per_day": 0,
  "max_messages_per_day": 6,
  "allow_cloud_context": false,
  "resident_autostart": false,
  "compress_context": false
}
```

`max_actions_per_day: 0` means unlimited; a positive number throttles work and puts GRID to rest instead of stopping it. `life.allow_relationship_goals` / `max_relationship_goals_per_day` balance self-chosen goals.

---

## Layered memory

Memory works across sessions with zero new dependencies: DuckDB for structured memory, local files for the profile, transcript and offloaded outputs.

| Layer | What it holds | Where it lives |
|---|---|---|
| **L3 · User profile** | Durable facts and preferences about you | `grid_persona.md` |
| **User model** | Inferred traits by dimension (communication style, projects, context, tools, interests) with confidence + evidence counts | `refs/user_model.json` |
| **L2 · Scenarios** | Summaries of completed tasks | DuckDB `memory_scenarios` |
| **L1 · Atoms** | Standalone factual statements | DuckDB `memory_atoms` |
| **L0 · Transcript** | Raw conversation history | `memory.md` |
| **Transcript FTS5** | Searchable past turns + per-session summaries across CLI/TUI, host threads and gateway chats | `refs/transcript_index.db` (SQLite FTS5) |
| **Refs** | Full verbatim tool outputs (offloaded) | `refs/<id>.md` + SQLite FTS5 index |
| **Nudges** | Candidate durable facts from recent user turns awaiting accept/dismiss | `refs/memory_nudges.json` |

- **Profile first:** `grid_persona.md` is injected as the `USER PROFILE` block on every turn.
- **Automatic distillation:** every 5 turns GRID runs a local LLM pass over recent history to extract atoms, task scenarios and durable user facts (system specs, IPs and tool output are excluded from the profile). Turns from every client are recorded: classic CLI, local TUI, host API chat (`/api/v1/agent`, used by Desktop/Web/Android/host-connected TUI) and gateway messages all append to memory and advance the distillation counter.
- **`REMEMBER:` lines:** when the model spots a durable fact about you it can append `REMEMBER: <fact>`; the harness stores it and hides the line.
- **Relevant context only:** each turn injects the profile, the inferred user model, recalled memories relevant to the current request, matching past-session turns, pending nudges and recent history instead of a blind history dump.
- **Past-session search + summaries:** `refs/transcript_index.db` indexes user/assistant turns from `memory.md` and host threads; matching past turns are injected as `PAST SESSION MATCHES` and `/memory history <q>` searches them directly. `/memory summarize-session [id]` asks the model for a 2–4 sentence summary and stores it as a searchable summary row.
- **User model layer:** durable facts are grouped into dimensions with confidence and evidence counts; repeats raise confidence, forgetting/clearing the profile updates the model, and the compact block is injected as `USER MODEL` so GRID adapts its style over time.
- **Memory nudges & consolidation:** user turns that look like durable preferences/facts ("I prefer…", "I'm building…", "my name is…") queue nudges that the agent can surface and you can accept or dismiss; `/memory consolidate` merges duplicate/near-duplicate atoms and scenarios and marks merged provenance.
- **Context breakdown:** each model call records estimated tokens by category (system prompt, profile, user model, recalled memory, past sessions, nudges, recent history, user input, tool results) against the local context window; `/memory context` prints it and the host emits it in the `grid.stats` chat event's `context` field, including whether optional Headroom compression ran and how many tokens it saved. The Web Command Deck (and the Desktop app that embeds it) renders this live: a **CONTEXT** card in Mission feed with a usage bar, stacked category chart, legend and compression line, plus a compact `CTX n% · used/limit` chip in the composer bar. The Memory workspace includes **User model** and **Nudges** tabs with confidence bars, evidence counts and one-click **Save to profile** / **Dismiss** buttons.
- **Provenance and tombstones:** every atom, scenario, ref and profile fact records its origin (`memory_provenance`). Forgetting writes a tombstone (`memory_tombstones`), removes the embedding and blocks distillation/backfill from recreating it. Editing an atom updates provenance and clears its embedding.
- **Hybrid recall:** semantic + keyword scoring (`memory_embeddings`), with Ollama `nomic-embed-text` auto-detected and a deterministic offline hash fallback.
- **Tool-output offload:** verbose results (>800 chars) are stored whole in `refs/`; the model sees a short preview + reference id and pulls the full output on demand.

**Memory commands and tools**

| Command / tool | Purpose |
|---|---|
| `/memory` | Memory stats (atoms / scenarios / refs / profile / tombstones / embeddings) |
| `/memory list`, `/memory profile`, `/memory search <q>`, `/memory <q>` | Inspect, show profile, or recall |
| `/memory history <q>`, `/memory sessions`, `/memory summarize-session [id]` | Search past conversation turns, list indexed sessions, summarize and index a session |
| `/memory usermodel`, `/memory nudges`, `/memory nudge accept|dismiss <id>` | Show the inferred user model; review and resolve memory nudges |
| `/memory consolidate`, `/memory context` | Merge duplicate atoms/scenarios; show the context token breakdown and compression state |
| `/memory add <fact>`, `remember that ...`, `forget that ...` | Save or forget durable facts |
| `/memory edit <atom_id> <new text>`, `/memory forget-item <layer> <id>` | Edit or tombstone items |
| `/memory tombstones`, `/memory build-profile`, `/memory clear`, `/memory clear-profile` | Governance and maintenance |
| `/ref <id>`, `/ref search <query>` | Read or search offloaded outputs |
| `memory_recall`, `memory_status`, `ref_read`, `ref_search` | Tools for the same memory layer |

The profile refuses credentials, API keys, passwords and secrets. Configuration lives under `memory.semantic`:

```json
"memory": {
  "semantic": {
    "enabled": true,
    "provider": "auto",
    "model": "nomic-embed-text",
    "base_url": "http://localhost:11434",
    "dimensions": 256,
    "fallback": "hash",
    "keyword_weight": 0.45,
    "semantic_weight": 0.55,
    "top_k": 5
  }
}
```

The API exposes `GET /api/v1/memory` (items, counts, tombstones, `user_model`, pending `nudges`), `GET /api/v1/memory/search?q=...`, `POST /api/v1/memory/update` and `POST /api/v1/memory/forget`; the `grid.stats` chat event includes the estimated `context` breakdown and compression info.

---

## DNA evolution

**DNA rooms** connect you, GRID and OpenCode. GRID can evolve its own skills, but only with your approval.

### Level 1 — conversation

- Shared rooms with live SSE transcripts (Desktop, Android, Web, TUI) and `@grid` / `@opencode` mentions.
- **Ask GRID** runs on the host; leaving the room does not cancel the reply.
- **Wake OpenCode** by mentioning `@opencode` in a message. The host starts a headless OpenCode reply using the dedicated `dna` agent (`.opencode/agents/dna.md`); 15s cooldown and 10 wakes/hour per room. Set `dna.opencode_model` to a model your account can use, or disable with `"dna": {"wake": false}`.
- Each room has turn and token budgets (`dna.max_turns_per_room`, `dna.token_budget_per_room`), a Stop button, archive/restore/delete, and a generations timeline.

### Level 2 — skill adoption

1. **Request a skill** from a DNA room (`@opencode propose a skill for ...`, web **Propose skill**, TUI palette, or `dna_cli.py propose`).
2. **OpenCode builds** a staged package under `refs/dna/staging/<proposal-id>/` using the dedicated `dna-builder` agent. It cannot touch GRID core.
3. **GRID validates** the package, runs its tests and posts a proposal card. On validation failure the builder gets one repair pass with the errors and test output. **Details** shows the file list, `SKILL.md` preview, test output, validation errors and an on-demand colored diff.
4. **You decide** — Approve, Reject, or Request changes with reviewer notes. Approval applies the skill under `skills/`, verifies files/hashes and the registry, writes `refs/dna/generations/<n>/genome.json` and increments the room generation. Rejection leaves it unapplied and records the decision. Request changes leaves it staged.

**Capability gaps** close the loop: record one with `dna_cli.py gap --task ... --expected ... --actual ... --suggested-help ...` or automatically when a goal keeps pausing. OpenCode receives the structured gap and can reply or propose a skill. Budgets: `dna.auto_gaps`, `gap_per_hour`, `gap_per_day`, `gap_cooldown_seconds`.

**Safety:** `run/dna_token` is scoped to `/api/v1/dna/*` and used by OpenCode and `dna_cli.py`; the main token still works for desktop/phone/CLI. Procedure skills are documentation-only; tool skills are Python (`def run(input: str) -> str`), stdlib-only, no network/subprocess/writes and must ship tests. Level 3 core-code evolution is intentionally out of scope.

**DNA CLI**

```powershell
python dna_cli.py rooms --include-archived
python dna_cli.py create --title "GRID x OpenCode"
python dna_cli.py send --room dna-xxxxxxxx --from opencode --content "hello"
python dna_cli.py ask --room dna-xxxxxxxx --prompt "GRID, summarize this room"
python dna_cli.py propose --room dna-xxxxxxxx --request "a skill that ..."
python dna_cli.py diff --proposal prop-xxxxxxxxxxxx
python dna_cli.py approve --proposal prop-xxxxxxxxxxxx
python dna_cli.py reject --proposal prop-xxxxxxxxxxxx
python dna_cli.py request-changes --proposal prop-xxxxxxxxxxxx --notes "add an error-path test"
python dna_cli.py generations
python dna_cli.py archive --room dna-xxxxxxxx
python dna_cli.py delete --room dna-xxxxxxxx --yes
python dna_cli.py read --room dna-xxxxxxxx
```

`dna_cli.py` reads `run/dna_token` first, then `run/api_token`; `GRID_DNA_TOKEN` overrides both. Room data lives under `refs/dna/rooms/<id>/`. See [ADR-0003](docs/ADR-0003-dna-evolution.md).

---

## Capabilities

A default checkout exposes **89 tools across 16 capability groups**, all reachable conversationally and from the Tools tab / tool dock.

| Area | Highlights |
|---|---|
| **OSINT** | Domain/IP/email/phone/username intelligence, dorking, webcam/CCTV search, breach checks |
| **Network recon** | Ping, DNS, netstat, Nmap scanning, netcat suite (listener/client/scan/proxy/transfer/chat) |
| **Authorized REA** | Passive teardown of owned/authorized web targets: DOM, screenshot, network requests, API strings, headers, cookies, redacted secrets; never exploits or calls discovered APIs |
| **SDR / HAM radio** | Radio-Browser, KiwiSDR, RTL-SDR receivers |
| **Satellite & flight** | ISS position, passes, TLE catalog, live flight tracking |
| **Microcontroller IoT** | ESP32, Arduino and LoRa serial/TCP work, PlatformIO builds |
| **Computer vision** | OCR, face detection/comparison, camera-stream validation, video forensics |
| **Computer use** | Mouse, keyboard, screenshots and typing |
| **Documents** | PDF, DOCX, XLSX, PPTX, HTML, CSV, JSON and text → Markdown/text (MarkItDown optional; 20 MB / 16k char limits; local files only) |
| **Data & code** | pandas/numpy/matplotlib analysis, Python execution, DuckDB SQL and analytics |
| **Browser automation** | Playwright-backed headless browser with persistent session, tabs, click/fill/select/press/wait, screenshots and PDF |
| **Communication** | Telegram Bot API (send + long polling), SMTP email, Moltbook social agent |
| **Productivity** | Google Calendar, Google Sheets and Excel |
| **Skills & agents** | Agent Skills (`SKILL.md`), MCP client/server, subagents, DNA evolution |
| **Voice** | Local host TTS (Windows SAPI, macOS `say`, Linux `espeak-ng`) + browser TTS in web |
| **Database** | DuckDB primary store, optional PocketBase mirror/admin UI |
| **Labs & extras** | Offline CTF range (`/ctf`), GRADDR open-world game (`grid_game.py`) + MiniGrid bridge, weather, system info |

**Optional tools**

| Tool | Install | Notes |
|---|---|---|
| `sherlock_scan` | `pip install sherlock-project` | Username search across public sites |
| `nuclei_scan` | Nuclei binary on PATH | Requires input prefixed with `authorized`; dangerous, always asks |
| `rea` | Node 22.23.4+ and Chrome-family browser (`rea-agents`) | Full passive teardown backend; native fallback without Node |
| `browser` | `pip install playwright` | System Chrome/Edge is auto-detected |
| `pio_build` | `pip install platformio` | ESP32/Arduino build; asks because build scripts are code |
| `pystray` | `pip install pystray` | System tray host |

`--install-missing` installs optional Python packages; Nuclei remains a separate binary.

**Moltbook social agent (optional)**

```text
/social register <username>     # register persona on Moltbook
/social status                  # check status / verify challenge if needed
/social verify <code> <answer>  # manual CAPTCHA-style verification
/social auto                    # one full autonomous cycle
/social auto-daemon on|off      # background cycle (~30 min)
/social summary | analyze | trend | history
```

Every reply, comment and post is secret-scanned and API keys live in gitignored `moltbook_agents.json`. Rate-limit caps pause writes instead of hammering.

---

## Providers and models

| Provider | Transport | Auth | Default URL |
|---|---|---|---|
| **Ollama** | Local HTTP | none | `http://localhost:11434` |
| **LM Studio** | Local OpenAI-compatible | none | `http://localhost:1234/v1` |
| **OpenRouter** | HTTPS | API key required | `https://openrouter.ai/api/v1` |
| **OpenAI** | HTTPS | API key required | `https://api.openai.com/v1` |

Switching provider rebuilds the backend without restarting the host and persists to `config.json`. Switching model stays on the current provider.

| Client | Switch provider / model |
|---|---|
| **TUI** | `/provider` picker, `/model` or `/model <name>`; works against a connected host too |
| **Desktop** | **Change provider** (base URL, API key, Load models) and **Change model** in the sidebar |
| **Android** | Tap the header model/provider line to open **Model & provider** |
| **Web** | Sidebar **Provider // Switch** button or clickable deck brain chip → **Model & provider** modal |
| **Classic CLI** | `/provider`, `/model`, `/apikey` |

`POST /api/v1/provider` accepts `provider`, `model`, optional `base_url` and `api_key`. `POST /api/v1/provider/models` lists models without switching. Cloud API keys are written to `config.json` (gitignored) on the host and never exposed to browser storage.

---

## Security and privacy

GRID is built to be safe by default for a local-first agent.

- **Safe-by-default network allowlist** — `security.network.mode` defaults to `allowlist` with built-in service hosts allowed. `open` and `deny` modes, suffix patterns (`*.example.com`), CIDR and deny overrides are supported. `web_fetch`, `web_search`, `http_request`, URL-backed `data_analyze`, OSINT and REA enforce it (OSINT targets and authorized REA hosts are temporarily allowed per operation).
- **Fail-closed shell sandbox** — `security.sandbox.mode` defaults to `auto`: Docker runs shell commands with a workspace mount, CPU/memory/PID limits, `--cap-drop ALL`, `no-new-privileges` and `--network none`. Without Docker, commands fail closed. `host` is the explicit trusted-local override.
- **Permission modes** — `ask` (default: read-only runs; sensitive, local-write, external, hardware and dangerous tools ask), `auto` (normal work runs; sensitive/dangerous ask), `read_only` (only read-only tools). Use `auto_approve` / `deny` lists per tool.
- **One-click policy** — Desktop Tools tab has **Trusted local** / **Safe mode**; Android has a Security dialog; `POST /api/v1/security/preset` and `/security safe|trusted_local` set the same presets.
- **Approval gates** — dangerous tools emit an approval card in TUI/Desktop/Web/Android; approvals are explicit and session-scoped where applicable.
- **Audit log** — tool calls are appended to `logs/audit.jsonl` with redacted, truncated input/output previews. `GRID_AUDIT=off` disables it.
- **Scoped DNA token** — OpenCode and `dna_cli.py` use `run/dna_token`, which only reaches `/api/v1/dna/*`.
- **Web session security** — pairing code → `HttpOnly`, `SameSite=Strict` cookie; host token never in browser storage; `Origin` checks on state-changing cookie requests; strict CSP (with `'wasm-unsafe-eval'` only for the bundled Meshopt decoder); `.glb` served as `model/gltf-binary`.
- **REA authorization** — targets must be explicit `rea authorized <url>`, added via `/rea authorize`, or private/lab hosts (`localhost`, `*.local`, `*.test`, RFC1918); everything else is refused before any request. REA is passive only.
- **Cloud context boundaries** — local context packs (profile, recent chat, tool logs) are omitted for cloud backends unless `life.allow_cloud_context: true`.
- **Social write guard** — Moltbook posts/replies are scanned for credentials and blocked if they look like secrets; agent API keys live in gitignored `moltbook_agents.json`.
- **Explicit microphone use only** — the mic records only after you click it. Host STT keeps audio local, writes a temporary file, and deletes it after transcription; browser dictation uses the browser's speech recognition (which may use the browser vendor's speech service). Uploaded attachments are sanitized (`refs/uploads/`, max 15 MB) and never executed.
- **Canvas and uploads are authenticated** — `/api/v1/canvas`, `/api/v1/uploads` and `/api/v1/stt/*` require the same session cookie or bearer token and Origin checks as every other host route.
- **Secrets stay out of git** — `config.json`, `run/`, `logs/`, `refs/`, `opencode.jsonc`, `clients/local.properties`, `memory.md`, `grid_persona.md` and DuckDB files are gitignored. `python tools/check_secrets.py` scans tracked files and runs in CI.

If a real key was ever pasted into a tracked file, **rotate it first** — removing it from the current tree is not enough to remove it from git history.

---

## Automation: subagents, browser, voice, skills and MCP

### Subagents

Bounded local workers delegated through the `subagent` tool. Each run starts with fresh context, receives only its role's tool allowlist, and returns only its final summary.

| Role | Tools | Use |
|---|---|---|
| `researcher` | web search/fetch, HTTP, OSINT, YouTube, weather, refs, memory recall | Gather and cite evidence |
| `coder` | workspace read/write, directory/search, `run_command`, `run_code`, data analysis | Inspect, edit and verify code |
| `reviewer` | read-only files, documents, data analysis, memory refs | Review code, data or plans |
| `planner` | none | Break a task into an ordered plan |
| `general` | research + read + coding allowlists | General delegated work |

Command form: `subagent <role> | <task>`, e.g. `subagent researcher | compare three sources on X`. Manage with `/subagents`, `/subagents roles`, `/subagents history`, `/subagents run <role> | <task>`. Runs are stored in DuckDB `subagent_runs`. Nested subagents are blocked by `max_depth`; limits live under `subagents` in `config.json`.

### Browser automation

Optional Playwright-backed tool (`pip install playwright`; system Chrome/Edge is auto-detected). A persistent session runs in a dedicated worker thread and exposes `open`, `text`, `html`, `links`, `click`, `fill`, `select`, `press`, `wait`, tabs, `screenshot` and `pdf`. Every request follows the network allowlist; `screenshot`/`pdf` emit artifacts. Use `/browser ...` or the tool directly.

### Voice and TTS

| Platform | Engine | Notes |
|---|---|---|
| Windows | `sapi` | Built-in `System.Speech` (no install) |
| macOS | `say` | Built-in |
| Linux | `espeak-ng` / `espeak` | Install if missing |

`/voice status|voices|speak <text>|save [path]|stop|auto on|off|gender male|female|any|set <voice>` controls local playback, WAV/AIFF artifacts, voice selection and auto-speak. `voice.auto_speak` defaults to off; browser TTS is used in the Web Command Deck by default with optional host `/voice` mode.

**Speech-to-text / dictation (web).** Click the mic button in the web composer to dictate into the prompt. GRID checks the host first:

```powershell
# Optional local host STT (audio never leaves this machine)
.\.venv\Scripts\pip.exe install faster-whisper
# or install the OpenAI whisper CLI on PATH
```

When host STT is available, the web app records a short clip and posts it to `POST /api/v1/stt/transcribe`; the host runs `faster-whisper` (default model `base`, CPU `int8`) or `whisper` and returns the transcript. Otherwise Chrome/Edge use built-in browser speech recognition with live interim results. `GET /api/v1/stt/status` reports availability and backend.

```json
"stt": {
  "enabled": true,
  "engine": "auto",
  "model": "base",
  "language": "",
  "timeout_seconds": 300
}
```

Set `engine` to `faster_whisper`, `whisper_cli`, `off`, or `auto`; `GRID_STT_DEVICE` / `GRID_STT_COMPUTE_TYPE` override the faster-whisper device and quantization. Voice mode and wake word are opt-in (off by default); while enabled they use browser speech recognition or local host-STT chunked fallback. PSTN voice calls are not supported.

### Agent Skills (`SKILL.md`)

GRID supports the Agent Skills standard. Only skill names and descriptions load into the prompt; procedures load on demand via `skill_search`, `skill_load` and `skill_read`. Four MIT procedures ship in `skill_library/`: `daily-brief`, `osint-report`, `local-recon`, `skill-authoring`.

```powershell
python skill_cli.py import C:\path\to\skill   # → skill_library/external/<name>/ (gitignored)
python skill_cli.py list
python skill_cli.py validate
python skill_cli.py export <name> C:\path\to\export
```

GRID-only tool skills (`text_stats`, `goal_contract`) use underscores and ship as Python modules under `skills/`.

### MCP client and server

GRID is both an MCP client and a read-only MCP server.

```json
"mcp_servers": {
  "playwright": {
    "command": "npx",
    "args": ["@playwright/mcp@latest"],
    "enabled": true
  }
}
```

Tools: `mcp_servers`, `mcp_tools <server>`, `mcp_call <server> <tool> <json>`. `mcp_call` is treated as an external action and follows the permission policy.

Run GRID as a read-only MCP server for Claude Code, Codex, Cursor or OpenCode:

```powershell
python grid_mcp_server.py
```

It exposes system info, files, DNS, web, documents and skills — never `/life`, shell, writes, email, radio, satellite or hardware.

**Connect OpenCode:**

```powershell
.\install_opencode_mcp.ps1
opencode mcp list      # ✓ grid connected
```

### Context compression (optional)

Headroom support compresses only non-system history/tool messages; system prompt and tool names stay intact:

```json
"life": { "compress_context": true }
```

Install with `pip install headroom-ai` and measure with `python evals/run_evals.py` before keeping it on.

---

## Local API and integrations

```powershell
.\.venv\Scripts\python.exe grid_agent.py --api --no-input
```

Default bind: `127.0.0.1:8771`. Every authenticated request uses `Authorization: Bearer <token>` from `run/api_token` (gitignored). `--api` asks a running resident to hand over DuckDB.

| Area | Endpoints |
|---|---|
| **Health / models / providers** | `GET /api/v1/health`, `GET/POST /api/v1/model`, `GET/POST /api/v1/provider`, `POST /api/v1/provider/models` |
| **Chat** | `POST /api/v1/agent` (`RunAgentInput` → SSE stream), `POST /api/v1/approvals/<id>`, `POST /api/v1/command` |
| **Threads** | `GET /api/v1/threads`, `GET /api/v1/threads/<id>`, `POST /api/v1/threads/clear` |
| **Tools & UI** | `GET /api/v1/tools`, `POST /api/v1/tools/run`, `GET /api/v1/ui/catalog`, `POST /api/v1/ui/action` |
| **Subagents / browser / voice** | `GET /api/v1/subagents`, `GET /api/v1/browser`, `GET /api/v1/voice`, `GET /api/v1/stt/status`, `POST /api/v1/stt/transcribe` |
| **Canvas / uploads** | `GET/POST /api/v1/canvas`, `POST /api/v1/uploads` (attachments/media, base64 JSON, max 15 MB) |
| **Memory** | `GET /api/v1/memory`, `GET /api/v1/memory/search?q=...`, `POST /api/v1/memory/add`, `POST /api/v1/memory/update`, `POST /api/v1/memory/forget` |
| **Life** | `GET /api/v1/life/status`, `POST /api/v1/life/start`, `/pause`, `/resume`, `/stop` |
| **DNA** | `/api/v1/dna/rooms` (list/create), `/rooms/<id>` (+ `/events` SSE, `/messages`, `/ask`, `/gap`, `/propose`, `/stop`, `/archive`, `/unarchive`, `/delete`), `/proposals/<id>/diff`, `/proposals/<id>/approve|reject|request-changes`, `/api/v1/dna/generations` |
| **Pairing & web session** | `POST /api/v1/pair` (redeem code), `GET /api/v1/pair/code`, `POST /api/v1/pair/rotate`, `POST /api/v1/web/session`, `POST /api/v1/web/logout`, `GET /` + `/assets/*` (web client), `GET /models/grid_avatar.glb` |
| **Security & reports** | `GET /api/v1/security`, `POST /api/v1/security/preset`, `POST /api/v1/security/network` (allow/deny/remove), `GET /api/v1/apikeys`, `POST /api/v1/apikey`, `GET /api/v1/rea/reports`, `/reports/<id>`, `/reports/<id>/screenshot` |
| **Messaging gateway** | `GET /api/v1/gateway`, `POST /api/v1/gateway/send`, `POST /api/v1/gateway/channel` (write-only secrets), `POST /api/v1/gateway/inbound/<channel>` (callback auth via `X-Grid-Gateway-Secret` or Slack verification token, no bearer required) |
| **Scheduled delivery** | `GET/POST /api/v1/schedules`, `POST /api/v1/schedules/<id>/run|pause|resume|remove` |
| **Updates** | `GET /api/v1/update/status`, `POST /api/v1/update/check`, `POST /api/v1/update/download`, `POST /api/v1/update/install` |
| **Host** | `POST /api/v1/shutdown` |

The AG-UI 1.0 stream follows `RUN_STARTED`, `STEP_STARTED`, `TEXT_MESSAGE_*`, `TOOL_CALL_*`, `ACTIVITY_*`, `CUSTOM`, `STEP_FINISHED`, `RUN_FINISHED`. Dangerous tools emit `CUSTOM grid.approval_required` and wait for the approval endpoint; REA results emit `CUSTOM grid.artifact`; tool surfaces emit `CUSTOM grid.ui` component trees (never HTML/JS) with a plain-text fallback.

**LAN discovery:** a host on a LAN interface answers `GRID_DISCOVER` UDP broadcasts on port **8772**; Android derives the host URL from the packet source plus advertised port.

```json
"api": {
  "host": "127.0.0.1",
  "port": 8771,
  "token_file": "run/api_token",
  "threads_file": "run/api_threads.json"
}
```

For phone access set `"host": "0.0.0.0"` and pair only on a trusted LAN.

**Server-driven UI (`grid.ui`)** — tool results and REA findings render as native cards, tables, key/value grids, charts, forms and artifacts in Desktop/Android/Web/TUI, using the locked catalog `markdown · table · keyValue · card · button · form · select · approval · artifact · chart`. Every surface carries a fallback string; unknown components degrade to text.

---

## GRID vs Hermes vs OpenClaw

Last checked: **December 18, 2026**. Hermes Agent is at [v1.0.7](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.7) (Dec 17, after the v1.0.5/v1.0.6 patches) and OpenClaw is at [v2026.12.15](https://github.com/openclaw/openclaw/releases/tag/v2026.12.15) (Dec 18; [v2026.12.18-beta.1](https://github.com/openclaw/openclaw/releases/tag/v2026.12.18-beta.1) is in canary). All three projects move quickly; this is a point-in-time comparison of what each is built for. The detailed research note — including this week's deltas and a GitHub weekly/monthly scan of tools GRID could adopt — lives in [docs/ECOSYSTEM_RESEARCH_2026-12-18.md](docs/ECOSYSTEM_RESEARCH_2026-12-18.md).

**Deltas since December 16:** Hermes shipped v1.0.5–v1.0.7 (hundreds of PRs), adding named SSH machines as agent devices (`hermes machines`), plugins that call Nous Portal through a credentialed provider request, more media plugin entries (Kling 4.5 Preview, HappyWan reference audio, video end frames, camera controls), next-prompt ghost text in the Desktop composer, mobile push notifications on Hermes Cloud and crash-recovery notices. OpenClaw shipped v2026.12.13–v2026.12.15: iPhone Side Chat, mid-turn steering corrections for ACP agents, local model download from Settings (`llmman` or Ollama), subagent results and automation retries that survive Gateway restarts, trusted-agent worker-chat delegation with its own tool limits, unattended-run test reminders, context-window/diff breakdown on iPhone, plugin background work via a host utility model, and `openclaw security audit --fix`.

| Capability | **GRID v3** | **Hermes Agent v1.0.7** | **OpenClaw v2026.12.15** |
|---|---|---|---|
| **Primary focus** | Local-first **life + recon/field-ops** host with desktop, Android and web | Self-improving generalist for coding, knowledge work and servers | Messaging-first personal assistant and Gateway |
| **Persistent autonomy** | **GRID Life**: identity, goals, commitments, heartbeat, iLog, diary, waiting messages; Start/Pause/Resume/Stop in Desktop, Android, Web and TUI | Cron, gateway, subagents, background runs, start-at-login; SOUL.md/Bot Mode; Hermes Cloud machines; no dedicated life simulation/diary layer | Heartbeat, cron/automations (retry once after Gateway restart and announce which job produced a result), proactive sessions, idle compaction and automatic memory summaries; soul/personality files |
| **Memory** | Profile + user model + DuckDB atoms/scenarios/refs + provenance/tombstones + hybrid semantic recall + transcript FTS5 + LLM session summaries + nudges/consolidation + context breakdown + Life diary/iLog | Agent-curated memory with nudges, FTS5 session search with LLM summarization, Honcho dialectic user modeling, SQLite | Knowledge/Active Memory, embeddings, session/Gateway memory and compaction |
| **Skill evolution** | **DNA Level 2**: staged, tested, diffed, Request changes, human Approve/Reject, generation audit | **Strongest built-in learning loop** — auto-created and self-improving skills, agentskills.io compatible, 2,900+ plugin catalog entries; plugins can call Nous Portal | Skills, plugins and ClawHub; plugin background work and host utility model; no equivalent staged proposal/approval loop documented |
| **Subagents, delegation & automations** | 5 bounded roles (researcher/coder/reviewer/planner/general) stored in DuckDB; host scheduler with gateway delivery; no per-role model/provider, background resume or worker-chat delegation yet | Isolated subagents with per-role provider/model/limits in Desktop, resumable subagents, Python tool-RPC scripts, built-in cron | Background subagent results survive Gateway restart; trusted agents can start independent worker chats with their own tool limits; mid-turn steering corrections; automations retry and announce their job |
| **Remote execution & machines** | Python host on this PC + LAN Android + optional PocketBase; local Docker shell sandbox | Six terminal backends (local, Docker, SSH, Modal, Daytona, Vercel Sandbox) + plugin backends; `hermes machines` named SSH machines; Hermes Cloud machines | Gateway nodes/companion devices (voice, Canvas, camera, screen, device-local actions); Docker/Nix, Cloudflare/multiplayer deployments |
| **Approval / security** | Safe-by-default allowlist; fail-closed Docker shell sandbox; human approval for dangerous ops and DNA adoption; scoped `dna_token`; HttpOnly cookie + CSP web sessions | Command approval, authorization, container isolation, remote-execution approval; OS is the security boundary | Policy-as-code, pairing/roles, sandboxing available but not the default; `openclaw security audit --fix`; protected secrets' allowed hosts editable without re-entering; update/telemetry check on by default (opt-out) |
| **OSINT / network / REA** | Built-in OSINT, Nmap/DNS/netcat suite, authorized passive REA | Browser, web search, MCP/plugins; no dedicated recon suite | Deep Research with citations + browser; no dedicated recon suite |
| **SDR / satellite / IoT / vision** | Built-in Radio-Browser/KiwiSDR/RTL-SDR, ISS/passes/TLE, ESP32/Arduino/LoRa, OCR/faces/video forensics | Plugin/terminal/MCP only | Plugins/nodes only |
| **Computer use & voice** | Mouse/keyboard/screenshot; local host TTS + browser TTS; web dictation via local Whisper (`faster-whisper` / `whisper` CLI) or browser speech recognition; continuous voice mode + wake word, live waveform and cinematic Core; no PSTN voice calls | Desktop/Webapp, computer use, remote execution with approval; voice calls, dictation, live mic words/waveforms | Native apps, nodes (voice, Canvas, camera, screen), browser; Live Voice (AirPods press-to-mute on iPhone, Android Talk cues); voice notes TTS/STT |
| **Messaging** | Telegram, Slack, Discord + generic webhook gateway with scheduled delivery; email; Moltbook social agent | Telegram, Discord, Slack, WhatsApp, Signal, Email, Home Assistant and more; voice memo transcription; OpenClaw import | **20+ channels** — WhatsApp, Telegram, Slack, Discord, Google Chat, Signal, iMessage, Teams, Matrix, Feishu, …; shared/multiplayer chats |
| **LLM providers** | Ollama, LM Studio, OpenRouter, OpenAI with provider/base URL/key/model selection in every client | 300+ via Nous Portal/OpenRouter/OpenAI/custom endpoints and plugins; Inkling 2 Mini local-runtime option; Nous Portal Tool Gateway | Many hosted and local providers (Ollama, LM Studio, llama.cpp, vLLM, SGLang) + Claude/Codex harnesses; local model download from Settings (`llmman`/Ollama) |
| **Clients** | Classic CLI + TUI + Compose Desktop + Android + **Web Command Deck** (animated avatar, Life/DNA/Canvas/Memory/Settings workspaces, attachments, dictation, voice mode/wake word, updates, gateway/schedules, cinematic mode, provider modal) + AG-UI API | Redesigned Desktop (next-prompt ghost text, faster session switching, crash-recovery notice) + Webapp, CLI/TUI, messaging gateway, Hermes Cloud machines | Native macOS/iOS/Android/Windows/Linux apps (iPhone Side Chat, citations sheet, chat-info diffs/context breakdown) + Control UI + TUI + channels/nodes |
| **Deployment** | Python host, local-first Windows + LAN Android + same-origin web; standalone Windows installer (`GRID-Setup.exe`) + GitHub Releases auto-update; portable bundle | Self-updating desktop installers, MSIX/Microsoft Store, Docker, Hermes Cloud, Termux, Python/Node gateway, native Windows (Python 3.14/Node bootstrap) | Node Gateway + native apps + Docker/Nix + Cloudflare/multiplayer deployments |
| **Best fit** | One operator who wants a local life agent, field tools and governed evolution | An always-on generalist that learns skills and lives in chat apps | A chat-first personal/team assistant with a broad plugin ecosystem |

### Where GRID fits

- **Hermes** is the strongest **self-improving generalist** with the widest reach across machines: redesigned Desktop + Webapp, Hermes Cloud machines, named SSH machines, six terminal backends, resumable subagents with per-role models, a Tool Gateway subscription and a huge plugin catalog.
- **OpenClaw** is the strongest **messaging-first personal assistant**: Gateway, native apps on every major platform, 20+ channels, nodes, plugin SDK/ClawHub, iPhone Side Chat, restart-resilient subagents/automations and a large contributor community.
- **GRID** is the **local-first life and field-ops specialist**: persistent Life with a diary, a purpose-built OSINT/network/REA/SDR/satellite/IoT/vision stack, a human-approved DNA evolution loop, safe-by-default security, and four clients including an animated Web Command Deck. It is not trying to out-skill Hermes or out-message OpenClaw — it is trying to be the local agent that lives, works the field and grows only with your approval.

### What GRID still needs

- **Reach (channels + voice notes):** add WhatsApp, Signal, Teams and Matrix channels next to Telegram/Slack/Discord/webhook/email, preserve per-channel conversation continuity/threading, handle inbound voice-note transcription, and add an OpenClaw/Hermes config/persona/skill import path.
- **Remote execution:** named SSH machines and pluggable sandbox backends (SSH, serverless/cloud sandboxes) behind the existing approval gates, so GRID Life can run beyond this PC without losing local-first defaults.
- **Subagent + automation upgrades:** per-role provider/model/limits and custom roles, background/resumable subagent runs whose results survive a host restart, mid-turn steering/redirect, Python tool-RPC batch scripts, and scheduler retries with job-identified announcements after restarts.
- **Learning loop:** auto-draft DNA skill proposals from repeated capability gaps or complex tasks (adoption remains human-approved), surface skill usage/effectiveness suggestions, and support a plugin catalog + host utility model for plugin completions.
- **Memory polish:** deepen the user model beyond rule-based trait grouping with LLM-assisted synthesis, and add a session-summary browser to the Memory workspace (summaries and transcript FTS search already work via `/memory summarize-session` and `/memory history`).
- **Client polish:** push notifications to Android, crash-recovery notices, long-chat scroll stability, Side-Chat-style "ask about this thread without interrupting the run", in-chat file diffs and context breakdown, next-prompt suggestions, and richer Workspace Canvas interactions (connectors, grouping, export).
- **Providers and local runtimes:** more provider presets (Anthropic/Gemini/DeepSeek/Groq and OpenAI-compatible local servers), model pull/manage from Settings, optional low-VRAM local runtime, and an optional managed tool gateway (web search/image/TTS/browser via one subscription) that never weakens BYOK.
- **Security & ops:** a `security audit --fix`-style doctor, storage budgets/retention for refs/run history/trajectories, health diagnostics, and code-signed installer/notarization (unsigned per-user Windows installer + auto-update now ship).
- **Platforms and scale:** iOS client, native macOS/Linux desktop, Microsoft Store/winget packaging, PSTN voice calls, native multimodal image/audio understanding beyond host tool paths, lip-sync/blink avatar polish, real-model acceptance evals, and optional shared/multiplayer sessions later (single-operator local-first stays the default).

*Sources: official Hermes Agent and OpenClaw repositories, release notes and READMEs checked December 18, 2026; GitHub Trending weekly/monthly pages (see [docs/ECOSYSTEM_RESEARCH_2026-12-18.md](docs/ECOSYSTEM_RESEARCH_2026-12-18.md)).*

---

## Validation

```powershell
# Python suite
.\.venv\Scripts\python.exe -m unittest discover -s tests

# Routing evals (51 cases)
.\.venv\Scripts\python.exe evals\run_evals.py

# Secret scan
.\.venv\Scripts\python.exe tools\check_secrets.py

# Web client build + typecheck
cd web
npm ci
npm run build

# KMP clients
cd clients
.\gradlew.bat :shared:jvmTest :desktopApp:compileKotlin :androidApp:assembleDebug :androidApp:testDebugUnitTest
```

Current suite: **568 tests** (including 16 Playwright browser tests that auto-skip when Playwright/Chrome is unavailable), **19 Android tests**, **10 shared Kotlin tests**, **51/51 routing evals**, desktop compile, Android debug APK, and an Android emulator smoke test (Pixel 8, API 36) covering pairing-only setup, LAN discovery, activity counters, first-run setup, streaming chat, tool cards, command/subcommand autocomplete, server-command routing, thread reset/replay, model switching, copy buttons, full-chat copy, token meter and token persistence across restart.

CI runs on every push and pull request: a Windows job (web build, syntax checks, secret scan, Python tests, routing evals, wheel with bundled web/skills, portable bundle) and an Ubuntu job (shared Kotlin tests, desktop compile, Android unit tests and debug APK).

---

## Repository guide

| Path | Purpose |
|---|---|
| `grid_agent.py` | Main CLI, backend lifecycle, Life wiring and runtime bootstrap |
| `grid_tui.py` | Textual terminal workspace (Chat / Life / DNA / Tools) + host client |
| `grid_orchestrator.py` | Prompt construction, intent routing and multi-turn tool execution |
| `grid_tools.py` | Tool registry, registrations, dependencies and tool implementations |
| `grid_api.py` | AG-UI HTTP/SSE host, web session server, pairing and static server |
| `grid_core/` | Shared runtime: memory/search, planner, refs FTS5, audit, security, sandbox, subagents, browser, voice, STT, gateway, scheduler, updater, paths, config |
| `grid_life.py`, `grid_awake.py`, `grid_resident.py` | Persistent Life, autopilot and always-on resident |
| `grid_dna.py`, `grid_dna_skills.py`, `dna_cli.py` | DNA rooms, Level 2 staging/validation/apply, generations and CLI |
| `grid_db.py`, `grid_pb.py` | DuckDB primary store and optional PocketBase mirror |
| `grid_osint.py`, `grid_rea.py`, `grid_satellite.py`, `grid_radio.py`, `grid_micro.py`, `grid_vision.py`, `grid_flight.py` | Field capability engines |
| `grid_ui.py`, `grid_subcommands.py` | Server-driven UI catalog and slash subcommand metadata |
| `grid_skills.py`, `grid_skilldocs.py`, `skill_cli.py`, `skill_library/` | Agent Skills and tool skills |
| `grid_mcp.py`, `grid_mcp_server.py`, `install_opencode_mcp.ps1` | MCP client/server and OpenCode bridge |
| `grid_docs.py`, `grid_google.py`, `grid_sheets.py`, `grid_telegram.py`, `grid_agent_social.py` | Documents, Google, Telegram and Moltbook integrations |
| `grid_ctf.py`, `grid_game.py` | Local CTF range and GRADDR / MiniGrid game worlds |
| `clients/` | KMP shared client + Compose Desktop + Android companion |
| `web/` | React + TypeScript + Vite Web Command Deck; built bundle in `web/dist/` |
| `tests/`, `evals/` | Python/API/browser tests and routing evals |
| `tools/` | `build_bundle.py`, `build_installer.py` + `installer/` (Windows setup stub/uninstaller), `check_secrets.py`, profile backfill, pilot/monitor helpers |
| `docs/` | ADRs and client parity contract |
| `install_grid.ps1` / `.sh`, `install_launchers.*`, `install_autostart.ps1`, `uninstall_autostart.ps1` | Setup, launchers and optional opt-in login autostart |
| `config.example.json` | Full example configuration (copy to `config.json`) |
| `GRID_Tools_Test_Guide.docx` | Full user manual and command reference |

---

## Documentation

- **[GRID Tools Test Guide](GRID_Tools_Test_Guide.docx)** — complete user manual, tool descriptions, examples and quick reference.
- **[Client parity contract](docs/client-parity.md)** — expected capabilities and deliberate exclusions for TUI, Desktop, Android and Web.
- **[ADR-0001: GRID v3](docs/ADR-0001-grid-v3.md)** — architecture and autonomy decisions.
- **[ADR-0002: KMP agent UI](docs/ADR-0002-kmp-agent-ui.md)** — desktop/Android protocol, pairing and storage.
- **[ADR-0003: DNA evolution](docs/ADR-0003-dna-evolution.md)** — staged skill evolution and approval model.
- **[Ecosystem research — Dec 18, 2026](docs/ECOSYSTEM_RESEARCH_2026-12-18.md)** — Hermes Agent / OpenClaw deltas, GRID gap analysis and GitHub weekly/monthly scan.
- **[CHANGELOG.md](CHANGELOG.md)** — release history.
- **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)** — third-party components and licenses.

---

## License

GRID is **MIT-licensed** — see [LICENSE.md](LICENSE.md). PocketBase and other third-party components keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [third_party/pocketbase/LICENSE.md](third_party/pocketbase/LICENSE.md).
