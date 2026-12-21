# Multi-variant paper figure workflow

The goal is a small, auditable comparison before one figure is polished and
installed into a paper.

## 1. Brief (write this before coding)

- **Claim:** one sentence describing what the reader should conclude.
- **Display:** figure number/label (tentative), single- or double-column,
  height budget, venue/template.
- **Data:** source path/table, row count, units, preprocessing/filters and
  whether the data is real, derived or synthetic.
- **Constraints:** monochrome print, colour vision deficiency, font family,
  caption length, required annotation, LaTeX engine (`pdflatex`/`xelatex`/
  `lualatex`).
- **Out of scope:** analysis changes, new experiments, paper prose rewrites.

## 2. Draft 2-4 variants

Run variants in separate files or functions so they can be compared without
destructive edits. Make variants differ in an actual design decision, not just a
colour:

| Variant | Design decision to vary | Typical example |
|---|---|---|
| A | Encoding | line vs small multiples vs dot plot with intervals |
| B | Layout | compact single-column vs labelled wide with direct annotations |
| C | Emphasis | full distribution vs highlighted summary + outliers |
| D | Ordering/copy | sorting by effect size vs original category order |

If only 1 variant is meaningful, say why; do not inflate the gallery.

Each variant entry in a manifest (for example `variants.json` under
`refs/paper_figures/<slug>/`):

```json
{
  "claim": "Latency improves after caching.",
  "data_source": "results/latency.csv",
  "venue": "conference two-column",
  "variants": [
    {
      "id": "v1",
      "name": "Small multiples",
      "code": "v1_small_multiples.py",
      "pdf": "v1_small_multiples.pdf",
      "png": "v1_small_multiples.png",
      "difference": "One panel per workload with shared axis."
    },
    {
      "id": "v2",
      "name": "Summary dot plot",
      "code": "v2_dotplot.py",
      "pdf": "v2_dotplot.pdf",
      "png": "v2_dotplot.png",
      "difference": "Sorted medians with individual run dots."
    }
  ]
}
```

## 3. Selection table for the author

Present the previews at the same physical width with a compact table:

- **V1:** one-line description, strengths, risk.
- **V2:** one-line description, strengths, risk.
- **Recommendation:** optional; state your reasoning briefly and let the author
  choose by eye. Do not modify the paper before they select.

Record the selected variant, requested edits and reviewer in `manifest.json`
(or a `decision.md`) so the refinement step is traceable.

## 4. Refinement loop

1. Apply the selected variant's edits (labels, ordering, annotations, legend,
   spacing, font sizes).
2. Re-run the script; never hand-edit the exported PDF/SVG.
3. Proofread using `proofread-checklist.md` and re-export all formats.
4. If edits change the claim or data, stop and confirm with the author; do not
   silently switch the metric or subset.

## 5. Table variants

Tables are displays too. Compare layouts with a simple text/LaTeX table (for
example compact vs full columns, grouped headers, highlighted best value with
a footnote instead of colour alone). Keep numeric precision consistent with
the paper's reporting rules and move bulky tables to the appendix.

## 6. Version control

- Keep generated drafts under `refs/paper_figures/<slug>/` (gitignored) until
  approved.
- For the final paper bundle, include the script, vector asset, caption
  snippet/manifest and a short README with the rebuild command. Do not commit
  large PNGs if a vector PDF/SVG plus small preview suffices.
- Never overwrite existing paper assets without an explicit path and backup or
  version-control confirmation.
