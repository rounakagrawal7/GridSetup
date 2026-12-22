# Client parity contract

GRID has five user-facing surfaces: four first-class clients plus the lightweight Classic CLI host entry point. They should not all become the same app.

| Client | Role | Target |
|---|---|---|
| Compose Desktop | Canonical desktop client | Full feature parity with the TUI |
| Android | LAN companion | Chat, Life, DNA, Meeting Notes, Pilot approvals, Design/Fleet review cards, approvals and notifications |
| TUI | Reference terminal client and fast testbed | Feature-complete terminal client: Chat, Life, DNA, Tools, Meetings, Pilot and Reviews |
| Web Command Deck | Local browser client served by `grid_api.py` | Broadest visual surface: chat, tools, approvals, voice/TTS + dictation/STT, Life, DNA, workspace canvas, Meeting Notes, Pilot approvals, Design/Fleet Reviews, attachments/media, memory browser and settings |
| Classic CLI | Lightweight host, scripting and fallback terminal | Prompt-first chat/tools/approvals, Life/memory/meeting commands and host flags (`--api`, `--resident`, `--autopilot`); no rich workspace tabs |

## Rules

1. New client logic goes into `clients/shared` first.
2. Desktop is the reference UI. A feature that is TUI-only is not finished.
3. Android is deliberately a companion. It does not need Tools management, host lifecycle or a theme editor.
4. Every AG-UI event must have a defined fallback on every client.
5. No client may require a second GRID process to own `grid_data.duckdb`.

## Feature matrix

| Capability | TUI | Desktop | Web | Android | Classic CLI |
|---|---|---|---|---|---|
| Streaming chat | Yes | Yes | Yes | Yes | Yes |
| Durable runs / reconnect + steer | Yes | Yes | Yes | Yes | No |
| Tool cards | Yes | Yes | Yes | Yes | Compact tool lines |
| Sources / artifacts | Yes | Yes | Yes | Partial | Partial |
| Approvals | Yes | Yes | Yes | Yes | Yes |
| Threads / replay | Yes | Yes | Yes | Yes | Partial (`/history`, `/export`) |
| Model + provider switch | Yes | Yes | Yes | Yes | Yes |
| Slash commands / subcommands | Yes | Yes | Yes | Yes | Yes |
| Tables and key/value cards | Yes | Yes | Yes | Yes | Plain tables |
| Life workspace | Yes | Yes | Yes | Yes | Slash commands |
| DNA rooms and proposals | Yes | Yes | Yes | Yes | No (tool/API only) |
| Meeting Notes workspace | Yes | Yes | Yes | Yes | Slash `/meeting` |
| Pilot approvals + stop cards | Yes | Yes | Yes | Yes | Tool/CLI |
| Design Review cards | Compact text cards + HTML source | Yes | Yes | Yes (sandboxed WebView) | Loopback page/API |
| Coding Fleet review cards | Yes | Yes | Yes | Yes | CLI/API |
| DNA `@grid` / `@opencode` routing | Yes | Yes | Yes | Partial | No |
| Tools tab | Yes | Yes | Tool dock + palette | Out of scope | Slash `/tools` |
| Themes | Yes | Yes | Yes | Follow system | Fixed graphite / `NO_COLOR` |
| Host start/stop | Yes | Yes | No (connects to host) | Out of scope | Yes (host itself) |
| Pairing | Yes | Yes | Yes (login) | Yes | `/pair` |
| Security / channel settings | Safe default + API | Tools preset | Full Settings | Security dialog | Slash/config |
| Memory provenance / tombstones | Yes (API/TUI) | Embedded deck | Yes | Planned | `/memory` commands |
| Semantic memory recall | Yes (hybrid) | Embedded deck | Yes | Planned | `/memory search` |
| Subagents | Tool + `/subagents` | Tool card + `/subagents` | Tool + `/subagents` | Tool card + `/subagents` (no dedicated panel) | Tool/slash |
| Browser automation | Tool + `/browser` | Tool/artifact cards + `/browser` | Tool/artifacts + `/browser` | Tool/artifacts + `/browser` | Tool/slash |
| Voice / TTS | Tool + `/voice` + auto-speak + gender | Tool/artifact cards + `/voice` (host playback) | TTS + dictation/STT + host voice mode | Tool/artifact cards + `/voice` (host playback) | Tool/slash |
| Voice mode + wake word | Out of scope | Embedded Web Command Deck (`Voice mode`, `Hey GRID` wake toggle, waveform) | Yes | Out of scope | Out of scope |
| Host updates | Host CLI/API | Embedded deck Settings → GRID updates | Settings | Out of scope | `--check-update`/`--update` |
| Gateway + scheduled delivery | Slash `/schedule`, `/gateway` | Embedded deck Settings (channels, test send, schedules) + slash commands | Settings | Out of scope | Slash/config |
| Attachments | Partial | Yes | Yes | Yes | No |
| Notifications | No | Native OS | Browser notifications (tab hidden) | WorkManager + foreground | No |

## Client contracts

### Shared

- AG-UI transport and `GridEvent` (including durable-run steering, approval-resolved and resume events, plus `resume(threadId, runId, after)`)
- `GridUiNode` parser for `grid.ui` surfaces
- conversation reducer and activity counters
- tool card, source and artifact models
- Life and DNA API models
- slash palette metadata

### Desktop

- Four workspaces: Chat, Life, DNA, Tools, plus embedded Web Command Deck (avatar, Canvas, Life, DNA, Meetings, Pilot, Reviews, Memory, Settings) inside the desktop window via JCEF/KCEF; `/deck`, `/canvas` or `--deck` open it directly
- Native **Meeting Notes**, **Pilot** and **Reviews** screens backed by the authenticated host API (`/api/v1/meetings`, `/api/v1/pilot`, `/api/v1/design-reviews`, `/api/v1/fleet`): transcript notes + Life/`.ics`, dry-run/live Pilot approval cards with 3s cancel countdown/stop/audit, Design Review comment/select/approve cards and Coding Fleet card inspection with confirm-gated apply
- Modern chat-first graphite UI: calm split-pane shell, centered messages, quiet tool/approval cards and a rounded composer with circular attach/send controls
- `/` autocomplete consumes the live `/api/v1/commands` catalog (host commands, tools, and 3-level subcommands)
- Light/dark graphite palettes shared with Web and Android
- Host lifecycle, provider/model switching, pairing
- Launch-on-demand defaults: no Startup shortcuts, tray or resident at install; closing Desktop stops a host it started; optional Life resident/tray are opt-in via `install_autostart.ps1` / `uninstall_autostart.ps1`
- Native tool cards, tables, forms, approvals and artifacts
- Native **Side chat** panel (`POST /api/v1/agent/side`), inline unified-diff rendering in assistant/tool cards, and Tab-to-accept next-prompt ghost suggestions (shared `clients/shared` helpers)
- Focus-aware native tray notifications for approvals, finished runs and errors with a persisted sidebar toggle (`run/desktop_notifications.txt`)
- Durable chat runs: auto-reconnect/resume with replay, mid-run steering from the composer (Enter), server-side cancel, active-run attach on startup
- Light/dark theme with a shared palette
- Chat and DNA attachments
- Settings for API keys, security policy and channels
- Installer and auto-update (standalone Windows installer, GitHub Releases updater in embedded deck Settings; launch-on-demand defaults)

### Android

- Compact graphite chat shell with model chip, status row, centered messages, clean cards and rounded composer
- `/` autocomplete consumes the live `/api/v1/commands` catalog (host commands, tools, and 3-level subcommands)
- Pairing and encrypted token storage
- Chat, streaming, tool cards, approvals and history
- Native **Side chat** dialog (`POST /api/v1/agent/side`), inline unified-diff blocks, and tap-to-accept next-prompt suggestions
- Local notifications while backgrounded plus the WorkManager alert worker for DNA reviews, pending approvals and recently finished/failed runs (seen-state dedupe)
- Durable chat runs: auto-reconnect/resume with replay, mid-run steering while busy, Stop cancels the host run, active-run attach on startup
- Life: Start/Pause/Resume/Stop, Status/Goals/Diary
- DNA: rooms, messages, gaps, proposals, generations, notifications
- Meeting Notes: list/search/create, structured notes, opt-in Life commitments and `.ics` export
- Pilot: dry-run/live plans, human approve/deny, live 3s cancel countdown, pause/resume/stop, undo and audit
- Reviews: Design Review variant cards with sandboxed WebView previews, comments/selection/approval; Coding Fleet cards with files/tests/diff, approve/deny, confirm-gated apply/cleanup
- Tables and key/value cards from `grid.ui`
- Attachments and share sheet
- Settings: host, model/provider, notifications, security/channel status

Android explicitly does **not** get:

- Tools registry management
- Host start/stop or shutdown
- Theme editor
- Shell/terminal controls

### Web Command Deck

- React + TypeScript + Vite; static bundle served same-origin by `grid_api.py`
- **Graphite design system:** shared Apple-like visual language with Web, Desktop and Android — neutral surfaces, hairline separators, system typography, restrained blue accent, compact ambient avatar status strip (avatar no longer a dominant hero), centered chat column, quiet composer/dock and responsive mobile layout
- Pairing-code login exchanged for an HttpOnly SameSite=Strict session cookie
- Streaming chat, threads/replay, approvals, tool cards, artifacts, tool dock + quick runner, slash command palette
- **Durable runs:** auto-reconnect to an active run with event replay and reconnect banner, attach to an active host run, mid-run steering from the composer, Stop cancels the server run, cross-client approval resolution
- Brain provider + model routing: sidebar provider selector and deck brain chip open a Model & provider modal (Ollama, LM Studio, Magnitude, OpenRouter, OpenAI, Gemini, Groq, DeepSeek, xAI, Mistral; availability/key status, base URL, cloud/optional Magnitude remote API key input, model list + filter, per-provider switch via `/provider` and same-provider model switch via `/model`)
- Browser speech synthesis default + host `/voice` mode + gender/voice/rate settings
- **Life workspace:** Start (optional focus) / Pause / Resume / Stop, 2.5s live activity feed, Status / Goals / Diary views, graceful host-unavailable state, `/life` slash shortcut
- **DNA workspace:** room create / archive / restore / delete, archived filter, SSE live transcript with polling fallback, Send and Ask GRID, Record gap form, Level 2 Propose skill request, proposal cards with Approve / Reject / Request changes, expandable details (files, SKILL.md preview, test output, errors) and colored diffs, generations history, `/dna` slash shortcut
- **Meeting Notes workspace:** list/search, paste or import local transcript files, deterministic structured notes, opt-in Life commitments with optional follow-up goal and local `.ics` download; no bot/cloud fallback
- **Pilot approvals workspace:** create dry-run or live plans, preview, human-only Approve/Deny with live 3-second cancel countdown, Run approved/simulate, Pause/Resume, Stop, Undo, audit log and per-action request approvals
- **Reviews workspace:** Design Review cards (sandboxed `sandbox=""` iframe previews with no scripts/network, comments, selection, approve → locked `decision.json`) and Coding Fleet cards (changed files, diff stat/bounded diff, tests, screenshots, Approve/Deny, double-confirm Apply to main tree, Stop and cleanup)
- **Workspace Canvas:** host-persisted board (`run/canvas.json`) with pan/zoom/fit/reset, draggable colored cards, sticky notes with inline editing, pin-from-host panel (threads, current-session artifacts, REA reports, DNA generations, subagent runs, memory refs), autosave status, keyboard delete/clear confirmation; `/canvas` slash shortcut
- **Attachments/media:** up to 5 files per message via picker, drag/drop or paste; text/code inlined client-side (60k cap), images/video/audio/documents uploaded to `refs/uploads/` (base64 JSON, sanitized names, 15 MB limit) and referenced by host path for analysis tools; attachment chips on pending and sent user bubbles
- **Microphone/STT dictation:** composer mic button; prefers local host STT (`faster-whisper` or `whisper` CLI via `GET /api/v1/stt/status` + `POST /api/v1/stt/transcribe`) with MediaRecorder audio and temp-file cleanup, falling back to Web Speech API browser dictation with live interim text; inline status/error bar; Settings shows dictation availability
- **Memory workspace:** Profile / Atoms / Scenarios / Refs / Tombstones tabs, stats, hybrid keyword + semantic search with scores and provenance, add profile fact, edit atom, forget with inline confirmation/tombstone, tombstone history
- **Settings workspace:** Host / Brain / Voice quick cards, Safe/Trusted-local presets (trusted requires confirmation), effective sandbox/Docker status, network allow/deny rule editor with filter and remove, write-only API key status/save/clear, GRID updates card, messaging gateway + scheduled prompts cards, local data privacy summary; `/memory` and `/settings` slash shortcuts
- **Voice mode + wake word:** continuous conversation toggle with live transcript/waveform, auto-send + auto-speak, configurable wake phrase (`Hey GRID`), browser SpeechRecognition or host-STT chunk fallback, microphone/speaking avatar energy reactions
- **Game-like polish:** optional WebAudio sound cues, smooth transitions, richer fullscreen Core energy scene, speaking reactions, cinematic demo mode (`C`/`Esc`)
- **Updates + Messaging gateway + Scheduled delivery:** Settings cards for GitHub Releases update check/download/install, all fifteen messaging channels including Home Assistant, iMessage bridge, Google Chat, Feishu/Lark, LINE, SMS and IRC (write-only secrets, allowlists, test send), scheduled prompts with channel/recipient and run/pause/resume/remove; `/schedule` and `/gateway` slash commands
- **Client polish:** installable PWA (manifest + offline app-shell service worker, never caching `/api/`), opt-in browser notifications for approvals and finished runs while the tab is hidden, ephemeral **Side chat** drawer (`POST /api/v1/agent/side`) to ask about the active thread without interrupting it or touching tools/memory, inline diff rendering for fenced diffs and tool output, and deterministic next-prompt ghost suggestions in the composer (`Tab` to accept).

## Delivery order

1. ✅ Shared `GridUi` parser and tests
2. ✅ Desktop Tools tab
3. ✅ Android `grid.ui` rendering
4. ✅ Shared conversation reducer extraction
5. ✅ Desktop theme, attachments and DNA mention routing
6. ✅ Android attachments, resume refresh and notification retry
7. ✅ Safe-by-default security, egress for OSINT/REA, policy panels
8. ✅ Memory provenance, tombstones and hybrid semantic recall
9. ✅ Subagents
10. ✅ Browser automation
11. ✅ Voice/TTS (local speech output) + web microphone dictation/STT (browser speech recognition or optional local Whisper on the host)
12. ✅ Web Command Deck first slice (chat, tools, approvals, voice)
13. ✅ Web Life, DNA, Workspace Canvas, attachments/media, microphone/STT, Memory + Settings; next: iOS, cloud backends, advanced web canvas/voice polish
14. Done: standalone Windows installer + auto-update
15. Done: Telegram/Slack/Discord/webhook gateway + scheduled delivery, voice mode + wake word, cinematic mode
16. Done: channel adapter SDK + Home Assistant, iMessage bridge and Google Chat adapters
17. Done: execution-backend SDK (host/docker/ssh/serverless contract) + serverless HTTP sandbox backend
18. Done: Prompt Phase 3 (cache hints, structured/LLM checkpoints, tokenizer calibration, committed snapshots, native arg coercion, parallel safe reads) + MCP deferred-catalog unification
19. Done: client polish — installable PWA/offline shell + browser notifications, Side chat, inline diffs and next-prompt ghost suggestions on Web, with Desktop and Android parity (native side chat, diffs, ghost suggestions, tray/WorkManager notifications)
20. Done: dedicated Meeting Notes, Pilot approvals/stop cards and Reviews (Design + Coding Fleet) workspaces on Web, Desktop and Android backed by authenticated host endpoints; TUI mixins, swallowed-error audit/logging, original `context-diet` skill and refreshed bundled upstream pins
21. Done: TUI terminal-complete workflow surfaces — compact Meetings, Pilot and Reviews tabs backed by the same host endpoints (HostClient over HTTP or in-process `GridAPIServer`), with create forms, search, Life/`.ics` actions, Pilot approve/deny/cancel/request/stop/run/undo/audit and Design/Fleet review actions, slash commands and palette entries
22. Next: final installer/packages publication (tag release, verify EXE/SHA-256, PyPI/uv/Docker, code signing) — parked last and needs explicit go-ahead

## Definition of done

A feature is complete when it appears in the shared core, has a desktop surface, has an Android fallback or a documented exclusion, and is covered by at least one test or CI smoke path.
