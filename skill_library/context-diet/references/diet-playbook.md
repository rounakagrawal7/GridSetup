# Context Diet Playbook

Use this reference when deciding what to keep, move, merge or archive. The aim
is signal density: every always-on line should change agent behavior or protect
the user.

## Context surfaces

| Surface | Where it lives | When it costs tokens |
|---|---|---|
| Always-on instructions | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `opencode.jsonc` | Every turn/session |
| Project overview | `README.md`, `DESIGN.md`, `docs/*.md` | When attached or read |
| Skills | `skill_library/*/SKILL.md`, `skills/*/SKILL.md` | Full body only after `skill_load` |
| Skill references | `references/*.md`, scripts | Only when `skill_read` loads them |
| Conversation | chat history, tool results, memory | Every model call until compacted |

## Rough budget targets

These are planning heuristics for a normal coding/ops session, not hard model
limits:

- Always-on project instructions: **under ~2,000 tokens** (~8 KB) total.
- Single `SKILL.md`: **under ~2,500 tokens** (~10 KB) and usually under 300
  lines; split deeper material into `references/` with a short index.
- One reference file: keep it topic-scoped; if it exceeds ~500 lines, split by
  question a reader would ask.
- Context meter: if steady-state chat context is mostly old tool output or
  repeated summaries, compact or start a fresh thread.

## Triage patterns

**Move detail out.** Keep the decision rule and the pointer in the main file.
Move examples, long lists, formats and edge cases to
`references/<specific-topic>.md`. This preserves knowledge while letting the
agent load it only when needed.

**Merge duplicates.** Prefer one canonical source (for example, one status or
procedure doc) and turn other copies into a short link. Before merging, verify
the copies say the same thing; drift is a bug to surface, not silently fix.

**Archive history.** Dated status paragraphs, release notes and old checklists
belong in `CHANGELOG.md` or `docs/archive/`. Keep the current state at the top.

**Trim overlarge examples.** Keep one minimal example that teaches the format
or trap; drop decorative output, repeated boilerplate and outdated screenshots.
Never trim a test vector or security warning if it prevents a real failure.

**Curate reference sets.** A skill folder full of unused references still costs
maintenance and search noise. Keep references that support the skill's stated
tasks; mark optional packs clearly. Do not delete a referenced file without
updating links and frontmatter.

**Conversation diet.** Summarize decisions, open tasks, constraints and exact
paths into a compact checkpoint. Keep the latest tool evidence needed for the
next step, offload large outputs to refs, and start a fresh thread when the old
history is only background. Preserve pending approvals and unfinished work.

## Diet plan template

```markdown
## Context snapshot
- Files scanned: N
- Estimated tokens: ~T (before) -> ~T2 (target)
- Largest contributors: path (~tokens), ...

## Actions
1. [Move] path/a.md lines ... -> references/topic.md; keep index (~saved tokens)
   Verify: links resolve; relevant tests pass.
2. [Merge] repeated rule in a.md and b.md -> canonical section in a.md.
3. [Archive] dated status in README.md -> CHANGELOG.md.
4. [Delete - needs approval] stale file X (why it is stale; user confirmed).
```

## Verification checklist

- Re-run `context_audit.py` with the same options and compare totals.
- Check links/pointers to moved files still resolve.
- Validate changed skills (`skill_cli.py validate`) and keep frontmatter valid.
- Run relevant tests and the secret scan if docs or config changed.
- Confirm no safety, approval, license or user requirement was dropped.
- State what was intentionally left alone (for example generated files).
