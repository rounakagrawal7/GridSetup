# LaTeX and vector export guide

## Sizes and fonts

- Measure the paper template first (single column often ~85 mm, double column
  ~170-180 mm, full text width ~455 pt for some ACM/IEEE templates; do not guess
  — read the author's template or ask).
- Draw at the final physical size, not at a huge canvas scaled down. A 6-8 pt
  caption/annotation font should remain readable at 100% print size; keep tick
  labels >= 7 pt in print.
- Use a consistent vector font (for example matplotlib `pdf.fonttype = 42` and
  `ps.fonttype = 42` for TrueType embedding, or Type 1). Prefer the paper's
  font family when the venue requires it.
- Export **PDF** for LaTeX (`savefig(..., format="pdf", bbox_inches="tight")` or
  an explicit fixed size), **SVG** for editing when helpful, and a **PNG** at
  200-300 dpi for previews/web.

## Matplotlib baseline

```python
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 8,
    "axes.labelsize": 8,
    "xtick.labelsize": 7,
    "ytick.labelsize": 7,
    "legend.fontsize": 7,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
})

width_in = 3.35  # measure your template; ~85 mm single column
fig, ax = plt.subplots(figsize=(width_in, 2.4))
# ... plot ...
fig.savefig("figure.pdf", bbox_inches="tight", pad_inches=0.02)
fig.savefig("figure.png", dpi=300, bbox_inches="tight", pad_inches=0.02)
```

Avoid `tight_layout()` surprises after changing fonts; check the final bounding
box and that no tick/label is clipped. Do not use transparent backgrounds
unless the paper explicitly needs them.

## LaTeX snippets

Figure snippet (caption lives in the paper, not baked into the image):

```latex
\begin{figure}[t]
  \centering
  \includegraphics[width=\columnwidth]{figures/<name>/<name>.pdf}
  \caption{<one-sentence takeaway plus conditions/sample size>.}
  \label{fig:<name>}
\end{figure}
```

Use `\columnwidth` for single-column and `\textwidth` (or the template's
`figure*` conventions) for double-column displays. Do not use `\hspace` hacks to
fake centering; do not scale a 300 mm canvas down into a column.

Table snippet (booktabs-style; only if `booktabs` is already used by the
template — otherwise match the template's existing style):

```latex
\begin{table}[t]
  \centering
  \caption{<takeaway; define bold/arrow markers and units>.}
  \label{tab:<name>}
  \begin{tabular}{lrr}
    \toprule
    Method & Latency (ms) & p95 (ms) \\
    \midrule
    Baseline & 120.4 & 210.0 \\
    Cached & 84.1 & 142.5 \\
    \bottomrule
  \end{tabular}
\end{table}
```

## Export checks

- PDF/SVG exists, non-empty, vector content (text/searchable when possible).
- Dimensions match the requested column/text width; height fits the page budget.
- Fonts are embedded (check `pdffonts figure.pdf` if available) or use a
  standard vector font.
- PNG preview matches the final PDF (same script / commit).
- No clipped labels, overlapping annotations, cut-off legends or alpha-blended
  elements that vanish in print.
- Label the source data/script in the bundle manifest.

## Rebuild recipe

Write the exact command in the bundle README, for example:

```powershell
python paper/figures/<name>/<name>.py --data results/data.csv --out paper/figures/<name>
```

If a LaTeX toolchain is installed and the user approved installing the bundle,
a dry compile can be:

```powershell
latexmk -pdf -interaction=nonstopmode -halt-on-error main.tex
```

Only claim the paper compiled if the command actually succeeded and the log has
no unresolved references for the new label. Do not install TeX Live, Python
packages or fonts automatically.
