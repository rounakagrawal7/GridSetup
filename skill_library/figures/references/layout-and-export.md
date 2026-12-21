# Layout, print sizing and export

Design at final size. A figure that looks fine at 1600 px wide can become
unreadable after a journal or slide template shrinks it.

## Common widths

| Destination | Typical width | Notes |
|---|---:|---|
| Single-column journal/report | ~80-90 mm (about 3.2-3.5 in) | Check the venue's exact figure width |
| Double-column journal/report | ~170-180 mm (about 6.7-7.1 in) | Keep panel labels aligned |
| Slide (16:9) | 1600-1920 px wide or vector | Design for the back of the room; fewer, larger labels |
| Web/article | 800-1200 px logical width | Export SVG when possible; provide a PNG fallback |
| Social card | follow the platform's ratio | Keep critical content away from overlays/crops |

Use millimetres or inches in the plotting script (for example set a physical
figure size and font size), then export without a second rescale.

## Typography and panels

- Use one readable sans-serif family for chart text; keep sizes consistent
  across panels.
- Aim for roughly 8-10 pt text at final print size, with smaller tick labels
  only when unavoidable; use larger text for slides/screens.
- Put units on axis labels; avoid chart titles that duplicate the caption if
  the caption already carries the claim.
- Label panels with clear identifiers (A, B, C) and keep panel titles aligned.
- Remove chartjunk: unnecessary gridlines, borders, shadows, 3D effects,
  background images and duplicate legends. Light grids can help comparison.
- Check whitespace, clipping, overlapping ticks and legend placement at the
  final size.

## Export checklist

1. Save the editable script next to the outputs.
2. Export a vector format (`.svg` or `.pdf`) with text preserved as text where
   possible.
3. Export a PNG preview at exact dimensions; use 300 dpi for print (or the
   venue requirement) and 150-200 dpi for screen previews.
4. Verify the exported files open and that fonts/labels are not clipped.
5. Keep source data unchanged; record filters, transformations and the script
   version or hash if the result matters for review.

## Dependency and privacy rules

- Use the plotting runtime already installed (typically Python + matplotlib or
  R + ggplot2). Ask before installing packages.
- Do not upload data to remote plotting or design services unless the user
  explicitly requests it and policy permits it.
- Treat exported figures as potentially sensitive if they contain personal or
  operational data.
