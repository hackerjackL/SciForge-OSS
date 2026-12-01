#!/usr/bin/env python3
"""Machine pipeline-leakage + AIGC-trace scan (S26) — the code-enforced v3.6-mech scrub gate.

paper-writing Step 3.5 defines the 14 (+1) leakage classes (A-N plus the
I-frontmatter fabricated-author sub-check) as prose; low-capability hosts run the
greps inconsistently. This script implements the SAME classes as a mechanical
scanner (stdlib regex only) and writes the registered verdict file
paper/LEAKAGE_SCRUB.json + .sciforge/verdicts/LEAKAGE_SCRUB.json so:
  - the kernel boundary gate (phase 13) refuses to advance while hits remain,
  - validate_verdicts checks the machine verdict against the schema,
  - paper-compile's existing contract (status != PASS => refuse) now has teeth.

Class J (NEW): AIGC trace phrases ("delve", "tapestry", "It is worth noting that
...") — the human-voice gate's lexical half (grammar/readability stay in the
LLM self-review; these are pure regex, deterministic).

Usage:
    python3 scripts/leakage_scan.py <workspace> [--write-verdict] [--dry-run]
Exit: 0 clean, 2 hits remaining (BLOCKED per contract).
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

CLASSES = {
    "A": r"(?:\\(?:path|texttt|verb)\{?)[^}\n]*"
         r"(?:derivations/|experiments/|methods/|refine-logs|\.sciforge|literature/|src/|\.py|RESULT\.json|STATUS\.json|DISPATCH\.json|METHOD_REGISTRY|REGISTRY_HASH|APPROVAL_LOG|FRONTIER_MAP|BLINDSPOT_CHECK|SMOKE\.json|PIPELINE_STATUS)",
    "B": r"\bPhase\s+[0-9][0-9ab.]*\b|\btoy[_ ]stage\b|\btoy_gate\b|background dispatch|\bnohup\b|\bMCTS\b|\bDAG\b|\bevidence_type\b|\bverification_type\b|\btest_mode\b|effort:\s?(lite|balanced|max|beast)|role[_ -]switch|senior[_ -]reviewer|adversarial[_ -]falsification",
    "C": r"Type I (LEAKY|CLEAN|WEAK)|Type IV \(ESCAPE|INV-G\d|0 FATAL|0 CRITICAL|6 dimensions.{0,40}20.category|fidelity.{0,30}(symbolic|numerical|qualitative)|assurance[_ -]contract",
    "D": r"\bQ-[A-Z]+-[A-Z0-9]+\b|problem[_ -]anchor|\bQ-id\b|domain[_ -]signature",
    "E": r"\bMorandi\b|\bmorandi\b|\bdopamine palette\b|\bdopamine\b|\bviridis\b|\bmagma colormap\b|\b16:9\b|render\.py|input_data\.json|color[_ -]palette|\bchroma\b",
    "F": r"hbox_warnings|overfull.{0,10}pt|font_embedding|microtypesetup|COMPILE_REPORT|PAPER_PLAN",
    "G": r"^\s*%.*(?:\bQ-|Phase|\bverification_type\b|\bevidence_type\b|mode:|INV-)",
    "H": r"(?m)^%.*(?:verification_type|evidence_type|mode:|INV-G)",
    "I": r"\bSciForge\b|sci[- ]?forge|AutoFigure|render_figure|AtomCode|AgentRxiv",
    "J": r"(?i)\bdelve[sd]?\b|\btapestry\b|\bIt is worth noting\b|\bIn conclusion, this comprehensive\b|\bnavigate the complexities\b|\bAs an AI\b|\bstem from\b(?=.*\bmoreover\b)|\bunlock(?:ing|s)? (?:the )?(?:power|potential|secret)",
    # class K (v1.5.0-w2): apology / defensive register — writing-principles §0.6.
    # Limitations uses the flat regime ledger, so apology verbs are hits everywhere;
    # defense-framing phrases are hits everywhere (hedge-without-bound is the §0.6 rule).
    "K": r"(?i)\bwe apologize\b|\bapolog(?:y|ies|ize|ise)\b|\bunfortunately\b|\bregrettably\b|\bsadly\b|\bit is a pity\b|\bwe are sorry\b|\bwe failed to\b|\bwe failed\b|\badmittedly\b|\bit should be admitted\b|\bwe must acknowledge\b|\bwe hope (?:that|future)\b|\bhopefully\b|\bour work (?:has|suffers from) (?:the following )?limitations\b|\bmay be limited by\b(?![^\.]{0,40}\b(?:rho|range|N=|n=|CI|regime|\[0\.|\d+\s*[-–]\s*\d+))",
    # class L (v1.7.1): internal machinery jargon — the paper is about the
    # SCIENCE, never about SciForge. Observed in ARC-Bench drafts: "the gate
    # passed", "verdict", "phase 14", "our workspace", "engineer rounds",
    # "integrity monitor". Legitimate scientific vocabulary (ladder as a
    # method name, held-out, pre-registered, ablation) is NOT a hit; only
    # references to THIS system's machinery are.
    "L": r"\bSciForge\b|\bphase\s+[0-9]{1,2}\b|\bRUNSTATE\b|\b(?:our|the|run) workspace\b|"
         r"\bkernel[- ]enforced\b|\bpromotion gate\b|\bengineer rounds\b|"
         r"\bthree-state critic\b|\bregime ledger\b|\bintegrity monitor\b|"
         r"\brebuttal loop\b|\bcalibrated panel\b|\bgate (?:exit|PASS|passed)\b|"
         r"\bs2 (?:ladder|ablation|audit)\b|\bverdict (?:file|json)\b|"
         r"\bthe (?:s2|ladder|ablation|smoke|security) gate\b",
    # class M (v1.8.0): an unfilled numeric template slot. A number with an
    # UPPERCASE subscript inside math mode -- `$1.1637_SD$`. LaTeX reads `_` as
    # a subscript, so it renders as "1.1637 subscript SD" and compiles with
    # ZERO warnings; the placeholder only shows up if someone reads the PDF.
    # Observed in a real ARC-Bench run whose table-filling step substituted
    # `$1.1637$` but not `$1.1637_SD$`, shipping the literal text in the
    # appendix of a 34-page submission-grade PDF.
    # Tight by construction: intentional math writes `$x_{SD}$` (braces, and a
    # symbol rather than a decimal), and a \newcommand definition is
    # `\newcommand{\Foo}{1.1637}` with no decimal-then-underscore-then-uppercase.
    "M": r"\$\s*\d+\.\d+\s*_\s*[A-Z][A-Za-z]*\s*\$",
    # class N: engineering-report register, experiment-log framing & leftover notes
    "N": r"(?i)\bin this (?:technical |engineering )?report\b|\bexperiment(?:al)? log\b|"
         r"\b(?:TODO|TBD|FIXME)\b|\bstep\s+[1-9]\s*:\s*we\b|"
         r"\bwe (?:ran|executed) the (?:python |evaluation |benchmark )?script\b|"
         r"\bsanity check(?:s)? (?:passed|succeeded)\b|\bdebug (?:log|output|trace)\b|"
         r"\bpipeline (?:stage|module)\s+\d+\b",
}

FABRICATED_AUTHOR = re.compile(
    r"\\author(?:\[[^\]]*\])?\{[^}]*\}\s*\\affiliation(?:\[[^\]]*\])?\{([^}]*)\}", re.S)


def scan_tex_files(paper_dir: Path) -> list[dict]:
    hits = []
    targets = sorted(paper_dir.rglob("*.tex"))
    for f in targets:
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("%") and re.match(r"%\s*(section|subsection|title|author|figure|table|begin|end|label|caption|todo|note)", stripped, re.I):
                pass  # standard comment prefixes still scanned by class G regex
            for cls, pat in CLASSES.items():
                if re.search(pat, line):
                    hits.append({"class": cls, "file": str(f.relative_to(paper_dir.parent)),
                                 "line": line_no, "match": line.strip()[:120]})
                    break  # first class wins for this line
    return hits


def check_frontmatter(paper_dir: Path) -> list[dict]:
    out = []
    main = paper_dir / "main.tex"
    if not main.exists():
        return out
    text = main.read_text(errors="replace")
    placeholders = ("[... to be completed", "to be completed at submission",
                    "Anonymous", "\\author{}")
    for m in FABRICATED_AUTHOR.finditer(text):
        aff = m.group(1)
        if aff and not any(ph.lower() in aff.lower() for ph in placeholders) \
           and not aff.strip().startswith("%"):
            out.append({"class": "I-frontmatter", "file": "paper/main.tex",
                        "match": aff[:80]})
    return out


def self_test() -> int:
    """Negative-control self-test: 1 clean PASS + >= 2 distinct leakage FAIL cases."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        p_ok = root / "ok" / "paper"
        p_ok.mkdir(parents=True)
        (p_ok / "main.tex").write_text("\\section{Method}\nWe optimize a smooth objective.\n")
        hits_ok = scan_tex_files(p_ok) + check_frontmatter(p_ok)

        p_path = root / "leak_path" / "paper"
        p_path.mkdir(parents=True)
        (p_path / "main.tex").write_text("Scripts live in \\path{experiments/toy/run.py}.\n")
        hits_path = scan_tex_files(p_path) + check_frontmatter(p_path)

        p_fm = root / "leak_fm" / "paper"
        p_fm.mkdir(parents=True)
        (p_fm / "main.tex").write_text("\\author{Jane Doe}\\affiliation{Real University}\n")
        hits_fm = scan_tex_files(p_fm) + check_frontmatter(p_fm)

        p_rep = root / "leak_report" / "paper"
        p_rep.mkdir(parents=True)
        (p_rep / "main.tex").write_text("In this technical report, sanity checks passed.\n")
        hits_rep = scan_tex_files(p_rep) + check_frontmatter(p_rep)

    ok = (len(hits_ok) == 0 and len(hits_path) >= 1 and len(hits_fm) >= 1 and len(hits_rep) >= 1)
    print(json.dumps({"ok": ok, "clean_hits": len(hits_ok),
                      "path_hits": len(hits_path), "frontmatter_hits": len(hits_fm),
                      "report_hits": len(hits_rep)}))
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("workspace", nargs="?", type=Path)
    ap.add_argument("--write-verdict", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    if args.workspace is None:
        ap.error("workspace is required unless --self-test is set")
    ws = args.workspace
    paper = ws / "paper"
    if not paper.exists():
        print(f"leakage_scan: no paper/ in {ws} — SKIP (not yet at phase 12)")
        return 0
    hits = scan_tex_files(paper) + check_frontmatter(paper)
    classes = sorted({h["class"] for h in hits})
    verdict = {
        "gate": "pipeline-leakage-scrub", "version": "v3.6-mech",
        "status": "PASS" if not hits else "FAIL",
        "hits_found": len(hits), "hits_scrubbed": 0,
        "hits_remaining": len(hits), "classes_seen": classes,
        "scrubbed_to": "neutral academic prose (host must rewrite, then rescan)",
        "checked_files": [str(p.relative_to(ws)) for p in sorted(paper.rglob("*.tex"))][:30],
        "generated_by": "scripts/leakage_scan.py",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    print(json.dumps({"verdict": verdict["status"], "remaining": len(hits),
                      "classes": classes,
                      "samples": hits[:5]}, ensure_ascii=False, indent=2))
    if args.write_verdict:
        (paper / "LEAKAGE_SCRUB.json").write_text(json.dumps(verdict, indent=2, ensure_ascii=False))
        vdir = ws / ".sciforge" / "verdicts"
        if vdir.exists():
            (vdir / "LEAKAGE_SCRUB.json").write_text(json.dumps(verdict, indent=2, ensure_ascii=False))
    if args.dry_run:
        return 0
    return 0 if not hits else 2


if __name__ == "__main__":
    sys.exit(main())
