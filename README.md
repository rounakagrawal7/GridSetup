<div align="center">

# GRID v3

### General Reconnaissance & Intelligence Dashboard

**A local-first AI agent with persistent Life, layered memory, human-approved skill evolution, a field reconnaissance toolkit, and four clients — Terminal, Desktop, Android and Web.**

[![CI](https://github.com/rounakagrawal7/GridSetup/actions/workflows/ci.yml/badge.svg)](https://github.com/rounakagrawal7/GridSetup/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE.md)
[![Tests](https://img.shields.io/badge/Tests-1003%20passing-brightgreen.svg)](#validation)
[![Clients](https://img.shields.io/badge/Clients-TUI%20%7C%20Desktop%20%7C%20Android%20%7C%20Web-7F52FF.svg)](#clients)
[![AG-UI 1.0](https://img.shields.io/badge/AG--UI-1.0-00b894.svg)](docs/ADR-0002-kmp-agent-ui.md)
[![Local-first](https://img.shields.io/badge/Local--First-No%20account%20required-green.svg)](#security-and-privacy)

[Quick start](#quick-start) · [Clients](#clients) · [Capabilities](#capabilities) · [GRID Life](#grid-life) · [DNA](#dna-evolution) · [Security](#security-and-privacy) · [User manual](GRID_Tools_Test_Guide.docx)

</div>

---

| Web Command Deck | Compose Desktop |
|---|---|
| ![Web Command Deck](screenshots/web_command_deck.png) | ![Compose Desktop](screenshots/desktop_app.png) |
| **Terminal workspace (TUI)** | **Android companion** |
| ![Terminal workspace (TUI)](screenshots/tui_workspace.png) | ![Android companion](screenshots/android_app.png) |
| **Meetings, Pilot & Reviews** | **Classic terminal CLI** |
| ![Meeting Notes, Pilot and Reviews workspaces](screenshots/web_workflows.png) | ![Classic terminal CLI](screenshots/classic_cli.png) |

> **New to GRID?** The **[GRID Tools Test Guide](GRID_Tools_Test_Guide.docx)** is the full manual with tool descriptions, command reference and examples.

> **Latest - Dec 24, 2026:** **v3.4.0 self-provisioning optional packages + per-chat delete:** GRID now installs missing optional Python packages on demand with explicit approval into its persistent user runtime (`%LOCALAPPDATA%\GRID\user-packages`) using its own bundled Python + pip, so packages survive updates; missing dependencies auto-recover and retry instead of asking you to run `pip install`. Added the first-class `install_package` tool, bundled `youtube-transcript-api` in the standalone installer, and per-chat **Delete** with confirmation in Web, Desktop, Android, TUI (`/threads delete <id>`) and the host CLI (`/delete [id]`), leaving memory/profile/persona untouched. **v3.3.2 update handoff hardening:** shortened installer staging/backup folder names (`.grid-s-*`/`.grid-b-*`) to stay well under Windows path limits for deep bundled Python paths, and fixed the updater test for 8.3 short temp paths on CI. **v3.3.1 safe update handoff + transactional installer:** **Install update** now saves memory, stops the host, closes the Desktop app, waits for locked files to clear, and only then launches the installer; the installer stages and swaps payloads with retries and automatic rollback, and stops old GRID processes when updating from older releases. **v3.3.0 Desktop client launchers + bundled Android APK:** the Desktop sidebar now has **GRID TUI**, **GRID Web**, **GRID CLI** and **Android app** buttons - one-click host-attached terminal clients, browser Web Command Deck with auto-pairing (`?pair=`), and a bundled `android/GRID-Android.apk` panel that saves the APK to Downloads and links to pairing. The Release workflow builds the Android APK and bundles it in the Windows installer. **v3.2.1 Desktop runtime fix:** the packaged Desktop app now includes the Java `java.net.http` module, fixing the `java/net/http/HttpClient` error when starting the local host in the installed build. **Graphite CLI + TUI workflows + UI fixes:** classic `grid_agent.py` now uses the compact graphite prompt-first CLI (no Matrix banner or `1/2/3` menu); TUI adds terminal-complete Meetings / Pilot / Reviews tabs backed by the same host APIs as the other clients; Web/Desktop hidden-sidebar avatar clipping is fixed; README screenshots are refreshed. A default checkout exposes **98 tools at runtime**: 95 core tools across 16 capability groups plus the three bundled Python skill tools (`text_stats`, `slugify`, `goal_contract`); enabled local tool plugins extend `/api/v1/tools` further. **1003 Python tests** pass. Release packaging now includes SHA-256 checksums, the Windows SmartScreen/checksum install note and an optional code-signing hook (`GRID_SIGN_COMMAND`, unsigned by default). **Earlier - Ecosystem, local Meeting Notes, Design Review, paper/motion skills, Pilot Mode & reliability:** pinned catalog entries for Matt Pocock, Gemini, Stitch, MengTo, explainer-video, cinetic and PaperDraw; safe skills-only plugin-bundle import/export (`skill_cli.py import-bundle|export-bundle`, `catalog import-bundle`); remote Streamable HTTP MCP with OAuth/PKCE/refresh (`python grid_mcp.py auth ...`) and read-only GRID MCP helpers (`memory_search`, `storage_briefing`, redacted `life_status`, `skills_list`, `meetings_search|list|show`). **Local-first Meeting Notes** (`meetings` tool, `/meeting`, API, MCP, `meeting-notes` skill): local audio/transcript -> summary, decisions, actions, follow-ups, risks, quotes; FTS5 search under `refs/meetings/`; opt-in Life commitments and `.ics`; no bot/cloud fallback. **Root `DESIGN.md` + Design Review** (`design-review` skill, `grid_design_review.py`): token-protected loopback review page with sandboxed variant previews, choose/edit/comment/approve, `decision.json`. **Original `paper-figures` and `motion-video` skills** with deterministic stdlib timeline/captions/contact-sheet QA (`motion_qa.py`). **Approval-first Pilot Mode** (`pilot` tool, `grid_pilot.py`, authenticated API, fail-closed `grid_pilot_mcp.py`, `pilot-mode` skill, `docs/PILOT_MODE.md`): dry-run, per-action/sequence human approval, 3s cancel countdown, stop/pause/undo, PII/credential redaction, blocked apps, audit. **Reliability/safety:** mission token/cost/time/tool/external budgets + operating rules with checkpoint handoff, verified-outcome store integrated with skill suggestions, worktree coding-fleet reviewer cards with approval-gated apply (`grid_fleet.py`), Linux Landlock doctor + optional host enforcement (`ops doctor`), explicit untrusted tool-output boundaries in prompts/subagents, and evidence-bound REA graph/views/retests/noise governor (`grid_rea_evidence.py`). 98 tools at runtime (95 core + 3 bundled Python skill tools; enabled local plugins add more). **Dedicated workflow UIs & polish:** Meeting Notes, Pilot approvals and Design/Fleet review cards are now first-class workspaces in Web, Desktop, Android and the TUI (local in-process or `--connect` host tabs backed by the same endpoints); TUI Life/DNA/tools/workflow/host handlers extracted into `grid_core/tui_*` mixins; every remaining broad `except Exception: pass` now records to `run/errors.log`; original `context-diet` skill with stdlib `context_audit.py`; bundled pins refreshed (ffmpeg-skill 4.40.43, last30days 5.1.2, Claude-BugHunter + `hunt-crypto`; Superpowers and CLI-Anything verified current). **Native GRID skills + storage briefing:** original Figures pack (`figures`, `figures-review`, `figures-publish`) with a stdlib palette checker, original `lean-planning` skill, and `ops briefing` (disk free space, largest files, optional focus folder and trend history; never moves or deletes files; snapshots in `run/storage_history.json`, protected from prune). **Provider breadth:** added Gemini, Groq, DeepSeek, xAI and Mistral (OpenAI-compatible) for 10 providers total. **Slash-command parity:** one canonical host catalog at `GET /api/v1/commands` (host commands + all tools + nested subcommands such as `/life goal add`) now drives autocomplete on TUI, Desktop, Android and Web. **Graphite redesign:** Web, Desktop and Android share one calm, Apple-like graphite design system - neutral surfaces, hairline separators, system typography, restrained blue accent, centered chat-first layouts, rounded composers and a compact optional avatar strip (the 3D avatar remains available fullscreen and in Ambient mode). **Memory depth pass and Web/Desktop polish:** every host chat turn (Desktop, Web, Android, host-connected TUI, gateway) now feeds `memory.md`, transcript indexing and the every-5-turn distillation; new transcript FTS5 search with LLM session summaries; a confidence-scored **user model**; reviewable **memory nudges** + duplicate consolidation; and a live **CONTEXT** meter in chat with **User model** and **Nudges** tabs in the Memory workspace. **Memory & context depth:** project-scoped hybrid recall and transcript sessions, conflict/update supersession and recency-ranked recall, profile fact replacement, opt-in background summaries with deterministic fallback, optional `tiktoken` mode, observed-usage tokenizer calibration, and per-provider prompt-cache strategies/breakpoints (OpenAI hints vs Anthropic/OpenRouter `cache_control`) - verified by the committed offline `evals/memory_eval.py` harness (10/10). See [CHANGELOG.md](CHANGELOG.md). **Compact prompt upgrade:** the always-on prompt is now ~1.9k estimated tokens (about 2.6k with native core-tool schemas) instead of ~10k, with deferred tool discovery, native tool calling, progressive skills, tool-result offload, auto-compaction and `/compact` / `/prompt` diagnostics - all 95 built-in tools remain available; see [docs/PROMPT_AND_TOOLS.md](docs/PROMPT_AND_TOOLS.md). Also bundled: offline local video editing (`video`), recent social/web research (`last30days`), CLI-Anything app harnesses (`cli_harness`), and curated Claude-BugHunter + Superpowers Agent Skills - see [docs/ECOSYSTEM_INTEGRATIONS.md](docs/ECOSYSTEM_INTEGRATIONS.md). **Resilience & ops pass:** WhatsApp/Signal/Teams/Matrix channels + local voice-note transcription, retrying announced schedules, per-role/background/steerable/resumable subagents, named SSH/Docker machines (`machines`), auto-drafted DNA proposals + license-vetted `catalog`, skill usage (`/jobs usage|suggest`) and `ops` audit/storage/diagnostics - see [docs/RESILIENCE_AND_OPS.md](docs/RESILIENCE_AND_OPS.md).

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
- [Validation](#validation)
- [Repository guide](#repository-guide)
- [Documentation](#documentation)
- [License](#license)

---

## What is GRID?

**GRID is a local-first AI agent for one operator.** It runs on your machine, talks to a local model (Ollama, LM Studio or optional Magnitude) or a cloud model (OpenRouter, OpenAI, Gemini, Groq, DeepSeek, xAI, Mistral), remembers you across sessions, keeps its own goals and diary, and carries a purpose-built toolkit for reconnaissance, field hardware, media, automation and development.

One Python host owns the runtime, the database and the tool policy. Every client attaches to that same host:

| Surface | Launch | Best for |
|---|---|---|
| **Web Command Deck** | Host `--api`, open `http://127.0.0.1:8771/` | Chat-first graphite web app with optional ambient 3D avatar, Life / DNA / Canvas / Meetings / Pilot / Reviews / Memory / Settings workspaces, attachments, voice dictation, and phone/tablet browser |
| **Terminal workspace (TUI)** | `grid` / `.\grid.cmd` / `./grid.sh` | Full keyboard control, tabs for Chat / Life / DNA / Tools / Meetings / Pilot / Reviews, local or host mode |
| **Compose Desktop** | `.\gradlew.bat :desktopApp:run` | Native desktop app with embedded Web Command Deck + 3D avatar, messaging-style composer, approvals, provider setup, threads, Life/DNA/Tools/Meetings/Pilot/Reviews screens |
| **Android companion** | `.\gradlew.bat :androidApp:assembleDebug` | Chat, Life/DNA controls, Meeting Notes, Pilot approvals and Design/Fleet review cards over your LAN |
| **Classic terminal host** | `python grid_agent.py` | Lightweight CLI, `--api` host, `--resident`, `--autopilot` |

**Design principles:**

- **Local-first for one operator** — a single Python host owns the runtime, DuckDB state, tool policy and audit log; every client attaches to it, and cloud models stay optional (BYOK).
- **GRID Life** — a persistent agent layer with identity, goals, commitments, heartbeat, quiet hours, iLog and a first-person diary.
- **Layered memory with governance** — user profile, confidence-scored user model, DuckDB atoms and scenarios, searchable transcript FTS5 with session summaries, offloaded refs, provenance, tombstones, memory nudges with duplicate consolidation, hybrid semantic + keyword recall and a live context-window breakdown.
- **Human-approved DNA evolution** — a staged skill pipeline where GRID and OpenCode test, diff and propose new skills; nothing is adopted without your decision.
- **Field toolkit** - 95 tools in a default checkout covering OSINT, network recon, authorized passive REA with evidence graphs, SDR/radio, satellites, microcontrollers, computer vision, local video editing, local-first Meeting Notes, approval-first Pilot Mode, recent social/web research, CLI-Anything app harnesses, remote SSH/Docker machines, skill catalog and ops hygiene, flight/weather, documents, browser automation and more; the three bundled Python skill tools (`text_stats`, `slugify`, `goal_contract`) bring the runtime count to **98 tools**, and enabled local tool plugins add more.
- **Self-provisioning optional packages** - missing Python dependencies are installed on demand with explicit approval using GRID's own runtime + pip into `%LOCALAPPDATA%\GRID\user-packages` (outside the installer payload, so they survive updates). Tools such as `youtube_transcript` request approval and retry automatically; `install_package` installs any PyPI requirement; read-only mode and `permissions.deny` still block installs. The standalone installer bundles `youtube-transcript-api` and adds the persistent user package directory to its embeddable Python path.
- **Per-chat delete** - delete individual conversations with confirmation from Web, Desktop and Android sidebars/history, the TUI (`/threads delete <id>`) and host CLI (`/delete [id]`); only the saved thread is removed, never memory, profile or persona.
- **Safe-by-default security** — network allowlist, fail-closed Docker shell sandbox, permission modes, approval gates, redacted audit log, scoped DNA token, and cookie/CSP-protected web sessions.
- **Four clients, one host** — Terminal workspace (TUI), Compose Desktop, Android companion and the browser-based Web Command Deck, with an AG-UI 1.0 HTTP/SSE API.
- **Your choice of brain** - Ollama, LM Studio, Magnitude, OpenRouter, OpenAI, Gemini, Groq, DeepSeek, xAI or Mistral, switchable without restarting the host from TUI, Desktop, Android or Web.
---

## Highlights

- **Launch-on-demand by default** — GRID adds no Windows Startup shortcuts and no tray icon during setup; it starts only when you open Desktop, TUI or Web. Closing Desktop stops the local host if Desktop started it, and the optional background Life resident + tray are opt-in via `install_autostart.ps1` (undo with `uninstall_autostart.ps1`).
- **Standalone Windows installer + auto-update** ? `tools/build_installer.py` builds a self-extracting `GRID-Setup-<version>.exe` (bundled private Python runtime, Compose Desktop `GRID.exe`, web Command Deck, Android APK, skills, uninstaller, per-user install to `%LOCALAPPDATA%\GRID\app`). Optional tray/Life autostart checkboxes are unchecked by default. `.github/workflows/release.yml` builds and publishes the installer on `v*` tags; Settings ? **GRID updates** checks GitHub Releases, downloads with SHA-256 digest verification, saves memory, stops the host, closes Desktop, then launches the installer through a detached helper with retry/rollback protection; CLI: `--check-update`, `--update`, `--version`.
- **Messaging gateway + scheduled delivery** ? optional Telegram long polling, Slack, Discord, Webhook, WhatsApp, Signal, Teams, Matrix, Home Assistant, iMessage bridge (BlueBubbles-compatible) and Google Chat adapters with fail-closed callback auth and sender/channel allowlists. Scheduled prompts run on host timers with friendly times (`in 10m`, `daily 09:00`, `weekly monday 09:00`, `every 2h`) and deliver replies through a configured channel or stay local; manage from Settings or `/schedule ...` / `/gateway ...`.
- **Client polish** - installable Web PWA shell with offline app-shell caching, browser notifications for approvals/finished/error runs, ephemeral **Side chat** to ask about the active thread without interrupting it, inline diff rendering for assistant/tool output, and next-prompt ghost suggestions in the composer. Desktop and Android now mirror the same features: native Side chat panels backed by `/api/v1/agent/side`, unified-diff line styling via shared KMP helpers, tap/Tab-to-accept next-prompt suggestions, Desktop tray notifications (toggleable, persisted), and Android run/approval/DNA notifications both while backgrounded and from the background alert worker.
- **Plugins (v2)** - install local plugin folders containing `grid-plugin.json` + Markdown/YAML/JSON prompts/skills or a single pure-computation tool script (`run(input: str) -> str`). Installs are disabled by default, hash-verified, tamper-disabling, audited, and managed via `/api/v1/plugins`, the Web **Settings → Plugins** card (including the local-only plugin catalog), the host `/plugins list|install|enable|disable|remove|run` command (with TUI completion) and Android's read-only Plugins dialog. Enabled tool plugins register in the normal agent deferred catalog as `plugin_<id>` (permission class `confirm`, so normal approvals/read-only blocks apply) and run in an isolated Python worker with an audit hook blocking filesystem/network/subprocess/shell access, timeout and output caps. The catalog (`GET /api/v1/plugins/catalog`, `catalog list|info|import`, Web **Import local**) can import the bundled `grid-text-stats` example (`examples/plugins/text-stats`) from the checkout with explicit confirmation; no auto-downloads, remote plugin fetch or external code permissions yet.
- **Code health & scale tests** - shared modules for provider presets (`grid_core/provider_presets.py`), API stores (`grid_core/api_stores.py`), command handlers (`grid_core/api_commands.py`), data endpoints (`grid_core/api_data.py`), gateway/update routes (`grid_core/api_ops.py`), DNA flows (`grid_core/api_dna.py`) and slash metadata (`grid_core/slash_metadata.py`) shrink `grid_api.py` from ~6.9k to ~3.3k lines (~51%); additional domain splits move netcat/comms tools into `grid_core/tool_comms.py`, webcam/dork/OSINT tools into `grid_core/tool_osint_tools.py`, shared tool data into `grid_core/tool_data.py`, `LLMBackend` into `grid_core/llm_backend.py`, `Recaller` into `grid_core/recaller.py`, and TUI theme/widgets into `grid_core/tui_theme.py` + `grid_core/tui_widgets.py` (all compatibility re-exports preserved). Swallowed background exceptions are recorded with caller location to `run/errors.log`; concurrency tests cover parallel streaming runs, SSE writes, pairing races, saved-thread writes and DuckDB memory/search; repeatable load benchmarks (`tools/bench_load.py`) measure prompt build, command catalog, gateway status, tool parsing, memory search and optional cold import against generous CI budgets.
- **Shared graphite redesign** - Web, Desktop and Android now share one calm, Apple-like design system: neutral graphite surfaces, hairline separators, system typography, restrained blue accent, centered chat-first layouts and minimal chrome. The Web avatar is demoted to an optional compact status strip with fullscreen **Avatar** and **Ambient** modes.
- **One slash-command catalog across clients** - `GET /api/v1/commands` serves the canonical host + tool command catalog with subcommands and nested subcommands. TUI, Desktop, Android and Web all consume it for `/` autocomplete (Desktop/Android/Web also support third-level subcommands such as `/life goal add`); tool-only slash commands route through the agent so approvals still apply.
- **Voice mode + wake word** ? optional continuous conversation in the Web Command Deck (and its Desktop embedded panel): live transcript, waveform and avatar energy, auto-send, auto-speak, configurable wake phrase (`Hey GRID`), browser speech recognition with a local host-STT chunk fallback. Voice mode is off by default.
- **Game-like polish + cinematic demo mode** ? optional WebAudio sound cues (send/reply/wake/cinematic, muteable), smooth transitions, a richer fullscreen Core scene (reactor rings, energy particles, light beams, drifting camera), speaking/lip-sync energy reactions and a cinematic overlay (`Cinematic` button or `C` in chat, `Esc` to exit).
- **Persistent Life loop** — start with an optional focus, pause/resume, stop; live activity feed, status, goals and diary.
- **Four first-class clients + classic CLI** — TUI, Compose Desktop, Android and a React/Vite Web Command Deck served same-origin by the host.
- **Optional ambient Web avatar** - rigged 3D character with six looping state animations (`Idle`, `Thinking`, `Tool`, `Approval`, `Speaking`, `Error`) generated with local Kimodo text-to-motion and retargeted to the 23-bone GRID rig, Meshopt-compressed to ~0.92 MB and lazy-loaded. In the chat-first redesign the avatar is a compact ambient status strip with optional **Avatar** fullscreen and **Ambient** presentation modes, not a dominant dashboard centerpiece.
- **Provider and model routing everywhere** — provider status, base URL, cloud API key entry, model search and one-click switching, including a dedicated provider modal in the web app.
- **Workspace Canvas** — a pannable, zoomable, host-persisted spatial board in the Web Command Deck: sticky notes plus pinned threads, current-session artifacts, REA reports, DNA generations, subagent runs and memory refs, with drag-to-move, color cycling, inline editing, Fit/Reset views and keyboard delete.
- **Attachments and media in web chat** — attach up to 5 files at once via picker, drag-and-drop or paste: text/code files are inlined, while images, video, audio and documents upload to `refs/uploads/` on the host and are referenced by path for GRID's analysis tools. User bubbles show attachment chips.
- **Microphone / STT dictation** — click the mic in the web composer for live browser speech recognition, or use optional local host STT (`faster-whisper` or `whisper` CLI) which records audio and transcribes it locally through `/api/v1/stt/transcribe` with no cloud fallback.
- **Layered memory with governance** - forget with tombstones, edit with provenance, hybrid recall, and full output search through SQLite FTS5 refs.
- **Compact prompt with on-demand tools and context** - a small core tool set is described up front while the other tools and configured **MCP tools** (`mcp__server__tool`) stay in a searchable deferred catalog; native tool calling validates/coerces arguments, parallelizes safe read-only calls, uses progressive skills, large tool-result offload, structured checkpoints (optional LLM-assisted summary with deterministic fallback), optional provider prompt-cache hints/TTL, calibrated token estimates and automatic `/compact` checkpoints while all 95 core tools remain reachable (98 at runtime with the three bundled Python skill tools; enabled local tool plugins add more); committed prompt snapshots are checked in CI. See [docs/PROMPT_AND_TOOLS.md](docs/PROMPT_AND_TOOLS.md).
- **DNA Level 2 rooms** — live SSE transcripts, `@grid` / `@opencode` mentions, Level 2 proposals with tests, diffs, Request changes, Approve/Reject and generation records.
- **Subagents, browser automation, local TTS, Agent Skills, MCP client/server, OpenCode bridge.**
- **Bundled ecosystem tools & skills** — offline local video editing (`video`, 42 FFmpeg tools), last-30-days social/web research (`last30days`), CLI-Anything harness catalog/runner for 100+ apps and CLIs (`cli_harness`), plus curated Claude-BugHunter and Superpowers Agent Skills — MIT/Apache/CC BY with notices pinned to upstream commits; see [docs/ECOSYSTEM_INTEGRATIONS.md](docs/ECOSYSTEM_INTEGRATIONS.md).
- **Resilience, remote execution, learning loop & ops** - durable resumable/steerable main-chat runs (persisted event log, reconnect/replay, persistent approvals, mid-turn steering and queued follow-ups); fifteen messaging channels behind a channel adapter SDK (Feishu/Lark, LINE, SMS and IRC added; Home Assistant, iMessage bridge and Google Chat with local voice-note transcription); gateway durability persists conversation versions, Telegram polling offset, Matrix resume token and inbound dedupe across host restarts (`refs/rea/gateway/state.json` / `gateway.state_file`); pluggable execution-backend SDK with a serverless HTTP sandbox backend alongside local/Docker/SSH; retry-once schedules with job announcements and in-flight protection; per-role model/limit subagents with background checkpointed runs, steering and resume; named SSH/Docker `machines` with approval; usage-tracked skills, auto-drafted (human-approved) DNA proposals and a license-vetted `catalog`; `ops` security audit/fix, storage retention and redacted diagnostics - see [docs/RESILIENCE_AND_OPS.md](docs/RESILIENCE_AND_OPS.md).
- **Extensive verification** - 1003 Python tests, Kotlin client tests, 51/51 routing evals, desktop compile, Android debug APK and a Playwright-verified web client.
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
             Ollama / LM Studio / Magnitude / OpenRouter / OpenAI / Gemini / Groq / DeepSeek / xAI / Mistral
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
| **Ollama** (recommended) or **LM Studio / Magnitude / OpenRouter / OpenAI** | Model backend. Tool-capable models need at least a 16k context; GRID sets `num_ctx=16384` for Ollama |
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

You can also use LM Studio, Magnitude, OpenRouter or OpenAI — pick the provider on first launch or with `/provider`. Magnitude is optional and never auto-started, installed or updated by GRID: start it yourself with `magnitude serve` (default `http://127.0.0.1:10100/inference/v1`); see [docs/MAGNITUDE.md](docs/MAGNITUDE.md).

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

When an installer asset is attached to a [GitHub Release](https://github.com/rounakagrawal7/GridSetup/releases) (the Release workflow builds `GRID-Setup-<version>.exe` on `v*` tags and can be run manually from the Actions tab), download it, run it and open **GRID** from the Start Menu/Desktop shortcut. The installer is per-user (no admin) into `%LOCALAPPDATA%\GRID\app`, bundles a private Python runtime, the Compose Desktop `GRID.exe`, `web/dist`, skills, the latest memory modules and docs plus an uninstaller, and preserves local config/memory on update. Optional tray-at-sign-in and background-Life checkboxes are **off by default**. The installer also bundles the Android companion APK at `android/GRID-Android.apk`; the Desktop sidebar **Android app** button saves it to Downloads, while **GRID TUI**, **GRID Web** and **GRID CLI** launch the other surfaces against the running host.

> **Unsigned release note / SmartScreen:** Release installers are built unsigned unless a code-signing secret is configured, so Windows SmartScreen may show *"Windows protected your PC"*. Verify the installer against the release's `checksums.txt` first, then choose **More info → Run anyway**.
>
> ```powershell
> Get-FileHash .\GRID-Setup-3.4.0.exe -Algorithm SHA256
> Get-Content .\checksums.txt
> ```
>
> The built-in updater also verifies the SHA-256 digest published by GitHub Releases before launching any update. Maintainers can enable signing later without changing the packaging flow by setting the `GRID_SIGN_COMMAND` secret (see [docs/RELEASING.md](docs/RELEASING.md)).

```powershell
# Build locally (downloads embeddable Python + pip wheels, compiles bootstrapper with csc.exe)
python tools\build_installer.py --build-desktop
# Optional code-signing hook: signs staged Desktop .exe files, then the final installer
$env:GRID_SIGN_COMMAND = 'signtool sign /fd SHA256 /tr http://timestamp.acs.microsoft.com /td SHA256 /sha1 <cert-thumbprint> "{file}"'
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

On first launch choose your provider and model. From then on you land in the seven-tab terminal workspace (Chat / Life / DNA / Tools / Meetings / Pilot / Reviews).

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
| `--check` | Verify Python, imports, config, Ollama/Magnitude reachability (with a `magnitude serve` hint), model and tool registry; exits without starting anything |
| `--no-input` | Use `config.json` without prompting for backend/model |
| `--prompt-stats` | Print compact prompt token/budget stats and exit |
| `--no-banner` | Skip the compact startup header |
| `--install-missing` | Install optional Python packages (RTL-SDR, MiniGrid, UPnP, MarkItDown, etc.) |
| `--api` | Run the AG-UI HTTP/SSE host (needed for Web/Desktop/Android clients) |
| `--resident` | Run always-on GRID Life resident |
| `--autopilot [goal]` | Classic foreground autopilot |
| `--connect [url]` | TUI or classic CLI attaches to a running host instead of opening DuckDB |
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
# → dist/GRID-3.4.0.zip (tracked files only; no config/refs/run/logs)
```

---

## Clients

### Terminal workspace (TUI)

`grid_tui.py` is a seven-tab Textual workspace backed by the same runtime as the classic CLI. Meetings, Pilot and Reviews use the same host endpoints as Web/Desktop/Android — over HTTP in `--connect` host mode or in-process in local mode.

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
| **Meetings** | Local-only meeting list/search and transcript form, structured detail view, Apply to Life and `.ics` export |
| **Pilot** | Dry-run/live plan creation, preview, Approve/Deny/Cancel/Request, pause/resume, Stop, Run, Undo and audit log |
| **Reviews** | Design Review cards (variants, comments, HTML source, approve → locked `decision.json`) and Coding Fleet cards (capture card, approve/deny, confirm-gated apply, stop and cleanup) |

**Keyboard and commands**

| Key / command | Action |
|---|---|
| `Enter` | Send chat message |
| `Ctrl+P` | Filterable command palette |
| `Ctrl+1..7` | Switch Chat / Life / DNA / Tools / Meetings / Pilot / Reviews |
| `Ctrl+B` | Toggle activity rail |
| `Ctrl+T` | Light / dark theme |
| `F1` | Help |
| `Ctrl+C` | Cancel run, stop Life, or quit when idle |
| `/chat`, `/life`, `/dna`, `/tools`, `/meetings`, `/pilot`, `/reviews` | Switch tabs; workflow tabs have subcommands (e.g. `/pilot approve`, `/reviews fleet`, `/meetings new`) |
| `/provider`, `/model` | Change provider / model |
| `/memory`, `/ref`, `/security`, `/subagents`, `/browser`, `/voice`, `/pair` | Local runtime commands |
| `/compact`, `/prompt` | Compact stored history into a checkpoint / show prompt budget |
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

**Sign in:** click **GRID Web** in the Desktop sidebar to open the browser and auto-pair, or enter the 6-digit pairing code from **Pair phone** in the desktop app, `/pair` on the host, or `.\pair.ps1`. Codes are valid for 15 minutes. The host exchanges the code for an `HttpOnly`, `SameSite=Strict` session cookie — the long-lived host token never enters browser storage. State-changing cookie requests validate the `Origin` header.

**What is inside**

- **Animated 3D avatar (optional ambient)** - rigged 23-bone character, 116 skinned meshes, six looping state clips (`Idle`, `Thinking`, `Tool`, `Approval`, `Speaking`, `Error`) generated with local Kimodo text-to-motion, retargeted to the GRID rig and loop-blended, Meshopt-compressed to ~0.92 MB. The deck shows a compact ambient status strip; click the avatar or **Avatar** (`F`) for the full-body reactor dais with live telemetry and an integrated chat console. The plasma orb remains for login/fallback.
- **Animation preview** — click the **Play** icon in the deck or **Preview anim** in fullscreen to cycle live → Idle → Thinking → Tool → Approval → Speaking → Error without sending a prompt.
- **Streaming chat** — Markdown, threads/replay, approval cards, `grid.ui` cards, artifacts, tool dock with quick runner, slash command palette, stop-run, token/latency chips.
- **Model & provider routing** — the sidebar **Provider // Switch** button and clickable deck brain chip open the **Model & provider** modal:
  - lists Ollama, LM Studio, Magnitude, OpenRouter, OpenAI, Gemini, Groq, DeepSeek, xAI and Mistral with availability and key status (`ACTIVE`, `READY`, `KEY SAVED`, `KEY MISSING`, `UNAVAILABLE`);
  - edits base URL, accepts a cloud API key (or optional Magnitude remote key) in a masked field (stored only on the host), loads and filters models;
  - switches provider via `POST /api/v1/provider`, or model within the current provider via `POST /api/v1/model`.
- **Workspaces** — topbar/sidebar tabs for **Chat**, **Life**, **DNA**, **Canvas**, **Meetings**, **Pilot**, **Reviews**, **Memory** and **Settings** (persisted locally; `/life`, `/dna`, `/canvas`, `/meetings`, `/pilot`, `/reviews`, `/memory` and `/settings` in chat jump directly):
  - **Life:** Start with optional focus, Pause/Resume, Stop, 2.5s live activity feed, Status / Goals / Diary tabs.
  - **DNA:** room create/archive/restore/delete, live SSE transcript with polling fallback, Send / Ask GRID, Record gap form, Propose skill form, proposal cards with Approve / Reject / Request changes, expandable files/preview/test output and colored diffs, generations history.
  - **Canvas:** host-persisted board (`run/canvas.json`) with pan/zoom/fit/reset, draggable colored cards, sticky notes with inline editing, and a **Pin from host** panel for threads (with **Open thread**), current-session artifacts, REA reports, DNA generations, subagent runs and memory refs; autosaves with a save indicator, supports deletion with confirmation and keyboard remove.
  - **Meetings:** local-only Meeting Notes list/search, paste or import a transcript file into a structured note (summary, decisions, action items, follow-ups, risks, quotes), apply open actions to Life commitments, and download a local `.ics` calendar file.
  - **Pilot:** approval-first plan workspace with dry-run default, preview, human-only Approve/Deny, a live 3-second cancel countdown for sensitive actions, Pause/Resume, prominent Stop, undo, and audit log; credentials are refused and PII is redacted by the host.
  - **Reviews:** Design Review cards (2-6 sandboxed `srcdoc` variants with `sandbox=""`, comments, selection, approval -> locked `decision.json`) plus Coding Fleet worktree cards (changed files, bounded diff, tests, local screenshots, Approve/Deny, double-confirm Apply, Stop and cleanup).
  - **Memory browser:** Profile / Atoms / Scenarios / Refs / Tombstones tabs with counts; hybrid keyword + semantic search with score bars and provenance chips; add durable profile facts; edit atoms in place; forget any item with an inline confirmation and tombstone; filter the stored memory.
  - **Settings:** Host / Brain / Voice quick cards (buttons open the provider and voice modals; includes dictation availability); Safe mode vs Trusted local security presets with confirmation before opening egress/shell; live Docker/sandbox status; network allow/deny rule editor with pattern filtering and remove buttons; write-only API key management with set/clear status (secrets never echoed back); local data and privacy summary.
- **Attachments and media in chat** — attach up to 5 files via the paperclip, drag-and-drop onto the composer or paste. Text/code files are read in-browser and inlined into the prompt; images, video, audio and documents upload to `refs/uploads/` on the host and the prompt points GRID's tools (`analyze_image`, `video_analyze`, `document_read`) at the saved path. Chips show thumbnails/icons with remove buttons, and sent messages display attachment chips on the user bubble.
- **Microphone dictation / STT** — the composer mic button starts voice input:
  - **Host STT (preferred when installed):** records with `MediaRecorder`, sends audio to `POST /api/v1/stt/transcribe` on your host, and transcribes locally with `faster-whisper` or the `whisper` CLI. Temp audio is deleted after transcription; nothing goes to a cloud STT service.
  - **Browser dictation fallback:** Chrome/Edge `SpeechRecognition` streams live interim words into a dictation bar and appends final text to the composer.
  - Dictation status, engine label, errors and install hints appear inline above the composer; Settings shows current dictation availability.
- **Voice controls** — device browser speech synthesis by default with voice/gender/rate/auto-speak settings, plus optional host `/voice` mode.
- Modern chat-first graphite UI: calm split-pane shell with hairline separators, compact ambient avatar status strip, centered message column, blue user bubbles, subtle tool/approval cards and a rounded pill composer with tool dock, Side chat, diff viewer and ghost suggestions.
- **Responsive** — workspace tabs collapse to icons on mobile; DNA rooms become a slide-over drawer; Canvas palette becomes a bottom sheet; Life cards stack vertically.

- **Voice mode + wake word** ? two pill toggles above the composer: **Voice mode** listens continuously, auto-sends what you say and speaks GRID's reply even when auto-speak is off; **Wake word** waits for a configurable phrase (default `Hey GRID`) before listening for one command. While active, a live panel shows the phase (wake/listening/thinking/speaking), transcript, waveform and wake-phrase field and pauses capture while GRID speaks. Uses browser `SpeechRecognition` when available and falls back to chunked host STT (`/api/v1/stt/status|transcribe`) when not. Settings ? Voice contains the same toggles and interface sound toggle.
- **GRID updates + messaging gateway + schedules** ? Settings cards for checking/downloading/installing GitHub Releases updates; configuring all fifteen channels (Telegram/Slack/Discord/Webhook/WhatsApp/Signal/Teams/Matrix/Home Assistant/iMessage bridge/Google Chat/Feishu-Lark/LINE/SMS/IRC; write-only secrets, allowlists, enable toggles, test send); and creating/running/pausing/resuming/removing scheduled prompts with delivery channel/recipient selection. `/schedule` and `/gateway` are also slash commands.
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
- **Modern chat-first UI:** calm graphite design shared with Web and Android - flat chat canvas, centered conversations, blue right-aligned user bubbles, clean assistant replies with subtle avatar badge, compact empty state and a rounded composer with subtle controls, inline attachment chip, slash-command palette and keyboard hints; light/dark graphite palettes.
- Chat with streaming replies, tool cards, approval cards, REA artifact cards and copy buttons.
- **Change provider** / **Change model** dialogs that rebuild the backend without restarting the host and persist to `config.json`.
- Light/dark theme shared with the other desktop surfaces.
- File attach (text or image), **Thinking…** activity row with elapsed time, Stop button and `+commands · edits · thoughts · reads · tools` summary.
- Session token meter, per-reply duration/tokens, visible scrollbars.
- **Tools** tab for searching and running the registry with host-side approval.
- **Life** workspace and **DNA Room** with proposal review and `@grid` / `@opencode` mentions.
- **Meeting Notes, Pilot and Reviews** screens: create/search local meetings and export Life/`.ics`; approve or cancel Pilot plans with live countdown, stop/pause/undo and audit; compare Design Review variants, comment/approve, and review Coding Fleet cards with tests, diffs, screenshots, approve/apply/stop/cleanup.
- Persisted threads with replay; closing the window or `/exit` saves memory and stops the local host if Desktop started it (an externally started host stays running); `/shutdown` stops the host and closes.
- **GRID TUI / GRID Web / GRID CLI** sidebar buttons launch the terminal workspace, auto-paired browser Command Deck and host-connected classic CLI; **Android app** saves the bundled `GRID-Android.apk` to Downloads with install steps; **Pair phone** shows the pairing code; `/deck` and `/canvas` jump to the embedded Command Deck.

Build details: Java 21, Gradle foojay toolchain resolver, Android SDK via `clients/local.properties`.

---

### Android companion

The Android app is a LAN companion to the same host. In the standalone Windows installer the simplest path is: open the Desktop app, click **Android app** in the sidebar, click **Save APK to Downloads**, send `GRID-Android.apk` to the phone and open it there (allow Install unknown apps when prompted). In a source checkout you can also build and install with Gradle:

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

- Shared graphite palette and compact header (model chip, status, secondary actions), streaming chat with blue user bubbles, clean tool/approval cards and a rounded message composer with circular send/attach controls.
- Header shows provider/model; tap it to open **Model & provider**.
- History replay, copy for every message, full-conversation copy, thinking/activity line.
- Command autocomplete and host command execution.
- **Life** screen: Start/Pause/Resume/Stop, live feed, Status/Goals/Diary.
- **DNA** rooms: live messages, Send / Ask GRID, gap cards, Level 2 proposal Approve/Reject with details, and background review notifications (WorkManager).
- **Meeting Notes, Pilot and Reviews** screens: local meetings with Life/`.ics` export; Pilot approval cards with 3s cancel countdown, stop/pause/undo and audit; Design Review cards with sandboxed WebView previews (JS/network/file access disabled) and comment/approve; Coding Fleet cards with files, tests, diff, approve/apply/stop/cleanup.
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

`grid_agent.py` remains the classic terminal and host; it now uses a compact graphite prompt-first CLI (no Matrix banner or `1/2/3` menu) while the TUI and graphical clients are front-ends over the same runtime. Chat commands include `/help`, `/model`, `/tools`, `/history`, `/save`, `/export` and `/exit`.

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

The always-on Life resident + system tray are strictly **opt-in** (they keep background processes running and may use CPU/GPU). If the tray package is missing, GRID installs it with approval (`install_package pystray`, or preinstall with `--install-missing`):

```powershell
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

- **Profile first:** `grid_persona.md` is injected as the `USER PROFILE` block on every turn; a newer conflicting preference replaces the old one in place (explicitly forgotten facts stay tombstoned).
- **Project scoping & quality ranking:** memory atoms and transcript sessions can be tagged with a project (config `memory.project`, a `[project:name]` tag, or the active project). Recall filters to the active project, supersedes older conflicting atoms in the same project, and ranks matches by hybrid score plus recency decay and importance (`memory.quality`).
- **Background summaries:** set `memory.summaries.enabled` to refresh per-session summaries in a background worker every N turns (`every_turns`, default 8), with a deterministic extractive fallback if the model is unavailable; summary state persists in `refs/summary_state.json`.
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
  "project": "",
  "quality": {
    "half_life_days": 90,
    "recency_weight": 0.22,
    "importance_weight": 0.18,
    "conflict_threshold": 0.34,
    "project_filter": true
  },
  "summaries": {
    "enabled": false,
    "every_turns": 8,
    "background": true,
    "max_wait_seconds": 15,
    "state_file": "refs/summary_state.json"
  },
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

A default checkout exposes **95 tools across 16 capability groups** — plus the three bundled Python skill tools (`text_stats`, `slugify`, `goal_contract`) for **98 tools available at runtime** (and more when enabled local tool plugins join `/api/v1/tools` and the agent catalog). They now include offline local video editing (`video`), local-first meeting notes (`meetings`), approval-first desktop Pilot Mode (`pilot`), last-30-days social/web research (`last30days`), CLI-Anything app harnesses (`cli_harness`), named remote machines (`machines`), a license-vetted skill catalog (`catalog`) and ops hygiene (`ops`).

| Area | Highlights |
|---|---|
| **OSINT** | Domain/IP/email/phone/username intelligence, dorking, webcam/CCTV search, breach checks |
| **Network recon** | Ping, DNS, netstat, Nmap scanning, netcat suite (listener/client/scan/proxy/transfer/chat) |
| **Authorized REA** | Passive teardown of owned/authorized web targets: DOM, screenshot, network requests, API strings, headers, cookies, redacted secrets; never exploits or calls discovered APIs; evidence-bound findings graph (`evidence_graph.json`) with asset/exploration views, retests, noise budget (`max_requests/assets/findings/seconds`) and `/rea`/`grid_rea_evidence.py` inspection |
| **SDR / HAM radio** | Radio-Browser, KiwiSDR, RTL-SDR receivers |
| **Satellite & flight** | ISS position, passes, TLE catalog, live flight tracking |
| **Microcontroller IoT** | ESP32, Arduino and LoRa serial/TCP work, PlatformIO builds |
| **Computer vision** | OCR, face detection/comparison, camera-stream validation, video forensics |
| **Video & audio editing** | Offline local editor via `video` (bundled ffmpeg-skill): probe, cut/join, fit 9:16/1:1/16:9, captions, loudness, audio clean-up, platform exports, QC/verify; 42 tools + MCP preset |
| **Recent research** | `last30days` — what people actually said in the last 30 days across Reddit, X, YouTube, TikTok, Hacker News, Polymarket, GitHub, arXiv, news and more |
| **App harnesses** | `cli_harness` — CLI-Anything catalog (79 app harnesses + 24 public CLIs), user-approved install steps and runner for GIMP, Blender, Inkscape, LibreOffice, Audacity, OBS, ... |
| **Computer use** | Mouse, keyboard, screenshots and typing; **Pilot Mode** (`pilot`, `grid_pilot.py`, authenticated API, fail-closed MCP) adds dry-run plans, per-action/sequence human approval, 3s cancel countdown, stop/pause/undo, redaction and blocked apps (no auto-driver) |
| **Meeting Notes** | Local-first `meetings` tool / `/meeting`: local STT transcription (optional installed Whisper/faster-whisper), deterministic summary/decisions/actions/risks/quotes, JSON+Markdown+transcripts under `refs/meetings/`, FTS5 search, opt-in Life commitments and `.ics`; no bot or cloud fallback |
| **Long-running work** | Mission budgets + operating rules (per-run/per-day tokens/cost/time/tool calls/external actions, checkpoint handoff), verified-outcome evidence store preferring proven skills (human-approved DNA), worktree coding-fleet reviewer cards + approval-gated apply (`grid_fleet.py`) |
| **Documents** | PDF, DOCX, XLSX, PPTX, HTML, CSV, JSON and text → Markdown/text (MarkItDown optional; 20 MB / 16k char limits; local files only) |
| **Data & code** | pandas/numpy/matplotlib analysis, Python execution, DuckDB SQL and analytics |
| **Browser automation** | Playwright-backed headless browser with persistent session, tabs, click/fill/select/press/wait, screenshots and PDF |
| **Communication** | Telegram (long polling), Slack, Discord, WhatsApp Cloud API, Signal (signal-cli REST), Microsoft Teams, Matrix (sync or webhook), Home Assistant notifications, iMessage (BlueBubbles-compatible bridge) and Google Chat gateway adapters; inbound voice-note transcription via local STT; SMTP email; Moltbook social agent |
| **Remote execution** | Named SSH/Docker/serverless machines via `machines` (config-only targets, approval required, argv SSH, HTTP serverless sandbox behind `security.network` egress + bearer token) or `security.sandbox.machine` routing; pluggable execution-backend SDK (`host`/`docker`/`ssh`/`serverless` with `run`/`stream`/`cancel`/`status`/`cleanup`) |
| **Productivity** | Google Calendar, Google Sheets and Excel |
| **Skills & agents** | Agent Skills (`SKILL.md`) incl. curated Claude-BugHunter & Superpowers packs plus original Figures, `paper-figures`, `motion-video`, `lean-planning`, `design-review`, `meeting-notes`, `pilot-mode` procedures; `catalog` pinned/license-checked importer (+ `import-bundle` for Codex/Cursor/Claude plugin bundles, `skill_cli.py export-bundle`); usage tracking (`/jobs usage|suggest`) + verified outcomes; auto-drafted human-approved DNA proposals; MCP client (stdio + remote Streamable HTTP/OAuth) / read-only server; subagents with per-role models/limits, background/steerable/resumable jobs, DNA evolution |
| **Automation resilience** | Schedules retry once, announce job id/title on delivery, edit in place and block in-flight double-fires; API server resumes pending background subagent jobs on startup |
| **Ops hygiene** | `ops` audit/`--fix`, `ops doctor` (Docker, execution backends, Linux Landlock availability + optional host enforcement), storage budgets + archive-before-prune retention, `ops briefing` (disk free space, largest files, optional focus folder and trend history; no file moves/deletes), redacted diagnostics zip; also `/security doctor|storage|briefing|prune|diagnostics` |
| **Voice** | Local host TTS (Windows SAPI, macOS `say`, Linux `espeak-ng`) + browser TTS in web |
| **Database** | DuckDB primary store, optional PocketBase mirror/admin UI |
| **Labs & extras** | Offline CTF range (`/ctf`), GRADDR open-world game (`grid_game.py`) + MiniGrid bridge, weather, system info |

**Optional tools**

| Tool | Package / requirement | Notes |
|---|---|---|
| `sherlock_scan` | `sherlock-project` | Username search across public sites; GRID installs it with approval via `install_package` |
| `nuclei_scan` | Nuclei binary on PATH | Requires input prefixed with `authorized`; dangerous, always asks |
| `rea` | Node 22.23.4+ and Chrome-family browser (`rea-agents`) | Full passive teardown backend; native fallback without Node |
| `browser` | `playwright` | System Chrome/Edge is auto-detected; install with approval via `install_package playwright` |
| `pio_build` | `platformio` | ESP32/Arduino build; asks because build scripts are code |
| `pystray` | `pystray` | System tray host |

Missing Python packages are installed on demand with approval using GRID's own runtime + pip into its persistent user runtime (`%LOCALAPPDATA%\GRID\user-packages`), which survives GRID updates; `--install-missing` preinstalls the optional set. Nuclei remains a separate binary.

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
| **Magnitude** *(optional)* | Local OpenAI-compatible (start `magnitude serve` yourself) | none locally; optional key for remote network access | `http://127.0.0.1:10100/inference/v1` |
| **OpenRouter** | HTTPS | API key required | `https://openrouter.ai/api/v1` |
| **OpenAI** | HTTPS | API key required | `https://api.openai.com/v1` |
| **Gemini** | HTTPS (OpenAI-compatible) | API key required | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | HTTPS (OpenAI-compatible) | API key required | `https://api.groq.com/openai/v1` |
| **DeepSeek** | HTTPS (OpenAI-compatible) | API key required | `https://api.deepseek.com/v1` |
| **xAI** | HTTPS (OpenAI-compatible) | API key required | `https://api.x.ai/v1` |
| **Mistral** | HTTPS (OpenAI-compatible) | API key required | `https://api.mistral.ai/v1` |

**Magnitude notes:** GRID never bundles, auto-installs, auto-starts, updates or downloads models for Magnitude. `magnitude_reasoning_effort` defaults to `"none"` so Gemma 4 12B/Bonsai 27B do not spend the whole reply on hidden reasoning; set `"high"`/`"low"` (or `""` to omit the field) as needed. `magnitude_api_key` is optional and only for remote Magnitude with network access enabled. If Magnitude is offline, `--check` and the provider modal show a `magnitude serve` setup hint. See [docs/MAGNITUDE.md](docs/MAGNITUDE.md) for setup and the live benchmark notes.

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

- **Safe-by-default network allowlist** — `security.network.mode` defaults to `allowlist` with built-in service hosts allowed. `open` and `deny` modes, suffix patterns (`*.example.com`), CIDR and deny overrides are supported. `web_fetch`, `web_search`, `http_request`, URL-backed `data_analyze`, OSINT and REA enforce it (OSINT targets and authorized REA hosts are temporarily allowed per operation). Redirects are re-checked hop-by-hop in the allowlist, guarded requests resolve every hostname, reject any link-local/cloud-metadata/private answer that is not explicitly allowed, and pin the connection to the vetted IP (TLS still verifies the hostname). Link-local/cloud-metadata/multicast/reserved addresses are always blocked, even in `open` mode, and private/LAN IPs require explicit `allow_private: true`.
- **Fail-closed shell sandbox** — `security.sandbox.mode` defaults to `auto`: Docker runs shell commands with a workspace mount, CPU/memory/PID limits, `--cap-drop ALL`, `no-new-privileges` and `--network none`. Without Docker, commands fail closed; an interactive approver may grant a **one-off host approval for that single command** (never remembered by "always" or `auto_approve`, unavailable unattended/read-only), so there is no need to switch on the broad Trusted local preset just to run one command. `host` remains the explicit trusted-local override.
- **Permission modes everywhere** — `ask` (default: read-only runs; sensitive, local-write, external, hardware and dangerous tools ask), `auto` (normal work runs; sensitive/dangerous ask), `read_only` (only read-only tools). Use `auto_approve` / `deny` lists per tool. Every entry point (classic CLI, TUI, Web/Desktop/Android API, Telegram, gateway replies, scheduled jobs, background subagents and resume) attaches a policy; no policy falls back to fail-closed ask. Reading credentials/config, key files or paths outside the workspace needs explicit approval, and `db_query` runs with DuckDB external file access disabled.
- **One-click policy** — Desktop Tools tab has **Trusted local** / **Safe mode**; Android has a Security dialog; `POST /api/v1/security/preset` and `/security safe|trusted_local` set the same presets.
- **Approval gates** — dangerous tools emit an approval card in TUI/Classic CLI/Desktop/Web/Android; approvals are explicit and session-scoped where applicable, and secret-like values are redacted from approval cards, step logs and tool-event arguments.
- **Audit log** — tool calls are appended to `logs/audit.jsonl` with redacted, truncated input/output previews (credential values, `--pass` arguments, Authorization headers and cloud token shapes are redacted). `GRID_AUDIT=off` disables it.
- **Signed webhooks** — Slack requests verify `X-Slack-Request-Timestamp` + `X-Slack-Signature` with `signing_secret`; Discord uses Ed25519 with `public_key`; WhatsApp uses `X-Hub-Signature-256` with `app_secret`; Signal, Matrix, Teams, Home Assistant, iMessage, Google Chat and generic callbacks use `X-Grid-Gateway-Timestamp` + `X-Grid-Gateway-Signature` with `signing_secret` (`hmac-sha256(secret, timestamp + "." + raw_body)`). The sample `config.example.json` ships `require_signature: true` for every callback channel; set the matching signing secret/public key/app secret and keep it on for public endpoints. New adapters default to `require_signature: true`, and Google Chat's static `verification_token` is accepted only when `require_signature` is false; legacy `X-Grid-Gateway-Secret` callbacks remain for private integrations only when `require_signature` is false.
- **Scoped DNA token** — OpenCode and `dna_cli.py` use `run/dna_token`, which only reaches `/api/v1/dna/*`.
- **Web session security** — pairing code → `HttpOnly`, `SameSite=Strict` cookie; host token never in browser storage; `Origin` checks on state-changing cookie requests; strict CSP (with `'wasm-unsafe-eval'` only for the bundled Meshopt decoder); `.glb` served as `model/gltf-binary`. Forwarded HTTPS requests (`X-Forwarded-Proto: https`) automatically get `Secure` cookies, and `api.tls_cert` + `api.tls_key` can wrap the host directly in TLS.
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

Optional Playwright-backed tool (GRID can install `playwright` with approval via `install_package playwright`; system Chrome/Edge is auto-detected). A persistent session runs in a dedicated worker thread and exposes `open`, `text`, `html`, `links`, `click`, `fill`, `select`, `press`, `wait`, tabs, `screenshot` and `pdf`. Every request follows the network allowlist; `screenshot`/`pdf` emit artifacts. Use `/browser ...` or the tool directly.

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

GRID supports the Agent Skills standard. Only compact skill names and abbreviated descriptions load into the prompt (`skill_search` returns full descriptions); procedures load on demand via `skill_search`, `skill_load` and `skill_read`. Bundled skills include four GRID procedures (`daily-brief`, `osint-report`, `local-recon`, `skill-authoring`), the original GRID Figures pack (`figures`, `figures-review`, `figures-publish` — truthful, accessible, reproducible data visuals with a standard-library palette checker), the original `lean-planning` skill (scope contract, assumptions, 2-5 testable phases, security gates and evidence handoff), three ecosystem guides (`video-editing`, `last30days-research`, `cli-anything`), 21 curated Claude-BugHunter security skills and 12 curated Superpowers workflow skills — each third-party pack keeps its LICENSE + NOTICE files (see [docs/ECOSYSTEM_INTEGRATIONS.md](docs/ECOSYSTEM_INTEGRATIONS.md)).

### Bundled ecosystem tools

Three new tools ship in a default checkout, backed by MIT/Apache upstream code pinned under `third_party/` (see [docs/ECOSYSTEM_INTEGRATIONS.md](docs/ECOSYSTEM_INTEGRATIONS.md) for licenses, commits and update steps):

```powershell
# Offline local video editing (needs ffmpeg + ffprobe on PATH)
/video probe clip.mp4 --json
/video cut clip.mp4 --start 5 --duration 30 -o refs/video/short.mp4
/video fit clip.mp4 --aspect 9:16 --fit crop --width 1080 -o vertical.mp4
/video loudness clip.mp4 -I -14 --tp -1 -o normalized.mp4
/video caption clip.mp4 --help
/video mcp                              # MCP server preset for config.json

# What did people say in the last 30 days? (network; engine runs in pure Python by default)
/last30days "AI video editors" --quick
/last30days "NVIDIA earnings reaction" --emit json
/last30days diagnose

# CLI-Anything harnesses for desktop apps / public CLIs (installs are user-approved only)
/cli_harness search image
/cli_harness info gimp
/cli_harness installed
/cli_harness run gimp --json project list
```

Privacy/safety defaults: `video` is local-only (`local_write`), `last30days` is `external` (network), disables browser cookies unless `--allow-browser-cookies` is passed and does not auto-download the native Rust core (`LAST30DAYS_ENGINE=python` by default); `cli_harness` never auto-installs, runs installed harness executables with an argv list without a shell, and is classified `dangerous`. Reports/raw outputs from `last30days` save under `refs/last30days/`.

```powershell
python skill_cli.py import C:\path\to\skill   # → skill_library/external/<name>/ (gitignored)
python skill_cli.py list
python skill_cli.py validate
python skill_cli.py export <name> C:\path\to\export
python skill_cli.py import-bundle C:\path\to\plugin   # skills/ only from Codex/Cursor/Claude plugin bundles
python skill_cli.py export-bundle C:\path\to\export --skill figures
```

`import-bundle` and `catalog import-bundle <dir>` recognise `.codex-plugin/plugin.json`, `.cursor-plugin/plugin.json`, `.claude-plugin/plugin.json` and root `plugin.json` bundles; only `SKILL.md` folders are imported (prefixed names like `stitch::skill` are normalized when the suffix matches the folder), root LICENSE/NOTICE files are copied and MCP/commands/hooks/rules files are listed as reference-only and never executed. `export-bundle` writes a portable Agent Skills `skills/<name>/SKILL.md` layout; nothing is auto-downloaded or auto-enabled.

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

Configured MCP servers expose their tools in the deferred catalog as
`mcp__<server>__<tool>`: discover with `tool_search`, inspect the compact input
schema with `tool_describe`, and call via `tool_call` (always `confirm` risk and
still subject to `allow`, `deny`, read-only mode and approvals). Raw
`mcp_servers`, `mcp_tools <server>` and `mcp_call <server> <tool> <json>` remain
available. Optional per-server settings: `allow`, `timeout`, `max_tools`,
`schema_max_chars`, `tool_cache_seconds`, `reconnect_attempts`,
`reconnect_backoff_seconds`, and `oauth.token_file` (injected into the stdio
server env as `MCP_OAUTH_TOKEN` / `MCP_AUTHORIZATION` without putting secrets in
config, prompts or status). `mcp_call` and virtual MCP calls follow the
permission policy.

Remote Streamable HTTP MCP servers use `url` instead of `command`/`args`
(JSON-RPC responses may be JSON or SSE; legacy SSE-only endpoints are rejected).
Remote requests pass through `security.network` egress policy, so add the host
to `security.network.allow` first. OAuth 2.0 authorization-code + PKCE with
automatic token refresh is built in:

```json
"mcp_servers": {
  "remote-example": {
    "url": "https://mcp.example.com/mcp",
    "oauth": {
      "client_id": "grid-client",
      "redirect_uri": "http://127.0.0.1:8765/callback",
      "scopes": ["mcp:read"]
    }
  }
}
```

```powershell
python grid_mcp.py auth remote-example   # prints the OAuth URL + state; saves run/mcp_oauth/remote-example.json after approval
python grid_mcp.py auth remote-example --code <CODE> --state <STATE>
python grid_mcp.py refresh remote-example
python grid_mcp.py tools remote-example
```

OAuth endpoints are discovered from RFC 9728/8414 metadata when not set
explicitly (`authorization_url` / `token_url`), and a dynamic registration
endpoint is used when present and no `client_id` is supplied. Tokens are saved
with user-only permissions and never printed or added to prompts.

Run GRID as a read-only MCP server for Claude Code, Codex, Cursor or OpenCode:

```powershell
python grid_mcp_server.py
```

It exposes system info, files, DNS, web, documents and skills — plus read-only
GRID helpers `memory_search` (local DuckDB atoms/scenarios/refs),
`storage_briefing` (never prunes), `life_status` (identity name, pause state
and counts only; no goal titles, commitments, diary or events) and
`skills_list`. It never exposes `/life` mutations, shell, writes, email,
radio, satellite or hardware.

**Connect OpenCode:**

```powershell
.\install_opencode_mcp.ps1
opencode mcp list      # ✓ grid connected
```

### Local-first Meeting Notes

Turn a local transcript or audio file into structured notes without bots or
cloud services. Notes live under `refs/meetings/<id>/` (`meeting.json`,
`notes.md`, `transcript.txt`, `transcript.json`) with a local SQLite FTS5 index;
`refs/meetings/` is protected from `ops prune`.

```powershell
# In chat/CLI slash command or via the meetings tool
/new_meeting = "/meeting import notes.srt --title \"Weekly sync\" --attendees \"Alice,Bob\""
/meeting new Weekly sync | [00:00] Alice: We decided to ship Friday. Action: Bob will update pricing by 2026-12-24.
/meeting transcribe recording.wav --title "Weekly sync" --language en   # local Whisper/faster-whisper only
/meeting search pricing
/meeting show <meeting-id>
/meeting apply <meeting-id> life [--goal]     # explicit Life commitments for open action items
/meeting calendar <meeting-id> out.ics        # local RFC 5545 calendar file
/meeting doctor
```

API: `GET /api/v1/meetings?q=...`, `GET /api/v1/meetings/<id>`,
`POST /api/v1/meetings`, `POST /api/v1/meetings/<id>/life`,
`POST /api/v1/meetings/<id>/calendar`. Read-only MCP exposes `meetings_search`,
`meetings_list`, `meetings_show`. Extraction is deterministic and offline
(summary, key points, decisions, action items with explicit owner/due, follow-ups,
risks, verbatim quotes with timestamps); nothing is invented and no transcript
leaves the machine. Optional Anarlog: export a transcript/JSON and use
`meetings import`; GRID never installs or runs Anarlog automatically.

### `DESIGN.md` and Design Review

Root [`DESIGN.md`](DESIGN.md) documents the real GRID graphite tokens from
`web/src/design.css`: colors, typography, spacing, radii/elevation, components,
motion, responsive breakpoints, accessibility, do/don't rules and an agent
prompt guide. The original `design-review` skill (also referenced by
`lean-planning` for UI work) provides a local human approval loop:

```powershell
python grid_design_review.py create --title "Landing hero" --brief "Two directions." --variants variants.json
python grid_design_review.py serve dr-20261222-... --port 8766   # loopback + random token, no auto-open
python grid_design_review.py decision dr-20261222-...
```

The review page renders 2-6 variants in `sandbox=""` iframes with strict
`Content-Security-Policy: default-src 'none'` previews; the user can comment,
edit name/description/notes/HTML, choose and approve. Approval writes
`refs/design_reviews/<session>/decision.json` and locks the session. No uploads,
scripts or external assets are allowed in previews.

### Original paper figures & motion/video skills

- `paper-figures` extends the Figures pack for LaTeX papers: multi-variant
  workflow/manifest, human selection, proofreading checklist, vector PDF/SVG/PNG
  export, LaTeX snippets and safe paper installation.
- `motion-video` plans deterministic local motion/explainer videos: storyboard
  JSON -> frame-accurate `timeline.json` + `captions.srt/.vtt` +
  `contact_sheet.json` via the stdlib `skill_library/motion-video/scripts/motion_qa.py`
  (`plan` and `qa` subcommands), local FFmpeg/GRID `video` rendering, local TTS,
  contact-sheet review and -14 LUFS/loudness QA. Optional pinned catalog entries
  (`explainer-video`, `cinetic-studio`) are separate references only.

### Approval-first Pilot Mode

Narrow local desktop assistance with fail-closed human control (default is
dry-run; the optional Windows local driver is never enabled automatically):

```powershell
python grid_pilot.py plan --title "Demo" --goal "Observe and type" --actions plan.json --dry-run
python grid_pilot.py plan --title "Demo" --actions plan.json --live --driver local
python grid_pilot.py request pilot-20261222-... all --sequence
python grid_pilot.py approve pilot-20261222-... ap1      # interactive y/N; sensitive actions get 3s cancel window
python grid_pilot.py run pilot-20261222-...
python grid_pilot.py cancel|pause|resume|stop|undo ...
```

The agent-facing `pilot` tool can only create dry-run plans, preview, request
approval, run already-approved actions and pause/stop/cancel; `approve`, `deny`,
`resume` and `undo` are refused as human-only. The authenticated host API adds
`/api/v1/pilot/sessions` + `/api/v1/pilot/sessions/<id>/action` for Desktop/Web
UI controls. `python grid_pilot_mcp.py` is a fail-closed local MCP endpoint
exposing only `pilot_status`, `pilot_preview`, `pilot_request_approval` (no
approve/run). Credential-like actions are refused; emails/phones/cards/SSN/
tokens are redacted in previews/status/audit/screenshot metadata; password
managers/banking/credential windows are blocked; screenshots can redact boxes
and OCR-matched PII. See [docs/PILOT_MODE.md](docs/PILOT_MODE.md) for the full
threat model and security review.

### Missions, verified outcomes, coding fleet, Landlock & REA evidence

See [docs/RELIABILITY_AND_SAFETY.md](docs/RELIABILITY_AND_SAFETY.md) for the
detailed contracts and configuration.

- **Mission budgets + rules:** `grid_core/missions.py` enforces per-run and
  per-day token, cost, wall-clock, tool-call and external-action limits, injects
  operating rules when `missions` is configured, checkpoints mission usage for
  resume/handoff, and hard-stops with a clear handoff when exhausted. Configure
  in `config.example.json` (`missions.per_run`, `missions.daily`,
  `missions.daily_file=run/missions/daily.json`, `missions.rules`).
- **Verified outcomes:** `grid_core/verified_outcomes.py` + `grid_outcomes.py`
  records only verification-gated outcomes (passing command or concrete
  evidence) under `refs/verified_outcomes.json`; skill usage now tracks
  verified successes and suggestions prefer proven strategies. Automatic
  detection records a verified outcome when a tool chain runs a passing
  verification command; DNA/skill changes still require human approval.
- **Coding-fleet reviewer:** `grid_core/coding_fleet.py` + `grid_fleet.py` create
  isolated detached git worktrees per agent/session under `run/fleet/`, capture
  reviewer cards (changed files, bounded diff + hash, optional passing test
  result and local screenshots) and apply only the exact human-approved diff to
  a clean repository at the same base commit (`git apply --index`). Worktree
  changes after approval fail closed.
- **Landlock doctor:** `ops doctor [--json]` / `python grid_ops.py doctor`
  reports Docker, execution backends and Linux Landlock status/ABI; `/security
  status` and `/api/v1/security` include `landlock`. `security.landlock.enforce:
  true` makes the explicit host backend fail closed when Linux Landlock cannot
  be applied (write-restricted workspace/temp roots); Docker remains the default.
- **Untrusted tool-output framing:** every tool result returned to the model
  (native or text protocol, plus subagent internal tool results) is wrapped in
  `<untrusted_tool_output tool="...">` with escaped delimiter tags and an
  explicit boundary note: tool/web/document/subagent content is data, cannot
  grant permissions, approve actions or change instructions/task.
- **REA evidence graph:** passive teardowns now write `evidence_findings.json`
  and `evidence_graph.json` (findings bound to SHA-256 artifacts, scope rule and
  exploration steps; asset/exploration views; per-target noise governor with
  request/asset/finding/time budgets). Inspect/verify/retest locally:

```powershell
python grid_rea_evidence.py summary refs/rea/<report-dir>
python grid_rea_evidence.py verify refs/rea/<report-dir>
python grid_rea_evidence.py findings|assets|exploration refs/rea/<report-dir>
python grid_rea_evidence.py retest refs/rea/<report-dir> --status resolved --note "fixed" --artifact headers.json
```

### Context compression (optional)

Headroom support compresses only non-system history/tool messages; system prompt and tool names stay intact:

```json
"life": { "compress_context": true }
```

Install with GRID's `install_package headroom-ai` (or `--install-missing`) and measure with `python evals/run_evals.py` before keeping it on.

---

## Local API and integrations

```powershell
.\.venv\Scripts\python.exe grid_agent.py --api --no-input
```

Default bind: `127.0.0.1:8771`. Every authenticated request uses `Authorization: Bearer <token>` from `run/api_token` (gitignored). `--api` asks a running resident to hand over DuckDB.

| Area | Endpoints |
|---|---|
| **Health / models / providers** | `GET /api/v1/health`, `GET/POST /api/v1/model`, `GET/POST /api/v1/provider`, `POST /api/v1/provider/models`, `GET /api/v1/commands`, `GET /api/v1/plugins`, `GET /api/v1/plugins/catalog`, `POST /api/v1/plugins/catalog/import`, `POST /api/v1/plugins/install`, `POST /api/v1/plugins/action`, `POST /api/v1/plugins/tool/run` |
| **Chat** | `POST /api/v1/agent` (`RunAgentInput` → SSE stream), `POST /api/v1/approvals/<id>`, `POST /api/v1/command` |
| **Durable runs** | `POST /api/v1/agent/resume` (SSE replay + live follow), `POST /api/v1/agent/steer`, `POST /api/v1/agent/cancel`, `GET /api/v1/agent/runs` (`active=1`, `threadId`), `GET /api/v1/agent/runs/<id>`, `POST /api/v1/agent/side` (one-shot side chat about a thread; no tools/run state) |
| **Threads** | `GET /api/v1/threads`, `GET /api/v1/threads/<id>`, `POST /api/v1/threads/clear` |
| **Tools & UI** | `GET /api/v1/tools`, `POST /api/v1/tools/run`, `GET /api/v1/ui/catalog`, `POST /api/v1/ui/action` |
| **Subagents / browser / voice** | `GET /api/v1/subagents`, `GET /api/v1/browser`, `GET /api/v1/voice`, `GET /api/v1/stt/status`, `POST /api/v1/stt/transcribe` |
| **Canvas / uploads** | `GET/POST /api/v1/canvas`, `POST /api/v1/uploads` (attachments/media, base64 JSON, max 15 MB) |
| **Memory** | `GET /api/v1/memory`, `GET /api/v1/memory/search?q=...`, `POST /api/v1/memory/add`, `POST /api/v1/memory/update`, `POST /api/v1/memory/forget` |
| **Life** | `GET /api/v1/life/status`, `POST /api/v1/life/start`, `/pause`, `/resume`, `/stop` |
| **Workflows** | `GET/POST /api/v1/meetings`, `GET /api/v1/meetings/<id>`, `POST /api/v1/meetings/<id>/life|calendar`; `GET/POST /api/v1/pilot/sessions`, `GET /api/v1/pilot/sessions/<id>[/audit]`, `POST /api/v1/pilot/sessions/<id>/action`; `GET/POST /api/v1/design-reviews`, `GET /api/v1/design-reviews/<id>`, `POST /api/v1/design-reviews/<id>/action` (comment/edit/approve); `GET/POST /api/v1/fleet/sessions`, `GET /api/v1/fleet/sessions/<id>[/screenshots/<name>]`, `POST /api/v1/fleet/sessions/<id>/action` (card/approve/deny/apply/stop/screenshot/cleanup; apply/cleanup require `confirm: true`) |
| **DNA** | `/api/v1/dna/rooms` (list/create), `/rooms/<id>` (+ `/events` SSE, `/messages`, `/ask`, `/gap`, `/propose`, `/stop`, `/archive`, `/unarchive`, `/delete`), `/proposals/<id>/diff`, `/proposals/<id>/approve|reject|request-changes`, `/api/v1/dna/generations` |
| **Pairing & web session** | `POST /api/v1/pair` (redeem code), `GET /api/v1/pair/code`, `POST /api/v1/pair/rotate`, `POST /api/v1/web/session`, `POST /api/v1/web/logout`, `GET /` + `/assets/*` (web client), `GET /models/grid_avatar.glb` |
| **Security & reports** | `GET /api/v1/security`, `POST /api/v1/security/preset`, `POST /api/v1/security/network` (allow/deny/remove), `GET /api/v1/apikeys`, `POST /api/v1/apikey`, `GET /api/v1/rea/reports`, `/reports/<id>`, `/reports/<id>/screenshot` |
| **Messaging gateway** | `GET /api/v1/gateway` (includes `channel_schema` for registered adapters and `durability` state counters), `POST /api/v1/gateway/send`, `POST /api/v1/gateway/channel` (write-only secrets), `POST /api/v1/gateway/inbound/<channel>` (JSON or form-encoded callbacks; timestamped HMAC, provider signatures like `X-Lark-Signature`/`X-Line-Signature`/`X-Twilio-Signature`, `X-Grid-Gateway-Secret`, or verification token when `require_signature` is false; no bearer required). Gateway state persists in `gateway.state_file` (default `refs/rea/gateway/state.json`) across restarts. |
| **Scheduled delivery** | `GET/POST /api/v1/schedules`, `POST /api/v1/schedules/<id>/run|pause|resume|remove` |
| **Updates** | `GET /api/v1/update/status`, `POST /api/v1/update/check`, `POST /api/v1/update/download`, `POST /api/v1/update/install` |
| **Host** | `POST /api/v1/shutdown` |

The AG-UI 1.0 stream follows `RUN_STARTED`, `STEP_STARTED`, `TEXT_MESSAGE_*`, `TOOL_CALL_*`, `ACTIVITY_*`, `CUSTOM`, `STEP_FINISHED`, `RUN_FINISHED`. Every durable run event carries a monotonically increasing `seq` and is saved under `run/main_runs/<runId>.json`; `/api/v1/agent/resume` replays events after `after` (or `?after=` for AG-UI SDK clients) and follows the live run. Dangerous tools emit `CUSTOM grid.approval_required` and persist the approval with the run, so it can be resolved from any connected client or after a host restart; steering emits `CUSTOM grid.steer_queued` / `grid.steer_applied` and is applied between model/tool steps; REA results emit `CUSTOM grid.artifact`; tool surfaces emit `CUSTOM grid.ui` component trees (never HTML/JS) with a plain-text fallback.

**LAN discovery:** a host on a LAN interface answers `GRID_DISCOVER` UDP broadcasts on port **8772**; Android derives the host URL from the packet source plus advertised port.

```json
"api": {
  "host": "127.0.0.1",
  "port": 8771,
  "token_file": "run/api_token",
  "threads_file": "run/api_threads.json",
  "runs_dir": "run/main_runs",
  "approval_timeout_seconds": 300
}
```

For phone access set `"host": "0.0.0.0"` and pair only on a trusted LAN.

**Server-driven UI (`grid.ui`)** — tool results and REA findings render as native cards, tables, key/value grids, charts, forms and artifacts in Desktop/Android/Web/TUI, using the locked catalog `markdown · table · keyValue · card · button · form · select · approval · artifact · chart`. Every surface carries a fallback string; unknown components degrade to text.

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

Current suite: **1003 tests** (including Playwright browser tests that auto-skip when Playwright/Chrome is unavailable), **22 Android tests**, **19 shared Kotlin tests**, **51/51 routing evals**, desktop compile, Android debug APK, and an Android emulator smoke test (Pixel 8, API 36) covering pairing-only setup, LAN discovery, activity counters, first-run setup, streaming chat, tool cards, command/subcommand autocomplete, server-command routing, thread reset/replay, model switching, copy buttons, full-chat copy, token meter and token persistence across restart. Concurrency/scale coverage lives in `tests/test_scale_concurrency.py` (parallel API runs, SSE writes, pairing races, thread store and DuckDB writes); local load benchmarks live in `tools/bench_load.py` and `tests/test_load_benchmarks.py`.

CI runs on every push and pull request: a Windows job (web build, syntax checks, secret scan, Python tests, routing evals, wheel with bundled web/skills, portable bundle) and an Ubuntu job (shared Kotlin tests, desktop compile, Android unit tests and debug APK).

---

## Repository guide

| Path | Purpose |
|---|---|
| `grid_agent.py` | Main CLI, backend lifecycle, Life wiring and runtime bootstrap |
| `grid_tui.py` | Textual terminal workspace (Chat / Life / DNA / Tools / Meetings / Pilot / Reviews) + host client; Life/DNA/tools/workflow/host-API mixins live in `grid_core/tui_*.py` |
| `grid_orchestrator.py` | Prompt construction, intent routing and multi-turn tool execution |
| `grid_tools.py` | Tool registry, registrations, dependencies and tool implementations |
| `grid_api.py` | AG-UI HTTP/SSE host, web session server, pairing and static server |
| `grid_core/` | Shared runtime: memory/search, planner, refs FTS5, audit, security, sandbox, subagents, browser, voice, STT, gateway, scheduler, updater, paths, config |
| `grid_life.py`, `grid_awake.py`, `grid_resident.py` | Persistent Life, autopilot and always-on resident |
| `grid_dna.py`, `grid_dna_skills.py`, `dna_cli.py` | DNA rooms, Level 2 staging/validation/apply, generations and CLI |
| `grid_db.py`, `grid_pb.py` | DuckDB primary store and optional PocketBase mirror |
| `grid_osint.py`, `grid_rea.py`, `grid_satellite.py`, `grid_radio.py`, `grid_micro.py`, `grid_vision.py`, `grid_flight.py` | Field capability engines |
| `grid_ui.py`, `grid_subcommands.py` | Server-driven UI catalog and slash subcommand metadata |
| `grid_skills.py`, `grid_skilldocs.py`, `skill_cli.py`, `skill_library/` | Agent Skills, portability/bundle import-export, and bundled skills (`figures`, `paper-figures`, `motion-video`, `context-diet`, `design-review`, `meeting-notes`, `pilot-mode`, ...) |
| `grid_mcp.py`, `grid_mcp_server.py`, `grid_pilot_mcp.py`, `install_opencode_mcp.ps1` | MCP client (stdio + remote HTTP/OAuth), read-only GRID server and fail-closed Pilot MCP endpoint |
| `DESIGN.md`, `grid_design_review.py` | Graphite design system source for agents and local sandboxed Design Review server |
| `grid_meetings.py`, `grid_core/meetings.py` | Local-first Meeting Notes store, extraction, FTS5, Life/.ics export and CLI/tool |
| `grid_pilot.py`, `grid_core/pilot.py` | Approval-first Pilot Mode state machine, local Windows driver, audit and redaction |
| `grid_fleet.py`, `grid_core/coding_fleet.py` | Worktree-isolated coding fleet reviewer cards and approval-gated apply |
| `grid_core/missions.py`, `grid_core/verified_outcomes.py`, `grid_core/landlock.py`, `grid_core/rea_evidence.py`, `grid_core/untrusted.py` | Mission budgets/rules, verified outcomes, Landlock doctor/enforcement, REA evidence graph/noise governor, untrusted-output framing |
| `grid_docs.py`, `grid_google.py`, `grid_sheets.py`, `grid_telegram.py`, `grid_agent_social.py` | Documents, Google, Telegram and Moltbook integrations |
| `grid_ctf.py`, `grid_game.py` | Local CTF range and GRADDR / MiniGrid game worlds |
| `grid_video.py`, `grid_research30.py`, `grid_cli_harness.py`, `grid_machines.py`, `grid_plugin_catalog.py`, `grid_ops.py` | Bundled local video editor, last-30-days research, CLI-Anything catalog/runner, named SSH/Docker machines, catalog importer and ops hygiene |
| `grid_core/subagent_jobs.py`, `grid_core/dna_drafts.py`, `grid_core/skill_usage.py`, `grid_core/plugin_catalog.py`, `grid_core/ops.py` | Background subagent jobs, auto-drafted human-approved DNA proposals, skill usage, license-checked catalog import, audit/storage/diagnostics |
| `third_party/` | Pinned upstream engines/registries/licenses (ffmpeg-skill, last30days-skill, Claude-BugHunter, Superpowers, CLI-Anything, PocketBase notices) |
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
- **[Resilience & ops](docs/RESILIENCE_AND_OPS.md)** - channels + voice notes, scheduler/subagent resilience, remote machines, learning loop + catalog, security audit/storage/diagnostics.
- **[Prompt, tools & context](docs/PROMPT_AND_TOOLS.md)** - compact prompt budget, deferred tool discovery, native core-tool calling, progressive skills, result offload and `/compact` checkpoints.
- **[Ecosystem integrations](docs/ECOSYSTEM_INTEGRATIONS.md)** — bundled ffmpeg-skill video editor, last30days research, Claude-BugHunter + Superpowers skills, CLI-Anything harnesses, licenses, pinned commits and safety defaults.
- **[Client parity contract](docs/client-parity.md)** — expected capabilities and deliberate exclusions for TUI, Desktop, Android and Web.
- **[ADR-0001: GRID v3](docs/ADR-0001-grid-v3.md)** — architecture and autonomy decisions.
- **[ADR-0002: KMP agent UI](docs/ADR-0002-kmp-agent-ui.md)** — desktop/Android protocol, pairing and storage.
- **[ADR-0003: DNA evolution](docs/ADR-0003-dna-evolution.md)** — staged skill evolution and approval model.
- **[CHANGELOG.md](CHANGELOG.md)** — release history.
- **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)** — third-party components and licenses.

---

## License

GRID is **MIT-licensed** — see [LICENSE.md](LICENSE.md). PocketBase and other third-party components keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [third_party/pocketbase/LICENSE.md](third_party/pocketbase/LICENSE.md).
