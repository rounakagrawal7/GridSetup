---
name: figures-publish
description: Package a figure for publication, reports, slides or sharing with a precise caption, alt text, provenance note and final export checks. Use when the user asks to finalize a figure, write a caption or alt text, prepare a journal or report figure, or build a reproducible figure bundle.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Packaging and writing procedure; uses local files only. No network or automatic installs.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Figure Publishing

Turn a finished figure into a bundle another person can verify, reuse and cite.

## Procedure

1. **Confirm the figure and destination.** Identify the approved visual, its
   script/data source and the exact venue or format (journal column width,
   report, slide deck, web page). If no destination is given, default to a
   generic report bundle and say so.
2. **Prepare the bundle.** Keep the reproducible plotting script with the
   vector file (`.svg`/`.pdf`) and a PNG preview. Use `figures` if the figure
   itself still needs work and `figures-review` for a pre-publication critique.
3. **Write the caption.** Read `references/captions-and-provenance.md`.
   Include what is shown, groups/conditions, units, sample size/statistic,
   uncertainty, source and any transformation. State synthetic/derived or
   AI-generated elements. Do not add claims the figure does not support.
4. **Write alt text.** Describe the visual type, axes/measures, groups and the
   main pattern in one to three concise sentences. Mention a key exception only
   when it matters. Do not repeat the entire caption.
5. **Record provenance.** Add a short source note: data origin/license/date,
   filters, code path, palette/accessibility check and known limits. Do not
   invent citations, DOIs or permissions.
6. **Run final checks.**
   - Open the exported vector and preview; check clipping, fonts and final size.
   - Confirm the caption/alt text match the rendered figure and numbers.
   - Confirm third-party assets have credit/license notes.
   - State any unresolved issue instead of hiding it.
7. **Deliver** the files plus caption, alt text and provenance note. Ask before
   writing into a user repository or uploading to an external service.

## Output format

```markdown
Figure bundle:
- vector: <path>
- preview: <path>
- code: <path>
- source/notes: <path or inline>

Caption: <final caption>
Alt text: <final alt text>
Provenance: <data source, license/credit, filters, generated/synthetic note>
Checks: <export, accessibility, numeric and caption checks>
Open issues: <none or concrete list>
```

## Rules

- Never fabricate a citation, license, data source or journal requirement.
- Keep captions and alt text factual and consistent with the figure.
- Preserve existing source files; write outputs to a new folder.
- Do not upload or publish files unless the user explicitly requests it.
