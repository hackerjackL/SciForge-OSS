#!/usr/bin/env python3
"""SciForge figure recipes — declarative, layout-locked publication plots (v1.6.0).

WHY: the render.py path let the model freely choose legend position, tick style,
band vs bar, label sizes — every figure drifted from every other. A recipe
inverts control: the model supplies DATA + LABELS + a small enum of semantic
choices; the LAYOUT is fixed code shared by every figure in the corpus. This is
the "toolchain unity" the figure-quality contract demands, learned from the
proplot/mplhep/SciencePlots style-registry pattern (one theme object consumed
by all plots) and the journal-figure conventions (error type always labeled,
n always stated, panel letters always (a)(b)(c)).

USAGE (from render_figure.py, or standalone):
    python3 figure_recipes.py spec.recipe.json --out <dir>
    # spec: {"recipe": "line-comparison", "size": "single|full|panel2|panel3",
    #        "x_label": ..., "y_label": ..., "series": [{"name","x","y","err","stat"}],
    #        "log_x": false, "log_y": false, "title": null, "panel_label": null,
    #        "hlines": [...], "annotate": [...]}

RECIPES (each locks geometry, fonts, palette, legend, error semantics):
    line-comparison  multi-series lines, marker+color double encoding,
                     error BANDS (stat: sd|sem|ci95, always labeled)
    bar-grouped      grouped bars, error BARS, value-free axes, category labels
    scatter-fit      points + OLS fit + 95% CI ribbon + R2/r annotation
    heatmap          matrix + Layer-2 colormap + colorbar + optional cell values
    hist-dist        overlaid step histograms/densities per group (alpha-locked)
    forest-plot      effect sizes + CI whiskers + zero line + pooled diamond
    raincloud        half-violin KDE + inner box/IQR + jittered raw points
    calibration      reliability/ROC curve + identity diagonal + score annotation
    pareto           dual-metric scatter + non-dominated Pareto frontier
    confusion        Layer-2 confusion matrix + normalized pct/count contrast cells
    waterfall        ablation marginal delta waterfall (baseline -> steps -> final)
    panel-grid       compose sub-recipes into (a)(b)(c) panels, one shared theme

Every recipe calls sciforge_style.apply_matplotlib_style() first (dopamine
visibility-ordered cycle, black-on-white, Nature floors) and saves output.pdf
in CWD — the same single-entry contract as render.py, minus the freedom.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sciforge_style as st  # noqa: E402
import figure_audit  # noqa: E402  (A10 measured-layout manifest — v1.7.3)

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

SIZE_FIGSIZE = {
    "single": st.figsize_single, "full": st.figsize_full,
    "panel2": lambda: st.figsize_panel(2), "panel3": lambda: st.figsize_panel(3),
}
STAT_LABEL = {"sd": "±1 SD", "sem": "±1 SEM", "ci95": "95% CI"}
RECIPES = {}


def recipe(name):
    def deco(fn):
        RECIPES[name] = fn
        return fn
    return deco


# ---------------- shared frame helpers (the locked degrees of freedom) ----------------

def _fig(spec: dict):
    st.apply_matplotlib_style()
    size = spec.get("size", "single")
    if size not in SIZE_FIGSIZE:
        raise ValueError(f"size must be one of {sorted(SIZE_FIGSIZE)}")
    w, h = SIZE_FIGSIZE[size]()
    fig, ax = plt.subplots(figsize=(w, h))
    ax.set_xlabel(spec.get("x_label", ""))
    ax.set_ylabel(spec.get("y_label", ""))
    ax.set_xscale("log" if spec.get("log_x") else "linear")
    ax.set_yscale("log" if spec.get("log_y") else "linear")
    if spec.get("title"):
        ax.set_title(spec["title"], fontsize=st.NATURE_FLOOR["title"])
    for y in spec.get("hlines", []):
        ax.axhline(y, color=st.TOKENS["ink-soft"], lw=st.LINEWIDTH["secondary"], ls="--")
    for x in spec.get("vlines", []):
        ax.axvline(x, color=st.TOKENS["ink-soft"], lw=st.LINEWIDTH["secondary"], ls="--")
    return fig, ax


def _apply_annotations(ax, spec) -> None:
    """Render callout annotations (`[{x, y, text, dx?, dy?}]`) with halo."""
    if not isinstance(spec, dict):
        return
    for ann in spec.get("annotate") or []:
        if not isinstance(ann, dict) or "x" not in ann or "y" not in ann or not ann.get("text"):
            continue
        dx = float(ann.get("dx", 12))
        dy = float(ann.get("dy", 12))
        ax.annotate(
            str(ann["text"]),
            xy=(float(ann["x"]), float(ann["y"])),
            xytext=(dx, dy),
            textcoords="offset points",
            fontsize=st.NATURE_FLOOR["annotation"],
            color=st.INK_TEXT,
            ha=ann.get("ha", "left" if dx >= 0 else "right"),
            va=ann.get("va", "bottom" if dy >= 0 else "top"),
            arrowprops={"arrowstyle": "->", "color": st.TOKENS["ink-soft"], "lw": 0.9},
            bbox={"boxstyle": "round,pad=0.18", "facecolor": "#FFFFFF", "edgecolor": "none", "alpha": 0.85},
            zorder=6,
        )


def _finish(fig, ax, spec: Path | dict, outdir: Path):
    _apply_annotations(ax, spec)
    if isinstance(spec, dict) and spec.get("legend", True):
        handles, _labels = ax.get_legend_handles_labels()
        if handles:  # forest-plot labels via y-ticks, not a legend — skip cleanly
            st.legend_top(ax, ncol=spec.get("legend_ncols") or min(len(handles), 4))
    if spec.get("panel_label"):
        ax.text(-0.16, 1.08, f"({spec['panel_label']})", transform=ax.transAxes,
                fontsize=st.NATURE_FLOOR["title"], fontweight="bold")
    # categorical x-tick collision fix, run LAST (legend placed, figure laid
    # out). No-op for numeric axes — the gap test never trips on them.
    _fit_xticklabels(fig, ax)
    # cross-axis corner fix (S01 real run): the per-axis fitters above compare
    # labels within one axis only, so an x tick colliding with a y tick near
    # the origin survived them. Runs before the manifest so A10 measures the
    # repaired layout.
    _fit_corner_ticklabels(fig, ax)
    # v1.7.3: measured text boxes for A10 (matplotlib/pdftocairo path-ize
    # text, so the SVG <text> audit never saw recipe figures).
    figure_audit.write_text_layout(fig, outdir)
    fig.savefig(outdir / "output.pdf")
    plt.close(fig)


def _err_label(series, stat):
    return f"{series['name']} ({STAT_LABEL.get(stat, stat)})" if stat else series["name"]


XTICK_MIN_GAP_PX = 6.0  # ~one character of breathing room at 150 dpi


def _fit_yticklabels(fig, ax, floor_pt: float = 5.0):
    """Categorical y-tick labels must never collide vertically (the B07
    forest-plot defect: 14 reaction names stacked into ~2in). Shrink this
    axis's tick font in steps until adjacent label boxes clear, never below
    the print floor — a figure whose labels cannot fit at readable size is
    the wrong figure shape (say so in the caption instead)."""
    for _ in range(8):
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        vis = [t for t in ax.get_yticklabels() if t.get_text()]
        if len(vis) < 2:
            return
        bbs = sorted((t.get_window_extent(renderer=r) for t in vis),
                     key=lambda b: -b.y0)
        if all(bbs[i].y0 - bbs[i + 1].y1 > -1.0 for i in range(len(bbs) - 1)):
            return
        fs = vis[0].get_fontsize()
        if fs <= floor_pt:
            return
        for t in ax.get_yticklabels():
            t.set_fontsize(max(floor_pt, fs - 1.0))


def _xticks_overlap(fig, ax):
    """True when adjacent x-tick labels collide OR crowd horizontally.

    Measured on the real renderer (adapts to label length / font / axis width).
    A strict-overlap test (x1 > x0) is not enough: the ARC-Bench panel-grid case
    had a 0.3px gap between FBA/pFBA/loop — technically disjoint, but it renders
    as an unreadable smear once the figure is scaled into the two-column PDF.
    So adjacent labels must keep at least XTICK_MIN_GAP_PX of clearance.
    """
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    vis = [t for t in ax.get_xticklabels() if t.get_text()]
    if len(vis) < 2:
        return False
    bbs = [t.get_window_extent(renderer=r) for t in vis]
    return any(bbs[i + 1].x0 - bbs[i].x1 < XTICK_MIN_GAP_PX
               for i in range(len(bbs) - 1))


def _fit_xticklabels(fig, ax):
    """Deterministic categorical x-tick fitting (ARC-Bench bar-figure fix).

    Root cause of the v1.7 review finding: every recipe set category labels
    with a bare ``set_xticklabels(groups)`` — when labels are long relative to
    the axis width (``breast_cancer_pca6``, the DGP names, or FBA/pFBA/loop in
    a narrow panel-grid cell) adjacent ticks collide horizontally and render as
    an unreadable smear.

    Fix at the toolchain layer (not per-figure): measure the real renderer
    bounding boxes and, only for THIS axis (so a panel-grid's numeric neighbours
    are untouched), rotate + right-align to clear the collision. Escalate the
    angle (30 → 45 → 60 → 90) and keep the first that clears; if none clears,
    stay vertical (90°) — vertical labels stack and can never overlap
    horizontally, whereas resetting to 0° would reintroduce the smear.
    """
    if not _xticks_overlap(fig, ax):
        return
    for rot in (30, 45, 60, 90):
        for t in ax.get_xticklabels():
            t.set_rotation(rot)
            t.set_ha("right" if rot < 90 else "center")
        if not _xticks_overlap(fig, ax):
            return
    # even 90° reported overlap (only possible with absurdly long labels);
    # keep it vertical — that is the minimum-collision layout.


def _corner_ticks_overlap(fig, ax):
    """True when a tick label box intersects another axis's tick label or title.

    The two existing fitters only compare labels *within* one axis, so they
    never see the axes-corner cases. Two were measured in the S01 real run:
      * tick vs tick — on a narrow numeric range (coverage lives in 0.88-0.96)
        the auto-locator puts a y tick near the origin whose label reaches left
        into the first x tick's label: A10 reported `'0.3' vs '0.88'`
        (scatter-fit) and `'0.075' vs '0.925'` (line-comparison).
      * tick vs axis title — an out-of-range tick (the auto-locator emitted
        `-0.1` for data spanning 0..0.3) sits under the rotated y-axis title:
        A10 reported `'-0.1' vs 'Trimmed-mean coverage (n'`.
    Neither `aspect` nor the per-axis fitters can clear either case, because the
    collision is across axes / against the title rather than between neighbours.
    """
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    xs = [t.get_window_extent(renderer=r) for t in ax.get_xticklabels()
          if t.get_text()]
    ys = [t.get_window_extent(renderer=r) for t in ax.get_yticklabels()
          if t.get_text()]
    titles = [lab.get_window_extent(renderer=r)
              for lab in (ax.xaxis.label, ax.yaxis.label) if lab.get_text()]

    def hit(a, b):
        return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1

    return (any(hit(a, b) for a in xs for b in ys)
            or any(hit(a, t) for a in xs + ys for t in titles))


def _fit_corner_ticklabels(fig, ax):
    """Clear axes-corner label collisions without touching well-spaced figures.

    Two levers, in order of preference:
      1. Clip each numeric axis to its data range. The auto-locator pads the
         limits and can emit a tick outside the data (the `-0.1` above); such a
         tick carries no information and is what reaches under the axis title.
      2. Thin ticks via MaxNLocator (keeps round numbers) when the remaining
         collision is tick-vs-tick crowding near the origin.
    Both are no-ops when nothing overlaps, so a well-spaced figure keeps its
    original ticks and padding. Bounded attempts; if nothing clears it we leave
    the sparsest locator rather than restoring the one that demonstrably failed.
    """
    from matplotlib.ticker import MaxNLocator
    if not _corner_ticks_overlap(fig, ax):
        return
    for axis, getter in ((ax.xaxis, ax.get_xlim), (ax.yaxis, ax.get_ylim)):
        if axis.get_scale() != "linear":
            continue
        locs = [v for v in axis.get_majorticklocs()]
        if not locs:
            continue
        lo, hi = getter()
        span = hi - lo
        if span <= 0:
            continue
        # drop ticks that sit outside the current limits' inner 99%: they are
        # padding artifacts, and they are the ones that collide with the title
        keep = [v for v in locs if lo + 0.005 * span <= v <= hi - 0.005 * span]
        if keep and len(keep) < len(locs):
            axis.set_major_locator(plt.FixedLocator(keep))
    for n in (6, 5, 4, 3):
        if not _corner_ticks_overlap(fig, ax):
            return
        ax.xaxis.set_major_locator(MaxNLocator(nbins=n, prune="lower"))
        ax.yaxis.set_major_locator(MaxNLocator(nbins=n, prune="lower"))
    # nothing cleared it: leave the sparsest locator in place rather than
    # restoring the dense one that demonstrably overlapped.


# ---------------- recipes ----------------

@recipe("line-comparison")
def _line(spec, outdir):
    fig, ax = _fig(spec)
    endpoints = []
    for i, s in enumerate(spec["series"]):
        sty = st.series_style(i)
        x, y = np.asarray(s["x"], float), np.asarray(s["y"], float)
        ax.plot(x, y, marker=sty["marker"], ms=st.MARKER_SIZE_MIN,
                lw=st.LINEWIDTH["primary"], color=sty["color"],
                label=_err_label(s, s.get("stat")))
        if s.get("err") and s.get("stat"):
            st.add_error_band(ax, x, y, np.asarray(s["err"], float), sty["color"])
        if len(x) and len(y):
            endpoints.append((float(x[-1]), float(y[-1]), str(s["name"]), sty["color"]))
    finish_spec = spec
    if spec.get("direct_labels") and endpoints:
        x_lo, x_hi = ax.get_xlim()
        y_lo, y_hi = ax.get_ylim()
        y_span = max(y_hi - y_lo, 1e-6)
        min_gap = 0.08 * y_span
        endpoints.sort(key=lambda item: item[1])
        placed_y: list[float] = []
        for xe, ye, name, color in endpoints:
            y_pos = ye
            if placed_y and y_pos - placed_y[-1] < min_gap:
                y_pos = placed_y[-1] + min_gap
            placed_y.append(y_pos)
            ax.annotate(
                name,
                xy=(xe, ye),
                xytext=(xe + (0.025 * max(x_hi - x_lo, 1e-6) if not spec.get("log_x") else xe * 0.08), y_pos),
                fontsize=st.NATURE_FLOOR["annotation"],
                fontweight="bold",
                color=color,
                va="center",
                ha="left",
                bbox={"boxstyle": "square,pad=0.1", "facecolor": "#FFFFFF", "edgecolor": "none", "alpha": 0.85},
                zorder=5,
            )
        if spec.get("log_x"):
            ax.set_xlim(x_lo, x_hi * 1.4)
        else:
            ax.set_xlim(x_lo, x_hi + 0.22 * max(x_hi - x_lo, 1e-6))
        if spec.get("legend") is not True:
            finish_spec = {**spec, "legend": False}
    _finish(fig, ax, finish_spec, outdir)


@recipe("bar-grouped")
def _bar(spec, outdir):
    fig, ax = _fig(spec)
    groups = spec["groups"]                      # category labels
    series = spec["series"]                      # [{name, values, err?, stat?}]
    n, m = len(groups), len(series)
    width = 0.8 / m
    xs = np.arange(n)
    for j, s in enumerate(series):
        sty = st.series_style(j)
        pos = xs + (j - (m - 1) / 2) * width
        y = np.asarray(s["values"], float)
        e = np.asarray(s["err"], float) if s.get("err") else None
        ax.bar(pos, y, width * 0.9, color=sty["color"], edgecolor=st.stroke_for(sty["color"]),
               linewidth=0.8, yerr=e, capsize=3, error_kw={"lw": st.LINEWIDTH["secondary"]},
               label=_err_label(s, s.get("stat")))
    ax.set_xticks(xs)
    ax.set_xticklabels(groups)
    _finish(fig, ax, spec, outdir)   # _finish runs the collision fit post-layout


@recipe("scatter-fit")
def _scatter(spec, outdir):
    fig, ax = _fig(spec)
    for i, s in enumerate(spec["series"]):
        sty = st.series_style(i)
        x = np.asarray(s["x"], float); y = np.asarray(s["y"], float)
        ax.scatter(x, y, s=st.MARKER_SIZE_MIN ** 1.5, marker=sty["marker"],
                   facecolor=sty["color"], edgecolor=st.stroke_for(sty["color"]),
                   linewidth=0.6, alpha=0.85, label=s["name"])
        if spec.get("fit", True) and len(x) > 2:
            b1, b0 = np.polyfit(x, y, 1)
            xs = np.linspace(x.min(), x.max(), 100)
            y_fit = b0 + b1 * xs
            ax.plot(xs, y_fit, color=sty["color"], lw=st.LINEWIDTH["primary"], ls="--")
            x_mean = float(np.mean(x))
            sxx = float(np.sum((x - x_mean) ** 2))
            if sxx > 0.0:
                resid = y - (b0 + b1 * x)
                s_err = float(np.sqrt(np.sum(resid ** 2) / (len(x) - 2)))
                ci = 1.96 * s_err * np.sqrt(1.0 / len(x) + ((xs - x_mean) ** 2) / sxx)
                ax.fill_between(xs, y_fit - ci, y_fit + ci, color=sty["color"], alpha=0.14, linewidth=0, zorder=1)
            r = np.corrcoef(x, y)[0, 1]
            if spec.get("annotate_r", True):
                ax.annotate(f"r = {r:+.2f} (R² = {r * r:.2f})", xy=(0.02, 0.97 - 0.12 * i),
                            xycoords="axes fraction", fontsize=st.NATURE_FLOOR["annotation"])
    _finish(fig, ax, spec, outdir)


def _cell_contrast_ink(im, val: float) -> str:
    """Choose high-contrast black or white ink from the rendered colormap RGBA luminance."""
    rgba = im.cmap(im.norm(val))
    lum = 0.2126 * float(rgba[0]) + 0.7152 * float(rgba[1]) + 0.0722 * float(rgba[2])
    return "#FFFFFF" if lum < 0.45 else "#000000"


@recipe("heatmap")
def _heatmap(spec, outdir):
    st.apply_matplotlib_style()
    size = spec.get("size", "single")
    w, h = SIZE_FIGSIZE[size]()
    fig, ax = plt.subplots(figsize=(w, h))
    data = np.asarray(spec["matrix"], float)
    cmap = spec.get("colormap", "viridis")
    if cmap not in st.LAYER2_COLORMAPS:
        raise ValueError(f"colormap must be one of {st.LAYER2_COLORMAPS} (Layer 2 rule)")
    im = ax.imshow(data, cmap=cmap, aspect=spec.get("aspect", "auto"),
                   vmin=spec.get("vmin"), vmax=spec.get("vmax"))
    cbar = fig.colorbar(im, ax=ax, pad=0.02)
    cbar.set_label(spec.get("cbar_label", ""))
    cbar.ax.tick_params(labelsize=st.NATURE_FLOOR["tick_label"])
    cbar.set_ticks([]) if spec.get("bare_cbar") else None
    if spec.get("cell_values"):
        for (r, c, v) in spec["cell_values"]:
            ax.text(c, r, str(v), ha="center", va="center",
                    fontsize=st.NATURE_FLOOR["annotation"],
                    color=_cell_contrast_ink(im, float(data[r][c])))
    if spec.get("x_labels"):
        ax.set_xticks(range(len(data[0]))); ax.set_xticklabels(spec["x_labels"],
                                                               fontsize=st.NATURE_FLOOR["tick_label"])
    if spec.get("y_labels"):
        ax.set_yticks(range(len(data))); ax.set_yticklabels(spec["y_labels"],
                                                            fontsize=st.NATURE_FLOOR["tick_label"])
    ax.set_xlabel(spec.get("x_label", "")); ax.set_ylabel(spec.get("y_label", ""))
    if spec.get("panel_label"):
        ax.text(-0.16, 1.08, f"({spec['panel_label']})", transform=ax.transAxes,
                fontsize=st.NATURE_FLOOR["title"], fontweight="bold")
    _fit_yticklabels(fig, ax)   # dense row labels must not stack
    figure_audit.write_text_layout(fig, outdir)  # A10 measured layout (v1.7.3)
    fig.savefig(outdir / "output.pdf")
    plt.close(fig)


@recipe("hist-dist")
def _hist(spec, outdir):
    fig, ax = _fig(spec)
    bins = spec.get("bins", 20)
    for i, s in enumerate(spec["series"]):
        sty = st.series_style(i)
        ax.hist(np.asarray(s["values"], float), bins=bins, histtype="step",
                lw=st.LINEWIDTH["primary"], color=sty["color"],
                label=_err_label(s, None))
    _finish(fig, ax, spec, outdir)


@recipe("forest-plot")
def _forest(spec, outdir):
    fig, ax = _fig(spec)
    rows = spec["rows"]  # [{label, effect, lo, hi}]
    # Geometry adapts to content: the row count is model-supplied, so a fixed
    # single-panel height guaranteed y-label collisions (the ARC-Bench B07
    # Fig-3 finding: 14 rows in 2.625in -> 13/14 labels overlapped). Reserve
    # ~0.32in per row (tick font + breathing room) and grow the figure.
    n_rows = len(rows) + (1 if spec.get("pooled") else 0)
    min_h = 0.32 * n_rows + 0.9  # + margins for xlabel band
    if fig.get_figheight() < min_h:
        fig.set_figheight(min_h)
    ys = np.arange(len(rows))[::-1]
    for y, r in zip(ys, rows):
        sty = st.series_style(0)
        ax.plot([r["lo"], r["hi"]], [y, y], color=st.TOKENS["ink"],
                lw=st.LINEWIDTH["secondary"], solid_capstyle="butt")
        ax.plot([r["lo"], r["lo"]], [y - .12, y + .12], color=st.TOKENS["ink"], lw=1.2)
        ax.plot([r["hi"], r["hi"]], [y - .12, y + .12], color=st.TOKENS["ink"], lw=1.2)
        ax.scatter([r["effect"]], [y], marker="D", s=st.MARKER_SIZE_MIN ** 1.8,
                   color=sty["color"], edgecolor=st.stroke_for(sty["color"]), zorder=3)
    if spec.get("pooled"):
        p = spec["pooled"]
        if not isinstance(p, dict) or not {"effect", "lo", "hi"} <= set(p):
            raise ValueError(
                "forest-plot 'pooled' must be an object {effect, lo, hi} — "
                "a boolean is not a pooled estimate (figure-layout-contract §2)")
        y = -1
        ax.plot([p["lo"], p["hi"]], [y, y], color=st.TOKENS["crimson"], lw=st.LINEWIDTH["primary"])
        w = (p["hi"] - p["lo"]) / 2
        ax.fill([p["effect"] - w, p["effect"], p["effect"] + w, p["effect"]],
                [y, y + .3, y, y - .3], color=st.TOKENS["crimson"],
                edgecolor=st.stroke_for(st.TOKENS["crimson"]))
    ax.axvline(spec.get("null", 0), color=st.TOKENS["ink-soft"], ls="--", lw=1)
    ax.set_yticks(list(ys) + ([-1] if spec.get("pooled") else []))
    ax.set_yticklabels([r["label"] for r in rows] + (["pooled"] if spec.get("pooled") else []),
                       fontsize=st.NATURE_FLOOR["tick_label"])
    ax.set_ylim(-1.8, len(rows) - 0.2)
    _fit_yticklabels(fig, ax)   # many long row labels must not stack
    _finish(fig, ax, spec, outdir)


# ---- page-archetype layout presets (figure-layout-contract.md §3) ----
# Each preset locks GridSpec geometry + subplots_adjust; the model fills content only.
# height_ratios / width_ratios come from the Nature-2026 corpus patterns.
# Geometry notes (tuned against docs/assets/layout-archetype-gallery v2 collisions):
#   hspace must absorb (x-label of this row) + (panel letter of next row);
#   wspace must absorb (y-label of left panel) + (panel letter of right panel);
#   bottom margin is computed at render time from the figure-level legend rows.
LAYOUTS = {
    # equal grid spans: comparable panels must share width/height/gutter (A11)
    "equal-grid":       {"gs": None, "hspace": 1.10, "wspace": 0.55,
                         "aspect": 0.78},
    # P12 / Archetype 3.1: schematic hero 45-60% height + quieter quant row
    # hero x-label + quant-row panel letters need a tall gap between the bands
    "schematic-led":    {"gs": (2, 4), "height_ratios": [2.0, 1.15],
                         "hspace": 0.85, "wspace": 0.70,
                         "hero_span": (0, slice(0, 4)), "hero_frac": (0.45, 0.60),
                         "aspect": 0.72},
    # P15 / Archetype 3.2: one conceptually central panel dominates
    "asymmetric-hero":  {"gs": (2, 4), "height_ratios": [1.0, 1.0],
                         "hspace": 1.00, "wspace": 0.70,
                         "hero_span": (slice(0, 2), 3),
                         "aspect": 0.70},
    # P14 / Archetype 3.4: longitudinal -> forest -> summary, shared legend above
    "clinical-triptych": {"gs": (3, 3), "height_ratios": [1.0, 1.35, 0.8],
                          "hspace": 1.15, "wspace": 0.75,
                          "aspect": 0.95},
}
DEFAULT_LAYOUT = "equal-grid"


def _write_panel_manifest(fig, axes, spec, outdir):
    """Emit panel_layout.json (schema of nature-skills audit_panel_alignment).

    figure_audit.py A11 consumes this to enforce the 1.5 pt shared-edge /
    width / height / gutter tolerance. Comparable groups are inferred from
    equal grid spans; asymmetric heroes are recorded as exemptions.
    """
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    inv = fig.dpi_scale_trans.inverted()
    panels = []
    for i, ax in enumerate(axes):
        if not ax.axison and not ax.get_children():
            continue
        bb = ax.get_window_extent(renderer=r).transformed(inv)
        # convert inches -> pt (1 in = 72 pt)
        panels.append({
            "id": f"p{i}",
            "bbox_pt": {"left": round(bb.x0 * 72, 2), "bottom": round(bb.y0 * 72, 2),
                        "right": round(bb.x1 * 72, 2), "top": round(bb.y1 * 72, 2)},
        })
    layout_name = spec.get("layout", DEFAULT_LAYOUT)
    manifest = {
        "schema_version": 1,
        "figure": {
            "width_pt": round(fig.get_figwidth() * 72, 2),
            "height_pt": round(fig.get_figheight() * 72, 2),
        },
        "panels": panels,
        "layout_preset": layout_name,
        "tolerance_pt": 1.5,
    }
    if layout_name != "equal-grid":
        # Only the hero panel is exempt (it intentionally spans unequal grid
        # cells). Every other panel stays comparable so A11 still enforces the
        # 1.5pt shared-edge/gutter tolerance inside its row/column band —
        # never weaken the global tolerance to hide one intentional exception
        # (figure-layout-contract.md §5).
        hero_idx = 0
        for i, pn in enumerate(spec.get("panels", [])):
            if isinstance(pn, dict) and pn.get("hero"):
                hero_idx = i
                break
        else:
            if layout_name == "asymmetric-hero":
                hero_idx = len(panels) - 1  # hero axes is appended last
        if panels and hero_idx < len(panels):
            manifest["exemptions"] = [{
                "reason": f"layout preset '{layout_name}' hero panel intentionally "
                          f"spans unequal grid cells (figure-layout-contract.md §3)",
                "panels": [panels[hero_idx]["id"]],
            }]
    (outdir / "panel_layout.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")


@recipe("raincloud")
def _raincloud(spec, outdir):
    """Half-violin KDE + inner boxplot + raw points per group (numpy-only KDE)."""
    fig, ax = _fig(spec)
    groups = spec["groups"]  # [{"name": str, "values": [float]}]
    rng = np.random.default_rng(int(spec.get("seed", 42)))
    names = []
    for idx, g in enumerate(groups):
        vals = np.asarray(g["values"], float)
        vals = vals[np.isfinite(vals)]
        names.append(str(g["name"]))
        if len(vals) == 0:
            continue
        sty = st.series_style(idx)
        base_x = float(idx)
        # Silverman rule bandwidth for pure-numpy Gaussian KDE
        std = float(np.std(vals)) or 1e-3
        bw = max(1.06 * std * (len(vals) ** (-0.2)), 1e-3)
        grid = np.linspace(float(vals.min()) - 1.5 * bw, float(vals.max()) + 1.5 * bw, 120)
        diffs = (grid[:, None] - vals[None, :]) / bw
        dens = np.mean(np.exp(-0.5 * diffs * diffs), axis=1) / (bw * np.sqrt(2.0 * np.pi))
        dens = dens / (float(dens.max()) or 1.0) * 0.34
        ax.fill_betweenx(grid, base_x, base_x + dens, color=sty["color"], alpha=0.35, lw=0)
        ax.plot(base_x + dens, grid, color=sty["color"], lw=st.LINEWIDTH["primary"])
        q25, med, q75 = np.percentile(vals, [25, 50, 75])
        ax.plot([base_x - 0.08, base_x - 0.08], [float(vals.min()), float(vals.max())],
                color=st.TOKENS["ink-soft"], lw=st.LINEWIDTH["secondary"])
        ax.add_patch(plt.Rectangle((base_x - 0.14, q25), 0.12, max(q75 - q25, 1e-6),
                                   facecolor=sty["color"], edgecolor=st.TOKENS["ink"],
                                   linewidth=0.8, alpha=0.85, zorder=3))
        ax.plot([base_x - 0.14, base_x - 0.02], [med, med],
                color=st.TOKENS["ink"], lw=st.LINEWIDTH["primary"], zorder=4)
        jitter = rng.uniform(-0.24, -0.17, size=len(vals))
        ax.scatter(base_x + jitter, vals, s=18, color=sty["color"],
                   edgecolor=st.TOKENS["ink"], linewidth=0.4, alpha=0.75, zorder=3)
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels(names)
    _finish(fig, ax, spec, outdir)


@recipe("calibration")
def _calibration(spec, outdir):
    """Reliability / ROC calibration curve with identity diagonal."""
    fig, ax = _fig(spec)
    diag = np.linspace(0.0, 1.0, 50)
    ax.plot(diag, diag, color=st.TOKENS["ink-soft"], lw=st.LINEWIDTH["secondary"],
            ls="--", label=spec.get("diag_label", "Perfect"))
    for i, s in enumerate(spec["series"]):
        sty = st.series_style(i)
        x = np.asarray(s["x"], float)
        y = np.asarray(s["y"], float)
        lbl = _err_label(s, s.get("stat"))
        if s.get("metric_text"):
            lbl = f"{lbl} ({s['metric_text']})"
        ax.plot(x, y, marker=sty["marker"], ms=st.MARKER_SIZE_MIN,
                lw=st.LINEWIDTH["primary"], color=sty["color"], label=lbl)
        if s.get("err"):
            st.add_error_band(ax, x, y, np.asarray(s["err"], float), sty["color"])
    ax.set_xlim(0.0, 1.02)
    ax.set_ylim(0.0, 1.02)
    _finish(fig, ax, spec, outdir)


@recipe("pareto")
def _pareto(spec, outdir):
    """Dual-metric scatter with automatically computed non-dominated Pareto frontier."""
    fig, ax = _fig(spec)
    pts = list(spec["points"])  # [{"name": str, "x": float, "y": float}]
    min_x = bool(spec.get("minimize_x", True))
    min_y = bool(spec.get("minimize_y", True))

    xs = np.array([float(p["x"]) for p in pts], float)
    ys = np.array([float(p["y"]) for p in pts], float)

    def _dom(a_idx: int, b_idx: int) -> bool:
        bx_better = (xs[b_idx] <= xs[a_idx]) if min_x else (xs[b_idx] >= xs[a_idx])
        by_better = (ys[b_idx] <= ys[a_idx]) if min_y else (ys[b_idx] >= ys[a_idx])
        strict = (
            (xs[b_idx] < xs[a_idx] if min_x else xs[b_idx] > xs[a_idx])
            or (ys[b_idx] < ys[a_idx] if min_y else ys[b_idx] > ys[a_idx])
        )
        return bool(bx_better and by_better and strict)

    frontier_idx = [i for i in range(len(pts)) if not any(_dom(i, j) for j in range(len(pts)) if i != j)]
    frontier_idx.sort(key=lambda idx: xs[idx])
    dom_idx = [i for i in range(len(pts)) if i not in set(frontier_idx)]

    if dom_idx:
        ax.scatter(xs[dom_idx], ys[dom_idx], s=42, color=st.TOKENS["ink-soft"],
                   edgecolor=st.TOKENS["ink"], linewidth=0.5, alpha=0.65,
                   label="Dominated", zorder=2)
    if frontier_idx:
        fx, fy = xs[frontier_idx], ys[frontier_idx]
        ax.plot(fx, fy, color=st.TOKENS["blue"], lw=st.LINEWIDTH["primary"],
                ls="-", label="Pareto Frontier", zorder=3)
        ax.scatter(fx, fy, s=64, marker="D", color=st.TOKENS["blue"],
                   edgecolor=st.TOKENS["ink"], linewidth=0.8, zorder=4)
        for idx in frontier_idx:
            ax.annotate(str(pts[idx]["name"]), (xs[idx], ys[idx]),
                        xytext=(4, 5), textcoords="offset points",
                        fontsize=st.NATURE_FLOOR["annotation"])
    _finish(fig, ax, spec, outdir)


@recipe("confusion")
def _confusion(spec, outdir):
    """Normalized confusion matrix with Layer-2 colormap and contrast-safe labels."""
    st.apply_matplotlib_style()
    size = spec.get("size", "single")
    w, h = SIZE_FIGSIZE[size]()
    fig, ax = plt.subplots(figsize=(w, h))
    raw = np.asarray(spec["matrix"], float)
    norm = bool(spec.get("normalize", True))
    if norm:
        row_sums = raw.sum(axis=1, keepdims=True)
        row_sums = np.where(row_sums == 0, 1.0, row_sums)
        disp = raw / row_sums
    else:
        disp = raw
    cmap = spec.get("colormap", "viridis")
    if cmap not in st.LAYER2_COLORMAPS:
        raise ValueError(f"colormap must be one of {st.LAYER2_COLORMAPS}")
    im = ax.imshow(disp, cmap=cmap, aspect="equal",
                   vmin=0.0 if norm else None, vmax=1.0 if norm else None)
    cbar = fig.colorbar(im, ax=ax, pad=0.02)
    cbar.set_label(spec.get("cbar_label", "Proportion" if norm else "Count"))
    cbar.ax.tick_params(labelsize=st.NATURE_FLOOR["tick_label"])

    mid = (float(np.nanmin(disp)) + float(np.nanmax(disp))) / 2.0
    for r in range(raw.shape[0]):
        for c in range(raw.shape[1]):
            txt = f"{disp[r, c] * 100:.1f}%\n({int(raw[r, c])})" if norm else f"{raw[r, c]:.0f}"
            ax.text(c, r, txt, ha="center", va="center",
                    fontsize=max(7, st.NATURE_FLOOR["annotation"] - 1),
                    color="#FFFFFF" if disp[r, c] < mid else "#000000")
    labels = spec.get("labels") or [f"C{i}" for i in range(raw.shape[0])]
    ax.set_xticks(range(len(labels))); ax.set_xticklabels(labels, fontsize=st.NATURE_FLOOR["tick_label"])
    ax.set_yticks(range(len(labels))); ax.set_yticklabels(labels, fontsize=st.NATURE_FLOOR["tick_label"])
    ax.set_xlabel(spec.get("x_label", "Predicted"))
    ax.set_ylabel(spec.get("y_label", "Actual"))
    if spec.get("title"):
        ax.set_title(spec["title"], fontsize=st.NATURE_FLOOR["title"])
    _fit_yticklabels(fig, ax)
    _finish(fig, ax, {**spec, "legend": False}, outdir)


@recipe("waterfall")
def _waterfall(spec, outdir):
    """Ablation marginal contribution waterfall chart."""
    fig, ax = _fig(spec)
    steps = list(spec["steps"])  # [{"label": str, "value": float, "kind": "total|delta"}]
    xs = np.arange(len(steps))
    labels = []
    running = 0.0
    vals_lo, vals_hi = [], []
    for idx, step in enumerate(steps):
        lbl = str(step["label"])
        labels.append(lbl)
        val = float(step["value"])
        kind = str(step.get("kind", "delta" if 0 < idx < len(steps) - 1 else "total"))
        if kind == "total":
            bottom, height = 0.0, val
            running = val
            color = st.TOKENS["teal"]
        else:
            bottom = running if val >= 0 else running + val
            height = abs(val)
            running += val
            color = st.TOKENS["green"] if val >= 0 else st.TOKENS["crimson"]
        ax.bar(idx, height, bottom=bottom, width=0.58, color=color,
               edgecolor=st.TOKENS["ink"], linewidth=0.8, zorder=3)
        top_y = bottom + height
        vals_lo.append(min(bottom, 0.0))
        vals_hi.append(top_y)
        txt = f"{val:.3f}" if kind == "total" else f"{val:+.3f}"
        ax.text(idx, top_y, f" {txt}", ha="center", va="bottom",
                fontsize=st.NATURE_FLOOR["annotation"])
        if idx < len(steps) - 1:
            ax.plot([idx + 0.29, idx + 0.71], [running, running],
                    color=st.TOKENS["ink-soft"], lw=st.LINEWIDTH["secondary"], ls=":")
    hi = max(vals_hi) if vals_hi else 1.0
    lo = min(vals_lo) if vals_lo else 0.0
    span = max(hi - lo, 0.1)
    ax.set_ylim(lo - 0.04 * span, hi + 0.16 * span)
    ax.set_xticks(xs)
    ax.set_xticklabels(labels)
    _finish(fig, ax, {**spec, "legend": False}, outdir)


@recipe("panel-grid")
def _panel(spec, outdir):
    """Compose sub-recipes into a page archetype.

    spec: {"panels":[{"recipe":...,...},...], "cols":2,
           "layout": "equal-grid|schematic-led|asymmetric-hero|clinical-triptych"}
    Each panel gets a/b/c; one shared theme; geometry locked by the layout
    preset (figure-layout-contract.md §3/§4), not by the model.
    """
    panels = spec["panels"]
    layout_name = spec.get("layout", DEFAULT_LAYOUT)
    if layout_name not in LAYOUTS:
        raise ValueError(f"unknown layout '{layout_name}'; available: {sorted(LAYOUTS)}")
    L = LAYOUTS[layout_name]
    cols = spec.get("cols", min(len(panels), 2))
    st.apply_matplotlib_style()

    # Estimate unique legend handles across panels after deduplicating series names.
    uniq_labels: set[str] = set()
    for p in panels:
        if not isinstance(p, dict):
            continue
        if p.get("series"):
            for s in p["series"]:
                if isinstance(s, dict) and s.get("name"):
                    uniq_labels.add(str(s["name"]))
        elif p.get("recipe") == "pareto":
            uniq_labels.update(("Dominated", "Pareto Frontier"))
    est_handles = max(len(uniq_labels), 1 if any(isinstance(p, dict) and p.get("series") for p in panels) else 0)
    ncol_est = min(max(est_handles, 1), 4)
    legend_rows_est = (est_handles + ncol_est - 1) // ncol_est if est_handles else 0
    if spec.get("legend", True) is False:
        legend_rows_est = 0
    xlabel_band = 0.115
    bottom = 0.03 + xlabel_band + legend_rows_est * 0.065 if legend_rows_est else 0.03 + xlabel_band

    # ---- build axes slots from the locked layout preset ----
    if L["gs"] is None:
        rows = (len(panels) + cols - 1) // cols
        fig, axes = plt.subplots(rows, cols,
                                 figsize=st.figsize_full(aspect=L.get("aspect", 0.72)))
        axes = np.atleast_1d(axes).ravel()
        fig.subplots_adjust(hspace=L["hspace"], wspace=L["wspace"],
                            top=0.92, bottom=bottom, left=0.10, right=0.98)
        slots = list(axes)                       # one slot per panel, in order
        hero_slot = None
    else:
        rows, gcols = L["gs"]
        fig = plt.figure(figsize=st.figsize_full(aspect=L.get("aspect", 0.72)))
        gs = fig.add_gridspec(rows, gcols, height_ratios=L.get("height_ratios"),
                              hspace=L["hspace"], wspace=L["wspace"],
                              top=0.92, bottom=bottom, left=0.09, right=0.98)
        hero_span = L.get("hero_span")
        covered = set()
        if hero_span is not None:
            hr, hc = hero_span
            r_rng = range(rows) if isinstance(hr, slice) else [hr]
            c_rng = range(gcols) if isinstance(hc, slice) else [hc]
            covered = {rr * gcols + cc for rr in r_rng for cc in c_rng}
        # free slots first (row-major), hero slot last — content order below
        slots = []
        for r in range(rows):
            for c in range(gcols):
                idx = r * gcols + c
                if idx in covered:
                    continue
                slots.append(fig.add_subplot(gs[r, c]))
        hero_slot = fig.add_subplot(gs[hero_span[0], hero_span[1]]) if hero_span else None

    # ---- assign panels to slots: hero-marked panel takes the hero slot ----
    hero_flag = next((i for i, pn in enumerate(panels) if pn.get("hero")), None)
    assignments = []          # (panel_idx, axes) in spec order
    free = list(slots)
    for i in range(len(panels)):
        if hero_slot is not None and i == hero_flag:
            assignments.append((i, hero_slot))
        elif free:
            assignments.append((i, free.pop(0)))
    for ax in free:           # unused grid cells
        ax.axis("off")

    letters = "abcdefghijklmnopqrstuvwxyz"  # panel hard-cap is 9 (contract §8)
    # Nature multi-panel convention: ONE figure-level legend, not per-panel
    # legends (per-panel legend_top collides with panel letters and the row
    # above's x-labels in a grid). Panels render legend-less; handles merge.
    seen, handles, labels = set(), [], []
    hero_flag = next((j for j, pn in enumerate(panels) if pn.get("hero")), None)
    for i, ax in assignments:
        p = dict(panels[i])
        p.setdefault("size", "panel2" if cols == 2 else "panel3")
        p["panel_label"] = None       # drawn at figure level below (Nature §3.6)
        p["legend"] = False
        is_support = L.get("hero_span") is not None and i != hero_flag
        if is_support:
            # Contract §3.1/§3.2: support panels are quieter than the hero.
            # Drop their axis labels (pattern P3) — the shared legend / hero
            # labels carry the semantics — and use the §6 point-scale type
            # (6-8pt) instead of the single-panel NATURE_FLOOR, which is 2-3x
            # too large for a half-column cell.
            p["x_label"] = ""
            p["y_label"] = ""
            p["quiet"] = True
        else:
            p["x_label_pad"] = 2       # keep hero xlabel clear of the next row
        _render_to_ax(p, ax)
        if is_support:
            # belt-and-braces: clear whatever the sub-recipe set
            ax.set_xlabel(""); ax.set_ylabel("")
            ax.tick_params(labelsize=st.NATURE_FLOOR["tick_label"] * 0.55)
        for h, lab in zip(*ax.get_legend_handles_labels()):
            if lab not in seen:
                seen.add(lab); handles.append(h); labels.append(lab)

    # ---- panel labels: small bold lowercase, top-left OUTSIDE each axes ----
    # Nature §3.6: never large badges, never riding on data/labels.
    for i, ax in assignments:
        ax.text(0.025, 0.965, letters[i], transform=ax.transAxes,
                fontsize=st.NATURE_FLOOR.get("panel_label", 9),
                fontweight="bold", ha="left", va="top",
                zorder=10,
                bbox=dict(boxstyle="square,pad=0.15", facecolor="white",
                          edgecolor="none", alpha=0.85))

    # ---- figure-level legend in the band reserved above ----
    if handles and spec.get("legend", True):
        n_handles = len(handles)
        ncol = min(n_handles, 4)
        fig.legend(handles, labels, loc="lower center",
                   bbox_to_anchor=(0.5, 0.0),
                   ncol=ncol,
                   frameon=False, fontsize=st.NATURE_FLOOR["legend"],
                   markerscale=0.55, borderaxespad=0.1,
                   columnspacing=1.5, handlelength=1.6)
    # ---- categorical x-tick collision fix, AFTER the figure is fully laid
    # out (legend band reserved, axes final). Mid-build measurement gave false
    # negatives — the ARC-Bench panel-grid FBA/pFBA/loop smear rendered because
    # the fit ran before fig.legend shifted the axes. Numeric axes never trip
    # the gap test, so this is a no-op for line/scatter/hist panels.
    for _i, ax in assignments:
        _fit_xticklabels(fig, ax)
        _fit_corner_ticklabels(fig, ax)
    figure_audit.write_text_layout(fig, outdir)  # A10 measured layout (v1.7.3)
    fig.savefig(outdir / "output.pdf")
    _write_panel_manifest(fig, [ax for _, ax in assignments], spec, outdir)
    plt.close(fig)



def _render_to_ax(spec, ax):
    """Single-recipe rendering onto a provided axes (panel-grid reuse)."""
    kind = spec["recipe"]
    if kind == "line-comparison":
        for i, s in enumerate(spec["series"]):
            sty = st.series_style(i)
            x, y = np.asarray(s["x"], float), np.asarray(s["y"], float)
            ax.plot(x, y, marker=sty["marker"], ms=st.MARKER_SIZE_MIN,
                    lw=st.LINEWIDTH["primary"], color=sty["color"],
                    label=_err_label(s, s.get("stat")))
            if s.get("err") and s.get("stat"):
                st.add_error_band(ax, x, y, np.asarray(s["err"], float), sty["color"])
    elif kind == "bar-grouped":
        groups, series = spec["groups"], spec["series"]
        n, m = len(groups), len(series)
        width = 0.8 / m; xs = np.arange(n)
        for j, s in enumerate(series):
            sty = st.series_style(j)
            ax.bar(xs + (j - (m - 1) / 2) * width, np.asarray(s["values"], float),
                   width * 0.9, color=sty["color"],
                   edgecolor=st.stroke_for(sty["color"]), linewidth=0.8,
                   yerr=s.get("err"), capsize=3, label=_err_label(s, s.get("stat")))
        ax.set_xticks(xs); ax.set_xticklabels(groups)
        # NOTE: the collision fit runs at the panel-grid tail (figure fully
        # laid out) — measuring here (mid-build, legend band not yet reserved)
        # gave false negatives. See _panel.
    elif kind == "scatter-fit":
        for i, s in enumerate(spec["series"]):
            sty = st.series_style(i)
            x = np.asarray(s["x"], float); y = np.asarray(s["y"], float)
            ax.scatter(x, y, s=st.MARKER_SIZE_MIN ** 1.5, marker=sty["marker"],
                       facecolor=sty["color"], edgecolor=st.stroke_for(sty["color"]),
                       alpha=0.85, label=s["name"])
            if spec.get("fit", True) and len(x) > 2:  # same regression as the
                b1, b0 = np.polyfit(x, y, 1)          # standalone scatter-fit
                xs = np.linspace(x.min(), x.max(), 100)
                ax.plot(xs, b0 + b1 * xs, color=sty["color"],
                        lw=st.LINEWIDTH["primary"], ls="--")
    elif kind == "hist-dist":
        for i, s in enumerate(spec["series"]):
            sty = st.series_style(i)
            ax.hist(np.asarray(s["values"], float), bins=spec.get("bins", 20),
                    histtype="step", lw=st.LINEWIDTH["primary"], color=sty["color"],
                    label=s["name"])
    elif kind == "calibration":
        diag = np.linspace(0.0, 1.0, 50)
        ax.plot(diag, diag, color=st.TOKENS["ink-soft"], lw=st.LINEWIDTH["secondary"],
                ls="--", label=spec.get("diag_label", "Perfect"))
        for i, s in enumerate(spec["series"]):
            sty = st.series_style(i)
            x = np.asarray(s["x"], float); y = np.asarray(s["y"], float)
            lbl = _err_label(s, s.get("stat"))
            if s.get("metric_text"):
                lbl = f"{lbl} ({s['metric_text']})"
            ax.plot(x, y, marker=sty["marker"], ms=st.MARKER_SIZE_MIN,
                    lw=st.LINEWIDTH["primary"], color=sty["color"], label=lbl)
            if s.get("err"):
                st.add_error_band(ax, x, y, np.asarray(s["err"], float), sty["color"])
        ax.set_xlim(0.0, 1.02); ax.set_ylim(0.0, 1.02)
    elif kind == "pareto":
        pts = list(spec["points"])
        min_x = bool(spec.get("minimize_x", True))
        min_y = bool(spec.get("minimize_y", True))
        xs = np.array([float(p["x"]) for p in pts], float)
        ys = np.array([float(p["y"]) for p in pts], float)
        def _dom(a_i: int, b_i: int) -> bool:
            bx = (xs[b_i] <= xs[a_i]) if min_x else (xs[b_i] >= xs[a_i])
            by = (ys[b_i] <= ys[a_i]) if min_y else (ys[b_i] >= ys[a_i])
            st_cmp = ((xs[b_i] < xs[a_i] if min_x else xs[b_i] > xs[a_i])
                      or (ys[b_i] < ys[a_i] if min_y else ys[b_i] > ys[a_i]))
            return bool(bx and by and st_cmp)
        f_idx = sorted((i for i in range(len(pts)) if not any(_dom(i, j) for j in range(len(pts)) if i != j)),
                       key=lambda idx: xs[idx])
        d_idx = [i for i in range(len(pts)) if i not in set(f_idx)]
        if d_idx:
            ax.scatter(xs[d_idx], ys[d_idx], s=36, color=st.TOKENS["ink-soft"],
                       edgecolor=st.TOKENS["ink"], linewidth=0.5, alpha=0.65, label="Dominated", zorder=2)
        if f_idx:
            ax.plot(xs[f_idx], ys[f_idx], color=st.TOKENS["blue"], lw=st.LINEWIDTH["primary"],
                    label="Pareto Frontier", zorder=3)
            ax.scatter(xs[f_idx], ys[f_idx], s=54, marker="D", color=st.TOKENS["blue"],
                       edgecolor=st.TOKENS["ink"], linewidth=0.8, zorder=4)
    elif kind == "waterfall":
        steps = list(spec["steps"])
        xs = np.arange(len(steps))
        running = 0.0
        for idx, step in enumerate(steps):
            val = float(step["value"])
            skind = str(step.get("kind", "delta" if 0 < idx < len(steps) - 1 else "total"))
            if skind == "total":
                bottom, height = 0.0, val; running = val; col = st.TOKENS["teal"]
            else:
                bottom = running if val >= 0 else running + val; height = abs(val); running += val
                col = st.TOKENS["green"] if val >= 0 else st.TOKENS["crimson"]
            ax.bar(idx, height, bottom=bottom, width=0.58, color=col, edgecolor=st.TOKENS["ink"], linewidth=0.8)
        ax.set_xticks(xs); ax.set_xticklabels([str(s["label"]) for s in steps])
    elif kind == "raincloud":
        groups = spec["groups"]
        rng = np.random.default_rng(int(spec.get("seed", 42)))
        names = []
        for idx, g in enumerate(groups):
            vals = np.asarray(g["values"], float); vals = vals[np.isfinite(vals)]
            names.append(str(g["name"]))
            if not len(vals):
                continue
            sty = st.series_style(idx); base_x = float(idx)
            std = float(np.std(vals)) or 1e-3; bw = max(1.06 * std * (len(vals) ** (-0.2)), 1e-3)
            grid = np.linspace(float(vals.min()) - 1.5 * bw, float(vals.max()) + 1.5 * bw, 80)
            diffs = (grid[:, None] - vals[None, :]) / bw
            dens = np.mean(np.exp(-0.5 * diffs * diffs), axis=1) / (bw * np.sqrt(2.0 * np.pi))
            dens = dens / (float(dens.max()) or 1.0) * 0.34
            ax.fill_betweenx(grid, base_x, base_x + dens, color=sty["color"], alpha=0.35, lw=0)
            ax.plot(base_x + dens, grid, color=sty["color"], lw=st.LINEWIDTH["primary"])
            jitter = rng.uniform(-0.24, -0.17, size=len(vals))
            ax.scatter(base_x + jitter, vals, s=14, color=sty["color"], edgecolor=st.TOKENS["ink"], linewidth=0.4, alpha=0.75)
        ax.set_xticks(range(len(names))); ax.set_xticklabels(names)
    else:
        raise ValueError(
            "panel-grid sub-recipe must be one of "
            "line-comparison/bar-grouped/scatter-fit/hist-dist/calibration/pareto/waterfall/raincloud, "
            f"got {kind}"
        )
    quiet = spec.get("quiet", False)
    fs_ax = st.NATURE_FLOOR["axis_label"] * (0.5 if quiet else 1.0)
    fs_tk = st.NATURE_FLOOR["tick_label"] * (0.55 if quiet else 1.0)
    ax.set_xlabel(spec.get("x_label", ""), fontsize=fs_ax)
    ax.set_ylabel(spec.get("y_label", ""), fontsize=fs_ax)
    ax.tick_params(labelsize=fs_tk)
    if spec.get("log_y"):
        ax.set_yscale("log")
    if spec.get("legend", True) and ax.get_legend_handles_labels()[0]:
        st.legend_top(ax)  # unified with the single-figure path (out-of-axes,
                           # never occludes the data — the panel bug was upper-left)
    if spec.get("panel_label"):
        # inside-axes top-left (Nature convention): a per-panel legend no longer
        # sits above the axes, and outside placement collides with the row
        # above's x-labels in a grid.
        ax.text(0.02, 0.97, f"({spec['panel_label']})", transform=ax.transAxes,
                fontsize=st.NATURE_FLOOR["title"], fontweight="bold", va="top")


def render(spec: dict, outdir: Path) -> None:
    kind = spec.get("recipe")
    if kind not in RECIPES:
        raise ValueError(f"unknown recipe '{kind}'; available: {sorted(RECIPES)}")
    outdir.mkdir(parents=True, exist_ok=True)
    RECIPES[kind](spec, outdir)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("spec", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args(argv)
    spec = json.loads(a.spec.read_text())
    outdir = a.out or a.spec.parent
    render(spec, outdir)
    print(f"OK recipe={spec['recipe']} -> {outdir/'output.pdf'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
