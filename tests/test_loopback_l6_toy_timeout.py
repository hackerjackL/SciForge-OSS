"""L6 — Phase 6b toy experiment TIMEOUT/ERROR (contract: Loop-Back Registry).

    | L6 | Phase 6b toy | TIMEOUT/ERROR | Phase 6b | rescale/fix and re-run |
    |    |              |               |          | 1 each | BLOCKED |

Before this loop-back was encoded, a toy run that timed out or errored hit the
generic ERROR halt in `Kernel.step()` and the whole run died with
`phase_6b_error` — no retry, no rescale, no budget. These tests drive the REAL
Kernel with the scripted mock host and cover:

  1. an ERROR verdict at 6b gets exactly one retry (re-enter 6b) instead of
     killing the run;
  2. TIMEOUT and ERROR have SEPARATE budgets ("1 each"), so a timeout retry does
     not consume the error retry;
  3. the second failure of the same class blocks the run with l6_exhausted;
  4. L6 does not steal L5's trigger: a reproducible negative result is still
     L5 (PIVOT/KILL), while a crashed run that the host reported as FAIL is L6;
  5. the re-entry changes state — the re-entered phase is told, in its bundle,
     which classes it already burned.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_loopback_l6_toy_timeout.py -q``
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

from sciforge.pipeline import Kernel, Verdict  # noqa: E402

RUN_ID = "LB6-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")

RESULT_PASS = {"experiment_id": "mock_toy", "stage": "toy", "status": "PASS",
               "core_claim_tested": "variance ordering", "core_claim_validated": True,
               "metrics": {"variance_ratio": 0.637}, "seeds": [42, 43, 44],
               "data_split_hash": "0" * 64}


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


def _at_6b(k: Kernel) -> None:
    """Put the run at the 6b boundary. Phases 0 and 1 are kernel-native, so
    walking them compiles REP.json (the loop-back's fallback check needs it);
    VERIFICATION_ROUTING.json is absent, so the route is unknown and 6b is not
    routing-skipped — the phase is dispatched exactly as an experiment-first or
    hybrid run would dispatch it."""
    for _ in range(2):
        r = k.step()
        assert r["status"] == "advanced", r
    assert k.rs.data.get("current_phase") == "1a"
    k.rs.update(phase="6b")
    k.rs.write()


def _loopbacks(k: Kernel, lid: str) -> list[dict]:
    return [e["payload"] for e in k.log.replay()
            if e["kind"] == "loopback" and e["payload"].get("id") == lid]


def _error_entry(cls: str, note: str = "boom") -> dict:
    entry = {"verdict": "ERROR", "notes": note}
    if cls == "TIMEOUT":
        entry["reason_code"] = "host_timeout:6b"
        entry["notes"] = "claude exceeded 7200s on phase 6b; killed"
    else:
        entry["reason_code"] = f"experiment_{cls.lower()}"
    return entry


# ---------------------------------------------------------------------------
# the failure class
# ---------------------------------------------------------------------------

def test_failure_class_comes_from_the_reason_code_or_the_record(tmp_path):
    ws = tmp_path / "l6-class"
    k = _start(ws)
    _at_6b(k)
    # the host adapter's own timeout marker
    assert k._l6_decision("6b", Verdict("ERROR", reason_code="host_timeout:6b"))["class"] == "TIMEOUT"
    # a plain ERROR with neither marker
    d = k._l6_decision("6b", Verdict("ERROR", notes="no verdict JSON in host output"))
    assert d["class"] == "ERROR"
    # ...and a PASS is not a failure at all
    assert k._l6_decision("6b", Verdict("PASS")) is None
    assert k._l6_decision("6b", Verdict("FAIL")) is None

    # the experiment record can name the class when the host cannot
    exp = ws / "experiments" / "toy" / "main"
    exp.mkdir(parents=True)
    (exp / "RESULT.json").write_text(json.dumps({"status": "TIMEOUT"}))
    d2 = k._l6_decision("6b", Verdict("FAIL", notes="toy run timed out"))
    assert d2 is not None and d2["class"] == "TIMEOUT"
    (exp / "RESULT.json").write_text(json.dumps({"status": "ERROR"}))
    assert k._l6_decision("6b", Verdict("FAIL"))["class"] == "ERROR"
    # a genuinely negative result stays L5's
    (exp / "RESULT.json").write_text(json.dumps({"status": "FAIL"}))
    assert k._l6_decision("6b", Verdict("FAIL")) is None
    # ...and a PASS outranks whatever stale record an earlier attempt left
    (exp / "RESULT.json").write_text(json.dumps({"status": "TIMEOUT"}))
    assert k._l6_decision("6b", Verdict("PASS")) is None


# ---------------------------------------------------------------------------
# firing and budget
# ---------------------------------------------------------------------------

def test_l6_retries_an_errored_toy_instead_of_killing_the_run(tmp_path):
    ws = tmp_path / "l6-error"
    k = _start(ws)
    _at_6b(k)
    _install(ws, {"6b": _error_entry("ERROR")})
    r = k.step()
    assert r["status"] == "loopback", r
    assert r["from"] == "6b" and r["to"] == "6b" and r["id"] == "L6"
    assert k.rs.data["current_phase"] == "6b"
    ev = _loopbacks(k, "L6")[-1]
    assert ev["class"] == "ERROR" and ev["round"] == 1 and ev["budget_left"] == 0
    assert ev["trigger_verdict"] == "ERROR"
    assert ev["rep_fallback"] == "PASS", "L6 fired off-plan (REP fallback missing)"
    # the run is NOT paused_blocked: one retry remains in the budget
    assert k.rs.status != "paused_blocked"
    # and the re-entered phase is told what it burned (loop-back rule 2)
    hints = k._loopback_reentry_hints("6b", None)
    assert "prior_toy_failures" in hints and "ERROR x1" in hints["prior_toy_failures"]


def test_l6_timeout_and_error_have_separate_budgets(tmp_path):
    """"1 each": a burned timeout retry must not consume the error retry."""
    ws = tmp_path / "l6-split"
    k = _start(ws)
    _at_6b(k)
    _install(ws, {"6b": _error_entry("TIMEOUT")})
    assert k.step()["status"] == "loopback"
    assert _loopbacks(k, "L6")[-1]["class"] == "TIMEOUT"
    assert k._loopback_rounds("L6", "TIMEOUT") == 1
    assert k._loopback_rounds("L6", "ERROR") == 0

    # an ERROR now still has its own single round
    _install(ws, {"6b": _error_entry("ERROR")})
    r = k.step()
    assert r["status"] == "loopback" and r["id"] == "L6"
    assert _loopbacks(k, "L6")[-1]["class"] == "ERROR"
    assert _loopbacks(k, "L6")[-1]["budget_left"] == 0
    assert k._loopback_rounds("L6", "ERROR") == 1

    # a second ERROR has nothing left -> real exit
    _install(ws, {"6b": _error_entry("ERROR")})
    r2 = k.step()
    assert r2["status"] == "blocked", r2
    assert r2["reason_code"] == "l6_exhausted"
    assert k.rs.status == "paused_blocked"
    assert k.rs.data["reason_code"] == "l6_exhausted"


def test_l6_exhausts_after_one_round_per_class(tmp_path):
    ws = tmp_path / "l6-cap"
    k = _start(ws)
    _at_6b(k)
    _install(ws, {"6b": _error_entry("TIMEOUT")})
    assert k.step()["status"] == "loopback"
    r = k.step()
    assert r["status"] == "blocked" and r["reason_code"] == "l6_exhausted"
    assert r["reason"] == "loopback exhausted"
    exhausted = [e for e in k.log.replay() if e["kind"] == "loopback_exhausted"]
    assert exhausted[-1]["payload"]["id"] == "L6"
    assert exhausted[-1]["payload"]["class"] == "TIMEOUT"
    assert exhausted[-1]["payload"]["budget"] == 1
    ledger = ws / "results" / "KILL_DECISIONS.jsonl"
    recs = [json.loads(x) for x in ledger.read_text().splitlines()]
    assert [r["class"] for r in recs] == ["TIMEOUT"]
    assert all(r["loopback"] == "L6" for r in recs)


def test_l6_does_not_steal_l5s_reproducible_negative_result(tmp_path):
    """L5 owns "significantly negative and reproducible on >= 2 seeds". A toy
    FAIL whose record says FAIL is still L5, not L6."""
    ws = tmp_path / "l6-l5"
    k = _start(ws)
    _at_6b(k)
    exp = ws / "experiments" / "toy" / "main"
    exp.mkdir(parents=True)
    (exp / "RESULT.json").write_text(json.dumps({"status": "FAIL"}))
    _install(ws, {"6b": {"verdict": "FAIL", "notes": "ratio 1.31 on 3/3 seeds"}})
    r = k.step()
    assert r["status"] == "loopback", r
    assert r["id"] == "L5" and r["to"] == "5-or-2"
    assert not _loopbacks(k, "L6")


def test_l6_error_verdict_at_another_phase_is_not_a_loopback(tmp_path):
    """L6 is scoped to 6b: an ERROR elsewhere keeps halting the run."""
    ws = tmp_path / "l6-scope"
    k = _start(ws)
    for _ in range(2):
        assert k.step()["status"] == "advanced"   # 0 -> 1 -> 1a (REP compiled)
    k.rs.update(phase="6c")
    k.rs.write()
    _install(ws, {"6c": _error_entry("ERROR")})
    r = k.step()
    assert r["status"] == "error", r
    assert k.rs.data["reason_code"] == "phase_6c_error"
    assert not _loopbacks(k, "L6")


def test_l6_reentry_hint_names_every_burned_class(tmp_path):
    ws = tmp_path / "l6-hint"
    k = _start(ws)
    _at_6b(k)
    assert k._loopback_reentry_hints("6b", None) is None
    for cls in ("TIMEOUT", "ERROR"):
        _install(ws, {"6b": _error_entry(cls)})
        assert k.step()["status"] == "loopback"
    hint = k._loopback_reentry_hints("6b", {"cross_run_priors": "prior"})
    assert hint["cross_run_priors"] == "prior"
    assert "ERROR x1" in hint["prior_toy_failures"]
    assert "TIMEOUT x1" in hint["prior_toy_failures"]
    # a phase that is not 6b gets no toy-failure hint
    assert "prior_toy_failures" not in (k._loopback_reentry_hints("7", {}) or {})
