"""L2 — Phase 2.5 idea elimination (contract: Loop-Back Integrity Registry).

    | L2 | Phase 2.5 | FALSIFIED | — | record idea elimination in
    |    |            |           |   | failed_ideas.json, continue evaluating
    |    |            |           |   | the next candidate | 1 per idea |
    |    |            |           |   | all candidates eliminated → BLOCKED |

Until this loop-back was encoded it had no mechanical form in Mode B: nothing
wrote failed_ideas.json, nothing counted the per-idea budget, and a run that
eliminated every candidate kept going. These tests drive the REAL Kernel with
the scripted mock host (no LLM, no subprocess) and cover:

  1. the trigger is the machine-readable falsification verdict (FALSIFIED),
     not a verdict-class guess — L1 (WEAKENED) keeps owning everything else;
  2. the elimination lands in refine-logs/failed_ideas.json, deduplicated by id;
  3. the run CONTINUES (no re-entry target) instead of rewinding;
  4. "1 per idea": re-eliminating the same idea is a deadloop, not a top-up;
  5. "all candidates eliminated" is a COUNT over the candidate pool;
  6. a PASS at 2.5 never replays a stale FALSIFIED record as a new elimination.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_loopback_l2_idea_elimination.py -q``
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

from sciforge.pipeline import Kernel, LB_CONTINUE, Verdict  # noqa: E402

RUN_ID = "LB2-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")

GAP_MD = """# Gap report — LB2-Q001

## GAP-1
Smith 2023 reports that the small-sample variance ordering remains untested at
n = 21; no study measured the ratio at this sample size. [@smith2023]

## GAP-2
Doe 2024 finds inconsistent rankings for n < 30; the discrepancy cannot be
explained by the asymptotic approximation. [@doe2024]
"""


class _HostModeProviders:
    host_mode = True


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    for key in OFFLINE_ENV:
        monkeypatch.delenv(key, raising=False)


def _start(ws: Path) -> Kernel:
    k = Kernel(ws)
    k.start(RUN_ID, PROBLEM, "lite", host="mock", human_skip=True)
    k._providers = _HostModeProviders()
    return k


def _install(ws: Path, script: dict) -> None:
    hostdir = ws / ".sciforge" / "host"
    hostdir.mkdir(parents=True, exist_ok=True)
    (hostdir / "mock_script.json").write_text(json.dumps(script, indent=1))


def _falsified_record(idea_id: str) -> dict:
    return {"idea_id": idea_id, "assumption_health": 2.1,
            "has_counterexample": True, "evidence_balance": "contradicts",
            "overall_outcome": "FALSIFIED",
            "remaining_risk": "core assumption contradicted by the literature"}


def _dag(ids: list[str]) -> dict:
    return {"schema_version": "1.1",
            "idea_dag": {"nodes": [{"id": i, "state": "low_fidelity"} for i in ids],
                         "root_ids": ids, "promoted_ids": [], "pruned_ids": []}}


def _drive_to_25(k: Kernel) -> None:
    """Walk the real DAG 0 -> 1 -> 1a -> 1b -> 4broad -> 2 so phase 2.5 is
    reached with a compiled REP (the loop-back's fallback check needs it)."""
    _install(k.ws, {"*": {"verdict": "PASS"},
                    "1b": {"verdict": "PASS",
                           "files": {"literature/GAP_REPORT.md": GAP_MD}}})
    for _ in range(20):
        if k.rs.data.get("current_phase") == "2.5":
            return
        r = k.step()
        assert r["status"] == "advanced", r
    raise AssertionError("never reached phase 2.5")


def _reenter_25(k: Kernel) -> None:
    """Send the run back to phase 2.5 the way a loop-back would (the DAG has no
    edge back to 2.5 today; L1 is what re-enters phase 2)."""
    k.rs.update(phase="2.5")
    k.rs.write()


def _failed_ideas(ws: Path) -> list[dict]:
    p = ws / ".sciforge" / "refine-logs" / "failed_ideas.json"
    return json.loads(p.read_text()) if p.exists() else []


def _loopbacks(k: Kernel, lid: str = "L2") -> list[dict]:
    return [e["payload"] for e in k.log.replay()
            if e["kind"] == "loopback" and e["payload"].get("id") == lid]


# ---------------------------------------------------------------------------
# 1. trigger
# ---------------------------------------------------------------------------

def test_l2_fires_on_falsified_and_records_the_elimination(tmp_path, monkeypatch):
    ws = tmp_path / "l2"
    k = _start(ws)
    _drive_to_25(k)
    # replace the script for phase 2.5 only: FAIL + a FALSIFIED record
    _install(ws, {"2.5": {"verdict": "FAIL", "notes": "assumption health 2.1",
                          "reason_code": "falsified",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    _falsified_record("idea_001")}}})
    r = k.step()

    # no re-entry target ("—"): the elimination is recorded and the run advances
    assert r["status"] == "advanced" and r["from"] == "2.5" and r["id"] == "L2"
    assert k.rs.data["current_phase"] == "2.5b"
    events = _loopbacks(k)
    assert len(events) == 1, events
    ev = events[0]
    assert ev["target"] is None and ev["idea_id"] == "idea_001"
    assert ev["action"] == "continue" and ev["round"] == 1
    assert ev["rep_fallback"] == "PASS", "L2 fired off-plan (REP fallback missing)"
    # the elimination itself
    ideas = _failed_ideas(ws)
    assert [i["id"] for i in ideas] == ["idea_001"]
    assert ideas[0]["reason"] and ideas[0]["loopback"] == "L2"
    # the legacy WEAKENED loop-back must NOT also have fired
    assert not _loopbacks(k, "L1")


def test_l2_leaves_l1_in_charge_of_undifferentiated_failure(tmp_path, monkeypatch):
    """The pre-existing behaviour is untouched: a 2.5 failure with no machine
    FALSIFIED verdict is L1 (WEAKENED -> regenerate), not L2."""
    ws = tmp_path / "l2-l1"
    k = _start(ws)
    _drive_to_25(k)
    _install(ws, {"2.5": {"verdict": "FAIL", "notes": "counterexample found"}})
    r = k.step()
    assert r["status"] == "loopback" and r["to"] == "2" and r["id"] == "L1"
    assert not _loopbacks(k, "L2")
    assert _failed_ideas(ws) == []


def test_l2_ignores_a_survive_record(tmp_path, monkeypatch):
    ws = tmp_path / "l2-survive"
    k = _start(ws)
    _drive_to_25(k)
    record = {"idea_id": "idea_001", "overall_outcome": "SURVIVE"}
    _install(ws, {"2.5": {"verdict": "FAIL",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    record}}})
    r = k.step()
    assert r["status"] == "loopback" and r["id"] == "L1"
    assert not _loopbacks(k, "L2")


def test_l2_does_not_replay_a_stale_record_on_a_pass(tmp_path, monkeypatch):
    """A PASS at 2.5 means this candidate survived; an older candidate's
    FALSIFIED record must not be re-eliminated (it would spend that idea's
    single per-idea budget a second time)."""
    ws = tmp_path / "l2-stale"
    k = _start(ws)
    _drive_to_25(k)
    _install(ws, {"2.5": {"verdict": "PASS",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    _falsified_record("idea_001")}}})
    r = k.step()
    assert r["status"] == "advanced" and "id" not in r
    assert not _loopbacks(k, "L2")
    assert _failed_ideas(ws) == []


# ---------------------------------------------------------------------------
# 2. "1 per idea" — the budget
# ---------------------------------------------------------------------------

def test_l2_second_elimination_of_the_same_idea_blocks(tmp_path, monkeypatch):
    ws = tmp_path / "l2-dup"
    k = _start(ws)
    _drive_to_25(k)
    script = {"2.5": {"verdict": "FAIL", "reason_code": "falsified",
                      "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                _falsified_record("idea_001")}}}
    _install(ws, script)
    assert k.step()["status"] == "advanced"
    assert [i["id"] for i in _failed_ideas(ws)] == ["idea_001"]

    _reenter_25(k)
    r = k.step()
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "l2_idea_budget_exhausted"
    assert r["reason"] == "loopback exhausted"
    assert k.rs.status == "paused_blocked"
    assert k.rs.data["reason_code"] == "l2_idea_budget_exhausted"
    exhausted = [e for e in k.log.replay() if e["kind"] == "loopback_exhausted"]
    assert exhausted and exhausted[-1]["payload"]["id"] == "L2"
    assert exhausted[-1]["payload"]["class"] == "idea_001"
    # the corpus is not duplicated
    assert [i["id"] for i in _failed_ideas(ws)] == ["idea_001"]


def test_l2_pool_exhaustion_blocks_when_no_candidate_is_left(tmp_path, monkeypatch):
    ws = tmp_path / "l2-pool"
    k = _start(ws)
    _drive_to_25(k)
    (ws / ".sciforge" / "refine-logs" / "IDEA_DAG.json").write_text(
        json.dumps(_dag(["idea_001", "idea_002"])))
    _install(ws, {"2.5": {"verdict": "FAIL", "reason_code": "falsified",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    _falsified_record("idea_001")}}})
    assert k.step()["status"] == "advanced"
    ev = _loopbacks(k)[-1]
    assert ev["pool"] == {"readable": True, "total": 2, "eliminated": 1,
                          "remaining": 1}, ev["pool"]

    # second candidate: the pool is now empty -> exhaustion exit
    _reenter_25(k)
    _install(ws, {"2.5": {"verdict": "FAIL", "reason_code": "falsified",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    _falsified_record("idea_002")}}})
    r = k.step()
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "l2_all_candidates_eliminated"
    assert k.rs.status == "paused_blocked"
    assert k.rs.data["reason_code"] == "l2_all_candidates_eliminated"
    # both eliminations are still on disk — the block is not a silent drop
    assert sorted(i["id"] for i in _failed_ideas(ws)) == ["idea_001", "idea_002"]
    assert _loopbacks(k)[-1]["pool"]["remaining"] == 0


def test_l2_a_gate_retry_is_not_a_second_elimination(tmp_path, monkeypatch):
    """A rejected boundary gate re-dispatches 2.5 with the same FALSIFIED
    record. That is one elimination attempt, not two: the per-idea budget must
    not be spent on a technicality."""
    from sciforge import rep as rep_mod
    ws = tmp_path / "l2-retry"
    k = _start(ws)
    _drive_to_25(k)
    _install(ws, {"2.5": {"verdict": "FAIL", "reason_code": "falsified",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    _falsified_record("idea_001")}}})
    # remove the compiled plan: rep_plan_present now rejects the 2.5 boundary,
    # so the phase is retried with the very same artifacts
    (ws / ".sciforge" / "audits" / "REP.json").unlink()
    results = [k.step() for _ in range(2)]
    assert [r["status"] for r in results] == ["gate_fail", "gate_fail"]
    # the retries are the gate cap's business, never L2's per-idea budget
    assert k.rs.status != "paused_blocked"
    assert not [e for e in k.log.replay() if e["kind"] == "loopback_exhausted"]
    assert [i["id"] for i in _failed_ideas(ws)] == ["idea_001"]
    # and the boundary retries did not multiply the elimination record: every
    # attempt of the SAME round is one elimination
    l2 = _loopbacks(k)
    assert len(l2) == 2 and all(e["idea_id"] == "idea_001" for e in l2)
    assert all(e["action"] == "continue" for e in l2)
    # with the plan restored the same boundary commits, still one idea on record
    rep_mod.compile_rep(ws, k.graph)
    r = k.step()
    assert r["status"] == "advanced" and r["id"] == "L2"
    assert [i["id"] for i in _failed_ideas(ws)] == ["idea_001"]
    assert len(_loopbacks(k)) == 3


def test_l2_pruned_dag_nodes_count_as_eliminated(tmp_path, monkeypatch):
    """A node the DAG already pruned is eliminated by ideation itself, so it
    cannot keep a run alive after every other candidate is gone."""
    ws = tmp_path / "l2-pruned"
    k = _start(ws)
    _drive_to_25(k)
    dag = _dag(["idea_001", "idea_002"])
    dag["idea_dag"]["nodes"][1]["state"] = "pruned"
    (ws / ".sciforge" / "refine-logs" / "IDEA_DAG.json").write_text(json.dumps(dag))
    _install(ws, {"2.5": {"verdict": "FAIL", "reason_code": "falsified",
                          "files": {".sciforge/refine-logs/FALSIFICATION_RECORD.json":
                                    _falsified_record("idea_001")}}})
    r = k.step()
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "l2_all_candidates_eliminated"


# ---------------------------------------------------------------------------
# 3. mechanical criterion, in isolation
# ---------------------------------------------------------------------------

def test_l2_criterion_is_the_falsification_record(tmp_path, monkeypatch):
    """The predicate reads the machine record, and the id is stable: two
    different eliminations never collapse onto one id (a collision would look
    like a spent budget), and the same record always yields the same id."""
    ws = tmp_path / "l2-criterion"
    k = _start(ws)
    from sciforge.pipeline import Verdict
    k.rs.update(phase="2.5")
    k.rs.write()
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        _falsified_record("idea_001")))
    d = k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))
    assert d["action"] == "continue" and d["id"] == "L2"

    # no record at all -> the predicate does not hold; the phase's legacy
    # WEAKENED loop-back (L1) keeps owning the failure
    (rl / "FALSIFICATION_RECORD.json").unlink()
    d2 = k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))
    assert d2["action"] == "loopback" and d2["id"] == "L1", d2

    # an unreadable record is not a FALSIFIED verdict either
    (rl / "FALSIFICATION_RECORD.json").write_text("{not json")
    d3 = k.apply_loopbacks("2.5", Verdict("FAIL"))
    assert d3["action"] == "loopback" and d3["id"] == "L1", d3
    assert not _loopbacks(k, "L2")[1:], "an unreadable record must not eliminate an idea"

    # a record with no id yields a content-derived id, stable across reads
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        {"overall_outcome": "FALSIFIED", "assumption_health": 1.0}))
    a = k._l2_idea_id({"overall_outcome": "FALSIFIED", "assumption_health": 1.0})
    b = k._l2_idea_id({"overall_outcome": "FALSIFIED", "assumption_health": 1.0})
    c = k._l2_idea_id({"overall_outcome": "FALSIFIED", "assumption_health": 2.0})
    assert a == b and a != c and a.startswith("idea_")


def test_l2_idea_candidates_md_is_the_pool_fallback(tmp_path, monkeypatch):
    """IDEA_CANDIDATES.md (the human-readable pool) is read when no DAG exists,
    so "all candidates eliminated" is still a count."""
    ws = tmp_path / "l2-cands"
    k = _start(ws)
    k.rs.update(phase="2.5")
    k.rs.write()
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "IDEA_CANDIDATES.md").write_text(
        "# Candidates\n\n- IDEA-001 low-rank attention\n- IDEA-002 sparse prior\n")
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        _falsified_record("IDEA-001")))
    pool = k._idea_pool()
    assert pool == {"readable": True, "total": 2, "eliminated": 0, "remaining": 2}
    d = k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))
    assert d["action"] == "continue"
    assert k._idea_pool()["remaining"] == 1


def test_l2_unreadable_pool_is_disclosed_not_guessed(tmp_path, monkeypatch):
    """No IDEA_DAG.json and no IDEA_CANDIDATES.md: the kernel cannot count the
    pool, so it records the elimination, says so in the event log, and does not
    invent an exhaustion it cannot prove."""
    ws = tmp_path / "l2-nopool"
    k = _start(ws)
    k.rs.update(phase="2.5")
    k.rs.write()
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        _falsified_record("idea_001")))
    d = k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))
    assert d["action"] == "continue"
    ev = _loopbacks(k)[-1]
    assert ev["pool"]["readable"] is False
    assert "could not be counted" in ev["note"], ev["note"]


def test_failed_ideas_file_is_deduplicated_by_id(tmp_path, monkeypatch):
    ws = tmp_path / "l2-dedup"
    k = _start(ws)
    first = k._record_failed_idea("idea_001", "reason a")
    second = k._record_failed_idea("idea_001", "reason b")
    assert first == {"recorded": True, "duplicate": False, "n": 1,
                     "preserved_corrupt": False}
    assert second["recorded"] is False and second["duplicate"] is True
    ideas = _failed_ideas(ws)
    assert len(ideas) == 1 and ideas[0]["reason"] == "reason a"
    # the on-disk shape is the idea-discovery contract's {id, description, reason}
    assert set(ideas[0]) >= {"id", "description", "reason"}


def test_a_corrupt_failed_ideas_corpus_is_preserved_not_dropped(tmp_path, monkeypatch):
    """The corpus is the anti-repetition memory (idea-discovery SKILL.md v3.1):
    an unreadable file must be kept beside the new one, never silently
    replaced — losing it would let a killed idea be regenerated."""
    ws = tmp_path / "l2-corrupt"
    k = _start(ws)
    p = ws / ".sciforge" / "refine-logs" / "failed_ideas.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{ torn write")
    res = k._record_failed_idea("idea_009", "reason")
    assert res["recorded"] is True and res["preserved_corrupt"] is True
    kept = sorted(q.name for q in p.parent.glob("failed_ideas.json.corrupt-*"))
    assert kept and "{ torn write" in (p.parent / kept[0]).read_text()
    assert [i["id"] for i in _failed_ideas(ws)] == ["idea_009"]


def test_apply_loopback_wrapper_returns_the_continue_sentinel(tmp_path, monkeypatch):
    """The legacy 3-valued entry point must keep working for L1-style callers
    and report L2's 'recorded, advance' decision distinctly."""
    ws = tmp_path / "l2-wrapper"
    k = _start(ws)
    from sciforge.pipeline import Verdict
    k.rs.update(phase="2.5")
    k.rs.write()
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        _falsified_record("idea_001")))
    assert k.apply_loopback("2.5", Verdict("FAIL")) == LB_CONTINUE
