#!/usr/bin/env python3
"""Pre-writing scientific viability & exhaustion gate (Phase 12 boundary).

Enforces ScientistTwo's discipline:
  1. Never stop lazily before exhausting engineering/tuning rounds
     (``S2_LADDER.critic.state == "ENGINEER"`` with ``engineer_rounds < 2``).
  2. Once exhausted or falsified (``critic.state == "BAD"``, unverified full-set,
     no ``RESULT.json`` with ``status=="PASS"`` & ``core_claim_validated==True``,
     no positive claims, or ``PROOF_AUDIT.json`` FAIL on theory-only route),
     **prohibit manuscript generation** and optionally write
     ``output/NEGATIVE_RESULT_POSTMORTEM.md`` instead.

Exit codes: 0 = PASS or SKIP, 2 = FAIL (blocked from writing manuscript).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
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


def _write_postmortem(ws: Path, report: dict[str, Any]) -> str:
    out_dir = ws / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    pm = out_dir / "NEGATIVE_RESULT_POSTMORTEM.md"
    lines = [
        "# Negative Result Postmortem (Manuscript Generation Prohibited)",
        "",
        f"- **Reason code**: `{report['reason_code']}`",
        f"- **Summary**: {report['summary']}",
        "",
        "## Evidence Checked",
    ]
    for k, v in (report.get("details") or {}).items():
        lines.append(f"- `{k}`: `{v}`")
    lines.extend([
        "",
        "## Next Actions",
        "- Loop back to Phase 2 (`idea-discovery`) with a new `KILL_ARGUMENT.json` and exploration seed rather than drafting an unsubstantiated manuscript.",
    ])
    pm.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(pm)


def evaluate(ws: Path, *, write_postmortem: bool = False) -> dict[str, Any]:
    ws = Path(ws)
    vd = ws / ".sciforge" / "verdicts"
    audits = ws / ".sciforge" / "audits"

    routing = _load_json(vd / "VERIFICATION_ROUTING.json") or {}
    route = str(routing.get("route") or "").lower()
    rs_doc = _load_json(ws / ".sciforge" / "RUNSTATE.json") or {}
    claim_mode = str(((rs_doc.get("data") or rs_doc).get("flags") or {}).get("claim_mode") or "").lower()
    result_files = sorted((ws / "experiments").rglob("RESULT.json")) if (ws / "experiments").is_dir() else []
    ladder = _load_json(audits / "S2_LADDER.json")
    proof = _load_json(vd / "PROOF_AUDIT.json")

    if not result_files and not ladder and not proof:
        return {
            "status": "SKIP",
            "reason_code": "no_verification_evidence_yet",
            "summary": "Neither experiments nor formal proof audits exist yet.",
            "details": {},
        }

    # Theory-only route (or no experiment files with proof audit present)
    if not result_files and not ladder and (route == "theory-only" or proof is not None):
        p_verdict = str((proof or {}).get("verdict") or "").upper()
        if p_verdict in ("FAIL", "BLOCKED"):
            rep = {
                "status": "FAIL",
                "reason_code": "theory_falsified_writing_prohibited",
                "summary": f"Theory derivation audit failed ({p_verdict}); manuscript generation prohibited.",
                "details": {"route": route or "theory-only", "proof_verdict": p_verdict},
            }
            if write_postmortem:
                rep["postmortem_path"] = _write_postmortem(ws, rep)
            return rep
        return {
            "status": "PASS",
            "reason_code": "theory_viability_ok",
            "summary": "Theory verification passed; viable for manuscript drafting.",
            "details": {"route": route or "theory-only", "proof_verdict": p_verdict or "NONE"},
        }

    # Experimental / hybrid route
    details: dict[str, Any] = {
        "result_files": len(result_files),
        "has_ladder": ladder is not None,
    }

    if ladder is not None:
        critic = ladder.get("critic") or {}
        state = str(critic.get("state") or "").upper()
        eng_rounds = int(critic.get("engineer_rounds") or 0)
        full_verified = bool(((ladder.get("fullset") or {}).get("verified")))
        details["ladder_state"] = state
        details["engineer_rounds"] = eng_rounds
        details["fullset_verified"] = full_verified

        if state == "ENGINEER" and eng_rounds < 2:
            return {
                "status": "FAIL",
                "reason_code": "experiments_not_exhausted_continue_engineering",
                "summary": f"Ladder Critic is ENGINEER at round {eng_rounds} (< 2); exhaust engineering fixes before judging or writing.",
                "details": details,
            }
        if state == "BAD" or not full_verified:
            rep = {
                "status": "FAIL",
                "reason_code": "idea_falsified_writing_prohibited",
                "summary": f"Idea failed full-set verification (critic={state}, fullset_verified={full_verified}); writing prohibited.",
                "details": details,
            }
            if write_postmortem:
                rep["postmortem_path"] = _write_postmortem(ws, rep)
            return rep

    validated = []
    for rf in result_files:
        doc = _load_json(rf)
        if not doc:
            continue
        if str(doc.get("status") or "").upper() == "PASS" and doc.get("core_claim_validated") is True:
            validated.append(rf.name)
    details["validated_results"] = len(validated)
    if result_files and not validated:
        if claim_mode == "attribution":
            return {
                "status": "PASS",
                "reason_code": "attribution_null_finding_allowed",
                "summary": "Experiments complete under claim_mode=attribution; measured null findings are valid for manuscript writing.",
                "details": {**details, "claim_mode": claim_mode},
            }
        rep = {
            "status": "FAIL",
            "reason_code": "idea_falsified_writing_prohibited",
            "summary": "No experiment RESULT.json reached PASS with core_claim_validated=True; writing prohibited.",
            "details": details,
        }
        if write_postmortem:
            rep["postmortem_path"] = _write_postmortem(ws, rep)
        return rep

    claims_md = audits / "CLAIMS_FROM_RESULTS.md"
    if claims_md.is_file():
        claims_txt = claims_md.read_text(encoding="utf-8", errors="replace")
        has_pos = bool(re.search(r"polarity\*{0,2}\s*[:=\-]?\s*\**\s*positive\b|\|\s*positive\s*\|", claims_txt, re.I))
        details["has_positive_claim"] = has_pos
        if not has_pos:
            if claim_mode == "attribution":
                return {
                    "status": "PASS",
                    "reason_code": "attribution_null_finding_allowed",
                    "summary": "No polarity-positive claims under claim_mode=attribution; null findings are valid for manuscript writing.",
                    "details": {**details, "claim_mode": claim_mode},
                }
            rep = {
                "status": "FAIL",
                "reason_code": "no_positive_claims_writing_prohibited",
                "summary": "CLAIMS_FROM_RESULTS.md contains zero polarity-positive claims; writing prohibited.",
                "details": details,
            }
            if write_postmortem:
                rep["postmortem_path"] = _write_postmortem(ws, rep)
            return rep

    return {
        "status": "PASS",
        "reason_code": "idea_viable_for_writing",
        "summary": "Experiments exhausted and core claim validated; viable for Phase 12 writing.",
        "details": details,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pre-writing idea viability & exhaustion gate")
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--write-postmortem", action="store_true",
                    help="write output/NEGATIVE_RESULT_POSTMORTEM.md when writing is prohibited")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rep = evaluate(args.workspace, write_postmortem=args.write_postmortem)
    if args.json:
        print(json.dumps(rep, indent=2, ensure_ascii=False))
    else:
        print(f"idea_viability {rep['status']}: {rep['reason_code']} — {rep['summary']}")
    return 0 if rep["status"] in ("PASS", "SKIP") else 2


if __name__ == "__main__":
    raise SystemExit(main())
