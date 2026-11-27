"""L4 — Phase 5 method-registry hash lock (contract: Loop-Back Integrity Registry).

    | L4 | Phase 5 | hash lock mismatch | Phase 5 | rebuild registry |
    |    |         |                    |         | 3 rounds | BLOCKED |

The lock itself is not new: method-registry SKILL.md §"Hash Lock Mechanism"
makes REGISTRY_HASH.txt the SHA256 of the locked Section 3 and says any edit
changes it, so downstream must BLOCK until re-approval. What was missing is the
COMPARISON — the phase-5 `hash` gate only checks that the lock FILE is 64 hex
chars, and scripts/gate_all.py's registry_hash gate checks the same shape. A
registry edited after locking therefore looked perfectly healthy.

These tests drive the REAL Kernel with the scripted mock host and cover:
  1. a drifted lock fires L4 and rewinds to phase 5 (budget 3);
  2. both writer conventions count as a match (whole file, Section-3 slice);
  3. a matching lock never fires L4;
  4. a plain phase-5 failure with a healthy lock still blocks the run exactly
     as before (phase 5 had no loop-back, so L4 must not widen its trigger);
  5. exhaustion after 3 rounds is a real BLOCKED with a reason_code.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_loopback_l4_registry_hash.py -q``
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10 (X | Y syntax)", allow_module_level=True)
sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge.pipeline import Kernel, Verdict  # noqa: E402

RUN_ID = "LB4-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")

GAP_MD = """# Gap report — LB4-Q001

## GAP-1
Smith 2023 reports that the small-sample variance ordering remains untested at
n = 21; no study measured the ratio at this sample size. [@smith2023]
"""

METHOD_MD = """# Method registry — LB4-Q001

## Section 1 — Problem

The sampling variance ordering at n = 21.

## Section 3 — Method Selection (locked)

Estimator X is the sample mean and estimator Y is the sample median. The study
uses n = 21, three fixed seeds, and 400 Monte Carlo trials per seed.

LOCKED — post-approval this section is immutable.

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


def _section3(text: str) -> str:
    """Independent re-derivation of the locked-section slice, written from the
    documented rule ("## 3." / "## Section 3" up to the next "## ") instead of
    calling the code under test to define its own expectation."""
    head = re.compile(r"^##\s+(?:3[.\s]|Section\s+3\b)", re.M)
    m = head.search(text)
    rest = text[m.start():]
    after = m.end() - m.start()
    nxt = re.search(r"^##\s+(?!(?:3[.\s]|Section\s+3\b))\S", rest[after:], re.M)
    return rest[:after + nxt.start()] if nxt else rest


def _phase5_files(lock: str) -> dict:
    return {"methods/METHOD_REGISTRY.md": METHOD_MD,
            ".sciforge/verdicts/REGISTRY_HASH.txt": lock + "\n"}


def _drive_to_5(k: Kernel) -> None:
    """Walk the real DAG 0 -> ... -> 5 (REP compiled, idea-pick checkpoint
    auto-satisfied by human_skip)."""
    _install(k.ws, {"*": {"verdict": "PASS"},
                    "1b": {"verdict": "PASS",
                           "files": {"literature/GAP_REPORT.md": GAP_MD}}})
    for _ in range(30):
        if k.rs.data.get("current_phase") == "5":
            return
        r = k.step()
        assert r["status"] == "advanced", r
    raise AssertionError("never reached phase 5")


def _loopbacks(k: Kernel, lid: str = "L4") -> list[dict]:
    return [e["payload"] for e in k.log.replay()
            if e["kind"] == "loopback" and e["payload"].get("id") == lid]


# ---------------------------------------------------------------------------
# the comparison itself
# ---------------------------------------------------------------------------

def test_lock_state_matches_the_whole_registry_file(tmp_path):
    ws = tmp_path / "l4-whole"
    k = _start(ws)
    k.rs.update(phase="5")
    k.rs.write()
    (ws / "methods").mkdir(parents=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    lock = hashlib.sha256(METHOD_MD.encode()).hexdigest()
    (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "verdicts" / "REGISTRY_HASH.txt").write_text(lock + "\n")
    st = k._registry_lock_state()
    assert st["state"] == "match", st


def test_lock_state_matches_the_section3_slice(tmp_path):
    """The skill locks Section 3; a run that hashed only that section must not
    be reported as drift."""
    ws = tmp_path / "l4-s3"
    k = _start(ws)
    k.rs.update(phase="5")
    k.rs.write()
    (ws / "methods").mkdir(parents=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    lock = hashlib.sha256(_section3(METHOD_MD).encode()).hexdigest()
    (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "verdicts" / "REGISTRY_HASH.txt").write_text(lock + "\n")
    assert k._registry_lock_state()["state"] == "match"


def test_lock_state_reports_an_edited_registry_as_mismatch(tmp_path):
    ws = tmp_path / "l4-drift"
    k = _start(ws)
    k.rs.update(phase="5")
    k.rs.write()
    (ws / "methods").mkdir(parents=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    stale = hashlib.sha256((METHOD_MD + "\nold Section 3\n").encode()).hexdigest()
    (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "verdicts" / "REGISTRY_HASH.txt").write_text(stale + "\n")
    st = k._registry_lock_state()
    assert st["state"] == "mismatch"
    assert st["locked"] == stale
    assert st["actual"] == hashlib.sha256(METHOD_MD.encode()).hexdigest()
    assert st["section3_sha"] == hashlib.sha256(_section3(METHOD_MD).encode()).hexdigest()


def test_lock_state_distinguishes_the_non_drift_cases(tmp_path):
    """A missing / malformed / refusing lock is the phase-5 `hash` gate's
    verdict, not L4's trigger: L4 must not fire on it."""
    ws = tmp_path / "l4-shape"
    k = _start(ws)
    k.rs.update(phase="5")
    k.rs.write()
    v = ws / ".sciforge" / "verdicts"
    v.mkdir(parents=True, exist_ok=True)
    assert k._registry_lock_state()["state"] == "no_lock"
    (v / "REGISTRY_HASH.txt").write_text("BLOCKED: experiment_matrix_incomplete\n")
    assert k._registry_lock_state()["state"] == "lock_malformed"
    (v / "REGISTRY_HASH.txt").write_text("not-a-hash\n")
    assert k._registry_lock_state()["state"] == "lock_malformed"
    (v / "REGISTRY_HASH.txt").write_text(hashlib.sha256(b"x").hexdigest() + "\n")
    assert k._registry_lock_state()["state"] == "no_registry"


# ---------------------------------------------------------------------------
# firing, budget, exhaustion
# ---------------------------------------------------------------------------

def test_l4_fires_on_a_drifted_lock_and_rewinds_to_phase_5(tmp_path):
    ws = tmp_path / "l4-fire"
    k = _start(ws)
    _drive_to_5(k)
    _install(ws, {"5": {"verdict": "PASS",
                        "files": _phase5_files(hashlib.sha256(b"stale").hexdigest())}})
    r = k.step()
    assert r["status"] == "loopback", r
    assert r["from"] == "5" and r["to"] == "5" and r["id"] == "L4"
    assert k.rs.data["current_phase"] == "5"
    ev = _loopbacks(k)[-1]
    assert ev["round"] == 1 and ev["budget_left"] == 2
    assert ev["trigger"] == "hash_lock_mismatch"
    assert ev["lock"]["state"] == "mismatch"
    assert ev["rep_fallback"] == "PASS", "L4 fired off-plan (REP fallback missing)"
    # the boundary did NOT commit: the run is still at phase 5
    committed = [e["payload"]["phase"] for e in k.log.replay()
                 if e["kind"] == "boundary_committed"]
    assert committed.count("5") == 0

    # a re-lock on the next visit commits the boundary and the run moves on
    _install(ws, {"5": {"verdict": "PASS",
                        "files": _phase5_files(hashlib.sha256(METHOD_MD.encode()).hexdigest())}})
    r2 = k.step()
    assert r2["status"] == "advanced" and r2["to"] == "6", r2


def test_l4_does_not_fire_when_the_lock_matches(tmp_path):
    ws = tmp_path / "l4-ok"
    k = _start(ws)
    _drive_to_5(k)
    _install(ws, {"5": {"verdict": "PASS",
                        "files": _phase5_files(hashlib.sha256(METHOD_MD.encode()).hexdigest())}})
    r = k.step()
    assert r["status"] == "advanced" and r["to"] == "6"
    assert not _loopbacks(k)
    committed = [e["payload"]["phase"] for e in k.log.replay()
                 if e["kind"] == "boundary_committed"]
    assert committed.count("5") == 1


def test_l4_exhausts_after_three_rounds_then_blocks(tmp_path):
    ws = tmp_path / "l4-cap"
    k = _start(ws)
    _drive_to_5(k)
    stale = hashlib.sha256(b"stale").hexdigest()
    _install(ws, {"5": {"verdict": "PASS", "files": _phase5_files(stale)}})
    rounds = [k.step() for _ in range(4)]
    assert [r["status"] for r in rounds] == ["loopback", "loopback", "loopback", "blocked"]
    assert [e["round"] for e in _loopbacks(k)] == [1, 2, 3]
    assert [e["budget_left"] for e in _loopbacks(k)] == [2, 1, 0]
    assert rounds[-1]["reason_code"] == "l4_exhausted"
    assert rounds[-1]["reason"] == "loopback exhausted"
    assert k.rs.status == "paused_blocked"
    assert k.rs.data["reason_code"] == "l4_exhausted"
    exhausted = [e for e in k.log.replay() if e["kind"] == "loopback_exhausted"]
    assert exhausted[-1]["payload"]["id"] == "L4"
    assert exhausted[-1]["payload"]["budget"] == 3
    # the budget is reconstructed from the log, not from memory
    assert Kernel(ws)._loopback_rounds("L4") == 3
    # decision-level provenance survives the block
    ledger = ws / "results" / "KILL_DECISIONS.jsonl"
    recs = [json.loads(x) for x in ledger.read_text().splitlines()]
    assert [r["loopback"] for r in recs] == ["L4"] * 3
    assert all(r["to"] == "5" for r in recs)


def test_l4_does_not_widen_a_plain_phase5_failure(tmp_path):
    """Phase 5 had no loop-back before L4: a FAIL with a healthy lock must still
    block the run, not silently rewind."""
    ws = tmp_path / "l4-plain"
    k = _start(ws)
    _drive_to_5(k)
    _install(ws, {"5": {"verdict": "FAIL", "notes": "registry has a critical gap",
                        "files": _phase5_files(hashlib.sha256(METHOD_MD.encode()).hexdigest())}})
    r = k.step()
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "unresolved_5_fail"
    assert not _loopbacks(k)


def test_l4_predicate_is_available_without_a_verdict(tmp_path):
    """L4 is structural, so `apply_loopbacks` reports it on a PASS too."""
    ws = tmp_path / "l4-pass"
    k = _start(ws)
    k.rs.update(phase="5")
    k.rs.write()
    (ws / "methods").mkdir(parents=True)
    (ws / "methods" / "METHOD_REGISTRY.md").write_text(METHOD_MD)
    v = ws / ".sciforge" / "verdicts"
    v.mkdir(parents=True, exist_ok=True)
    (v / "REGISTRY_HASH.txt").write_text(hashlib.sha256(b"stale").hexdigest() + "\n")
    d = k.apply_loopbacks("5", Verdict("PASS"))
    assert d["action"] == "loopback" and d["target"] == "5" and d["id"] == "L4"
    # ...and a BLOCKED/ERROR verdict never reaches a loop-back decision
    assert k.apply_loopbacks("5", Verdict("BLOCKED"))["action"] == "none"
    assert k.apply_loopbacks("5", Verdict("ERROR"))["action"] == "none"
