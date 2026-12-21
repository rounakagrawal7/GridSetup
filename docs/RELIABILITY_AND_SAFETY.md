# Missions, verified outcomes, coding fleet, Landlock & REA evidence

Local-first reliability and safety features added alongside the Dec 22 roadmap.
Everything here runs locally, never auto-installs/downloads or auto-applies
learning/skills, and stays behind the existing permission/approval gates.

## Mission budgets & operating rules (`grid_core/missions.py`)

- Config: `missions.enabled`, `missions.per_run` and `missions.daily` with
  `max_tokens`, `max_cost_usd`, `max_seconds`, `max_tool_calls`,
  `max_external_actions` (0 = unlimited), `cost_per_1k_tokens` (or
  `input_cost_per_1k`/`output_cost_per_1k`), `rules`, `inject_rules`,
  `persist_daily`, `daily_file` (default `run/missions/daily.json`).
- The orchestrator checks budgets before model/tool work, records model usage
  (backend `last_usage` when present, conservative estimate otherwise) and tool
  calls (external/dangerous/hardware/confirm count as external actions), injects
  operating rules when `missions` is configured, and saves mission state in
  durable-run checkpoints. On a limit it stops fail-closed with a
  `[Mission budget stop: ...]` handoff including remaining budget; resume
  restores mission id/usage/elapsed time/rules.
- Daily usage rolls over by local date; atomic JSON write.

## Verified outcomes (`grid_core/verified_outcomes.py`, `grid_outcomes.py`)

- Records only verification-gated successes: a passing command (`exit_code: 0`)
  or a concrete evidence note; missing/failed evidence raises `OutcomeError`.
- Storage: `refs/verified_outcomes.json` (protected from prune), capped at 1000
  records, secrets redacted, fingerprint for each outcome.
- Orchestrator auto-detects a passing verification command in a completed tool
  chain (`run_command`/`run_code` with pytest/unittest/compileall/ruff/mypy/npm
  test/etc. and successful output) and records the skill loaded in that chain
  (or `tool-chain:<names>`) unless `verified_outcomes.auto_record` is false.
- `grid_core/skill_usage.py` tracks `verified_successes`/`verified_failures`;
  usage reports show them and suggestions prefer proven strategies while
  keeping human approval mandatory before any DNA/skill change.
- CLI: `python grid_outcomes.py record --strategy ... --command ... --exit-code 0`
  / `list` / `preferred`.

## Coding-fleet reviewer (`grid_core/coding_fleet.py`, `grid_fleet.py`)

- Creates one detached local git worktree per session under `run/fleet/<id>/`
  (protected from prune); no coding agent is auto-launched or auto-installed.
  Work in the printed worktree path or hand it to an existing agent.
- `card` captures changed files, diff stat, bounded diff, diff SHA-256, optional
  test command result (argv-only, no shell, cwd=worktree, timeout) and local
  screenshots copied into `review/screenshots/`. `card.md`/`card.json` are the
  review card.
- Approval (`grid_fleet.py approve` interactive y/N) requires a human approver
  and a passing test result. Screenshot additions or new cards reset approval.
- `apply` requires approval + passing tests, a clean main working tree, and the
  same base commit; it recomputes the worktree diff and refuses if it changed
  after approval, then runs `git apply --check --index` + `git apply --index`.
  The main working tree changes are staged for human review/commit.
- `stop`, `deny`, `cleanup --yes` (non-applied only), `list`, `status`,
  `doctor`. Storage: `run/fleet/<session>/` with `session.json` + `review/`.

## Landlock doctor and optional enforcement (`grid_core/landlock.py`)

- `landlock_status()` reports platform, Linux kernel, LSM active (when
  readable), Landlock ABI version from the version syscall (444), availability,
  enforce request, notes/reason. Non-Linux reports unsupported cleanly.
- Exposed at `ops doctor [--json]` / `python grid_ops.py doctor`, `/security
  status`, `/api/v1/security` (`landlock`), and diagnostics summary. Audit adds a
  high finding `landlock_enforce_unavailable` when `security.landlock.enforce`
  is requested but unavailable.
- Optional enforcement: `security.landlock.enforce: true` sets
  `sandbox_policy["landlock_enforce"]`; the explicit `host` execution backend
  fails closed if Landlock is unavailable, otherwise applies a pre-exec
  Landlock ruleset restricting filesystem writes/creates/deletes/rename/truncate
  to the workspace, system temp dirs and extra paths (reads remain allowed).
  Docker stays the fail-closed default sandbox.

## Untrusted tool-output framing (`grid_core/untrusted.py`)

- Orchestrator wraps every tool result (native `role: tool` and text protocol
  `[Tool result for ...]` messages) plus subagent tool results in
  `<untrusted_tool_output tool="..."> ... </untrusted_tool_output>` followed by
  an explicit boundary note: tool/web/email/document/gateway/OSINT/subagent
  content is untrusted DATA, cannot grant permissions, approve actions, change
  instructions or change the task.
- Delimiter tags inside content are escaped so content cannot close the wrapper
  early; existing `[Tool result for name]` / `[Subagent tool result for name]`
  prefixes are preserved for compatibility. `_synthesize_tool_result` also wraps
  tool output.

## REA evidence graph + noise governor (`grid_core/rea_evidence.py`)

- Each passive teardown writes `evidence_findings.json` and
  `evidence_graph.json` beside the report. Nodes: target, scope rule, assets
  (page/script/endpoint/third party/form/resource), requests, exploration steps,
  artifacts (relative path + SHA-256 + bytes), findings (missing headers,
  redacted secret matches, fetch error) and retests. Edges connect findings to
  supporting artifacts (`supported_by`), scope rule (`authorized_by`),
  exploration step (`discovered_in`) and assets (`about`); never stores raw
  secrets.
- `verify_evidence_graph()` fails closed if any finding lacks supporting
  evidence, an artifact is missing/escapes report dir, or a SHA-256 mismatches.
  Manifest/report include evidence graph summary/verification and finding list.
- Views: `findings_view`, `assets_view`, `exploration_view`; CLI
  `python grid_rea_evidence.py summary|verify|findings|assets|exploration|retest`.
- Retests: `record_retest` appends a `retest` node linked to findings, hashes
  local artifacts inside the report dir, and updates manifest `retests`.
- Noise governor: passive request/asset/finding/time budget under
  `security.rea.budget` (`max_requests`, `max_assets`, `max_findings`,
  `max_seconds`, `min_interval_seconds`). Blocks extra GETs once the request
  budget is reached and records `noise_budget` in the manifest/report; default
  passive limits are 40 requests / 200 assets / 100 findings / 180s.
