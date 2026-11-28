#!/usr/bin/env python3
"""Verify that every table cell in .sciforge/audits/TABLE_SOURCES.json matches
the live numeric value and SHA-256 hash on disk.

Exit 0 = PASS or SKIP (when TABLE_SOURCES.json is absent).
Exit 2 = FAIL on hash mismatch, missing source, or rounding/transcription drift.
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


def check(ws: Path) -> dict[str, Any]:
    ws = Path(ws)
    manifest = ws / ".sciforge" / "audits" / "TABLE_SOURCES.json"
    if not manifest.is_file():
        return {"status": "SKIP", "checked": 0, "mismatches": []}

    doc = json.loads(manifest.read_text(encoding="utf-8"))
    entries = doc.get("entries") or []
    mismatches: list[dict[str, Any]] = []
    cache_json: dict[str, dict] = {}

    for e in entries:
        rel = str(e.get("source_file", ""))
        src = Path(rel) if Path(rel).is_absolute() else (ws / rel)
        if not src.is_file():
            mismatches.append({"entry": e, "reason": "source_file_missing"})
            continue
        actual_sha = _sha256_file(src)
        expected_sha = str(e.get("source_sha256", ""))
        if expected_sha and actual_sha != expected_sha:
            mismatches.append({
                "metric": e.get("metric"),
                "reason": "source_sha256_drifted",
                "expected": expected_sha,
                "actual": actual_sha,
            })
            continue
        if rel not in cache_json:
            cache_json[rel] = json.loads(src.read_text(encoding="utf-8"))
        doc = cache_json[rel]
        metrics = dict(doc.get("metrics") or {}) if isinstance(doc.get("metrics"), dict) else {}
        pm = ((doc.get("result_summary") or {}).get("primary_metric")
              if isinstance(doc.get("result_summary"), dict) else None)
        if isinstance(pm, dict) and pm.get("metric_name") and "metric_value" in pm:
            mname = str(pm["metric_name"])
            if mname not in metrics:
                metrics[mname] = pm["metric_value"]
        mk = e.get("metric")
        if mk not in metrics:
            mismatches.append({"metric": mk, "reason": "metric_missing_in_source"})
            continue
        actual_val = float(metrics[mk])
        disp_val = float(e["displayed"])
        dec = int(e.get("decimals", 3))
        tol = 0.5 * (10.0 ** (-dec)) + 1e-12
        if abs(disp_val - actual_val) > tol:
            mismatches.append({
                "metric": mk,
                "reason": "numeric_mismatch",
                "displayed": disp_val,
                "actual": actual_val,
                "tol": tol,
            })

    return {
        "status": "PASS" if not mismatches else "FAIL",
        "checked": len(entries),
        "mismatches": mismatches,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify manuscript table numbers against experiment JSON")
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rep = check(args.workspace)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(f"numeric_consistency: {rep['status']} (checked={rep['checked']}, mismatches={len(rep['mismatches'])})")
    return 0 if rep["status"] in ("PASS", "SKIP") else 2


if __name__ == "__main__":
    raise SystemExit(main())
