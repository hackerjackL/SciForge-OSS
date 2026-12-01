#!/usr/bin/env python3
"""Subset→Full-Set ladder gate (ScientistTwo §3.2), kernel-enforced at phase 6c.

The ladder is the mechanism that separates "a subset looked better" from
"a candidate actually beats the reproduced baseline": baseline reproduction
(subset) -> Critic three-state {BAD|GOOD|ENGINEER} -> full-set re-verification
-> promote only on strict full-set improvement, engineer rounds capped at 2.

Check (against the workspace):
  1. experiment evidence exists but `.sciforge/audits/S2_LADDER.json` is
     absent  => FAIL (the ladder was skipped — the exact failure class the
     ladder exists to prevent)
  2. no experiment evidence at all               => SKIP (theory-only / 6c
     not reached; matches smoke_gate semantics)
  3. ladder present                              => full structural validation
     (state machine, engineer cap, strict full-set improvement, gain
     arithmetic) — any problem => FAIL

Usage: python3 scripts/s2_ladder_gate.py <workspace>
Exit:  0 = PASS/SKIP, 2 = FAIL.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "kernel") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge.s2 import ladder as ladder_mod  # noqa: E402


def self_test() -> int:
    """Negative-control self-test: 1 GOOD PASS + 2 FAIL cases (missing ladder + noisy GOOD)."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ws_ok = root / "ok"
        (ws_ok / ".sciforge" / "audits").mkdir(parents=True)
        (ws_ok / "experiments" / "full").mkdir(parents=True)
        (ws_ok / "experiments" / "full" / "RESULT.json").write_text("{}")
        (ws_ok / ".sciforge" / "audits" / "S2_LADDER.json").write_text(json.dumps({
            "schema_version": "1.0",
            "problem_id": "Q-SELFTEST",
            "metric": {"name": "acc", "direction": "maximize"},
            "subset": {"n": 50, "baseline": {"value": 0.5}, "candidate": {"value": 0.7}},
            "critic": {"state": "GOOD", "engineer_rounds": 0},
            "fullset": {
                "n": 200, "verified": True,
                "baseline": {"value": 0.5, "seeds": [0.49, 0.50, 0.51]},
                "candidate": {"value": 0.7, "seeds": [0.69, 0.70, 0.71]},
            },
            "relative_gain_pct": 40.0,
        }))
        st_ok, _, pr_ok = ladder_mod.evaluate(ws_ok)

        ws_miss = root / "missing"
        (ws_miss / "experiments" / "full").mkdir(parents=True)
        (ws_miss / "experiments" / "full" / "RESULT.json").write_text("{}")
        st_miss, _, _ = ladder_mod.evaluate(ws_miss)

        ws_noisy = root / "noisy"
        (ws_noisy / ".sciforge" / "audits").mkdir(parents=True)
        (ws_noisy / "experiments" / "full").mkdir(parents=True)
        (ws_noisy / "experiments" / "full" / "RESULT.json").write_text("{}")
        (ws_noisy / ".sciforge" / "audits" / "S2_LADDER.json").write_text(json.dumps({
            "schema_version": "1.0",
            "problem_id": "Q-NOISY",
            "metric": {"name": "acc", "direction": "maximize"},
            "subset": {"n": 50, "baseline": {"value": 0.5}, "candidate": {"value": 0.6}},
            "critic": {"state": "GOOD", "engineer_rounds": 0},
            "fullset": {
                "n": 200, "verified": True,
                "baseline": {"value": 0.50, "seeds": [0.55, 0.45, 0.50]},
                "candidate": {"value": 0.51, "seeds": [0.46, 0.56, 0.51]},
            },
            "relative_gain_pct": 2.0,
        }))
        st_noisy, _, _ = ladder_mod.evaluate(ws_noisy)

    ok = (st_ok == "PASS" and not pr_ok and st_miss == "FAIL" and st_noisy == "FAIL")
    print(json.dumps({"ok": ok, "pass": st_ok, "fail_missing": st_miss, "fail_noisy": st_noisy}))
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace", nargs="?", type=Path)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if args.workspace is None:
        ap.error("workspace is required unless --self-test is set")
    status, doc, problems = ladder_mod.evaluate(args.workspace)
    if status == "SKIP":
        print(f"s2_ladder SKIP: {problems[0] if problems else 'not applicable'}")
        return 0
    if status == "PASS":
        critic = (doc or {}).get("critic", {})
        print(f"s2_ladder PASS: state={critic.get('state')} "
              f"engineer_rounds={critic.get('engineer_rounds')} "
              f"gain={ (doc or {}).get('relative_gain_pct') }%")
        return 0
    print(f"s2_ladder FAIL ({len(problems)} problem(s)):")
    for p in problems:
        print(f"  - {p}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
