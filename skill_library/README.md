# GRID Skill Library

This folder contains built-in **Agent Skills** (`SKILL.md`) procedures.

GRID discovers:

- `skills/<name>/SKILL.md` — user/DNA skills; highest priority
- `skill_library/external/<name>/SKILL.md` — locally imported Agent Skills
- `skill_library/<name>/SKILL.md` — bundled skills (this folder)

Original GRID skills are MIT-licensed. Bundled third-party packs keep their
upstream licenses and attribution files:

- **GRID native skills** — `daily-brief`, `osint-report`, `local-recon`,
  `skill-authoring`, the **Figures pack** (`figures`, `figures-review`,
  `figures-publish`; includes the stdlib `figures/scripts/palette_check.py`),
  `paper-figures`, `motion-video` (includes stdlib
  `motion-video/scripts/motion_qa.py`), `lean-planning`, `design-review`,
  `meeting-notes`, `pilot-mode` and `context-diet` (includes stdlib
  `context-diet/scripts/context_audit.py`) — original MIT content authored for GRID.
- **Claude-BugHunter** (curated 21 skills) — MIT (code) + CC BY 4.0 (content),
  Copyright (c) 2026 Sachin Sharma; each folder has `LICENSE` and `NOTICE.txt`.
- **Superpowers** (curated 12 skills) — MIT, Copyright (c) 2025 Jesse Vincent;
  each folder has `LICENSE` and `NOTICE.txt`.
- **CLI-Anything methodology** (`cli-anything/`) — Apache-2.0 references with
  `LICENSE` and `NOTICE.txt`.
- **video-editing** and **last30days-research** — original GRID skills wrapping
  the bundled MIT engines under `third_party/`.

See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) and
[docs/ECOSYSTEM_INTEGRATIONS.md](../docs/ECOSYSTEM_INTEGRATIONS.md).

A skill in `skills/` overrides an imported or built-in skill with the same name.
An imported skill overrides a built-in skill with the same name.

Only `name` and `description` are injected into the prompt. The body is loaded
on demand with `skill_load`, and referenced files with `skill_read`.

## Importing Anthropic or community skills

Use the portability CLI instead of copying into the built-in library:

```powershell
python skill_cli.py import C:\path\to\skill
python skill_cli.py list
python skill_cli.py validate
```

Imported skills land in `skill_library/external/<name>/`, which is gitignored.
GRID discovers them after the skill manager refreshes or the host restarts.

- Keep the skill's `LICENSE` or `NOTICE` file. The Agent Skills spec allows a
  per-skill `license` field.
- Agent Skills names use lowercase words separated by hyphens. The importer
  rejects underscores and uppercase names.
- Review any `scripts/` before letting GRID run them. Skills are code-like
  supply-chain content; do not auto-install from untrusted repositories.

Export a procedure with:

```powershell
python skill_cli.py export <name> C:\path\to\export
```

`manifest.json` is omitted by default. GRID tool skills keep their executable
under `skills/<name>.py`; the CLI warns when that file is outside the exported
package.

The loader accepts the standard frontmatter fields: `name`, `description`,
`license`, `compatibility`, `metadata`, and the experimental `allowed-tools`.
