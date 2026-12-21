# GRID Pilot Mode — Security Review and Threat Model

**Status:** implemented in `grid_core/pilot.py`, `grid_pilot.py`,
`grid_pilot_mcp.py`, `grid_core/api_pilot.py`, agent tool `pilot` and skill
`pilot-mode`.

## Scope

Pilot Mode is a narrow, approval-first local desktop helper. Supported actions:
`observe`, `focus_window`, `type_text`, `press_keys` (small allowlist), `click`,
`wait`, and `screenshot` with local redaction. It is not an unattended computer
use agent, browser automation framework, or credential-filling tool. The local
desktop driver is Windows-only, opt-in and disabled by default (`pilot.driver =
"none"`). All other platforms get dry-run planning and approval workflow only.

## Assets and trust boundaries

| Asset | Boundary / control |
|---|---|
| Desktop input (keyboard/mouse/focus) | Only the human-approved live path with an explicit approved action; local driver refuses when blocked window active. |
| Credentials/PII | Credential-like values/fields refused at plan time; emails/phones/cards/SSN/tokens redacted in previews, status, audit, tool/MCP output and OCR-redacted screenshots. |
| Approval integrity | Approve/deny are human-only surfaces (interactive CLI or authenticated host API); agent tool and MCP endpoint cannot approve. Non-human approver names rejected. |
| Execution state | Per-session JSON with atomic writes; append-only redacted audit JSONL; state machine rejects unapproved/cancelled/stopped/paused execution. |
| Local files | Sessions under `run/pilot/` (protected from `ops prune`), TTL default 7 days, explicit cleanup; API/MCP bind/run locally. |
| Local MCP endpoint | `grid_pilot_mcp.py` exposes only `pilot_status`, `pilot_preview`, `pilot_request_approval`. No approve/run/undo/resume tools exist; unknown tool calls are refused. |
| Cloud / network | No cloud calls, no remote screenshots, no model downloads, no auto-install. Local Ollama/Whisper remain separate opt-in local tools. |

## Threat model and mitigations

1. **Prompt-injected model tries to self-approve or execute.**
   - Occurs if screen/document text or a malicious plugin tells the model to
     call approval/execution. The `pilot` tool omits approve/deny/resume/undo
     entirely; `approve()` rejects non-human approver labels; live sessions
     cannot be created by the agent tool; MCP server exposes no approve/run
     tool. `run` refuses anything not already human-approved.
2. **Accidental or coerced high-impact action (send/submit/delete/pay).**
   - Plan-time keyword detection and `requires_countdown` put the approval into
     a 3-second cancel window (`execute_after`). `run` before the deadline
     refuses and reports remaining seconds; `cancel`/`stop` aborts; `pause`
     blocks execution; per-action and per-sequence approvals both supported.
3. **Credential exfiltration or entry.**
   - `type_text` rejects credential-like text (password/token patterns,
     SSN/card numbers) and credential field names; emails/phones are redacted in
     previews, public status, tool/MCP output, audit logs and OCR-matched
     screenshot boxes. Blocked app titles (password managers, keychain,
     authenticator, banking) cannot be focused, typed/clicked into, or captured.
4. **PII leakage via screenshot or logs.**
   - Screenshots require approval; are saved only under the session's local
     artifacts folder; black boxes are applied for `redact_regions` and OCR text
     boxes matching PII/credential patterns when local OCR is available; tool
     output returns metadata, not raw OCR text. Audit and public views pass
     through `redact_pilot` before writing/returning.
5. **Replay or stale approval.**
   - Approvals are bound to action IDs in the session and pending status;
     approved/countdown actions can be cancelled/stopped; executed actions are
     not re-executed; `approve` requires `status == requested`; no action can be
     added to an existing session. Expired sessions are subject to TTL cleanup.
6. **Race/double execution or stop mid-sequence.**
   - Engine uses an `RLock` around transitions; `run_pending` re-checks session
     state and only executes actions in order with active approved/due state;
     after any driver failure the session pauses itself (`halted_reason`) and
     the sequence stops. Stop cancels all active approvals/countdowns.
7. **Blocked-window bypass via focus/typing/click/screenshot.**
   - `focus_window` rejects blocklisted targets at plan time and runtime; the
     local driver checks the active window title before type/click/screenshot and
     refuses if it matches blocked apps. Title matching is conservative
     substring checking; users can add more blocked app names in config.
8. **Dangerous keys/clicks or huge input.**
   - `press_keys` uses a small allowlist (no shell launcher, no arbitrary
     chords); clicks bounded to screen coordinates; type text capped at 2000
     chars; wait 0.1-30s; screenshots bounded regions; plan max 25 actions.
9. **Audit tampering or local disclosure.**
   - Audit is local append-only JSONL with redaction; session files/audit are
     user-local with 0600 permissions where supported. Residual risk: a local
     user with filesystem access can edit local files; macOS/Linux encryption or
     OS account security is outside GRID's boundary.
10. **Driver/platform risk.**
    - Local driver uses Windows `user32` input/focus APIs; no network/shell/file
      deletion. It is unavailable on non-Windows. Untrusted plugins/scripts
      cannot enable it; config `pilot.driver` or explicit CLI/API choice is
      required. Users should supervise live sessions and keep Stop accessible.
11. **MCP API abuse by another local process.**
    - MCP endpoint only previews/requests/status; cannot execute or approve.
      Host API requires the existing bearer-token auth; loopback by default;
      responses redacted. A local process with the host API token is already
      inside the trusted local operator boundary.
12. **History retention.**
    - Default TTL 7 days (`pilot.retention_days`); sessions store `expires_at`.
      `grid_pilot.py cleanup --yes` removes expired sessions. No automatic
      deletion of active sessions; audit/session storage is protected from
      `ops prune`.

## Approval UX rules

- Default plan mode is dry-run; preview and simulated run do not call any
  driver.
- Human approve prints the redacted summary and requires typing `y`/`yes` in
  the terminal; declining leaves the request pending/unexecuted.
- Sensitive actions show a 3-second cancel countdown after approval and print
  the exact cancel command.
- Stop is immediate and terminal; create a new session to try again.
- Undo is human-only and best-effort per driver capability; failures are
  reported and audited.

## Known residual risks / limitations

- No screen-level DLP beyond configured regions and optional local OCR redaction;
  if local OCR (`pytesseract`) is not installed, visual PII in screenshots is not
  auto-detected (the screenshot remains local and is not returned to the model
  by Pilot output).
- Local driver matching is title-based; a malicious app could rename itself.
  Use allowlisted workflows and supervise live sessions.
- Undo after `type_text` assumes the target app supports Ctrl+Z; click/press
  actions generally have no undo.
- Windows only for live desktop control; other platforms are dry-run/workflow
  only in this version.

## Verification

`tests/test_pilot.py` covers redaction/credential refusal, blocked apps, dry-run
no-driver behavior, per-action/sequence approvals, 3-second countdown
enforcement/cancel, pause/resume/stop, undo, failure halt, audit redaction,
human-only tool restrictions, API endpoints, MCP fail-closed tools, TTL cleanup
and skill/docs checks.
