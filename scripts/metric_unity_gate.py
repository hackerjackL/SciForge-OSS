#!/usr/bin/env python3
"""Cross-artifact metric & numeric unity gate.

Verifies that numbers, metric definitions, optimization directions, and data
hashes stay unified across:
  1. ``TABLE_SOURCES.json`` vs live ``RESULT.json`` (via ``numeric_consistency_gate``)
  2. ``figures/*/figure_audit.json`` ``source_data_sha256`` vs files on disk
  3. ``S2_LADDER.json`` vs ``experiments/full/**/RESULT.json`` & ``ABLATION_LEDGER.json``

Exit codes: 0 = PASS or SKIP, 2 = FAIL.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import numeric_consistency_gate as ncg  # noqa: E402


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_file():
            doc = json.loads(path.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else None
    except Exception:
        return None
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def evaluate(ws: Path) -> dict[str, Any]:
    ws = Path(ws)
    issues: list[dict[str, Any]] = []
    checks_run = 0

    # 1. Table numeric consistency
    t_rep = ncg.check(ws)
    if t_rep["status"] != "SKIP":
        checks_run += 1
        if t_rep["status"] != "PASS":
            for m in t_rep.get("mismatches") or []:
                issues.append({"kind": "table_numeric_mismatch", **m})

    # 2. Figure data-hash provenance
    fig_dir = ws / "figures"
    if fig_dir.is_dir():
        for fa in sorted(fig_dir.glob("*/figure_audit.json")):
            doc = _load_json(fa)
            if not doc or not doc.get("source_data_sha256"):
                continue
            checks_run += 1
            raw_p = str(doc.get("source_data_path") or "")
            cand = Path(raw_p) if raw_p else None
            if cand is not None and not cand.is_absolute():
                cand = (ws / cand) if (ws / cand).exists() else (fa.parent / cand)
            if cand is None or not cand.is_file():
                issues.append({
                    "kind": "stale_figure_data_hash",
                    "figure": fa.parent.name,
                    "reason": "source_data_path_missing",
                    "path": raw_p,
                })
                continue
            actual = _sha256_file(cand)
            if actual != doc["source_data_sha256"]:
                issues.append({
                    "kind": "stale_figure_data_hash",
                    "figure": fa.parent.name,
                    "reason": "sha256_drifted",
                    "expected": doc["source_data_sha256"],
                    "actual": actual,
                })

    # 3. Cross-stage metric & direction unity (S2_LADDER <-> RESULT.json <-> ABLATION_LEDGER)
    audits = ws / ".sciforge" / "audits"
    ladder = _load_json(audits / "S2_LADDER.json")
    ablation = _load_json(audits / "ABLATION_LEDGER.json")
    full_results = sorted((ws / "experiments" / "full").rglob("RESULT.json")) if (ws / "experiments" / "full").is_dir() else []

    if ladder and full_results:
        l_metric = ((ladder.get("metric") or {}).get("name"))
        l_cand = ((ladder.get("fullset") or {}).get("candidate") or {}).get("value")
        if l_metric and l_cand is not None:
            for rf in full_results:
                rdoc = _load_json(rf)
                pm = ((rdoc or {}).get("result_summary") or {}).get("primary_metric") or {}
                if pm.get("metric_name") == l_metric and pm.get("metric_value") is not None:
                    checks_run += 1
                    try:
                        diff = abs(float(l_cand) - float(pm["metric_value"]))
                    except (TypeError, ValueError):
                        diff = 999.0
                    if diff > 1e-4:
                        issues.append({
                            "kind": "ladder_result_value_mismatch",
                            "metric": l_metric,
                            "ladder_value": l_cand,
                            "result_value": pm["metric_value"],
                            "file": str(rf.relative_to(ws)),
                        })

    if ladder and ablation:
        lm = ladder.get("metric") or {}
        am = ablation.get("metric") or {}
        if lm.get("name") and lm.get("name") == am.get("name"):
            checks_run += 1
            if lm.get("direction") and am.get("direction") and lm["direction"] != am["direction"]:
                issues.append({
                    "kind": "metric_direction_contradiction",
                    "metric": lm["name"],
                    "ladder_direction": lm["direction"],
                    "ablation_direction": am["direction"],
                })

    if checks_run == 0:
        return {
            "status": "SKIP",
            "checks_run": 0,
            "issues": [],
            "summary": "No table manifests, figure data hashes, or cross-stage metrics present yet.",
        }

    return {
        "status": "PASS" if not issues else "FAIL",
        "checks_run": checks_run,
        "issues": issues,
        "summary": "All cross-artifact metrics and hashes agree." if not issues else f"{len(issues)} metric unity violation(s) found.",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify cross-artifact metric and numeric unity")
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rep = evaluate(args.workspace)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(f"metric_unity {rep['status']}: {rep['summary']} (checks={rep['checks_run']})")
    return 0 if rep["status"] in ("PASS", "SKIP") else 2


if __name__ == "__main__":
    raise SystemExit(main())
