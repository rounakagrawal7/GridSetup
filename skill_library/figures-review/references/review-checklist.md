# Figure review checklist

Use the relevant sections only, but state explicitly which items could not be
checked.

## 1. Claim and fit

- [ ] One sentence states what the reader should notice.
- [ ] The chart type fits the question (comparison, change, distribution,
      relationship, composition, flow or geography).
- [ ] A table is not obviously clearer for the number of values shown.
- [ ] Decoration does not compete with the data.

## 2. Data integrity and scales

- [ ] Source, units, sample size and denominator are stated.
- [ ] Filters, exclusions, aggregation and transformations are disclosed.
- [ ] Bar/area charts start at zero; non-zero line axes are clearly labeled.
- [ ] Log axes are labeled and contain no invalid non-positive values.
- [ ] Dual y-axes, 3D effects, disconnected axes or unequal panel scales do not
      mislead.
- [ ] Missing data and outliers are handled visibly, not silently removed.
- [ ] Uncertainty/error bars are defined and not mistaken for significance.

## 3. Encoding and clarity

- [ ] One main message per panel; panels are ordered and labeled.
- [ ] Axis titles include units; ticks are readable at final size.
- [ ] Categories are sorted meaningfully; colors are consistent across panels.
- [ ] Direct labels reduce legend hunting where space allows.
- [ ] Overplotting is addressed with transparency, jitter, binning or summary
      marks.
- [ ] No clipping, overlap, tiny type or illegible contrast.

## 4. Accessibility

- [ ] Palette is colorblind-safe and meaning is not carried by color alone.
- [ ] Line styles, markers, shapes, labels or hatching provide a second channel.
- [ ] Text/graphic contrast meets 4.5:1 / 3:1 targets when possible.
- [ ] Figure works in grayscale and on a phone or projector.
- [ ] Alt text names chart type, measures/groups and the main pattern.
- [ ] Decorative images are marked decorative rather than given fake alt text.

## 5. Caption, provenance and publication

- [ ] Caption says what is shown, where/when, units, n, statistic and source.
- [ ] Synthetic, derived, illustrative or AI-generated elements are disclosed.
- [ ] Third-party data/images have required credit and compatible licenses.
- [ ] Export formats match destination (vector + preview; correct physical size
      and resolution).
- [ ] Plotting code or a reproducible description is available.
