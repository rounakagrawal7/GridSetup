---
name: cli-anything
description: Drive regular desktop and CLI software (GIMP, Blender, Inkscape, LibreOffice, Audacity, OBS, Krita, Kdenlive, Inkscape, Calibre and 100+ community CLIs) from the command line, and build or refine stateful CLI harnesses for GUI applications. Use when the user wants to automate an app, find a CLI harness, or make software agent-operable.
license: Apache-2.0
metadata:
  source: CLI-Anything methodology (Apache-2.0) + GRID original skill wrapper
---

# CLI-Anything Harnesses in GRID

GRID ships the CLI-Anything methodology (Apache-2.0, `references/` below) and
a catalog/runner tool, `cli_harness`, backed by bundled snapshots of the
CLI-Anything harness registry (79 apps) and public CLI registry (third-party
CLIs). Full references are loaded on demand with `skill_read cli-anything/...`.

## Using an existing harness

1. **Find one:** `cli_harness search image` or `cli_harness list` (filter by
   category/name/description). `cli_harness categories` shows categories.
2. **Inspect it:** `cli_harness info <name>` gives description, requirements,
   entry point, version, homepage and exact install command.
3. **Check what's already installed:** `cli_harness installed`.
4. **Install with the user's approval** (never silently):
   - Recommended hub: `pip install cli-anything-hub`, then
     `cli-hub install <name>` (or `cli-hub update <name>`).
   - Or run the `install_cmd` shown by `cli_harness info <name>` (for example
     a `pip install git+...` line for a harness package).
5. **Run it** through GRID once installed:
   `cli_harness run <name> <args...>` or directly `cli-anything-<app> ...`.
   Harnesses support stateful REPL sessions, one-shot subcommands, JSON output
   (`--json`), undo/redo and project/session files.
6. After a mutating command, inspect or export the result with the harness's
   own status/export/preview command and report what changed.

## Examples

- `cli_harness info gimp` → install and use the GIMP image-editing harness.
- `cli_harness run blender --json scene inspect` → inspect a Blender scene.
- `cli_harness search "office"` → find LibreOffice / document harnesses.
- Once a harness exposes batch commands: "resize these 40 photos with captions"
  can become a sequence of harness calls.

## Building or refining a harness

Read the full methodology first:

- `skill_read cli-anything/references/HARNESS.md` — 8-phase SOP: backend
  analysis, CLI architecture/state design, backend wrapper, session locking,
  REPL skin, tests and SKILL.md generation.
- `skill_read cli-anything/references/QUICKSTART.md` — fast path checklist.
- `skill_read cli-anything/references/commands/cli-anything.md` — end-to-end
  command workflow; see also `validate.md`, `test.md`, `refine.md`, `list.md`.
- `skill_read cli-anything/references/guides/...` — previews, MCP backend,
  session locking, skill generation, publishing, filter translation.
- `skill_read cli-anything/references/SKILL.md.template` — generated skill
  template.

Core principles: wrap the real application backend rather than reimplementing
it; expose project/session state with undo/redo and file locking; always
support `--json` plus human-readable output; add probe/info/status commands
before mutations; ship unit + end-to-end tests; generate a `SKILL.md` so agents
can discover the harness.

## Safety

- Third-party harnesses run local software and are code — review and pin what
  you install, prefer the official `cli-hub` registry, and let GRID's approval
  gate ask before running commands. `cli_harness` is classified as a
  dangerous/command-execution tool.
- Only automate software and files the user owns or is authorized to control.
- Attribution: methodology references are from
  [HKUDS/CLI-Anything](https://github.com/HKUDS/CLI-Anything) under Apache-2.0;
  see `cli-anything/LICENSE` and `third_party/cli_anything/UPSTREAM.md`.
