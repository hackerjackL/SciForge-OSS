---
name: unified-plotting
description: "Render publication-quality vector figures (PDF+SVG) from data or JSON specs — 12 chart types including composite/group layouts (subfigure-grid, panel-2x2, inset-zoom), a CVD-verified high-saturation palette plus viridis/magma colormaps, 16:9 default, Nature readability floor. One entry point `scripts/plotting/render_figure.py` consolidates every diagram engine (d2/graphviz/tikz/SVG) with an embedded Nature-level audit, and enforces the per-section figure budget (Intro≥1, Methods≥1 architecture diagram MANDATORY, Results 2-4) that paper-writing consumes. Phase 11. Invoke when the paper needs figures."
license: MIT
compatibility: "Any Agent Skills host; Python >= 3.10 + matplotlib, numpy, Pillow; optional d2, dot, rsvg-convert, pdftoppm."
allowed-tools: "Read Write Edit Bash Grep Glob"
metadata:
  version: "1.8.1"
  type: meta-skill
  role: figure-renderer-and-spec-generator
---

# Unified Plotting (SciForge-OSS — Dopamine-Enforced, Nature-Grade)

## Quick Reference

- **Purpose**: Render publication-quality vector figures from structured data or declarative specs (`d2` / `dot` / `tex` / `svg` / `.composite.json`).
- **Single Entry Renderer**: `python scripts/plotting/render_figure.py <spec> --out figures/{figure_name}/ --label {figure_name} --caption "..." --strict`
  - Handles preamble injection, palette sanitization, SVG→PDF+SVG dual output, LaTeX snippet emission, and embedded A1–A11 audits (`figure_audit.json`, exit 4 on `--strict` FAIL). Doctor check: `python scripts/plotting/render_figure.py --doctor`.
- **Defaults**: `pdf+svg` dual output, `16:9` landscape, final-width-first sizing (`--width-preset nature-single|nature-double|...`), pure black text `#000000` on `#FFFFFF`, dopamine house palette (Layer 1) / `viridis`/`magma`/`plasma` (Layer 2).
- **Full Specs, Chart Catalog & Budget**: see [`references/chart-catalog-and-budget.md`](references/chart-catalog-and-budget.md), [`figure-quality-contract.md`](../../shared-references/figure-quality-contract.md), [`figure-complexity-contract.md`](../../shared-references/figure-complexity-contract.md), and [`figure-layout-contract.md`](../../shared-references/figure-layout-contract.md).

## Use When

Invoke when generating publication-quality academic figures from data (line, scatter, bar, heatmap, 3D, scientific calibration/Pareto/ablation) or diagram specs (architecture, workflow, topology, commutative, humanities timelines). Not for standalone format conversion.

## Job

Produce self-contained, reproducible vector deliverables (`output.pdf` + `output.svg`) plus preserved source (`render.py` + `input_data.json` for data plots; `spec.d2`/`spec.dot`/`spec.tex`/`source.svg` for diagrams) without manual post-editing.

## Configuration

| Parameter | Default | Rule |
|---|---|---|
| `format` | `pdf+svg` | PDF embedded in LaTeX; SVG for agent review/editing |
| `theme` | `academic` | Always `sciforge_style`; `modern` prohibited (override + warn) |
| `aspect_ratio` | `16:9` | `8in × 4.5in` default; deviations require documented justification |
| `dpi` | `300` | Rasterization steps for composite preview / `pdftoppm` only |
| `color_scheme` | `dopamine` | CVD-verified Layer 1 tokens ([`color-themes.md`](../../shared-references/color-themes.md)) |
| `renderer` | `auto` | Python for data; `d2` for ≥5-node diagrams; `tikz-cd` for commutative; SVG ≤4 nodes only |

## Two-Layer Color Contract

1. **Layer 1 (Categorical / Semantic — Dopamine House Tokens in `scripts/plotting/sciforge_style.py`)**:
   - Text/ground: `ink` `#3A3733`, `ink-soft` `#6E675F`, `canvas` `#FAF8F5`, `surface` `#EDE9E2`, `surface-alt` `#E3DDD3`.
   - Series/semantic fills: `blue` `#93A7BB`, `sage` `#A4B294`, `mauve` `#BDA5A7`, `ochre` `#C4A880`, `taupe` `#B0A292`, `rose` `#D9BCBC`, `slate` `#97A2B2`, `moss` `#A5AB91`, `clay` `#C2A193`.
   - Light fill tokens require `stroke_for()` dark outlines; thin lines/markers use darker tokens (`L* ≤ 62`). Never use `tab10`, `Set2`, Material/Tailwind hexes, or `jet`/`rainbow`/`hsv`.
2. **Layer 2 (Continuous Scalar Fields)**: `viridis` (universal default), `magma`, or `plasma` only. Never mix layers.

## Workflow

1. **Five-Point Figure Contract**: define 1-sentence core conclusion (`claim`), per-panel inferential role, page archetype (`schematic-led`, `asymmetric-hero`, `image-plate`, `clinical-triptych`, `quantitative-grid`), renderer, and export contract before coding.
2. **Skeleton & Engine Selection**:
   - **Data plots**: Python `render.py` calling `apply_matplotlib_style()`, `figsize_full()`/`figsize_single()`/`figsize_panel()`, `series_style(i)`, `add_error_band()`, and `legend_top()`. Print floors at final scale: axis ≥ 16pt, ticks/legend ≥ 13pt, title ≥ 18pt, annotations ≥ 12pt, line ≥ 1.8pt, marker ≥ 7pt.
   - **Diagrams (≥5 nodes)**: `spec.d2` (`render_figure.py spec.d2 --strict`), satisfying `figure-complexity-contract.md` (≥60% self-drawn/recolored CC0 icons, bus-consolidated edges with density ≤ 1.6, ≥2 grouping levels). Fall back to `spec.dot` if `d2` is unavailable; BLOCK ≥5-node diagrams if both are missing.
   - **Composites**: `render_figure.py xxx.composite.json` (≤ 9 panels, bold `(a)(b)(c)…` strip labels, ≥ 2pt gaps, A11 1.5pt alignment).
   - **Figure-1 Overview**: numbered stages, nested containers, recolored icons, metric callouts, single-trunk flow.
3. **Render & Mechanical Audit**: run `render_figure.py ... --strict` (or Python script + audit), inspect `figures/{figure_name}/figure_audit.json` (`PASS`/`WARN`/`FAIL`), and fix every `suggested_fixes` item one issue class per pass.
4. **Caption Discipline**: write captions AFTER final render matching rendered pixels, defining every error band/CI (`±1 SD` / `95% CI` / seeds), without `"Figure"`/`"Table"` prefixes or pipeline jargon.
5. **Visual Self-Review**: vision-capable agents MUST open `figures/{figure_name}/output.svg`, answer the 9-item checklist in `revision_log.md` ([`figure-quality-review.md`](../../shared-references/figure-quality-review.md)), and fix issues at source; text-only agents log `visual-review: skipped-text-only`.
6. **Index & Verdict Mirror**: append `figures/FIGURE_INDEX.md` (with `figure_budget.architecture_diagram_present`) and upsert `.sciforge/verdicts/FIGURE_AUDITS.json` per [`artifact-registry.md`](../../shared-references/artifact-registry.md). See [`references/chart-catalog-and-budget.md`](references/chart-catalog-and-budget.md) for templates and per-section minimums (body min: 7 figures = 1 Related-Work map + 1 Methods diagram + 5–8 Results figures across ≥3 visual grammars).

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only figure_embedding,figure_style
python3 scripts/validate_verdicts.py <workspace>/.sciforge/verdicts/
```

- Verdict artifact(s) this skill must leave schema-valid: `FIGURE_AUDITS.json`.
- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## Boundaries & Output Shape

- Dual `output.pdf` + `output.svg` + preserved source (`render.py`/`input_data.json` or `spec.d2`) + `latex_include.tex` + `figure_audit.json` + `FIGURE_INDEX.md` + `FIGURE_AUDITS.json`.
- Never embed SVGs or rasters in main-text LaTeX; never use un-audited hand-drawn figures; apply the exact same floor to STEM and humanities/arts runs.

## See Also

- [`references/chart-catalog-and-budget.md`](references/chart-catalog-and-budget.md) — supported chart catalog, code/d2/SVG/snippet templates & per-section figure budget
- [`references/recipe-decision-guide.md`](references/recipe-decision-guide.md) — deterministic recipe/engine decision matrix & `recommend_figures.py` workflow
- [`../../shared-references/figure-routing-contract.md`](../../shared-references/figure-routing-contract.md) — single-primary-engine routing & provenance contract
- [`../../shared-references/color-themes.md`](../../shared-references/color-themes.md) — dopamine palette + Layer 2 colormaps
- [`../../shared-references/output-protocol.md`](../../shared-references/output-protocol.md) — versioned writes & manifest contract
