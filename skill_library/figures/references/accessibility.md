# Accessibility and color

A figure should remain readable in grayscale, on a projector and for readers
with color-vision differences. Color should reinforce meaning, not carry it
alone.

## Practical defaults

- Use a small, colorblind-safe categorical palette. Start from the GRID-safe
  palette in `scripts/palette_check.py` (`--default`) or another documented
  colorblind-safe set.
- Order colors consistently across panels; use neutral grays for context or
  background data and reserve saturated color for emphasis.
- Add a second channel for every meaningful category: direct labels, line
  styles (solid/dashed/dotted), markers, hatching, shape or a labeled legend.
- Use direct labels at line ends or on bars when space permits; this reduces
  legend hunting and helps color-impaired readers.
- Keep text high contrast against its background. Aim for at least 4.5:1 for
  body text and at least 3:1 for large text and graphical marks; thin lines and
  pale fills need more separation than large solid areas.
- Avoid pure red/green contrasts for critical comparisons. Do not use color to
  represent a continuous quantity without a labeled colorbar and, where
  possible, a perceptually uniform colormap.
- Use a grayscale-friendly luminance ramp for ordered categories; do not use a
  rainbow colormap for a sequential quantity.
- Keep text horizontal where possible; minimum readable sizes are roughly 7-9 pt
  for print captions/panels and larger for slides/screens.
- Do not rely on hover, animation or interaction to convey essential meaning.

## Running the bundled palette check

The standard-library checker reports luminance contrast against the background
and pairwise grayscale separation warnings:

```text
python skill_library/figures/scripts/palette_check.py "#0072B2" "#D55E00" "#009E73"
python skill_library/figures/scripts/palette_check.py --default --json
```

Use the result as a quick screen: view the figure in grayscale, at final size,
and on a projector or phone before declaring it accessible. Increase contrast
or add direct labels/patterns when the checker warns.

## Alt text checklist

- Name the visual type and what is plotted (axes/measures, groups, units).
- State the main pattern or comparison the reader should see.
- Mention important exceptions, uncertainty or sample size if needed.
- Keep it concise; do not repeat the full caption or every data value.
- If the figure is decorative, mark it as decorative instead of inventing
  meaning.
