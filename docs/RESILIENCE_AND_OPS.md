# Channels, automation resilience, remote execution, learning loop & ops

This page covers the reliability/operations features added in v3.2. Everything
is local-first and guarded by GRID's existing permission/approval system.

## 1. Channels + voice notes

`gateway.channels` now supports **fifteen channels**: Telegram, Slack, Discord,
generic Webhook, **WhatsApp Cloud API**, **Signal (signal-cli REST)**, **Microsoft
Teams (workflow webhook)**, **Matrix**, **Home Assistant**, **iMessage
(BlueBubbles-compatible bridge)**, **Google Chat**, **Feishu/Lark**, **LINE**,
**SMS (Twilio-compatible)** and **IRC**. Configure them in Settings → Messaging
(Web/Desktop) or in `config.json`; secrets are write-only in the UI and never
shown in status output. New channels ship disabled in `config.example.json` and
require explicit local/remote bridge endpoints — GRID never bundles, installs or
auto-starts a bridge.

**Gateway durability:** `GatewayHub` persists conversation versions, the
Telegram `getUpdates` offset, the Matrix `/sync` resume token and a bounded
inbound message-id dedupe ledger (7-day TTL, max 2000 entries) to
`gateway.state_file` (config default `refs/gateway/state.json`; API default
`refs/rea/gateway/state.json`). State writes are atomic; duplicate webhook or
polling deliveries return `{ok: true, duplicate: true, ignored: true}` without
re-running the handler, and restarts resume polling where they left off.
`GET /api/v1/gateway` includes a `durability` summary (persistence on/off,
processed count, resume token present, Telegram offset).

**Channel adapter SDK:** `grid_core/channels/` defines `ChannelAdapter`,
`ChannelField` and a registry (`register_channel`, `get_channel_adapter`,
`channel_schema`). Each built-in adapter owns its config normalization,
secret-free status details, outbound send and inbound auth/parsing; Home
Assistant, iMessage and Google Chat live in `grid_core/channels/` and are
registered at import. `GET /api/v1/gateway` includes `channel_schema` (labels,
field kinds, write-only flags, credential fields) for every adapter. Third-party
channels can subclass `ChannelAdapter` and register in-process; the Web
Settings card keeps explicit field lists matching the bundled adapters.

| Channel | Outbound | Inbound |
|---|---|---|
| WhatsApp | Meta Graph `POST /{phone_number_id}/messages` (`access_token`) | webhook `POST /api/v1/gateway/inbound/whatsapp` with `X-Hub-Signature-256` (`app_secret`; legacy `X-Grid-Gateway-Secret` only when `require_signature: false`); Meta GET verification uses `hub.mode=subscribe` + `hub.verify_token=verify_token` + `hub.challenge` |
| Signal | signal-cli REST `POST {api_url}/v2/send` (`number`, optional `api_token`) | webhook `POST /api/v1/gateway/inbound/signal` with timestamped HMAC (`signing_secret`) or legacy `X-Grid-Gateway-Secret` |
| Teams | incoming workflow webhook (`webhook_url`) sends Adaptive Cards | webhook `POST /api/v1/gateway/inbound/teams` with timestamped HMAC (`signing_secret`), legacy `X-Grid-Gateway-Secret`, or payload `token` matching `verification_token` |
| Matrix | Client-Server `PUT /_matrix/client/v3/rooms/{room}/send/m.room.message/{txn}` (`homeserver`, `access_token`) | optional `/sync` polling (`poll`, `sync_timeout`, `allowed_room_ids`, `user_id` to ignore own messages) or webhook with timestamped HMAC (`signing_secret`) / legacy `inbound_secret` |
| Home Assistant | REST `POST {base_url}/api/services/{domain}/{service}` (`access_token`, `notify_service`, optional `default_title`; JSON `message`/`title`) | webhook `POST /api/v1/gateway/inbound/homeassistant` with timestamped HMAC (`signing_secret`) or legacy `X-Grid-Gateway-Secret` when `require_signature: false`; sender/entity must match `allowed_user_ids` / `allowed_entity_ids` |
| iMessage | BlueBubbles-compatible bridge `POST {api_url}/api/v1/message/text?password=…` (`chatGuid` from `default_recipient`/handle; recipient must be allowed) | webhook `POST /api/v1/gateway/inbound/imessage` with timestamped HMAC or legacy secret; ignores `isFromMe`; requires `allowed_user_ids` (handle or chat GUID) |
| Google Chat | space incoming webhook `POST webhook_url` with JSON `{text}` | webhook `POST /api/v1/gateway/inbound/googlechat`; when configured, `signing_secret` + timestamped HMAC take precedence, otherwise `verification_token` (Bearer header or payload `token`) is accepted only with `require_signature: false`; requires `allowed_user_ids` and/or `allowed_space_ids` |
| Feishu / Lark | custom-bot webhook `POST webhook_url` with `{msg_type: "text", content: {text}}`, or app API (`app_id`/`app_secret` → tenant token → `POST /open-apis/im/v1/messages`) | webhook `POST /api/v1/gateway/inbound/feishu` with `X-Lark-Signature` (`sha256(timestamp + nonce + signing_secret + raw_body)`) or legacy secret; requires `allowed_user_ids` and/or `allowed_chat_ids` |
| LINE | Messaging API `POST {api_base}/v2/bot/message/push` (`channel_access_token`) | webhook `POST /api/v1/gateway/inbound/line` with `X-Line-Signature` (base64 HMAC-SHA256 of raw body using `channel_secret`) or legacy secret; requires `allowed_user_ids` |
| SMS | Twilio-compatible `POST {api_base}/2010-04-01/Accounts/{account_sid}/Messages.json` (Basic auth, form-encoded `To`/`From`/`Body`; `messaging_service_sid` supported) | webhook `POST /api/v1/gateway/inbound/sms` accepts JSON or form-encoded callbacks; verifies `X-Twilio-Signature` when `public_url` is configured, otherwise generic HMAC/legacy secret; requires `allowed_user_ids` |
| IRC | live TCP/TLS connection: `NICK`/`USER`/`JOIN` then `PRIVMSG` chunks per target | live socket listener; replies only to `allowed_user_ids` nicks in configured `channels` (DMs allowed for allowlisted nicks), dedupes IRCv3 `msgid` tags; `tls` defaults true |

Inbound allowlists are fail-closed for all callback channels: WhatsApp/Signal/
LINE/SMS/iMessage require `allowed_user_ids`; Teams requires `allowed_user_ids`
and/or `allowed_conversation_ids`; Matrix requires `allowed_room_ids` and/or
`allowed_user_ids`; Home Assistant requires `allowed_user_ids` and/or
`allowed_entity_ids`; Google Chat requires `allowed_user_ids` and/or
`allowed_space_ids`; Feishu/Lark requires `allowed_user_ids` and/or
`allowed_chat_ids`; IRC requires `allowed_user_ids` and configured `channels`.
Secrets stay in `config.json` only.

**Signed callbacks (recommended default for public endpoints):** configure
provider-native verification — Slack `signing_secret` (timestamp + HMAC over the
raw body), Discord `public_key` (Ed25519), WhatsApp `app_secret`
(`X-Hub-Signature-256`), Feishu/Lark `X-Lark-Signature`, LINE `X-Line-Signature`
or Twilio `X-Twilio-Signature` (with `public_url`) — or generic `signing_secret`
with `X-Grid-Gateway-Timestamp` + `X-Grid-Gateway-Signature` for Signal, Matrix,
Teams and generic Webhook (`hmac-sha256(secret, timestamp + "." + raw_body)`).
`config.example.json` enables `require_signature: true` on all of those channels,
and the Messaging UI defaults new channels to requiring signed callbacks. With
`require_signature: true`, unsigned legacy `X-Grid-Gateway-Secret` /
verification-token callbacks are rejected; keep that setting off only for
private shared-secret integrations. Gateway replies, scheduled jobs and
background subagents run under the configured `permissions` policy; in `ask`
mode an unattended gateway cannot prompt, so non-read tools are refused unless
you switch to `auto`/`life` or approve from a connected client.

**Voice notes:** inbound payloads that carry `audio_path`/`voice_path`, `audio_url`,
or nested `audio`/`voice`/`attachment` `{path|url, caption}` are downloaded to
`refs/gateway/voice/` (25 MB cap) and transcribed with the existing local host
STT (`faster-whisper` or `whisper` CLI). The agent receives
`[Voice note transcript]: ...` (plus caption). If local STT is unavailable, the
webhook returns HTTP 415 with a clear error; Telegram voice notes reply with a
transcription-unavailable notice. No cloud STT fallback is added.

Example config:

```json
"gateway": { "channels": {
  "whatsapp": { "enabled": true, "access_token": "…", "phone_number_id": "…",
                "verify_token": "…", "app_secret": "…",
                "require_signature": true,
                "allowed_user_ids": ["15550001111"], "default_recipient": "15550001111" },
  "signal":   { "enabled": true, "api_url": "http://127.0.0.1:8080",
                "number": "+15550000000", "signing_secret": "…",
                "require_signature": true,
                "allowed_user_ids": ["+15550001111"] },
  "teams":    { "enabled": true, "webhook_url": "https://…webhook.office.com/…",
                "signing_secret": "…", "require_signature": true,
                "allowed_user_ids": ["user-id"] },
  "matrix":   { "enabled": true, "homeserver": "https://matrix.example",
                "access_token": "…", "user_id": "@grid:example",
                "allowed_room_ids": ["!room:example"], "default_room_id": "!room:example",
                "signing_secret": "…", "require_signature": true, "poll": true },
  "homeassistant": { "enabled": true, "base_url": "http://homeassistant.local:8123",
                "access_token": "…", "notify_service": "notify.mobile_app_phone",
                "default_title": "GRID", "allowed_user_ids": ["alice"],
                "allowed_entity_ids": ["automation.front_door"],
                "signing_secret": "…", "require_signature": true },
  "imessage": { "enabled": true, "api_url": "http://127.0.0.1:1234",
                "password": "…", "default_recipient": "iMessage;-;+15551234567",
                "allowed_user_ids": ["+15551234567"],
                "signing_secret": "…", "require_signature": true },
  "googlechat": { "enabled": true, "webhook_url": "https://chat.googleapis.com/v1/spaces/…/messages?key=…",
                "verification_token": "…", "allowed_user_ids": ["users/123456"],
                "allowed_space_ids": ["spaces/AAAA…"],
                "signing_secret": "…", "require_signature": true },
  "feishu":   { "enabled": true, "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/…",
                "verification_token": "…", "allowed_user_ids": ["ou_…"],
                "allowed_chat_ids": ["oc_…"], "signing_secret": "…", "require_signature": true },
  "line":     { "enabled": true, "channel_access_token": "…", "channel_secret": "…",
                "allowed_user_ids": ["U…"], "default_recipient": "U…", "require_signature": true },
  "sms":      { "enabled": true, "account_sid": "AC…", "auth_token": "…",
                "from_number": "+15550000000", "public_url": "https://grid.example/api/v1/gateway/inbound/sms",
                "allowed_user_ids": ["+15551112222"], "require_signature": true },
  "irc":      { "enabled": true, "host": "irc.libera.chat", "port": 6697, "tls": true,
                "nick": "grid", "channels": ["#grid"], "allowed_user_ids": ["yournick"],
                "default_channel": "#grid" }
} }
```

## 2. Automation resilience

### Schedules
- Failures retry **once** after `scheduler.retry_delay_seconds` (default 30s;
  `scheduler.max_retries`, max 3). The next recurring run is still scheduled on
  time; retries use a separate `retry_at` timestamp.
- In-flight guard: a running schedule cannot be double-fired by `run_due`,
  `/schedule run`, or an edit. `ScheduleStore.edit()` updates atomically.
- Delivery announcements: channel deliveries are prefixed with
  `[GRID schedule <id> | <title>]` (`scheduler.announce_jobs`, default true);
  `last_result` stays the raw agent reply.
- `/schedule edit <id> | <new prompt>` updates a pending job in place.

### Durable main turns (reconnect, approvals, steering)
- Every main chat run is persisted under `run/main_runs/<runId>.json`
  (`api.runs_dir` to override, `api.approval_timeout_seconds` default 300) with
  its ordered AG-UI event log (`seq`), messages/checkpoint, steering queue,
  approvals and status. `GET /api/v1/agent/runs?active=1` lists active work.
- **Resumable:** closing the Web/TUI/Desktop/Android stream does not stop the
  run. `POST /api/v1/agent/resume` with `{runId, threadId, after}` replays every
  event after `after` and then follows live events; AG-UI SDK clients can send
  their normal `RunAgentInput` body with `?after=N` (the host synthesizes
  `RUN_STARTED` if the replay starts mid-run). Web/TUI/Desktop/Android
  automatically reconnect with replay; Web also shows a reconnect banner and
  an **Attach** banner for an active run on the host.
- **Ephemeral Side chat:** `POST /api/v1/agent/side` answers a one-shot question
  about the supplied thread context through the active backend (`chat` only, no
  tools, no run/thread state or memory writes; context/question caps via
  `api.side_chat_max_context_chars` / `api.side_chat_max_question_chars`). The
  Web Command Deck's **Side chat** drawer uses it while a run is active and
  never interrupts that run.
- **Durable approvals:** approval requests are stored with the run and every
  connected client sees `grid.approval_required` / `grid.approval_resolved`.
  An approval can be resolved from another client or after a host restart;
  resolving a pending approval resumes the waiting run from its checkpoint.
  One-off host fallback approvals remain one-off and are never auto-approved.
- **Steerable:** `POST /api/v1/agent/steer` `{runId, text}` (or
  `/api/v1/agent/runs/<id>/steer`) queues a steering update with
  `grid.steer_queued`; the orchestrator consumes it at the next safe boundary
  (before the next model turn or after a final answer) and emits
  `grid.steer_applied`. Follow-ups queued while a run is active are not lost;
  `POST /api/v1/agent/cancel` cooperatively cancels between steps and emits
  `RUN_FINISHED` with `outcome.type = "cancelled"`. Local TUI queue entries are
  consumed as steering between turns too.
- Checkpoints are saved after model/tool steps; pending tool calls resume from
  the last checkpoint, and consumed approvals are not re-prompted. Cancellation
  and permission policy remain enforced on resumed runs.

### Subagents
- Per-role config in `subagents.roles`:
  - override built-ins (`researcher`, `coder`, `reviewer`, `planner`, `general`)
    or add custom roles (safe characters only);
  - `description`, `instructions`, `tools`, `max_turns`, `timeout_seconds`,
    `max_output_chars`, `provider`, `model`, `base_url`;
  - `tools` are restricted to the safe subagent tool set; unknown/unsafe names
    are dropped, never granted;
  - per-role limits are clamped by the global policy ceilings;
  - `provider`/`model` overrides create a role-specific backend (same provider
    or OpenAI-compatible config) and fail closed if it cannot be initialized.

```json
"subagents": {
  "roles": {
    "researcher": { "max_turns": 4, "provider": "openai", "model": "gpt-4.1-mini" },
    "analyst": { "description": "Analyze a dataset", "tools": ["web_search", "data_analyze", "table"],
                 "instructions": "Use data_analyze and report concrete numbers." }
  }
}
```

- Background/resumable runs (`/subagents ...`):
  - `start <role> | <task>` launches a tracked worker; state is saved under
    `run/subagent_jobs/<run_id>.json` and checkpointed after each model/tool step.
  - `jobs` lists runs; `status <run_id>` shows result/error.
  - `steer <run_id> | <text>` queues a steering update delivered between turns.
  - `cancel <run_id>` requests cooperative cancellation.
  - `resume <run_id>` (or `resume pending`) continues from the saved message and
    tool-call state; the API server also resumes pending jobs on startup.
  - API: `GET /api/v1/subagents` includes roles, recent runs, counts and jobs.
    Commands are available through `/api/v1/command` as `/subagents ...`.

## 3. Remote execution

Declare named machines under `security.machines` and optionally select a
default in `security.sandbox.machine` (or `backend: "machine:<name>"`).

```json
"security": {
  "network": { "mode": "allowlist", "allow": ["localhost", "sandbox.example"] },
  "sandbox": { "mode": "auto", "backend": "docker", "machine": "" },
  "machines": {
    "home-server": { "backend": "ssh", "host": "192.168.1.50", "user": "me",
                     "port": 22, "identity_file": "~/.ssh/id_ed25519",
                     "workspace": "/home/me/project", "description": "Home lab" },
    "docker-profile": { "backend": "docker", "image": "python:3.12-slim",
                        "network": "none", "memory": "256m" },
    "cloud-sandbox": { "backend": "serverless",
                       "url": "https://sandbox.example/run",
                       "token": "…", "workspace": "my-project",
                       "timeout_seconds": 120, "max_wait_seconds": 180,
                       "cleanup_url": "https://sandbox.example/cleanup" }
  }
}
```

- New `machines` tool: `list`, `info <name>`, `doctor [name]`,
  `run <name> | <command>`, `sandbox`, `help` (also `/machines ...` in CLI/API/TUI).
  Classified `dangerous` → approval required.
- SSH uses the local `ssh` client with `BatchMode=yes`, `ConnectTimeout=10`,
  `StrictHostKeyChecking=accept-new`, `-p`, optional `-i`, and an argv-only
  subprocess (no local shell). `remote_dir` is safely quoted.
- Only names declared in config can be targeted — arbitrary hosts cannot be
  passed to the tool.
- `run_sandboxed()` routes to the named SSH machine when configured; docker
  profiles merge image/network/memory/cpus/pids/user/pull into the existing
  Docker sandbox (fail-closed default stays intact).

### Execution-backend SDK + serverless HTTP sandbox

`grid_core/execution/` defines the common backend contract:
`ExecutionBackend.run(job)` (plus an optional cancel token),
`stream(job)` (ordered `started`/`status`/`completed|error` events),
`cancel(job_id)`, `job_status(job_id)`, secret-free `status()` and `cleanup()`.
`ExecutionJob` carries command/workspace/timeout/kind/job id and
`ExecutionResult` carries `ok`/`exit_code`/`stdout`/`stderr`/timeout/cancel
flags. Built-in backends are registered in-process via `register_execution_backend`
/ discovered through `get_execution_backend`/`execution_backend_names`:
`host` (explicit host mode), `docker`, `ssh` and `serverless`. The schema is
exposed as `execution_backends` on `GET /api/v1/security`.

The **serverless backend** is an optional HTTP sandbox endpoint (deploy the
small JSON protocol yourself on AWS Lambda Function URL, Google Cloud Run,
Modal, Fly Machines or any container; GRID never provisions, bundles or
auto-deploys it). Select it with `security.sandbox.mode: "serverless"` and
`security.sandbox.machine: "cloud-sandbox"` (or `backend: "serverless:cloud-sandbox"`).
The endpoint must be `https://` (plain `http://` is allowed only on loopback),
requires a write-only `token` for non-loopback hosts (optional `auth_header`,
default `Authorization`, and `auth_scheme`, default `Bearer`; `api_key` is an
alias for `token`), and its host must be listed in `security.network.allow` —
outbound calls go through `safe_request`, so allowlist, DNS pinning and
metadata-address blocking still apply before dispatch, and the normal
permission/approval gate still runs first (including `machines run`).

Protocol (POST JSON): `{"action":"run","job_id":"…","command":"…",
"workspace":"…","timeout_seconds":30,"kind":"shell"}`. A synchronous reply is
`{"ok":true,"exit_code":0,"stdout":"…","stderr":"…"}`. An async reply (HTTP 202
or `accepted`/`queued`/`running`) returns `job_id`, optional `status_url` and
`cancel_url`; GRID polls with `{"action":"status","job_id":"…"}` (respecting
`poll_interval_seconds`, `max_wait_seconds`, cancel tokens and tool timeouts),
sends `{"action":"cancel","job_id":"…"}` on cancellation/timeout, and optionally
posts `{"action":"cleanup","workspace":"…"}` to `cleanup_url` from
`cleanup()`. Tokens, URL paths/queries and response errors are redacted from
status, events and errors. `ops audit` flags missing/unusable serverless
targets and endpoints blocked by `security.network`.

## 4. Learning loop + plugin catalog (human approval preserved)

- **Skill usage tracking** (`grid_core/skill_usage.py` → `refs/skill_usage.json`):
  every successful `skill_load`/`skill_read` increments counts; DNA application
  records `dna_applied`. `/jobs usage` shows counts; `/jobs suggest` lists
  informational refinement suggestions for frequently loaded or failing skills.
- **Auto-drafted DNA proposals** (`grid_core/dna_drafts.py` → `refs/dna/drafts/`):
  - repeated complete capability gaps (same task, `dna.draft_threshold` default
    2) create a staged **procedure-only** draft (`SKILL.md` + `manifest.json`)
    and notify the DNA room;
  - long multi-tool tasks (`dna.auto_draft` + `dna.draft_after_tools` default 4)
    create a draft workflow from the observed tool chain (orchestrator hook);
  - drafts are `pending_review` and **never auto-applied**. Humans review and
    approve with `dna_cli.py drafts | draft --id <id> | draft-approve --id <id>
    [--approver user] | draft-reject --id <id> --notes "…"` or the API routes
    `GET /api/v1/dna/drafts`, `GET /api/v1/dna/drafts/<id>`,
    `POST /api/v1/dna/drafts/<id>/approve|reject`;
  - approval runs the same `validate_package → apply_package → verify_applied →
    write_genome` pipeline (re-validation, hash verification, genome record).
- **Plugin/skill catalog** (`catalog` tool, `/catalog ...`):
  - `list [query]`, `info <id>`, `installed`, `import <id>`, `help`;
  - bundled entries for GRID's video/last30days/CLI-Anything/Claude-BugHunter/
    Superpowers packs plus optional pinned importable skills
    (`superpowers-using-git-worktrees`, `superpowers-using-superpowers`,
    `bughunter-hunt-csrf`);
  - reference-only entries are listed with license notes but refused on import
    (AGPL-3.0 `worldmonitor`, ELv2 `context-mode`, unlicensed `anthropics-skills`,
    runtime evaluation `magnitude`);
  - import clones only `https://github.com` sources at the pinned commit into a
    temp dir, verifies commit equality, checks declared license files contain
    permissive MIT/Apache/CC-BY markers, rejects symlinks/too many files,
    validates `SKILL.md` with GRID's Agent Skills validator, and copies to
    gitignored `skill_library/external/<name>/`. Scripts shipped with a skill
    are **never executed** and are reported for review. Tool is classified
    `external` (approval required).
  - **Local plugin catalog entries** (for example `grid-text-stats` from
    `examples/plugins/text-stats`): browsed via `GET /api/v1/plugins/catalog`
    or the Web Settings Plugins catalog, imported only from a local `local_path`
    inside the checkout with explicit confirmation (no remote plugin download),
    manifest-validated, hash-verified and installed disabled by default.
    Enabled tool plugins register in the agent deferred catalog as
    `plugin_<id>` (permission class `confirm`) and run only in the isolated
    pure-computation tool worker.

## 5. Ops hygiene

New `ops` tool (`/ops ...`) and standalone `python grid_ops.py`:

```powershell
python grid_ops.py audit            # security/config audit findings
python grid_ops.py audit --fix      # apply safe fixes and save config.json
python grid_ops.py storage          # refs/logs/run/archive usage vs budgets
python grid_ops.py briefing         # disk free space + budgets + largest files + trend
python grid_ops.py briefing --no-record --days 7 --json
python grid_ops.py briefing --path "C:\Users\me\Downloads"   # optional focus folder
python grid_ops.py prune            # dry run (list what could be archived)
python grid_ops.py prune --apply    # archive to run/archive/ and remove
python grid_ops.py diagnostics [--output logs/diag.zip]
```

Also available as `/security doctor [--fix]`, `/security storage`,
`/security briefing [options]`, `/security prune`, `/security diagnostics [path]`
(classic CLI + host API) and subcommand metadata in TUI/Web. `ops briefing`
never moves or deletes files; by default it records a small snapshot in
`run/storage_history.json` (protected from prune) so the next briefing can show
growth/shrinkage over the last 7 days. Use `--no-record` for a purely read-only
report or `--json` for automation/scheduled briefings.

- **Security audit** checks: open network allowlist, catch-all wildcard
  (`*`, `0.0.0.0/0`, …), unknown network mode, host sandbox mode, Docker absent
  with auto sandbox, broad permission modes (`auto`/`life`), API bound beyond
  loopback, insecure web cookies (info), Telegram/WhatsApp/Matrix/Slack/Discord
  missing allowlists, invalid configured machines, POSIX config file readable
  by other users. `--fix` applies only safe fixes: close open network → allowlist
  (restoring safe defaults if empty), remove catch-all wildcards, reset host
  sandbox to Docker/auto.
- **Storage retention** (`config.json "storage"`): budgets `refs_mb` 500,
  `logs_mb` 100, `run_mb` 100, `archive_mb` 500, `prune_min_age_hours` 24,
  `audit_tail_lines` 200. Prune selects oldest eligible files over budget,
  writes a zip into `run/archive/` first, then deletes originals, and drops old
  archives over the archive budget. Protected paths are never touched:
  `refs/dna`, `refs/life`, `refs/rea`, `refs/uploads`, `refs/last30days`,
  transcript/user-model/nudge/skill-usage state, `run/subagent_jobs`,
  `run/schedules.json`, `run/storage_history.json`, tokens, canvas/threads and
  updates.
- **Storage briefing** (`ops briefing` / `storage_briefing` in
  `grid_core/ops.py`): combines budget usage with device total/used/free space,
  largest managed files, optional `--path` focus-folder scan (bounded, symlinks
  skipped) and a 7-day trend from `run/storage_history.json` snapshots
  (`--days N` changes the window). It is read-only except for the small history
  snapshot, which `--no-record` disables; cleanup remains an explicit
  `ops prune` approval.
- **Diagnostics bundle**: zip with `summary.json` (version, Python/platform,
  tool/skill counts, storage stats, security findings, gateway channel
  enabled/configured flags, subagent job summaries), `config.redacted.json`
  (keys matching token/secret/password/api_key/webhook_url/url/authorization
  redacted), `audit.tail.jsonl` (already redacted audit log tail) and
  `subagent_jobs.json`. Never includes `refs/` contents or raw config secrets.
