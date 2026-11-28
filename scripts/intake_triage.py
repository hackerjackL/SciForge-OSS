#!/usr/bin/env python3
"""Deterministic intake triage — the executable half of /intake-triage.

Scans a workspace root plus ``intake/`` for whatever the user handed over,
classifies it, extracts the user-request ledger, proposes a per-phase routing
plan and writes ``.sciforge/audits/INTAKE_MANIFEST.json`` (+ INTAKE_REPORT.md).

Design rules (mirrors skills/support/intake-triage/SKILL.md):
  * It PLANS; it never weakens a gate. Phases 7-10 and 14-16 are always
    ``re-run`` and ``validate_manifest`` rejects any plan that says otherwise.
  * Machine-verifiable artifacts (results/logs/code/data/bib) may only be
    ``inherit``-ed; narrative artifacts (drafts) are ``inherit-rewrite``.
  * Out-of-scope intakes (wet-lab, clinical, "run COMSOL for me") are flagged
    in ``scope`` and the CLI exits 3 so the host refuses instead of running.

Usage:
  intake_triage.py <workspace> [--write] [--json]     build (and optionally persist)
  intake_triage.py <workspace> --validate             validate an existing manifest

Exit codes: 0 ok, 2 invalid manifest, 3 out-of-scope intake.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = "1.0"
MAX_FILES = 400
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".sciforge", ".agents",
             ".atomcode", "literature", "derivations", "paper", "figures", "methods",
             "audit_report", "results", "output", "tools", "review-stage", "runs"}
CLASSES = ("question", "draft_tex", "draft_md", "code", "data", "results", "logs",
           "figures", "bibliography", "venue_spec", "style_demands", "other")
MACHINE = {"results", "logs", "code", "data", "bibliography"}
PLAN_VALUES = ("inherit", "inherit-rewrite", "re-run", "skip")
# gate-bearing phases: intake may never inherit/skip these (INV: gates unchanged)
ALWAYS_RERUN = ("7", "8", "9", "10", "14", "15", "15.5", "16")
NEVER_SKIP = ALWAYS_RERUN + ("5", "6c", "12", "13")

_CODE = {".py", ".ipynb", ".js", ".ts", ".r", ".jl", ".m", ".cpp", ".c", ".rs", ".go", ".sh"}
_DATA = {".csv", ".tsv", ".parquet", ".npz", ".npy", ".h5", ".hdf5", ".xlsx", ".feather", ".pkl"}
_FIG = {".png", ".jpg", ".jpeg", ".svg", ".pdf", ".eps"}
_LOG = {".log", ".out", ".err"}

# (regex, phase) — first match wins; Chinese + English
_REQ_PHASE = [
    (r"sota|state[- ]of[- ]the[- ]art|beat|outperform|超越|刷榜|打败|领先", "10"),
    (r"citation|reference|bibliograph|doi|引用|参考文献", "15"),
    (r"figure|plot|chart|colou?r|palette|配色|图表|画图|插图", "11"),
    (r"layout|section|appendix|abstract|template|format|page limit|column|排版|格式|附录|章节|篇幅|模板", "13"),
    (r"language|english|chinese|tone|voice|polish|rewrite|语言|中文|英文|润色|改写|语气", "12"),
    (r"review|reviewer|rebuttal|审稿|回复", "14"),
    (r"baseline|ablation|experiment|dataset|seed|run |实验|消融|基线|数据集", "6c"),
    (r"proof|theorem|derive|推导|证明|定理", "6a"),
    (r"question|hypothesis|problem|问题|假设", "1"),
]
_REQ_HINT = re.compile(
    r"\b(must|should|need|please|make|ensure|keep|use|add|remove|fix|polish|run|write|"
    r"avoid|do not|don't|never)\b|必须|需要|请|要求|务必|不要|不得|保持|使用|增加|删除|修复|润色", re.I)
_OUT_OF_SCOPE = [
    (r"wet[- ]?lab|pipett|cell culture|in vivo|animal (?:model|experiment)|patient|clinical trial|"
     r"irb|临床|湿实验|动物实验|患者", "wet-lab/clinical intake is out of scope"),
    (r"run (?:comsol|ansys|abaqus|fluent)[^.\n]{0,40}(?:for me|please)?|"
     r"帮我(?:运行|跑)\s*(?:comsol|ansys|abaqus|fluent)",
     "proprietary-GUI-solver run request is refused (PINN/surrogate target with data is accepted)"),
]
_VENUE = re.compile(r"neurips|icml|iclr|acl|emnlp|cvpr|aaai|nature|science|ieee|acm|elsevier|"
                    r"springer|arxiv|kdd|ijcai|会议|期刊", re.I)


def _read_head(path: Path, n: int = 4000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:n]
    except Exception:
        return ""


def classify(path: Path, rel: str) -> str:
    name, ext = path.name.lower(), path.suffix.lower()
    stem = path.stem.lower()
    if re.fullmatch(r"(problem|question|research[_-]?question|prompt)", stem):
        return "question"
    if re.search(r"request|demand|requirement|instruction|style|要求|需求", stem) and ext in {".md", ".txt"}:
        return "style_demands"
    if ext in {".cls", ".sty"} or re.search(r"venue|cfp|call[_-]for|guideline|author[_-]?instr", name):
        return "venue_spec"
    if ext == ".bib":
        return "bibliography"
    if ext == ".tex":
        return "draft_tex"
    if ext in _LOG or (ext == ".txt" and re.search(r"log|trace|stdout|stderr", stem)):
        return "logs"
    if ext == ".json":
        head = _read_head(path, 2000).lower()
        if re.search(r"result|metric|accuracy|loss|score|baseline", name + head):
            return "results"
        return "data"
    if ext in _CODE:
        return "code"
    if ext in _DATA:
        return "data"
    if ext in _FIG:
        return "figures"
    if ext in {".md", ".txt"}:
        return "draft_md"
    return "other"


def _note(path: Path, cls: str) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    head = _read_head(path, 600) if cls in {"draft_tex", "draft_md", "question", "style_demands",
                                              "venue_spec", "logs", "results"} else ""
    first = next((ln.strip() for ln in head.splitlines() if ln.strip()), "")
    return (f"{size}B" + (f"; {first[:100]}" if first else ""))


def census(ws: Path) -> list[dict]:
    items: list[dict] = []
    roots = [(ws, False)]
    if (ws / "intake").is_dir():
        roots.append((ws / "intake", True))
    seen: set[Path] = set()
    for root, recursive in roots:
        it = root.rglob("*") if recursive else root.iterdir()
        for p in sorted(it):
            if len(items) >= MAX_FILES:
                break
            if not p.is_file() or p in seen or p.name.startswith("."):
                continue
            rel = p.relative_to(ws)
            if any(part in SKIP_DIRS for part in rel.parts[:-1]):
                continue
            if rel.name in {"README.md", "LICENSE", "requirements.txt"} and not recursive:
                continue
            seen.add(p)
            cls = classify(p, rel.as_posix())
            items.append({"class": cls, "path": rel.as_posix(),
                          "trust": "machine-verifiable" if cls in MACHINE else "narrative",
                          "note": _note(p, cls)})
    return items


def request_ledger(ws: Path, items: list[dict]) -> list[dict]:
    sources = [i for i in items if i["class"] in {"style_demands", "question"}]
    ledger: list[dict] = []
    for it in sources:
        text = _read_head(ws / it["path"], 20000)
        for line in text.splitlines():
            s = re.sub(r"^\s*(?:[-*•]|\d+[.)、])\s*", "", line).strip()
            if len(s) < 4 or s.startswith("#"):
                continue
            listy = bool(re.match(r"^\s*(?:[-*•]|\d+[.)、])\s+", line))
            if not (listy or _REQ_HINT.search(s)):
                continue
            phase = "12"
            for rx, ph in _REQ_PHASE:
                if re.search(rx, s, re.I):
                    phase = ph
                    break
            ledger.append({"id": f"R{len(ledger) + 1}", "demand": s[:300], "phase": phase,
                           "source": it["path"]})
    return ledger


def scope_check(ws: Path, items: list[dict]) -> list[dict]:
    flags = []
    for it in items:
        if it["class"] not in {"question", "style_demands", "draft_md", "draft_tex"}:
            continue
        text = _read_head(ws / it["path"], 20000)
        for rx, why in _OUT_OF_SCOPE:
            m = re.search(rx, text, re.I)
            if m:
                flags.append({"path": it["path"], "match": m.group(0)[:60], "reason": why})
    return flags


FALLBACK_PHASE_IDS = [
    "0", "1", "1a", "1b", "4broad", "2", "2.5", "2.5b", "3", "4targeted",
    "5", "6", "6a", "6b", "6c", "7", "8", "9", "10", "11", "12", "13", "14",
    "15", "15.5", "16",
]


def phase_ids() -> list[str]:
    pg = REPO / "kernel" / "config" / "phasegraph.json"
    if pg.is_file():
        g = json.loads(pg.read_text(encoding="utf-8"))
        return [p["id"] for p in g["phases"]]
    return list(FALLBACK_PHASE_IDS)


def phase_plan(classes: set[str], ids: list[str]) -> dict[str, str]:
    plan = {i: "re-run" for i in ids}
    if "bibliography" in classes and "4targeted" in plan:
        plan["4targeted"] = "inherit"      # DOI gate still re-resolves every entry
    if "code" in classes:
        plan["6b"] = "inherit"             # parity/security gates still re-check
    if "results" in classes or "logs" in classes:
        plan["6c"] = "inherit"             # ladder re-runs the baseline
    if "draft_tex" in classes or "draft_md" in classes:
        plan["12"] = "inherit-rewrite"     # rewritten under the voice contract
    if "figures" in classes:
        plan["11"] = "inherit"             # render_audit still runs
    for ph in ALWAYS_RERUN:
        if ph in plan:
            plan[ph] = "re-run"
    return plan


def suggest(items: list[dict], ledger: list[dict], ws: Path) -> dict:
    blob = " ".join(r["demand"] for r in ledger).lower()
    for it in items:
        if it["class"] in {"question", "style_demands"}:
            blob += " " + _read_head(ws / it["path"], 4000).lower()
    sota = bool(re.search(r"sota|state[- ]of[- ]the[- ]art|beat|outperform|超越|刷榜|打败", blob))
    classes = {i["class"] for i in items}
    cm = "sota" if sota else "attribution"
    n_ledger = len(ledger)
    discipline = "strict"
    if re.search(r"quick|draft only|lean|快速|草稿", blob) and "venue_spec" not in classes:
        discipline = "lean"
    elif not (classes & {"venue_spec", "draft_tex"}) and n_ledger == 0:
        discipline = "strict"
    tier = "standard"
    if re.search(r"short|brief|4[- ]page|letter|简短|短文", blob):
        tier = "short"
    elif re.search(r"long|full[- ]length|journal|appendix|长文|期刊|附录", blob):
        tier = "long"
    venue = sorted({m.group(0).lower() for r in ledger for m in [_VENUE.search(r["demand"])] if m})
    return {"claim_mode": cm, "discipline": discipline, "tier": tier, "venue_hints": venue}


def build(ws: Path) -> dict:
    ws = Path(ws).resolve()
    items = census(ws)
    ledger = request_ledger(ws, items)
    classes = {i["class"] for i in items}
    ids = phase_ids()
    return {
        "schema_version": SCHEMA_VERSION,
        "problem_id": _problem_id(ws),
        "census": items,
        "user_requests": ledger,
        "phase_plan": phase_plan(classes, ids),
        "suggested": suggest(items, ledger, ws),
        "scope": {"ok": not scope_check(ws, items), "flags": scope_check(ws, items)},
        "shape": _shape(classes),
    }


def _problem_id(ws: Path) -> str:
    try:
        return (ws / ".sciforge" / "verdicts" / "PROBLEM_HASH.txt").read_text().strip()[:16] or "UNSET"
    except Exception:
        return "UNSET"


def _shape(classes: set[str]) -> str:
    if not classes:
        return "empty"
    if classes <= {"question"}:
        return "bare-question"
    if classes & {"draft_tex", "draft_md"} and classes & {"results", "code", "logs"}:
        return "draft-plus-evidence"
    if classes & {"draft_tex", "draft_md"}:
        return "draft-only"
    if classes & {"results", "code", "logs", "data"}:
        return "evidence-only"
    return "mixed"


def validate_manifest(m: dict, ids: list[str] | None = None) -> list[str]:
    """Return a list of violations (empty == valid)."""
    ids = ids or phase_ids()
    errs: list[str] = []
    if not isinstance(m, dict):
        return ["manifest is not an object"]
    if m.get("schema_version") != SCHEMA_VERSION:
        errs.append(f"schema_version must be {SCHEMA_VERSION}")
    for key in ("census", "user_requests", "phase_plan", "suggested"):
        if key not in m:
            errs.append(f"missing key: {key}")
    for i, c in enumerate(m.get("census") or []):
        if c.get("class") not in CLASSES:
            errs.append(f"census[{i}].class invalid: {c.get('class')!r}")
        want = "machine-verifiable" if c.get("class") in MACHINE else "narrative"
        if c.get("trust") != want:
            errs.append(f"census[{i}] trust {c.get('trust')!r} != {want!r} for class {c.get('class')}")
    rids = [r.get("id") for r in m.get("user_requests") or []]
    if len(rids) != len(set(rids)):
        errs.append("duplicate user_requests ids")
    for r in m.get("user_requests") or []:
        if str(r.get("phase")) not in ids:
            errs.append(f"user_request {r.get('id')} targets unknown phase {r.get('phase')!r}")
    plan = m.get("phase_plan") or {}
    for ph, v in plan.items():
        if ph not in ids:
            errs.append(f"phase_plan unknown phase {ph!r}")
        if v not in PLAN_VALUES:
            errs.append(f"phase_plan[{ph}] invalid value {v!r}")
    for ph in ALWAYS_RERUN:
        if ph in plan and plan[ph] != "re-run":
            errs.append(f"phase {ph} is gate-bearing and must be 're-run', got {plan[ph]!r}")
    for ph in NEVER_SKIP:
        if plan.get(ph) == "skip":
            errs.append(f"phase {ph} may not be skipped by intake")
    sg = m.get("suggested") or {}
    if sg.get("claim_mode") not in ("sota", "attribution"):
        errs.append("suggested.claim_mode must be sota|attribution")
    if sg.get("discipline") not in ("strict", "balanced", "lean"):
        errs.append("suggested.discipline must be strict|balanced|lean")
    if sg.get("tier") not in ("short", "standard", "long"):
        errs.append("suggested.tier must be short|standard|long")
    return errs


def render_report(m: dict) -> str:
    out = ["# Intake Report", "", f"- shape: `{m['shape']}`",
           f"- suggested: `{json.dumps(m['suggested'], ensure_ascii=False)}`",
           f"- scope ok: `{m['scope']['ok']}`", "", "## Census", ""]
    out += [f"- `{c['class']}` {c['path']} ({c['trust']}) — {c['note']}" for c in m["census"]] or ["- (empty)"]
    out += ["", "## User-request ledger", ""]
    out += [f"- {r['id']} → phase {r['phase']}: {r['demand']}" for r in m["user_requests"]] or ["- (none)"]
    out += ["", "## Phase plan", ""]
    out += [f"- {k}: {v}" for k, v in m["phase_plan"].items()]
    for f in m["scope"]["flags"]:
        out.append(f"\n> OUT OF SCOPE: {f['path']} — {f['reason']} (`{f['match']}`)")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    ws = a.workspace.resolve()
    adir = ws / ".sciforge" / "audits"
    vdir = ws / ".sciforge" / "verdicts"
    mf = adir / "INTAKE_MANIFEST.json"
    if a.validate:
        target = mf if mf.is_file() else (vdir / "INTAKE_MANIFEST.json" if (vdir / "INTAKE_MANIFEST.json").is_file() else mf)
        try:
            m = json.loads(target.read_text(encoding="utf-8"))
        except Exception as e:
            print(json.dumps({"verdict": "FAIL", "errors": [f"cannot read {target}: {e}"]}))
            return 2
        errs = validate_manifest(m)
        print(json.dumps({"verdict": "FAIL" if errs else "PASS", "errors": errs}, ensure_ascii=False))
        return 2 if errs else 0
    m = build(ws)
    errs = validate_manifest(m)
    if errs:  # self-check: the builder must never emit an invalid manifest
        print(json.dumps({"verdict": "ERROR", "errors": errs}))
        return 2
    if a.write:
        adir.mkdir(parents=True, exist_ok=True)
        mf.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (adir / "INTAKE_REPORT.md").write_text(render_report(m), encoding="utf-8")
    print(json.dumps(m, indent=2, ensure_ascii=False) if a.json or not a.write
          else json.dumps({"verdict": "PASS", "manifest": str(mf), "shape": m["shape"],
                           "requests": len(m["user_requests"])}, ensure_ascii=False))
    return 0 if m["scope"]["ok"] else 3


if __name__ == "__main__":
    sys.exit(main())
