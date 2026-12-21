---
name: pilot-mode
description: Use GRID's approval-first local desktop Pilot Mode safely - draft redacted plans, dry-run previews, request explicit per-action or per-sequence human approval, respect 3-second cancel countdowns, pause/stop immediately, and undo where supported. Use when proposing or explaining local desktop UI automation, form filling or screenshot-based assistance.
license: MIT
compatibility: GRID v3+ with the pilot tool and grid_pilot.py. Optional local Windows desktop driver; loopback-only MCP endpoint; no cloud or auto-install.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Pilot Mode

Pilot Mode is a narrow, approval-first local desktop loop. It exists so GRID can
help with small desktop tasks (observe the active app, focus an allowed window,
fill a form, wait, take a redacted screenshot) without autonomous control of the
machine. The default is **dry-run**; a human approves every action or sequence
from the local CLI or authenticated host API before anything touches the
desktop.

## Use this skill when

- the user asks for bounded desktop assistance or to explain a screenshot/workflow;
- a task needs to focus one named app/window, type non-sensitive text, press
  basic keys, click a point, wait or capture a locally redacted screenshot;
- you need to explain the Pilot approval/cancel/stop/audit model.

Do not use it for unattended automation, password entry, payment confirmation,
bulk messaging, deleting files, or controlling security/credential apps.

## Safety model (non-negotiable)

1. **Dry-run first.** The agent-facing `pilot` tool can create only dry-run
   sessions (`pilot plan ...`). Live sessions are created only by the human CLI
   (`python grid_pilot.py plan ... --live --driver local`) or authenticated host
   API. Always preview before requesting approval.
2. **Per-action or per-sequence human approval.** Use `pilot request` to create
   a pending request. Only a human can approve or deny it via `grid_pilot.py` or
   the host API. Never claim something is approved unless status shows
   `approved`/`countdown`/`executed` from a real human action.
3. **3-second cancel countdown.** Actions whose description/params mention
   send, submit, publish, delete, pay, buy, transfer, confirm, share, overwrite,
   close, etc. (or are explicitly marked `requires_countdown`) enter a 3-second
   cancel window after approval. `pilot run` before the window ends refuses and
   reports remaining seconds; `cancel`/`stop` aborts before execution. Never try
   to bypass or shorten the window.
4. **Global controls.** `pilot stop <session>` immediately cancels pending,
   approved and counting-down actions and makes the session terminal. `pause`
   blocks execution; `resume` is human-only. Offer Stop whenever a live sequence
   is running or the user seems uncertain.
5. **Credentials and PII.** Never ask the user to put passwords, API keys,
   tokens, PINs, CVV, SSN, card numbers or recovery codes into a Pilot plan:
   Pilot refuses credential-like values and credential fields. Emails, phone
   numbers, long digit strings and secrets are redacted in previews, status,
   tool/MCP output and audit logs. Type secrets manually yourself.
6. **Blocked apps.** Password managers, credential UIs, keychain/authenticator
   apps and bank titles are blocklisted; `focus_window` refuses them and the
   local driver refuses to type/click/capture while a blocked window is active.
7. **Screenshots stay local and redacted.** Capture only when requested;
   specify `redact_regions` for known private areas, and keep the saved local
   artifact under `run/pilot/<session>/artifacts/`. Do not upload screenshots or
   send them to cloud models. Use local Ollama/Whisper options if the user
   wants local analysis.
8. **Undo is best-effort and human-only.** For supported actions (for example
   `type_text` via Ctrl+Z, screenshot artifact removal, refocusing a previous
   window), the human can run `grid_pilot.py undo <session>`. Report honestly if
   undo is unavailable or fails.
9. **Local-only, audited, no auto-install.** No desktop driver or model is
   installed automatically; the local Windows driver is opt-in. Every preview,
   request, approval, countdown, cancel, pause, stop, execution and undo is
   appended to the session's redacted `audit.jsonl`. Sessions expire after the
   configured TTL (default 7 days); expired history is only removed by explicit
   cleanup.

## Workflow

1. Clarify the exact single desktop goal and stop condition. Keep plans small
   (usually 2-6 actions, max 25). Prefer `observe`/`wait`/`type_text` on a single
   allowed window; avoid coordinates unless necessary.
2. Create a dry-run plan with the `pilot` tool:
   `pilot plan "<title>" | "<goal>" | [{"kind":"observe"},{"kind":"focus_window","params":{"title":"Notepad"}},{"kind":"type_text","params":{"text":"Quarterly notes"}}]`
3. Show `pilot preview <session-id>` and `pilot run <session-id>` (dry-run
   simulated result). Explain what live mode would do and that a human must
   approve.
4. If the user wants live execution, tell them to create/approve a live session
   in their terminal/UI:
   `python grid_pilot.py plan --title ... --actions plan.json --live --driver local`
   `python grid_pilot.py request <id> all --sequence`
   `python grid_pilot.py approve <id> <approval-id>` (interactive y/N)
   `python grid_pilot.py run <id>`
   Do not run CLI approve yourself or ask the user to approve inside chat text;
   approval must be a real human confirmation in the human surface.
5. For pending requests you may call `pilot request` and `pilot status`; when
   approved, `pilot run <id>` runs only the approved actions after the cancel
   window. Stop immediately if the user asks or something looks wrong.
6. Report the session id, redacted actions, approval id/status, what executed,
   whether undo is available and any skipped/waiting/failed action.

## Tool and endpoint surface

- Agent tool `pilot`: `help`, `plan` (dry-run only), `preview`, `status`,
  `list`, `request`, `run`, `pause`, `stop`, `cancel`, `cancel-action`.
  `approve`, `deny`, `resume`, `undo` are refused as human-only.
- Human CLI `python grid_pilot.py ...`: plan (including `--live --driver local`),
  approve/deny, cancel, pause/resume/stop, run, undo, cleanup, doctor.
- Host API (authenticated): `/api/v1/pilot/sessions` and
  `/api/v1/pilot/sessions/<id>/action` with action `preview|request|approve|deny|cancel|pause|resume|stop|run|undo`.
- Local MCP endpoint `grid_pilot_mcp.py`: exposes only `pilot_status`,
  `pilot_preview`, `pilot_request_approval`; it cannot approve or execute.

## Output rules

- Never invent approvals, execution results, screenshots or audit entries.
- Include warnings about countdown, blocked apps, driver availability and
  redactions. If something failed, state the exact error and that the session
  pauses itself on failure.
