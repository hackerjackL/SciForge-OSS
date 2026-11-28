# Decoupled Figure Routing Contract (Discipline-Agnostic Publication Standard)

> **Single-source deterministic routing table** preventing mixed-tool drift across a paper. Every figure enters Phase 11 through `scripts/plotting/render_figure.py` for dual `output.pdf` + `output.svg` delivery and Nature/NeurIPS/Cell/Science/AAAI/CVPR-grade A1–A10 layout, palette, and typography audits.

## Primary Engine Matrix (One Primary Engine per Figure Class)

| Figure Class | Primary Engine (Default) | Declarative / Rich Spec | Optional Post-Polish / Specialist MCP | Prohibited Mixing |
|---|---|---|---|---|
| **Statistical & Benchmark Data Plots** (curves, bars, scatter, distributions, heatmaps, ROC/calibration, Pareto, confusion, ablation waterfall) | **Matplotlib via `figure_recipes.py`** (`--engine recipe`) | `line-comparison`, `bar-grouped`, `scatter-fit`, `heatmap`, `hist-dist`, `forest-plot`, `raincloud`, `calibration`, `pareto`, `confusion`, `waterfall`, `panel-grid` | `VectorCraft` MCP / `Inkscape` CLI only for vector callout polish after `output.svg` is rendered | Never hand-draw quantitative plots with raw SVG/D2/AI vector tools |
| **System Architecture, Method Pipelines & Algorithms** | **D2 (`method_recipes.py` / `.d2`)** + ELK/Dagre layout | `.method.json` or `.d2` with self-drawn `icons/` | `VectorCraft` MCP or `Inkscape` CLI for Illustrator-grade bezier/layer finishing on exported `output.svg` | Never switch from D2 to Mermaid/Graphviz mid-paper for sibling architecture diagrams |
| **Theoretical & Formal Commutative Diagrams** | **TikZ / `tikz-cd`** (`.tex`) | `spec.tex` standalone -> `pdflatex` + `pdfcrop` | — | Never approximate math commutative arrows in raster editors |
| **3D Biomolecules, Docking & Structural Biology** | **Biomolecular Structure Viewer MCP / PyMOL** | PDB/mmCIF structure + B-factor/pLDDT/pocket coloring | Export high-res vector/PDF panel, compose into `panel-grid` / `composite` | Never draw schematic protein cartoons by hand when coordinate structures exist |
| **2D Chemical Structures & Reaction Mechanisms** | **RDKit** (ACS 1996 styling) | SMILES / Reaction SMARTS -> clean SVG/PDF | Compose via `render_figure.py --engine svg` or `composite` | Never use non-ACS proportions or unvalidated valences |
| **3D Physical / Optical / Experimental Setups** | **Blender (`draw` MCP `blender_render`) / Asymptote** | Scene script -> orthographic publication render | Label overlays in `render_figure.py` (`sciforge_style.py` typography) | Never leave raw viewport screenshots uncropped or off-palette |
| **Compiled Page Visual QA** | **Poppler (`pdftoppm`)** | Render `paper/main.pdf` pages to PNG for orphan/overflow/clipping review | Vision-capable host review against `figure-quality-review.md` | Never ship blind PDFs without page-level visual inspection |

## Mandatory Provenance & Template Rules

1. **Data-to-figure cryptographic provenance**: When rendering a data figure from `RESULT.json` or CSV/JSONL, pass `--data-source <path>` (or set `"data_source"` in `.recipe.json`) so `figure_audit.json` records `source_data_sha256`.
2. **Draft manuscript template lock**: Draft papers generated in Phase 12 use the single unified `elsarticle` template cleanly across all disciplines (`paper-writing` + `paper-compile`), with table cells generated deterministically via `scripts/build_tables.py` and verified by `scripts/numeric_consistency_gate.py`.
3. **Host platform independence**: Optional MCP plugins (`VectorCraft`, `draw`, `science`, `photocraft`) enhance specialist rendering when installed on the host, while the core `render_figure.py` CLI toolchain degrades cleanly using installed FOSS tools (`d2`, `graphviz`, `rsvg-convert`, `inkscape`, `pdflatex`, `matplotlib`).
