# GRID ecosystem research — Dec 18, 2026

Point-in-time research for **GRID v3** (`C:\repos\Grid_Agent\GridSetup`):

1. What changed in **Hermes Agent** and **OpenClaw** since the Dec 16 comparison in `README.md`,
   and what GRID should improve.
2. What is trending on **GitHub weekly and monthly** that GRID could use, with licenses and fit.

Sources: GitHub REST API and raw READMEs for `NousResearch/hermes-agent` and
`openclaw/openclaw`; release notes for Hermes v1.0.5–v1.0.7 and OpenClaw v2026.12.13–v2026.12.15
(+ v2026.12.18-beta.1 canary); `https://github.com/trending?since=weekly` and
`https://github.com/trending?since=monthly` read on Dec 18, 2026; candidate repo metadata,
licenses and READMEs via the GitHub API.

> **Update — Dec 19, 2026:** memory was re-audited against the full codebase (it was stronger
> than this note's first quick scan implied) and the four memory gaps below were implemented:
> host-API turn recording + distillation wiring, transcript FTS5 search with session summaries,
> user-model layer with memory nudges + consolidation, and context breakdown/compression
> visibility. Corrected memory rating: **GRID ~8.4/10** (at parity with OpenClaw ~8.2–8.5 and
> ~0.5 behind Hermes ~9.0; GRID leads on provenance/tombstoning governance). Details in
> P1 item 6.

---

## 1. Hermes Agent (NousResearch/hermes-agent) — v1.0.4 → v1.0.7

Current: **v1.0.7** (released Dec 17, 2026), after v1.0.5 (358 PRs) and v1.0.6 (246 commits /
511 files). Repo: ~274k stars / 62.6k forks, actively pushed daily; curated v1.1.0 notes pending.

**What changed in the window:**

- **Named SSH machines as agent devices** — `hermes machines` command; cloud machine labels;
  six built-in terminal backends (local, Docker, SSH, Modal, Daytona, Vercel Sandbox) plus plugin
  backends.
- **Plugin ecosystem growth** — plugins can call Nous Portal through a credentialed provider
  request; plugin catalog entries for media tools (Kling 4.5 Preview, HappyWan reference audio,
  video end frames, camera controls); plugins can keep skill edits out of automatic background
  reviews.
- **Desktop polish** — next-prompt suggestions as ghost text in the composer (setting to disable),
  faster chat opening/session switching, Portal chat tabs with live status mark, long-chat
  scroll stability, crash-recovery notice, inline image shrinking and a guard against resetting a
  session when a provider rejects an oversized request; adjustable completion sound volume.
- **Local runtime option** — Inkling 2 Mini for 16 GB GPUs / 32 GB RTX Sparks.
- **Hermes Cloud / mobile** — mobile push notifications in relay mode; gateway timeout messages
  explain what did not answer.
- **Core unchanged this week** — built-in learning loop (auto-created/self-improving skills,
  agentskills.io compatible, 2,900+ plugin catalog), agent-curated memory + FTS5 session search
  with LLM summarization + Honcho user modeling, messaging gateway (Telegram, Discord, Slack,
  WhatsApp, Signal, Email, Home Assistant), cron scheduler, per-role subagent models/limits,
  resumable subagents, Tool Gateway subscription (web search, FAL image gen, TTS, Browser Use).
- **Deployment:** native Windows (PowerShell installer bootstraps Python 3.14, Node, pnpm,
  ripgrep, FFmpeg), MSIX/Microsoft Store, Docker (`nousresearch/hermes-agent:stable`), Hermes
  Cloud, Termux APT repo, self-updating desktop apps for macOS/Windows/Linux.

## 2. OpenClaw (openclaw/openclaw) — v2026.12.12 → v2026.12.15

Current stable: **v2026.12.15** (published Dec 18, 2026); **v2026.12.18-beta.1** in canary;
v2026.12.14 was 177 commits / 104 PRs / 44 contributors. Repo: ~396k stars / 83k forks.

**Highlights from v2026.12.13–v2026.12.15:**

- **iPhone Side Chat** — ask about a saved conversation without interrupting the agent's work;
  chat info shows file changes/diffs, context-window breakdown by category and can stop a session
  on the device; citations sheet, inline images/YouTube/code expansion; completion alerts; AirPods
  press-to-mute Live Voice; Android Talk audible status cues; Wear OS reply fixes.
- **Mid-turn steering for ACP agents** — send a correction while an agent is working and it can
  act on it mid-turn when supported.
- **Subagents & automations resilience** — after a Gateway restart chats pick up results from
  subagents that already finished; scheduled jobs retry once and announce which job produced a
  result; editing a running one-time watcher no longer double-fires.
- **Delegation** — a trusted agent can start independent worker chats on your behalf, with
  selected workers using their own tool limits instead of inheriting the requester's allowlist.
- **Unattended runs** — agents get a reminder before finishing if they changed files without
  testing them.
- **Local models in Settings** — download a local model from Settings → Models with `llmman` or
  Ollama on the Gateway host; recognizes a running Llama app; broader hosted model catalog UX
  (model switch/fallback divider shows where the new model got a summary or recent turns).
- **Control UI recovery** — failed replies explain what happened and offer recovery actions;
  cached thumbnails; closed chats release resources; plugin view reload fixes.
- **Shared chats / multiplayer** — invited participants see session tools and why a request was
  refused; see when a subagent is waiting for approval.
- **Security & ops** — `openclaw security audit --fix` repairs nested open group policies and
  permissions; protected secrets' allowed hosts can be edited without re-entering the value;
  Gateway diagnostics heap snapshot for one worker; run-history storage budgets and archive
  before trimming; session purge; usage-limit retries scheduled for when usage resets.
- **MCP & plugins** — chained CLI wake-ups keep original prompt restrictions; agents told when a
  node policy blocks a tool call; interactive MCP questions reach chat channels; plugin
  background work without internal chat messages and host utility model for plugin completions;
  plugin inbox notices, category/shelf links and ClawHub recommendations.
- **Still opt-out telemetry/update check on by default** (documented in its README).

---

## 3. GRID gap analysis — what to improve

GRID already leads on **persistent Life + diary**, the **field toolkit** (OSINT/network/REA/
SDR/satellite/IoT/vision), **human-approved DNA Level 2 skill adoption**, **safe-by-default
security** (allowlist, fail-closed Docker sandbox, approval gates, scoped token, CSP sessions),
and **four clients + AG-UI API**. The gaps below are ordered by impact for GRID's local-first
life/field-ops identity.

### P0 — high impact, close to existing architecture

1. **Channels + inbound voice notes (gateway).** GRID has Telegram/Slack/Discord/webhook/email;
   Hermes adds WhatsApp, Signal, Home Assistant and voice-memo transcription; OpenClaw has 20+
   channels incl. WhatsApp, Signal, iMessage, Teams, Google Chat, Matrix, Feishu.
   - Add WhatsApp, Signal, Teams and Matrix adapters to `grid_core/gateway.py` with pairing,
     per-sender allowlists and channel-scoped sessions/threads (channel continuity).
   - Auto-transcribe inbound voice notes/audio via existing `grid_core/stt.py` and pass the
     transcript (plus attachment ref) into the agent turn.
   - Reuse the existing write-only secret storage + fail-closed callback auth for new channels.
2. **Subagents, delegation & automation resilience.** OpenClaw now survives restarts for
   subagent results and automation retries; Hermes has per-role provider/model/limits and
   resumable subagents. GRID's `grid_core/subagents.py` has 5 fixed allowlist roles, persisted
   runs in DuckDB, but no per-role model/provider, background resume, steering or delegation.
   - Per-role provider/model/limits and user-defined roles (allowlist + ctx budget + tools).
   - Background/resumable runs: resume after host restart, collect results into the originating
     thread, persist run state; allow mid-turn steering/cancel that the worker reads.
   - Scheduler (`grid_core/scheduler.py`): retry missed one-shot/daily jobs once after restart,
     announce job id/title in the delivered result, avoid double-firing edited watchers.
   - Optional "worker chat" delegation gated by permissions, each worker with its own tool cap.
   - Python tool-RPC batch scripts (Hermes-style) so multi-step pipelines cost one turn.
3. **Learning loop upgrade (DNA + skills).** Hermes auto-creates/improves skills from experience;
   GRID's DNA Level 2 governance is stronger but manual.
   - Auto-draft DNA proposals from repeated capability gaps (`dna_cli.py gap` events) or long
     complex tasks; keep staging/tests/diff/human approval unchanged.
   - Track skill usage/outcomes and surface "refine this skill" suggestions.
   - Add a plugin/skill catalog browser (import from Git/registry, verify manifest/permissions)
     and a host utility model for plugin completions, mirroring Hermes/OpenClaw without
     weakening the human-approved adoption rule.
4. **Remote execution backends + named machines.** Hermes has six terminal backends and
   `hermes machines`; GRID only runs local host + local Docker sandbox.
   - Add named SSH targets (`machines` config) with explicit approval, then pluggable backends
     (SSH, serverless sandbox) behind the same `grid_core/sandbox.py` interface; default stays
     fail-closed Docker/local.
   - This lets Life/research/coding run on a home server while TUI/Desktop/Web/Android stay
     attached to the local host or a remote one.
5. **Client polish (Desktop/Android/Web).** Match the most useful new UX from this week:
   - Android push notifications for long runs/approvals; crash-recovery notice; stable long-chat
     scroll.
   - Side-Chat-style "ask about this thread" without interrupting a running agent turn;
     in-chat file diffs + context-window breakdown by category (tools, memory, history, refs).
   - Desktop next-prompt ghost suggestions (setting to disable) and faster session switching.

### P1 — valuable next

6. **Memory depth — re-audited and implemented Dec 19, 2026.** Correction to the original
   quick scan: GRID memory was already deeper than a 7.5/10 implied (layered profile / atoms /
   scenarios / refs, hybrid keyword + embedding recall, provenance/tombstones, FTS5 over
   offloaded refs, a Memory browser) — composite **~8.4/10**, at parity with OpenClaw and
   ~0.5 behind Hermes. Hermes still leads slightly on fully automatic session summarization and
   user modeling. Fixes shipped Dec 19:
   - **Host API wiring bug fixed:** `GridAPIServer._record_turn` now runs after every host chat
     turn (`/api/v1/agent` and gateway replies): appends to `memory.md`, saves, indexes the
     transcript, detects nudges, syncs the user model and calls `Recaller.after_turn()`/`tick()`
     so the every-5-turn distillation works for Desktop, Web, Android, host-connected TUI and
     gateway chats (previously only the classic CLI and local TUI called `add_turn()`/`tick()`).
   - **Transcript FTS5 + session summaries:** `grid_core/transcript_index.py`
     (`refs/transcript_index.db`) indexes past turns from `memory.md` and host threads; matches
     are injected as `PAST SESSION MATCHES`; `/memory history <q>`, `/memory sessions` and
     `/memory summarize-session [id]` (LLM summary stored as a searchable summary row).
   - **User-model layer + nudges/consolidation:** `grid_core/user_model.py`
     (`refs/user_model.json`: dimensions, confidence, evidence; injected as `USER MODEL`);
     `Recaller.observe_turn` queues candidate durable facts (`refs/memory_nudges.json`) with
     `/memory nudges` + `/memory nudge accept|dismiss <id>`; `GridDB.consolidate_memory()` +
     `/memory consolidate` merge duplicate atoms/scenarios.
   - **Context compaction visibility:** `grid_context.py` token breakdown by category and
     `compress_messages_with_info`; `/memory context` prints it; the `grid.stats` chat event now
     carries `context` including Headroom compression before/after tokens.
   Remaining polish: deepen trait synthesis with LLM assistance and add an optional
   session-summary browser to the Memory workspace. *(Shipped later Dec 19: the Web/Desktop
   Memory workspace now has **User model** and **Nudges** tabs with confidence bars and
   one-click Save/Dismiss, and chat shows a live **CONTEXT** card in Mission feed plus a
   `CTX n% · used/limit` composer chip fed by `grid.stats.context`.)*
7. **Providers & local runtimes UX.** Add provider presets (Anthropic, Gemini, DeepSeek, Groq,
   any OpenAI-compatible server), model pull/manage from Settings (Ollama pull, server discovery),
   optional low-VRAM local runtime evaluation, and an optional managed tool gateway (web
   search/image/TTS/browser via subscription) that keeps BYOK fully supported.
8. **Security/ops doctor + retention.** `security audit --fix`-style `grid_agent.py audit --fix`
   / `/security doctor`, protected-secret allowed-host editing without re-entering the value,
   storage budgets/retention for `refs/`, `logs/`, run history and trajectories, diagnostics
   bundle/health snapshot.
9. **Import/migration path.** Import personas/skills/memory/channel configs from OpenClaw and
   Hermes (and Agent Skills directories) into GRID — lowers switching cost and matches Hermes'
   "Migrating from OpenClaw or another agent" and OpenClaw's agent imports.
10. **Voice.** PSTN/phone calls remain out of scope for now, but add voice-note TTS/STT on
    channels, more robust barge-in/wake handling, and audio/multimodal model inputs beyond host
    tool paths.

### P2 — platform / scale / later

11. **Platforms & packaging:** iOS client (Android companion already exists), native
    macOS/Linux desktop builds, Microsoft Store/winget packaging, code-signed Windows installer +
    macOS notarization.
12. **Shared / multiplayer sessions:** OpenClaw-style shared chats with tool visibility and
    approval visibility; optional for a single-operator local-first product — keep single-user
    default.
13. **Avatar/evals:** lip-sync/blink and state-specific clips, real-model acceptance evals,
    optional static likeness mode.

---

## 4. GitHub Trending scan — weekly & monthly

Read from `github.com/trending?since=weekly` and `?since=monthly` on Dec 18, 2026. Filtered to
projects plausibly useful to GRID (AI agents, skills, search/OSINT, media, local inference);
entertainment/irrelevant trending repos were skipped. Licenses from the GitHub API.

### Strong fits we can use in GRID

| Repo | Stars | License | What it is | How GRID could use it |
|---|---|---|---|---|
| **[kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill)** (weekly + monthly) | 17.7k | **MIT** | Local video editor for coding agents: 41 FFmpeg tools with a machine-readable contract + MCP server (cut, captions, reframe, loudness, platform exports); Python stdlib, no cloud/API keys. | **Best quick win.** Add it as a GRID MCP server preset (GRID is already an MCP client) and/or wrap into a new GRID media tool alongside `grid_vision.py` video forensics. Gives `/video` editing/captions/loudness/vertical exports locally. Evaluate for the standalone installer (needs FFmpeg on PATH or bundled). |
| **[koala73/worldmonitor](https://github.com/koala73/worldmonitor)** (monthly) | 95.6k | **AGPL-3.0** | Real-time global intelligence dashboard + REST API + MCP server: curated OSINT/news feeds, conflicts, maritime, aviation, markets, cyber, climate layers; self-hostable, Pro tier hosted. | Connect as an **optional MCP server / REST source** for GRID's OSINT/recon suite and expose a "World Intel" card/widget in Web Command Deck + new `/world` tool. **Caution:** AGPL-3.0 — keep it a separate service/API integration, do not copy code into MIT GRID; prefer their public API/hosted endpoint or document self-host separately. |
| **[mvanhorn/last30days-skill](https://github.com/mvanhorn/last30days-skill)** (monthly) | 85.6k | **MIT** | Agent skill for social search across Reddit, X, YouTube, TikTok, HN, Polymarket, GitHub, arXiv + 15+ sources with engagement scoring and a setup wizard (zero-config for Reddit/HN/Polymarket/GitHub). | Import as an **external Agent Skill** via `skill_cli.py import` (GRID supports Agent Skills) and map its optional source keys (X/YouTube/TikTok) to GRID config; complements `grid_agent_social.py` (Moltbook) and OSINT. Convert/sanity-check skill format before shipping. |
| **[elementalsouls/Claude-BugHunter](https://github.com/elementalsouls/Claude-BugHunter)** (monthly) | 39.4k | **MIT** | Claude skill bundle: 87 skills, 17 slash commands, 681 disclosed-report patterns across 24 vulnerability classes, enterprise identity/infra attack matrices, triage/reporting/evidence-hygiene. | Selective import/adaptation into GRID's `skill_library/` + CTF range / REA report templates (attribution + MIT notice). Skills are research/authorized-testing procedures; keep GRID's authorization guards around any new tools. Strip Claude-plugin-specific packaging for `SKILL.md` compatibility. |
| **[anthropics/skills](https://github.com/anthropics/skills)** + **[obra/superpowers](https://github.com/obra/superpowers)** (monthly) | 209k / 340k | Repo terms / **MIT** | Public reference Agent Skills collection; agentic skills framework & software-dev methodology. | **Standards alignment:** validate GRID's Agent Skills loader/import/export against these real-world bundles; borrow methodology skills for DNA/subagent workflows and tests. Don't vendor large collections; import specific skills with license notices. |
| **[HKUDS/CLI-Anything](https://github.com/HKUDS/CLI-Anything)** (monthly) | 74.6k | **Apache-2.0** | CLI-Hub (`pip install cli-anything-hub`) + generated agent-native CLI contracts for desktop software. | Pattern + registry to (a) expose GRID's existing field engines as installable agent-native CLIs and (b) let users pull additional CLI tools into GRID's tool catalog with JSON contracts. Last push Nov 20 — evaluate as an integration pattern rather than a hot dependency. |
| **[mksglu/context-mode](https://github.com/mksglu/context-mode)** (weekly + monthly) | 42.4k | **Elastic License 2.0 (source-available, not OSI)** | Local plugin for 11 coding agents (incl. OpenCode) — sandboxes tool output, indexes in SQLite FTS5, keeps 99% of bytes out of agent context; Code Mode; zero telemetry. | Directly validates GRID's refs-offload + FTS5 design. Useful for the **OpenCode bridge/DNA** workflow (install as an OpenCode plugin) and as a UX benchmark (median 99.4% smaller replies, Code Mode scripts). **Caution:** ELv2 restricts offering it as a managed/hosted service; do not vendor into MIT GRID core. |
| **[stablyai/orca](https://github.com/stablyai/orca)** (weekly + monthly) | 194k | **MIT** | Run a fleet of coding bots with your own subscriptions from desktop/mobile/remote runtime. | Reference for remote/fleet session control & mobile UX (aligns with GRID's Android + OpenCode bridge + future worker-chat delegation); not a direct dependency. |
| **[magnitudedev/magnitude](https://github.com/magnitudedev/magnitude)** (weekly) | 22k | **Apache-2.0** | Open inference engine spreading models across GPU, RAM and SSD for everyday Macs/PCs (Apple Silicon, NVIDIA, AMD, Intel, CPU). | Evaluate as an optional **local model runtime/provider** for low-VRAM machines (if it exposes an OpenAI-compatible endpoint, GRID's provider config can target it); otherwise keep Ollama/LM Studio as defaults. |
| **[langbot-app/LangBot](https://github.com/langbot-app/LangBot)** (weekly) | 25.8k | **Apache-2.0** | Chat-bot platform with workflow/agent/knowledge/plugins across Discord/Slack/LINE/Telegram/WeChat/WhatsApp/Matrix/QQ/Feishu etc., integrates OpenClaw/Hermes. | Reference only for multi-channel adapter abstractions/formatting; GRID should keep its lightweight Python gateway rather than embed LangBot. |

### Watchlist / reference only (license or domain caution)

| Repo | Stars | License | Note |
|---|---|---|---|
| [BaaRai/ARTEX](https://github.com/BaaRai/ARTEX) (monthly) | 45.9k | **AGPL-3.0** | Self-hosted multi-agent pentest platform with planner/worker loop, asset + exploration graphs, evidence-bound findings & MITM capture. Great architectural reference for REA/CTF evidence trails; AGPL means do not copy into MIT GRID. |
| [BitterSecurity/Decepticon](https://github.com/BitterSecurity/Decepticon) (weekly) | 19.8k | **Apache-2.0** | Autonomous red-team agent CLI + Docker Compose stack (Python LangGraph → Rust/Quantum Agent migration in progress). Could be an optional external CTF lab harness; GRID REA remains passive/authorized. |
| [pingdotgg/t3code](https://github.com/pingdotgg/t3code) (monthly) | 104k | **MIT** | Control Claude Code/Codex from any computer or phone. Reference for secure remote coding-session relay; overlaps GRID's OpenCode bridge + Android. |
| [google-labs-code/stitch-skills](https://github.com/google-labs-code/stitch-skills) (monthly) | 18.4k | **Apache-2.0** | Agent Skills for Stitch MCP (UI design). Optional design-workflow skills if we add Stitch MCP to GRID's Web Command Deck work. |
| [openai/plugins](https://github.com/openai/plugins) / [cursor/plugins](https://github.com/cursor/plugins) (weekly/monthly) | 11.9k / 26.2k | No license declared | Plugin specs/ecosystems — monitor for standards overlap with Agent Skills/MCP; do not copy code. |
| [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) (weekly) | 274k | — | Competitor/peer; see sections 1–3. |

Not relevant to GRID (skipped): `BitterSecurity/Decepticon` is borderline (watchlist above),
`twobirdsfly/Hentai-Park`, `openai/plugins` (watchlist), `Ray-lea/Argus` (Windows task manager),
`zed-industries/gpui` (Rust UI framework), `shanraisshan/claude-code-best-practice`,
`PathOfBuildingCommunity/PathOfBuilding-PoE2`, `Leonxlnx/cinetic`, `shiyu-coder/Kronos`,
`jesdga95/basalt`, `p-e-w/heretic`, `jingyaogong/minimind`, `VoltAgent/awesome-design-md`,
`MengTo/Skills`, `LadybirdBrowser/ladybird`, `openai/plugins` beyond standards watch.

---

## 5. Recommended actions for GRID

**Quick wins (low risk, immediate value):**

1. Add **ffmpeg-skill** as an optional MCP server preset + `/video` tool wrapper (MIT, Python
   stdlib, local FFmpeg) and surface it in the Tools catalog/docs.
2. Add **World Monitor** as an optional MCP/REST source for a "World Intel" OSINT card/tool;
   document self-host vs public API and AGPL boundary clearly.
3. Import/validate **last30days-skill** and a curated subset of **Claude-BugHunter** skills
   through `skill_cli.py` with attribution + format checks; add regression tests for imported
   Agent Skills.
4. Run GRID's Agent Skills loader against **anthropics/skills** and **superpowers** examples to
   confirm compatibility and fix any front-matter/description-loading gaps.
5. Evaluate **context-mode** as an OpenCode plugin in the DNA workflow and benchmark GRID's own
   refs/FTS5 offload against its numbers (do not vendor ELv2 code).

**Next engineering slices (P0 from section 3):**

6. Gateway expansion: WhatsApp/Signal/Teams/Matrix adapters + inbound voice-note transcription.
7. Subagent/automation upgrade: per-role models & limits, resumable background runs, mid-turn
   steering, restart-safe scheduler retries/announcements, worker-chat delegation + tool RPC.
8. DNA learning loop: auto-draft proposals from repeated gaps/complex tasks (human approval
   unchanged), skill usage telemetry, plugin catalog + host utility model.
9. Remote execution: named SSH machines + pluggable sandbox backends behind approvals.
10. Client polish: Android notifications, crash-recovery notice, Side-Chat-style thread question,
    in-chat diffs + context breakdown, Desktop ghost next-prompt suggestions.

**Completed (Dec 19, 2026):**

11. Memory gaps fixed: host-API turn recording + distillation wiring (`grid_api._record_turn`),
    transcript FTS5 + session summaries (`grid_core/transcript_index.py`), user model + memory
    nudges + consolidation (`grid_core/user_model.py`, `grid_db.consolidate_memory`), and
    context breakdown/compression visibility (`grid_context.py`, `grid.stats.context`,
    `/memory context`), with 13 new tests in `tests/test_memory_gaps.py`.
12. Memory UI polish: Web Command Deck Memory workspace **User model** and **Nudges** tabs
    (`MemoryWorkspace.tsx`, accept/dismiss via `/memory nudge`) and live chat context meter
    (CONTEXT card in `RightRail.tsx`, composer chip in `App.tsx`, `context.ts` helpers,
    `lastContext` in `events.ts`), rebuilt `web/dist`, verified with a new Playwright test in
    `tests/test_web_workspaces.py`.
