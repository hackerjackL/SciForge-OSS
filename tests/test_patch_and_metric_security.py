"""Regression tests for four P0 defects found in the v1.8.1 audit.

Each test pins a defect that was *reported as fixed* but was still live on disk
when this file was written. They are adversarial on purpose: every one of them
constructs the hostile input and asserts the system refuses it, rather than
asserting a code path exists.

  1. `apply_patch` path traversal — `editable()` only tested the path PREFIX,
     so `skills/../../kernel/sciforge/pipeline.py` passed and, joined with the
     root, wrote outside the sandbox (and `checkout` defaults to REPO_ROOT).
  2. `sota.record_iteration` optimum fallback — a leg with no declared
     optimum/incumbent fell back to the candidate's OWN score, making
     `closed_fraction` return 1.0 for every result, regressions included.
  3. `s2/ideas.record_round` never wrote `seed_candidates`, so
     `next_exploration_seed` had a reader with no writer and the exploration
     guarantee could only ever return None.
  4. `sources.poll_source` with a blank path — `Path("")` is `Path(".")` and
     `Path(".").is_dir()` is True, so an inbox source with no path globbed
     every *.md in the process CWD and enqueued the repo's own docs.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_patch_and_metric_security.py -q``
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10 (X | Y syntax)", allow_module_level=True)
sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge.evolve import Patch, apply_patch, editable  # noqa: E402
from sciforge.s2 import ideas  # noqa: E402
from sciforge.sources import poll_source  # noqa: E402
from sciforge import sota  # noqa: E402


# ---------------------------------------------------------------------------
# 1. apply_patch must not write outside the sandbox
# ---------------------------------------------------------------------------

def _sandbox(tmp_path: Path) -> tuple[Path, Path]:
    """(root, outside) — a root with a skills/ dir and a sibling to escape to."""
    root = tmp_path / "sandbox"
    (root / "skills").mkdir(parents=True)
    (root / "skills" / "a.md").write_text("hello", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.txt"
    victim.write_text("ORIGINAL", encoding="utf-8")
    return root, victim


@pytest.mark.parametrize("bad", [
    "skills/../../outside/victim.txt",
    "skills/../kernel/sciforge/pipeline.py",
    "skills/./../outside/victim.txt",
    "skills//../../outside/victim.txt",
    "skills/..\\..\\outside\\victim.txt",
    "/etc/passwd",
    "skills/",
    "",
])
def test_editable_rejects_every_escape(tmp_path, bad):
    """The old check was `path.startswith(MUTABLE_ALLOW)`, which all of these
    satisfy. A prefix test cannot see `..`."""
    assert not editable(bad), bad


def test_editable_still_allows_the_real_surface():
    assert editable("skills/auto-pipeline/SKILL.md")
    assert editable("skills/support/citation-audit/SKILL.md")


def test_frozen_paths_under_skills_stay_frozen(tmp_path):
    """The regression this file's own first draft introduced: tightening the
    traversal check dropped the FROZEN_PREFIXES test, which made
    `skills/shared-references/schemas/x.json` editable. It lives under
    `skills/` and must stay immutable, so both checks have to coexist."""
    for frozen in ("skills/shared-references/schemas/x.json",
                   "skills/shared-references/schemas/RUNSTATE.schema.json"):
        assert not editable(frozen), frozen
    root = tmp_path / "sandbox"
    (root / "skills" / "shared-references" / "schemas").mkdir(parents=True)
    target = root / "skills" / "shared-references" / "schemas" / "x.json"
    target.write_text('{"a": 1}', encoding="utf-8")
    p = Patch({"ops": [{"path": "skills/shared-references/schemas/x.json",
                        "old": '{"a": 1}', "new": '{"a": 2}'}]})
    r = apply_patch(root, p, checkout=root)
    assert r["applied"] == [], r
    assert r["rejected"][0]["reason"] == "frozen_path", r
    assert target.read_text(encoding="utf-8") == '{"a": 1}'


def test_apply_patch_refuses_to_write_outside_the_root(tmp_path):
    root, victim = _sandbox(tmp_path)
    rel = "skills/../../outside/victim.txt"
    p = Patch({"ops": [{"path": rel, "old": "ORIGINAL", "new": "PWNED"}]})
    r = apply_patch(root, p, checkout=root)
    assert r["applied"] == [], r
    assert r["rejected"], r
    # the decisive assertion: the file OUTSIDE the root is untouched
    assert victim.read_text(encoding="utf-8") == "ORIGINAL"


def test_apply_patch_still_writes_inside_the_root(tmp_path):
    root, _ = _sandbox(tmp_path)
    p = Patch({"ops": [{"path": "skills/a.md", "old": "hello", "new": "bye"}]})
    r = apply_patch(root, p, checkout=root)
    assert r["ok"] is True, r
    assert (root / "skills" / "a.md").read_text(encoding="utf-8") == "bye"


def test_resolve_within_rejects_a_symlink_that_points_out(tmp_path):
    """Defence in depth: `editable()` is a string check, so a symlink planted
    inside skills/ still needs the resolve check."""
    root, victim = _sandbox(tmp_path)
    link = root / "skills" / "escape.md"
    try:
        link.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this filesystem")
    p = Patch({"ops": [{"path": "skills/escape.md", "old": "ORIGINAL",
                        "new": "PWNED"}]})
    r = apply_patch(root, p, checkout=root)
    assert victim.read_text(encoding="utf-8") == "ORIGINAL"


# ---------------------------------------------------------------------------
# 2. sota must not score a regression as a perfect closed fraction
# ---------------------------------------------------------------------------

def _write_target(ws: Path, benches: list[dict]) -> None:
    p = ws / sota.TARGET_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"benchmarks": benches, "direction": "maximize"}),
                 encoding="utf-8")


def test_a_leg_without_a_declared_optimum_is_not_scored(tmp_path):
    """optimum := score made closed_fraction 1.0 for EVERY result."""
    ws = tmp_path / "ws"
    _write_target(ws, [{"name": "b", "baseline": 10.0}])
    rec = sota.record_iteration(ws, "v1", {"b": {"score": 6.0, "baseline": 10.0}})
    assert "b" not in rec["closed"], rec
    assert rec.get("unmeasured_legs") == ["b"], rec


def test_a_regression_now_scores_zero_not_one(tmp_path):
    ws = tmp_path / "ws"
    _write_target(ws, [{"name": "b", "baseline": 10.0, "optimum": 20.0}])
    rec = sota.record_iteration(ws, "v1", {"b": {"score": 6.0, "baseline": 10.0}})
    assert rec["closed"]["b"] == 0.0, rec
    assert rec["headline"] == 0.0, rec


def test_an_improvement_still_scores_its_true_fraction(tmp_path):
    ws = tmp_path / "ws"
    _write_target(ws, [{"name": "b", "baseline": 10.0, "optimum": 20.0}])
    rec = sota.record_iteration(ws, "v1", {"b": {"score": 15.0, "baseline": 10.0}})
    assert rec["closed"]["b"] == pytest.approx(0.5), rec


def test_unmeasured_legs_are_disclosed_not_silently_dropped(tmp_path):
    """A reader must not be able to mistake "1.0 on the measured legs" for
    "every leg was measured"."""
    ws = tmp_path / "ws"
    _write_target(ws, [{"name": "known", "baseline": 10.0, "optimum": 20.0},
                       {"name": "unknown", "baseline": 5.0}])
    rec = sota.record_iteration(ws, "v1", {
        "known": {"score": 20.0, "baseline": 10.0},
        "unknown": {"score": 99.0, "baseline": 5.0},
    })
    assert rec["closed"] == {"known": 1.0}, rec
    assert rec["unmeasured_legs"] == ["unknown"], rec


# ---------------------------------------------------------------------------
# 3. the exploration guarantee must have a writer
# ---------------------------------------------------------------------------

def test_record_round_writes_the_seed_universe(tmp_path):
    ws = tmp_path / "ws"
    seeds = [{"id": "s1", "novelty": 0.9}, {"id": "s3", "novelty": 0.7}]
    ideas.record_round(ws, pool=[{"id": "s1"}], seeds=seeds, trace=[])
    doc = ideas.load(ws)
    assert {s["id"] for s in doc["seed_candidates"]} == {"s1", "s3"}


def test_next_exploration_seed_returns_a_seed_never_explored(tmp_path):
    ws = tmp_path / "ws"
    seeds = [{"id": "s1", "novelty": 0.9}, {"id": "s3", "novelty": 0.7}]
    ideas.record_round(ws, pool=[{"id": "s1"}], seeds=seeds, trace=[])
    # s1 was explored this round; s3 was offered but never ranked in
    assert ideas.next_exploration_seed(ws) == "s3"


def test_next_exploration_seed_is_none_once_everything_is_explored(tmp_path):
    ws = tmp_path / "ws"
    seeds = [{"id": "s1"}, {"id": "s2"}]
    ideas.record_round(ws, pool=[{"id": "s1"}, {"id": "s2"}], seeds=seeds, trace=[])
    assert ideas.next_exploration_seed(ws) is None


def test_the_seed_universe_accumulates_across_rounds(tmp_path):
    ws = tmp_path / "ws"
    ideas.record_round(ws, pool=[{"id": "s1"}], seeds=[{"id": "s1"}], trace=[])
    ideas.record_round(ws, pool=[{"id": "s2"}], seeds=[{"id": "s2"}], trace=[])
    doc = ideas.load(ws)
    assert {s["id"] for s in doc["seed_candidates"]} == {"s1", "s2"}


# ---------------------------------------------------------------------------
# 4. a source with no path must not consume the process CWD
# ---------------------------------------------------------------------------

def test_a_blank_path_yields_nothing_rather_than_the_cwd(tmp_path, monkeypatch):
    """`Path("")` is `Path(".")` and `Path(".").is_dir()` is True — the old code
    globbed the CWD and enqueued the repo's own markdown as problems."""
    (tmp_path / "README.md").write_text("# not a problem", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("# also not", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert poll_source({"id": "broken", "kind": "inbox", "path": ""}) == []
    assert poll_source({"id": "broken", "kind": "jsonl", "path": ""}) == []
    # and it did not create ./done/ or move anything
    assert not (tmp_path / "done").exists()
    assert (tmp_path / "README.md").exists()


def test_a_manual_source_needs_no_path(tmp_path):
    assert poll_source({"id": "m", "kind": "manual", "path": ""}) == []


def test_a_real_inbox_still_works(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "q1.md").write_text("a real briefing", encoding="utf-8")
    out = poll_source({"id": "ok", "kind": "inbox", "path": str(inbox)})
    assert [o["id"] for o in out] == ["q1"], out
    assert out[0]["problem"].startswith("a real briefing")
