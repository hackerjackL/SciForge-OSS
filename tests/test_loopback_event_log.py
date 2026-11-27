"""Loop-back events in the event log + budget ownership (L2 / L4 / L6 / L13).

The closed-loop measure this work exists for is: **how many times did each
loop-back actually fire?** That question is only answerable if every loop-back
writes a countable event to `.sciforge/events.ndjson` — the same durable,
hash-chained log the 3-round cap and the crash recovery already count from.

Two things are pinned here:

  1. `kind == "loopback"` with `payload.id` for L2/L4/L6/L13, plus the
     exhaustion marker `loopback_exhausted` — so `propose.audit_run`'s RSI
     signal extraction and `ledger.py`'s accounting see the new loop-backs
     with no change on their side, and `Kernel._round_count` /
     `_loopback_rounds` reconstruct every budget from the log alone.
  2. Budget ownership: firing these four leaves `RUN_BUDGET.pivot_count`
     (owned by L5 PIVOT/KILL) and `RUN_BUDGET.ba_rounds_used` (shared by
     L7/L9/L11) untouched, and none of them can be spent by another
     loop-back. A failure must not be able to buy two caps with one retry.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_loopback_event_log.py -q``
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10 (X | Y syntax)", allow_module_level=True)
sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge.pipeline import Kernel, Verdict  # noqa: E402

RUN_ID = "LBLOG-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")

GAP_MD = """# Gap report — LBLOG-Q001

## GAP-1
Smith 2023 reports that the small-sample variance ordering remains untested at
n = 21; no study measured the ratio at this sample size. [@smith2023]
"""

METHOD_MD = """# Method registry — LBLOG-Q001

## Section 3 — Method Selection (locked)

Estimator X is the sample mean and estimator Y is the sample median.

## Section 4 — Outcomes

Variance ratio below 1.0 on every seed.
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


def _events(k: Kernel) -> list[dict]:
    return k.log.replay()


def _loopback_events(k: Kernel) -> list[dict]:
    return [e for e in _events(k) if e["kind"] == "loopback"]


# ---------------------------------------------------------------------------
# every loop-back writes a countable event
# ---------------------------------------------------------------------------

def test_all_four_loopbacks_write_countable_events(tmp_path):
    ws = tmp_path / "log-all"
    k = _start(ws)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()  # phase 1 compiles REP.json (the fallback check needs it)
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)

    # L2 — record the elimination, continue
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        {"idea_id": "idea_001", "overall_outcome": "FALSIFIED"}))
    assert k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))["action"] == "continue"

    # L4 — drifted registry lock
    (ws / "methods").mkdir(parents=True, exist_ok=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    v = ws / ".sciforge" / "verdicts"
    v.mkdir(parents=True, exist_ok=True)
    (v / "REGISTRY_HASH.txt").write_text(hashlib.sha256(b"stale").hexdigest() + "\n")
    assert k.apply_loopbacks("5", Verdict("PASS"))["id"] == "L4"

    # L6 — errored toy
    assert k.apply_loopbacks("6b", Verdict("ERROR", notes="boom"))["id"] == "L6"

    # L13 — three non-substantive review rounds
    for i in range(3):
        (v / "REVIEW_STATE.json").write_text(json.dumps({
            "round": i + 1, "threadId": "t", "status": "completed",
            "difficulty": "medium", "last_score": 7.0, "last_verdict": "not_ready",
            "pending_derivations": [], "timestamp": "2026-11-11T00:00:00Z",
            "response_class": [{"concern": "c", "response_class": "wording",
                                "resolution": "reworded the claim"}],
            "round_invalid": False}))
        assert k.apply_loopbacks("14", Verdict("PASS")) is not None

    ids = [e["payload"]["id"] for e in _loopback_events(k)]
    assert ids == ["L2", "L4", "L6", "L13"], ids
    # every event carries the fields a budget count needs
    for e in _loopback_events(k):
        pl = e["payload"]
        assert set(pl) >= {"id", "target", "round", "rep_fallback", "trigger_verdict"}
        assert e["phase"] and e["seq"] > 0
    # the anti-shrinkage probe is a separate, per-round record
    probes = [e for e in _events(k) if e["kind"] == "anti_shrinkage_probe"]
    assert [p["payload"]["streak"] for p in probes] == [1, 2, 3]

    # a FRESH kernel on the same log reconstructs every budget from the log
    fresh = Kernel(ws)
    assert fresh._round_count("L2") == 1
    assert fresh._loopback_rounds("L4") == 1
    assert fresh._loopback_rounds("L6", "ERROR") == 1
    assert fresh._loopback_rounds("L13") == 1
    assert fresh._l13_streak() == 3


def test_exhaustion_markers_are_in_the_log_too(tmp_path):
    ws = tmp_path / "log-exhaust"
    k = _start(ws)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()
    v = ws / ".sciforge" / "verdicts"
    v.mkdir(parents=True, exist_ok=True)
    (ws / "methods").mkdir(parents=True, exist_ok=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    (v / "REGISTRY_HASH.txt").write_text(hashlib.sha256(b"stale").hexdigest() + "\n")
    for _ in range(3):
        assert k.apply_loopbacks("5", Verdict("PASS"))["action"] == "loopback"
    d = k.apply_loopbacks("5", Verdict("PASS"))
    assert d["action"] == "exhausted" and d["reason_code"] == "l4_exhausted"
    marks = [e for e in _events(k) if e["kind"] == "loopback_exhausted"]
    assert len(marks) == 1
    assert marks[0]["payload"] == {"id": "L4", "used": 3, "budget": 3,
                                   "class": "", "trigger": "hash_lock_mismatch"}


def test_the_log_stays_hash_chained_after_the_new_events(tmp_path):
    """These events go through the same EventLog.emit path as everything else,
    so the v1.7.4 integrity chain must still verify."""
    ws = tmp_path / "log-chain"
    k = _start(ws)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        {"idea_id": "idea_001", "overall_outcome": "FALSIFIED"}))
    k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))
    integrity = k.log.verify_chain()
    assert integrity["ok"] is True, integrity
    assert integrity["legacy"] is False


def test_decision_ledger_records_the_new_loopbacks(tmp_path):
    """results/KILL_DECISIONS.jsonl is the decision-level provenance; the four
    new loop-backs land there with their routing facts."""
    ws = tmp_path / "log-ledger"
    k = _start(ws)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        {"idea_id": "idea_001", "overall_outcome": "FALSIFIED"}))
    k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))
    k.apply_loopbacks("6b", Verdict("ERROR", notes="boom"))
    ledger = ws / "results" / "KILL_DECISIONS.jsonl"
    recs = [json.loads(x) for x in ledger.read_text().splitlines()]
    assert [r["loopback"] for r in recs] == ["L2", "L6"]
    assert recs[0]["to"] is None and recs[0]["idea_id"] == "idea_001"
    assert recs[1]["to"] == "6b" and recs[1]["class"] == "ERROR"
    assert recs[1]["budget_left"] == 0


# ---------------------------------------------------------------------------
# budget ownership — no double counting
# ---------------------------------------------------------------------------

def _budget(ws: Path) -> dict:
    return json.loads((ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json").read_text())


def test_new_loopbacks_do_not_spend_pivot_or_ba_budgets(tmp_path):
    ws = tmp_path / "log-budget"
    k = _start(ws)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()  # 0 -> 1 (RUN_BUDGET.json exists after start())
    before = _budget(ws)

    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps(
        {"idea_id": "idea_001", "overall_outcome": "FALSIFIED"}))
    k.apply_loopbacks("2.5", Verdict("FAIL", notes="x"))

    (ws / "methods").mkdir(parents=True, exist_ok=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    v = ws / ".sciforge" / "verdicts"
    (v / "REGISTRY_HASH.txt").write_text(hashlib.sha256(b"stale").hexdigest() + "\n")
    for _ in range(3):   # L4's whole budget
        assert k.apply_loopbacks("5", Verdict("PASS"))["action"] == "loopback"

    for _ in range(2):   # L6's whole budget: one round per class
        k.apply_loopbacks("6b", Verdict("ERROR", notes="boom"))
        k.apply_loopbacks("6b", Verdict("ERROR", reason_code="host_timeout:6b"))

    for i in range(3):   # L13's whole budget
        (v / "REVIEW_STATE.json").write_text(json.dumps({
            "round": i + 1, "threadId": "t", "status": "completed",
            "difficulty": "medium", "last_score": 7.0, "last_verdict": "not_ready",
            "pending_derivations": [], "timestamp": "2026-11-11T00:00:00Z",
            "response_class": [{"concern": "c", "response_class": "wording",
                                "resolution": "reworded"}],
            "round_invalid": False}))
        k.apply_loopbacks("14", Verdict("PASS"))

    after = _budget(ws)
    # the two shared caps are untouched: they belong to L5 (pivot) and
    # L7/L9/L11 (BA), and none of these four may spend them
    assert after["pivot_count"] == before["pivot_count"] == 0
    assert after["ba_rounds_used"] == before["ba_rounds_used"] == 0
    assert k._loopback_rounds("L5") == 0
    assert k._loopback_rounds("L7") == 0
    assert k._loopback_rounds("L11") == 0
    # and their own counters are exactly the rounds they fired
    assert k._loopback_rounds("L2") == 1
    assert k._loopback_rounds("L4") == 3
    assert k._loopback_rounds("L6", "ERROR") == 1
    assert k._loopback_rounds("L6", "TIMEOUT") == 1
    assert k._loopback_rounds("L13") == 1
    # a budget breach is therefore still only reachable through the caps that
    # own it (L5/L7/L9/L11), never through L2/L4/L6/L13
    assert "budget_exhausted_pivot" not in str(after)
    assert "budget_exhausted_ba_rounds" not in str(after)


def test_phasegraph_declares_the_budget_ownership_invariant(tmp_path):
    """The graph documents the ownership rule, so the next reader does not have
    to reverse-engineer it from the accounting code."""
    graph = json.loads((REPO_ROOT / "kernel" / "config" / "phasegraph.json").read_text())
    inv = graph["invariants"]
    assert "loopback_budget_ownership" in inv
    assert "pivot_count" in inv["loopback_budget_ownership"]
    assert "ba_rounds_used" in inv["loopback_budget_ownership"]
    # the four newly encoded loop-backs are declared on their trigger phases
    declared = {}
    for ph in graph["phases"]:
        for lb in [ph.get("loopback")] + (ph.get("loopback_alt") or []):
            if lb:
                declared[lb["id"]] = (ph["id"], lb.get("condition"), lb.get("target"))
    for lid, phase, cond, target in (("L2", "2.5", "falsified", None),
                                     ("L4", "5", "registry_hash_mismatch", "5"),
                                     ("L6", "6b", "experiment_error", "6b"),
                                     ("L13", "14", "anti_shrinkage", "2")):
        assert declared[lid] == (phase, cond, target), (lid, declared.get(lid))
