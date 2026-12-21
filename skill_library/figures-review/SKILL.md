---
name: figures-review
description: Review an existing chart, figure, infographic or plotting script for truthfulness, clarity, accessibility and publication readiness. Use when the user asks for figure feedback, chart QA, pre-publication review, accessibility review or a critique of a visualization.
license: MIT
compatibility: GRID v3+ and Agent Skills runtimes. Review procedure; use the available file, image and command tools for inspection. No network or automatic installs.
metadata:
  author: GRID
  version: "1.0"
---
# GRID Figure Review

Review a figure as both a reader and a skeptic. Find problems that would change
a decision, hide uncertainty or block access before polishing aesthetics.

## Inputs

Ask for or locate the rendered figure, the plotting code/data and the intended
destination (screen, slide, report, journal). If code or data is missing, review
what is visible and mark the rest as unverified instead of guessing.

## Procedure

1. **Restate the intended claim.** In one sentence, say what the visual appears
   to argue. If you cannot state it, that is a finding.
2. **Check the data story.** Read `references/review-checklist.md`. Verify
   source, units, sample size, denominator, filters, missingness, aggregation,
   uncertainty and whether a visual comparison is fair (baselines, scales,
   aspect ratio, area encoding).
3. **Inspect at final size.** Open the rendered output with `analyze_image` or
   the available image viewer. Check clipping, overlapping labels, tiny text,
   legend hunting, gridline noise and whether the eye lands on the main point.
4. **Check accessibility.** Test grayscale/luminance separation and contrast;
   use `skill_library/figures/scripts/palette_check.py` when colors are
   available. Confirm meaning is not carried by color alone and that alt text
   describes the pattern, not just the chart type.
5. **Check the caption and provenance.** Does the caption state what is shown,
   units, n, source, transformations and uncertainty? Are synthetic, derived or
   AI-generated details disclosed? Are credits/licenses present where needed?
6. **Report findings by severity.** Separate correctness/data issues from
   clarity, accessibility and polish. Give a concrete fix and where to apply
   it. Do not silently rewrite files unless the user asks for edits.

## Output format

```markdown
Verdict: ready | revise | blocked
Main claim: <what the figure currently says>
Blocking issues: <data/scale/claim errors, or none>
Accessibility: <contrast/color/text/alt-text findings>
Clarity and layout: <findings>
Caption/provenance: <findings>
Suggested next edits: <ordered, concrete list>
```

## Rules

- A beautiful chart with a misleading baseline is still a failed chart.
- Do not infer statistical significance from error bars or visual gaps alone.
- Say "unverified" when you cannot inspect the source data or code.
- Prefer direct, actionable fixes over vague style preferences.
- Do not upload private figures or data to external services.
