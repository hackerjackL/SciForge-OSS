#!/usr/bin/env python3
"""Ouroboros-compatible adaptive dataset profiler (Mode A local / Mode B discovery).

Analyzes local tabular/structured datasets (CSV/TSV/JSONL/JSON/NPZ) before
hypothesis generation & method locking, or emits a structured dataset discovery
plan when the user has not provided local data yet.

Outputs:
  - ``.sciforge/audits/DATA_PROFILE.json``
  - ``data_analysis/DATA_INSIGHT.md``
  - ``.sciforge/refine-logs/data-availability-report.json`` (Ouroboros compatible)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SUPPORTED_EXT = {".csv", ".tsv", ".jsonl", ".json", ".npz"}
_GROUP_COL_RE = re.compile(
    r"(?:^|_)(subject|patient|user|group|scaffold|molecule|mol|batch|site|clinic|participant)(?:_?id)?$",
    re.I,
)
_TIME_COL_RE = re.compile(r"(?:^|_)(time|date|timestamp|datetime|year|epoch|step)(?:_|$)", re.I)
_TARGET_CANDS = ("target", "label", "y", "class", "outcome")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return f"sha256:{h.hexdigest()}"


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    s = str(val).strip()
    if s == "" or s.lower() in ("na", "nan", "null", "none"):
        return None
    try:
        x = float(s)
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def _load_records(path: Path, max_rows: int = 50000) -> tuple[list[str], list[dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            cols = list(reader.fieldnames or [])
            rows: list[dict[str, Any]] = []
            for idx, row in enumerate(reader):
                if idx >= max_rows:
                    break
                rows.append(dict(row))
            return cols, rows
    if ext == ".jsonl":
        rows = []
        cols_set: list[str] = []
        seen = set()
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if idx >= max_rows:
                    break
                ln = line.strip()
                if not ln:
                    continue
                obj = json.loads(ln)
                if isinstance(obj, dict):
                    rows.append(obj)
                    for k in obj:
                        if k not in seen:
                            seen.add(k)
                            cols_set.append(k)
        return cols_set, rows
    if ext == ".json":
        obj = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            rows = obj[:max_rows]
            cols = list(dict.fromkeys(k for r in rows for k in r))
            return cols, rows
        return [], []
    if ext == ".npz":
        import numpy as np
        data = np.load(path, allow_pickle=False)
        cols = list(data.files)
        if not cols:
            return [], []
        n = min(max_rows, len(data[cols[0]]))
        rows = []
        for i in range(n):
            rows.append({c: float(data[c][i]) if getattr(data[c][i], "ndim", 0) == 0 else str(data[c][i][:4]) for c in cols if len(data[c]) > i})
        return cols, rows
    return [], []


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 4:
        return None
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return None
    return num / (dx * dy)


def _skewness(vals: list[float]) -> float:
    n = len(vals)
    if n < 3:
        return 0.0
    m = sum(vals) / n
    var = sum((v - m) ** 2 for v in vals) / n
    sd = math.sqrt(var)
    if sd == 0.0:
        return 0.0
    return sum(((v - m) / sd) ** 3 for v in vals) / n


def _is_monotonic(vals: list[Any]) -> bool:
    nums = [_to_float(v) for v in vals]
    if all(x is not None for x in nums) and len(nums) >= 4:
        clean = [x for x in nums if x is not None]
        return all(clean[i] <= clean[i + 1] for i in range(len(clean) - 1)) and len(set(clean)) > 2
    strs = [str(v).strip() for v in vals if str(v).strip()]
    if len(strs) >= 4 and len(set(strs)) > 2:
        return all(strs[i] <= strs[i + 1] for i in range(len(strs) - 1))
    return False


def profile_dataset(path: Path, *, target_col: str | None = None) -> dict[str, Any]:
    cols, rows = _load_records(path)
    n_rows = len(rows)
    n_cols = len(cols)
    if target_col is None and cols:
        lower_map = {c.lower(): c for c in cols}
        for cand in _TARGET_CANDS:
            if cand in lower_map:
                target_col = lower_map[cand]
                break

    col_stats: dict[str, dict[str, Any]] = {}
    heavy_tail_cols: list[str] = []
    constant_cols: list[str] = []
    group_candidates: list[str] = []
    time_candidates: list[str] = []

    col_values: dict[str, list[Any]] = {c: [r.get(c) for r in rows] for c in cols}
    for c in cols:
        vals = col_values[c]
        non_null = [v for v in vals if v is not None and str(v).strip() != ""]
        miss_rate = round(1.0 - (len(non_null) / n_rows), 4) if n_rows else 0.0
        n_unique = len(set(str(v) for v in non_null))
        nums = [_to_float(v) for v in non_null]
        num_clean = [x for x in nums if x is not None]
        is_numeric = bool(non_null) and (len(num_clean) / len(non_null) >= 0.85)
        skew = round(_skewness(num_clean), 3) if is_numeric and len(num_clean) >= 5 else 0.0
        heavy = is_numeric and abs(skew) >= 2.0
        if heavy:
            heavy_tail_cols.append(c)
        if n_unique <= 1 and n_rows > 1:
            constant_cols.append(c)

        is_group = bool(_GROUP_COL_RE.search(c)) and (1 < n_unique < max(2, int(0.95 * max(n_rows, 1))))
        is_time = bool(_TIME_COL_RE.search(c)) and _is_monotonic(non_null)
        if is_group and c != target_col:
            group_candidates.append(c)
        if is_time and c != target_col:
            time_candidates.append(c)

        dtype = "timestamp" if is_time else ("group_id" if is_group else ("numeric" if is_numeric else "categorical"))
        col_stats[c] = {
            "dtype": dtype,
            "missing_rate": miss_rate,
            "n_unique": n_unique,
            "skewness": skew if is_numeric else None,
            "heavy_tail": heavy,
        }

    # Target imbalance & leakage suspects
    class_imbalance_ratio: float | None = None
    leakage_suspects: list[dict[str, Any]] = []
    if target_col and target_col in col_values and n_rows > 0:
        t_vals = [v for v in col_values[target_col] if v is not None and str(v).strip() != ""]
        t_nums = [_to_float(v) for v in t_vals]
        t_is_num = bool(t_vals) and all(x is not None for x in t_nums)
        counts = Counter(str(v) for v in t_vals)
        if 2 <= len(counts) <= 20:
            most = counts.most_common(1)[0][1]
            least = counts.most_common()[-1][1]
            class_imbalance_ratio = round(most / max(least, 1), 3)

        for c in cols:
            if c == target_col or c in group_candidates or c in time_candidates:
                continue
            if re.search(r"(leak|future_|after_|post_|target_copy|label_copy)", c, re.I):
                leakage_suspects.append({"column": c, "reason": "name_pattern"})
                continue
            if t_is_num:
                paired_x, paired_y = [], []
                for rv, tv in zip(col_values[c], col_values[target_col]):
                    fx, fy = _to_float(rv), _to_float(tv)
                    if fx is not None and fy is not None:
                        paired_x.append(fx)
                        paired_y.append(fy)
                corr = _pearson(paired_x, paired_y)
                if corr is not None and abs(corr) >= 0.96:
                    leakage_suspects.append({"column": c, "reason": f"abs_corr={abs(corr):.3f}"})

    # Duplicate row check
    row_hashes = [hashlib.sha256(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest() for r in rows]
    dup_rate = round(1.0 - (len(set(row_hashes)) / max(n_rows, 1)), 4) if n_rows else 0.0

    # Split recommendation priority: group > temporal > stratified > random
    if group_candidates:
        rec_split = "group_split"
        split_key = group_candidates[0]
        split_rationale = f"Repeated entity identifier '{split_key}' detected; random split leaks entities across folds."
    elif time_candidates:
        rec_split = "temporal_split"
        split_key = time_candidates[0]
        split_rationale = f"Monotonic temporal column '{split_key}' detected; random split causes future-to-past leakage."
    elif class_imbalance_ratio is not None and class_imbalance_ratio >= 5.0:
        rec_split = "stratified_split"
        split_key = target_col
        split_rationale = f"Class imbalance ratio {class_imbalance_ratio}:1 on '{target_col}'; use StratifiedKFold."
    else:
        rec_split = "random_cv"
        split_key = None
        split_rationale = "No entity-group or monotonic time ordering detected."

    power_mde = round(2.8 / math.sqrt(max(n_rows / 2.0, 2.0)), 4)
    return {
        "file": str(path),
        "sha256": _sha256_file(path),
        "n_rows": n_rows,
        "n_cols": n_cols,
        "target_col": target_col,
        "recommended_split": rec_split,
        "split_key": split_key,
        "split_rationale": split_rationale,
        "group_candidates": group_candidates,
        "time_candidates": time_candidates,
        "class_imbalance_ratio": class_imbalance_ratio,
        "heavy_tail_columns": heavy_tail_cols,
        "constant_columns": constant_cols,
        "duplicate_row_rate": dup_rate,
        "leakage_suspects": leakage_suspects,
        "power_mde_80pct": power_mde,
        "columns": col_stats,
    }


def _discover_datasets(ws: Path, data_arg: Path | None) -> list[Path]:
    if data_arg is not None:
        if data_arg.is_file() and data_arg.suffix.lower() in _SUPPORTED_EXT:
            return [data_arg]
        if data_arg.is_dir():
            return sorted(p for p in data_arg.rglob("*") if p.is_file() and p.suffix.lower() in _SUPPORTED_EXT)
        return []
    data_dir = ws / "data"
    if not data_dir.is_dir():
        return []
    return sorted(p for p in data_dir.rglob("*") if p.is_file() and p.suffix.lower() in _SUPPORTED_EXT)


def _recommend_discovery_sources(problem_text: str) -> list[dict[str, str]]:
    low = problem_text.lower()
    recs: list[dict[str, str]] = []
    if any(k in low for k in ("molecule", "protein", "drug", "clinical", "patient", "bio", "gene")):
        recs.append({"source": "MoleculeNet / ChEMBL / PDB / PhysioNet", "reason": "Biomedical or molecular domain keywords"})
    if any(k in low for k in ("time series", "forecast", "temporal", "sensor", "stream", "drift")):
        recs.append({"source": "OpenML / Monash Time Series / UCI HAR", "reason": "Temporal or streaming signals detected"})
    if any(k in low for k in ("theorem", "proof", "bound", "symbolic", "pde", "ode", "equation")):
        recs.append({"source": "SRBench / AI Feynman / ODEBench (or theory-only)", "reason": "Symbolic/analytical problem structure"})
    if not recs:
        recs.append({"source": "OpenML-CC18 / HuggingFace Datasets / UCI ML Repo", "reason": "General benchmark repository match"})
    return recs


def run(ws: Path, *, data_path: Path | None = None, target: str | None = None) -> dict[str, Any]:
    ws = Path(ws)
    (ws / ".sciforge" / "audits").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "refine-logs").mkdir(parents=True, exist_ok=True)
    (ws / "data_analysis").mkdir(parents=True, exist_ok=True)

    files = _discover_datasets(ws, data_path)
    problem_f = ws / "PROBLEM.md"
    problem_text = problem_f.read_text(encoding="utf-8", errors="replace") if problem_f.is_file() else ""

    if files:
        profiles = [profile_dataset(f, target_col=target) for f in files]
        primary = profiles[0]
        score = 0.9
        if primary["n_rows"] < 50:
            score -= 0.25
        if primary["leakage_suspects"]:
            score -= 0.15
        if primary["duplicate_row_rate"] > 0.2:
            score -= 0.1
        overall_score = round(max(0.1, min(1.0, score)), 3)

        report = {
            "schema_version": "1.0",
            "mode": "local_profiled",
            "generated_at": _utc_now(),
            "files_profiled": len(profiles),
            "primary": primary,
            "datasets": profiles,
            "recommended_split": primary["recommended_split"],
            "split_key": primary["split_key"],
            "heavy_tail_columns": primary["heavy_tail_columns"],
            "class_imbalance_ratio": primary["class_imbalance_ratio"],
            "leakage_suspects": primary["leakage_suspects"],
            "power_mde_80pct": primary["power_mde_80pct"],
            "overall_score": overall_score,
        }
        md_lines = [
            "# Data Insight & Profiling Report (`local_profiled`)",
            "",
            f"- Primary file: `{primary['file']}` (`n_rows={primary['n_rows']}`, `n_cols={primary['n_cols']}`)",
            f"- Recommended split (**lock in Phase 5 Method Registry**): `{primary['recommended_split']}`"
            + (f" (key: `{primary['split_key']}`)" if primary["split_key"] else ""),
            f"- Rationale: {primary['split_rationale']}",
            f"- 80%-power MDE (Cohen's d): `{primary['power_mde_80pct']}` | Duplicate row rate: `{primary['duplicate_row_rate']}`",
            f"- Class imbalance ratio: `{primary['class_imbalance_ratio']}` | Heavy-tail cols: `{primary['heavy_tail_columns']}`",
            f"- Leakage suspects (exclude or verify in Phase 7): `{primary['leakage_suspects']}`",
        ]
        avail = {
            "schema_version": "1.0",
            "source": "data_profiler:local_profiled",
            "status": "AVAILABLE",
            "overall_score": overall_score,
            "recommended_split": primary["recommended_split"],
            "gaps": [f"leakage_suspect:{s['column']}" for s in primary["leakage_suspects"]],
            "datasets": [{"name": Path(p["file"]).name, "n_rows": p["n_rows"], "sha256": p["sha256"]} for p in profiles],
        }
    else:
        recs = _recommend_discovery_sources(problem_text)
        report = {
            "schema_version": "1.0",
            "mode": "discovery_required",
            "generated_at": _utc_now(),
            "files_profiled": 0,
            "recommended_split": "pending_dataset",
            "split_key": None,
            "heavy_tail_columns": [],
            "class_imbalance_ratio": None,
            "leakage_suspects": [],
            "discovery_recommendations": recs,
            "overall_score": 0.0,
        }
        md_lines = [
            "# Data Insight & Profiling Report (`discovery_required`)",
            "",
            "No local dataset files were found under `data/` (or `--data`). Proceed with open-dataset retrieval in Phase 4broad/4targeted or mark `theory-only` in `FINAL_PROPOSAL.json`.",
            "",
            "## Suggested Sources",
            *[f"- **{r['source']}** — {r['reason']}" for r in recs],
        ]
        avail = {
            "schema_version": "1.0",
            "source": "data_profiler:discovery_required",
            "status": "pending_discovery",
            "overall_score": 0.0,
            "gaps": ["no_local_dataset_provided"],
            "discovery_recommendations": recs,
        }

    (ws / ".sciforge" / "audits" / "DATA_PROFILE.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (ws / "data_analysis" / "DATA_INSIGHT.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    (ws / ".sciforge" / "refine-logs" / "data-availability-report.json").write_text(
        json.dumps(avail, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ouroboros-compatible adaptive dataset profiler")
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--data", type=Path, default=None, help="Optional dataset file or directory")
    ap.add_argument("--target", default=None, help="Optional target column name")
    ap.add_argument("--json", action="store_true", help="Print full JSON report")
    args = ap.parse_args(argv)

    rep = run(args.workspace, data_path=args.data, target=args.target)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(f"DATA_PROFILE mode={rep['mode']} files={rep['files_profiled']} "
              f"split={rep['recommended_split']} score={rep['overall_score']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
