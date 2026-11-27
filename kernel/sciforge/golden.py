"""Golden problem-set regression (S19) — the selection pressure for RSI.

A fixed set of small problems covering all 4 verification routes; the kernel's
deterministic machinery (routing, gap-gate discrimination, verdict-schema
validity + completeness of the e2e fixture) must reproduce the expected
behavior on every evolution round. An evolved patch that regresses any golden
case fails this battery: inside the evolution domain the `golden` checks are
HARD gates, so the hybrid cascade zeroes such a candidate (a bare GateDomain
only lowers its pass fraction), and at submit the patched tree must still pass
the full ci_check, whose test-suite leg pins the same machinery.

S12 three-shard defense: the problems are split 40/40/20 (split_shards, in
evolve.py) into rollout/gate — search-visible — and a `test` shard the search
never scores. The evolution domain therefore builds one check per test-shard
problem (golden:test:<id>) and scores it only at the end of the run, so the
reported improvement number comes from unseen problems; heldout_viability
refuses to report any number when the test shard has < MIN_HELDOUT_ITEMS
problems. The problem order is round-robin across verification types so every
shard — including the held-out one — covers all 4 routes.

This is the "must be >= old version" choice pressure the analysis called for:
not vibes, a runnable battery. stdlib; runs as a subprocess gate (see
kernel/config/evolve.json + evolve_cli._golden_checks for how the evolution
domain scores it). Modes: no args = full battery; --shard NAME = one split
shard's problems; --core = battery-level invariants only; --case ID = a
single problem.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

GOLDEN = [
    # round-robin across the 4 verification types: split_shards takes
    # contiguous slices, so this ordering gives every shard (rollout/gate/test)
    # a full mix of routes instead of one shard monopolizing a type.
    {"id": "G-theory", "verification_type": "theory-only",
     "problem": "Prove: for n>=2, the AM-GM inequality holds for n positive reals.",
     "expect_route": "theory-only"},
    {"id": "G-comp", "verification_type": "computational",
     "problem": "Does label smoothing change transformer calibration?",
     "expect_route": "experiment-first"},
    {"id": "G-hybrid", "verification_type": "theory+experiment",
     "problem": "Derive and numerically verify damped-oscillator energy decay.",
     "expect_route": "hybrid"},
    {"id": "G-qual", "verification_type": "qualitative",
     "problem": "Taxonomy of historiographical schools on the fall of Rome.",
     "expect_route": "theory-only"},
    {"id": "G-theory-2", "verification_type": "theory-only",
     "problem": "Prove that the sum of the first n odd numbers equals n^2.",
     "expect_route": "theory-only"},
    {"id": "G-comp-2", "verification_type": "computational",
     "problem": "Does batch size affect the generalization gap of a small CNN on CIFAR-10?",
     "expect_route": "experiment-first"},
    {"id": "G-hybrid-2", "verification_type": "theory+experiment",
     "problem": "Derive the Bayes error rate for two Gaussians and verify it by simulation.",
     "expect_route": "hybrid"},
    {"id": "G-qual-2", "verification_type": "qualitative",
     "problem": "Compare interpretive frameworks for the 2008 financial crisis.",
     "expect_route": "theory-only"},
    {"id": "G-theory-3", "verification_type": "theory-only",
     "problem": "Show that the square root of 2 is irrational.",
     "expect_route": "theory-only"},
    {"id": "G-comp-3", "verification_type": "computational",
     "problem": "Is the benchmark score sensitive to tokenizer choice?",
     "expect_route": "experiment-first"},
    {"id": "G-hybrid-3", "verification_type": "theory+experiment",
     "problem": "Derive the central-limit bound and check it empirically for n=30.",
     "expect_route": "hybrid"},
    {"id": "G-qual-3", "verification_type": "qualitative",
     "problem": "Taxonomy of ethical frameworks in AI alignment debates.",
     "expect_route": "theory-only"},
    {"id": "G-theory-4", "verification_type": "theory-only",
     "problem": "Prove that a continuous function on a closed interval attains its maximum.",
     "expect_route": "theory-only"},
    {"id": "G-comp-4", "verification_type": "computational",
     "problem": "Does weight decay improve few-shot accuracy in this encoder setup?",
     "expect_route": "experiment-first"},
    {"id": "G-hybrid-4", "verification_type": "theory+experiment",
     "problem": "Prove the fixed-point iteration converges, then verify the observed rate.",
     "expect_route": "hybrid"},
    {"id": "G-qual-4", "verification_type": "qualitative",
     "problem": "Classify schools of thought on the causes of the Industrial Revolution.",
     "expect_route": "theory-only"},
    {"id": "G-theory-5", "verification_type": "theory-only",
     "problem": "Derive the closed-form sum of the geometric series.",
     "expect_route": "theory-only"},
    {"id": "G-comp-5", "verification_type": "computational",
     "problem": "Measure the wall-clock cost of the attention kernel at sequence length 4096.",
     "expect_route": "experiment-first"},
    {"id": "G-hybrid-5", "verification_type": "theory+experiment",
     "problem": "Derive the bias-variance decomposition and verify it on synthetic regressors.",
     "expect_route": "hybrid"},
    {"id": "G-qual-5", "verification_type": "qualitative",
     "problem": "Compare historiographical methods: annaliste vs. narrative history.",
     "expect_route": "theory-only"},
]

# a gap report that SHOULD pass the discrimination gate, and one that should not
GOOD_GAP = ("GAP-1: prior [Xiao 2023] contradicts itself on attention sinks; "
            "no study measured perplexity delta for 125M models (Jin 2024).")
BAD_GAP = "Interesting future work is needed; this topic deserves more research."


def golden_cases(shard: str) -> list[dict]:
    """The golden problems of one split shard ("rollout" | "gate" | "test").

    The split is evolve.split_shards' — deterministic, so a problem's shard
    membership never changes between runs (the held-out set must be stable).
    """
    from .evolve import split_shards  # lazy: evolve must not import golden at module level
    return split_shards(GOLDEN).get(shard, [])


def route_case(g: dict) -> dict:
    """One routing case: feed the verification_type, expect the deterministic route.

    In-process (Kernel._route reads no repo files), so shard scoring costs a
    tempdir, not a subprocess.
    """
    from .pipeline import Kernel  # lazy: heavy import, and only needed here
    ws = Path(tempfile.mkdtemp()) / g["id"]
    (ws / ".sciforge" / "refine-logs").mkdir(parents=True)
    (ws / ".sciforge" / "refine-logs" / "FINAL_PROPOSAL.json").write_text(
        json.dumps({"verification_type": g["verification_type"]}))
    k = Kernel(ws)
    k._route()  # deterministic routing only
    got = json.loads((ws / ".sciforge" / "verdicts" / "VERIFICATION_ROUTING.json").read_text())["route"]
    return {"case": f"route:{g['id']}", "passed": got == g["expect_route"],
            "got": got, "expect": g["expect_route"]}


def _run_core() -> dict:
    """Battery-level invariants (not per-problem): the pinned verdict contract
    plus gap-gate discrimination."""
    py = sys.executable
    results = []
    p = subprocess.run([py, str(REPO_ROOT / "scripts" / "validate_verdicts.py"),
                        str(REPO_ROOT / "fixtures" / "e2e_minimal" / ".sciforge" / "verdicts"),
                        "--strict", "--require-complete"],
                       capture_output=True, text=True, timeout=120)
    results.append({"case": "fixture_verdicts_complete", "passed": p.returncode == 0,
                    "tail": (p.stdout + p.stderr)[-200:]})
    for label, gap, should_pass in (("gap_good", GOOD_GAP, True), ("gap_bad", BAD_GAP, False)):
        ws = Path(tempfile.mkdtemp())
        (ws / "literature").mkdir()
        (ws / "literature" / "GAP_REPORT.md").write_text(gap)
        p = subprocess.run([py, str(REPO_ROOT / "scripts" / "gap_gate.py"), str(ws)],
                           capture_output=True, text=True, timeout=60)
        results.append({"case": label, "passed": (p.returncode == 0) == should_pass,
                        "rc": p.returncode})
    return _summary(results)


def _summary(results: list[dict]) -> dict:
    return {"ok": all(r["passed"] for r in results), "n": len(results),
            "passed": sum(r["passed"] for r in results), "cases": results}


def run_golden(shard: str | None = None, core: bool = False) -> dict:
    """Run the battery.

    - run_golden()           full battery: core invariants + every problem (legacy)
    - run_golden(shard=X)    only shard X's problems ("rollout" | "gate" | "test")
    - run_golden(core=True)  only the battery-level invariants
    """
    if core:
        return _run_core()
    cases = GOLDEN if shard is None else golden_cases(shard)
    return _summary([route_case(g) for g in cases])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sciforge.golden",
                                 description="Golden problem-set regression battery.")
    ap.add_argument("--shard", choices=["rollout", "gate", "test"],
                    help="run only this split shard's problems")
    ap.add_argument("--core", action="store_true",
                    help="run only the battery-level invariants (fixture + gap gate)")
    ap.add_argument("--case", help="run a single golden problem by id")
    args = ap.parse_args(argv)
    if args.case:
        item = next((g for g in GOLDEN if g["id"] == args.case), None)
        if item is None:
            print(json.dumps({"ok": False, "error": f"unknown case: {args.case}"}))
            return 2
        out = _summary([route_case(item)])
    elif args.core:
        out = _run_core()
    elif args.shard:
        out = run_golden(shard=args.shard)
    else:
        out = run_golden()
    print(json.dumps(out, indent=2))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
