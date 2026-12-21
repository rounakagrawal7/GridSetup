# Captions, alt text and provenance

## Caption formula

Write one or two tight sentences, then add any essential caveat.

1. **What is shown:** chart type/visual and the variables or comparison.
2. **Who/what/where/when:** groups, sample, location, date range.
3. **Numbers:** n, summary statistic, units, uncertainty definition.
4. **Source and transformations:** source name/date, filters, normalization,
   synthetic/derived or AI-generated details.
5. **Credit/license:** when third-party data or artwork requires it.

Example skeleton:

> Bar chart of median response time by model (n = 40 requests per model; error
> bars show 95% bootstrap intervals). Times are wall-clock seconds; lower is
> better. Data collected 2026-12-10 from the local evaluation harness; outliers
> above 60 s are shown as points.

## Alt text formula

Start with the visual type, then the measures and the main pattern.

> Scatter plot of latency versus cost for seven models. Most models cluster at
> low cost and low latency, while two long-context models appear as outliers in
> the upper right.

Keep it concise. If the surrounding text already gives the conclusion, the alt
text should still describe what is visible enough for someone who cannot see
the image.

## Provenance note template

```markdown
Data: <source, version/date, license or access note>
Scope: <rows included/excluded, filters, date range, missingness>
Transformations: <aggregation, normalization, unit conversion, derived values>
Synthetic/derived: <none or describe; note any generated detail/illustration>
Code: <script path and how to run it>
Accessibility: <palette/check command and known warnings>
Limits: <what the visual does not show or prove>
```

## Honesty rules

- Use "association" unless the design supports a causal claim.
- Say "illustrative" for schematic or synthetic visuals and "not to scale" when
  applicable.
- Do not round or relabel values in a way that changes the comparison.
- When data or code cannot be verified, mark it as unverified.
