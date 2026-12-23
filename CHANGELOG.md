# Changelog

## v3.4.0 - Self-provisioning packages + per-chat delete (Dec 24, 2026)
- Added approval-gated runtime self-provisioning: a persistent user package directory (`%LOCALAPPDATA%\GRID\user-packages`, override `GRID_USER_PACKAGES`) outside the installer-managed payload, added to `sys.path` at startup and to the embedded Python `._pth` by `tools/build_installer.py`, so packages installed by GRID survive updates. `grid_core.deps` now validates PyPI requirement specs, installs with GRID's current interpreter (`sys.executable -m pip install --target <user-packages>`), and exposes `install_missing_package` / `ensure_tool_package` / `missing_tool_packages`.
- Added the first-class `install_package` tool (approval required, dangerous risk, blocked in read-only/deny lists) and wired package-install approvals through the existing permission policy in main runs, TUI, classic CLI, direct `/api/v1/tools/run` (409 approval prompt with package detail) and all client approval cards.
- Missing optional Python tools now self-recover and retry after approval instead of printing manual `pip install` hints: `youtube_transcript` (`youtube-transcript-api`), `screenshot` (`pillow`), `data_analyze` (`pandas`), `web_fetch`/`http_request` (`requests`), desktop mouse/keyboard tools (`pyautogui`), `document_read` (`markitdown`), `micro` (`pyserial`), `radio` (`websocket-client`, `pyrtlsdr`), `game minigrid` (`gymnasium` + `minigrid`), `social` (`requests`, `pandas`, `numpy`) and general `ImportError` auto-recovery through `Tools.safe_execute`. Startup backend/duckdb messages point to `--install-missing` rather than manual pip. `requirements-standalone.txt` now bundles `youtube-transcript-api>=1.0`.
- Added per-chat delete: `ThreadStore.delete`, authenticated `DELETE /api/v1/threads/<id>` (returns the deleted id and a memory-safe message), Web sidebar trash button + inline confirmation + `deleteThread` API, Desktop thread delete + confirmation dialog, Android History dialog per-thread delete + confirmation, TUI `/threads delete <id>`, and host CLI `/threads`, `/delete [id]`, `/threads delete <id>`. Only the saved chat is removed; memory, profile and persona are untouched.
- Bumped version to 3.4.0 (Desktop `packageVersion`, Android `versionName` 3.4.0 / `versionCode` 3), updated README/CHANGELOG, docs and the 95-tool prompt snapshot + GRID Tools Test Guide DOCX (new `install_package` row). Tests added for package spec validation, pip target/persistence, approval gating and denial, install_package tool, YouTube auto-recovery/retry, missing-dependency tool-run approval, thread delete API, user-package paths, installer `._pth`, and client delete controls. Full Python suite 1003 tests OK.

## v3.3.2 - Update handoff CI + short staging paths (Dec 23, 2026)
- Fixed the CI unit-test failure on GitHub Windows runners that use 8.3 short temp paths (`RUNNER~1` vs `runneradmin`): the updater scheduling test now resolves its temp root before comparing the helper launch path.
- Shortened installer transactional staging/backup directories from `.grid-stage-<guid>`/`.grid-backup-<guid>` to `.grid-s-<10>`/`.grid-b-<10>`, keeping the longest bundled Python path (152 chars) safely under Windows' 260-character path limit even for long user profile paths. Updated installer tests to check `.grid-*` cleanup.

## v3.3.1 - Safe in-app update handoff + transactional installer (Dec 23, 2026)
- Fixed in-app **Update GRID** failing with files locked by the running Desktop app (`desktop/app/*.jar`): `POST /api/v1/update/install` now saves memory, writes `run/update_request.json`, schedules a detached `grid_core.update_helper`, stops the host after the response, and Desktop polls the request marker to exit gracefully before the installer starts. The helper waits for host/Desktop/install processes (force-terminating stubborn old processes without `taskkill /T` killing itself), retries until Desktop files are writable, clears the request marker before launching the installer, records `run/update_status.json` / `run/update_helper.log`, and retries installer launch. `grid_agent.py --update` uses the same helper flow. Failures clear the request marker and record the error.
- Installer is now transactional: `tools/installer/GridSetupStub.cs` stages payloads in sibling `.grid-stage-*`, swaps managed directories (`desktop`, `runtime`, `web`, `android`, `docs`, `grid_core`, `third_party`) to remove stale jars/assets, backs up other payload files to `.grid-backup-*` before replacing them, retries locked IO, and automatically rolls back old dirs/files on failure. It also closes/terminates running GRID/Desktop/python processes from the install directory (5s graceful close, then forced) before applying, so updates launched by older v3.2.1/v3.3.0 hosts still succeed. Added `--install-dir` and `--no-shortcuts` installer flags for isolated update tests.
- Tests: update request/helper scheduling and failure cleanup, helper stop/wait/unlock/launch flow, end-to-end fake installer launch, API update install scheduling/shutdown, Desktop request-marker polling, and compiled installer transactional rollback + stale-file cleanup + config/refs preservation. Full Python suite 986 tests OK.

## v3.3.0 - Desktop client launchers + bundled Android APK (Dec 23, 2026)
- Desktop sidebar now has **GRID TUI**, **GRID Web**, **GRID CLI** and **Android app** buttons:
  - **GRID TUI** opens a Windows Terminal/PowerShell/terminal window running `grid_tui.py --connect <host> --token-file <root>/run/api_token`, attached to the running Desktop host; launcher scripts are written under `run/launchers/` and pause on exit errors.
  - **GRID Web** asks the host for the one-time pairing code and opens the system browser at `/?pair=<code>`; the Web app consumes the code, signs in automatically and strips `?pair=` from the address bar/history. External browser sign-in no longer needs manual pairing when launched from Desktop.
  - **GRID CLI** opens the classic prompt-first CLI attached to the running host using the new `grid_agent.py --connect [URL]` mode (`--token` / `--token-file`): streams host `TEXT_MESSAGE_CONTENT` into the graphite `_print_turn` renderer, shows tool step lines, prompts `[y]es/[n]o/[a]lways` for host approvals, routes slash commands to `/api/v1/command` (`/model`, `/memory`, ...), and supports `/host`, `/new`, `/help`, `/exit`.
  - **Android app** dialog detects the bundled `android/GRID-Android.apk` (or a local Gradle debug/release APK in a source checkout), shows its size, saves it one-click to `Downloads/GRID-Android.apk`, opens the Downloads folder, lists sideload/pairing steps and jumps to **Pair phone**.
- Installer now bundles the Android APK at `android/GRID-Android.apk`: `tools/build_installer.py` accepts `--android-apk` (auto-detects a built debug/release APK for non-smoke builds, logs when missing), and `.github/workflows/release.yml` sets up the Android SDK, runs `:androidApp:assembleDebug`, passes the APK to the installer and smoke-checks the extracted APK. Android app `versionName` bumped to 3.3.0 / `versionCode` 2.
- Tests: installer Android bundling + missing-APK validation, desktop packaging markers for the four buttons/helpers, release workflow Android wiring, Web `?pair=` auto-login Playwright test, and host-connected classic CLI routing/approval test. Full Python suite 981 tests OK; Desktop and Android Gradle builds OK.

## v3.2.1 - Desktop packaged runtime fix (Dec 23, 2026)
- Fixed the installed Compose Desktop app failing with `java/net/http/HttpClient` (`NoClassDefFoundError`) when clicking **Start GRID host** (or when the desktop host client checks the local API): the jpackage/jlink runtime only included `java.base java.datatransfer java.xml java.prefs java.desktop java.logging jdk.crypto.ec`; `clients/desktopApp/build.gradle.kts` now adds `modules("java.net.http")` to `nativeDistributions` so the HTTP client used for host health checks, approvals and Command Deck session exchange is present in the packaged runtime. Also updated the stale desktop `packageVersion` (3.0.0 -> 3.2.1) and bumped the project version to 3.2.1; added `tests/test_desktop_packaging.py` regression coverage.

## v3.2 - authorized reverse-engineering (Dec 2026)
- Final packaging pass (Dec 23): added an optional code-signing hook to `tools/build_installer.py` (`--sign-command` / `GRID_SIGN_COMMAND`, placeholder `{file}`) that signs staged Desktop executables before payload creation and the final `GRID-Setup-<version>.exe` afterwards, failing the build on signing errors; `tests/test_installer.py` covers the hook. `.github/workflows/release.yml` passes the optional `GRID_SIGN_COMMAND` secret, verifies Authenticode signatures when configured, and prepends an install note (unsigned SmartScreen guidance + `checksums.txt` SHA-256 verification, or signed notice) to the published release body. README section 2b and new `docs/RELEASING.md` document the unsigned-release note, checksum verification, signing options and release steps. Added 3 regression tests for the signing hook; full Python suite 972 tests OK.
- README + screenshots refresh (Dec 23): refreshed GitHub README screenshots for Web Command Deck, Compose Desktop, TUI (Pilot tab), Android companion, workflow workspaces and Classic CLI; removed stale pre-graphite Radio/Satellite/Microcontroller screenshots; corrected the test badge to 969 and clarified the runtime tool count (**97 tools**: 94 core registry tools across 16 capability groups + 3 bundled Python skill tools `text_stats`, `slugify`, `goal_contract`, plus enabled local tool plugins). Replaced stale "four-tab" copy with the seven-tab TUI workspace.
- Web/Desktop hidden-sidebar avatar fix (Dec 23): removed legacy `.app-shell.chrome-hidden` orb-deck/hero sizing in `web/src/focus.css` that reactivated a 270px avatar stage when sidebars were hidden, clipping the compact avatar inside the deck. The compact 64px graphite orb strip now stays intact while the shell simply reclaims the space; added CSS regression coverage and a Playwright layout check, rebuilt `web/dist`.
- TUI terminal-complete workflows (Dec 23): added compact **Meetings**, **Pilot** and **Reviews** tabs plus `/meetings`, `/pilot`, `/reviews` commands, palette entries and `Ctrl+5..7`. Backed by the same host APIs as Web/Desktop/Android via a `WorkflowApi` facade (`grid_core/tui_workflows.py`): `HostClient` over HTTP in `--connect` mode, or the in-process `GridAPIServer` endpoint mixins in local TUI mode. Includes transcript/meeting create + search + Life/`.ics` actions; Pilot plan creation, preview, Approve/Deny/Cancel/Request, pause/resume, Stop, Run, Undo, audit viewer and live detail polling; Design Review variant/comment/HTML-source/approve and Coding Fleet card/approve/deny/confirm-gated apply/stop/cleanup, plus generic modal forms and compact graphite panes. `HostClient` gained workflow endpoints; `tests/test_tui.py` and `tests/test_tui_host.py` cover the new workspaces and adapter (80 TUI tests OK; full Python suite 969 tests OK). Updated `docs/client-parity.md` with the 5-surface matrix and README.
- Classic terminal CLI graphite redesign (Dec 23): replaced the Matrix neon-green theme, ASCII banner/screen clear and legacy `1/2/3` menu in `grid_agent.py` with the compact graphite palette from `DESIGN.md` (blue `#0a84ff` accent, neutral text/muted metadata, semantic success/warn/error), a clean startup header, prompt-first `›` loop, unboxed user/assistant turns, compact tool lines, `/history`, `/menu` → help behavior, `NO_COLOR`/`TERM=dumb` plain fallback and fixed code-block highlighting (`github-dark`, Rich `Capture.get()` bug), and restored `/` prompt_toolkit completion (missing `_PROMPT_SESSION` state after the slash-metadata refactor plus a `NO_COLOR` style bug). Presentation tests added in `tests/test_cli_presentation.py`; full Python suite 955+ tests OK (960 with autocomplete regression test).
- Workflow client UIs + polish (Dec 22): dedicated **Meeting Notes**, **Pilot approvals** and **Reviews** workspaces in Web, Desktop and Android backed by new authenticated `/api/v1/design-reviews` and `/api/v1/fleet/sessions` endpoints (Design comments/selection/approval + sandboxed previews; Fleet cards, screenshots, approve/deny, `confirm: true` apply/cleanup; Pilot human approve/deny + live 3s cancel countdown/stop/pause/undo/audit). TUI Life/DNA/host-API/tool handlers extracted into `grid_core/tui_life.py`, `tui_dna.py`, `tui_host_api.py` and `tui_tools.py` mixins; all remaining 206 broad `except Exception: pass` handlers now call `note_swallowed` -> `run/errors.log` (regression test prevents regressions); added original `context-diet` skill with read-only stdlib `context_audit.py` (oversized/duplicate/skill context audit + diet plan); refreshed bundled upstream pins (`ffmpeg-skill` 4.40.43, `last30days` 5.1.2, Claude-BugHunter + `hunt-crypto`; Superpowers and CLI-Anything verified current). Full Python suite 955 tests OK; Web build/typecheck, shared Kotlin tests, Desktop compile, Android unit tests and debug APK OK.
- Ecosystem + local-first workflows + Pilot Mode + reliability (Dec 22): see README and docs/PILOT_MODE.md; 94 tools (`meetings`, `pilot` added).
  - **Ecosystem compatibility:** pinned permissive catalog entries (mattpocock tdd/diagnosing-bugs/architecture, Gemini API dev/CLI, Stitch design skills with namespaced name normalization, MengTo design/video skills, explainer-video, cinetic-studio, PaperDraw root skill); safe skills-only plugin-bundle importer for `.codex-plugin/.cursor-plugin/.claude-plugin/plugin.json` (`skill_cli.py import-bundle`, `catalog import-bundle`) and `skill_cli.py export-bundle` Agent Skills layout; remote Streamable HTTP MCP client with JSON/SSE, OAuth 2.0 discovery, PKCE login/refresh and CLI; read-only GRID MCP helpers (`memory_search`, `storage_briefing`, redacted `life_status`, `skills_list`, `meetings_search/list/show`).
  - **Local-first Meeting Notes:** `meetings` tool / `/meeting` / authenticated API / read-only MCP / `meeting-notes` skill; local Whisper hook (segments preserved), deterministic summary/decisions/action items/owners/due dates/follow-ups/risks/quotes, JSON+Markdown+transcript under `refs/meetings`, SQLite FTS5 search + transcript mirror, opt-in Life commitments and local `.ics`, protected from prune, no bot/cloud fallback or auto-install.
  - **Design system + Design Review:** root `DESIGN.md` authored from real `web/src/design.css` tokens; `design-review` skill + `grid_design_review.py` loopback token-protected review server with sandboxed iframe previews/CSP, choose/edit/comment/approve, immutable `decision.json`; `lean-planning` design gate.
  - **Paper/motion skills:** original `paper-figures` (multi-variant LaTeX workflow, vector export, proofreading) and `motion-video` (storyboard/pacing/render QA + stdlib `motion_qa.py` deterministic timeline/captions/contact-sheet/pace checks).
  - **Approval-first Pilot Mode:** `pilot` tool, `grid_pilot.py`, authenticated `/api/v1/pilot/...` API, fail-closed `grid_pilot_mcp.py` (preview/request/status only), `pilot-mode` skill, `docs/PILOT_MODE.md` threat model; dry-run default, per-action/sequence human approval, 3s cancel countdown for sensitive actions, pause/stop/resume, undo, credential refusal/PII redaction, blocked apps, audit JSONL, optional Windows local driver disabled by default, TTL.
  - **Missions/outcomes/fleet/Landlock/untrusted/REA graph:** mission per-run/per-day budgets + rules + checkpoint handoff enforced in orchestrator; verified-outcome store with skill suggestions preferring proven strategies; worktree coding-fleet reviewer cards + approval-gated apply (`grid_fleet.py`); Linux Landlock detection/doctor + optional host write-restriction enforcement (`ops doctor`, `/security status`); explicit `<untrusted_tool_output>` boundaries in orchestrator/subagents; REA evidence-bound findings graph with asset/exploration views, hash verification, retests and noise governor.
- CI fix + regression tests (Dec 22): plugin validation, integrity hashing and install copying now ignore generated Python bytecode caches (`__pycache__/`, `.pyc`, `.pyo`), so CI's `compileall` before unit tests no longer breaks local plugin catalog imports from `examples/plugins/text-stats`; added regression tests for direct install and local catalog import with bytecode caches. The CI Unit tests step now also reports the failing unittest tail as a public check annotation when a run fails. Full suite 865 tests OK.
- Native GRID skills + storage briefing (Dec 22): added the original Figures skill pack (`skill_library/figures/`, `figures-review/`, `figures-publish/`) covering data auditing, chart selection, accessibility, print/export sizing, captions/alt text/provenance and pre-publication review, plus a standard-library palette contrast/grayscale checker (`skill_library/figures/scripts/palette_check.py`); added the original `lean-planning` skill with compact plan template, `[NEEDS CLARIFICATION]`/`[ASSUMPTION]` marker discipline, 2-5 vertical phases, acceptance evidence, security gates, change control and evidence handoff. Added read-only `ops briefing` / `/security briefing` / `python grid_ops.py briefing [--no-record] [--days N] [--json] [--path DIR]`: disk total/used/free, GRID budget status, largest managed files, bounded focus-folder scan (no symlink following), 7-day trend from protected `run/storage_history.json` snapshots and low-space/over-budget warnings; cleanup still requires explicit `ops prune`. Wired subcommand/slash metadata, docs and tests (`tests/test_grid_native_skills.py`, storage briefing tests in `tests/test_ops.py`); full suite 863 tests OK.
- Deeper code health + load benchmarks (Dec 22): extracted tool domains into `grid_core/tool_comms.py` (netcat/comms tools), `grid_core/tool_osint_tools.py` (webcam/dork/OSINT tools) and `grid_core/tool_data.py` (`_LOCATIONS`, `_WMO_CODES`), reducing `grid_tools.py` from ~4.5k to ~2.9k lines with `Tools` wrappers and module re-exports preserved. Extracted `LLMBackend` -> `grid_core/llm_backend.py` and `Recaller` -> `grid_core/recaller.py` with lazy runtime lookups so all existing `grid_agent` monkeypatches and path/config overrides keep working; `grid_agent.py` drops from ~5.1k to ~3.2k lines. Extracted TUI theme/helpers -> `grid_core/tui_theme.py` and modals/panes/console/host facades -> `grid_core/tui_widgets.py`, re-exported from `grid_tui.py`. Added deterministic load benchmark harness `grid_core/load_bench.py` + `tools/bench_load.py` (prompt build, command catalog, gateway status, tool parse, temp DuckDB memory search, optional cold import subprocess) with JSON budgets and `tests/test_load_benchmarks.py`; added extraction-boundary tests in `tests/test_modules.py`; full suite 853 tests OK.
- Channel breadth + gateway durability (Dec 22): added four channel adapters under `grid_core/channels/` — **Feishu/Lark** (`feishu`: custom-bot webhook or app-API tenant-token send, event callbacks with `X-Lark-Signature` / verification-token / legacy secret, user/chat allowlists), **LINE** (`line`: push API, `X-Line-Signature` webhook verification, user allowlist), **SMS** (`sms`: Twilio-compatible Messages API with form-encoded request body + Basic auth, JSON/form-encoded inbound, optional `X-Twilio-Signature` verification, sender allowlist) and **IRC** (`irc`: live TCP/TLS client with NICK/USER/JOIN, PRIVMSG chunking, channels + nickname allowlists, optional server PASS, IRCv3 msgid dedupe, reconnect backoff). `parse_channels`, `/api/v1/gateway/channel`, `config.example.json`, `ops` audit, Web Messaging settings and docs updated to 15 channels; `_read_json` now accepts form-encoded callbacks for Twilio SMS. `GatewayHub` now supports a durable `state_file` (config `gateway.state_file`, API default `refs/rea/gateway/state.json`): atomic persistence of conversation versions, Telegram polling offset (via `TelegramBot` offset callback), Matrix `/sync` resume token and bounded inbound-message dedupe (7-day TTL, 2000 entries) across restarts, with `durability` counters in `/api/v1/gateway`; duplicate webhooks/polling events return `{duplicate: true, ignored: true}` without re-running the handler. Tests: new `tests/test_channel_breadth.py` + API form/dedupe/state coverage; full suite 848 tests OK.
- Client/mobile polish (Dec 22): new shared KMP `ClientPolish.kt` (`suggestNextPrompt`, `looksLikeUnifiedDiff`, `parseDiffLines`, `splitMessageBlocks`, `buildSideChatContext`) with 6 new JVM tests in `ClientPolishTest.kt` (19 shared Kotlin tests total). Desktop gains a native **Side chat** panel backed by `POST /api/v1/agent/side`, inline unified-diff rendering in assistant/tool cards, Tab-to-accept next-prompt ghost suggestions, focus-aware tray notifications for approvals/run finished/errors with a persisted `Notifications on|off` sidebar toggle (`run/desktop_notifications.txt`). Android gains a Side chat dialog, colored inline diff blocks, tap-to-accept next-prompt suggestions, foreground-background local notifications for approval/finished/error events, and the background `DnaAlertWorker` now also polls `/api/v1/agent/runs` for pending approvals and recently finished/failed runs with seen-state dedupe. Added `tests/test_client_polish_parity.py` (3 source-parity tests); full Python suite 835 tests OK, shared JVM tests/Android tests/Desktop compile/Android assembleDebug OK.
- Plugin runtime v2 completion (Dec 22): enabled tool plugins now join the normal agent deferred tool catalog as `plugin_<id>` (`Tools.plugin_registry`, `runtime_enabled`, `is_enabled`; dynamic prompt/tool_search/tool_describe/native tool_call support; permission class `confirm` so read-only/ask approval gates apply; `/api/v1/tools` includes them). Plugin catalog now surfaces local plugin entries: added `plugin_catalog_entries` + local-only import (`grid_core/plugin_catalog.py`), bundled example tool plugin `examples/plugins/text-stats` (`grid-text-stats` catalog entry), authenticated `GET /api/v1/plugins/catalog` + `POST /api/v1/plugins/catalog/import`, `/catalog list|info|installed|import` support, and Web **Settings → Plugins** catalog section with explicit two-step local import. Added Android read-only **Plugins** dialog (`fetchPlugins`, status/integrity/permissions) and `/plugins` server-command routing; `PluginManager` now refreshes state across managers and exposes `plugin_dir`. Tests: 3 new Python tests (agent registry + approval, catalog local import, catalog API) + Web Playwright catalog import/run flow + Android palette test; full Python suite 832 tests OK, Gradle Android tests/assembleDebug + Desktop compile OK.
- Plugin runtime v2 + Plugins UI (Dec 22): extended `grid_core/plugins.py` with sandboxed **tool plugins** (`kind: "tool"`, single `.py` entry defining `run(input: str) -> str`). Tool plugins require the `tool` permission only, run in an isolated Python worker (`-I`) with a pre-installed audit hook blocking filesystem open/write/delete, sockets/network, subprocesses, os.system/fork/exec and dangerous imports (ctypes/socket/subprocess/multiprocessing/etc.), plus 10s default timeout (0.2–30s), 64KB output cap, disabled-by-default and SHA-256 tamper checks. Added `PluginManager.run_tool/active_tools` and authenticated `POST /api/v1/plugins/tool/run`. Added Web **Settings → Plugins** card (`PluginsCard.tsx`, `getPlugins/installPlugin/pluginAction/runPluginTool` API helpers) to install local folders, enable/disable/remove, inspect permissions/integrity and run enabled tool plugins; new CSS for plugin rows. Tests: 4 new tool-plugin sandbox/timeout/manifest/API tests + `/plugins` host slash command surface (`list/install/enable/disable/remove/run/help`, in `/api/v1/commands` for TUI completion) + Web Playwright Settings Plugins card test (8 plugin tests total); full suite 829 tests OK.
- Plugin runtime v1 - local content plugins (Dec 21): new `grid_core/plugins.py` validates `grid-plugin.json` manifests fail-closed (slug id, x.y.z version, api_version 1, permissive license allowlist, content-only kind, declared `prompts`/`skills` permissions, allowed file suffixes, size/count caps, no symlinks), installs local folders disabled by default under `refs/plugins/installed/<id>` with a SHA-256 tree hash, supports enable/disable/remove with tamper detection (hash mismatch disables and blocks re-enable), and exposes active prompt content. New `grid_core/api_plugins.py` mixin adds authenticated `GET /api/v1/plugins`, `POST /api/v1/plugins/install` (`{path}`) and `POST /api/v1/plugins/action` (`{id, action: enable|disable|remove}`) with audit logging; `config.example.json` adds `plugins.dir`. 3 new tests in `tests/test_plugins.py`; full suite 823 tests OK.
- Code health + scale tests (Dec 21): split large modules and made background failures observable. New `grid_core/provider_presets.py` centralizes all 10 provider presets and key maps for API/CLI/TUI; `grid_core/api_stores.py` owns `ThreadStore`, `SSEStream`, `_QuietHTTPServer`, `PairingManager` and `DiscoveryResponder`; `grid_core/api_commands.py` owns `/command` handlers, `grid_core/api_data.py` owns canvas/upload/STT/memory endpoints, `grid_core/api_ops.py` owns gateway/schedule/update endpoints and `grid_core/api_dna.py` owns DNA rooms/proposals/wake flows; `grid_core/slash_metadata.py` centralizes CLI slash metadata/completion; `grid_core/errors.py::note_swallowed` logs previously silent failures. `grid_api.py` drops from ~6,874 to ~3,336 lines (≈51% smaller) while preserving re-exports and routes; 186 silent `except Exception: pass` handlers across `grid_api.py`, `grid_agent.py`, `grid_tui.py`, `grid_tools.py` and `grid_db.py` now record caller location to `run/errors.log` without changing fail-closed behaviour. Added `tests/test_scale_concurrency.py` (7 tests) covering concurrent thread-store writes/reads, pairing races and lockout, atomic concurrent SSE writes, concurrent DuckDB writes/searches, parallel HTTP + 6 streaming agent runs, module boundaries and swallowed-error logging; full suite 820 tests OK.
- Provider breadth (Dec 21): added five OpenAI-compatible cloud providers - **Gemini** (`gemini_api_key`), **Groq** (`groq_api_key`), **DeepSeek** (`deepseek_api_key`), **xAI** (`xai_api_key`) and **Mistral** (`mistral_api_key`) - alongside Ollama, LM Studio, Magnitude, OpenRouter and OpenAI (10 total). Host API `PROVIDERS`/key-status/model-list/switch routes, CLI backend selection/check/ensure-server/API-key menu, TUI provider definitions, Desktop provider defaults and key persistence, `grid_core/subagents.py` role overrides and `config.example.json` updated; API test updated and 2 new tests in `tests/test_provider_breadth.py`; full suite 813 tests OK.
- Unified slash-command catalog + autocomplete parity (Dec 21): new authenticated `GET /api/v1/commands` returns one canonical catalog (currently 114 commands) built from host-local commands, every registered tool, and `grid_subcommands.py` metadata including third-level nested subcommands (for example `/life goal add|done`). Added `/schedule`, `/gateway`, `/export`, `/subagents` and `/ref` metadata plus nested subcommand helpers. TUI completion merges the catalog (including nested suggestions) and routes tool-only commands through the agent; Desktop Compose, Android and Web fetch `/api/v1/commands` and merge it with client-only commands, supporting three-level autocomplete and tool-command routing through the agent (normal approvals still apply). Updated Desktop/Android server-command sets to cover `/schedule`, `/gateway`, `/compact`, `/prompt` and all host handlers; rebuilt `web/dist`; updated the running Web and Android demos. 2 new Python catalog tests in `tests/test_command_catalog.py`, 1 new Web Playwright autocomplete test, and 2 new Android palette tests; full Python suite 811 tests OK.
- Visual/UX overhaul (Dec 21): one shared calm "graphite" design system across Web, Desktop and Android - neutral surfaces, hairline dividers, system typography, restrained Apple system-blue accent, rounded chat-first layouts and reduced chrome. Web replaces neon green/glass/scanline styling across all stylesheets with a blue/graphite palette, introduces `web/src/design.css`, a compact ambient avatar status strip (avatar demoted from hero; optional fullscreen **Avatar** and **Ambient** modes remain), centered chat column with blue user bubbles and clean assistant cards, rounded composer/dock, quiet sidebars/right rail, restyled login and shared surfaces for Memory/Settings/Life/DNA/Canvas; orb, brand mark and PWA colors retinted; copy humanized. Desktop Compose adopts dark/light graphite palettes and rounded shapes, flat chat canvas, blue user bubbles, borderless assistant replies, compact sidebar/header and rounded composer; Android adopts matching dark graphite colors, consolidated header, clean bubbles/cards and rounded composer. README, `docs/client-parity.md`, `web/dist` rebuilt; Web Playwright/API suite (29 tests), Gradle client compile/tests and full Python suite (808 tests) pass; 2 new design-system tests in `tests/test_design_system.py`.
- Memory & context depth (Dec 21): new offline memory evaluation harness (`evals/memory_cases.json`, `evals/memory_eval.py`, 10 deterministic cases) moved from 2/10 to 10/10. `grid_core/memory_quality.py` adds conflict/update detection, recency decay + importance ranking, and project scoping; `GridDB` gains `memory_meta` (importance, project, timestamps, `superseded_by`), supersedes conflicting atoms read-only within the same project, hides superseded items from listing/embedding, and exposes project-scoped search. Profile updates now replace conflicting facts unless explicitly forgotten, and recursive project detection (`[project:name]` or active project) scopes both hybrid memory recall and transcript FTS5 sessions/turns. `grid_core/background_summary.py` adds opt-in background session summaries with deterministic fallback, configurable turn cadence and persisted state; `grid_core/tokenizer.py` adds optional local `tiktoken` encoding mode and observed-usage calibration (`prompt.tokenizer.calibrate_from_usage`, clamped adjustment, persisted calibration file) while keeping the 4.0 default exact; `grid_core/prompt.py` adds per-provider cache strategies (OpenAI hints vs Anthropic/OpenRouter `cache_control` breakpoints), TTL/retention and minimum prefix token gating, and `LLMBackend` records observed usage and applies cache markers only when selected. `config.example.json`, README, `docs/PROMPT_AND_TOOLS.md` and 11 new tests in `tests/test_memory_depth.py` updated; full suite 806 tests OK.
- Client polish (Dec 21): Web Command Deck is now an installable PWA (`web/public/manifest.webmanifest`, offline app-shell service worker `web/public/sw.js` served with no-store + `Service-Worker-Allowed: /`, `webmanifest` MIME, meta tags; never caches `/api/` or `/models/`). Opt-in browser notifications (topbar bell, localStorage preference, hidden-tab only) fire for `grid.approval_required`, `RUN_FINISHED` and `RUN_ERROR`. Added ephemeral **Side chat** drawer + `POST /api/v1/agent/side` (authenticated one-shot context Q&A via backend `chat`, context/question char caps in `api.side_chat_*`, no tools/run state/memory writes, audited). Added inline diff rendering (`DiffView`, assistant fenced diffs and tool output) and next-prompt ghost suggestions (`suggestNextPrompt`, Tab/click to accept, hidden while running/typing/approvals pending). New `client-polish.css`; web bundle rebuilt. 3 new tests in `tests/test_client_polish.py`.
- Prompt Phase 3 + MCP unification (Dec 21): `grid_core/prompt.py` adds schema-validated/coerced native tool arguments with aliases, provider-aware prompt-cache hints/TTL (off by default, OpenAI-compatible `prompt_cache_key`/`prompt_cache_retention` via `prompt.cache`), deterministic committed prompt snapshots (`tests/fixtures/prompt_snapshot.json`, `tools/check_prompt_snapshot.py`, CI step) and calibrated token estimates (`grid_core/tokenizer.py`, `prompt.tokenizer` provider/model ratios with context-scoped calibration). Safe read-only native tool batches execute concurrently (up to 4 workers, policy-checked, original order/checkpoints preserved; `prompt.parallel_read_tools`). `grid_core/compaction.py` adds structured checkpoints (Current goal, Open items, Decisions, Files touched) and optional LLM-assisted summaries (`prompt.llm_checkpoint`) with deterministic fallback. `grid_mcp.py` adds `mcp__<server>__<tool>` discovery/invocation through `tool_search`/`tool_describe`/`tool_call`, schema budgets, tool-list caching, allowlist/disabled filtering, OAuth token-file env injection, reconnect with backoff and transport-vs-tool error handling; legacy MCP tools remain. `LLMBackend` records cached-input usage separately; `config.example.json`, README and `docs/PROMPT_AND_TOOLS.md` updated. 17 new tests in `tests/test_prompt_phase3.py`.
- Execution-backend SDK + serverless sandbox (Dec 21): new `grid_core/execution/` defines the shared backend contract (`ExecutionJob`, `ExecutionResult`, `ExecutionEvent`, `ExecutionBackend.run/stream/cancel/job_status/status/cleanup`, registry `register_execution_backend`/`get_execution_backend`/`execution_backend_schema`) with built-in `host`, `docker`, `ssh` and **serverless HTTP** backends. `grid_core/sandbox.py` now parses/validates `security.machines.<name>` entries with `backend: "serverless"` (https-only except loopback, write-only bearer token for non-loopback hosts, configurable `auth_header`/`auth_scheme`, `status_url`/`cancel_url`/`cleanup_url`, poll/max-wait/output limits), routes `security.sandbox.mode: "serverless"` / `machine` / `serverless:<name>` and `machines run` through the backend, supports sync + async polling/cancel/timeout/cleanup, enforces `security.network` via `safe_request` before dispatch, redacts tokens/URL paths/queries/errors from status/events, and keeps normal permission/approval gates in `run_command`/`run_code` (host fallback does not trigger for serverless). `GET /api/v1/security` exposes `execution_backends`; `machines` help/list/info/doctor and `ops` audit cover serverless validation/egress; docs/README updated. 14 new tests in `tests/test_execution_backends.py`.
- Channel adapter SDK + new channels (Dec 21): extracted `grid_core/channels/` (`ChannelAdapter`, `ChannelField`, registry `register_channel`/`get_channel_adapter`, `channel_schema`) so each channel owns config normalization, secret-free status, outbound send and inbound auth/parsing; `parse_channels`, `GatewayHub.status/send/reload/start/stop/process_inbound` dispatch through adapters and `GET /api/v1/gateway` exposes `channel_schema`. Added **Home Assistant** (notify service REST calls with long-lived token + entity/sender allowlists), **iMessage** (BlueBubbles-compatible local/remote bridge send + inbound event parsing, ignores `isFromMe`, handle/chat-GUID allowlist) and **Google Chat** (space webhook send + interaction callbacks with signing HMAC or verification token only when `require_signature: false`, user/space allowlists). New adapters default to `require_signature: true`, ship disabled in `config.example.json`, use write-only secrets and fail closed when disabled or unlisted; `ops` audit flags enabled channels without allowlists; Web Messaging settings exposes all eleven channels and `web/dist` was rebuilt. 12 new tests in `tests/test_channel_adapters.py` plus gateway API coverage; docs updated.
- Durable resumable/steerable main turns (Dec 20): `GridOrchestrator.process` gains steering and checkpoint hooks; each main-chat run is persisted under `run/main_runs/<runId>.json` with an ordered AG-UI event log (`seq`), checkpoint, steering queue, pending approvals and status. New `/api/v1/agent/resume` (replay after `after`/`?after=` + live follow; AG-UI SDK compatible), `/api/v1/agent/steer`, `/api/v1/agent/cancel`, `GET /api/v1/agent/runs` and `GET /api/v1/agent/runs/<id>`; pending approvals are durable and broadcast `grid.approval_resolved` to every attached client, and waiting/interrupted runs resume on host startup or approval. Added `grid_core/main_runs.py`, `api.runs_dir` and `api.approval_timeout_seconds`. Web gains reconnect banner with automatic event replay, mid-run steering from the composer, Stop cancels the server run, active-run attach banner and approval-resolved syncing; TUI host client auto-reconnects/replays, steers, cancels server-side, and local TUI steering applies queued messages between turns; Shared/Android/Desktop clients parse steering/approval/resume events, support reconnect/resume and attach on startup, mid-run steering, and server-side Stop. 16 new Python tests plus 2 shared Kotlin tests; web bundle rebuilt.
- Security leftovers (Dec 20): one-off host-command approval when Docker is unavailable — `run_command`/`run_code` can be approved once on the host (`HOST_FALLBACK_RISK`, never remembered by "always"/`auto_approve`, denied unattended/read-only/deny) without switching to the broad Trusted local preset; `host_fallback_required` skips remote SSH/machine backends. Guarded HTTP requests now DNS-resolve allowlisted hostnames, reject any link-local/multicast/reserved/private/loopback answer that policy does not allow, and pin the connection to the vetted IP through a custom `requests` adapter while keeping TLS SNI/cert hostname checks; metadata addresses stay blocked even in network `open` mode, and browser routes check resolved addresses. Sample `config.example.json` enables `require_signature: true` for public callback channels; Messaging UI renders per-channel signing secrets/toggles, defaults new channels to requiring signed callbacks, and WhatsApp requires `app_secret` (generic HMAC fallback no longer applies when signature verification is required); docs updated. 15 new regression tests.
- Security hardening pass (Dec 20): closed the permission-policy wiring gaps found by the full-code audit — `safe_execute` now fails closed (config ask policy) when no policy is attached; classic CLI (`build_cli_policy` interactive approvals), standalone Telegram, gateway replies, scheduled jobs, background subagent jobs/resume threads and the default subagent executor all run under a `PermissionPolicy`; autopilot stop paths restore the previous policy instead of clearing it. Added input-aware risk (`grid_permissions.effective_risk`): subagent coder/general roles require approval, credential/config/key files and paths outside the workspace are `protected` in ask/auto/life/read-only modes, and `grid_api._tool_run` uses the same risk and deny checks. Network hardening: redirects are re-checked hop-by-hop via `safe_request` (web_fetch/http_request/data_analyze/OSINT/REA/web search HTML), default `allow_private` is false, and link-local/cloud-metadata/multicast/reserved IPs are always blocked. `db_query` now validates a single read-only statement with DuckDB `extract_statements` and GridDB disables + locks external file access (`enable_external_access=false`, `lock_configuration=true`). Expanded destructive-command/code detection and secret redaction (`grid_core.audit.redact_text`) across audit logs, tool-result previews, step logs, client tool-arg events, approval cards and API approval events. Added signed webhook verification (Slack timestamp+HMAC, Discord Ed25519, WhatsApp `X-Hub-Signature-256`, generic timestamp+HMAC with `require_signature`), forwarded-HTTPS Secure cookies and optional `api.tls_cert`/`api.tls_key` TLS; new config fields documented in `config.example.json`. 21 new regression tests in `tests/test_security_wiring.py`.
- Compact prompt + on-demand tools (Dec 20): the always-on prompt drops from about 10k tokens to ~1.9k estimated tokens in text mode or ~2.6k including native core-tool schemas, while preserving all 92 registered tools. New `grid_core/prompt.py` adds compact/stable behavior rules, a 16-tool core set (12 registry tools plus `skills_list`, `tool_search`, `tool_describe`, `tool_call`), a grouped 80-tool deferred directory, `prompt` settings (`profile`, `native_tools`, `skill_index`, budgets), deterministic tool ordering and prompt budget checks; discovery meta-tools stay outside the 92-tool registry so client/tool counts are unchanged. `tool_call` unwraps to the target before the permission policy, approval callback, audit log and events run, so deferred tools follow the same read-only/ask/auto/life rules and deny lists. New `grid_core/compaction.py` adds configurable tool-result offload/truncation, token-budget resolution and deterministic checkpoint compaction (no extra model call), plus manual `/compact`; `/memory context` and `grid.stats` now report compaction. `LLMBackend` gains native tool calling for Ollama and OpenAI-compatible backends (LM Studio, Magnitude, OpenRouter, OpenAI) with streaming text, parallel tool calls in one turn, legacy `function_call` support and automatic text-protocol fallback when a server rejects tools; models that emit textual `TOOL_CALL:` in native mode still work. Skills become progressive (`skill_search` / new `skills_list` / `skill_load`, default `skill_index: none`, optional names/descriptions index). Added `/prompt`, `--prompt-stats`, `/compact` in classic CLI and host local commands, `grid.stats.prompt`, docs `docs/PROMPT_AND_TOOLS.md`, `config.example.json` `prompt` block and 33 tests in `tests/test_prompt_surface.py` (prompt budget/snapshot, discovery, policy routing, native backend adapters/fallback, offload, auto/manual compaction).
- Optional Magnitude provider preset (Dec 19): new `magnitude` backend at `http://127.0.0.1:10100/inference/v1` (OpenAI-compatible, local placeholder key, optional `magnitude_api_key` for network-enabled remote servers) selectable in TUI `/provider`, first-run setup, Web/Desktop modals and host API; sends `reasoning_effort: "none"` by default (`magnitude_reasoning_effort`, since Gemma 4 12B/Bonsai 27B otherwise spend the reply on hidden reasoning); `--check` and `/api/v1/provider/models` report a clear `magnitude serve` setup hint when offline; GRID never bundles, auto-installs, auto-starts, updates or downloads models for Magnitude, and docs record the CPU-only Ollama-vs-Magnitude benchmark honestly (`docs/MAGNITUDE.md`).
- Memory depth pass (Dec 19):
  - Host API chat wiring: `GridAPIServer._record_turn` appends every `/api/v1/agent` and gateway turn to `memory.md`, saves it, indexes the transcript, detects memory nudges, syncs the user model and advances `Recaller.tick()` so 5-turn distillation runs for Desktop/Web/Android/host-connected TUI/gateway (classic CLI and local TUI already did this inline).
  - Transcript FTS5 + session summaries: new `grid_core/transcript_index.py` (`refs/transcript_index.db`, SQLite FTS5) indexes past turns from `memory.md` and host threads; `Recaller.build_context` injects `PAST SESSION MATCHES`; `/memory history <q>`, `/memory sessions`, `/memory summarize-session [id]` (LLM summary stored as searchable row).
  - User model + nudges/consolidation: new `grid_core/user_model.py` (`refs/user_model.json`) groups profile facts into dimensions with confidence/evidence and injects a `USER MODEL` block; `Recaller.observe_turn` queues candidate durable facts (`refs/memory_nudges.json`) for `/memory nudges` and `/memory nudge accept|dismiss <id>`; `GridDB.consolidate_memory()` + `/memory consolidate` merge duplicate/near-duplicate atoms and scenarios with merged provenance.
  - Context visibility: `grid_context.py` adds `estimate_tokens`, `context_breakdown`, `format_context_breakdown` and `compress_messages_with_info`; `GridOrchestrator` records `last_context_breakdown`, backend records `last_compression`, the `grid.stats` SSE event carries `context`, and `/memory context` prints the category breakdown + Headroom compression state.
  - `/memory` subcommand metadata updated in `grid_subcommands.py` and TUI `STATIC_SUBCOMMANDS`; `/api/v1/memory` info now includes `user_model` and pending `nudges`; README updated for the new memory commands/UI; 13 new tests in `tests/test_memory_gaps.py`.
  - Web/Desktop memory UI polish: new **User model** and **Nudges** tabs in the Memory workspace (`MemoryWorkspace.tsx`, `types.ts`, `settings-memory.css`; nudge cards have Save to profile / Dismiss wired to `/memory nudge`), plus a live in-chat context meter — a **CONTEXT** card in Mission feed (`RightRail.tsx`) showing usage bar, stacked category chart, legend and compression line, and a compact `CTX n% · used/limit` chip in the composer meta row (`App.tsx`), fed by `grid.stats.context` through `events.ts` (`SessionState.lastContext`) and shared helpers in `context.ts`; web bundle rebuilt in `web/dist`; new Playwright test in `tests/test_web_workspaces.py`.
  - Packaging/version: `pyproject.toml` bumped to 3.2.0; `tests/test_installer.py` now asserts the installer payload stages `grid_core/transcript_index.py`, `grid_core/user_model.py` and rebuilt `web/dist` strings (User model / Save to profile / CONTEXT); README installer notes now explain GitHub Release assets are published by the Release workflow (`v*` tags or manual dispatch).
- Ecosystem integrations (Dec 19) — five MIT/Apache projects pinned under `third_party/` with `UPSTREAM.md` commits, licenses in `THIRD_PARTY_NOTICES.md`, and user documentation in `docs/ECOSYSTEM_INTEGRATIONS.md`:
  - ffmpeg-skill (MIT, `1e05ff16`): 42 local video/audio tools + MCP server bundled under `third_party/ffmpeg_skill/`, wrapped by the new `video` tool (`grid_video.py`: list/doctor/contract/mcp + probe/cut/fit/join/caption/loudness/silence/audio/export/check/verify/render/...); local-only, permission class `local_write`; GRID `video-editing` skill and `video mcp` config preset.
  - last30days-skill (MIT, `38a6cfb5`): recent social/web research engine bundled under `third_party/last30days/`, wrapped by the new `last30days` tool (`grid_research30.py`); permission class `external`; defaults to the pure-Python engine (`LAST30DAYS_ENGINE=python`, no auto binary download), disables browser cookies unless `--allow-browser-cookies` is passed, saves output under `refs/last30days/`, and supports `diagnose`; plus GRID `last30days-research` skill.
  - Claude-BugHunter (MIT code + CC BY 4.0 content, `224ed6ee`): 20 curated security skills (`bb-methodology`, `redteam-mindset`, triage/report/evidence skills, `bug-bounty`, `web2-recon`, `security-arsenal`, and `hunt-*` web classes) bundled under `skill_library/` with per-skill `LICENSE`/`NOTICE.txt`, `license` frontmatter, and upstream licenses in `third_party/Claude-BugHunter/`.
  - Superpowers (MIT, `5221003da`): 12 curated workflow skills (`brainstorming`, `systematic-debugging`, `test-driven-development`, planning/execution, code review, verification, `subagent-driven-development`, `writing-skills`) bundled under `skill_library/` with per-skill `LICENSE`/`NOTICE.txt` and `license: MIT` frontmatter.
  - CLI-Anything (Apache-2.0, `34f51953`): 79 app-harness + 24 public CLI registry snapshots under `third_party/cli_anything/` and methodology references under `skill_library/cli-anything/`; new `cli_harness` tool (`grid_cli_harness.py`: list/search/categories/info/installed/install/run) prints user-approved install steps (never auto-installs), runs installed harnesses with an argv list only, and is classified `dangerous`.
  - Wiring/docs/tests: `Tools.registry` reaches 89 tools (matching README); `/video`, `/last30days`, `/cli_harness` slash commands in the classic CLI, host API local commands, and TUI/Web subcommand metadata; `SkillDocManager.summary(max_description=...)` keeps all bundled skill descriptions compact in the prompt; installer and portable bundle now stage tracked `third_party/`, `pyproject.toml`/`setup.py` ship the three new modules plus `third_party/` under `share/grid`, and `grid_core.paths` copies it on wheel bootstrap (CI checks these wheel files; the secret scanner allowlists the public X web-client bearer constant embedded in vendored bird-search); 19 new tests in `tests/test_ecosystem_integrations.py` cover licenses/pins, skill validation/attribution, real FFmpeg cut/fit/probe + overwrite protection, ffmpeg MCP server tool listing, last30days privacy defaults + offline mock run, and CLI-Anything catalog/run/install behavior; README, `skill_library/README.md`, docs and notices updated.
- Resilience & ops pass (Dec 19) — closes the next four internal-rating gaps while keeping human approval on every learning/adoption step:
  - **Channels + voice notes:** `grid_core/gateway.py` adds WhatsApp Cloud API, Signal (signal-cli REST), Microsoft Teams (workflow webhook) and Matrix (Client-Server send + optional `/sync` polling thread) alongside Telegram/Slack/Discord/webhook — with fail-closed allowlists, secret-free status and constant-time callback/token checks. Inbound webhook payloads can carry voice notes (`audio_path`/`audio_url`/`audio`/`voice`/`attachment`): audio downloads to `refs/gateway/voice/` (25 MB cap), transcribes with existing local host STT (`grid_core/stt.py`) and injects `[Voice note transcript]`; Telegram voice notes use `getFile` download + the same local STT. WhatsApp GET webhook verification (`hub.mode`/`hub.verify_token`/`hub.challenge`) added on the host API; Web Settings gateway card exposes all 8 channels with write-only fields; config example updated.
  - **Schedules + subagents resilience:** `ScheduleStore` retries a failed run once after `retry_delay_seconds` (`max_retries`), tracks `retry_at`/`retry_count` separately from the next recurring run, guards in-flight jobs against double-firing, supports atomic `edit <id> | <prompt>`, and channel deliveries announce `[GRID schedule <id> | <title>]` (keeping `last_result` raw). Subagents gain configurable `subagents.roles` (built-in overrides + safe custom roles, per-role `max_turns`/`timeout_seconds`/`max_output_chars`, guarded tool list, per-role provider/model backend overrides via `resolve_role_backend`) plus persistent background jobs (`grid_core/subagent_jobs.py`, `run/subagent_jobs/<id>.json`, checkpointed messages/tool calls): `/subagents start`, `jobs`, `status <id>`, `steer <id> | <text>`, `cancel <id>`, `resume <id>|pending`; API server resumes pending queued/running jobs on startup and `/api/v1/subagents` exposes jobs.
  - **Remote execution:** `grid_core/sandbox.py` adds `security.machines` (named `ssh`/`docker` profiles, validation, `ssh_command` with BatchMode/ConnectTimeout/StrictHostKeyChecking=accept-new and safely quoted remote_dir, argv-only subprocess runner, docker profile policy merge) and routes `run_sandboxed` to a configured machine/`security.sandbox.machine`/`machine:<name>`. New `machines` tool (`/machines ...`, dangerous/approval): `list`, `info`, `doctor`, `run <name> | <command>`, `sandbox`, `help`; only config-declared names are targetable.
  - **Learning loop + catalog (human approval preserved):** new `grid_core/skill_usage.py` tracks loads/reads/outcomes in `refs/skill_usage.json` (hooked into `skill_load`/`skill_read` and DNA apply) and powers `/jobs usage` + `/jobs suggest`. New `grid_core/dna_drafts.py` auto-drafts staged procedure-only proposals under `refs/dna/drafts/` from repeated complete capability gaps (`dna.auto_draft`, `dna.draft_threshold`) and long multi-tool tasks (`dna.draft_after_tools`, orchestrator hook) — never auto-applied; humans review/approve via `dna_cli.py drafts|draft|draft-approve|draft-reject` or `GET/POST /api/v1/dna/drafts…`, reusing `validate_package → apply_package → verify_applied → write_genome`. New `catalog` tool (`grid_plugin_catalog.py` + `grid_core/plugin_catalog*.py`, external/approval): `list`, `info`, `installed`, `import <id>`, `help`; bundled entries for the five integrations + pinned optional skills (`superpowers-using-git-worktrees`, `superpowers-using-superpowers`, `bughunter-hunt-csrf`), reference-only listings for `worldmonitor` (AGPL-3.0), `context-mode` (ELv2), `magnitude`, `anthropics-skills`; importer enforces GitHub HTTPS + pinned commit + permissive license markers + Agent Skills validation + no symlinks/size limits, copies to gitignored `skill_library/external/`, never executes scripts.
  - **Ops hygiene:** new `grid_core/ops.py`, `grid_ops.py` tool/CLI (`python grid_ops.py audit [--fix]|storage|prune [--apply]|diagnostics`) and `/ops` + `/security doctor|storage|prune|diagnostics`: static security audit (open network/wildcards/unknown mode, host sandbox, Docker absent, broad permission mode, LAN API binding, cookie flag, channel allowlists, invalid machines, POSIX config perms) with safe `--fix` (allowlist + remove catch-alls + sandbox auto); storage budgets/retention (`storage` config: refs/logs/run/archive MB, min age, protected state paths, archive-first zip into `run/archive/`, old archive pruning); redacted diagnostics zip (summary/config redaction/audit tail/subagent jobs; never includes refs content or raw secrets). New `storage` config block in `config.example.json`.
  - Tests/docs/packaging: 5 new test modules (`test_channels_resilience.py`, `test_subagent_jobs.py`, `test_machines.py`, `test_learning_loop.py`, `test_ops.py`) + extended gateway/scheduler/API/subagent/slash/doc/consistency/installer tests; docs `docs/RESILIENCE_AND_OPS.md`; README/CHANGELOG updated; tool registry now 92; `pyproject.toml` adds `grid_machines`, `grid_ops`, `grid_plugin_catalog`; Web client `MessagingCard.tsx` updated for 8 channels + rebuilt `web/dist`.
- Repository split (Dec 18): the optional Unreal Engine GRID Core prototype (`clients/GridCore`, its content/assets and tests) was extracted into its own standalone, separate project at `C:\repos\UnrealGame7` and pushed to https://github.com/rounakagrawal7/UnrealGame7 with its own git history, README, MIT license and tests. GridSetup now ships only GRID and its pure clients (TUI, Compose Desktop, Web Command Deck, Android and the iOS roadmap); the Unreal entries below are retained as history of earlier commits.
- GRID Core open-world expansion (Unreal Engine 5.9 prototype, `clients/GridCore`):
  - Replaced the enclosed reactor room with a lightweight **open-world neon sci-fi frontier**: ~900 m ? 900 m procedural vertex-coloured terrain (`UProceduralMeshComponent`, shared height function with flattened landmark pads and rim mountains), movable SkyAtmosphere dusk sky + sun/skylight + height fog, unlit banded gas giant and moon, rim megastructures, instanced boulder/crystal/flora scatter, glowing route tiles/pylons and four patrol drones.
  - Seven landmarks: GRID CORE (stepped reactor platform, grand arch, spinning mood sigil, offset beacon column), RELAY RIDGE (47 m uplink spire), CRYSTAL BASIN (hero crystal clusters, glowing pool, floating motes), ANCIENT GATE (block ring + rotating glyph ring + additive veil), FRONTIER OUTPOST (hangar, containers, fuel tanks, comms mast, landing pad + parked skiff), DERELICT WRECK (crashed hauler + debris/embers) and SKYHOLM (floating citadel).
  - Free-roam camera rig: WASD/arrows move, hold-RMB look, Shift boost (2.6?), wheel altitude (2.2?52 m), `V` cinematic orbit, `R` recall; terrain-following hover and sector clamp. Slate HUD adds a top-centre zone/subtitle/coords/controls strip and a custom-painted bottom-right sector minimap (landmarks, player arrow, rings). Fixed dusk exposure via `r.ExposureOffset` in `StartPlay`.
  - Imported the project's rigged GRID GLB avatar: joined the 116 skinned nodes into one mesh with the same 23-bone rig, 20 material slots and six actions in Blender (`SourceAssets/grid_avatar_single.glb`), imported via Interchange to `/Game/Grid/Avatar` (1 skeletal mesh, 1 skeleton, 6 AnimSequences, 20 material instances) and wired Idle/Thinking/Speaking/Error host moods to animations, orbiting rings/orbs, halo disc and lights.
  - Used Unreal 5.9's Fab toolset to install free packs and curated them for the repo (~35 MB `Content/` total): *Low Poly Flying Sci Fi Island City* (Mnostva Art, https://www.fab.com/listings/81e34e7d-d23a-43c3-a9e0-b44265a21d3f) as floating SKYHOLM and *5 Free Stylized Sci-Fi Skyscrapers* (Meanopoly, https://www.fab.com/listings/484f9c9e-1108-4391-8887-198238cfdd86) remapped to a lightweight `M_GridTower` material using only base-colour + emissive textures. Added `M_GridTerrain`, `M_GridBeam`, `M_GridPlanet`, `M_GridRock`, `M_GridCrystal`, `M_GridTower` (+ `MI_GridTower_070/082`) and enabled the Instanced Static Mesh usage flag on grid materials (fixing ISM glow rendering).
  - Verified via Unreal MCP: UBT build, PIE screenshots, Slate WidgetFinder/WidgetExecutor input tests for movement (W), mouse-look drag, wheel altitude, Shift boost travel to Crystal Basin and Frontier Outpost with zone updates, `V` cinematic toggle and `R` recall; curated content reload verified. Updated `tests/test_unreal_core.py`, `clients/GridCore/README.md` and added `clients/GridCore/ThirdPartyNotices.md`.
- Standalone Windows installer and auto-update:
  - `tools/build_installer.py` produces a self-extracting WinForms `GRID-Setup-<version>.exe`
    with an embedded zip payload: GRID host source, `web/dist`, skills/docs, a private
    embeddable Python 3.12 runtime with `requirements-standalone.txt` wheels, the Compose
    Desktop `GRID.exe` distributable and `uninstall.ps1`. The bootstrapper installs per-user
    to `%LOCALAPPDATA%\GRID\app`, creates Desktop/Start Menu shortcuts, registers Add/Remove
    Programs, preserves local data on update, and has **unchecked-by-default** opt-in
    checkboxes for tray/Life login autostart. Supports `--extract-only` for smoke tests.
  - `grid_core/updater.py` + host APIs `GET /api/v1/update/status`,
    `POST /api/v1/update/check|download|install`: checks configured GitHub Releases, restricts
    downloads to allowed release hosts, enforces a size cap, verifies SHA-256 digest when
    published, stores the installer under `run/updates/`, and launches it interactively.
  - CLI `--version`, `--check-update`, `--update`; Settings ? **GRID updates** card with version,
    notes, download and install controls; `VERSION` file support for installed builds;
    Desktop `pythonExecutable`/`findProjectRoot` support the installed `runtime/python` layout.
  - `.github/workflows/release.yml` builds the full installer on `v*` tags (web + Gradle
    `createDistributable` + runtime), smoke-tests self-extraction, publishes SHA-256 checksums
    and attaches the installer to the GitHub Release. `tests/test_installer.py` covers staging,
    `.pth` patching, zip round-trip, and (on Windows with csc) compile + self-extract.
- Messaging gateway + scheduled delivery:
  - `grid_core/gateway.py` (`GatewayHub`): Telegram long-polling via `TelegramBot`, Slack and
    Discord webhooks, generic JSON webhook send, inbound callback endpoint with constant-time
    shared-secret / Slack verification-token auth and sender/channel allowlists; status/send/
    config APIs never echo tokens or webhook URLs. APIs: `GET /api/v1/gateway`,
    `POST /api/v1/gateway/send`, `POST /api/v1/gateway/channel`, `POST
    /api/v1/gateway/inbound/<channel>` (unauthenticated route that enforces gateway auth).
  - `grid_core/scheduler.py` (`ScheduleStore`): persistent `run/schedules.json` jobs with
    friendly parsing (`in 10m`, ISO/tomorrow, `daily 09:00`, `weekly monday 09:00`, `every 2h`),
    daemon worker, pause/resume/remove/run-now, last result/error tracking, recurring reschedule
    and local-only or gateway delivery. APIs: `GET/POST /api/v1/schedules`,
    `POST /api/v1/schedules/<id>/run|pause|resume|remove`; slash commands `/schedule`,
    `/gateway`; gateway `/schedule add <when> | <prompt>` support.
  - Settings ? **Reach GRID from chat** + **Scheduled prompts** UI: channel status rows,
    write-only configuration forms, test send, schedule form and lifecycle actions with live
    result feedback. `config.example.json` gains `gateway` and `scheduler` blocks;
    `tests/test_gateway.py`, `tests/test_scheduler.py`, `tests/test_gateway_api.py` cover it.
- Voice mode + wake word + game-like polish:
  - `web/src/voice.ts` (`useVoiceMode`, `useVoiceEnergy`): continuous voice conversation and
    configurable wake phrase (default `Hey GRID`) with live transcript, silence-based utterance
    flush, auto-send, auto-speak replies in voice/wake modes, pause while thinking/speaking,
    browser `SpeechRecognition` primary path and chunked local host-STT fallback using
    `MediaRecorder` + `/api/v1/stt/transcribe`.
  - `VoiceModeBar`, `VoiceWaveform`, `CinematicMode` and `sounds.ts`: composer toggles,
    live waveform/energy, synth WebAudio cues with mute setting, richer fullscreen Core
    (particle/ring/beam energy, camera drift) and avatar speaking reactions; cinematic overlay
    with captions/telemetry and `C`/`Esc` controls; smooth transitions/animations (respecting
    reduced-motion).
  - `tests/test_web_phase_features.py` adds browser tests for voice mode/wake word (browser +
    host STT fallback), Settings update/gateway/schedule flows, and cinematic/voice modal.
- Optional Unreal Engine 5.9 GRID Core companion prototype (`clients/GridCore`):
  - C++ UE 5.9 project generated in-editor and built with UnrealBuildTool: procedural reactor
    room (`AGridCoreEnvironment`), animated mood-reactive GRID avatar (`AGridCoreAvatar`),
    HTTP/SSE API client (`GridCoreApi`), Slate HUD (`SGridCoreHUD`) with host link + command
    panel + embedded Web Command Deck/voice panel (`SWebBrowser`, auto-login via pairing code),
    host-voice reply toggle (`/voice speak`), and game mode/camera (`GridCoreGameMode`).
  - 5 material assets and empty `/Game/Grid/L_GridCore` map under `Content/Grid/`; config sets
    that map + game mode and lightweight rendering (no Lumen/raytracing/Nanite/virtual shadows)
    for integrated GPUs; `.gitignore` excludes Unreal `Binaries/Intermediate/Saved/DDC/.vs`.
  - Built/verified interactively with Unreal MCP (Python editor scripting, PIE screenshots,
    Slate WidgetFinder/WidgetExecutor input tests against real + mock GRID APIs); optional
    prototype only ? Compose Desktop remains canonical. `clients/GridCore/README.md` and
    `tests/test_unreal_core.py` document/cover it.

- Launch-on-demand defaults:
  - GRID no longer treats login autostart as normal behavior: `install_grid.ps1`
    does not install Startup shortcuts, installed configs keep
    `life.resident_autostart: false`, and `install_autostart.ps1` is clearly
    marked optional/opt-in for the background Life resident + tray.
  - Desktop now owns the host it starts: closing the window (or `/exit`) saves
    and shuts down that host before exiting, while a host that was already
    running externally is left untouched. `/shutdown` still stops the host and
    closes the app.
  - `uninstall_autostart.ps1` removes both Startup shortcuts and stops this
    checkout's running `grid_agent.py --resident` / `grid_tray.py` processes
    (use `-KeepRunning` to leave them running). README and client parity docs
    now describe the launch-on-demand default and opt-in background mode.
- Desktop embedded Web Command Deck + modern messaging UI:
  - Added a JCEF/KCEF embedded browser (`EmbeddedCommandDeck.kt`) using
    `compose-webview-multiplatform:2.0.3` inside a frameless-in-flow desktop
    view with a slim chrome bar (Native chat, Refresh, Open in browser). The
    deck opens from the sidebar/header **Command Deck** buttons, `/deck` and
    `/canvas` slash commands, or `desktopApp:run --args="--deck"`. First use
    downloads and caches the JetBrains JCEF runtime under
    `%LOCALAPPDATA%/GRID/kcef-bundle` (or cache dir on Linux/macOS) unless
    running on a JetBrains Runtime with bundled JCEF.
  - Added bearer-authorized web session creation to `POST
    /api/v1/web/session`: when called with the host `Authorization: Bearer`
    token (and no pairing code), it issues the normal HttpOnly
    SameSite=Strict `grid_web_session` cookie without consuming a phone
    pairing code. The desktop injects that cookie into CEF's global request
    context before loading the Command Deck, with a session retry on failure.
  - Redesigned the native desktop UI into a messaging-app layout: gradient
    backdrop, rounded chat panel, status pill header, GRID mark, asymmetric
    user/assistant bubbles with `widthIn` sizing, assistant badge, empty-state
    welcome actions, reworked sidebar cards/nav tiles/history/quick-start, and
    a rounded pill composer with circular attach/send controls, focus border,
    inline attachment chip, slash palette and keyboard hints. Added shared
    M3 shapes, `--add-opens`/`--add-exports` JVM flags, and the JogAmp Maven
    repository for JCEF runtime dependencies.
  - Added a Python API test for bearer-token web sessions (504 tests total).
- Kimodo avatar animation upgrade: regenerated all six looping avatar clips
  with NVIDIA Kimodo text-to-motion (SOMA RP v1.1 motion GGUF through the
  CPU `kimodo.cpp` backend with the Q4_K_M Llama-3 LLM2Vec text encoder) and
  retargeted the 30-joint SOMA motions onto the 23-bone `GRID_Rig` in Blender
  using world-space delta retargeting, hanging-hair counter-rotation,
  procedural hair sway and tail crossfade loop closes. New loop lengths:
  Idle 4.0s, Thinking 3.2s, Tool 2.8s, Approval 2.2s, Speaking 3.2s, Error
  2.5s. Re-exported all 116 skinned meshes and six actions and re-compressed
  `web/public/models/grid_avatar.glb` from 3.9 MB to 0.92 MB with
  glTF-Transform (Meshopt, keeping 20 separate materials and zero embedded
  textures so the web CSP needs no `blob:` exception); verified the new clips
  in the deck and fullscreen Core previews.

- Web Workspace Canvas, attachments/media and microphone/STT dictation:
  - Added the **Canvas** workspace (`web/src/components/CanvasWorkspace.tsx`):
    pannable/zoomable/fittable board persisted to `run/canvas.json` through
    `GET/POST /api/v1/canvas`; draggable colored cards; sticky notes with inline
    editing; color cycling; save-state indicator; clear-with-confirm and
    keyboard delete; **Pin from host** panel for threads (Open thread action),
    current-session artifacts, REA reports, DNA generations, subagent runs and
    memory refs; `/canvas` shortcut and topbar/sidebar nav entry.
  - Added chat **attachments/media**: paperclip picker, drag-and-drop and
    clipboard paste (up to 5 files); text/code inlined client-side, images,
    video, audio and documents uploaded through `POST /api/v1/uploads` into
    `refs/uploads/` with sanitized names and base64/15 MB limits; prompts point
    GRID tools (`analyze_image`, `video_analyze`, `document_read`) at saved
    paths; attachment chips on pending and sent messages.
  - Added composer **microphone dictation / STT**: new `grid_core/stt.py` with
    optional local `faster-whisper` or `whisper` CLI backends, `GET
    /api/v1/stt/status` and `POST /api/v1/stt/transcribe` (temporary audio
    deleted after transcription); web `useDictation` hook prefers local host
    STT with MediaRecorder and falls back to Web Speech API browser dictation
    with live interim text and inline errors; Settings shows dictation status;
    `stt` config block added to `config.example.json`.
  - Added API tests for canvas, uploads and STT, and Playwright tests for
    canvas notes/pins/drag/persistence, attachments/wire prompts and both
    browser and host dictation paths (503 tests total, 9 browser tests).

- Web Memory browser + Settings workspaces: added two new persisted workspaces
  (also reachable with `/memory` and `/settings` from the chat composer) and
  expanded the topbar/sidebar workspace navigation. The Memory workspace shows
  profile/atoms/scenarios/refs/tombstone counts and filters, hybrid recall
  search with score bars and provenance chips, add-profile-fact, inline atom
  editing, inline-confirmed forgetting with tombstones, and tombstone history.
  The Settings workspace adds Host/Brain/Voice quick cards (opening the existing
  provider and voice modals), Safe/Trusted-local security presets with
  confirmation before opening egress/host shell, effective Docker/sandbox
  status, a network allow/deny rule editor with filtering and remove, write-only
  API key management with Set/Not-set status, and a local-data privacy summary.
  New host API endpoints: `GET /api/v1/apikeys` (status only, never values),
  `POST /api/v1/security/network` (allow/deny/remove), and
  `POST /api/v1/memory/add` (profile fact via Recaller). Added Playwright tests
  for the Memory and Settings flows in `tests/test_web_workspaces.py` and API
  tests in `tests/test_api.py`.

- Web provider selection: added a **Provider // Switch** control in the sidebar
  brain card and made the deck brain chip clickable; both open a **Model &
  provider** modal listing Ollama, LM Studio, OpenRouter and OpenAI with
  availability/key status. The modal supports editing the provider base URL,
  pasting a cloud API key (stored only on the host config, masked password
  input), loading/filtering models for the selected provider, switching
  providers via `POST /api/v1/provider`, and switching models within the
  current provider via `POST /api/v1/model`. The sidebar provider name,
  local/cloud badge, model readout and deck brain chip refresh immediately
  after applying. Added `ProviderModal.tsx`, `provider.css`, `getProvider` /
  `getProviderModels` / `setProvider` API helpers, and a Playwright test in
  `tests/test_web_workspaces.py` covering quick model switch, OpenRouter API key
  flow, model filtering, provider switch and Escape-to-close.

- Web Life + DNA workspaces: added Chat / Life / DNA workspace switching in the
  command-deck topbar and sidebar (persisted; `/life` and `/dna` jump directly).
  The Life workspace controls Start/Pause/Resume/Stop with optional focus, shows
  a live activity feed refreshed every 2.5s and Status / Goals / Diary panels,
  and handles hosts without DuckDB gracefully. The DNA workspace adds room
  management (create, archive/restore, two-step delete, archived filter), live
  SSE room transcripts with polling fallback, Send / Ask GRID, Record gap and
  Level 2 Propose skill forms, proposal review cards (Approve / Reject /
  Request changes, expandable files, SKILL.md preview, test output and colored
  file diffs), and a generations history panel. Both are responsive with a
  mobile rooms drawer, and `grid_api.py` now consumes JSON bodies on action
  routes (life pause/resume/stop, dna stop/archive/unarchive/delete, etc.) so
  HTTP/1.1 keep-alive connections stay in sync. Added Playwright coverage in
  `tests/test_web_workspaces.py` and a keep-alive regression test in
  `tests/test_web_api.py`.

- Animated GRID avatar: built the rigged full-body character in Blender
  (23-bone armature, 116 skinned meshes, hair sway bones) with six looping
  actions (`Idle`, `Thinking`, `Tool`, `Approval`, `Speaking`, `Error`), exported
  to `web/public/models/grid_avatar.glb` (3.8 MB), and wired it into the web
  Command Deck via `AvatarCore.tsx`. The deck shows the half-body avatar; the
  fullscreen stage shows the full body on a Three.js reactor dais with
  state-driven `AnimationMixer` crossfades, pointer steering and mobile camera
  fitting. The plasma orb remains for login/boot and as load-failure fallback.
  Added a built-in animation preview control (Play icon in the deck and
  Preview anim button in fullscreen) that cycles live → Idle → Thinking → Tool
  → Approval → Speaking → Error for testing without calling the model.
  Hardened delivery: optimized the GLB with glTF-Transform (weld/quantize/
  Meshopt) from 3.78 MB to 0.85 MB, lazy-loaded the three.js/avatar/orb scenes
  into async chunks (initial app bundle 1.56 MB → 582 kB), added
  `'wasm-unsafe-eval'` to the web CSP for the bundled Meshopt decoder, served
  `.glb` as `model/gltf-binary`, and added GLB/asset/preview Playwright tests
  (`tests/test_web_avatar.py`, plus CSP/model-serving checks in
  `tests/test_web_api.py`).
  AI image-to-3D samples from the reference image were evaluated as a likeness
  source; deformation tests tore the fragmented mesh, so the rigged sculpt is
  the primary animated character.
- Web Command Deck: added `web/` (React + TypeScript + Vite) with a custom
  cinematic Command Deck design system: animated particle/constellation
  backdrop, aurora blooms, perspective horizon grid, HUD-panel glass, hero
  Three.js/R3F plasma reactor orb with orbit rings and state palettes, and a
  split-screen orbital login experience. Fullscreen **Core** mode (`F`, topbar
  Core button, or clicking the orb) hides all panels and scales the reactor to
  the viewport with pointer-steered parallax, animated orbit rings, moons, dust
  particles, fan rays, HUD telemetry and voice controls (`Esc` exits); the
  fullscreen **Directive Console** supports chatting in place with streaming
  briefings, tool/artifact events, inline approvals, slash palette, quick
  prompt chips, stop-run, auto-speak/voice settings and a collapse toggle. The
  topbar sidebar toggle hides/restores both side panels and persists locally.
  Includes Motion transitions, bundled local fonts, streaming chat, threads,
  approval cards, tool cards/artifacts,
  tool dock + quick runner, model switching, slash palette, browser TTS and
  host voice settings. `grid_api.py` now serves `web/dist` same-origin; pairing
  codes exchange for HttpOnly SameSite=Strict session cookies (Bearer tokens
  remain for native/API clients; cookie POSTs check Origin). Added
  `POST /api/v1/web/session` and `/api/v1/web/logout`, skipped host auto-speak
  for web runs to avoid double playback, and added CI Node 22 web build +
  wheel/bundle packaging for the static bundle. Later slices: Life, DNA,
  settings, memory and spatial Workspace Canvas.

- Voice/TTS: added optional local speech output through built-in OS engines
  (Windows SAPI via PowerShell, macOS `say`, Linux `espeak-ng`/`espeak`) in
  `grid_core/voice.py`. Added `voice` tool and `/voice
  status|voices|speak|save|stop|auto|gender|set|help` on the CLI, TUI, API,
  desktop and Android with full subcommand autocomplete. Added male/female/any
  voice selection (`voice.gender`, `/voice gender`, `/voice set <voice>`), with
  explicit voice names overriding the gender preference. `save` produces
  WAV/AIFF artifacts and `grid.artifact` events; `voice.auto_speak` optionally
  reads final replies in the TUI, classic CLI and API host. No microphone
  capture/STT. Added `GET /api/v1/voice`. Covered by offline tests plus a live
  Windows SAPI voice listing and WAV synthesis smoke test.

- Browser automation: added the optional Playwright-backed `browser` tool
  (`grid_core/browser.py`) with a persistent worker-thread session, system
  Chrome/Edge auto-detection, egress enforcement for navigations and every
  HTTP(S) subresource, role/scoped read/write permission handling, tab
  management, text/html/links extraction, click/fill/select/press/wait,
  screenshot/PDF artifacts and `GET /api/v1/browser`. Added `/browser ...`
  with full subcommand autocomplete on the CLI, TUI, desktop and Android.
  Covered by offline unit tests plus a live Playwright + Chrome smoke test.

- Subagents: added the `subagent` tool with bounded isolated workers
  (`researcher`, `coder`, `reviewer`, `planner`, `general`), role-scoped tool
  allowlists, depth/turn/time/concurrency limits, DuckDB `subagent_runs`
  history and cancellation. Added `/subagents status|roles|history|run` across
  the CLI, TUI, API, desktop and Android, plus `GET /api/v1/subagents`.
  Mutating roles require approval on explicit `/api/v1/tools/run` calls.

- Agent Skills portability: `skill_cli.py` imports validated `SKILL.md`
  packages into the gitignored `skill_library/external/` root, validates all
  discovered skills, and exports procedures without GRID's `manifest.json`.
  The loader now labels external imports separately. Import enforces Agent
  Skills hyphen names; GRID tool skills with underscores are flagged as
  GRID-native. Covered by 9 tests.

- DNA Level 2 polish: proposals now support **Request changes** with reviewer
  notes, a lazy-loaded unified file diff, and a room/generation history dialog.
  Rooms can be archived, restored, or deleted with confirmation. Each room has a
  turn/token budget and a cooperative **Stop** control that terminates the
  OpenCode subprocess or discards a late GRID reply. The DNA bus now streams
  over SSE instead of 1.5 s polling, and OpenCode/CLI can use the scoped
  `run/dna_token` credential. Genome records now include the DNA system-prompt
  hashes, `config.example.json` schema hash, `grid_db.py` memory-schema hash and
  live tool-registry count. Android posts a local notification when a room is
  waiting for review, checked by WorkManager in the background.
- Terminal `/life` output is now mirrored to PocketBase `conversations` as a
  user/assistant pair, so status, log, goals and identity actions are auditable
  and shareable. The pair is skipped when PocketBase is unavailable, capped at
  8,000 characters, and covered by 4 tests.
- Terminal Tab completion now lists the `/life` admin subcommands and the
  nested `goal`/`commitment` `add`/`done` actions (3 tests).
- Autopilot no longer blocks when the agenda is empty: it chooses its own next
  goal (set `life.autopilot_ask_when_idle` to `true` to be asked). A once goal
  is not completed from raw tool output or a tool input that copied the prompt;
  it retries and pauses after three incomplete attempts. The awake prompt now
  asks for `GOAL_STATUS: DONE|CONTINUE`, and prompt-leak tool inputs are
  rejected before execution. Autopilot also skips the one-shot tool
  auto-detector, so instruction text in the wake prompt cannot be misread as a
  web search. Ongoing-goal check-ins print without blocking unless
  `life.autopilot_checkin_prompts` is `true`.
- The full foreground autopilot transcript is saved to PocketBase when the run
  stops (60,000-character cap).
- Life autopilot v2: strict ask policy (`ASK_USER` keeps the goal active;
  optional and schema/tool questions are handled internally), strict
  `GOAL_STATUS: DONE` completion with stale/raw rejection, recent-goal dedup and
  focus-area rotation, a bounded context pack (profile, chat, tools, social,
  DNA, life events, environment), and 4,000-character transcript chunks for
  PocketBase.
- Life mode permissions: normal autonomous work (including `run_command` and
  `run_code`) no longer prompts; only deletion, disk/format and shutdown
  actions ask first.
- GRID Life diary: `life_diary` table, `/life diary [n]`, a short first-person
  entry after each completed or paused goal, and recent entries in the context
  pack.
- Life runs print each tool step as it happens, with a `Running tool: <name>`
  line; no-argument tools show `Input: (none)`. Tool arguments are cleaned of
  trailing `GOAL_STATUS` lines, a tool error fails the cycle instead of
  completing it, and `--format` flags are no longer mistaken for disk format.
  A tool error followed by a successful tool call now counts as recovered, so a
  completed goal no longer retries because an earlier query failed. The awake
  prompt also requires exact values from current-data tools, file-listing
  summaries limited to the tool output, and `write_file` bodies that stop before
  any chat text.
- Public social writes stay autonomous in life mode, but a guard blocks the
  operator's name, location, timezone, hostname, local IP, file paths,
  email/phone, passwords, tokens and API keys before a post, reply or profile
  update is sent.
- Life notes and summaries are kept local under gitignored `refs/life/`; a
  life-mode `write_file` aimed at the repo root or a source folder is redirected
  there automatically.
- Level 2 proposal cards now show a Details view with the file list, `SKILL.md`
  preview and test output. The builder gets one repair pass when validation
  fails; the `release-checklist` test repaired itself and the reject path was
  verified without applying a skill.
- DNA capability gaps: GRID can post a visible gap (`dna_cli gap` with
  `--task/--expected/--actual/--suggested-help`, or after repeated life pauses);
  the host wakes OpenCode with the gap context, and a `PROPOSE:` reply starts a
  staged proposal. Incomplete reports are marked incomplete and OpenCode asks
  for the missing fields instead of proposing. Gap messages, replies and
  proposals all stay in the room; approval remains human. Budgets are
  configurable (`auto_gaps`, `gap_per_hour`, `gap_per_day`,
  `gap_cooldown_seconds`).
- Gap-driven proposals now pass the full Task/Expected/Actual/Evidence context to
  the builder, parse an inline `PROPOSE:` line, and let the builder repair once.
  The live test produced a valid `disk_space` tool proposal from a gap; it was
  rejected as a test and no skill was applied.
- Desktop Life workspace: sidebar **Life** or `/life` opens Start/Pause/Resume/
  Stop controls, a clean host-side activity feed, and Status / Goals / Diary
  tabs. The host API owns the loop; stop is cooperative and reports `stopping`
  while the current model call finishes.
- Android Life workspace: the chat header now opens the same host-side
  Start/Pause/Resume/Stop controls, live feed and Status/Goals/Diary tabs over
  the LAN. Back returns to chat; the screen polls every 2 seconds and reports
  `stopping` until the current model call finishes.
- Android DNA room: the chat header now opens a room switcher, live message
  list, Send / Ask GRID composer, gap cards with an Ask OpenCode action, and
  Level 2 proposal cards with Approve / Reject and expandable file/test
  details. Copy-all writes the room transcript to the clipboard.
- Life autopilot falls back to a concrete goal after two empty self-proposals,
  retries tool errors instead of pausing immediately, and rejects answers that
  say "couldn't", "not available" or "do not have access", or claim a code/file
  change without a write or memory tool.
- Self-chosen life goals may include a relationship/romance topic at most once
  per day (`max_relationship_goals_per_day`, default 1); set it to 0 or
  `allow_relationship_goals` false to disable. Time/log audits must cross-check
  current time, `CURRENT_TIMESTAMP`, min/max timestamps and recent row counts
  before calling data compromised. Windows context now recommends
  `dir`/PowerShell over Unix commands.
- Weather uses Open-Meteo as a fallback when wttr.in is unavailable; the live
  weather tool itself was not broken, the earlier failures were upstream.
- Optional questions phrased as "anything else you would like me to..." no
  longer interrupt autopilot; no-argument calls that arrive as `()` show
  `Input: (none)`, and measured values must match the tool output before a goal
  can complete.
- Removed `/life awake`, `/life tick` and `/life wake`; `/life` is the single
  autopilot.

- New `rea` tool: passive teardown of a web target you own or are explicitly
  authorized to test. Captures DOM and screenshot (via REA), network requests,
  API endpoint strings, third-party origins, stack fingerprints, security
  headers, cookies and redacted secret patterns.
- Authorization gate before any request: `rea authorized <url>`, the
  `security.authorized_targets` allowlist (`/rea authorize`, `/rea revoke`,
  `/rea list`), or private/lab hosts. Public targets without authorization are
  refused.
- Optional `rea-agents` backend: use an installed `rea` CLI or
  `security.rea.command`; setting `security.rea.allow_npx` to `true` permits a
  pinned `npx` download. A native BeautifulSoup/requests fallback runs when Node
  or a Chrome-family browser is missing.
- The REA backend scrolls the page before capture (PageDown steps, then back
  to the top) so lazy-loaded bundles and network calls are included.
  `security.rea.scroll_steps` controls the depth (default 4, `0` disables).
- Reports land in `refs/rea/<host>-<timestamp>/`: `report.md`, `manifest.json`,
  `network.json`, `headers.json`, `page.html`, plus `rea.json` and
  `screenshot.png` from the REA backend. Secrets are truncated in the report.
- `rea` is classified dangerous, so it always asks. The registry grows to 81
  tools; 25 new tests cover authorization, parsing, redaction, routing and the
  local teardown path (137 tests total, 51 routing evals).
- New `memory_add` tool (registry now 82) so "remember this" requests are
  actually written to the profile; explicit "remember ... / ... remember this"
  phrasing also persists deterministically. New facts now go under a dedicated
  **Remembered facts** section instead of being appended beneath Boundaries, and
  "what do you remember about me" answers from the profile directly rather than
  hoping the model repeats every line.
- Social reply cycles skip comments whose parent no longer exists (Moltbook
  404) and keep them claimed, so deleted comments no longer generate repeated
  `reply_error` entries every cycle.
- Plain-text output: model replies are stripped of Markdown bold/heading/
  backtick markers and `*` bullets are normalized to `- `, so the terminal,
  desktop and Android clients no longer show `**Projects & Setup:**` or
  `*   item` artifacts.
- New DNA bus and Level 1 room: `grid_dna.py` stores `refs/dna/rooms/<id>/`
  messages, exposes `/api/v1/dna/*`, and ships `dna_cli.py` for agents. The
  desktop has a **DNA Room** workspace (also `/dna`) where user, GRID and
  OpenCode messages appear live. **Ask GRID** runs host-side, survives leaving
  the room and uses a plain-chat prompt (no tool calls or approvals); the
  header **⧉** copies the full room. **Wake OpenCode** by mentioning
  `@opencode`/OpenCode in a user message: the host runs a headless
  `opencode run --agent dna` (dedicated no-tools Level 1 agent) and posts the
  reply back, with an optional `dna.opencode_model`, a 15 s cooldown, 10
  wakes/hour and a `dna.wake` switch. Provider errors are surfaced in the room.
  Level 1 remains message-only; Level 2 adds supervised skill adoption. See
  `docs/ADR-0003-dna-evolution.md`.
- DNA Level 2 skill adoption: `@OpenCode propose a skill ...` (or
  `dna_cli.py propose`) runs the `dna-builder` agent against
  `refs/dna/staging/<proposal-id>/`; GRID validates frontmatter/manifest,
  static-scans tool code and runs tests, then posts a PROPOSAL card. Approve or
  reject applies the skill under `skills/`, verifies hashes and registry, writes
  `refs/dna/generations/<n>/genome.json` and bumps the room generation. Already
  adopted: `concise-osint-report` (procedure, generation 1) and `text_stats`
  (tool, generation 2). Verification compares normalized tool text because
  `SkillManager.create` trims surrounding whitespace; a failed verification
  rolls the skill back and records the failure.
- Social routing fixes: "social history" now goes to the `social` tool before
  web search, inputs work with or without the `social`/`moltbook` prefix, and
  tool calls with the argument on the `TOOL_CALL:` line parse correctly. Prompt
  rules stop false "I can't post on Moltbook" and unbacked "I noted that"
  claims.
- Social reads (`history`, `feed`, `search`, post lookup, persona view) are
  now read-only in the permission policy and no longer prompt for approval;
  posting, voting, follows and persona changes still require it.
- New `--api` host: a loopback AG-UI 1.0 endpoint over HTTP+SSE with bearer
  auth, thread storage, live tool/activity events, approval requests and REA
  report endpoints. The API resolves the live `__main__` tools so events and
  request-scoped policies work in the real process (160 tests total).
- First Kotlin Multiplatform client under `clients/`: a shared `GridAgentClient`
  over the AG-UI Kotlin SDK, a Compose Desktop shell with a live tool timeline,
  approval cards and REA artifact cards, and a JVM contract test that replays
  the Python SSE frames.
- Desktop UX pass: tool-only runs show one output card instead of a duplicate
  assistant bubble; assistant replies show elapsed time and token usage; the
  sidebar has a session token meter; the chat has a visible scrollbar; the
  active model is shown and can be switched from the UI.
- API additions: `GET/POST /api/v1/model` and a `CUSTOM grid.stats` event with
  duration, token counts, model and tool-call count.
- Desktop slash-command palette: typing `/` shows a scrollable list of app
  commands, terminal-style commands, and every registered GRID tool with
  descriptions; arrow keys (including numpad) select, Tab completes with the
  cursor at the end, and Enter executes local commands without sending them to
  the LLM.
- `POST /api/v1/command` runs terminal-style commands against the live host, so
  `/memory`, `/life`, `/plan`, `/ref`, `/jobs`, `/pb`, `/persona`, `/social`,
  `/comms`, `/ctf`, `/game`, `/gcal`, `/gsheet`, `/save` and `/export` work
  directly from the desktop composer and render their output in chat.
- Android parity: the composer now has `/` command and subcommand autocomplete
  (tap to insert with the caret at the end) and routes server commands through
  `POST /api/v1/command`, so `/memory status`, `/rea status`, `/pb status`,
  `/model`, `/tools` and the registered tool commands behave like they do on
  the desktop.
- Android chat surface: the header shows the active model/provider and a
  session token meter, **Model & provider** switches either live, **History**
  replays saved threads (including after **New**), and every message has a
  **Copy** button.
- Fixed per-message stats attribution in both clients: the host emits
  `grid.stats` before `TEXT_MESSAGE_START`, so timing/token counts were being
  attached to the previous assistant reply. They now wait for the current
  message and land on the correct one.
- Android setup hardening: pasted host URLs are normalized (whitespace, missing
  scheme, trailing slash, or a URL pasted over the emulator default), tokens are
  stripped of surrounding quotes/whitespace, and a 401 now reports
  "Authentication failed" instead of the misleading "API offline".
- Android onboarding: **Find GRID on Wi-Fi** uses a `GRID_DISCOVER` UDP
  broadcast (port 8772) to locate the host, and a 6-digit one-time pairing code
  (`/pair`, `pair.ps1`) returns the bearer token without copying a 43-character
  secret. Codes expire after 15 minutes, are rate-limited per IP and rotate on
  every successful pairing. The setup screen is pairing-only; the URL and
  pasted-token fields were removed.
- Android activity line matches the desktop: **Thinking…** with elapsed time
  while a run is active, then a completed **✓ +N commands · N edits · N
  thoughts · N reads · N tools** summary, using the same tool classification.
- Android **Copy full chat**: the header **⧉** button exports the whole thread
  (messages, tool inputs/results, stats, system notes) as one text block, so
  test results can be shared without screenshots.
- Desktop **Pair phone** dialog: shows the LAN URL and a live 15-minute
  countdown, Copy buttons for the URL/code, and a **New code** action backed by
  `GET /api/v1/pair/code` and `POST /api/v1/pair/rotate`.
- Server-driven UI MVP: locked catalog (`markdown`, `table`, `keyValue`, `card`,
  `button`, `form`, `select`, `approval`, `artifact`, `chart`), native Compose
  renderer, server-side macros, rich tool and REA findings surfaces, and
  `POST /api/v1/ui/action`. Every surface has a plain-text fallback; Android
  keeps its existing tool card.
- Slash subcommand autocomplete: `/social ` shows social commands such as
  `auto`, `engage`, `writeup`, `persona` and `history`; `/ctf`, `/rea`,
  `/satellite`, `/radio`, `/micro`, `/osint`, `/gcal`, `/gsheet`, `/jobs`,
  `/life`, `/memory`, `/persona` and `/pb` expose their documented
  subcommands. `/api/v1/tools` now carries subcommand metadata, and `/rea`
  routes allowlist commands through the host API.
- Desktop run activity: while the model works, the chat shows an animated
  **Thinking…** row with elapsed time; tool-using runs replace it with a live
  summary of commands, edits, thoughts, reads and tools.
- `/exit` saves host conversation memory (and syncs PocketBase when connected)
  before closing the desktop window.
- PocketBase now initializes in `--api` mode and lazily from `/pb`; `/pb status`
  shows the binary path, and start/stop/install/sync work from the desktop.
  The old “check pocketbase-client install” message was removed — the Python
  `pocketbase` package is not required.
- `/shutdown` adds a confirmation dialog, then saves, stops the API host and
  suppresses resident auto-restart before closing the desktop.
- Copy icons on every user message, assistant reply, server-command note and
  tool output; clicking copies the full text and briefly shows a checkmark.
  The header is now titled **Command Center**.
- First-run desktop setup: choose Ollama, LM Studio, OpenRouter or OpenAI,
  load models, write `config.json` and start the local host from the desktop.
  The sidebar shows the active provider and opens a **Change provider** dialog;
  its model field is a dropdown that auto-loads the provider's available models.
  `GET/POST /api/v1/provider` and `POST /api/v1/provider/models` back it.
- Native OpenAI backend support alongside Ollama, LM Studio and OpenRouter.
- Desktop thread history: the API now appends each turn to a thread instead of
  replacing it, and the sidebar HISTORY list reloads persisted conversations
  with one click. Tool cards are stored and replayed, a Stop button cancels the
  live response, and clicking history during a run stops it before loading.
  **Clear** removes saved threads only; memory, profile, persona, goals and
  config are untouched.
- Forced `kotlinx-datetime` 0.6.2 on the desktop runtime because the AG-UI SDK
  still calls `Clock.System`, while Compose Material3 1.9 resolves 0.7.x.
- Android companion: `androidApp` uses the Android-KMP library plugin in
  `shared`, Compose Material3, an encrypted Android Keystore token store, chat
  timeline, tool cards, REA artifact paths, and approval buttons. The debug APK
  builds with AGP 9.3.1 and compileSdk 36.

## v3.1 - always alive

- `/life` no longer stops when the daily throttle is reached. The action budget
  is now optional and defaults to unlimited (`max_actions_per_day: 0`), so
  internal work and reflection never end the agent's day.
- Idle replies are conversation, not task execution. The model answers in its
  own voice without tools and appends `GOAL:` only when the human actually
  asked for work.
- Pressing Enter in autopilot lets GRID give itself one small goal, capped by
  `max_self_goals_per_day` (default 24).
- Autopilot runs the normal heartbeat (`work_goals=False`), so briefs,
  commitments and reflections still surface during long sessions.
- New always-on resident: `python grid_agent.py --no-input --resident` owns
  DuckDB, runs headless on a slow rhythm, sleeps through quiet hours and exposes
  a loopback control surface on `127.0.0.1:8770` (`/health`, `/status`,
  `/handoff`, `/pause`, `/resume`).
- The interactive app asks a live resident to hand over the database before it
  opens, and `life.resident_autostart` relaunches the resident on exit.
- `install_autostart.ps1` now installs both the tray and the resident at login;
  logs go to `logs/resident-YYYYMMDD.log`.
- Resident denies every non-read tool unless permissions explicitly allow it.
- New durable user profile in `grid_persona.md`, injected before technical memory
  on every turn. `/memory add <fact>`, `/memory profile`, `/memory forget`,
  `/memory build-profile`, and chat shortcuts `remember that ...` / `forget that ...`
  manage it. The model can also emit `REMEMBER:` lines, which the harness stores
  and hides from the reply.
- Profile extraction ignores system specs, tool results, one-off tasks, test
  prompts and PII, and refuses credentials/secrets. `tools/backfill_profile.py`
  mines previous chats for durable user facts.
- GRID now starts Ollama with a hidden console and the resident waits a
  configurable startup grace period before its first model call. This prevents
  Ollama's `llama-server`/GPU-discovery subprocesses from flashing terminal
  windows during Windows login.
- 112 tests cover the life loop, profile memory, auto-detect parsing, resident
  handoff, autopilot pacing and the existing tool registry; 49 routing evals.

## v3.0 - GRID Life

- `/life` is autonomous autopilot: one command, Esc twice returns to manual.
  GRID greets, reports each cycle, asks `ASK_USER` follow-ups and checks in
  every few cycles. One-shot tasks complete after one successful cycle, then
  GRID stays awake and asks what is next. Ongoing goals stay active. Only
  Esc twice returns to manual.
- GRID Life adopts the `/persona` identity. `/persona set TinaGrid` makes
  `/life` TinaGrid, knows `Moltbook as TinaGrid`, and gives the model the full
  80-tool registry. With no persona, `/life` asks; with no goals, it asks what
  to work on.
- Autopilot reads recent chats, durable memory, tool logs, scan results and
  local DB summaries; secrets are redacted. Cloud backends omit this context
  unless `life.allow_cloud_context` is true.
- Agent Skills (`SKILL.md`): validated frontmatter, progressive loading,
  `skill_search`, `skill_load`, `skill_read`, and four built-in MIT skills.
- MCP client (`mcp_servers`, `mcp_tools`, `mcp_call`) and a read-only GRID MCP
  server for Claude Code, Codex, Cursor and other clients.
- OpenCode setup: `opencode.example.jsonc`, `install_opencode_mcp.ps1`, and
  README instructions. Verified `opencode mcp list` shows `grid connected`.
- `document_read` with optional MarkItDown for PDF/DOCX/XLSX/PPTX, plus local
  fallbacks for text, HTML, JSON, CSV, Excel and DOCX.
- Optional `sherlock_scan`, `nuclei_scan` (requires `authorized`) and
  `pio_build` wrappers.
- Optional Headroom compression applies only to non-system messages.
- Tray host (`grid_tray.py`) plus login autostart scripts; `--autopilot` starts
  without the menu.
- Permission policy covers all 80 tools with `ask`, `auto` and `read_only`
  modes, session approvals and `auto_approve` for external actions.
- Double-Esc cancellation works across streaming, tool steps and `run_command`.
- 76 tests and 49 routing eval cases cover the life loop, persona sync,
  permissions, cancellation, autopilot, local context, skills, MCP, documents,
  optional tools and tray.
- Remaining non-goals: real-model acceptance evals and optional L2/L3 desktop
  senses (screen OCR, microphone).

## v2.0.1 - clean run

- Added `--check`: a non-interactive setup check for Python, required imports,
  `config.json`, Ollama, the selected model, DuckDB and the tool registry.
- Added `--no-input`: start from `config.json` without the backend/model wizard.
- Added `--no-banner`: skip the five-second Matrix banner.
- Added `--install-missing`: optional-package install is now opt-in. Missing
  optional packages are reported and their tools stay disabled.
- Added `run.ps1` and a â€œClean startâ€ README section with a venv workflow.
- `config.example.json` is now an Ollama-ready template; a fresh clone copies it
  to `config.json` before running `--check`.
- `install.py` now reads `requirements.txt` instead of keeping a second package
  list, and seeds `config.json` from the example (including `backend_type`).
- Added `pyserial` and `youtube-transcript-api` to `requirements.txt` and
  required `youtube-transcript-api>=1.0`, matching the API the code calls.
- `--check` now verifies all core imports from `requirements.txt`, so a partial
  pip install fails before launch.
- Questions like â€œwhat is my system info?â€ now run `system_info` directly
  instead of relying on the model.
- The system prompt tells the model never to present a remembered answer as a
  fresh tool result, which prevents stale memory from masking live data.
- User manual: aligned the capability-group count to 16 and removed two
  duplicated capability bullets.
- CI now fails if the registry drops below 70 tools.
- Chat input uses `prompt_toolkit`: Tab completes `/` commands and their
  subcommands, Up/Down browses history, and matching history is suggested
  inline. Piped input keeps the plain prompt.
- `/persona` with no argument now shows the current identity instead of a
  usage line.
- Unknown `/` commands print a clear error instead of being sent to the model.
- `/tools` stays open for multiple toggles and explains unknown tool names.
- Web searches strip filler from queries like â€œsearch online about Xâ€, and
  auto-detected tool results no longer print a duplicate `[Tool: ...]` header.
- Windows redirected output is forced to UTF-8, so Unicode headers no longer
  crash when output is piped or logged.
- The app starts Ollama itself when it is not running, then reaches the menu.
- Ollama now uses `num_ctx=16384`, so the 70-tool schema is not truncated and
  natural-language tool calls work on `gemma4:e2b`.
- `system_info` now uses PowerShell CIM instead of the removed `wmic`, so it
  reports memory, disk and the LAN IP without a partial-error line.
- Moved PocketBaseâ€™s upstream license and changelog to
  `third_party/pocketbase/`. The repository now has its own MIT license and a
  third-party notices file.
- Added a CI gate: syntax check, config validation and an import/tool-registry
  check on Windows.
- README: corrected the tool count (70+), capability-group count, local-first
  wording and broken/missing references.

## v2.0 â€” layered memory and field tools

- Added the four-tier memory engine: persona, scenarios, atoms, transcript and
  offloaded refs, with distillation every five turns.
- Added the local CTF sandbox and the GRAD open-world / MiniGrid game bridge.
- Added the autonomous Moltbook social agent and trend reporting.
- Added the 70-tool registry, including OSINT, network, radio, satellite,
  microcontroller, vision, Google, data and automation tools.

## v1.0 â€” initial release

- Local-first CLI agent with Ollama, LM Studio and OpenRouter backends.
- Tool registry, planner, streaming, config, export and persistent memory.

