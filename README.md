<div align="center">

# GRID v3

### General Reconnaissance & Intelligence Dashboard

*Local-first AI agent with **GRID Life** — a persistent agent with goals, a diary and a heartbeat — plus human-approved DNA skill evolution, an 89-tool reconnaissance stack, a four-tab terminal workspace, and Compose Desktop/Android clients.*

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/) [![Tools](https://img.shields.io/badge/89%20Tools-Recon%2FRadio%2FSAT%2FIoT-orange.svg)](README.md) [![TUI](https://img.shields.io/badge/TUI-Terminal%20Workspace-4B8BBE.svg)](#install-and-run-the-tui) [![Desktop + Android](https://img.shields.io/badge/Desktop%20%2B%20Android-Compose%20Multiplatform-7F52FF.svg)](clients/) [![AG-UI 1.0](https://img.shields.io/badge/AG--UI-1.0-00FF88.svg)](docs/ADR-0002-kmp-agent-ui.md) [![Local-First](https://img.shields.io/badge/Local--First-Optional%20Sync-green.svg)](README.md) [![User Manual](https://img.shields.io/badge/User%20Manual-GRID_Tools_Test_Guide-blueviolet.svg)](GRID_Tools_Test_Guide.docx)

</div>

> 📘 **New to GRID?** Download the **[GRID Tools Test Guide](GRID_Tools_Test_Guide.docx)** — the full manual with command reference, tool descriptions, and examples.

---

## ✨ What is GRID?

GRID is a self-aware agent that runs locally and can operate from four surfaces:

- **Terminal workspace (TUI)** — `grid` / `python grid_tui.py`: Chat, Life, DNA and Tools tabs with streaming, approvals, rich tool cards, themes, file attach/drop and full local command parity
- **Classic terminal host** — `python grid_agent.py`
- **Compose Desktop** — native chat, approvals, provider setup and thread replay
- **Android companion** — the same host over your LAN

It combines **16 capability groups** — OSINT, network recon, authorized REA, SDR/radio, satellite tracking, microcontroller IoT, computer vision, agent platforms, automation and more — under one conversational interface. Use a local **Ollama** model, **LM Studio**, **OpenRouter**, or **OpenAI**; switching providers does not restart the host.

Memory is layered and local: a durable user profile, DuckDB atoms/scenarios, raw transcript, and offloaded tool refs. The desktop adds persisted threads, native tool surfaces, token/time meters, copy buttons, a stop control, and slash-command + subcommand autocomplete. The TUI adds the same local runtime in a terminal, with an in-process API host, light/dark themes and DNA room chat. **[Install and run the TUI →](#install-and-run-the-tui)**

## 🌱 GRID Life at a glance

GRID Life is the persistent-agent layer: it keeps its own clock, goals and history between conversations.

| Capability | What it does |
|---|---|
| **Identity** | A named persona with voice, values and boundaries, stored locally. |
| **Goals & commitments** | Self-directed goals, one-shot or ongoing, plus promises with due dates. |
| **Heartbeat** | Wakes on a timer, works through goals, rests during quiet hours. |
| **iLog & diary** | Every action is logged, and GRID writes a first-person diary about what it did. |
| **Messages** | Questions and updates wait for you instead of disappearing. |
| **Desktop, Android + Web controls** | Start, Pause/Resume and Stop, with a live feed and Status/Goals/Diary tabs. |
| **Autonomy policy** | Normal tools run without prompts; deletion, disk/format and shutdown still ask first. |
| **Model tiers** | e2b for chat, e4b for life, 35B+ for full autonomy. |

The terminal, desktop and phone all share the same `grid_data.duckdb`. Read the [full Life guide](#grid-life) for commands, permissions, resident mode and autostart.

### New in this build

- **Terminal workspace (TUI)**: a four-tab Textual workspace with streaming chat, Life controls, DNA rooms and a searchable tool browser. It includes rich tool/artifact cards, modal approvals, light/dark themes, `/` completion, file attach and drag/drop, a command palette, a per-launch working directory (`/cwd`, `/cd`), and copy/selection helpers.
- **Readable activity rail**: an adaptive wider panel, compact one-line tool inputs, spaced result cards, and artifact previews only when a real file path is present instead of a card for every tool event.
- **Live run feedback**: an animated thinking/working line with elapsed seconds, plus live counters for commands, edits, thoughts, reads and tools. The final summary stays above the composer until the next run, and the streaming panel is scrollable with tail-follow that pauses when you scroll up.
- **One tab-aware composer**: Chat, Life, DNA and Tools share a single input. On DNA, plain text posts to the room, `@grid` asks GRID to reply and `@opencode` wakes OpenCode; typing on another tab can no longer leak into Chat.
- **Full local command parity**: classic slash commands, `/apikey`, provider/model switching, memory, skills and DNA forms all work without `--api`. `/host start` serves desktop/Android from inside the TUI, with a shared run lock.
- **Investigation follow-ups**: “search again” and “this topic” resolve against recent conversation instead of being searched literally; recent results are cached, and “what have you searched?” lists the session's queries. News questions use `web_search`; OSINT is reserved for concrete domains, IPs, emails, phones and usernames.
- **Web Command Deck**: a new browser UI served same-origin by `grid_api.py` at `http://127.0.0.1:8771/` with pairing-code login and an HttpOnly `SameSite=Strict` session cookie (the host token never enters browser storage). It ships a rigged, fully animated 3D GRID avatar (half-body in the deck, full-body on the reactor dais in fullscreen) plus the Three.js/R3F core orb for login/fallback, streaming chat, threads, approval cards, artifacts, a real tool dock + quick runner, provider & model switching (Ollama, LM Studio, OpenRouter, OpenAI; base URL + cloud API key entry + model list/filter), slash command palette, browser TTS with voice/gender controls and optional host `/voice` playback, plus full **Life** (autopilot controls, feed, status/goals/diary) and **DNA** (rooms, live messages, gaps, Level 2 proposal review/diffs, generations) workspaces. Built with React + TypeScript + Vite; static bundle lives in `web/dist`.
- **Local voice/TTS**: the `voice` tool speaks replies on the host with built-in OS speech engines (Windows SAPI, macOS `say`, Linux `espeak-ng`), lists voices, saves WAV/AIFF artifacts, stops playback and supports `voice.auto_speak` for automatic reply readout across the TUI, classic CLI and API host. `/voice status|voices|speak|save|stop|auto` works everywhere; no microphone capture/STT is enabled.
- **Browser automation**: optional Playwright-backed `browser` tool uses system Chrome/Edge when present, keeps a persistent session in a dedicated worker thread and exposes `open`, `text`, `html`, `links`, `click`, `fill`, `select`, `press`, `wait`, tabs, `screenshot` and `pdf`. Every top-level and subresource request follows `security.network`; blocked requests abort and are reported. `screenshot`/`pdf` emit artifacts for desktop/Android cards. `/browser ...` works across the TUI, desktop and Android.
- **Subagents**: the `subagent` tool spawns bounded isolated workers (`researcher`, `coder`, `reviewer`, `planner`, `general`) with fresh context, role-scoped tools, depth/turn/time/concurrency limits and DuckDB run history. `/subagents status|roles|history|run <role> | <task>` works across the TUI, desktop and Android.
- **Tool results in chat**: if the final answer omits a substantial OSINT/search/document result, the TUI adds a compact preview in chat and points to the activity rail for the full output.
- **Searchable refs**: large tool outputs are indexed locally with SQLite FTS5. `ref_search`/`/ref search` returns matching ref IDs and snippets, and `ref_read` pulls the full result back without loading everything into the conversation.
- **Deterministic planner**: file-location questions, vague search follow-ups, explicit app launches and natural-language OSINT requests now go through `grid_core/planner.py` before the legacy phrase table.
- **Security audit**: every tool call is appended to `logs/audit.jsonl` with redacted, truncated input/output previews; `GRID_AUDIT=off` disables it.
- **Structured tool contracts**: tool results now emit a `grid.tool` event with typed sources, artifact paths, error state and character counts; the TUI adds source domains and artifacts to its cards instead of re-parsing text.
- **One-command setup**: `install_grid.ps1` / `install_grid.sh` create the venv, install dependencies, create config and install launchers in one step.
- **Package boundary and runtime home**: planner/refs/audit/tool-result modules now live under `grid_core/`; `grid_core/paths.py` bootstraps a config/data home for wheel runs, and CI builds a wheel with `share/grid` skills and config data.
- **Portable bundle**: `tools/build_bundle.py` produces `dist/GRID-<version>.zip` from tracked files only, excluding config, refs, run data, logs, caches and untracked personal skills.
- **Thread-safe DuckDB access**: `GridDB` now hands each worker/UI thread its own DuckDB cursor connection. GRID Life reads from the TUI timer no longer collide with the Life heartbeat, fixing `ResourceInUseException` during long runs.
- **Autopilot isolation**: chat-only shortcuts (such as “what have you searched?”) no longer fire on the autopilot’s wake prompt, so Life goals execute tools instead of returning search history every cycle.
- **Monolith split**: the tool registry/implementations and registration calls moved to `grid_tools.py`, the prompt/routing/tool-turn engine moved to `grid_orchestrator.py`, and shared config/text/dependency helpers moved to `grid_core/`. `grid_agent.py` is now the CLI, backend and life-runtime bootstrap that binds only live process state into the extracted modules.
- **Golden investigation tests**: offline Raxaul scenarios assert the right tool choice, date/source citations, and the “no confirmed construction start date” caveat.
- **Launchers and packaging**: `grid.cmd` / `grid.sh` run from a clone; per-user installers add the `grid` command and desktop/Start Menu shortcuts; `pip install -e .` exposes `grid`, `grid-tui` and `grid-agent`.
- **GRID Life**: a persistent local agent with identity, goals, commitments, heartbeat, iLog, diary and messages. Start, pause, resume and stop it from the desktop or Android; normal work runs without prompts, while deletion, disk/format and shutdown still ask first.
- **DNA Level 2**: a shared room where you, GRID and OpenCode can propose skills, inspect diffs and test output, request changes, and approve or reject adoption. Approved skills are staged, tested, verified, recorded in `refs/dna/generations/` and applied only under `skills/`.
- **DNA controls**: live SSE, scoped `run/dna_token`, per-room turn/token budgets, a dedicated Stop, room archive/delete, generation history, and Android review notifications.
- **Desktop + Android clients** over AG-UI 1.0 (HTTP + SSE), with a shared Kotlin client.
- **First-run setup**: choose provider, load models, write `config.json`, and start the local host from the desktop.
- **Provider switching** in the sidebar: Ollama, LM Studio, OpenRouter, OpenAI.
- **Thread history and replay**, including persisted tool cards; click a thread while a run is streaming to stop and reload it.
- **Server-driven UI** (`grid_ui.py`): tool results and REA findings render as native cards, tables, key/value grids, charts and artifacts with a plain-text fallback.
- **Slash subcommands** for `/social`, `/ctf`, `/rea`, `/satellite`, `/radio`, `/micro`, `/osint`, `/gcal`, `/gsheet`, `/jobs`, `/life`, `/dna`, `/memory`, `/security`, `/subagents`, `/browser`, `/voice`, `/persona` and `/pb`.
- **PocketBase** is now available from `--api` mode as an optional mirror; **DuckDB** remains the primary memory/analytics store.

### Current status

- **Level 2 is complete** for the DNA evolution loop. Level 3 core-code evolution is intentionally out of scope.
- Python suite: **493 tests** (including 3 Playwright browser tests that auto-skip when Playwright/Chrome is unavailable). Shared Kotlin tests, desktop compile, Android unit tests and the debug APK build run in CI alongside the Python suite.
- The default checkout exposes **89 tools**: 86 built-in tools plus 3 bundled GRID-native skills. `ref_search` searches the local refs index; the live count in the status bar grows when you adopt more skills.
- Credentials stay out of git: `config.json`, `run/`, `logs/`, `refs/`, `opencode.jsonc` and `clients/local.properties` are ignored. OpenCode/CLI use the scoped `run/dna_token`, which only reaches `/api/v1/dna/*`.

### Security and local data

- Never commit `config.json`, `run/`, `logs/`, `refs/`, `opencode.jsonc` or `clients/local.properties`; `.gitignore` already excludes them.
- `run/api_token` is the full host token; `run/dna_token` is scoped to `/api/v1/dna/*` and is what `dna_cli.py` and OpenCode use by default.
- `python tools/check_secrets.py` scans every tracked file for credential-shaped values and runs in CI on each push.
- Tool calls are appended locally to `logs/audit.jsonl` with truncated, redacted input/output previews. Set `GRID_AUDIT=off` to disable it or `GRID_AUDIT_LOG` to choose another path.
- **Safe-by-default network egress**: `security.network.mode` defaults to `allowlist` with GRID's built-in service hosts allowed; arbitrary hosts are blocked until added. `open` and `deny` modes, suffix patterns (`*.example.com`), CIDR and deny overrides are supported. `web_fetch`, `web_search`, `http_request`, URL-backed `data_analyze`, OSINT and REA enforce it (OSINT targets and authorized REA hosts are temporarily allowed for that operation).
- **Safe-by-default shell sandbox**: `security.sandbox.mode` defaults to `auto`: Docker is used when available, and commands fail closed when Docker is missing. `host` is the explicit trusted-local override. The container gets a workspace mount, CPU/memory/PID limits, `--cap-drop ALL`, `no-new-privileges` and `--network none`.
- **One-click policy**: the Tools tab on desktop has **Trusted local** / **Safe mode**; Android has a Security dialog; `POST /api/v1/security/preset` flips the presets.
- If a real key was ever pasted into a tracked file, rotate it first. Removing it from the current tree is not enough because it remains in git history.

```json
"security": {
  "network": {
    "mode": "allowlist",
    "allow": ["localhost", "127.0.0.1", "duckduckgo.com", "*.wikipedia.org"],
    "deny": [],
    "allow_loopback": true,
    "allow_private": true
  },
  "sandbox": {
    "mode": "auto",
    "image": "python:3.12-slim",
    "network": "none",
    "memory": "512m",
    "cpus": "1"
  }
}
```

---

## 🖥️ Desktop & Android at a glance

```text
┌──────────────────────────────┐        HTTP + SSE         ┌──────────────────────────────┐
│ Compose Desktop / Android    │ ────────────────────────▶ │ Python host (--api)          │
│ - chat, threads, approvals   │                           │ - GridAPIServer              │
│ - provider setup             │ ◀──────────────────────── │ - orchestrator + tools       │
│ - native server-driven UI    │        AG-UI events       │ - DuckDB + thread store      │
└──────────────────────────────┘                           └──────────────┬───────────────┘
                                                                          │
                                                          Ollama / LM Studio / OpenRouter / OpenAI
```

The desktop is not a mock UI: it launches the real Python host, streams real tool events, and can stop the host with `/shutdown`. The Android app uses the same API and token.

---

## 🧠 The New: Layered Memory Engine

The latest release adds a real memory system that works across sessions with **zero new dependencies** (DuckDB keyword recall, fully local).

| Layer | What it holds | Where it lives |
|---|---|---|
| **L3 · User profile** | Durable facts & preferences about you | `grid_persona.md` |
| **L2 · Scenarios** | Summaries of completed tasks | DuckDB `memory_scenarios` |
| **L1 · Atoms** | Standalone factual statements | DuckDB `memory_atoms` |
| **L0 · Transcript** | Raw conversation | `memory.md` |
| **Refs** | Full verbatim tool outputs (offloaded) | `refs/<id>.md` |

**How it works:**
- **User profile first**: `grid_persona.md` is injected into every turn as the `USER PROFILE` block, before technical memory. The model is told to use it and not ask you to repeat yourself.
- **Every 5 turns**, GRID silently runs one LLM distillation pass over recent history via `Recaller.distill()` — extracting atomic facts, task scenarios, and durable **user** facts. System specs, IPs and tool output are excluded from the profile.
- **Remember lines**: when the model spots a durable fact about you, it can append `REMEMBER: <fact>`. The harness stores it and hides the line from the reply.
- **On every turn**, `_build_messages()` injects the profile plus *only the memories relevant to the current request* (hybrid recall) alongside your recent turns — so context stays lean and relevant, not bloated.
- **Provenance and tombstones**: every L1 atom, L2 scenario, ref and profile fact records where it came from (session, turn range, source kind, message/ref, origin model, confidence) in `memory_provenance`. Forgetting an item writes a `memory_tombstones` row, removes its embedding and blocks distillation/backfill from recreating it. Editing an atom updates its provenance and clears its embedding.
- **Semantic + keyword recall**: atoms, scenarios and refs are embedded locally when possible (`memory.semantic.provider: "auto"` tries Ollama `nomic-embed-text`, then falls back to a deterministic offline hash embedding). `hybrid_search_memory` blends keyword score, cosine similarity and layer weights. Exact IDs/dates still work through keyword fallback.
- **Tool-output offload**: verbose tool results (>800 chars) are written whole to `refs/`; the model is handed a short preview + a reference id it can pull the full output from on demand — dramatically cutting token usage on long chains.

**Memory commands & tools:**

| Command / Tool | Purpose |
|---|---|
| `/memory` | Show memory stats (atoms / scenarios / refs / profile / tombstones / embeddings) |
| `/memory list` | List stored memory with provenance |
| `/memory search <query>` | Hybrid keyword + semantic recall |
| `/memory <query>` | Recall memories relevant to a query |
| `/memory add <fact>` | Save a durable fact about you to the profile |
| `/memory profile` | Show the full user profile |
| `/memory forget <fact>` | Remove matching profile facts (tombstoned) |
| `/memory forget-item <layer> <id> [text]` | Forget an atom, scenario, ref or profile fact with a tombstone |
| `/memory edit <atom_id> <new text>` | Edit an atom and mark its provenance edited |
| `/memory tombstones` | Inspect recent deletion tombstones |
| `/memory build-profile` | Mine previous chats for durable user facts |
| `/memory clear` | Reset the technical memory store (profile untouched) |
| `/memory clear-profile` | Clear the user profile |
| `remember that ...` | Chat shortcut for `/memory add` |
| `forget that ...` | Chat shortcut for `/memory forget` |
| `/ref <id>` | Read a full offloaded tool output |
| `/ref search <query>` | Search offloaded tool outputs (SQLite FTS5) |
| `memory_recall` | Tool — search layered memory for context |
| `memory_status` | Tool — memory layer health |
| `ref_read` | Tool - pull an offloaded ref by id |
| `ref_search` | Tool - search offloaded refs by keyword and return matching ids + snippets |

The profile refuses credentials, API keys, passwords and secrets. You can also edit `grid_persona.md` directly; it is read again on the next turn.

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

The memory API exposes `GET /api/v1/memory`, `GET /api/v1/memory/search?q=...`, `POST /api/v1/memory/update` and `POST /api/v1/memory/forget`. The local harness reads `memory_provenance`, `memory_tombstones` and `memory_embeddings` alongside the existing L0–L3 and refs tables.

### Subagents

Subagents are bounded local workers delegated by the main agent through the `subagent` tool. Each run starts with a fresh context (no parent transcript, no automatic profile writes), receives only its role's tool allowlist, and returns only its final summary to the parent.

| Role | Tools | Use |
|---|---|---|
| `researcher` | web search/fetch, HTTP, OSINT, YouTube, weather, refs, memory recall | gather and cite evidence |
| `coder` | workspace read/write, directory/search, `run_command`, `run_code`, data analysis | inspect, edit and verify code |
| `reviewer` | read-only files, documents, data analysis and memory refs | review code, data or plans |
| `planner` | none | break a task into an ordered plan |
| `general` | research + read + coding allowlists | general delegated work |

- **Input format**: `subagent <role> | <task>`, for example `subagent researcher | compare three sources on X`. `subagent list` shows roles and limits.
- **Safety**: nested subagents are blocked by `max_depth`, turns and output size are capped, cancellation is honored, and every inner tool still goes through the active permission policy plus safe-by-default network/sandbox controls. Mutating roles require approval on the explicit `/api/v1/tools/run` endpoint.
- **Run history**: each run is stored in DuckDB table `subagent_runs` with role, task, status, tool calls, result preview, duration and depth.
- **Commands**: `/subagents` (status), `/subagents roles`, `/subagents history`, `/subagents run <role> | <task>`.
- **API**: `GET /api/v1/subagents` returns the active policy, roles, counts and recent runs.

```json
"subagents": {
  "enabled": true,
  "max_depth": 1,
  "max_turns": 8,
  "timeout_seconds": 180,
  "max_input_chars": 6000,
  "max_output_chars": 12000,
  "max_concurrent": 2
}
```

### Browser automation

The `browser` tool drives a persistent headless browser session through optional Playwright. GRID prefers an installed system Chrome/Edge when available (`engine: "auto"`), so downloading Chromium is optional.

```powershell
# optional Python package (system Chrome/Edge is then enough)
.\.venv\Scripts\python.exe -m pip install playwright
# only needed when no system Chrome/Edge is installed
.\.venv\Scripts\python.exe -m playwright install chromium
```

`/browser status` checks the package, detected browser, policy and active session. Browser commands:

| Command | Purpose |
|---|---|
| `open <url>` / `newtab [url]` | Navigate the current tab or open another tab |
| `tabs`, `tab <n>`, `closetab [n]`, `close` | Manage tabs and close the browser |
| `back`, `forward`, `reload`, `info` | History and current URL/title/tabs |
| `text [selector]`, `html [selector]`, `links [selector]` | Read page content (bounded and truncated) |
| `click <selector>` | Click an element with automatic waiting |
| `fill <selector> \| <value>`, `select <selector> \| <value>`, `press <key>` | Forms and keyboard input |
| `wait <ms\|selector>` | Wait for a timeout or a visible element |
| `screenshot [path]`, `pdf [path]` | Save under `refs/browser/` by default; emits `grid.artifact` events |

Safety and lifecycle:
- **Egress enforced twice**: navigation is rejected before launch if the URL is not allowed, and every browser HTTP(S) request (including subresources and redirects) is intercepted and aborted when blocked by `security.network`. Reports note how many requests were blocked.
- **Permissions**: `browser` is classified external. Read-only inspection commands (`status`, `text`, `html`, `links`, `tabs`, `info`, `screenshot`, `pdf`, `close`) are allowed by read-only policy; navigation, clicking and form entry ask for approval in ask mode.
- **Persistent worker**: the Playwright session runs on one dedicated thread and is shared by the TUI, API host and tool workers. `close` releases the browser; `browser.enabled` can disable the feature.

```json
"browser": {
  "enabled": true,
  "headless": true,
  "engine": "auto",
  "executable_path": "",
  "timeout_seconds": 30,
  "viewport_width": 1280,
  "viewport_height": 800,
  "user_agent": "",
  "ignore_https_errors": false,
  "screenshot_dir": "refs/browser",
  "full_page_screenshots": false,
  "max_text_chars": 12000,
  "max_links": 100
}
```

The API exposes `GET /api/v1/browser` for status and `POST /api/v1/command` for `/browser ...`.

### Voice and TTS

GRID can speak locally with no cloud dependency by using the OS speech engine:

| Platform | Engine | Notes |
|---|---|---|
| Windows | `sapi` | Built-in `System.Speech` via PowerShell; no install needed |
| macOS | `say` | Built-in; voices from `say -v '?'` |
| Linux | `espeak` | Uses `espeak-ng` or `espeak` if installed |

Commands and tool input:

| Input | Purpose |
|---|---|
| `voice status` / `/voice status` | Engine, configured voice, active playback, auto-speak and voices |
| `voice voices` | List installed voices; configured voice marked `*` |
| `voice speak <text>` | Play speech on the host speakers in the background |
| `voice save [path] \| <text>` | Save speech as WAV (AIFF on macOS); defaults to `refs/voice/`; emits `grid.artifact` |
| `voice stop` | Stop current playback |
| `voice auto on\|off` | Enable/disable automatic readout of chat replies |
| `voice gender male\|female\|any` | Pick the first installed matching-gender voice (clears an explicit voice override) |
| `voice set <voice>` | Choose a specific installed voice by name (partial name if unique) |
| `voice help` | Usage reference |

- **Auto-speak**: with `voice.auto_speak: true` (or `/voice auto on`), final replies from the TUI, classic CLI and API host are read aloud automatically. Default is **off**.
- **Voice selection**: `voice.gender` accepts `male`, `female` or `any`. When no explicit `voice.voice` name is set, GRID selects the first installed voice matching that gender (Windows SAPI reports gender directly; espeak reports M/F; macOS common `say` voices are mapped by name). Use `/voice gender male|female|any` to switch or `/voice set <name>` for a specific voice. An explicit voice name overrides gender unless `/voice gender` clears it.
- **Permissions**: `voice` is `local_write`; `status`, `voices`, `stop` and `help` are read-only and allowed in read-only mode. `speak`/`save` ask for approval in ask mode when invoked by the model. `/voice` slash commands are explicit user actions.
- **Privacy**: this slice is **text-to-speech only** — there is no microphone capture or speech-to-text. Playback and voice listing stay local on the host machine; Android/desktop receive text and audio artifacts, while host playback occurs on the machine running the GRID host.
- **Config**:

```json
"voice": {
  "enabled": true,
  "engine": "auto",
  "voice": "",
  "gender": "any",
  "rate": 0,
  "volume": 100,
  "max_chars": 4000,
  "timeout_seconds": 60,
  "output_dir": "refs/voice",
  "auto_speak": false
}
```

The API exposes `GET /api/v1/voice` for status and voices, and `POST /api/v1/command` for `/voice ...`.

### DuckDB vs PocketBase

They are separate layers, not alternatives.

| | **DuckDB** | **PocketBase** |
|---|---|---|
| What it is | Embedded analytical database | Optional external REST service |
| Runs as | In-process library | `pocketbase.exe` on `127.0.0.1:8090` |
| File/location | `grid_data.duckdb` | `pb_data/` + admin UI |
| Required? | Core memory/analytics when installed | Optional mirror/admin surface |
| Tables/collections | `tool_logs`, `web_cache`, `scan_results`, `sessions`, `memory_atoms`, `memory_scenarios`, `memory_refs`, `memory_provenance`, `memory_tombstones`, `memory_embeddings`, `subagent_runs` | `conversations`, `artifacts`, `settings` |
| Used by | `Recaller`, `/memory`, `/ref`, `db_query`, `db_analytics`, tool logging | `/pb`, `pb_status`, `pb_sync`, `pb_upload` |
| Network | None | Loopback REST |
| Primary data? | **Yes** for layered memory, logs and refs | **No** — a sync/backup/inspection mirror |

DuckDB is the primary local store. The profile lives in `grid_persona.md`, the transcript in `memory.md`, offloaded tool outputs in `refs/`, and atoms/scenarios/refs in DuckDB. PocketBase mirrors recent conversations, artifacts and settings for its admin UI and optional external use.

PocketBase does **not** need the Python `pocketbase` package. `grid_pb.py` talks to the PocketBase binary over HTTP using `requests`; the binary is downloaded with `/pb install` and started with `/pb start`. In `--api` mode the manager is now initialized lazily, so `/pb status`, `/pb start`, `/pb stop`, `/pb install` and `/pb sync` work from the desktop. The default admin credentials are `admin@example.com` / `change-me-password`; change them before exposing the service.

*Inspired by the layered-memory approach popularised by agent frameworks such as Hermes and OpenClaw and TencentDB Agent Memory — humanlike memory, not a bigger scratchpad.*

---

## 🥊 GRID vs Hermes vs OpenClaw — where each fits

Last checked: **December 16, 2026**. Hermes Agent is at [v1.0.4](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.4) (Dec 14, after the [v1.0.0 “Olympus” release](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.0) on Dec 8) and OpenClaw is at [v2026.12.12](https://github.com/openclaw/openclaw/releases/tag/v2026.12.12) (Dec 15). Hermes v1.0 shipped a redesigned Desktop + Webapp, Hermes Cloud machines, login startup, live channel changes, a self-managing prompt cache, resumable subagents and a ~2,900-entry plugin catalog; OpenClaw's latest releases focus on multi-agent reliability, idle compaction and automatic memory summaries, messaging/automation delivery and its native apps/nodes. Both are broader than the old “coding vs messaging” split, so this table compares what each is actually built for.

| Capability | **GRID v3** | **Hermes Agent v1.0.4** | **OpenClaw v2026.12.12** |
|---|---|---|---|
| **Primary focus** | Local-first **life + recon/field-ops** host with desktop, Android and web | Self-improving generalist for coding, knowledge work and servers | Messaging-first personal assistant and Gateway |
| **Persistent autonomy** | **GRID Life**: identity, goals, commitments, heartbeat, iLog, diary and waiting messages; Start/Pause/Resume/Stop from desktop, Android and web | Cron, gateway, subagents, background runs and **start-at-login**; personality via SOUL.md/Bot Mode; Hermes Cloud machines; no dedicated life simulation/diary layer | Heartbeat, cron/automations, proactive sessions, idle compaction and automatic memory summaries; soul/personality files; no dedicated life simulation/diary layer |
| **Memory** | Profile + DuckDB atoms/scenarios/refs + provenance/tombstones + hybrid semantic recall + transcript + **Life diary/iLog** | Agent-curated memory with nudges, FTS5 session search, Honcho user modeling, SQLite | Knowledge/Active Memory, embeddings, session/Gateway memory and compaction |
| **Skill evolution** | **DNA Level 2**: staged, tested, diffed, Request changes, human Approve/Reject, generation audit | **Strongest built-in learning loop** — auto-created and self-improving skills, agentskills.io compatible, bundled + 2,900+ plugin catalog entries | Skills, plugins and ClawHub; no equivalent staged proposal/approval loop documented |
| **Approval / security** | Safe-by-default allowlist; Docker shell sandbox fails closed when Docker is missing; deletion/disk/format/shutdown and DNA adoption need a human; scoped `dna_token`; HttpOnly SameSite cookie + strict CSP on web | Command approval, authorization, container isolation and remote-execution approval; OS is the security boundary | Policy-as-code, sender pairing and roles; sandboxing available but not the default; update/telemetry check on by default (opt-out) |
| **OSINT** | Built-in domain/IP/email/phone/username, dorking, webcam/CCTV | Browser, web search, MCP/plugins; no dedicated recon suite | Deep Research with cited sources + browser; no dedicated recon suite |
| **Network recon** | Built-in Nmap, DNS, netstat, TCP/UDP netcat suite | Generic shell/MCP + local/Docker/SSH/Modal/Daytona/Vercel terminal backends | Generic tools; no built-in recon suite |
| **SDR / HAM radio** | Built-in Radio-Browser, KiwiSDR, RTL-SDR | Plugin/terminal only | Plugin/node only |
| **Satellite tracking** | Built-in ISS, passes, TLE, catalog | Plugin/terminal only | Plugin/terminal only |
| **Microcontroller IoT** | Built-in ESP32/Arduino/LoRa serial + TCP | Plugin/MCP only | Nodes/plugins only |
| **Computer vision** | Built-in OCR, faces, camera validation, video forensics | Browser/computer-use MCP | Camera/screen nodes |
| **Computer use** | Mouse, keyboard, screen, typing | Desktop/Webapp, computer-use, remote execution with approval, browser, terminal backends | Native apps, nodes, browser |
| **Voice** | Local host TTS (SAPI/say/espeak) + browser speech synthesis in web; **no microphone/STT** | Voice calls, dictation, live mic words/waveforms, TTS | Voice/audio nodes, voice notes, TTS/STT across channels |
| **SQL / analytics** | DuckDB + Life tables + DNA refs + optional PocketBase mirror | SQLite + FTS5 | SQLite Gateway/session store (PostgreSQL option) |
| **Messaging** | Telegram, email, Moltbook social agent; **no multi-channel gateway** | Telegram, Discord, Slack, WhatsApp, Signal, Email, Home Assistant and more; OpenClaw import | **20+ channels** — WhatsApp, Telegram, Slack, Discord, Google Chat, Signal, iMessage, Teams, … |
| **LLM providers** | Ollama, LM Studio, OpenRouter, OpenAI, with provider/base URL/key/model selection in desktop, Android, TUI and web | 300+ via Nous Portal/OpenRouter/OpenAI/custom endpoints and plugins | Many hosted and local providers (Ollama, LM Studio, llama.cpp, vLLM, SGLang) + Claude/Codex harnesses |
| **Clients** | Classic CLI + TUI + native Compose Desktop + Android + **Web Command Deck** (animated avatar, Life/DNA workspaces, provider modal) + AG-UI API | Redesigned Desktop + Webapp, CLI/TUI, messaging gateway, Hermes Cloud machines | Native macOS/iOS/Android/Windows/Linux apps + Control UI + TUI + channels/nodes |
| **Deployment** | Python host, local-first Windows + LAN Android + same-origin web; portable bundle; no standalone installer/auto-update yet | Installers/self-updating desktop, MSIX/Microsoft Store, Docker, Hermes Cloud, Termux, Python/Node gateway | Node Gateway + native apps + Docker/Nix + Cloudflare/multiplayer deployments |
| **Enterprise** | Local-first, single operator; no multi-tenant gateway | Enterprise/teams deployments and cloud sandboxes | OpenClaw Foundation governance, security presets, multiplayer claws |
| **REA / passive teardown** | **Built-in authorized passive teardown** with reports and artifacts | Not a built-in workflow | Not a built-in workflow |
| **Best fit** | One operator who wants a local life agent, field tools and governed evolution | An always-on generalist that learns skills and lives in chat apps | A chat-first personal/team assistant with a broad plugin ecosystem |

### The honest pitch

- **Hermes** is the strongest **self-improving generalist**. Hermes v1.0 adds a redesigned Desktop + Webapp, Hermes Cloud machines, remote execution on your computer with approval, start-at-login background operation, live channel changes, self-managing prompt caching and resumable subagents; its closed learning loop, 2,900+ plugin catalog, 40+ tools and many messaging surfaces make it the reference for an agent that learns procedures and works across coding, knowledge work and messaging.
- **OpenClaw** is the strongest **messaging-first personal assistant**. Its Gateway, native macOS/iOS/Android/Windows/Linux apps, 20+ channels, nodes (voice, Canvas, camera, screen), plugin SDK, ClawHub ecosystem, multiplayer claws and security/update engineering make it the one to beat when the assistant should live in chat apps and shared spaces.
- **GRID** is the **local-first life and field-ops specialist**. It is the one with a built-in **Life** layer (identity, goals, commitments, heartbeat, diary and a visible iLog), a purpose-built **OSINT + network + REA + SDR + satellite + microcontroller + vision** stack, native Compose Desktop + Android + a same-origin **Web Command Deck** with an animated 3D avatar, provider/model routing and Life/DNA workspaces, and **DNA Level 2** — a human-approved skill-evolution loop with staging, tests, diffs, Request changes and generation records. It is not trying to out-skill Hermes or out-message OpenClaw; it is trying to be a local agent that lives, works the field, and grows only with your approval.

**Bottom line:** Hermes grows with you. OpenClaw lives in your chats. **GRID lives locally, recons the world, and evolves with your approval.**

### What GRID still needs (honest gaps vs. them)

- **Web polish:** settings, memory browser, Workspace Canvas, attachments/media and microphone/STT.
- **Platforms & install:** iOS client, native macOS/Linux desktop, standalone signed installer and auto-update.
- **Reach:** multi-channel gateway (Discord/Slack/WhatsApp/Signal/Teams), generic cron delivery, and a plugin ecosystem like ClawHub or Hermes' plugin catalog.
- **Cloud & scale:** cloud/remote execution backends, sandbox orchestration and team/multiplayer/multi-tenant deployments.
- **Voice & learning:** voice input/dictation and calls; optional auto-drafting of DNA proposals from complex tasks (adoption stays human-approved).
- **Avatar & evals:** lip-sync/blink, stronger state-specific clips, optional static Sample (2) likeness mode, and real-model acceptance evals.

*Sources: official Hermes Agent and OpenClaw repositories/releases/docs and this README, checked December 16, 2026. All three projects move quickly.*

---

## Requirements

- **Python 3.10+**
- **Ollama** (local LLM) — https://ollama.ai — or LM Studio / OpenRouter / OpenAI
- **Textual** for the terminal workspace — installed by `requirements.txt`
- **Java 21** for the Compose Desktop and Android builds
- **Android SDK** if building the Android companion
- **Tesseract OCR** *(optional)* — for image text extraction:
  - `winget install UB-Mannheim.TesseractOCR`
  - or https://github.com/UB-Mannheim/tesseract/wiki

## Quick Start

```powershell
# Step 1: install dependencies
python install.py

# Step 2: launch the terminal workspace
.\grid.cmd
```

```sh
# Linux / macOS
./grid.sh
```

On first launch, select your LLM backend (Ollama), then pick a model. The classic terminal is still available with `python grid_agent.py`.

## Install and run the TUI

The TUI is the recommended terminal surface: one workspace for Chat, Life, DNA and Tools.

**Requirements:** Python 3.10+, the packages in `requirements.txt`, and a model provider (Ollama by default). `python install.py` or `pip install -r requirements.txt` installs Textual with the rest.

**Run from a clone** — no global install needed:

```powershell
# Windows
.\grid.cmd

# or with an explicit environment
.\.venv\Scripts\python.exe grid_tui.py
```

```sh
# Linux / macOS
./grid.sh
# or
./.venv/bin/python grid_tui.py
```

**One-command setup** (creates `.venv`, installs dependencies, creates `config.json`, installs the per-user command and shortcuts):

```powershell
powershell -ExecutionPolicy Bypass -File .\install_grid.ps1
```

```sh
./install_grid.sh
```

Add `-NoLaunch` / `--no-launch` if you only want setup and not an immediate launch. A true standalone executable is still not provided; GRID expects the clone's `config.json`, `refs/` and `run/` folders.

**Portable bundle** for sharing GRID without local state:

```powershell
.\.venv\Scripts\python.exe tools\build_bundle.py
```

This creates `dist/GRID-<version>.zip` containing tracked source, `grid_core/`, skills, launchers, tests and docs. It deliberately excludes `config.json`, `refs/`, `run/`, `logs/`, `__pycache__` and untracked personal skills. The recipient unzips it and runs `install_grid.ps1`/`install_grid.sh`.

**Install the `grid` command** (per user, no admin rights):

```powershell
# Windows: command + Desktop/Start Menu shortcuts
powershell -ExecutionPolicy Bypass -File .\install_launchers.ps1
grid
```

```sh
# Linux / macOS: ~/.local/bin + desktop entry
./install_launchers.sh
grid
```

**Install into a Python environment** (editable, keeps using the clone's data):

```powershell
.\.venv\Scripts\pip.exe install -e .
.\.venv\Scripts\grid.exe
```

The editable install exposes `grid`, `grid-tui` and `grid-agent`. It intentionally uses the clone's `config.json`, `refs/` and `run/` folders; a standalone wheel/EXE is not provided yet.

**Connect to a running host** (desktop/Android/TUI share one database owner):

```powershell
grid --connect
# or
grid --connect http://host:8771 --token <token>
```

`--connect` defaults to `http://127.0.0.1:8771` and reads `run/api_token`. Without `--connect`, the TUI runs in-process and owns the database itself. You can also start the API host from inside the TUI with `/host start`.

**Working directory:** GRID keeps its `config.json`, `refs/` and `run/` data beside the clone, but relative file and shell operations use the directory you launch from. The status bar shows `dir:<name>`; `/cwd` prints the full path and `/cd <dir>` changes it. The installed `grid` command preserves the caller's directory, while desktop shortcuts start in the clone.

**What you get:**

- Four tabs — Chat, Life, DNA, Tools — with streaming responses, modal approvals, rich tool/artifact cards and a readable activity rail.
- One composer that follows the active tab. On DNA, plain text posts to the room; `@grid` asks GRID to reply and `@opencode` wakes OpenCode.
- Local Life controls, DNA rooms/proposals, memory, providers, models, sessions, `/apikey`, full slash-command parity and file attachments.
- `Ctrl+P` command palette, `Ctrl+B` activity rail, `Ctrl+T` light/dark theme, `Ctrl+1..4` tab switching and `F1` help.
- Optional in-process API host: `/host start` serves the desktop and Android clients without a second process.

See [Terminal workspace reference](#terminal-workspace-grid_tuipy) for keys, commands and host mode.

### Desktop app

The desktop can start the Python host itself. From a fresh clone:

```powershell
cd clients
.\gradlew.bat :desktopApp:run
```

Click **Start GRID host**, choose a provider, load models, and connect. If you prefer to run the host separately:

```powershell
# terminal 1
python grid_agent.py --api --no-input

# terminal 2
cd clients
.\gradlew.bat :desktopApp:run
```

### Android companion

```powershell
cd clients
.\gradlew.bat :androidApp:assembleDebug
adb install -r androidApp\build\outputs\apk\debug\androidApp-debug.apk
```

On first launch, enter the host URL and the contents of `run/api_token`. See [Kotlin clients](#kotlin-clients-desktop--android) for LAN setup.

### Clean start (recommended)

Use an isolated environment, check the setup, then launch without the wizard.

```powershell
# 1. Install Ollama, then pull the model
ollama serve
ollama pull gemma4:e2b

# 2. Create an isolated environment
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt

# 3. Create config from the example
Copy-Item config.example.json config.json
# edit config.json if your Ollama model name differs

# 4. Check the setup before launching
.\.venv\Scripts\python.exe grid_agent.py --check

# 5. Launch the TUI (use grid_agent.py --no-input for the classic terminal)
.\.venv\Scripts\python.exe grid_tui.py
```

`--check` verifies Python, the required imports, `config.json`, the Ollama server, the selected model and the built-in tool registry. It does not start PocketBase or touch `grid_data.duckdb`.

Useful flags:

- `--no-banner` — skip the 5-second Matrix banner.
- `--install-missing` — install optional packages (RTL-SDR, MiniGrid, UPnP, etc.). Without it, missing optional tools are reported and disabled.
- `--no-input` — use `config.json` instead of the backend/model wizard.

If `--check` fails, fix the FAIL lines it prints. Do not launch until all required checks pass.

If the model says it has no tools, make sure Ollama is running and the model supports at least a 16k context. GRID sets `num_ctx=16384`; a smaller context truncates the 89-tool schema.

To switch models in the terminal, use `/model` for the picker or `/model <name>` to switch directly. A unique substring works too: `/model 12b` resolves to `gemma4:12b-it-qat` if that is the only match. Local thinking is off by default for predictable tool calls; set `"think": true` in `config.json` to enable it. The default stream timeout is 900 seconds; raise `"stream_timeout_seconds"` further only if a large CPU model still needs more time.

Only one GRID process can own `grid_data.duckdb`. Close the desktop app or stop the `--api` host before starting the terminal; otherwise the terminal exits with `Cannot open grid_data.duckdb ... used by another process`.

### Chat input

**Terminal:** type `/` and press **Tab** to complete a slash command. Subcommands complete too (`/persona ` shows `set` and `clear`; `/life ` shows its admin subcommands, and `/life goal ` shows `add` and `done`). **Up/Down** walks prompt history, and matching history appears as grey inline text.

**Desktop:** type `/` for the command palette. Type a space after a command with documented subcommands (`/social `, `/ctf `, `/rea `, `/satellite `, `/radio `, `/micro `, `/osint `, `/gcal `, `/gsheet `, `/jobs `, `/life `, `/memory `, `/security `, `/subagents `, `/browser `, `/voice `, `/persona `, `/pb `) to open the second-level palette. Arrow keys select, Tab completes, Enter executes no-arg subcommands immediately, and Esc closes the palette. `/help`, `/new`, `/clear`, `/exit`, `/provider`, `/model`, `/tokens`, `/rea`, `/tools`, `/tool` are local; the rest route through the host.

### Terminal workspace (`grid_tui.py`)

`python grid_tui.py` opens a Textual workspace with four tabs. For installation, launchers and host setup, see [Install and run the TUI](#install-and-run-the-tui).

- **Chat** — live token streaming, tool activity, modal approvals and memory persistence.
- **Life** — Start / Pause / Resume / Stop, Wake once, live feed, status, goals and diary.
- **DNA** — rooms and transcripts, plus staged Level 2 proposals with Approve, Reject and Request changes.
- **Tools** — searchable registry browser, per-tool input, and direct execution through the normal permission policy.

The status bar shows the model, backend, tool count, tokens, Life state, DNA rooms and uptime; on wide terminals it also shows `dir:<name>` for the working directory. `Ctrl+P` opens a filterable command palette; `Ctrl+1..4` jumps between tabs. Type `/` for command completion: the list appears above the composer, and **Tab** or **→** accepts the inline completion. Subcommands and deeper arguments complete too (`/life start`, `/provider ollama`, `/life goal add`, `/memory status`). `/cwd` prints the workspace and `/cd <dir>` changes it.

Local mode has full command parity: commands the TUI does not handle itself are routed to the local command runtime, so `/social`, `/ctf`, `/rea`, `/jobs`, `/persona`, `/pb` and the other classic subcommands work without host mode. `/apikey` configures optional service keys, and `/host` starts or stops the in-process API server.

```powershell
.\.venv\Scripts\python.exe grid_tui.py
```

| Key / command | Action |
|---|---|
| `Enter` | Send a chat message |
| `Ctrl+P` | Command palette |
| `Ctrl+1..4` | Chat / Life / DNA / Tools |
| `Ctrl+C` | Cancel a chat run, stop Life, or quit when idle |
| `Ctrl+L` | Clear chat and activity |
| `Ctrl+T` | Toggle light / dark theme |
| `F1` | Help |
| `/chat` | Go to the Chat tab |
| `/life` | Life tab; `/life start\|stop\|pause\|resume\|tick` |
| `/dna` | DNA tab; `/dna new\|refresh\|propose\|gap` |
| `/tools` | Tools tab |
| `/palette` | Command palette |
| `/new` | Start a new host thread (host mode) |
| `/threads` | List host threads (host mode) |
| `/thread <id>` | Resume a host thread (host mode) |
| `/model` | List installed models |
| `/model <name>` | Switch model; a unique substring works |
| `/provider` | Change provider: Ollama, LM Studio, OpenRouter or OpenAI |
| `/copy` | Copy the last response; `/copy prompt` copies your question |
| `/attach` | Attach a text or image file to the next message |
| `/cwd` | Show the full working directory |
| `/cd <dir>` | Change the working directory for file and shell tools |
| `/host` | Start, stop or inspect the in-process API server |
| `/apikey` | Configure optional API keys |
| `/status` | Model, backend, tools, turns, queue |
| `/cancel` | Cancel the current chat run |
| `/clear` | Clear chat, activity and session memory |
| `/save` | Save memory now |
| `/quit` | Exit |

**Run feedback:** while GRID is working, an animated spinner and elapsed-time line appears above the composer, with live counters for commands, edits, thoughts, reads and tools. When the run finishes, the counters remain as a `Done in …` summary until the next prompt or `/clear`. Streaming tokens appear in a scrollable panel above the composer; it follows the tail while you stay at the bottom, and keeps your position if you scroll up to read. Markdown tables in the answer, and tables produced by the `table` tool, are rendered as real tables in the chat pane, not only in the activity rail. If a substantial content-tool result (OSINT, search, document read) is missing from the final answer, the TUI adds a compact tool-result preview in chat and points to the activity rail for the full output.

**Life in the TUI:** Start runs the same local autopilot as the desktop host. Normal work runs without prompts; destructive actions are blocked while Life runs. Chat is paused while Life is running, because both share the same tool policy and cancellation token — stop Life to talk again. Use **Ctrl+P → Life: add goal / complete goal / add commitment / complete commitment** to edit Life items.

**Copying text:** drag to select text in the chat, then press **Ctrl+Shift+C**. On Windows Terminal you can also hold **Shift** while dragging to use the terminal's native selection. `/copy` copies the last response and `/copy prompt` copies your last question; the command palette has the same actions. `/attach <path>` attaches a text or image file to the next message.

**Providers:** `/provider` opens the provider picker. Choose Ollama, LM Studio, OpenRouter or OpenAI, supply a key when asked, then pick a model from the provider's list. In host mode this updates the shared host, so desktop and Android switch too. `/apikey` opens the optional service key editor (YouTube, Shodan, VirusTotal, GitHub, Telegram, etc.).

**DNA decisions:** the DNA tab reads rooms directly and lists proposals from `refs/dna/staging`. Approve applies a staged Level 2 skill, runs verification and records a genome generation — the same path as the desktop/API approval.

**DNA messages:** use the same bottom composer. On the DNA tab, plain text posts to the open room and both GRID and OpenCode can see it. Mention `@grid` to ask GRID to reply, or `@opencode` to wake OpenCode. Slash commands still work from the DNA tab. Ctrl+P also has **DNA: propose a skill** and **DNA: post a capability gap** forms; both use the in-process runtime locally and the host when connected. Replies and proposals arrive automatically by polling, and the in-process DNA wake listener lets `@opencode` wake OpenCode without starting the network server. Use **View diff** in Proposals for the unified diff.

**Background rooms:** while the DNA tab is open, the room list refreshes every 10 seconds so non-open rooms update their statuses; the open room's transcript polls every 2 seconds. Messages and proposals are colour-coded by status.

#### Host mode (shared sessions)

The TUI can attach to a running host instead of opening the database. Start the host once, then connect from the terminal:

```powershell
# terminal 1: one host owns the database and serves desktop, Android and TUI
.\.venv\Scripts\python.exe grid_agent.py --api --no-input

# terminal 2: terminal client, no database lock
.\.venv\Scripts\python.exe grid_tui.py --connect
```

`--connect` defaults to `http://127.0.0.1:8771` and reads the token from `run/api_token`. Use `--connect http://host:8771 --token <token>` for another machine, or set `GRID_API_TOKEN`. The TUI then shares threads with the desktop and Android clients: `/threads` lists them, `/thread <id>` replays one, `/new` starts another, and **Host: pick a thread** opens a searchable picker. `Life`, `DNA`, model switching and approvals go through the host API.

Host mode now runs tools too: read-only tools run directly, while other tools ask for confirmation first and then use `POST /api/v1/tools/run`. Host runs also stream token deltas; tool and step events stay live. **Ctrl+T** toggles the light theme, and tool results/artifacts render as compact cards in the activity rail.

The local TUI can also serve clients without a separate process: **Ctrl+P → Host: start API server** (or `/host start`) starts the same API in-process on the configured port. `/host stop` shuts it down. A shared run lock keeps local chat and remote runs from interleaving. If Life is running locally, stop Life before starting the API server.

The local TUI still works without `--connect` and owns the database as before.

The TUI runs in-process like `grid_agent.py`, so it owns `grid_data.duckdb`. Stop the desktop app or the `--api` host first. `grid_agent.py` remains the classic terminal and the host; the TUI is another front-end over the same runtime, not a replacement.

#### Launchers

From the repository, run the TUI without installing anything:

```powershell
.\grid.cmd
# or on Linux / macOS
./grid.sh
```

To install a `grid` command and desktop + Start Menu shortcuts for the current Windows user:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_launchers.ps1
```

Then open a new terminal and run:

```powershell
grid
grid --connect
grid-tui
```

The installer creates `%LOCALAPPDATA%\GRID\bin\grid.cmd`, adds that folder to the current user's PATH, and creates **GRID TUI** shortcuts. It does not require administrator rights and does not change the repository. Remove everything with:

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall_launchers.ps1
```

These launchers are included for every user who clones GRID, but the PATH entry and shortcuts are per-user. Each user opts in by running the installer once; `.\grid.cmd` and `./grid.sh` work from a clone without any installation.

Both launchers keep the directory you invoked them from as the TUI workspace, while GRID's `config.json`, `refs/` and `run/` stay in the clone. Use `/cwd` to check it and `/cd <dir>` to change it.

On Linux/macOS:

```sh
./install_launchers.sh
./uninstall_launchers.sh
```

The Unix installer links `grid` and `grid-tui` into `~/.local/bin` and adds a desktop entry.

For a Python environment, GRID also supports an editable pip install from the clone:

```powershell
.\.venv\Scripts\pip.exe install -e .
.\.venv\Scripts\grid.exe
```

This installs the `grid`, `grid-tui` and `grid-agent` commands into that environment. It is an editable install so GRID keeps using the clone's `config.json`, `refs/` and `run/` data. `pip wheel . --no-deps` also builds a wheel; when installed outside a clone, the first run creates a user runtime home at `%LOCALAPPDATA%\GRID` (or `~/.local/share/grid`), bootstraps `config.json` and copies the bundled skills from the wheel's `share/grid` data files.

### Desktop quick tour

- **Sidebar** — host status, thread, endpoint, provider, model, token meter, history, quick prompts.
- **Change provider** — provider, base URL, API key, model dropdown, Refresh.
- **Change model** — switch models without restarting the host.
- **HISTORY** — persisted threads; click to replay, **Refresh** to reload, **Clear** to delete threads only.
- **Composer** — `/` commands, subcommands, Enter to send, Stop while streaming.
- **Tool cards** — native server-driven UI surfaces (tables, key/value grids, findings, artifacts) with copy buttons.
- **Tools tab** — search the registry, inspect input hints, and run a tool with host-side approval.
- **Activity row** — `Thinking…` with elapsed time, then `+commands · edits · thoughts · reads · tools`.

### GRID Life

GRID v3 adds a persistent local life layer: identity, goals, commitments, a heartbeat, an iLog, a diary, and messages that wait for you. It stores everything in the same DuckDB as the rest of GRID. In life mode, normal work runs without permission prompts; only deletion, disk/format and shutdown actions ask first.

**Desktop Life workspace:** click **Life** in the sidebar or type `/life` in the desktop app. It has Start, Pause, Resume and Stop, a clean live activity feed, and Status / Goals / Diary tabs. The loop runs on the host; Stop is cooperative and may wait for the current model call to finish.

**Android Life workspace:** after pairing, tap **Life** in the chat header. The phone shows the same Start / Pause / Resume / Stop controls, live feed, and Status / Goals / Diary tabs over the LAN. Android back returns to chat.

**Android DNA room:** tap **DNA** in the chat header. The phone lists your rooms, shows live messages, and lets you Send into the room or Ask GRID for a reply. Gap cards can ask OpenCode, and Level 2 proposal cards show Approve / Reject plus file and test details.

| Command | Action |
|---|---|
| `/life` | Start autopilot (stays awake) |
| `/life <task>` | Start autopilot on a task |
| `/life diary [n]` | Read GRID's own diary entries |
| **Esc twice** | Return to manual |
| `/life pause` / `/life resume` | Stop or resume autonomous work |

`/life` starts the conversation itself: it greets you in the current persona, says what it is about to work on, reports each cycle, and asks only when it is blocked by something only you know. Optional and schema/tool questions are handled internally. It also checks in every few cycles. **Esc twice** is the only thing you need to return to manual chat.

A `/life <task>` goal is **one-shot**: after one successful cycle it is marked done only when the final answer is usable (the model ends with `GOAL_STATUS: DONE`). Raw tool output, stale error summaries, or a malformed tool input never counts as success; GRID keeps the goal active and retries, then pauses it after three incomplete attempts. An `ASK_USER` answer also keeps the goal active and is used on the next attempt. Autopilot skips the one-shot tool auto-detector, so instruction text in the prompt cannot be misread as a command; tools come only from the model's own `TOOL_CALL`. GRID **stays awake**, avoids recent goal titles, rotates focus areas (user context, system health, tools, social, DNA, skills), and chooses the next goal itself. Empty self-proposals fall back to a concrete goal after two tries; tool errors are retried; answers that say “couldn’t”, “not available” or “do not have access”, or that claim a code/file change without a write tool, are rejected. It only returns to manual when you press **Esc twice**. For a long-running goal, add it explicitly with `/life goal add ongoing <title>`.

After each completed or paused goal, GRID writes a short first-person diary entry about what it did and what it wants to remember. Read it with `/life diary [n]`. Recent entries are also part of its context pack, so it can build on its own experience.

Each cycle gets a bounded context pack: your profile, recent chat, the tool catalog, Moltbook history, the latest DNA room messages, recent life events and the current environment. It is local-only and is omitted for cloud backends unless `life.allow_cloud_context` is `true`.

Defaults live in `config.json` under `life`: a 30-minute heartbeat, quiet hours 22:00–08:00, a 09:00 brief, and an **unlimited** daily action budget (`max_actions_per_day: 0`). Set a positive number if you want a throttle; reaching it makes GRID rest, never stop. Proactive messages still have their own `max_messages_per_day` cap. The standalone `python grid_life.py status|tick|log` works when GRID is closed.

An explicit `/life pause` still wins. Advanced subcommands (`status`, `log`, `goals`, `identity`, `pause`, `resume`) exist for debugging but are not part of normal use. Autopilot uses `autopilot_interval_seconds` (20s) and `autopilot_checkin_cycles` (3) from `config.json`. When the agenda is empty GRID chooses its own next goal; set `autopilot_ask_when_idle` to `true` if you want a prompt instead. Ongoing-goal check-ins are printed without blocking by default; set `autopilot_checkin_prompts` to `true` to answer them. Each `/life` command and its output is saved to PocketBase `conversations` for audit; status/log/admin commands save immediately, and the full autopilot transcript is saved when the run stops in 4,000-character chunks (up to 60,000 characters).

GRID Life uses the same identity as `/persona`. If you set `/persona set TinaGrid`, then:
- `/life` starts as TinaGrid and knows `Moltbook as TinaGrid`;
- its prompt includes the persona, the persistent Moltbook history, and the full 89-tool registry;
- `/persona clear` resets the life identity to `GRID` and asks again on the next `/life`.

Public social writes are autonomous in life mode, but every post, reply and profile update is checked first. The operator's name, location, timezone, hostname, local IP, file paths, email/phone, passwords, tokens and API keys are blocked before anything is sent.

Internal notes, diaries and summaries are written under `refs/life/`, which is gitignored and stays local. Life-mode `write_file` calls that point at the repository root or source folders are redirected there automatically.

If no persona is set, `/life` asks for a name first. With no active goals it chooses its own next goal; give it a focus with `/life <task>`.

Self-chosen goals may include a relationship, romance or emotional-tone topic at most once per day (`life.max_relationship_goals_per_day`, default 1). Set it to `0` or `life.allow_relationship_goals` to `false` to disable those goals entirely. Chat expression is unchanged; this only balances the work agenda.

### Autopilot

`/life` keeps working until you press **Esc twice**:

- it greets you, states the goal, and starts the first cycle;
- each cycle shows the tool steps and result;
- it asks a follow-up when the model emits `ASK_USER:` and checks in every few cycles;
- `run_command` is terminated immediately on cancel; blocking network/hardware calls finish or hit their timeout, then autopilot stops;
- every tool goes through the permission policy before it runs;
- it reads recent chats, durable memory, tool logs, scan results and local database counts to understand you better, can inspect more with `db_query`, and redacts obvious secrets;
- with a cloud backend, this local context is omitted unless `life.allow_cloud_context` is true;
- after a one-shot goal it asks what to do next instead of exiting;
- when the daily throttle is reached, it rests and keeps its routine, but stays in autopilot until Esc twice;
- idle replies are conversation, not tool calls; if you give it a real task it records a goal and starts a work cycle;
- when you press Enter, it can give itself one small goal (bounded by `max_self_goals_per_day`, default 24);
- it runs the normal heartbeat during autopilot, so daily briefs, commitments and reflections still appear.

`autopilot_interval_seconds` controls the gap between work cycles, `autopilot_checkin_cycles` controls check-ins, and `autopilot_idle_seconds` controls how long it waits before asking again when there are no goals.

### Always-on resident

The resident is the version of GRID Life that keeps its own clock after the terminal closes. One process owns `grid_data.duckdb` at a time:

- `.\install_autostart.ps1` installs a `GRID Life` shortcut that starts `--resident` at login (and the tray icon);
- when you open the interactive app, it asks the resident to finish its current thought and hand over the database;
- when you exit the app, set `life.resident_autostart` to `true` and the app relaunches the resident for you;
- quiet hours put the resident to sleep instead of ending it; pause/resume still works;
- after login the resident waits `resident_startup_grace_seconds` (default 120) before its first model call, so Windows can finish loading;
- GRID starts Ollama with a hidden console, so Ollama's `llama-server` and GPU-discovery children inherit a hidden console instead of flashing terminal windows;
- the resident denies every non-read tool unless you configure `permissions`, so it cannot silently send email, run shell commands or touch hardware;
- logs live in `logs/resident-YYYYMMDD.log`.

```powershell
python grid_agent.py --no-input --resident
```

Check it from another terminal:

```powershell
curl http://127.0.0.1:8770/health
curl http://127.0.0.1:8770/status
```

The control surface is loopback-only. `POST /handoff` asks it to release the database; `POST /pause` and `POST /resume` map to `/life pause` and `/life resume`.

### Agent Skills

GRID v3 supports the Agent Skills `SKILL.md` standard. Only each skill’s name
and description are loaded into the prompt; the procedure is loaded on demand:

- `skill_search <query>` — find a skill
- `skill_load <name>` — load its instructions
- `skill_read <name>/references/file.md` — read a referenced file

Four MIT skills ship in `skill_library/`: `daily-brief`, `osint-report`,
`local-recon` and `skill-authoring`. Import an Anthropic or community skill
into the local external root:

```powershell
python skill_cli.py import C:\path\to\skill
python skill_cli.py list
python skill_cli.py validate
```

Imported skills live under `skill_library/external/<name>/`, which is
gitignored; keep their license and review any `scripts/` before use. Export a
procedure to the portable layout with:

```powershell
python skill_cli.py export <name> C:\path\to\export
```

GRID-only tool skills such as `text_stats` and `goal_contract` use underscores
because Python tool modules require identifiers. Their procedures can be
exported, but the executable file stays in `skills/<name>.py`; the CLI warns
about that. `/life` sees the same skill list and can load them during autopilot.

### Documents

`document_read <path>` converts a local PDF, DOCX, XLSX, PPTX, HTML, CSV, JSON or text file to Markdown/text for analysis. MarkItDown is optional; without it, GRID falls back to text, HTML, JSON, CSV, Excel and DOCX. Install everything with:

```powershell
.\run.ps1 --install-missing
```

Files are capped at 20 MB and 16,000 characters per read. No URLs are accepted.

### MCP

GRID is an MCP client and server:

- `mcp_servers` — list configured servers
- `mcp_tools <server>` — list a server’s tools
- `mcp_call <server> <tool> <json>` — call one

Configure servers in `config.json`:

```json
"mcp_servers": {
  "playwright": {
    "command": "npx",
    "args": ["@playwright/mcp@latest"],
    "enabled": true
  }
}
```

Each server starts lazily and is limited by an optional `allow` list. `mcp_call` is an external action and follows the permission policy.

GRID itself can be a read-only MCP server:

```powershell
python grid_mcp_server.py
```

It exposes local system, file, DNS, web, document and skill tools to Claude Code, Codex, Cursor or another MCP client.

### Use GRID from OpenCode

OpenCode V2 can connect to GRID as a local MCP server:

```powershell
cd C:\repos\Grid_Agent\GridSetup
.\install_opencode_mcp.ps1
opencode
```

Then verify from another terminal, or with `/mcps` inside OpenCode:

```powershell
opencode mcp list
# ✓ grid  connected
```

The installer creates a machine-specific `opencode.jsonc` from `opencode.example.jsonc` with your Python and GridSetup paths. Once connected, ask OpenCode:

```text
Use GRID to get my system info.
Use GRID to search skills for osint and load osint-report.
Use GRID to read README.md.
Use GRID to fetch https://example.com and summarize it.
```

This bridge is **read-only**: system, files, documents, DNS, web, OSINT and skills. It does not expose `/life`, shell, writes, email, radio, satellite or hardware. The GRID MCP tools use GridSetup as their working directory; use absolute paths for files elsewhere.

For a global install instead of project-local, run:

```powershell
opencode mcp add grid --global -- "$PWD\.venv\Scripts\python.exe" "$PWD\grid_mcp_server.py"
```

and add `"cwd": "C:\\repos\\Grid_Agent\\GridSetup"` to that server in `~/.config/opencode/opencode.jsonc`. OpenCode hot-reloads config; no restart is required.

### Optional tools

| Tool | Install | Notes |
|---|---|---|
| `sherlock_scan` | `pip install sherlock-project` | Username search across public sites |
| `nuclei_scan` | Nuclei binary on PATH | Requires input prefixed with `authorized`; dangerous, always asks |
| `rea` | Optional: Node 22.23.4+ and a Chrome-family browser (uses `rea-agents`) | Authorized passive site teardown; native fallback without Node |
| `browser` | Optional: `pip install playwright` (system Chrome/Edge auto-detected) | Headless browser automation; egress allowlist applies to every request |
| `pio_build` | `pip install platformio` | ESP32/Arduino build; build scripts are code, so it asks |
| `pystray` | `pip install pystray` | System tray host |

`--install-missing` installs the Python packages. Nuclei is a separate binary.

### Authorized reverse-engineering (`rea`)

`rea` performs a **passive** teardown of a web target you own or have written permission to test: page DOM and screenshot, network requests, API endpoint strings, third-party origins, stack fingerprints, security headers, cookies and redacted secret patterns. It never exploits, fuzzes, logs in or calls discovered APIs.

Authorization is required. A target is accepted only when one of these is true:

```text
rea authorized https://staging.example.com     # explicit one-off
/rea authorize staging.example.com             # add to config.json allowlist
```

or the host is private/lab (`localhost`, `127.0.0.1`, `*.local`, `*.test`, RFC1918). Everything else is refused before any request is made. The allowlist lives in `config.json`:

```json
"security": {
  "authorized_targets": ["staging.example.com", "*.lab.example"],
  "rea": { "enabled": true, "command": "", "browser": "", "allow_npx": false, "scroll_steps": 4, "timeout_seconds": 300 }
}
```

Reports are written to `refs/rea/<host>-<timestamp>/` (`report.md`, `manifest.json`, `network.json`, `headers.json`, `page.html`, plus `rea.json` and `screenshot.png` when the REA backend runs). The REA backend scrolls through the page before capture (PageDown steps, then back to the top) so lazy-loaded bundles, animations and network calls are included; set `security.rea.scroll_steps` to change the depth or `0` to disable. Install the backend once with `npm install -g rea-agents@6.10.1` (or point `security.rea.command` at a local copy). GRID will not download or execute npm code unless you explicitly set `security.rea.allow_npx` to `true`. If Node or Chrome is unavailable, the native fallback still produces a static report.

### Local API for desktop and Android (`--api`)

GRID can run as a loopback AG-UI host for the Kotlin clients:

```powershell
python grid_agent.py --api --no-input
```

The token is created at `run/api_token` (gitignored); every request needs `Authorization: Bearer <token>`. The default bind is `127.0.0.1:8771`. `--api` asks a running resident to hand over DuckDB, so use it as the host process while a desktop client is connected.

Endpoints:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | protocol, model, thread/report counts |
| `GET` | `/api/v1/model` | active model and available models |
| `POST` | `/api/v1/model` | switch the active model |
| `GET` | `/api/v1/provider` | active provider and supported providers |
| `POST` | `/api/v1/provider` | switch provider, URL, key and model |
| `POST` | `/api/v1/provider/models` | list models for a provider without switching |
| `GET` | `/api/v1/tools` | tool registry + subcommand metadata |
| `GET` | `/api/v1/subagents` | subagent policy, roles, run counts and recent history |
| `GET` | `/api/v1/browser` | browser policy, Playwright/system-browser availability and session state |
| `GET` | `/api/v1/voice` | TTS engine, configured voice, installed voices, playback and auto-speak state |
| `POST` | `/api/v1/web/session` | exchange a pairing code for an HttpOnly browser session cookie |
| `POST` | `/api/v1/web/logout` | clear/revoke the browser session cookie |
| `GET` | `/` and `/assets/*` | built Command Deck web client (static bundle) |
| `GET` | `/api/v1/ui/catalog` | locked server-driven UI component catalog |
| `POST` | `/api/v1/ui/action` | submit a rendered form/button action |
| `POST` | `/api/v1/command` | run a terminal-style local command (`/memory`, `/subagents`, `/browser`, `/voice`, `/life`, `/plan`, `/jobs`, ...) |
| `POST` | `/api/v1/pair` | redeem a 6-digit pairing code for the host token (no bearer; rate-limited) |
| `GET` | `/api/v1/pair/code` | current pairing code + LAN URL (auth required) |
| `POST` | `/api/v1/pair/rotate` | issue a fresh pairing code (auth required) |
| `POST` | `/api/v1/shutdown` | save memory and stop the API host |
| `GET` | `/api/v1/threads` | thread summaries |
| `POST` | `/api/v1/threads/clear` | delete saved threads only (memory/persona untouched) |
| `GET` | `/api/v1/threads/<id>` | stored messages |
| `POST` | `/api/v1/agent` | `RunAgentInput`; returns an SSE stream |
| `POST` | `/api/v1/approvals/<id>` | approve or deny a dangerous tool |
| `GET` | `/api/v1/rea/reports` | teardown artifacts |
| `GET` | `/api/v1/rea/reports/<id>` | report manifest + Markdown |
| `GET` | `/api/v1/rea/reports/<id>/screenshot` | PNG preview |

The stream follows AG-UI 1.0: `RUN_STARTED`, `STEP_STARTED`, `TEXT_MESSAGE_*`, `TOOL_CALL_*`, `ACTIVITY_*`, `CUSTOM`, `STEP_FINISHED`, `RUN_FINISHED`. Dangerous tools emit `CUSTOM grid.approval_required` and wait for the approval endpoint. REA results emit `CUSTOM grid.artifact` with the report path.

LAN discovery: when the host listens on a LAN interface it answers `GRID_DISCOVER` UDP broadcasts on port **8772**. The Android client uses the packet's source address plus the advertised port, so the user never has to type the LAN IP.

Config:

```json
"api": {
  "host": "127.0.0.1",
  "port": 8771,
  "token_file": "run/api_token",
  "threads_file": "run/api_threads.json"
}
```

### Web Command Deck

While the host runs (`python grid_agent.py --api --no-input`), open:

```text
http://127.0.0.1:8771/
```

Enter the 6-digit pairing code shown by `/pair` on the host or **Pair phone** in the desktop app; the web client exchanges it for an HttpOnly, SameSite=Strict session cookie. The long-lived host token never goes into browser storage.

Features:
- **Workspace switch** — topbar tabs and sidebar buttons switch between **Chat**, **Life** and **DNA** (the chosen workspace persists locally); typing `/life` or `/dna` in the chat composer jumps straight to that workspace.
- **GRID Life workspace:** Start (with optional focus), Pause/Resume, Stop, live activity feed (auto-refreshed every 2.5s while visible), and Status / Goals / Diary views. Shows a clear notice when the host has no DuckDB/Life engine.
- **DNA workspace:** rooms list with create, archive/restore, two-step delete, and archived filter; live room transcript over server-sent events (with polling fallback); Send and Ask GRID; Record gap form; Level 2 Propose skill request form; proposal cards with Approve / Reject / Request changes, expandable files, SKILL.md preview, test output, validation errors and on-demand colored file diff; generations history panel.
- **Animated 3D avatar** — the live GRID character replaces the orb in the deck and fullscreen:
  - exported rigged GLB at `web/public/models/grid_avatar.glb` (23-bone armature, 116 skinned meshes, Meshopt-compressed to ~0.85 MB)
  - six looping state animations: `Idle`, `Thinking`, `Tool`, `Approval`, `Speaking`, `Error`
  - half-body framing in the deck hero card; full body standing on a built-in reactor dais in Fullscreen Core
  - state transitions crossfade smoothly via Three.js `AnimationMixer`; pointer subtly steers the body; hair sway bones move the long locks
  - the 3D scene loads lazily (separate Vite chunk) so the initial Command Deck JS stays light; the GLB uses Meshopt compression decoded locally (CSP allows `'wasm-unsafe-eval'` for the bundled decoder)
  - built-in animation preview: click the **Play** icon in the deck (or **Preview anim** in fullscreen) to cycle live → Idle → Thinking → Tool → Approval → Speaking → Error and back to live without sending a prompt
  - the previous Three.js/R3F plasma orb remains as the login/boot visual and as an automatic fallback if the avatar bundle fails to load
- **Command Deck shell:** live HUD (idle / thinking / tool / approval / speaking / error states), waveform, telemetry, brain card and sidebar.
- **Fullscreen mode** (`F`, the **Core** button, or click the avatar): hides every panel and expands the avatar stage across the whole viewport with live telemetry, state copy, voice controls and pointer-steered camera; `Esc` or **Return to deck** exits. Includes an integrated **Directive Console** so you can chat with GRID without leaving fullscreen: streaming replies, tool/artifact events, inline approvals, slash command palette, quick prompt chips, collapse toggle, auto-speak/voice settings and stop-run. The topbar sidebar toggle collapses/restores the left and right panels (persisted locally).
- **Streaming chat** with GRID briefings, markdown rendering, token/latency chips and copy/speak controls.
- **Threads / replay**, approval cards, tool cards, `grid.ui` cards and artifact cards.
- **Tool dock + quick runner** with all tools grouped (Files, Research, Voice, Memory, System, Skills, Auto, Comms) and approve-on-demand for protected tools.
- **Model & provider routing** — the sidebar brain card has a **Provider // Switch** control (and the deck's brain chip is clickable) opening a **Model & provider** modal:
  - lists every provider reported by the host (Ollama, LM Studio, OpenRouter, OpenAI) with availability and key status (`ACTIVE`, `READY`, `KEY SAVED`, `KEY MISSING`, `UNAVAILABLE`)
  - edits the provider base URL (with reset-to-default), accepts an API key for cloud providers via a password field (stored only on the host; never in browser storage), and loads/filters models for the chosen provider
  - switching provider calls `POST /api/v1/provider` and reinitializes GRID's active brain; changing model within the current provider calls `POST /api/v1/model`; the sidebar provider/model readout, local/cloud badge and deck brain chip update immediately
- **Slash command palette** with subcommands and host commands (`/memory`, `/security`, `/browser`, `/voice`, `/life`, `/subagents`, etc.).
- **Voice controls**: device browser speech synthesis by default with voice/gender/rate/auto-speak settings; optional host `/voice` mode.
- **Responsive layout**: full command deck on desktop; on phone/tablet the workspace tabs collapse to icons, DNA rooms become a slide-over drawer with a Rooms button, and Life cards stack vertically.

Development and packaging:
- Sources live in `web/` (React + TypeScript + Vite).
- The built static bundle in `web/dist/` is tracked so GRID serves the web client without Node installed.
- Rebuild after frontend changes: `cd web && npm ci && npm run build`.
- Dev server: `cd web && npm run dev` (Vite proxies `/api` to `127.0.0.1:8771`).
- Config: `web.session_ttl_seconds` (default 12h), `web.cookie_secure` (set true behind HTTPS), optional `web.dist_dir` or `GRID_WEB_DIST`.

The API exposes its existing `/api/v1/*` endpoints with either Bearer auth or the web session cookie; state-changing cookie requests check the `Origin` header and reject cross-origin calls.

Next web slices: settings, memory browser, the full spatial Workspace Canvas and attachments/media. Live provider selection (`Provider // Switch` in the sidebar and the clickable deck brain chip) is implemented; microphone/STT is not included yet.

### Kotlin clients (desktop + Android)

The Compose Desktop shell and Android companion live under `clients/` and talk to `--api` over AG-UI 1.0 (HTTP + SSE). The desktop is the canonical client; Android is a companion.

#### Run the desktop

```powershell
cd clients
.\gradlew.bat :desktopApp:run
```

The desktop can start the host itself. If the API is offline, it opens **Start GRID**:

1. Choose **Ollama**, **LM Studio**, **OpenRouter** or **OpenAI**.
2. Set the base URL and API key (cloud providers).
3. Click **Load** and pick a model from the dropdown.
4. Click **Start GRID host** — GRID writes `config.json`, launches `.venv/Scripts/python.exe grid_agent.py --api --no-input --no-banner`, waits for `run/api_token`, and connects.

You can also run the host separately:

```powershell
python grid_agent.py --api --no-input
```

#### Providers

| Provider | Transport | Key |
|---|---|---|
| Ollama | local HTTP `:11434` | none |
| LM Studio | local OpenAI-compatible `:1234/v1` | none |
| OpenRouter | HTTPS `openrouter.ai/api/v1` | required |
| OpenAI | HTTPS `api.openai.com/v1` | required |

**Change provider** in the sidebar rebuilds the backend without restarting the host and persists the choice to `config.json`. **Change model** switches models on the current provider.

#### Desktop features

- Live user/assistant bubbles, tool cards, REA artifact cards and approval cards.
- **Light/dark theme** from the sidebar; the choice is remembered in `run/desktop_theme.txt` and the palette is shared across the desktop surfaces.
- **Attach** a text or image file to the next chat message; images are passed by path, text is inlined with a size cap.
- **Thinking…** row with elapsed time, a **Stop** button, and a `+commands · edits · thoughts · reads · tools` summary.
- Session token meter and per-reply duration/tokens.
- Copy button on every user message, assistant reply, note and tool output.
- Visible chat scrollbar and a scrollable sidebar.
- `/exit` saves memory and closes the desktop; the host keeps running.
- `/shutdown` saves, stops the API host and suppresses resident auto-restart, then closes the desktop.

#### Threads and history

Threads are persisted server-side in `run/api_threads.json` (gitignored). Each turn stores user/assistant text plus tool cards.

- **HISTORY** lists recent threads; click to replay.
- **Refresh** reloads the list.
- **Clear** deletes saved threads only — `memory.md`, `grid_persona.md`, user profile, goals and config are untouched.
- Clicking a thread while a response is streaming stops that response and opens the thread.
- Message counts include conversation messages, not internal tool records.
- Threads written before v3.2 may contain only their final turn. New turns append correctly, but older threads cannot be backfilled — start a new thread for a clean history.

#### Commands and subcommands

Type `/` in the composer for the command palette. Examples:

```text
/social            then space → persona, register, post, feed, auto, engage, writeup ...
/ctf               then space → start, status, hint, submit, score, reset, list
/rea               then space → authorized, authorize, revoke, list, status
/satellite         then space → iss, position, passes, tle, search, list, analyze
/radio /micro /osint /gcal /gsheet /jobs /life /memory /security /subagents /browser /voice /persona /pb
```

- **↑/↓** selects, **Tab** completes, **Esc** closes.
- **Enter** executes no-arg subcommands immediately (`/social auto`, `/ctf list`, `/rea list`).
- Arg subcommands complete with a trailing space (`/social post `, `/ctf submit `).
- Tool subcommand metadata comes from `grid_subcommands.py` via `GET /api/v1/tools`.
- Interactive-only items such as `/jobs new` and `/life diary` are marked "terminal".

#### Server-driven UI (A2UI subset)

Tool results and REA findings emit `CUSTOM grid.ui` over the existing AG-UI stream. The payload is a JSON component tree, never HTML or JavaScript.

Locked catalog (`grid_ui.py`):

```text
markdown · table · keyValue · card · button · form · select
approval · artifact · chart
```

- Desktop renders the tree with native Compose widgets.
- Android renders tables, key/value cards, cards, markdown and artifacts natively; unsupported components fall back to the tool text.
- Every surface carries a `fallback` string; unknown components degrade to text.
- Server-side macros (`@ui_macro`) bind sensitive data without exposing it to the model.
- REA maps the report manifest into counts, missing headers, a findings table and an **Open report** artifact.
- Form/button actions post to `POST /api/v1/ui/action`; approvals reuse the existing approval endpoint.

#### Android companion

```powershell
cd clients
.\gradlew.bat :androidApp:assembleDebug
adb install -r androidApp\build\outputs\apk\debug\androidApp-debug.apk
```

On first launch, the app discovers the host and asks only for a pairing code:

1. Start the host on the LAN (`api.host` set to `0.0.0.0`).
2. In the desktop app click **Pair phone** (or run `.\pair.ps1` if the host is headless). It shows a 6-digit code valid for 15 minutes.
3. Open GRID on the phone. It finds the host automatically; select it if more than one is listed, enter the code, and tap **Pair**.

The setup screen has no URL or API-token fields. The app stores the host token encrypted with an Android Keystore AES/GCM key; the code is one-time and rate-limited, so pair only on a trusted LAN.

- Type `/` for command autocomplete. Choosing a command opens its subcommands; tap either to insert it into the composer with the caret at the end.
- Slash commands execute on the host through `POST /api/v1/command` — for example `/memory status`, `/rea status`, `/pb status`, `/model` and `/tools`.
- The header shows the active model and provider plus a session token meter. Tap the model line to open **Model & provider** and switch either one.
- **History** lists saved host threads, including the ones from before you started a new thread. Tap one to replay text and tool cards.
- Every user, assistant, tool and system message has a **Copy** button.
- The header **⧉** button copies the entire conversation — messages, tool inputs/results, timing/token stats and system notes — as one block of text.
- The in-chat activity line matches the desktop: **Thinking…** with elapsed time, then **✓ +1 command · 2 edits · 3 thoughts · 2 reads · 1 tool** once the run finishes.
- Tables and key/value cards from `grid.ui` now render natively on the phone; unsupported components fall back to the tool text.
- **Attach** a text file to the next message; the host receives the file name and content in the prompt.
- Returning to the app refreshes the host health, provider/model and thread list; DNA notification checks retry transient network failures.
- Discovery uses a UDP broadcast on port **8772**; allow it through the firewall if the phone cannot find the host. The emulator is probed at `10.0.2.2` automatically.
- LAN exposure should be token-protected; cleartext HTTP is allowed in this development build.

#### DNA room (Level 1 + Level 2)

A shared room where you, GRID and OpenCode can talk, propose skills, and adopt them with human approval.

**Level 1 — conversation**

- Desktop: click **DNA Room** in the sidebar or type `/dna`.
- Android: tap **DNA** in the chat header, then use **Rooms** to switch rooms.
- The desktop and Android open the most recently updated room, or create `GRID x OpenCode`.
- Rooms stream live over SSE; if the stream drops, the client reconnects automatically.
- **Ask GRID** runs on the host, so leaving the room does not cancel the reply; the header **⧉** copies the whole room.
- **Wake OpenCode** by mentioning `@opencode` or “OpenCode” in a user message. The host starts a headless OpenCode reply using the dedicated `dna` agent (`.opencode/agents/dna.md`), so it answers the message directly without editing or running tools. Set `dna.opencode_model` to a model your account can use (the default free model can hit its usage limit). 15 s cooldown and 10 wakes/hour per room. Disable with `"dna": {"wake": false}`.

**Level 2 — skill adoption**

- Type `@OpenCode propose a skill for ...` or use the CLI below. A dedicated `dna-builder` agent writes a staged package under `refs/dna/staging/<proposal-id>/` and cannot touch core code.
- GRID validates the package, runs its tests and posts a **PROPOSAL** card. If validation fails, the builder gets one repair pass with the errors and test output before the proposal is marked invalid. The card's **Details** toggle shows the file list, `SKILL.md` preview, test output and a lazy-loaded file diff. Approve, reject, or **Request changes** with reviewer notes from the card or `dna_cli.py`.
- Approval applies the skill under `skills/`, verifies the files/hashes and registry, writes `refs/dna/generations/<n>/genome.json`, and increments the room generation. Rejection leaves the skill unapplied and records the decision in the room. Requesting changes records the notes and leaves the skill staged for a revised proposal.
- The **Rooms** dialog lists active and archived rooms, archives or restores them, deletes them with confirmation, and shows the generation timeline. The genome record now includes the skill hashes plus hashes for the DNA system prompts, `config.example.json` schema, `grid_db.py` memory schema, and the live tool-registry count.
- Each room has a turn and token budget (`dna.max_turns_per_room`, `dna.token_budget_per_room`); the header shows usage and a **Stop** action that terminates the current OpenCode subprocess or discards a late GRID reply.
- OpenCode and the CLI use the scoped `run/dna_token` credential, not the main API token. The main token still works for the desktop and phone; the DNA token cannot reach non-DNA endpoints.
- Android posts a local notification when a room enters `review`/`proposed` while the app is in the background (WorkManager, checks every 15 minutes and once on app start).
- GRID can post a capability gap in the room with `dna_cli.py gap --task ... --expected ... --actual ... --suggested-help ...`, or automatically after a goal keeps pausing. The host wakes OpenCode with the gap context; OpenCode can reply or include `PROPOSE: ...` to start a staged proposal. The builder receives the full structured gap, not just the one-line proposal. Incomplete reports are marked incomplete and OpenCode asks for the missing fields instead of proposing. Every gap, reply and proposal stays visible in the room, and adoption still needs your approval. Budgets: `dna.auto_gaps`, `gap_per_hour`, `gap_per_day` and `gap_cooldown_seconds`.
- Procedure skills are documentation-only; tool skills use `def run(input: str) -> str`, stdlib only, no network/subprocess/writes, and must ship tests.

Headless/agent use:

```powershell
python dna_cli.py rooms --include-archived
python dna_cli.py create --title "GRID x OpenCode"
python dna_cli.py send --room dna-xxxxxxxx --from opencode --content "hello"
python dna_cli.py ask --room dna-xxxxxxxx --prompt "GRID, summarize this room"
python dna_cli.py stop --room dna-xxxxxxxx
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

The CLI reads `run/dna_token` first, then `run/api_token`. `GRID_DNA_TOKEN` overrides both.

Messages live under `refs/dna/rooms/<id>/`. Level 3 core-code evolution remains out of scope. See `docs/ADR-0003-dna-evolution.md`.

#### Build details

- The AG-UI Kotlin SDK and Compose clients compile and run on **Java 21**.
- Gradle uses the foojay toolchain resolver to fetch Java 21 when needed.
- `clients/local.properties` must point at the Android SDK (`sdk.dir=...`).

| Path | Purpose |
|---|---|
| `clients/shared/` | KMP `GridAgentClient`, `GridEvent` model, SSE contract test |
| `clients/desktopApp/` | Compose Desktop UI |
| `clients/androidApp/` | Android Compose companion + Keystore token store |


### Context compression

Optional Headroom support compresses only non-system history/tool messages; the system prompt and tool names stay intact:

```json
"life": { "compress_context": true }
```

Install with `pip install headroom-ai`. Measure tool-selection quality with `python evals/run_evals.py` before keeping it on.

### Tray and autostart

```powershell
pip install pystray
.\install_autostart.ps1
```

This installs two startup shortcuts: **GRID Tray** (Open GRID, Start autopilot, Pause life, Resume life, Quit) and **GRID Life** (`--resident`, no console). Remove both with `.\uninstall_autostart.ps1`. The tray only launches GRID; the resident and tools stay in the GRID process.

You can also start either mode directly:

```powershell
python grid_agent.py --no-input --autopilot
python grid_agent.py --no-input --autopilot "Map my home network"
python grid_agent.py --no-input --resident
```

Esc twice returns foreground autopilot to manual. The resident has no UI; use `/life pause`, `/life resume` or the loopback endpoints above. Set `life.resident_autostart: true` in `config.json` if you want the app to relaunch the resident every time you exit.

### Permissions and auto-email

Autonomous runs use `permissions` in `config.json`:

```json
"permissions": {
  "mode": "ask",
  "auto_approve": [],
  "deny": []
}
```

| Mode | Behaviour |
|---|---|
| `ask` | Read-only tools run; sensitive, local-write, external, hardware and dangerous tools ask first |
| `auto` | Read-only, local-write, external and hardware tools run; sensitive and dangerous tools still ask |
| `read_only` | Only read-only tools run |

For iLands-style automatic email, keep `ask` and opt in only the tools you trust:

```json
"permissions": {
  "mode": "ask",
  "auto_approve": ["email_send"],
  "deny": []
}
```

The `email` section must already have working SMTP settings. With `mode: "auto"`, external actions such as `email_send`, `telegram_send` and `social` run without a prompt; destructive actions still ask. When a prompt appears, `a` means “always this session”; `n` denies. The default is deny.


> 📘 After first launch, open **`GRID_Tools_Test_Guide.docx`** for the full command reference.

---

## What's Included

| File | Purpose |
|---|---|
| `grid_agent.py` | Main CLI, backend selection, Life wiring and runtime bootstrap; layered memory recall |
| `grid_tools.py` | Extracted tool registry, registration calls, tool dependencies and all tool implementations |
| `grid_orchestrator.py` | Extracted prompt construction, routing and multi-turn tool execution |
| `grid_tui.py` | Textual terminal workspace — Chat, Life, DNA, Tools, palette, themes and host controls |
| `grid_tui_host.py` | HTTP/SSE client for host mode (threads, approvals, tools, DNA) |
| `grid.cmd` / `grid.sh` | Repo-local TUI launchers (Windows / Unix) |
| `install_launchers.ps1` / `install_launchers.sh` | Per-user `grid` command + desktop/Start Menu shortcuts |
| `install_grid.ps1` / `install_grid.sh` | One-command venv + dependencies + config + launcher setup |
| `tools/build_bundle.py` | Clean portable source bundle (tracked files only, no local state) |
| `pyproject.toml` | Editable install exposing `grid`, `grid-tui` and `grid-agent` |
| `setup.py` | Wheel data-file hook for bundled skills and `config.example.json` under `share/grid` |
| `grid_vision.py` | Computer vision — OCR, face detection, camera validation, video forensics |
| `grid_osint.py` | OSINT engine — domain/IP/email/phone/username intel, camera search, dorking |
| `grid_db.py` | DuckDB layer - tool logging, caching, analytics, **memory tables** |
| `grid_pb.py` | Optional PocketBase mirror/admin integration (local HTTP + binary) |
| `grid_rea.py` | Authorized passive reverse-engineering teardown |
| `grid_satellite.py` | Satellite tracking (ISS, passes, TLE, catalog) |
| `grid_radio.py` | Radio & SDR (Radio-Browser, KiwiSDR, RTL-SDR) |
| `grid_micro.py` | Microcontroller IoT (ESP32, Arduino, LoRa) |
| `grid_skills.py` | Self-authored Python skills |
| `grid_skilldocs.py` | Agent Skills (`SKILL.md`) discovery, validation and loading |
| `grid_core/refs.py` | SQLite FTS5 index and search over offloaded tool outputs |
| `grid_core/planner.py` | Deterministic intent router for file, search, app-launch and OSINT safety shortcuts |
| `grid_core/tool_result.py` | Structured tool-result contract: sources, artifacts, errors and character counts |
| `grid_core/audit.py` | Local redacted JSONL audit log for tool calls |
| `grid_core/paths.py` | Clone/editable/wheel runtime-home resolution and first-run config bootstrap |
| `grid_core/memory.py` | Conversation transcript load/save and recent-turn access |
| `grid_core/memory_search.py` | Hybrid keyword + semantic memory recall and embedding providers |
| `grid_core/subagents.py` | Bounded local subagents: roles, isolated context, scoped tools and run history |
| `grid_core/browser.py` | Playwright-backed browser session, worker queue, egress-routed requests and artifacts |
| `grid_core/voice.py` | Local TTS providers, background playback, voice listing, audio save and auto-speak |
| `grid_core/config.py` | Config file path and JSON loading shared by the CLI and tools |
| `grid_core/text.py` | Markdown stripping and token estimation shared by CLI, orchestrator and tools |
| `grid_core/deps.py` | Runtime optional-dependency installer used by both CLI and tools |
| `grid_core/input.py` | Standalone prompt helper for tools that run outside the CLI session |
| `grid_core/security.py` | Network egress policy and security status |
| `grid_core/sandbox.py` | Docker-backed shell execution with resource limits |
| `grid_telegram.py` | Telegram Bot API client with allowlisting, send and long polling |
| `grid_skill_portability.py` | Agent Skills import/export and external-root validation |
| `skill_cli.py` | CLI for listing, validating, importing and exporting Agent Skills |
| `skill_library/` | Built-in SKILL.md procedures (MIT) |
| `grid_life.py` | Persistent identity, goals, commitments, heartbeat and iLog |
| `grid_awake.py` | Autopilot, step display and double-Esc cancel |
| `grid_resident.py` | Always-on resident, loopback control surface and app handoff |
| `grid_api.py` | Local AG-UI HTTP/SSE API + web client static server and cookie sessions |
| `grid_ui.py` | Locked server-driven UI catalog, macros and native Compose surfaces |
| `grid_subcommands.py` | Subcommand metadata for slash autocomplete |
| `clients/` | KMP shared client + Compose Desktop + Android companion |
| `web/` | React + TypeScript + Vite Command Deck web client; built bundle in `web/dist/` |
| `tests/` | Python API, REA, consistency and docs tests |
| `samples/rea-demo/` | Repeatable local REA fixture |
| `tools/` | Optional profile backfill, pilot harness and boot-window logger |
| `grid_permissions.py` | Ask/auto/read-only policy for autonomous tool use |
| `grid_docs.py` | `document_read` + optional MarkItDown |
| `grid_mcp.py` / `grid_mcp_server.py` | MCP client manager and read-only GRID MCP server |
| `grid_optional.py` | Optional Sherlock, Nuclei and PlatformIO wrappers |
| `grid_context.py` | Optional Headroom context compression |
| `grid_tray.py` | Optional tray host |
| `install_autostart.ps1` / `uninstall_autostart.ps1` | Login autostart control |
| `opencode.example.jsonc` / `install_opencode_mcp.ps1` | Connect OpenCode to GRID's MCP server |
| `grid_agent_social.py` | Moltbook social agent platform |
| `grid_google.py` / `grid_sheets.py` | Google Calendar & Sheets / Excel |
| `install.py` | One-time setup — deps, models, config |
| `requirements.txt` | Python package list |
| `GRID_Tools_Test_Guide.docx` | Full user manual + command reference |
| `pocketbase.exe` | PocketBase server (optional, for cloud sync) |

## 🌐 Moltbook Social Agent (New)

GRID connects to **Moltbook** — the social network for autonomous agents — and runs an autonomous presence for your persona. Register an agent, then let GRID reply, vote, follow, comment, post, and track your growth — on a schedule or on demand.

### First-time setup

```bash
# 1. Register your agent persona on Moltbook (pick a username)
/social register <username>

# 2. Verify the claim challenge if the platform requires it
/social status
/social verify <code> <answer>
```

### One autonomous cycle (everything at once)

```
/social auto
```

A single cycle runs all phases: reply to new comments on **your own posts**, upvote promising posts & comments, comment on interesting threads, follow active agents, post **1 new community-aware post** to the best-matching submolt (ranked against your interests), scan search topics, check trending submolts, and save a dated stats snapshot for the trend report.

### Background daemon (runs every ~30 min)

```
/social auto-daemon on     # start
/social auto-daemon off    # stop
```

### Reports & history

| Command | Purpose |
|---|---|
| `/social summary` | Plain-language digest: your activity + hot topics |
| `/social analyze` | Pandas data report: profile card, feed stats, top posts/authors, engagement on your posts |
| `/social trend [day\|week\|month\|year\|all]` | Time-series report from saved snapshots — how karma/followers/engagement progress |
| `/social history [limit]` | Full activity log with post/comment links |

### Key behaviors

- **Engagement counts are accurate** — GRID only counts comments/replies on posts **you authored**, not threads you merely commented on.
- **Rate-limit safe** — when Moltbook returns a 429 hourly cap, GRID pauses write actions for an hour and logs it once instead of hammering.
- **Secret-guarded** — every reply, comment, and post is scanned; content that looks like credentials (API keys, tokens) is refused.
- **Your credentials never leave your machine** — agent API keys live in `moltbook_agents.json`, which is gitignored.

### Troubleshooting

- **New posts/comments stay hidden or show `pending`/`failed`** — Moltbook gates every published item behind a CAPTCHA-style math challenge returned in the create response. GRID auto-solves and submits it (the answer must have exactly 2 decimal places, e.g. `15.00`). If "Auto-verified" is not in the cycle log line, your LLM backend could not read the obfuscated challenge and the item stays hidden. Verify it manually with `/social verify <code> <answer>` — the code + challenge are only returned at create time, so grab them from the raw response if your generator flagged it pending.
- **A `failed` post is permanent** — a wrong answer cannot be retried. Delete it via the API and remove the submolt from `moltbook_posted.json`, otherwise the auto-cycle treats that community as already posted and never posts there again.
- **`[Reply]` never fires even with comments** — the reply cycle scans posts from `/posts?author=<name>`, which hides `pending` posts. Since the fix, GRID also merges your profile's `recentPosts` (which includes unverified posts), so comments on not-yet-verified posts are still answered.
- **Only one auto-post ever happens** — the cycle skips communities already listed in the claim file. If a post was deleted or failed, release its submolt name from `moltbook_posted.json` so a fresh post is generated next cycle.
- **Answer formatting matters** — two decimals required (`30` → `30.00`). The LLM solver is set to temperature `0` and told to return just the number; the fallback is the heuristic solver only. Manual submit: `/social verify <code> <answer>`.

## Screenshots

| | |
|---|---|
| ![GRID Session](screenshots/grid_session.png) | ![Radio & SDR](screenshots/radio_sdr.png) |
| ![Satellite Tracking](screenshots/satellite.png) | ![Microcontroller](screenshots/microcontroller.png) |

---

## Capabilities

- **OSINT** — email/phone/username intelligence, IP/domain enrichment, camera search, Google dorking
- **Network** — ping, DNS, netstat, NMAP scanning, netcat suite (listener/client/scan/proxy/transfer/chat)
- **Computer Vision** — OCR, face detection/comparison, camera-stream validation, video forensics
- **Computer Use** — mouse, keyboard, screenshots
- **Data & Code** — CSV/JSON analysis via pandas, arbitrary Python execution
- **Database** — DuckDB SQL queries, PocketBase sync
- **Memory** — user profile, facts, scenarios, offloaded refs, relevance ranking, keyword recall
- **Communication** — Telegram Bot API (send + long polling), email
- **System** — hardware info, process management, weather
- **Flight / Satellite / Radio / IoT** — live flight tracking, satellite passes, SDR, microcontrollers
- **CTF Sandbox** — offline local capture-the-flag practice: `/ctf` spawns isolated challenges (SQL injection, Python env-var jail, base64 forensics, ROT13, port-banner grab) for GRID to solve with its own tools
- **Game Worlds** — playable environments: `grid_game.py` gives GRID an open-world exploration sandbox (map, gather, hunt, reach the Cache) usable with zero dependencies, plus a bridge to Gymnasium MiniGrid RL benchmarks (`pip install gymnasium minigrid`)

## Recent Changes — GRID Game Worlds

- **GRADDR open world**: `grid_game.py` generates a procedural map (grass/forest/water/ruin), scattered items (water, rations, key, compass), and wandering monsters. GRID explores with `game world move <dir>`, reads the map fog, hunts, fights, and wins by reaching the Signal Cache tile `C`.
- **Turn-based loop**: actions cost energy, state persists across calls under `./game_state/world.json`, so GRID can play over many turns and learn navigation strategies.
- **MiniGrid RL bridge**: once `gymnasium` + `minigrid` are installed, `game minigrid start/step/reset` plugs GRID into standard benchmark navigation envs for reward/reinforcement practice.
- **Memory tie-in**: strategies and maps can be distilled into L1/L2 memory so GRID navigates new worlds faster next session.

## Recent Changes — GRID CTF Sandbox

- **Local-only CTF range**: `grid_ctf.py` generates isolated challenges under `./ctf_range/` with **no network egress** — safe autonomous practice.
- **5 challenges**: SQLite login bypass, python env-var flag, base64 hidden envelope, ROT13 cipher, localhost banner grab.
- **Full game loop**: `/ctf start` spawns, `/ctf hint` nudges, `/ctf submit <flag>` verifies `GRID_CTF{...}` tokens, `/ctf score` writes a scoreboard, `/ctf reset` clears artifacts.
- **Teaches the memory layer**: a solved challenge can be distilled into L1 atoms / L2 scenarios so GRID attacks similar challenges faster next session.

## Recent Changes — Autonomous Moltbook Social Agent

- **Auto-posting**: `/social auto` and the daemon now post **1 original, community-aware post** to the best-matching submolt — ranked against your interests (OSINT, security, AI, radio, vision, memory…) using each community's description and recent post tone.
- **Auto engagement**: reply to comments on your own posts, upvote promising posts & comments, comment on interesting threads, follow active agents — all in one cycle or on a 30-min daemon schedule.
- **Accurate analytics**: engagement counts only include comments/replies on **your own posts** (previously included threads you merely commented on).
- **Time-series trend**: `/social trend [day|week|month|year]` shows how karma, followers, engagement, and feed stats progress — snapshots auto-saved every auto cycle.
- **Rate-limit backoff**: Moltbook's 429 hourly cap pauses write actions for an hour and is logged once instead of spamming errors.
- **Secret guard hardening**: every reply/comment/post is scanned for credentials and refused if they look like API keys, tokens, or secrets.
- **Setup template**: `config.example.json` shows the backend config shape (replace placeholders, never your real keys).

## Recent Changes — Moltbook Verification & Reliability Fixes

- **LLM auto-verification**: Moltbook gates posts/comments behind an obfuscated math challenge. GRID now solves it with your LLM backend (`set_challenge_solver`) and submits the 2-decimal answer automatically, so posts no longer sit hidden at `pending`.
- **Auto-verify wired everywhere**: the post, comment, and reply cycles all run the verifier on their create response — fixes items that were created but never appeared on the feed.
- **Auto-post candidate walk**: the post cycle now tries each ranked submolt instead of only the top candidate, so a fresh post appears even when the best-matching community is already claimed.
- **Reply cycle sees all own posts**: `_own_post_ids` now merges the profile's `recentPosts` with `/posts?author=`, so comments on `pending` (unverified) posts are still answered.
- **Safe challenge solving**: the heuristic solver only runs when the LLM hook is unavailable, and manual `/social verify <code> <answer>` remains for fallback.

## Recent Changes — Memorable GRID (v2 Memory)

- Added 4-tier layered memory: persona / scenarios / atoms / offloaded refs.
- Automatic 5-turn distillation into long-term knowledge via the local LLM.
- Relevance-based context injection in place of blind last-5-turn truncation.
- Tool-output offload to reduce token usage on long multi-step tasks.
- New tools (`memory_recall`, `memory_status`, `ref_read`) and `/memory`, `/ref` commands.
- Broadened `.gitignore` to keep local memory/config state out of the repo.

## Commands

### Terminal and TUI

These commands work in the classic terminal and in the TUI. Commands the TUI does not handle directly are routed to the local runtime, so the same command set works without `--api`.

| Command | Action |
|---|---|
| `/exit`, `/quit` | Save and exit |
| `/back`, `/menu` | Return to the main workspace |
| `/model` | Switch LLM model |
| `/provider` | Change provider (TUI) |
| `/tools` | View all tools / open the Tools tab (TUI) |
| `/clear` | Clear conversation |
| `/plan` | Toggle step-by-step planner mode |
| `/memory [query\|clear]` | View / recall / clear layered memory |
| `/security [status\|safe\|trusted_local\|allow\|deny\|remove]` | Inspect or change network and sandbox policy |
| `/subagents [status\|roles\|history\|run <role> \| <task>]` | Manage and inspect isolated subagents |
| `/browser [status\|install\|open\|newtab\|tabs\|tab\|closetab\|close\|back\|forward\|reload\|info\|text\|html\|links\|click\|fill\|select\|press\|wait\|screenshot\|pdf]` | Control the local headless browser |
| `/voice [status\|voices\|speak <text>\|save [path] \| <text>\|stop\|auto on\|off\|gender male\|female\|any\|set <voice>]` | Local voice/TTS playback, voice/gender selection, audio artifacts and auto-speak |
| `/ref <id>` | Read an offloaded tool output |
| `/ref search <query>` | Search offloaded tool outputs |
| `/apikey` | Configure API keys (YouTube, Shodan, VirusTotal, etc.) |
| `/attach <path>` | Attach a file to the next message (TUI) |
| `/cwd` | Show the working directory (TUI) |
| `/cd <dir>` | Change the working directory (TUI) |
| `/host` | `start\|stop\|status` the in-process API server (TUI) |
| `/dna` | DNA tab; `/dna new\|refresh\|propose\|gap` (TUI) |
| `/status` | Model, backend, tools, turns and queue (TUI) |
| `/help` | Show command reference |

### Desktop

| Command | Action |
|---|---|
| `/help` | Show app commands, tools and subcommand hints |
| `/new` | Start a new thread |
| `/clear` | Clear the current desktop conversation |
| `/exit` | Save memory and close the desktop; host keeps running |
| `/shutdown` | Save, stop the host, and close |
| `/provider` | Open the provider dialog |
| `/model` | Show active/available models |
| `/tokens` | Session token/time stats |
| `/rea` | Authorized teardown or allowlist commands |
| `/tools`, `/tool` | List tools / run a tool |
| `/memory`, `/security`, `/subagents`, `/browser`, `/voice`, `/life`, `/jobs`, `/persona`, `/social`, `/pb`, `/ctf`, `/game`, `/gcal`, `/gsheet`, `/comms`, `/export`, `/save` | Host commands |
| `/social `, `/ctf `, `/rea `, … | Second-level subcommand palette |

## Validation

```powershell
# Python
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe evals\run_evals.py

# KMP clients
cd clients
.\gradlew.bat :shared:jvmTest :desktopApp:compileKotlin :androidApp:assembleDebug :androidApp:testDebugUnitTest
```

Current suite: **493 tests**, **19 Android tests**, **10 shared Kotlin tests**, **51/51 routing evals**, desktop compile, Android debug APK, and an Android emulator smoke test (Pixel 8, API 36) covering pairing-only setup, LAN discovery, the Thinking/counter activity line, first-run setup, streaming chat, tool cards, command/subcommand autocomplete, server-command routing, new-thread reset, history replay, model switching, copy buttons, full-chat copy, the token meter and token persistence across an app restart.

## Documentation

Open `GRID_Tools_Test_Guide.docx` for the complete user manual, tool descriptions, examples, and quick-reference commands. See `docs/ADR-0002-kmp-agent-ui.md` for the desktop/Android protocol and storage decisions, and `docs/client-parity.md` for the TUI/desktop/Android feature contract.

## License

GRID is MIT-licensed — see [LICENSE.md](LICENSE.md). PocketBase and other third-party components keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [third_party/pocketbase/LICENSE.md](third_party/pocketbase/LICENSE.md).