# Lean plan template

```markdown
# Plan: <title>

**Outcome:** <one sentence describing the observable result>
**Who/why:** <user and reason>
**Scope:** <in scope> | **Out of scope:** <non-goals>
**Constraints:** <platform, privacy, compatibility, budget, deadlines>
**Approval/risk:** <required approvals, secrets/PII, destructive/external steps>

## Open questions and assumptions

- [NEEDS CLARIFICATION: <critical unknown>]
- [ASSUMPTION: <non-critical default — confirm or correct>]

## Acceptance and verification

- [ ] <binary acceptance criterion> — evidence: <test/command/observation>
- [ ] <edge/negative check> — evidence: <...>
- Verification command/check: `<command or check>`

## Phases

### Phase 1 — <testable outcome>
- **Tasks:** T1 <task/files>, T2 <task/files>
- **Verify:** `<exact check>`
- **Gate/rollback:** <approval, backup, stop condition, or none>
- **Checkpoint:** <demo/commit/decision>

### Phase 2 — <testable outcome>
...

## Change control

- CR-1: <change> — <reason/impact> — **pending approval**

## Evidence log

| Phase | Check | Result | Notes |
|---|---|---|---|
| 1 | <check> | pass/fail/blocked | <evidence path or summary> |
```

Keep the plan concise: remove sections that do not apply, but keep the
approval/risk line, acceptance criteria and per-phase verification. A plan is
ready when a different operator could execute phase 1 and know whether it
passed without asking what "done" means.
