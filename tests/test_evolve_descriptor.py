"""MAP-Elites behavioral descriptor tests (task #9).

The archive's second axis used to be an md5 bucket of the patch TEXT —
"pseudo diversity": collision avoidance dressed as behavior. It is now a
behavioral bucket from the scorer's own byproduct: GateDomain returns the
per-check pass count in score()["features"] (the same vector it already
computed before collapsing it to a fraction), and the scalar score is the
fallback for scorers without structured features.

Pins:
 1. the behavioral axis separates candidates with different gate outcomes;
 2. same behavior (+ same size) -> same cell, regardless of patch text;
 3. an empty patch maps to bin 0 and never crashes insert/migrate (the old
    min(len(ops)-1, 3) produced -1 and survived only via index wrap);
 4. GateDomain's structured features leave the score semantics untouched;
 5. EvolutionRun threads the byproduct into the archive and the history;
 6. old-shape archive entries (no "passed"/"n_checks" keys) still work with
    migrate/parents/best.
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
from sciforge.evolve import (EvolutionRun, GateDomain, MapElites, Patch,  # noqa: E402
                             apply_patch)

SKILL = "skills/demo/SKILL.md"


def _op(old, new, path=SKILL):
    return {"path": path, "old": old, "new": new}


class _SepDomain:
    name = "sep"

    def score(self, patch):
        good = not any("CORRUPT" in o["new"] for o in patch["ops"])
        return {"score": 0.9 if good else 0.1}


# ---------------- 1. the axis separates different gate outcomes ----------------
def test_behavior_axis_separates_different_gate_outcomes():
    me = MapElites(_SepDomain(), islands=2, bins=4)
    f_pass = {"pass_count": 7, "n_checks": 7}
    f_fail = {"pass_count": 1, "n_checks": 7}
    assert MapElites._features(Patch({"ops": []}), f_pass, 4)[1] != \
        MapElites._features(Patch({"ops": []}), f_fail, 4)[1]
    me.insert(Patch({"ops": [_op("x", "y")]}), 0.9, features=f_pass)
    me.insert(Patch({"ops": [_op("x", "y")]}), 0.5, features=f_fail)
    occupied = [c for row in me.grid for c in row if c["candidate"]]
    assert len(occupied) == 2  # different measured behavior -> different cells


def test_same_behavior_same_cell_regardless_of_text():
    me = MapElites(_SepDomain(), islands=1, bins=4)
    f = {"pass_count": 3, "n_checks": 4}
    p = Patch({"ops": [_op("anchor", "replacement one")]})
    q = Patch({"ops": [_op("anchor", "replacement two — completely different text")]})
    assert MapElites._features(p, f, 4) == MapElites._features(q, f, 4)
    me.insert(p, 0.75, features=f)
    me.insert(q, 0.8, features=f)
    occupied = [c for row in me.grid for c in row if c["candidate"]]
    assert len(occupied) == 1  # same behavior + same size -> one cell...
    assert occupied[0]["score"] == 0.8  # ...which keeps the best


def test_score_only_scorer_falls_back_to_the_score_bucket():
    assert MapElites._features(Patch({"ops": []}), {"score": 0.0})[1] == 0
    assert MapElites._features(Patch({"ops": []}), {"score": 0.99})[1] == 3
    assert MapElites._features(Patch({"ops": []}), None)[1] == 0
    assert MapElites._behavior_bucket({"pass_count": 2, "n_checks": 8}) == 1


# ---------------- 3. empty ops never produce a negative bin ----------------
def test_empty_patch_maps_to_bin_zero_and_never_crashes():
    empty = Patch({"ops": []})
    single = Patch({"ops": [_op("a", "b")]})
    assert MapElites._features(empty)[0] == 0            # was -1 before #9
    assert MapElites._features(single)[0] == 0           # 0-1 ops share bin 0
    assert MapElites._features(Patch({"ops": [_op("a", "b"), _op("c", "d")]}))[0] == 1
    assert MapElites._features(Patch({"ops": [_op("a", "b")] * 5}))[0] == 3
    cx, dv = MapElites._features(empty, {"pass_count": 0, "n_checks": 4}, 4)
    assert cx == 0 and 0 <= dv <= 3
    me = MapElites(_SepDomain(), islands=2, bins=4)
    me.insert(empty, 0.0, features={"pass_count": 0, "n_checks": 4})
    me.insert(single, 0.5, features={"pass_count": 2, "n_checks": 4})
    me.migrate()   # the -1 index used to wrap by accident here; now it is just valid
    cand, score, _insp = me.parents()
    assert cand is not None and score >= 0


# ---------------- 4. GateDomain returns features without changing semantics ----------------
def test_gate_domain_features_leave_score_semantics_untouched(tmp_path):
    checks = [
        {"id": "a", "cmd": "exit 0"},
        {"id": "b", "cmd": "exit 1"},
        {"id": "c", "cmd": "exit 0", "hard": ["c"]},
    ]
    d = GateDomain(checks, root=tmp_path)
    r = d.score(Patch({"ops": []}))
    assert r["score"] == pytest.approx(2 / 3)   # fraction semantics unchanged
    assert r["hard_fail"] is False
    assert r["features"] == {"pass_count": 2, "n_checks": 3, "failed": ["b"]}


# ---------------- 5. EvolutionRun threads the byproduct into the archive ----------------
def test_evolution_run_threads_features_into_the_archive(tmp_path, monkeypatch):
    """openevolve path: archive entries and history carry the scorer byproduct,
    so the grid really is indexed by measured behavior."""
    root = tmp_path / "repo"
    (root / "skills" / "demo").mkdir(parents=True)
    (root / SKILL).write_text("# Demo Skill\n\n## Protocol\n\nDo the thing.\n")
    monkeypatch.setattr(evolve_mod, "apply_patch",
                        lambda ws, patch, checkout=None: apply_patch(ws, patch, checkout=root))
    monkeypatch.setattr(evolve_mod, "revert_patch", lambda ws, applied: None)

    class FeatDomain:
        name = "feat"

        def score(self, patch, *, shard=None):
            txt = json.dumps(patch["ops"], ensure_ascii=False)
            k = 1 if "CORRUPT" in txt else (7 if "WIN" in txt else 3)
            return {"score": k / 7, "features": {"pass_count": k, "n_checks": 7,
                                                 "failed": []}}

    seed = Patch({"ops": [{"path": SKILL, "old": "Do the thing.",
                           "new": "Do the thing.\n> RSI note: seed."}]})

    def mutator(parent, inspire):
        return Patch({"ops": [{"path": SKILL, "old": "Do the thing.",
                               "new": "Do the thing.\n> RSI note: WIN."}]})

    er = EvolutionRun(root, FeatDomain(), mutator, algorithm="openevolve", budget=1,
                      seed_patch=seed)
    out = er.run()
    assert out["status"] == "done"
    arch = er.engine.archive
    assert arch and all(a["passed"] is not None and a["n_checks"] == 7 for a in arch)
    assert {a["passed"] for a in arch} == {3, 7}  # seed vs winner: different behavior
    feats = [r.get("features") for r in out["history"] if r.get("features")]
    assert feats and all(f["n_checks"] == 7 for f in feats)


# ---------------- 6. old-shape archive entries keep working ----------------
def test_old_shape_archive_entries_survive_migrate_and_parents():
    """Pre-#9 archive rows have no passed/n_checks keys; readers must not
    assume the new keys exist (the grid is still bins x bins, so the index
    math is unchanged)."""
    me = MapElites(_SepDomain(), islands=2, bins=4)
    old_cand = Patch({"ops": [_op("a", "b")]})
    me.archive.append({"score": 0.5, "candidate": old_cand, "island": 0,
                       "cx": 1, "div": 2, "gen": 0})
    me.grid[0][1 * 4 + 2] = {"score": 0.5, "candidate": old_cand, "cx": 1, "div": 2}
    me.migrate()  # must not KeyError on the missing keys
    cand, score, _insp = me.parents()
    assert cand is not None
    best, best_score = me.best()
    assert best is old_cand and best_score == 0.5
