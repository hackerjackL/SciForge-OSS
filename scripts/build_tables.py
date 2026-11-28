#!/usr/bin/env python3
"""Deterministic LaTeX table builder + numeric provenance manifest.

Reads experimental result JSON files (``experiments/full/**/RESULT.json`` or
``--input``) and renders ``paper/tables/main_results.tex`` alongside
``.sciforge/audits/TABLE_SOURCES.json`` so prose/table numbers are 100% traced
back to machine JSON metrics (zero hand-typing errors).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def _tex_escape(text: str) -> str:
    return text.replace("_", r"\_").replace("%", r"\%").replace("&", r"\&")


def build_tables(ws: Path, *, inputs: list[Path] | None = None, decimals: int = 3) -> dict[str, Any]:
    ws = Path(ws)
    result_files = list(inputs) if inputs else sorted((ws / "experiments" / "full").rglob("RESULT.json"))
    rows: list[dict[str, Any]] = []
    metric_keys: list[str] = []

    for rf in result_files:
        if not rf.is_file():
            continue
        doc = json.loads(rf.read_text(encoding="utf-8"))
        raw_metrics = doc.get("metrics") if isinstance(doc.get("metrics"), dict) else {}
        metrics: dict[str, Any] = dict(raw_metrics)
        pm = ((doc.get("result_summary") or {}).get("primary_metric")
              if isinstance(doc.get("result_summary"), dict) else None)
        if isinstance(pm, dict) and pm.get("metric_name") and "metric_value" in pm:
            mname = str(pm["metric_name"])
            if mname not in metrics:
                metrics[mname] = pm["metric_value"]
        if not metrics:
            continue
        label = str(doc.get("group") or doc.get("experiment_id") or rf.parent.name)
        sha = _sha256_file(rf)
        rel_src = rf.relative_to(ws).as_posix() if rf.is_relative_to(ws) else str(rf)
        entry_metrics: dict[str, tuple[float, str]] = {}
        for k, v in metrics.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                val = float(v)
                entry_metrics[k] = (val, f"{val:.{decimals}f}")
                if k not in metric_keys:
                    metric_keys.append(k)
        if entry_metrics:
            rows.append({"label": label, "source_file": rel_src, "source_sha256": sha, "metrics": entry_metrics})

    if not rows or not metric_keys:
        return {"ok": False, "reason": "no numeric RESULT.json metrics found", "rows": 0}

    # Build LaTeX table + exact TABLE_SOURCES provenance
    col_spec = "l" + "r" * len(metric_keys)
    header = "Method & " + " & ".join(_tex_escape(k) for k in metric_keys) + r" \\"
    tex_lines = [
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Quantitative comparison generated directly from verified experiment artifacts.}\label{tab:main}",
        rf"\begin{{tabular}}{{{col_spec}}}",
        r"\toprule",
        header,
        r"\midrule",
    ]
    sources_entries: list[dict[str, Any]] = []
    for row in rows:
        cells = [_tex_escape(row["label"])]
        for mk in metric_keys:
            if mk in row["metrics"]:
                raw_val, disp = row["metrics"][mk]
                cells.append(disp)
                sources_entries.append({
                    "table": "tab:main",
                    "row": row["label"],
                    "metric": mk,
                    "displayed": disp,
                    "raw_value": raw_val,
                    "decimals": decimals,
                    "source_file": row["source_file"],
                    "source_sha256": row["source_sha256"],
                })
            else:
                cells.append("--")
        tex_lines.append(" & ".join(cells) + r" \\")
    tex_lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])

    tex_out = ws / "paper" / "tables" / "main_results.tex"
    tex_out.parent.mkdir(parents=True, exist_ok=True)
    tex_out.write_text("\n".join(tex_lines), encoding="utf-8")

    manifest = {
        "schema_version": "1.0",
        "table_file": "paper/tables/main_results.tex",
        "entries": sources_entries,
    }
    man_out = ws / ".sciforge" / "audits" / "TABLE_SOURCES.json"
    man_out.parent.mkdir(parents=True, exist_ok=True)
    man_out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "table_file": str(tex_out),
        "manifest_file": str(man_out),
        "rows": len(rows),
        "entries": len(sources_entries),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate LaTeX tables and provenance manifest from RESULT.json")
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--input", dest="inputs", action="append", type=Path, default=None)
    ap.add_argument("--decimals", type=int, default=3)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rep = build_tables(args.workspace, inputs=args.inputs, decimals=args.decimals)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(f"build_tables: {'OK' if rep.get('ok') else 'EMPTY'} rows={rep.get('rows', 0)}")
    return 0 if rep.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
