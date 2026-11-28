# Plotting Recipe & Engine Decision Matrix (`unified-plotting` Reference)

> Run `python scripts/plotting/recommend_figures.py <workspace> --json` before Phase 11 to emit `.sciforge/audits/FIGURE_PLAN.json` automatically from `DATA_PROFILE.json`, `S2_LADDER.json`, `ABLATION_LEDGER.json`, and `RESULT.json`.

## 1. When to Use Which Recipe or Engine

| Signal / What You Are Showing | Use This Recipe / Engine | Best Section | Mandatory Annotations | Forbidden Anti-Pattern |
|---|---|---|---|---|
| Training loss / scaling law / parameter sweep over ordered X | `line-comparison` (`figure_recipes.py`) | Results | `stat=sd\|sem\|ci95`, `n` seeds, shaded error band | Bar chart over continuous ordered steps |
| Discrete methods/baselines across ≤ 6 categories | `bar-grouped` (`figure_recipes.py`) | Results | Error bars + `stat`, baseline line if applicable | Dynamite bar without error bars on heavy-tail data |
| Heavy-tailed, multimodal, or ≥ 3-seed per-group spreads | `raincloud` (`figure_recipes.py`) | Results | Half-violin KDE + IQR box + raw jittered points | Bare mean bar hiding variance or outliers |
| Probability calibration, ROC, or PR reliability | `calibration` (`figure_recipes.py`) | Results | Identity dashed line + `ECE` / `AUC` metric label | Threshold accuracy without reliability curve under class imbalance |
| Multi-objective accuracy vs latency/cost/params trade-off | `pareto` (`figure_recipes.py`) | Results (Efficiency) | Non-dominated frontier curve + dominated points | Single-metric gain claim hiding compute blowup |
| Multi-class error structure / imbalance diagnosis | `confusion` (`figure_recipes.py`) | Results | Row-normalized `%` + raw count + Layer-2 colormap | Unnormalized raw matrix on imbalanced classes |
| Marginal component deltas from ablation suite | `waterfall` (`figure_recipes.py`) | Results (Ablation) | Baseline total + signed `Δ` bars + full total | Unordered disconnected ablation bars |
| Per-seed or per-subgroup effect sizes with CIs | `forest-plot` (`figure_recipes.py`) | Results / Discussion | Null vertical line + 95% CI whiskers + pooled diamond | Pooled mean hiding subgroup sign reversal |
| Pairwise correlation / sensitivity grid | `heatmap` (`figure_recipes.py`) | Results | Layer-2 (`viridis`/`magma`/`plasma`/`cividis`) + colorbar | `jet`/`rainbow` colormaps |
| Linear / monotonic X–Y empirical relation | `scatter-fit` (`figure_recipes.py`) | Results | OLS fit line + Pearson `r` annotation | Scatter without fit/correlation summary |
| Prior-work gap landscape | `d2` (`--layout dagre\|elk`) | Related Work | Problem axes, open challenges, ours highlighted | Text wall with no positioning figure |
| System / model / experimental pipeline | `method` / `d2` (+ optional `VectorCraft` polish) | Methods | Containers, labeled tensor/data flows, custom SVG icons | Hand-assembled SVG for ≥ 5 nodes |
| Theorem dependency / commutative algebra | `tikz-cd` (`.tex`) | Theory | Domain/codomain objects, exact morphism labels | Raster schematic arrows |
| Protein pocket / 3D structure / docking pose | `Biomolecular Structure Viewer` / `PyMOL` | Results / Mechanism | Chain/residue callouts, B-factor or pLDDT scale | Hand-drawn protein ribbons |
| Chemical synthesis / reaction mechanisms | `RDKit` (ACS 1996 styling) | Methods / Results | Stereochemistry, atom conservation labels | Stretched non-ACS bond lengths |

## 2. Composite Multi-Panel Rules

- Combine complementary evidence into `panel-grid` (`equal-grid`, `schematic-led`, `asymmetric-hero`, `clinical-triptych`) — cap at 9 panels, one shared figure legend, lowercase `(a)(b)(c)` labels outside data ink.
- Always pass `--data-source <RESULT.json or data.csv>` to `render_figure.py` for data plots so `figure_audit.json` records `source_data_sha256` (verified downstream by `scripts/metric_unity_gate.py`).
