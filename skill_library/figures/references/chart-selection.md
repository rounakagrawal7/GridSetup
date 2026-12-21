# Choosing a chart

Start with the question, not the chart type. Write the question as one sentence,
then pick the encoding that makes the answer easiest to see.

## Quick guide

| Question | Good first choice | Use with care |
|---|---|---|
| Compare a few categories | Horizontal bar chart sorted by value, or a small table | Pie/donut charts with many slices; 3D bars |
| Show change over time | Line chart with time on x | Multiple lines with no labels; dual y-axes |
| Show a distribution | Histogram, dot plot, box/strip plot or violin | Bar chart of means that hides spread |
| Compare groups with spread | Strip/jittered points plus summary marker, or box plot + points | Bare bar chart without error or n |
| Relationship between two measures | Scatter plot with clear trend/annotations | Overplotting; correlation as proof of causation |
| Part-to-whole | Stacked bar for a few parts; 100% stacked bar for shares | Many-slice pie; stacked bars with tiny segments |
| Matrix / intensity | Heatmap with a labeled scale and readable cells | Rainbow color scales without a legend |
| Flow or hierarchy | Sankey, tree, or ordered steps; simplify first | Dense diagrams with crossing edges and tiny labels |
| Geographic pattern | Map only when location is the point; add scale and projection note | Choropleths using raw counts instead of rates |

## Encoding rules

- **One main message per panel.** Split unrelated questions into panels rather
  than cramming them together.
- **Start bars and areas at zero.** Lines may use a non-zero baseline when the
  change would otherwise be invisible; label the axis clearly and explain the
  choice if it matters.
- **Label units.** Put units in the axis title or near ticks. State whether
  values are counts, rates, percentages, shares, totals or estimates and name
  the denominator.
- **Prefer position and length** over angle, area or color intensity for
  precise comparisons.
- **Sort categories** by value or natural order; avoid arbitrary alphabetical
  order unless lookup is the goal.
- **Avoid dual y-axes.** Use indexed values, two aligned panels or a small
  multiple instead.
- **Show uncertainty honestly.** Add confidence intervals, error bars, bands or
  raw points when they affect the conclusion. State what the interval means.
- **Handle overplotting.** Use transparency, jitter, subsetting, binning or
  summary marks; do not let a dense cloud hide a subgroup.
- **Keep a table option.** For fewer than about a dozen exact values, or when
  readers need each number, return a compact table alongside or instead of a
  chart.

## Data integrity checks before plotting

- Confirm what one row represents and whether rows are independent.
- Check zero/negative values, units and log scales; avoid log of non-positive
  values and label log axes.
- Check missing categories and whether missingness differs by group.
- Check time zones and date ordering for time series.
- If aggregating, state the statistic (mean, median, sum, rate), weighting and
  minimum group size.
- Do not imply causation or significance from a visual pattern alone.
