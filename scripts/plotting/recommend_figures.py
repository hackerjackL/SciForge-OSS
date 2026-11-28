#!/usr/bin/env python3
"""Deterministic figure-recipe & placement recommender for SciForge-OSS.

Reads workspace evidence (``DATA_PROFILE.json``, ``S2_LADDER.json``,
``ABLATION_LEDGER.json``, ``RESULT.json``, ``VERIFICATION_ROUTING.json``) and
writes ``.sciforge/audits/FIGURE_PLAN.json`` prescribing exactly which recipe or
engine fits each manuscript section, what statistical annotations are required,
and which visual anti-patterns are prohibited.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_file():
            doc = json.loads(path.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else None
    except Exception:
        return None
    return None


def recommend(ws: Path) -> dict[str, Any]:
    ws = Path(ws)
    vd = ws / ".sciforge" / "verdicts"
    audits = ws / ".sciforge" / "audits"

    profile = _load_json(audits / "DATA_PROFILE.json") or _load_json(vd / "DATA_PROFILE.json") or {}
    routing = _load_json(vd / "VERIFICATION_ROUTING.json") or {}
    ladder = _load_json(audits / "S2_LADDER.json")
    ablation = _load_json(audits / "ABLATION_LEDGER.json")
    results = sorted((ws / "experiments").rglob("RESULT.json")) if (ws / "experiments").is_dir() else []

    route = str(routing.get("route") or "hybrid").lower()
    recs: list[dict[str, Any]] = [
        {
            "id": "fig_related_map",
            "section": "Related Work",
            "recipe_or_engine": "d2 (taxonomy/challenge-vs-ours map)",
            "role": "Position method against prior limitations",
            "why": "Required Related Work landscape map.",
            "required_annotations": ["prior_work_families", "open_gaps", "ours_position"],
            "anti_patterns": ["raw text box grid with >1.6 edge density", "prose wall without map"],
        }
    ]

    if route == "theory-only":
        recs.append({
            "id": "fig_theory_diagram",
            "section": "Theory / Method",
            "recipe_or_engine": "tikz-cd / d2",
            "role": "Theorem dependency & proof structure",
            "why": "Theory-only route focuses on invariant spaces and lemma dependencies.",
            "required_annotations": ["assumptions", "lemma_dependencies", "theorem_conclusion"],
            "anti_patterns": ["raster diagram"],
        })
    else:
        recs.append({
            "id": "fig_architecture",
            "section": "Methods",
            "recipe_or_engine": "method (method_recipes.py / d2 --layout elk)",
            "role": "End-to-end method architecture & data flow",
            "why": "Mandatory Zone-1 architecture diagram with self-drawn icons/containers.",
            "required_annotations": ["module_containers", "data_flow_arrows", "legend"],
            "anti_patterns": ["AI-direct SVG with >=5 nodes", "unbounded arrow crossing"],
        })

    # Inspect metrics and data profile signals
    metric_names: set[str] = set()
    seeds_seen = 1
    for rf in results:
        doc = _load_json(rf) or {}
        for k in (doc.get("metrics") or {}):
            metric_names.add(str(k).lower())
        pm = ((doc.get("result_summary") or {}).get("primary_metric") or {})
        if pm.get("metric_name"):
            metric_names.add(str(pm["metric_name"]).lower())
        s_val = doc.get("seeds_used") or len(doc.get("seeds") or [])
        seeds_seen = max(seeds_seen, int(s_val or 1))
    if ladder:
        l_name = (ladder.get("metric") or {}).get("name")
        if l_name:
            metric_names.add(str(l_name).lower())

    p_primary = profile.get("primary") if isinstance(profile.get("primary"), dict) else {}
    heavy_cols = profile.get("heavy_tail_columns")
    if heavy_cols is None:
        heavy_cols = p_primary.get("heavy_tail_columns") or []
    imbalance = profile.get("class_imbalance_ratio")
    if imbalance is None:
        imbalance = p_primary.get("class_imbalance_ratio")

    if heavy_cols or seeds_seen >= 3:
        recs.append({
            "id": "fig_distribution",
            "section": "Results",
            "recipe_or_engine": "raincloud (figure_recipes.py)",
            "role": "Distribution & spread across seeds/heavy-tail conditions",
            "why": "Heavy-tailed features or >=3 seeds detected; bare bars hide spread and multimodality.",
            "required_annotations": ["sample_n", "median_iqr", "raw_points"],
            "anti_patterns": ["dynamite bar chart without individual samples"],
        })
    elif ladder or results:
        recs.append({
            "id": "fig_main_comparison",
            "section": "Results",
            "recipe_or_engine": "bar-grouped (figure_recipes.py)",
            "role": "Baseline vs candidate headline comparison",
            "why": "Categorical comparison across methods/conditions.",
            "required_annotations": ["stat=sd|sem|ci95", "baseline_reference"],
            "anti_patterns": ["missing error bars"],
        })

    if imbalance is not None or any(k in m for m in metric_names for k in ("auc", "ece", "brier", "f1", "acc", "roc", "calibrat")):
        recs.append({
            "id": "fig_calibration",
            "section": "Results",
            "recipe_or_engine": "calibration (figure_recipes.py)",
            "role": "Calibration reliability / ROC operating trade-off",
            "why": "Classification or imbalance signals require probability/threshold calibration audit.",
            "required_annotations": ["identity_diagonal", "ECE_or_AUC"],
            "anti_patterns": ["threshold-only accuracy without calibration"],
        })
        recs.append({
            "id": "fig_confusion",
            "section": "Results",
            "recipe_or_engine": "confusion (figure_recipes.py)",
            "role": "Per-class error breakdown",
            "why": "Class-level false positives/negatives under imbalance.",
            "required_annotations": ["row_normalized_pct", "raw_counts", "Layer2_colormap"],
            "anti_patterns": ["unnormalized counts without percentages"],
        })

    if ablation or (results and not any(r["id"] == "fig_main_comparison" for r in recs)):
        recs.append({
            "id": "fig_ablation_waterfall",
            "section": "Results (Ablation)",
            "recipe_or_engine": "waterfall (figure_recipes.py)",
            "role": "Marginal contribution of each proposed component",
            "why": "ABLATION_LEDGER present: waterfall quantifies cumulative delta vs final model.",
            "required_annotations": ["baseline_total", "signed_component_deltas", "full_total"],
            "anti_patterns": ["disconnected unordered bars masking step deltas"],
        })

    if len(metric_names) >= 2 and any(k in m for m in metric_names for k in ("latency", "time", "cost", "mem", "param", "flops", "throughput", "error", "loss")):
        recs.append({
            "id": "fig_pareto",
            "section": "Results (Efficiency)",
            "recipe_or_engine": "pareto (figure_recipes.py)",
            "role": "Accuracy-vs-cost non-dominated Pareto frontier",
            "why": "Performance and compute/latency metrics co-exist; show joint trade-off frontier.",
            "required_annotations": ["frontier_curve", "dominated_baseline_points"],
            "anti_patterns": ["reporting accuracy gains without cost axis"],
        })

    if seeds_seen >= 3 or ladder:
        recs.append({
            "id": "fig_forest_effect",
            "section": "Results / Discussion",
            "recipe_or_engine": "forest-plot (figure_recipes.py)",
            "role": "Per-seed / per-subgroup effect size & 95% CI",
            "why": "Multi-seed robustness and pooled effect interval visualization.",
            "required_annotations": ["null_vertical_line", "ci95_whiskers", "pooled_diamond"],
            "anti_patterns": ["pooled mean hiding subgroup reversal"],
        })

    plan = {
        "schema_version": "1.0",
        "route": route,
        "signals": {
            "heavy_tail_columns": heavy_cols,
            "class_imbalance_ratio": imbalance,
            "seeds_seen": seeds_seen,
            "metrics_detected": sorted(metric_names),
            "has_ablation": ablation is not None,
            "has_ladder": ladder is not None,
        },
        "recommendations": recs,
    }
    audits.mkdir(parents=True, exist_ok=True)
    (audits / "FIGURE_PLAN.json").write_text(
        json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return plan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic figure recipe recommender")
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    plan = recommend(args.workspace)
    if args.json:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
    else:
        print(f"FIGURE_PLAN route={plan['route']} recommendations={len(plan['recommendations'])}")
        for r in plan["recommendations"]:
            print(f"  - [{r['section']}] {r['recipe_or_engine']} :: {r['role']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
