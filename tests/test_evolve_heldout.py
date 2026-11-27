"""Held-out wiring tests (task #8): the S12 three-shard defense, for real.

Pins:
 1. the expanded golden set: deterministic split, every shard (including the
    held-out one) covers all 4 verification routes, and every problem's
    expected route is what the kernel actually routes (in-process);
 2. the flip: heldout_viability() goes from refuse (4 problems) to reportable
    (20 problems, test shard = 4) — and the refusal safety net still fires for
    sets too small to split;
 3. GateDomain shard filtering: shared checks run for the search battery,
    test-tagged checks run ONLY for the held-out battery;
 4. HybridDomain's held-out battery is gate-only (judge/research never dilute
    the unseen-problems number);
 5. EvolutionRun: a shard-aware domain is scored on shard="search" during the
    search and shard="test" only at the end; the run REPORTS a held-out
    improvement number (best vs seed baseline on the unseen shard). Non-viable
    or non-shard-aware setups still REFUSE (the T2 contract), with the reason.

Stdlib + pytest only; no network; gate checks use trivial `exit` commands and
the golden battery runs its routing cases in-process.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10", allow_module_level=True)
sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge import evolve as evolve_mod  # noqa: E402
from sciforge import golden  # noqa: E402
from sciforge.evolve import (EvolutionRun, GateDomain, HybridDomain, Patch,  # noqa: E402
                             apply_patch, heldout_viability, split_shards)

SKILL = "skills/demo/SKILL.md"


def _op(old, new, path=SKILL):
    return {"path": path, "old": old, "new": new}


# ---------------- 1+2. the expanded golden set and the viability flip ----------------
def test_golden_split_is_interleaved_and_every_shard_covers_all_routes():
    shards = split_shards(golden.GOLDEN)
    assert (len(shards["rollout"]), len(shards["gate"]), len(shards["test"])) == (8, 8, 4)
    # round-robin order: the held-out shard is not monopolized by one route
    assert {g["verification_type"] for g in shards["test"]} == {
        "theory-only", "computational", "theory+experiment", "qualitative"}
    assert {g["expect_route"] for g in shards["test"]} == {
        "theory-only", "experiment-first", "hybrid"}
    # deterministic and a partition
    assert split_shards(golden.GOLDEN) == shards
    ids = [g["id"] for v in shards.values() for g in v]
    assert len(ids) == len(set(ids)) == len(golden.GOLDEN)


def test_every_golden_problem_routes_as_expected():
    """Deterministic judging only: each problem's expected route is what the
    kernel's routing actually produces (no LLM in the loop)."""
    bad = [g["id"] for g in golden.GOLDEN if not golden.route_case(g)["passed"]]
    assert bad == []


def test_heldout_viability_flips_from_refuse_to_reportable():
    """The T2 refusal stays for sets too small to split; the expanded set reports."""
    v = heldout_viability(golden.GOLDEN)
    assert v["reportable"] is True and v["reason"] is None
    assert v["n_test"] == 4 >= v["min_required"]
    # safety net unchanged: 0/1 test problems, or an empty search side, refuse
    for n, reason in ((0, "held_out_shard_empty"), (1, "held_out_shard_too_small"),
                      (3, "held_out_shard_too_small"), (2, "search_shards_empty")):
        small = heldout_viability([{"id": f"G{i}"} for i in range(n)])
        assert small["reportable"] is False and small["reason"] == reason, n


def test_run_golden_shard_modes_run_only_their_cases():
    test_ids = {g["id"] for g in split_shards(golden.GOLDEN)["test"]}
    out = golden.run_golden(shard="test")
    assert out["ok"] is True and out["n"] == 4
    assert {c["case"].removeprefix("route:") for c in out["cases"]} == test_ids
    rollout = golden.run_golden(shard="rollout")
    assert rollout["ok"] is True and rollout["n"] == 8
    assert {c["case"].removeprefix("route:") for c in rollout["cases"]} == {
        g["id"] for g in split_shards(golden.GOLDEN)["rollout"]}


# ---------------- 3. GateDomain shard filtering ----------------
def test_gate_domain_shard_filtering(tmp_path):
    checks = [
        {"id": "shared", "cmd": "exit 0"},                      # untagged: search + full
        {"id": "g:rollout", "shard": "search", "cmd": "exit 0", "hard": ["g:rollout"]},
        {"id": "g:test:A", "shard": "test", "cmd": "exit 1"},   # a failing held-out case
    ]
    d = GateDomain(checks, root=tmp_path)
    p = Patch({"ops": []})
    full = d.score(p)
    assert full["score"] == pytest.approx(2 / 3)
    assert {r["id"] for r in full["results"]} == {"shared", "g:rollout", "g:test:A"}
    s = d.score(p, shard="search")
    assert s["score"] == 1.0
    assert {r["id"] for r in s["results"]} == {"shared", "g:rollout"}
    t = d.score(p, shard="test")
    assert t["score"] == 0.0
    assert [r["id"] for r in t["results"]] == ["g:test:A"]  # unseen material only


# ---------------- 4. HybridDomain held-out battery is gate-only ----------------
def test_hybrid_domain_heldout_battery_is_gate_only():
    class Gate:
        def score(self, patch, *, shard=None):
            return {"score": 0.75, "hard_fail": False, "results": []}

    class CountingJudge:
        def __init__(self):
            self.calls = 0

        def score(self, p):
            self.calls += 1
            return {"score": 1.0, "rationale": "taste"}

    judge = CountingJudge()
    h = HybridDomain(Gate(), judge)
    r = h.score(Patch({"ops": []}), shard="test")
    assert r["score"] == 0.75 and r["judged"] is False
    assert r["reason"] == "held_out_gate_only"
    assert judge.calls == 0  # opinion never dilutes the unseen-problems number
    # the normal cascade still judges
    r2 = h.score(Patch({"ops": []}))
    assert r2["judged"] is True and judge.calls == 1


def test_hybrid_over_shard_blind_gate_refuses_held_out_battery():
    """A hybrid whose gate cannot scope checks must REFUSE the held-out
    battery — returning its full-battery score would relabel search-visible
    numbers as unseen ones."""

    class BlindGate:
        name = "blind"

        def score(self, patch):
            return {"score": 1.0, "hard_fail": False, "results": []}

    h = HybridDomain(BlindGate(), None)
    assert h.supports_shard() is False
    r = h.score(Patch({"ops": []}), shard="test")
    assert r["note"] == "held_out_unscorable"
    assert r["reason"] == "gate_not_shard_aware"
    # ...and the run therefore takes the refusal path, not the reported one
    from sciforge.evolve import _accepts_shard
    assert _accepts_shard(h) is False
    assert _accepts_shard(GateDomain([{"id": "x", "cmd": "exit 0"}])) is True


# ---------------- 5. EvolutionRun reports a real held-out number ----------------
class ShardAwareDomain:
    """Search battery rewards HELDOUT_WIN (0.95 vs 0.9); held-out battery is a
    clean 1.0/0.5 split on the same marker — so the improvement is measurable
    only on the shard the search never saw."""

    name = "shard_aware"

    def __init__(self):
        self.calls: list[str | None] = []

    def score(self, patch, *, shard=None):
        self.calls.append(shard)
        txt = json.dumps(patch["ops"], ensure_ascii=False)
        win = "HELDOUT_WIN" in txt
        if shard == "test":
            return {"score": 1.0 if win else 0.5}
        return {"score": 0.1 if "CORRUPT" in txt else (0.95 if win else 0.9)}


def _heldout_run(tmp_path, monkeypatch, heldout):
    root = tmp_path / "repo"
    (root / "skills" / "demo").mkdir(parents=True)
    (root / SKILL).write_text("# Demo Skill\n\n## Protocol\n\nDo the thing.\n")
    monkeypatch.setattr(evolve_mod, "apply_patch",
                        lambda ws, patch, checkout=None: apply_patch(ws, patch, checkout=root))
    monkeypatch.setattr(evolve_mod, "revert_patch", lambda ws, applied: None)
    seed = Patch({"ops": [{"path": SKILL, "old": "Do the thing.",
                           "new": "Do the thing.\n> RSI note: seed."}]})

    def mutator(parent, inspire):
        return Patch({"ops": [{"path": SKILL, "old": "Do the thing.",
                               "new": "Do the thing.\n> RSI note: HELDOUT_WIN."}]})

    dom = ShardAwareDomain()
    er = EvolutionRun(root, dom, mutator, algorithm="puct", budget=1,
                      seed_patch=seed, heldout=heldout)
    return er, dom


def test_evolution_run_reports_held_out_improvement(tmp_path, monkeypatch):
    er, dom = _heldout_run(tmp_path, monkeypatch,
                           heldout={"reportable": True, "n_test": 4,
                                    "min_required": 2, "reason": None})
    out = er.run()
    assert out["status"] == "done"
    held = out["held_out"]
    assert held["reported"] is True and held["reason"] is None
    assert held["score"] == 1.0            # the winner on the unseen shard
    assert held["baseline_score"] == 0.5   # the seed on the unseen shard
    assert held["improvement"] == pytest.approx(0.5)
    assert held["test_shard_size"] == 4
    # the held-out battery was touched exactly twice (baseline + winner), at
    # the very end — never during search or probe
    assert dom.calls.count("test") == 2
    assert dom.calls[-2:] == ["test", "test"]
    assert "test" not in dom.calls[:-2]
    # and the verdict is in the replayable trail
    assert '"kind": "held_out"' in Path(er.events_path).read_text()
    # history labels are honest: search evals are "search", held-out are "test"
    shards = [r.get("shard") for r in out["history"]]
    assert shards.count("search") == 2 and shards.count("test") == 2
    assert "final" not in shards and "gate" not in shards


def test_evolution_run_refuses_when_test_shard_too_small(tmp_path, monkeypatch):
    """The refusal safety net: viable domain, unviable shard -> refuse, and the
    held-out battery is never scored at all."""
    er, dom = _heldout_run(tmp_path, monkeypatch,
                           heldout={"reportable": False, "n_test": 1,
                                    "min_required": 2,
                                    "reason": "held_out_shard_too_small"})
    out = er.run()
    held = out["held_out"]
    assert held["reported"] is False
    assert held["reason"] == "held_out_shard_too_small"
    assert held["detail"] and held["final_battery_score"] == pytest.approx(0.95)
    assert "test" not in dom.calls  # no held-out scoring happened
    shards = [r.get("shard") for r in out["history"]]
    assert "final" in shards and "test" not in shards


def test_evolution_run_refuses_when_seed_fails_the_guard(tmp_path, monkeypatch):
    """No baseline -> no improvement claim, even with a viable shard."""
    root = tmp_path / "repo"
    (root / "skills" / "demo").mkdir(parents=True)
    (root / SKILL).write_text("# Demo Skill\n\n## Protocol\n\nDo the thing.\n")
    monkeypatch.setattr(evolve_mod, "apply_patch",
                        lambda ws, patch, checkout=None: apply_patch(ws, patch, checkout=root))
    monkeypatch.setattr(evolve_mod, "revert_patch", lambda ws, applied: None)
    bad_seed = Patch({"ops": [{"path": "tests/test_x.py", "old": "a", "new": "b"}]})
    dom = ShardAwareDomain()
    er = EvolutionRun(root, dom, lambda p, i: bad_seed, algorithm="puct", budget=1,
                      seed_patch=bad_seed, heldout={"reportable": True, "n_test": 4})
    out = er.run()
    held = out["held_out"]
    assert held["reported"] is False
    assert held["reason"] == "held_out_baseline_unevaluable"


def test_golden_checks_build_sharded_battery():
    """The CLI's check set: one held-out check per test-shard problem, tagged."""
    from sciforge import evolve_cli
    checks = evolve_cli._golden_checks(shard_golden=True)
    by_id = {c["id"]: c for c in checks}
    assert "golden:core" in by_id and "shard" not in by_id["golden:core"]
    assert by_id["golden:rollout"]["shard"] == "search"
    assert by_id["golden:gate"]["shard"] == "search"
    test_ids = [c["id"] for c in checks if c["id"].startswith("golden:test:")]
    assert len(test_ids) == 4
    assert all(by_id[i]["shard"] == "test" for i in test_ids)
    assert all(not by_id[i].get("hard") for i in test_ids)  # measurement, not veto
    # the monolithic cfg golden entry is gone in sharded mode
    assert "golden" not in by_id
    # legacy (unsharded) mode still emits the single battery check
    legacy = {c["id"] for c in evolve_cli._golden_checks(shard_golden=False)}
    assert "golden" in legacy
