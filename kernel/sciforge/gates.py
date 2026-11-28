"""Mechanical gates enforced IN the control flow (S04).

Design lesson from ScienceDiscovery/AI-Scientist v2: quality checks that live in
prose are advisory; checks that block a state transition are real. Here:

- gate validation runs at every phase boundary and at wrap-up; a failing gate
  prevents boundary_committed from being written (the phase stays IN_PROGRESS).
- verdicts must validate against schemas via scripts/validate_verdicts.py (subprocess).
- security_scan.py gates every agent-authored experiment script BEFORE dispatch.
- figure embedding + renderer audit gate (check_figure_embedding --require-renderer).
- wrap-up: validate_verdicts --strict --require-complete + sciforge_audit.

Low-capability models can still produce bad content; they cannot *advance* past a gate.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _root():
    """The repo root for gate scripts. Evolution runs pass SCIFORGE_REPO=scratch
    checkout so gates measure the PATCHED tree (S16); normal runs use the real repo."""
    return Path(os.environ.get("SCIFORGE_REPO", REPO_ROOT))


# ---------------------------------------------------------------------------
# Discipline tiers (v1.7.1): severity ∝ consequence × post-hoc undetectability.
#   strict    — every gate hard (submission-grade venues, weak-model hosts)
#   balanced  — default: undetectable-class hard; cosmetic-class disclosed
#   lean      — strong-model hosts: only undetectable-class gates hard
#                 (fabrication/leakage/ladder/integrity/citation/compile-ERROR);
#                 cosmetic class (zero-warning compile, page band, AIGC counts,
#                 aspect ratios) becomes WARN + disclosure, never a loopback.
# The tier is a RUN flag (RUNSTATE flags.discipline / SCIFORGE_DISCIPLINE),
# re-injected by the bundle at every boundary — never left to model memory.
# ---------------------------------------------------------------------------
TIERS = ("strict", "balanced", "lean")


def _first_run_started_payload(ws: Path) -> dict | None:
    """Read only the FIRST `run_started` event payload (tamper-resistant trust source)."""
    ev_path = Path(ws) / ".sciforge" / "events.ndjson"
    if not ev_path.is_file():
        return None
    try:
        for line in ev_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            ev = json.loads(line)
            if isinstance(ev, dict) and ev.get("kind") == "run_started":
                pl = ev.get("payload")
                return pl if isinstance(pl, dict) else {}
    except Exception:
        return None
    return None


def discipline(ws: Path) -> str:
    pl = _first_run_started_payload(ws)
    if pl is not None:
        t = pl.get("discipline") or (pl.get("flags") or {}).get("discipline")
        if t in TIERS:
            return t
    try:
        d = json.loads((Path(ws) / ".sciforge" / "RUNSTATE.json").read_text())
        t = (d.get("data") or d).get("flags", {}).get("discipline")
        if t in TIERS:
            return t
    except Exception:
        pass
    t = os.environ.get("SCIFORGE_DISCIPLINE", "")
    # default strict = the release baseline (matches pipeline.start default);
    # balanced/lean are explicit opt-ins.
    return t if t in TIERS else "strict"


def cosmetic_hard(ws: Path) -> bool:
    """True when cosmetic-class checks are HARD (strict tier only)."""
    return discipline(ws) == "strict"


def run_py(script: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(_root() / script), *args],
                          capture_output=True, text=True, timeout=900)


def validate_verdicts(ws: Path, strict: bool = False, require_complete: bool = False) -> dict:
    vd = ws / ".sciforge" / "verdicts"
    if not vd.exists():
        return {"gate": "validate_verdicts", "status": "PASS", "note": "no verdicts dir yet"}
    args = [str(vd)]
    if strict:
        args.append("--strict")
    if require_complete:
        args += ["--require-complete"]
    p = run_py("scripts/validate_verdicts.py", args)
    return {"gate": "validate_verdicts", "status": "PASS" if p.returncode == 0 else "FAIL",
            "exit": p.returncode, "output": (p.stdout + p.stderr)[-4000:]}


def security_scan_script(script_path: Path) -> dict:
    p = run_py("scripts/security_scan.py", [str(script_path)])
    return {"gate": "security_scan", "status": "PASS" if p.returncode == 0 else "BLOCKED",
            "target": str(script_path), "exit": p.returncode, "output": (p.stdout + p.stderr)[-4000:]}


# The boundary pass set — the SAME three states commit_boundary() enforces
# (pipeline.py: "anything that is not a clean pass/skip blocks the boundary"
# filters on status not in ("PASS", "SKIP", "NOT_APPLICABLE")). NOT_APPLICABLE
# is a first-class verdict state in this system, not an outlier:
# scripts/validate_verdicts.py carries it in SIX_STATE_VERDICTS, pipeline.SEV
# scores it, and the kernel itself EMITS it for a routing-skipped phase
# ("phase N/A on route", pipeline.run_phase). A composite gate below therefore
# aggregates its sub-checks against the same set commit_boundary will use, so
# the two can never disagree about the same run. No sub-check can currently
# report NOT_APPLICABLE — every mapping is a returncode / stdout marker folded
# into PASS/SKIP/FAIL — so today this only removes a latent divergence: if a
# future sub-gate gains a NOT_APPLICABLE branch, it must be able to pass a
# boundary it legitimately has nothing to check (as commit_boundary already
# allows) instead of being silently refused by a two-state aggregation.
BOUNDARY_PASS = ("PASS", "SKIP", "NOT_APPLICABLE")


ALLOWED_MARKER_VERDICTS = frozenset({
    "PASS", "ACCEPT", "OK", "CLEAN", "SKIP", "NOT_APPLICABLE",
    "COMPLETED", "SUBMISSION_READY", "READY", "MINOR_REV",
})


def _blindspot_cap(ws: Path) -> tuple[float | None, str]:
    """Read BLINDSPOT_CHECK.json and derive any effective_score cap.
    Fatal unresolved blindspot -> cap 5.0; severe unresolved -> cap 6.0.
    """
    bp = _find_verdict(ws, "BLINDSPOT_CHECK.json")
    if bp is None:
        bf = Path(ws) / ".sciforge" / "audits" / "BLINDSPOT_CHECK.json"
        bp = bf if bf.is_file() else None
    if bp is None:
        return None, ""
    try:
        doc = json.loads(bp.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return 5.0, "BLINDSPOT_CHECK.json unreadable"
    if not isinstance(doc, dict):
        return 5.0, "BLINDSPOT_CHECK.json is not a JSON object"
    if "effective_score_cap" in doc and doc["effective_score_cap"] is not None:
        try:
            return float(doc["effective_score_cap"]), "explicit blindspot cap"
        except (TypeError, ValueError):
            pass
    if int(doc.get("fatal_unresolved", 0) or 0) > 0:
        return 5.0, f"fatal_unresolved={doc.get('fatal_unresolved')}"
    clear = {"checked_clear", "not_applicable", "pass", "resolved", "clear", "ok"}
    modes = doc.get("failure_modes_checked") or []
    fatal_hits = [
        str(m.get("mode") or "?") for m in modes
        if isinstance(m, dict)
        and str(m.get("severity") or "").lower() == "fatal"
        and str(m.get("verdict") or "").lower() not in clear
    ]
    if fatal_hits:
        return 5.0, f"unresolved fatal blindspot(s): {', '.join(fatal_hits[:3])}"
    severe_hits = [
        str(m.get("mode") or "?") for m in modes
        if isinstance(m, dict)
        and str(m.get("severity") or "").lower() == "severe"
        and str(m.get("verdict") or "").lower() not in clear
    ]
    if severe_hits:
        return 6.0, f"unresolved severe blindspot(s): {', '.join(severe_hits[:3])}"
    return None, ""


def _rebuttal_plan_completed(plan: dict) -> bool:
    if not isinstance(plan, dict):
        return False
    st = str(plan.get("status") or "").strip().lower()
    if st in ("completed", "done", "executed", "addressed", "resolved", "pass"):
        return True
    if st in ("pending", "seeded", "open"):
        return False
    resps = plan.get("responses")
    if isinstance(resps, list) and len(resps) > 0:
        return True
    tasks = plan.get("tasks")
    if isinstance(tasks, list) and tasks:
        return all(
            isinstance(t, dict)
            and str(t.get("status") or "").strip().lower() in ("completed", "done", "executed", "skipped")
            for t in tasks
        )
    return False


def review_gate(ws: Path) -> dict:
    """Phase 14 mechanical gate: enforce blindspot cap + completed rebuttal."""
    rv_path = _find_verdict(ws, "REVIEW_STATE.json")
    if rv_path is None:
        return {"gate": "review_gate", "status": "FAIL",
                "note": "REVIEW_STATE.json absent"}
    try:
        rv = json.loads(rv_path.read_text(encoding="utf-8", errors="replace"))
    except Exception as e:
        return {"gate": "review_gate", "status": "FAIL",
                "note": f"REVIEW_STATE.json unreadable: {e}"}
    if not isinstance(rv, dict):
        return {"gate": "review_gate", "status": "FAIL",
                "note": "REVIEW_STATE.json is not a JSON object"}
    try:
        raw_score = float(rv.get("last_score") or 0.0)
    except (TypeError, ValueError):
        raw_score = 0.0
    cap, cap_reason = _blindspot_cap(ws)
    eff = min(raw_score, cap) if cap is not None else raw_score
    if eff < 6.0:
        return {
            "gate": "review_gate",
            "status": "FAIL",
            "raw_score": raw_score,
            "cap": cap,
            "effective_score": eff,
            "note": f"effective_score={eff} < 6.0 ({cap_reason or 'below review bar'})",
        }
    meta = rv.get("meta_review") if isinstance(rv.get("meta_review"), dict) else {}
    pending_rebuttal = (
        str(meta.get("decision") or "").upper() == "PENDING_REBUTTAL"
        or bool(rv.get("rebuttal_required"))
    )
    if pending_rebuttal:
        rp_path = Path(ws) / ".sciforge" / "audits" / "REBUTTAL_PLAN.json"
        if not rp_path.is_file():
            return {"gate": "review_gate", "status": "FAIL",
                    "note": "rebuttal_required/PENDING_REBUTTAL without REBUTTAL_PLAN.json"}
        try:
            rp = json.loads(rp_path.read_text(encoding="utf-8", errors="replace"))
        except Exception as e:
            return {"gate": "review_gate", "status": "FAIL",
                    "note": f"REBUTTAL_PLAN.json unreadable: {e}"}
        if not _rebuttal_plan_completed(rp):
            return {"gate": "review_gate", "status": "FAIL",
                    "note": "REBUTTAL_PLAN.json is still an unexecuted seed/placeholder under PENDING_REBUTTAL"}
    return {"gate": "review_gate", "status": "PASS",
            "effective_score": eff, "cap": cap}


def figure_gates(ws: Path, *, phase: str | None = None) -> dict:
    # Phase 11 runs BEFORE Phase 12 writes paper/main.tex. When paper/main.tex
    # does not exist yet at Phase 11, validate renderer provenance under
    # figures/ (or FIGURE_AUDITS.json NOT_APPLICABLE) instead of deadlocking
    # on a not-yet-written manuscript. Full embedding runs at wrap-up / whenever
    # paper/main.tex exists.
    if phase == "11" and not (ws / "paper" / "main.tex").is_file():
        fa = _find_verdict(ws, "FIGURE_AUDITS.json")
        if fa:
            try:
                fad = json.loads(fa.read_text())
                if isinstance(fad, dict) and fad.get("verdict") == "NOT_APPLICABLE":
                    return {"gate": "figures_embedded_via_renderer",
                            "status": "NOT_APPLICABLE",
                            "checks": {"pre_manuscript_figures": {"status": "NOT_APPLICABLE"}}}
            except Exception:
                pass
        fig_root = ws / "figures"
        rendered = sorted({p.parent for pat in ("*/output.pdf", "*/output.svg")
                           for p in fig_root.glob(pat)}) if fig_root.is_dir() else []
        if not rendered:
            return {"gate": "figures_embedded_via_renderer", "status": "FAIL",
                    "checks": {"pre_manuscript_figures": {
                        "status": "FAIL",
                        "note": "no rendered figures found under figures/*/output.{pdf,svg}"}}}
        bad = []
        for fdir in rendered:
            aud = fdir / "figure_audit.json"
            if not aud.is_file():
                bad.append(f"{fdir.name}: missing figure_audit.json")
                continue
            try:
                ad = json.loads(aud.read_text())
                if not isinstance(ad, dict) or str(ad.get("verdict", "")).upper() not in ALLOWED_MARKER_VERDICTS:
                    bad.append(f"{fdir.name}: figure_audit verdict={ad.get('verdict') if isinstance(ad, dict) else 'invalid'}")
            except Exception:
                bad.append(f"{fdir.name}: unreadable figure_audit.json")
        checks = {"pre_manuscript_figures": {
            "status": "FAIL" if bad else "PASS",
            "rendered": len(rendered),
            "note": "; ".join(bad) if bad else "renderer provenance verified; embedding runs once paper/main.tex exists",
        }}
        ok = all(c["status"] in BOUNDARY_PASS for c in checks.values())
        return {"gate": "figures_embedded_via_renderer",
                "status": "PASS" if ok else "FAIL", "checks": checks}
    # BUG-5 workaround: the script's first arg is paper_dir (must contain main.tex),
    # not the workspace root; figures live at ws/figures in the canonical layout.
    p = run_py("scripts/check_figure_embedding.py",
               [str(ws / "paper"), "--require-renderer", "--figures-dir", str(ws / "figures")])
    checks = {"embedded_via_renderer":
              {"status": "PASS" if p.returncode == 0 else "FAIL",
               "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}}
    # v1.7.1 presentation gate: figures follow their citation, vector-only in
    # the body, >=3 distinct visual grammars (Nature-grade mandate).
    s = run_py("scripts/figure_style_gate.py", [str(ws)])
    checks["presentation"] = {
        "status": "SKIP" if "figure_style SKIP" in (s.stdout + s.stderr)
        else ("PASS" if s.returncode == 0 else "FAIL"),
        "exit": s.returncode, "output": (s.stdout + s.stderr)[-2000:]}
    ok = all(c["status"] in BOUNDARY_PASS for c in checks.values())
    return {"gate": "figures_embedded_via_renderer", "status": "PASS" if ok else "FAIL",
            "exit": p.returncode, "checks": checks,
            "output": (p.stdout + p.stderr)[-2000:]}


def wrap_up_gates(ws: Path) -> dict:
    # v1.7: ScientistTwo completeness audit (§3.7) — reward-hacking scan +
    # method↔code parity. SKIP only when no experiment claims exist to audit.
    p = run_py("scripts/s2_audit.py", [str(ws), "--quiet"])
    s2_status = "SKIP" if "s2_audit SKIP" in (p.stdout + p.stderr) else \
                ("PASS" if p.returncode == 0 else "FAIL")
    h = run_py("scripts/workspace_hygiene.py", [str(ws)])
    hy_status = "SKIP" if "hygiene SKIP" in (h.stdout + h.stderr) else \
                ("PASS" if h.returncode == 0 else "FAIL")
    # v1.7.1: the S01-class lie (a final report claiming completion the
    # workspace does not contain) is now physically impossible at wrap-up.
    c = run_py("scripts/completion_gate.py", [str(ws)])
    c_status = "SKIP" if "completion_gate SKIP" in (c.stdout + c.stderr) else \
               ("PASS" if c.returncode == 0 else "FAIL")
    # v1.7.2 (XScientist ARA adapted): claims must stay anchored to
    # hash-stable experiment nodes — a result edited after anchoring breaks
    # the claim-to-evidence triangle.
    ca = run_py("scripts/claim_anchor_gate.py", [str(ws)])
    ca_status = "SKIP" if "claim_anchor SKIP" in (ca.stdout + ca.stderr) else \
                ("PASS" if ca.returncode == 0 else "FAIL")
    checks = {
        "verdicts_complete": validate_verdicts(ws, strict=True, require_complete=True),
        "pipeline_audit": {"gate": "sciforge_audit",
                           **({"status": "PASS"} if not (ws / ".sciforge").exists() else
                              {"status": "SKIP", "note": "audit CLI invocation deferred to host"})},
        "figures": figure_gates(ws),
        "s2_completeness_audit": {"gate": "s2_audit", "status": s2_status,
                                  "exit": p.returncode,
                                  "output": (p.stdout + p.stderr)[-2000:]},
        "workspace_hygiene": {"gate": "workspace_hygiene", "status": hy_status,
                              "exit": h.returncode,
                              "output": (h.stdout + h.stderr)[-2000:]},
        "completion_truth": {"gate": "completion_gate", "status": c_status,
                             "exit": c.returncode,
                             "output": (c.stdout + c.stderr)[-2000:]},
        "claim_anchors": {"gate": "claim_anchor_gate", "status": ca_status,
                          "exit": ca.returncode,
                          "output": (ca.stdout + ca.stderr)[-2000:]},
    }
    ok = all(c["status"] in BOUNDARY_PASS for c in checks.values())
    return {"gate": "wrap_up", "status": "PASS" if ok else "FAIL", "checks": checks}


def check(ws: Path, gate: dict, phase: str) -> dict:
    """Dispatch one phasegraph gate spec. Returns verdict dict; status != PASS blocks advance."""
    kind = gate.get("check")
    if kind == "file":
        target = ws / gate["path"]
        return {"gate": f"file:{gate['path']}", "status": "PASS" if target.exists() else "FAIL"}
    if kind == "verdict_field":
        # search workspace flat verdicts + stage dirs + experiments/** for the file
        cand = _find_verdict(ws, gate["path"])
        if cand is None:
            return {"gate": gate["path"], "status": "FAIL", "note": "missing verdict file"}
        try:
            data = json.loads(cand.read_text())
        except json.JSONDecodeError:
            return {"gate": gate["path"], "status": "FAIL", "note": "unparseable verdict"}
        val = _get_path(data, gate["field"])
        op = gate.get("op", "==")
        want = gate.get("value", "__ABSENT__")
        if val is None:
            return {"gate": gate["path"], "status": "FAIL", "note": f"field {gate['field']} absent"}
        if want == "__ABSENT__":
            # BUG-4 (DEMO-RK4): a gate that names a field but no value asserts
            # *presence-and-truthiness*, never `== None` (which can never PASS).
            passed = bool(val) and val not in (False, "FAIL", "BLOCKED", "ERROR")
            return {"gate": gate["path"], "status": "PASS" if passed else "FAIL",
                    "actual": val, "required": "truthy (no value declared)"}
        passed = _cmp(val, op, want) if op != "==" else val == want
        return {"gate": gate["path"], "status": "PASS" if passed else "FAIL",
                "actual": val, "required": f"{op} {want}"}
    if kind == "hash":
        hp = ws / gate["path"]
        if not hp.exists():
            return {"gate": gate["path"], "status": "FAIL", "note": "hash lock missing"}
        txt = hp.read_text().strip()
        if txt.startswith("BLOCKED"):
            return {"gate": gate["path"], "status": "FAIL", "note": txt}
        ok = len(txt) == 64 and all(c in "0123456789abcdef" for c in txt)
        return {"gate": gate["path"], "status": "PASS" if ok else "FAIL"}
    if kind == "hash_match":  # INV-G1: problem anchor unchanged
        hp = ws / gate["path"]
        rs_file = ws / ".sciforge" / "RUNSTATE.json"
        if not hp.exists():
            return {"gate": "INV-G1", "status": "FAIL"}
        try:
            import hashlib
            pl = _first_run_started_payload(ws)
            locked = (pl or {}).get("problem_hash")
            if not locked and rs_file.exists():
                locked = json.loads(rs_file.read_text()).get("problem_hash")
            actual = hp.read_text().strip()
            pf = ws / "PROBLEM.md"
            file_digest = hashlib.sha256(pf.read_bytes()).hexdigest() if pf.is_file() else actual
            ok = bool(locked) and actual == locked and file_digest == locked
            return {"gate": "INV-G1", "status": "PASS" if ok else "FAIL"}
        except Exception as e:
            return {"gate": "INV-G1", "status": "FAIL", "note": str(e)}
    if kind == "command":
        name = gate["cmd"]
        if name == "fantasy_gate":
            p = run_py("scripts/fantasy_gate.py", [str(ws), "--write-verdict"])
            return {"gate": "fantasy_gate", "status": "PASS" if p.returncode == 0 else "FAIL",
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-1500:]}
        if name == "citation_support":
            p = run_py("scripts/citation_support.py", [str(ws), "--write-verdict"])
            return {"gate": "citation_support", "status": "PASS" if p.returncode == 0 else "FAIL",
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "submission_ready":
            # v1.7.1: the Zone-2 bar as a tier (READY/MINOR_REV/MAJOR_REV/
            # NOT_READY); MAJOR+ blocks the 15.5 boundary, MINOR_REV passes
            # with disclosure (the user bar is "minor-revision submittable").
            p = run_py("scripts/submission_ready.py", [str(ws), "--write-verdict"])
            status = "PASS" if p.returncode == 0 else \
                     ("WARN" if p.returncode == 1 else "FAIL")
            return {"gate": "submission_ready", "status": status,
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "workspace_hygiene":
            # v1.7.1: the run must read like a GitHub repo (no stray logs/json,
            # no caches, no empty dirs, README index present)
            p = run_py("scripts/workspace_hygiene.py", [str(ws)])
            status = "SKIP" if "hygiene SKIP" in (p.stdout + p.stderr) else \
                     ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "workspace_hygiene", "status": status,
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "figure_style":
            # v1.7.1: figures follow their citation, vector-only body embeds,
            # >=3 distinct visual grammars
            p = run_py("scripts/figure_style_gate.py", [str(ws)])
            status = "SKIP" if "figure_style SKIP" in (p.stdout + p.stderr) else \
                     ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "figure_style", "status": status,
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "doi_gate":
            # v1.7.1 user mandate: every reference carries a DOI that resolves
            # to a retrievable BibTeX record; unresolvable => dropped, not kept
            p = run_py("scripts/doi_gate.py", [str(ws), "--write-verdict"])
            status = "SKIP" if "doi_gate SKIP" in (p.stdout + p.stderr) else \
                     ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "doi_gate", "status": status,
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "arb_verify":
            p = run_py("scripts/arb_verify.py", [str(ws)])
            return {"gate": "arb_verify", "status": "PASS" if p.returncode == 0 else "FAIL",
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-1500:]}
        if name == "idea_viability":
            p = run_py("scripts/idea_viability_gate.py", [str(ws), "--write-postmortem"])
            out = p.stdout + p.stderr
            status = "SKIP" if "idea_viability SKIP" in out else ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "idea_viability", "status": status,
                    "exit": p.returncode, "output": out[-1500:]}
        if name == "metric_unity":
            p = run_py("scripts/metric_unity_gate.py", [str(ws)])
            out = p.stdout + p.stderr
            status = "SKIP" if "metric_unity SKIP" in out else ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "metric_unity", "status": status,
                    "exit": p.returncode, "output": out[-1500:]}
        if name == "formal_verifier":
            specs: list[Path] = []
            ob_root = ws / ".sciforge" / "audits" / "PROOF_OBLIGATIONS.json"
            if ob_root.is_file():
                specs.append(ob_root)
            deriv_dir = ws / "derivations"
            if deriv_dir.is_dir():
                specs.extend(sorted(deriv_dir.rglob("obligations.json")))
            if not specs:
                return {"gate": "formal_verifier", "status": "SKIP",
                        "note": "no formal obligations spec present"}
            for spec_path in specs:
                p = run_py("scripts/verifiers/formal_verifier.py",
                           [str(spec_path), "--backend", "auto"])
                if p.returncode != 0:
                    return {"gate": "formal_verifier", "status": "FAIL",
                            "exit": p.returncode, "spec": str(spec_path.relative_to(ws)),
                            "output": (p.stdout + p.stderr)[-1500:]}
            return {"gate": "formal_verifier", "status": "PASS",
                    "specs_checked": len(specs)}
        if name == "dep_gate":
            p = run_py("scripts/dep_gate.py", [str(ws)])
            return {"gate": "dep_gate", "status": "PASS" if p.returncode == 0 else "FAIL",
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "smoke_gate":
            # smoke_gate exits 0 for PASS, WARN and SKIP alike: WARN is a
            # disclosure ("re-execution was not possible — no script hash, no
            # sandbox, script gone"), deliberately non-blocking so that runs
            # whose .SMOKE.json predates the hash contract are not stranded.
            # Exit code alone would fold that disclosure into a bare PASS, so
            # read the gate's own verdict and carry it into the boundary
            # record (events.ndjson) where it stays auditable. `status` keeps
            # the exit-code meaning: WARN must not become a boundary refusal,
            # which is what commit_boundary would do with it.
            p = run_py("scripts/smoke_gate.py", [str(ws), "--json"])
            out = p.stdout + p.stderr
            rec: dict = {"gate": "smoke_gate",
                         "status": "PASS" if p.returncode == 0 else "FAIL",
                         "exit": p.returncode, "output": out[-1500:]}
            try:
                doc = json.loads(p.stdout)
            except Exception:
                doc = None
            if isinstance(doc, dict):
                gv = doc.get("verdict")
                if gv in ("PASS", "WARN", "SKIP"):
                    rec["smoke_verdict"] = gv
                reasons = doc.get("reason_codes") or []
                if gv == "WARN" and reasons:
                    rec["smoke_disclosure"] = ",".join(str(r) for r in reasons[:8])
            return rec
        if name == "s2_ladder":
            # v1.7 ScientistTwo §3.2: subset→full ladder + 3-state critic at 6c
            p = run_py("scripts/s2_ladder_gate.py", [str(ws)])
            out = p.stdout + p.stderr
            status = "SKIP" if "s2_ladder SKIP" in out else \
                     ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "s2_ladder", "status": status,
                    "exit": p.returncode, "output": out[-1500:]}
        if name == "s2_ablation":
            # v1.7 ScientistTwo §3.4: 5-6 ablation plans + strict AblCritic at 10
            p = run_py("scripts/s2_ablation_gate.py", [str(ws)])
            out = p.stdout + p.stderr
            status = "SKIP" if "s2_ablation SKIP" in out else \
                     ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "s2_ablation", "status": status,
                    "exit": p.returncode, "output": out[-1500:]}
        if name == "integrity_monitor":
            # v1.7.1 AAR fusion: pre-execution semantic integrity gate (D1/D2/D3,
            # fail-closed LLM tier). SKIP when the run declares no scored suite.
            from .s2 import monitor as mon_mod
            prov = None
            try:
                from .providers import Providers
                prov = Providers(workspace=ws)  # per-call usage -> .sciforge/USAGE_LOG.jsonl
            except Exception:
                prov = None
            status, doc = mon_mod.evaluate(ws, providers=prov)
            return {"gate": "integrity_monitor", "status": status,
                    "decision": doc.get("decision"),
                    "violations": doc.get("violations", [])[:5],
                    "output": json.dumps(doc)[:1500]}
        if name == "gap_gate":
            p = run_py("scripts/gap_gate.py", [str(ws)])
            return {"gate": "gap_gate", "status": "PASS" if p.returncode == 0 else "FAIL",
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "validate_verdicts":
            r = validate_verdicts(ws, strict=True, require_complete=False)
            r["phase"] = phase
            return r
        if name == "security_scan":
            # B5 fix (v1.6): the phasegraph declares security_scan at the 6b/6c
            # boundaries ("agent-authored experiment scripts before dispatch") —
            # the kernel now ENFORCES it: every agent-authored script under
            # src/ and experiments/ must pass the static scan before either
            # experiment boundary can commit. No scripts yet = SKIP (legit,
            # e.g. theory-only never reaches here).
            roots = [ws / "src", ws / "experiments"]
            scripts = sorted({p for r in roots if r.is_dir() for p in r.rglob("*.py")})
            if not scripts:
                return {"gate": "security_scan", "status": "SKIP",
                        "note": "no agent-authored scripts present"}
            violations = []
            for s in scripts:
                r = security_scan_script(s)
                if r["status"] != "PASS":
                    violations.append({"script": str(s.relative_to(ws)),
                                       "detail": r["output"][-500:]})
            return {"gate": "security_scan",
                    "status": "PASS" if not violations else "BLOCKED",
                    "scanned": len(scripts), "violations": violations[:5]}
        if name == "render_audit":
            return figure_gates(ws, phase=phase)
        if name == "wrap_up_gates":
            return wrap_up_gates(ws)
        if name == "fairness_gate":
            p = run_py("scripts/fairness_gate.py", [str(ws), "--write-verdict"])
            # exit 3 = no ledger yet (SKIP, deepen-exec not run); 0=PASS/WARN; 2=FAIL
            status = "SKIP" if p.returncode == 3 else ("PASS" if p.returncode == 0 else "FAIL")
            return {"gate": "fairness_gate", "status": status,
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-2000:]}
        if name == "leakage_scan":
            # exit 0 = PASS or no-paper-yet SKIP; exit 2 = hits remaining => FAIL
            p = run_py("scripts/leakage_scan.py", [str(ws), "--write-verdict"])
            return {"gate": "leakage_scan",
                    "status": "PASS" if p.returncode == 0 else "FAIL",
                    "exit": p.returncode, "output": (p.stdout + p.stderr)[-3000:]}
        if name == "review_gate":
            return review_gate(ws)
        if name in ("quality_gate", "citation_audit"):
            # machine-verdict file must exist AND hold an explicit allowlisted verdict
            # (fail-closed: absent, {}, WARN, PENDING all FAIL).
            marker = {"quality_gate": "QUALITY_GATE.json",
                      "citation_audit": "CITATION_AUDIT.json"}[name]
            vf = _find_verdict(ws, marker)
            if not vf:
                return {"gate": name, "status": "FAIL",
                        "note": f"{marker} absent — host must run the {name} skill and write the verdict"}
            try:
                vdoc = json.loads(vf.read_text())
            except Exception as e:
                return {"gate": name, "status": "FAIL",
                        "note": f"{marker} unreadable: {e}"}
            if not isinstance(vdoc, dict):
                return {"gate": name, "status": "FAIL",
                        "note": f"{marker} is not a JSON object"}
            vval = str(vdoc.get("verdict") or vdoc.get("overall") or vdoc.get("status") or "").upper()
            if vval not in ALLOWED_MARKER_VERDICTS:
                return {"gate": name, "status": "FAIL", "source": marker,
                        "note": f"{marker} reported non-passing verdict={vval!r}"}
            if name == "quality_gate":
                ov = str(vdoc.get("overall") or vval).upper()
                if ov not in ALLOWED_MARKER_VERDICTS:
                    return {"gate": name, "status": "FAIL", "source": marker,
                            "note": f"{marker} reported non-passing overall={ov!r}"}
            return {"gate": name, "status": "PASS", "source": marker}
        if name == "compile_audit":
            # the mechanical half of paper-compile. v1.4.0 taught us the failure
            # mode is "audit never ran" — so when no machine verdict exists we
            # BLOCK (PENDING => gate rejected), not wave through. The LaTeX
            # zero-warning compile itself stays host-driven; the host satisfies
            # this gate by writing PAPER_COMPILE.json (plus a passing
            # LEAKAGE_SCRUB.json, which this gate also verifies).
            pc = _find_verdict(ws, "PAPER_COMPILE.json")
            lv = _find_verdict(ws, "LEAKAGE_SCRUB.json")
            if lv:
                try:
                    if json.loads(lv.read_text()).get("status") != "PASS":
                        return {"gate": "compile_audit", "status": "FAIL",
                                "note": "LEAKAGE_SCRUB.json status != PASS (compile refuses)"}
                except Exception:
                    return {"gate": "compile_audit", "status": "FAIL",
                            "note": "LEAKAGE_SCRUB.json unreadable"}
            if pc:
                try:
                    pcd = json.loads(pc.read_text())
                except Exception as e:
                    return {"gate": "compile_audit", "status": "FAIL",
                            "note": f"PAPER_COMPILE.json unreadable: {e}"}
                if not isinstance(pcd, dict):
                    return {"gate": "compile_audit", "status": "FAIL",
                            "note": "PAPER_COMPILE.json is not a JSON object"}
                ver = str(pcd.get("verdict") or pcd.get("status") or "").upper()
                if ver not in ALLOWED_MARKER_VERDICTS:
                    return {"gate": "compile_audit", "status": "FAIL",
                            "note": f"PAPER_COMPILE.json non-passing verdict={ver!r}"}
                if pcd.get("zero_errors") is False or int(pcd.get("errors", 0) or 0) > 0:
                    return {"gate": "compile_audit", "status": "FAIL",
                            "note": "PAPER_COMPILE.json reports compile errors"}
                try:
                    warn_n = int(pcd.get("warnings", 0) or 0)
                except Exception:
                    warn_n = 0
                has_warnings = bool(warn_n) or (pcd.get("zero_warnings") is False)
                if has_warnings and cosmetic_hard(ws):
                    return {"gate": "compile_audit", "status": "FAIL",
                            "note": f"{warn_n or 'nonzero'} compile warning(s) under discipline=strict"}
                return {"gate": "compile_audit", "status": "PASS",
                        "source": "PAPER_COMPILE.json",
                        "warnings_disclosed": warn_n or (1 if has_warnings else None)}
            return {"gate": "compile_audit", "status": "FAIL",
                    "note": "PAPER_COMPILE.json absent — host must compile (zero warnings) and write the verdict"}
        # skill_ref-based gates (quality-gate, compile, citation) run as LLM-driven
        # checks via the host; kernel records them as PENDING_HUMAN/host until a
        # machine verdict file exists.
        ref = gate.get("skill_ref")
        if ref:
            marker = {"quality_gate": "QUALITY_GATE.json", "compile_audit": "PAPER_COMPILE.json",
                      "citation_audit": "CITATION_AUDIT.json", "render_audit": "FIGURE_AUDITS.json"}.get(name)
            mf = _find_verdict(ws, marker) if marker else None
            if mf:
                try:
                    mdoc = json.loads(mf.read_text())
                    mv = str(mdoc.get("verdict") or mdoc.get("overall") or mdoc.get("status") or "").upper() if isinstance(mdoc, dict) else ""
                    if mv in ALLOWED_MARKER_VERDICTS:
                        return {"gate": name, "status": "PASS", "source": marker}
                except Exception:
                    pass
                return {"gate": name, "status": "FAIL", "source": marker,
                        "note": f"{marker} missing passing allowlisted verdict"}
            return {"gate": name, "status": "PENDING", "skill_ref": ref,
                    "note": "awaiting machine verdict file (host agent must write it)"}
    return {"gate": "unknown", "status": "FAIL", "note": json.dumps(gate)}


def _find_verdict(ws: Path, rel: str) -> Path | None:
    """Verdict files may sit flat in .sciforge/verdicts/ (registered), stage dirs,
    or — per experiment-execution SKILL.md — anywhere under experiments/**/."""
    name = rel.split("/")[-1]
    for base in (ws / ".sciforge" / "verdicts", ws / "results", ws / "paper",
                 ws / "logs", ws / "experiments"):
        if not base.exists():
            continue
        p = base / name
        if p.exists():
            return p
        if base.name == "experiments":  # recursive: experiments/toy/RESULT.json
            for hit in sorted(base.rglob(name)):
                return hit
    return None


def _get_path(data: dict, dotted: str):
    cur = data
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def _cmp(val, op: str, want) -> bool:
    if op == "!=":
        return val != want
    if op == "==":
        return val == want
    try:
        if op == ">=":
            return float(val) >= float(want)
        if op == ">":
            return float(val) > float(want)
        if op == "<=":
            return float(val) <= float(want)
        if op == "<":
            return float(val) < float(want)
    except (TypeError, ValueError):
        return False
    return False
