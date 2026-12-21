---
name: paper-figures
description: Draft, compare, proofread and install publication-quality figures and tables for LaTeX papers with reproducible code, vector exports, captions and cross-reference checks. Use when a research paper needs Figure N, a table, multi-variant figure drafts or a final paper-ready figure bundle.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Works with local Python/matplotlib or R/ggplot2, LaTeX (if installed) and the bundled figures skill/palette checker. No cloud services or auto-install.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Paper Figures

This procedure extends the `figures` pack for LaTeX papers. It treats a paper
display as a small design project: understand the claim, produce 2-4 distinct
drafts, let the author choose, proofread the pick, and integrate a clean vector
asset plus caption, label and rebuild command into the paper. It is inspired by
the workflow category of multi-artist paper figure tools, but all checks, prose
and code here are GRID's own.

## Use this skill when

- a paper or appendix needs a display (figure, diagram or table) from Figure 1
  through supplementary material;
- an existing display must be refined, proofread, converted to vector or
  installed into a LaTeX project;
- several visual encodings or layouts should be compared before committing.

Not for writing the paper's argument, inventing data or faking statistical
significance. Use `figures` for general charts, `figures-review` for standalone
figure critique and `figures-publish` for non-LaTeX publication packaging.

## Procedure

1. **Read the paper context first.** Locate the target venue/template, column
   width, font size, figure/table numbering, surrounding text and existing
   `\label`/`\ref` names (`read_file`, `file_search`, `document_read`). Confirm
   the display's job in one sentence: what should the reader conclude, and what
   would be misleading? Record source data path, units and transformations.
2. **Draft the brief and variants.** Read
   `references/multi-variant-workflow.md`. Create 2-4 genuinely different
   variants (for example compact single-column vs annotated wide, or an
   alternative encoding/legend/ordering) using one small reproducible script per
   variant. A variant manifest records claim, data source, code path, export
   path and the difference from the others. Do not copy a third-party figure
   generator's prompts or assets.
3. **Build and compare at final physical size.** Read
   `references/latex-and-vector-export.md`. Render each variant in true print
   dimensions (single column ~85 mm, double column ~170-180 mm) to vector PDF or
   SVG and a PNG preview. Keep text editable/embedded, use Type 1/TrueType
   compatible fonts, avoid rasterising labels and check clipping at the final
   size. Present a compact selection table to the author; let the author pick by
   eye and note desired edits.
4. **Refine only the selected variant.** Apply the author's edits, keep one
   source of truth for data and code, and regenerate all outputs from the script.
   For tables, prefer a clean booktabs-style layout with aligned decimals and
   explicit units; do not embed screenshots of tables.
5. **Proofread with the checklist.** Read `references/proofread-checklist.md`.
   Verify data integrity, axes/units, legend/direct labels, colour contrast and
   grayscale separation (run the bundled `figures` palette checker if colours
   changed), font sizes at print scale, no clipped text, caption accuracy, alt
   text/source note and LaTeX labels/refs. Fix issues and regenerate rather than
   hand-editing the PDF.
6. **Install into the paper safely.** Propose an explicit destination folder
   (for example `paper/figures/<name>/`) and show the intended file list +
   LaTeX snippet before writing outside the workspace. Copy the vector asset,
   export script, source-data pointer or data note, caption snippet and a
   `README`/manifest; never overwrite figures or rewrite the paper's `.tex`
   files silently. If the author approves, apply the snippet and verify
   `\ref` resolves.
7. **Deliver the bundle and evidence.** Return: selected variant and rationale,
   files created/updated, export formats and dimensions, proofreading result,
   caption/alt text, rebuild command and any remaining risk. Mark unverified
   LaTeX compiles as unverified; do not claim a paper compiled unless you ran
   the compiler and checked the log.

## Output bundle

Prefer a compact folder:

```text
paper/figures/<figure-name>/
  <figure-name>.py          # reproducible plotting/table script
  <figure-name>.pdf         # vector asset for LaTeX
  <figure-name>.svg         # editable vector when useful
  <figure-name>.png         # preview / fallback (200-300 dpi)
  caption.tex               # caption + label snippet (or table.tex)
  manifest.json             # claim, data source, variant choice, checks
  README.md                 # rebuild command, dependencies, notes
```

## Rules and limits

- Never invent values, error bars, sample sizes or significance markers. If data
  is synthetic or unavailable, say so in the caption and stop before drawing
  false evidence.
- Never install LaTeX packages, Python libraries or fonts automatically; ask
  and use what is already installed.
- Do not use screenshots of plots/tables as paper-ready artwork when a vector
  source can be produced.
- Do not copy `DESIGN.md`, prompts, templates or assets from external paper
  figure projects; functional ideas are fine, copied files are not.
- Keep the final bundle small; put drafts under `refs/paper_figures/<slug>/` and
  leave the paper repository clean unless the user approves installation.
