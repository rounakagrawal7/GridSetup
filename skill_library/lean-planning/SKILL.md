---
name: lean-planning
description: Turn a project, feature or change into a compact, testable plan before coding. Use when the user asks for a plan, project breakdown, phased implementation, scope/requirements clarification, or before starting multi-step work.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Procedure only; standard library and local file tools. Works with GRID goals, goal_contract and OpenCode/DNA handoffs.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Lean Planning

Create a short plan that a single operator can execute and verify. Prefer one
useful page and a few vertical slices over a large document set.

## Use this skill when

- a request spans several files, sessions, tools or decisions;
- requirements, scope or acceptance criteria are unclear;
- the user asks for a project plan, phases, milestones or a pre-code spec;
- work needs approval/security gates or a handoff between sessions/agents.

Do not use it as an excuse to delay a small reversible fix. If the task is
small and clear, state the acceptance check and do it. Do not write code while
planning.

## Procedure

1. **Inspect before asking.** Read the current workspace, relevant docs, tests,
   config and existing goals/plans with local tools (`list_directory`,
   `file_search`, `read_file`, `skill_read`). Do not ask questions the repo or
   conversation already answers.
2. **Run compact discovery.** Ask at most 3-5 high-impact questions, one batch.
   Capture:
   - the outcome in one sentence and the user who benefits;
   - hard constraints (platform, compatibility, latency, privacy, budget,
     dependencies, deadlines);
   - what is explicitly out of scope;
   - what evidence proves success.
   Mark unknowns as `[NEEDS CLARIFICATION: question]` and non-critical defaults
   as `[ASSUMPTION: statement]`. Never silently guess a critical unknown.
   If acceptance criteria are vague, apply the `goal_contract` skill first.
3. **Write the scope contract.** Keep it to 5-8 bullets: goal, in scope,
   out of scope, allowed changes, constraints, success criteria and verification
   source. For destructive, external, secret or permission-sensitive work, name
   the required approval/stop condition explicitly.
4. **Slice into 2-5 phases.** Each phase must deliver a testable outcome, not
   just an activity. Use one phase at a time and keep the MVP first.
   For each phase include:
   - **Outcome:** what will be true when the phase is done;
   - **Tasks:** `T1`, `T2`, ... with target files/areas;
   - **Verify:** exact command/test/manual observation;
   - **Gate/rollback:** approvals needed, backup/rollback or stop condition;
   - **Checkpoint:** commit/demo/decision before moving on.
5. **Add a security and risk gate.** Check permissions/risk class, secrets/PII,
   network/external effects, dependency installs, data migration/backup and
   rollback. Unattended or irreversible steps need explicit approval; keep
   existing fail-closed defaults.
   **UI/design gate:** if the plan changes screens, components, copy or motion
   and the direction is not already exact, read `DESIGN.md` and include a
   2-3 variant Design Review phase using the `design-review` skill
   (`grid_design_review.py`) before implementation; implement only the
   approved `decision.json` variant.
6. **Define change control.** If work is discovered outside the scope
   contract, record `CR-1: change — reason — impact`, do not implement it, and
   ask for approval before changing scope or plan.
7. **Confirm, then execute phase by phase.** Present the plan and ask the user
   to confirm or adjust it. Do not start phase 1 until they agree (unless they
   explicitly asked you to plan and execute in one go). After each phase report
   what passed, evidence, open risks and the next action. Save the plan to a
   file only if the user wants a persistent artifact; propose
   `refs/plans/<slug>.md` or the repository's docs folder.
8. **Offer persistence only when useful.** For a long-running personal goal,
   suggest adding a concise goal with `/life goal add ...` and keep the plan as
   the execution checklist. Do not create Life goals, DNA proposals or schedule
   changes without approval.

## Output format

Use `references/plan-template.md` as the compact skeleton. Keep the chat/plan
under roughly one page plus phase checklists; link to existing docs instead of
duplicating them.

## Rules and limits

- One plan, not a 14-document package. Add detail only where a decision needs
  it.
- Every phase needs an observable verification step and a clear stop condition.
- Do not promise effort estimates as facts; use relative size (S/M/L) only when
  helpful.
- Do not turn assumptions into requirements without the user's confirmation.
- Do not copy code, templates or prose from third-party planning skills.
- If new evidence invalidates the plan, stop, update the plan and ask before
  continuing out-of-scope work.
