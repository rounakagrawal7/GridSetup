# Paper figure proofreading checklist

Run this checklist on the **selected, refined** variant before installing it
into the paper. Record pass/fix/not-applicable in the bundle manifest or final
message. Regenerate exports from code after every fix.

## 1. Data integrity and statistics

- [ ] Source data path, row count, filters, exclusions and transformations are
      recorded; no unexplained dropped points.
- [ ] Units, axes and denominators are correct and consistent.
- [ ] Error bars/bands show the stated statistic (SD, SEM, CI level) and sample
      size `n` is visible in the caption or plot.
- [ ] Bar/area charts start at zero where appropriate; no truncated axes that
      exaggerate differences without a clear break/note.
- [ ] Aggregate values match a quick independent recomputation from the source.
- [ ] No invented significance, synthetic data without disclosure, or
      misleading colour/size scaling.

## 2. Encoding and layout

- [ ] Chart type fits the claim; not chartjunk, dual axes (unless unavoidable
      and clearly labelled), 3D effects or redundant legends.
- [ ] Direct labels where possible; legend order matches visual order.
- [ ] Axis ticks/labels have enough breathing room and no clipped text at the
      final physical width.
- [ ] Fonts are >= 7 pt at print size, consistent with the paper, embedded in
      PDF (or vector text preserved in SVG).
- [ ] Line styles/markers/hatching distinguish series in grayscale and for
      colour-vision deficiency.
- [ ] Colour palette passes contrast/grayscale check; run
      `python skill_library/figures/scripts/palette_check.py <hex...>` if colours
      changed and fix warnings (or document accepted exceptions).

## 3. Caption, labels and paper integration

- [ ] Caption states the takeaway, conditions/units, sample size or source and
      defines any bold/arrow/abbreviation markers.
- [ ] Caption and in-text claim match what the figure actually shows.
- [ ] `\label{fig:...}`/`\label{tab:...}` is unique and in-text `\ref` resolves.
- [ ] Figure/table placement snippet uses the right width (`\columnwidth` vs
      `\textwidth`/`figure*`) and does not overflow the template.
- [ ] Alt text/source note is recorded for web/accessible versions.
- [ ] Paper `.tex` changes were proposed and approved before writing; existing
      figures were not overwritten.

## 4. Export and reproducibility

- [ ] Script reruns from a clean shell without network, using documented
      dependencies already installed.
- [ ] PDF/SVG/PNG generated from the same script run; dimensions and filenames
      match the manifest.
- [ ] No missing fonts, clipped bounding boxes, blank pages or non-vector
      fallback images inside the PDF.
- [ ] Preview inspected visually at 100% and at print width; known limitation or
      tradeoff noted in the deliverable.

## 5. Final response

State: selected variant + why, files created (with paths), checks run, caption
and label, rebuild command, and anything not verified (for example no local
LaTeX compiler available to confirm a compile). Do not claim completion if any
data-integrity or clipping item failed.
