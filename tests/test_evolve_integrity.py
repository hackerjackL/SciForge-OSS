"""Integrity tests for the RSI evolution engine (kernel/sciforge/evolve.py).

Each test pins one audited defect; the discipline under test is the repo's own:
never claim what the code does not enforce.

 1. Patch identity — `digest()` must cover the COMPLETE op text. The old
    `text()` truncated old/new to 80 chars, so two candidates differing only
    after char 80 shared one digest, and digest is the candidate identity in
    the run history (archive dedup key).
 2. Held-out honesty — `EvolutionRun.run()` must REFUSE to report a held-out
    number (explicit reason) when no shard-scored domain exists or the test
    shard is too small, instead of re-labeling the same-battery re-score.
    (Task #8 then wired real held-out scoring for shard-aware domains; the
    refusal contract below still covers the non-scorable setups.)
 3. MAP-Elites descriptor — T2 pinned the honest contract of the text-hash
    axis; task #9 replaced it with a behavioral axis (the scorer's per-check
    pass count, score as fallback). The size axis stays the op count. See
    tests/test_evolve_descriptor.py for the behavioral pins.

Stdlib + pytest only; no network, no subprocess gates, no real-repo writes.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10", allow_module_level=True)
sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge import evolve as evolve_mod  # noqa: E402
from sciforge import evolve_cli  # noqa: E402
from sciforge.evolve import (EvolutionRun, MapElites, Patch, apply_patch,  # noqa: E402
                             split_shards)

SKILL = "skills/demo/SKILL.md"


def _op(old, new, path=SKILL):
    return {"path": path, "old": old, "new": new}


def _viability():
    fn = getattr(evolve_mod, "heldout_viability", None)
    assert fn is not None, "heldout_viability() is not implemented in evolve.py"
    return fn


def _min_heldout():
    n = getattr(evolve_mod, "MIN_HELDOUT_ITEMS", None)
    assert n is not None, "MIN_HELDOUT_ITEMS is not defined in evolve.py"
    return n


# ---------------- defect 1: digest identity covers the full text ----------------
def test_digest_distinguishes_patches_differing_after_80_chars():
    """The 80-char truncation made these two candidates share one digest."""
    head = "x" * 80
    a = Patch({"ops": [_op("anchor", head + "AAA tail")]})
    b = Patch({"ops": [_op("anchor", head + "BBB tail")]})
    assert a.text() != b.text()      # the identity input differs...
    assert a.digest() != b.digest()  # ...so the identity must differ
    # same collision on the anchor (old) side, past the old cutoff
    c = Patch({"ops": [_op("a" * 80 + "one", "replacement")]})
    d = Patch({"ops": [_op("a" * 80 + "two", "replacement")]})
    assert c.digest() != d.digest()
    # and past the cutoff on BOTH fields at once
    e = Patch({"ops": [_op("a" * 90 + "one", "b" * 90 + "one")]})
    f = Patch({"ops": [_op("a" * 90 + "two", "b" * 90 + "two")]})
    assert e.digest() != f.digest()


def test_digest_is_stable_order_sensitive_and_content_addressed():
    p = Patch({"ops": [_op("o1", "n1"), _op("o2", "n2")]})
    assert p.digest() == p.digest()  # deterministic (dedup still works)
    q = Patch({"ops": [_op("o2", "n2"), _op("o1", "n1")]})
    assert p.digest() != q.digest()  # op order is part of identity
    r = Patch({"ops": [_op("o1", "n1"), _op("o2", "n2")]})
    assert p.digest() == r.digest()  # identical content -> identical digest
    # `rationale` is metadata, not identity: it never entered text()
    s = Patch({"ops": [_op("o1", "n1"), _op("o2", "n2")], "rationale": "x"})
    assert p.digest() == s.digest()


# ---------------- defect 2: held-out refusal + shard viability ----------------
GOLDEN4 = [{"id": f"G{i}"} for i in range(4)]
GOLDEN3 = [{"id": f"G{i}"} for i in range(3)]
GOLDEN2 = [{"id": f"G{i}"} for i in range(2)]
GOLDEN1 = [{"id": "G0"}]
GOLDEN0: list = []


def test_split_shards_partitions_deterministically():
    s = split_shards(GOLDEN4)
    assert [g["id"] for g in s["rollout"]] == ["G0"]
    assert [g["id"] for g in s["gate"]] == ["G1"]
    assert [g["id"] for g in s["test"]] == ["G2", "G3"]
    assert split_shards(GOLDEN4) == s  # deterministic, no RNG
    # every problem lands in exactly one shard
    assert sorted(g["id"] for v in s.values() for g in v) == ["G0", "G1", "G2", "G3"]


def test_heldout_viability_refuses_empty_or_single_problem_test_shard():
    """0/1 held-out problems cannot back an improvement claim — refuse, don't fake."""
    viability = _viability()
    for golden, reason in ((GOLDEN0, "held_out_shard_empty"),
                           (GOLDEN1, "held_out_shard_too_small"),
                           (GOLDEN3, "held_out_shard_too_small")):
        v = viability(golden)
        assert v["reportable"] is False, golden
        assert v["reason"] == reason
        assert v["n_test"] == len(split_shards(golden)["test"])
        assert v["min_required"] == _min_heldout()
        assert v["shards"] == split_shards(golden)


def test_heldout_viability_refuses_split_with_empty_search_side():
    """2 problems 40/40/20 -> everything held out, nothing ranked on: vacuous."""
    v = _viability()(GOLDEN2)
    assert v["n_test"] == 2  # the test shard is big enough...
    assert v["reportable"] is False
    assert v["reason"] == "search_shards_empty"  # ...but the search saw nothing


def test_heldout_viability_accepts_the_shipped_four_problem_set_barely():
    v = _viability()(GOLDEN4)
    assert v["reportable"] is True and v["reason"] is None
    assert v["n_test"] == _min_heldout()  # 40/40/20 of 4 -> exactly the minimum


class _SepDomain:
    """Separating scorer: clean seed 0.9, corrupted 0.1 (probe passes)."""
    name = "sep"

    def score(self, patch):
        good = not any("CORRUPT" in o["new"] for o in patch["ops"])
        return {"score": 0.9 if good else 0.1}


def _seed_patch():
    return Patch({"ops": [{"path": SKILL, "old": "Do the thing.",
                           "new": "Do the thing.\n> RSI note: seed."}]})


def test_evolution_run_refuses_to_report_held_out(tmp_path, monkeypatch):
    """The final re-score runs the SAME battery the search was ranked on; it
    must be recorded as a confirmation and explicitly NOT reported as held-out."""
    root = tmp_path / "repo"
    (root / "skills" / "demo").mkdir(parents=True)
    (root / SKILL).write_text("# Demo Skill\n\n## Protocol\n\nDo the thing.\n")
    # same wiring as run_evolve_cli: apply/revert resolve against the scratch tree
    monkeypatch.setattr(evolve_mod, "apply_patch",
                        lambda ws, patch, checkout=None: apply_patch(ws, patch, checkout=root))
    monkeypatch.setattr(evolve_mod, "revert_patch", lambda ws, applied: None)
    er = EvolutionRun(root, _SepDomain(), lambda p, i: p, algorithm="puct",
                      budget=1, seed_patch=_seed_patch())
    out = er.run()

    assert out["status"] == "done"
    held = out["held_out"]
    assert isinstance(held, dict), "held_out must be a verdict object, not a bare number"
    assert held["reported"] is False
    assert held["reason"] == "held_out_not_scorable"
    assert held["detail"]  # the refusal says WHY, in words
    # the same-battery confirmation still happens — under an honest label
    assert isinstance(held["final_battery_score"], float)
    assert held["final_battery_score"] == pytest.approx(out["best_score"])
    shards = [r.get("shard") for r in out["history"]]
    assert "final" in shards
    assert "test" not in shards  # no history entry may wear a held-out label


# ---------------- defect 3: MAP-Elites axes are size + behavior, not a text hash ----------------
def test_mapelites_axes_are_size_and_behavior_not_text_hash():
    """T2 pinned the honest contract of the old text-hash axis; task #9 replaced
    it. The size axis is the op count; the behavior axis comes from the
    scorer's byproduct (pass_count/n_checks, score as fallback) — never from a
    hash of the patch text."""
    p = Patch({"ops": [_op("anchor", "replacement text")]})
    assert MapElites._features(p) == MapElites._features(p)  # deterministic
    cx, dv = MapElites._features(p)
    assert 0 <= cx <= 3 and 0 <= dv <= 3
    # same patch, different measured behavior -> different cell (the axis is
    # behavioral now; under the old text-hash axis the cell never moved)
    assert MapElites._features(p, {"pass_count": 0, "n_checks": 7})[1] != \
        MapElites._features(p, {"pass_count": 7, "n_checks": 7})[1]
    # textually different, behaviorally identical -> same cell
    q = Patch({"ops": [_op("anchor", "replacement text!")]})
    assert MapElites._features(q, {"pass_count": 3, "n_checks": 7}) == \
        MapElites._features(p, {"pass_count": 3, "n_checks": 7})
    me = MapElites(_SepDomain(), islands=2, bins=4)
    me.insert(p, 0.1, features={"pass_count": 7, "n_checks": 7})
    me.insert(p, 0.9, features={"pass_count": 7, "n_checks": 7})
    occupied = [c for row in me.grid for c in row if c["candidate"] is not None]
    assert len(occupied) == 1  # one cell: same size + same behavior
    assert occupied[0]["score"] == 0.9  # the cell keeps the best (the archive's real job)


# ---------------- coordination: durable usage for the evolution search ----------------
def test_default_providers_forwards_workspace(monkeypatch):
    """The search's per-call usage must be constructed against a workspace so it
    lands in <ws>/.sciforge/USAGE_LOG.jsonl (providers' durable-usage contract)."""
    import sciforge.providers as providers_mod
    seen = {}

    class FakeProviders:
        def __init__(self, *args, workspace=None, **kw):
            seen["workspace"] = workspace

    monkeypatch.setattr(providers_mod, "Providers", FakeProviders)
    ws = Path("/tmp/fake-run-ws")
    evolve_cli._default_providers(workspace=ws)
    assert seen["workspace"] == ws


def test_default_providers_zero_arg_call_still_works(monkeypatch):
    """Existing tests stub `_default_providers` as a zero-arg callable; the
    optional workspace must not break that contract."""
    import sciforge.providers as providers_mod
    seen = {}

    class FakeProviders:
        def __init__(self, *args, workspace=None, **kw):
            seen["workspace"] = workspace

    monkeypatch.setattr(providers_mod, "Providers", FakeProviders)
    evolve_cli._default_providers()
    assert seen["workspace"] is None


def test_run_evolve_cli_persists_usage_in_the_run_workspace(tmp_path, monkeypatch, capsys):
    """Call-site pin: the search scores inside a disposable scratch clone, but
    its provider usage is constructed against the RUN workspace (a.workspace) —
    usage written into the clone would die with it while the durable-usage
    contract outlives it. The run also records the held-out refusal, never a
    re-labeled number, in the extension meta."""
    ws = tmp_path / "run_ws"
    (ws / ".sciforge").mkdir(parents=True)
    monkeypatch.setenv("SCIFORGE_EVO_WORKSPACE", str(tmp_path / "evo_ws"))
    monkeypatch.delenv("SCIFORGE_EVOLVE_MUTATOR", raising=False)
    proposes = tmp_path / "proposes.json"
    proposes.write_text(json.dumps({"proposals": [
        {"ops": [{"path": SKILL, "old": "a", "new": "b"}]}]}))

    # git clone of the scratch checkout: no subprocess in unit tests
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **kw: subprocess.CompletedProcess(a, 0, "", ""))

    seen: dict = {}

    class StubProviders:
        host_mode = True  # judge off; demo-mutator path

    def recorder(workspace=None):
        seen["workspace"] = workspace
        return StubProviders()

    monkeypatch.setattr(evolve_cli, "_default_providers", recorder)

    class StubRun:
        def __init__(self, *a, **kw):
            seen["run_kwargs"] = kw

        def note(self, *a, **kw):
            pass

        def run(self):
            return {"status": "done", "best_score": 0.9,
                    "best_patch": [{"path": SKILL, "old": "a", "new": "b"}],
                    "held_out": {"reported": False,
                                 "reason": "held_out_not_scorable",
                                 "detail": "d", "final_battery_score": 0.9},
                    "events": "x", "history": []}

    monkeypatch.setattr(evolve_cli, "EvolutionRun", StubRun)

    rc = evolve_cli.run_evolve_cli(
        SimpleNamespace(workspace=ws, proposes=proposes, algorithm="puct", budget=1))
    assert rc == 0
    assert seen["workspace"] == ws  # the RUN workspace, never the scratch clone

    out = json.loads(capsys.readouterr().out)
    assert out["held_out"]["reported"] is False
    meta = json.loads(next((ws / ".sciforge" / "skill-extensions").glob("*/meta.json")).read_text())
    assert meta["held_out"]["reported"] is False
    assert meta["held_out"]["reason"] == "held_out_not_scorable"
