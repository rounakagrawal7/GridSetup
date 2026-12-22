---
name: context-diet
description: Audit agent and project context for bloat, duplication and oversized prompt/instruction/reference files, then propose and safely apply a trim plan that lowers token cost without losing requirements. Use when prompts feel noisy or slow, sessions cost too many tokens, instruction files keep growing, or before a long agent run.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. The bundled audit script uses only the Python standard library; it is read-only and never deletes, edits or uploads files.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Context Diet

Keep the context an agent reads small, current and non-redundant. The goal is
not to delete knowledge: keep the durable instructions, move long detail into
on-demand references, merge duplicates into one canonical file and remove stale
or unused text only with the user's approval.

## Use this skill when

- instruction or prompt files (`AGENTS.md`, `CLAUDE.md`, `README.md`,
  `DESIGN.md`, `.cursorrules`, `opencode.jsonc`) keep growing;
- skills carry huge `SKILL.md` files or overlapping reference sets;
- a long project or conversation is slow, expensive or ignores instructions
  because too much context competes for attention;
- the user asks for a context audit, token diet, prompt cleanup or repo context
  tidy-up.

Do not use it to remove security, approval, license or provenance rules, to
silently rewrite user-authored requirements, or to delete files without
approval.

## Procedure

1. **Scope the audit.** Confirm what the user counts as context: always-on
   instructions, skills, docs, conversation history or a specific folder. For a
   normal project audit, run the bundled read-only script from the project root:
   `python skill_library/context-diet/scripts/context_audit.py . --json`.
   If the script path is unavailable, read it with `skill_read` and run the
   same checks manually (`list_directory`, `file_search`, `read_file`).
   The script skips `.env`, credentials, `third_party/`, `external/`, caches
   and build folders; never paste secrets into the report.
2. **Read the measurements.** Note total files, estimated tokens
   (~4 chars per token as a rough planning number), largest files, duplicated
   lines across files, skill `SKILL.md` sizes and reference counts. Treat the
   estimate as a comparison metric, not exact billing.
3. **Classify every candidate.** Read `references/diet-playbook.md`. Put each
   item into one bucket:
   - **Keep:** short, current, high-value rules and acceptance criteria.
   - **Move:** long examples, migration notes, catalogs and tutorials belong
     in a focused `references/<topic>.md` loaded on demand, with a one-line
     pointer in the main file.
   - **Merge:** repeated facts/rules across files should live in one canonical
     place; other files link instead of copying.
   - **Archive:** history belongs in `CHANGELOG.md`, `docs/archive/` or commit
     history, not in the always-on prompt.
   - **Delete (approval required):** only stale, contradicted or unused text
     that the user agrees to remove.
4. **Check for conflicts before cutting.** Compare duplicates for drift. If two
   copies disagree, do not pick one silently: surface the conflict, ask which
   is authoritative, then merge. Never trim safety, permission, approval,
   license, provenance or test instructions.
5. **Write a compact diet plan.** Use 3-8 ordered actions with target files,
   expected token/line savings and a verification step. Prefer reversible,
   scoped edits: split files, replace duplicated prose with links, shorten
   examples, move status detail to `CHANGELOG.md`, trim reference sets to the
   topics actually used. Keep exact file paths so the user can review the plan.
6. **Get approval, then apply incrementally.** Do not delete or overwrite
   requirements without explicit approval. Apply one action at a time with
   normal edit tools, preserving links and frontmatter. When splitting a file,
   keep a short index of where each detail moved. Never mass-delete skills or
   reference files based only on an audit heuristic.
7. **Re-audit and verify.** Run the script again with the same flags and compare
   before/after totals. Run the project's docs/link/tests checks that apply. For
   this repository, at minimum run any changed-skill validation plus
   `python -m unittest` on relevant tests and the secret scan when files
   changed. Report before/after counts, the concrete savings and anything left
   intentionally untouched.
8. **Handle conversation context separately.** If the user means chat history,
   not files: summarize decisions/open work into a compact checkpoint, keep
   only the latest relevant tool outputs, offload large outputs to refs and
   start a fresh thread or use `/compact`. Do not discard unresolved approvals,
   file paths or user constraints. Prefer grouping related long sessions over
   repeatedly pasting the same explanation.

## Output format

Return:

- **Snapshot:** files scanned, estimated tokens, largest contributors.
- **Findings:** oversized files, duplicate content and likely unused context,
  with paths and numbers.
- **Diet plan:** ordered Keep / Move / Merge / Archive / Delete actions,
  expected savings and verification per action.
- **After applying:** before/after totals and checks run.

## Rules and limits

- Read-only audit first; no silent deletes, bulk moves or destructive cleanup.
- Do not send project files to external services; the audit is local and uses
  the Python standard library only.
- Do not remove license notices, security rules, test requirements, approval
  gates or user-authored constraints to hit a token target.
- Treat token estimates as guidance; avoid claiming exact model billing.
- If a file is large because it is generated or vendored, exclude it from the
  diet instead of editing generated content.
