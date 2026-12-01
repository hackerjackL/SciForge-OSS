# Unified Plotting — Detailed Specifications, Chart Catalog & Figure Budget

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. Unified Single-Entry Renderer & Composition Constitution

- **Single entry CLI**: `python scripts/plotting/render_figure.py <spec.d2|spec.dot|spec.tex|source.svg|xxx.composite.json> --out figures/{figure_name}/ --label {figure_name} --caption "..." --strict`
  - Handles design-system preamble injection, d2 auto-layout (`dagre`/`elk`), palette sanitization, SVG→PDF+SVG dual output, LaTeX snippet emission, and embedded A1–A11 audits (`figure_audit.json`, exit 4 on `--strict` FAIL). See [`scripts/plotting/INSTALL.md`](../../../../scripts/plotting/INSTALL.md).
- **Journal width presets**: `--width-preset nature-single|nature-double|aaai-single|...` (14 layouts in [`figure-quality-contract.md`](../../../shared-references/figure-quality-contract.md) §1.5); size `figsize` to the physical column width FIRST (`on_page_font_pt = font_pt × W_doc / W_fig` stays 1).
- **Runtime icon vocabulary**: fetch CC0 icons from bioicons/Tabler/Lucide/Feather/Font Awesome Free, recolor via `sciforge_style.recolor_icon()`, and log licenses in `revision_log.md` ([`figure-complexity-contract.md`](../../../shared-references/figure-complexity-contract.md)).
- **Audit auto-fix suggestions**: apply `figure_audit.json["suggested_fixes"]` coordinate shifts one issue class per pass ([`figure-quality-contract.md`](../../../shared-references/figure-quality-contract.md) §4.6).
- **Composite figure engine**: `xxx.composite.json` assembly enforces bold `(a)(b)(c)…` labels in reserved header strips, ≥ 2pt subpanel gaps, self-contained captions, and a hard cap of 9 panels per composite.
- **Layout Constitution** ([`figure-layout-contract.md`](../../../shared-references/figure-layout-contract.md)):
  1. Five-Point Figure Contract (`claim` + `archetype` + inferential roles + locked toolchain + export contract) required before code.
  2. Page archetypes: `schematic-led`, `asymmetric-hero`, `image-plate`, `clinical-triptych`, `quantitative-grid`.
  3. **A11 panel-alignment gate** (1.5pt physical tolerance; `panel_layout.json` manifest).
  4. **Necessity test**: if removing a panel loses no unique inference, remove it from the main figure.
- **Two-tier visual review** ([`figure-quality-review.md`](../../../shared-references/figure-quality-review.md)): vision-capable agents MUST open `output.svg` and answer the 9-item visual checklist in `revision_log.md`; text-only agents record `visual-review: skipped-text-only`.

## 2. Supported Chart Types

| Category | Chart types | Pipeline |
|----------|-------------|----------|
| **Relation** | line, scatter, area, step | Python (data) |
| **Comparison** | bar, grouped-bar, stacked-bar, histogram | Python (data) |
| **Distribution** | box, violin, kde, ecdf | Python (data) |
| **Composition** | pie, donut, stacked-area | Python (data) |
| **Correlation** | heatmap, correlation-matrix, pairplot | Python (data) |
| **3D Surface** | surface, contour, wireframe, 3d-scatter | Python (data) |
| **Topology / Architecture** | graph, network, tree, flow-chart, layered, hub-and-spoke, multi-plane | **d2** (5+ nodes, `--layout=elk` for dense) or AI-direct SVG (≤4 nodes) |
| **Scientific** | errorbar, filled-curve, quiver, streamplot, calibration, roc-pr, pareto-frontier, confusion-matrix, ablation-waterfall, raincloud | Python (`figure_recipes.py` / `render_figure.py`) |
| **Theoretical** | commutative-diagram (`tikz-cd`), derivation-tree (`tikz`), concept-map, dependency-graph, counterexample-plot (Python) | LaTeX / d2 / Python |
| **Engineering Path / Humanities** | ai-dev-path, timeline, argument-structure, textual-flow, comparison-map | **d2** (`sequence`/`timeline`) |
| **Composite / Group** | subfigure-grid, panel-2x2, panel-1x3, panel-2x3, inset-zoom, dual-axis | Python `subplots`/`gridspec` or LaTeX `\usepackage{subcaption}` |

## 3. Code Quality, d2, SVG & Figure-1 Details

### Python Data-Plot Helpers (`sciforge_style`)
- Call `apply_matplotlib_style()`, `figsize_full()` / `figsize_single()` / `figsize_panel(cols)`, `series_style(i)`, `add_error_band(ax, x, mean, std, color)`, `legend_top(ax)`, and `set_xscale("log")` when spanning orders of magnitude.
- Print floors at final embedded scale: pure black `#000000` on `#FFFFFF`, axis labels ≥ 16pt, ticks/legend ≥ 13pt, title ≥ 18pt, annotations ≥ 12pt, primary line ≥ 1.8pt, marker ≥ 7pt.

### d2 Example (`spec.d2`)
```d2
direction: right
Input: {shape: rectangle; style.fill: "#EDE9E2"; style.stroke: "#6E675F"}
Process: {shape: oval; style.fill: "#A4B294"}
Output: {shape: rectangle; style.fill: "#BDA5A7"}
Input -> Process: "feeds"
Process -> Output: "produces"
```
Verify `[audit: PASS|WARN|FAIL]` in `figure_audit.json`; off-palette hexes fail with exit code 2.

### Trivial ≤4-Node SVG Skeleton
```svg
<svg width="800" height="450" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">
  <rect x="0" y="0" width="800" height="450" fill="#FFFFFF"/>
  <rect x="80" y="160" width="200" height="90" rx="8" fill="#EDE9E2" stroke="#6E675F" stroke-width="1.5"/>
  <text x="180" y="212" text-anchor="middle" font-family="TeX Gyre Heros, sans-serif" font-size="22" fill="#000000">Input</text>
  <line x1="280" y1="205" x2="520" y2="205" stroke="#665F57" stroke-width="2"/>
  <rect x="520" y="160" width="200" height="90" rx="8" fill="#8AA1BC" stroke="#6E675F" stroke-width="1.5"/>
  <text x="620" y="212" text-anchor="middle" font-family="TeX Gyre Heros, sans-serif" font-size="22" fill="#000000">Output</text>
</svg>
```

### Premium Figure-1 Overview Recipe
1. 3–4 numbered stages left→right (circular badge + bold title).
2. Semantic color-block containers + nested rounded rectangles for hierarchy.
3. Recolored CC0 icon vocabulary (`recolor_icon()`) + metric gauge/clock/target panel + dashed callout box + single-trunk flow arrows (≤1 crossing).

### LaTeX Snippet (`figures/{figure_name}/latex_include.tex`) & Index
```latex
\begin{figure}[htbp]
    \centering
    \includegraphics[width=0.8\textwidth]{figures/{figure_name}/output.pdf}
    \caption{{auto-generated caption}}
    \label{fig:{figure_name}}
\end{figure}
```
Append metadata (Q-id, type, PDF/SVG paths, aspect, caption, source, palette, readability check) to `figures/FIGURE_INDEX.md` and upsert `.sciforge/verdicts/FIGURE_AUDITS.json` per [`schemas/FIGURE_AUDITS.schema.json`](../../../shared-references/schemas/FIGURE_AUDITS.schema.json).

## 4. Per-Section Figure Budget Contract (Consumed by `/paper-writing`)

| Section | Min figures | Typical role |
|---------|-------------|--------------|
| **Introduction** | 0–1 | Optional motivation / problem teaser |
| **Related Work** | 1 | Mandatory challenge-vs-ours map |
| **Problem Formalization** | 0–1 | Variable-dependency / schema diagram |
| **Methods / Architecture** | 1 | **Mandatory** d2/graphviz pipeline diagram (`figure_budget.architecture_diagram_present = true`) |
| **Theory / Derivation** | 0–1 | Commutative diagram / derivation tree (`tikz-cd` / `d2`) |
| **Results** | 5–8 | Primary curves + baselines + ablations + robustness/probes (≥3 distinct visual grammars; `scripts/figure_style_gate.py`) |
| **Discussion** | 0–1 | Robustness / limitations visual summary |
| **Appendix** | 0+ | Supplementary extended figures (excluded from body cap) |

- **Total body minimum**: **7 figures** (<7 → `WARN` `figure_budget: below_minimum`; <5 → `FAIL`). A composite figure counts as 1 figure. Modes lacking a Methods section recalculate minimums per [`paper-modes.md`](../../../shared-references/paper-modes.md) §3.
