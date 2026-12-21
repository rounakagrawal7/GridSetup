---
name: figures
description: Create truthful, accessible data figures, charts and diagrams with reproducible code. Use when the user asks to plot data, make or redesign a chart, graph, scientific figure, infographic or visual, or export a figure for screen, slides or print.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Procedure only; chart scripts run with the user's installed Python/matplotlib or R/ggplot2. The bundled palette checker uses only the Python standard library.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Figures

Turn data into a clear visual argument that a reader can verify. Produce the
code and the checks, not just a picture.

## Use this skill when

- the user asks for a chart, plot, graph, figure, dashboard panel, diagram,
  infographic or publication-ready visual;
- an existing visual needs a clearer encoding, layout, accessibility fix or
  export;
- a report or document needs a figure plus caption, alt text and source note.

Do not use it to hide missing data, invent values, or make a decorative chart
that changes the meaning of the underlying numbers.

## Procedure

1. **State the claim and reader.** Write one sentence: what should the reader
   notice or conclude? Note the audience and destination (screen, slide, report,
   journal, social card). If the claim is unclear, ask one focused question.
2. **Inspect the data before drawing.**
   - Locate the source with `read_file`, `file_search` or `document_read` (or
     accept a table passed by the user).
   - Check columns, types, units, row count, missing values, duplicates,
     denominators and whether rows are samples, aggregates or estimates.
   - Record the source, filtering, exclusions and calculations. Never silently
     drop outliers or change a denominator. If the data is synthetic or
     derived, say so in the caption.
   - If the needed data is unavailable, stop and ask instead of inventing it.
3. **Choose the encoding.** Read `references/chart-selection.md`.
   - Prefer the simplest form that answers the question. With only a few
     numbers, a small table may beat a chart.
   - Put the measured quantity on one clear axis with units; start bar and
     area charts at zero; avoid dual y-axes and 3D effects.
   - Show uncertainty, sample size or individual points when they affect the
     interpretation. Avoid chartjunk, gradients and redundant legends.
4. **Set layout and exports.** Read `references/layout-and-export.md`.
   - Choose the final physical size first (single column ~85 mm, double column
     ~170-180 mm, slide, or screen width). Design at that size, not scaled down
     from a poster.
   - Export an editable vector (SVG or PDF) plus a PNG preview (200-300 dpi for
     print; use exact dimensions). Ensure labels, ticks and titles are not
     clipped.
5. **Make it accessible.** Read `references/accessibility.md`.
   - Use a colorblind-safe palette, direct labels where possible, and line
     styles/markers/hatching in addition to color.
   - Check text contrast and grayscale separation. From a GRID checkout, run
     the bundled checker on your colors:
     `python skill_library/figures/scripts/palette_check.py "#0072B2" "#D55E00" "#009E73"`
     Add `--default --json` to inspect the GRID-safe default palette. If the
     checkout path is unavailable, read `figures/scripts/palette_check.py` with
     `skill_read` and apply the same luminance-contrast check. Treat its output
     as an advisory check, not a substitute for viewing the figure.
6. **Implement reproducibly.** Use `write_file` to save a small, readable plot
   script and `run_command`/`run_code` to execute it. Keep data paths relative
   or passed as arguments; never overwrite source data. Create the output in a
   requested folder, or propose `refs/figures/<slug>/` for generated files.
   Ask before installing any package; use what is already installed.
7. **Deliver the bundle.** Provide or save:
   - the plotting script;
   - the vector file and a PNG preview;
   - a draft caption, alt text and data/source note (use `figures-publish` for
     formal publication packaging);
   - the checks you ran and any limitation or warning.
   For review-only requests, use `figures-review` instead of rewriting files.
   For LaTeX/paper bundles with multi-variant drafts, selection, proofreading
   and vector installation into a paper, use `paper-figures` after this pack.

## Output format

```markdown
Claim: <one sentence>
Files: <script>, <vector>, <preview>
Data notes: <source, filters, n, missingness, synthetic/derived flag>
Accessibility: <palette, labels/patterns, contrast warnings>
Caption: <draft caption>
Alt text: <concise alt text>
Checks: <what ran and what passed or needs attention>
```

## Rules

- Never claim a visual proves more than the data supports.
- Keep axes, units, sample sizes and uncertainty honest and visible.
- Do not encode critical meaning by color alone.
- Do not include secrets, private identifiers or unnecessary personal data in a
  figure or its caption.
- Do not upload data or figures to a remote service unless the user explicitly
  asks and the active policy allows it.
- Keep generated code reproducible and dependencies minimal.
