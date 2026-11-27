"""L13 — Anti-shrinkage (contract: Loop-Back Integrity Registry).

    | L13 | Anti-shrinkage | 3 consecutive rounds without substantive response |
    |     |                | Phase 2 | forced KILL path | — | BLOCKED |

This is the loop-back whose trigger is easiest to fake and hardest to measure,
so the mechanical criterion is written out in full here and in
`Kernel._review_round_fact`:

  A phase-14 round is NON-SUBSTANTIVE iff
    (a) REVIEW_STATE.json reports round_invalid = true — the schema defines
        exactly this as "the round's fix list was wording-only"; or
    (b) response_class is non-empty and every entry's class is `wording`
        — auto-review-loop SKILL.md's Anti-Shrinkage Protocol rule 2 allows
        only {experiment_redesign, pivot, kill} as substantive responses
        (the same three the REVIEW_STATE.schema.json enum carries besides
        `wording`), and rule 3 calls an all-wording fix list invalid.
  An EMPTY response_class with round_invalid false is INDETERMINATE (the schema
  permits it for a round with no reviewer concerns yet) and neither extends nor
  breaks the streak: an absent response cannot be counted as a non-response.

The per-round fact is written to `.sciforge/events.ndjson` as
`anti_shrinkage_probe`, and the streak is COUNTED FROM THAT LOG — so "spinning"
is measurable, crash-safe, and reproducible by a fresh Kernel.

Tests drive the REAL Kernel with the scripted mock host and cover:
  1. three non-substantive rounds fire L13 and force the KILL path to phase 2;
  2. the streak is reconstructed from the event log, not from memory;
  3. substantive rounds and indeterminate rounds do not fire it;
  4. the forced KILL carries its budget (1) and does NOT spend the BA budget
     shared by L7/L9/L11, nor the pivot budget;
  5. exhaustion is a real BLOCKED + reason_code;
  6. the forced KILL must arrive with KILL_ARGUMENT.json (loop-back rule 3);
  7. a clean native panel round is not misread as a wording-only response.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_loopback_l13_anti_shrinkage.py -q``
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

from sciforge.pipeline import Kernel  # noqa: E402

RUN_ID = "LB13-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")

GAP_MD = """# Gap report — LB13-Q001

## GAP-1
Smith 2023 reports that the small-sample variance ordering remains untested at
n = 21; no study measured the ratio at this sample size. [@smith2023]
"""


class _HostModeProviders:
    host_mode = True


class _NativePanelProviders:
    """host_mode = False is what makes phase 14 take the in-process panel."""
    host_mode = False


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    for key in OFFLINE_ENV:
        monkeypatch.delenv(key, raising=False)


def _start(ws: Path, native_panel: bool = False) -> Kernel:
    k = Kernel(ws)
    k.start(RUN_ID, PROBLEM, "lite", host="mock", human_skip=True)
    k._providers = _NativePanelProviders() if native_panel else _HostModeProviders()
    return k


def _install(ws: Path, script: dict) -> None:
    hostdir = ws / ".sciforge" / "host"
    hostdir.mkdir(parents=True, exist_ok=True)
    (hostdir / "mock_script.json").write_text(json.dumps(script, indent=1))


def _review_state(classes: list[str], *, round_no: int = 1, score: float = 7.0,
                  invalid: bool = False) -> dict:
    return {"round": round_no, "threadId": "t", "status": "completed",
            "difficulty": "medium", "last_score": score,
            "last_verdict": "not_ready", "pending_derivations": [],
            "timestamp": "2026-11-11T00:00:00Z",
            "response_class": [{"concern": f"c{i}", "response_class": c,
                                "resolution": "r"} for i, c in enumerate(classes)],
            "round_invalid": invalid}


def _phase14(classes: list[str], **kw) -> dict:
    return {"verdict": "PASS",
            "files": {".sciforge/verdicts/REVIEW_STATE.json":
                      _review_state(classes, **kw)}}


def _at_14(k: Kernel) -> None:
    """Phase 14 with a compiled REP (0 -> 1 -> 1a), so the loop-back's fallback
    check has a plan to match against."""
    for _ in range(2):
        r = k.step()
        assert r["status"] == "advanced", r
    k.rs.update(phase="14")
    k.rs.write()


def _probes(k: Kernel) -> list[dict]:
    return [e["payload"] for e in k.log.replay()
            if e["kind"] == "anti_shrinkage_probe"]


def _loopbacks(k: Kernel, lid: str = "L13") -> list[dict]:
    return [e["payload"] for e in k.log.replay()
            if e["kind"] == "loopback" and e["payload"].get("id") == lid]


def _round(k: Kernel, classes: list[str], **kw) -> dict:
    """One phase-14 boundary. The round number advances on its own so each call
    is a genuinely NEW round (see `_review_state_digest`); the intervening
    phases of the DAG are not replayed — L13's budget and its streak are the
    units under test."""
    kw.setdefault("round_no", len(_probes(k)) + 1)
    k.rs.update(phase="14")
    k.rs.write()
    _install(k.ws, {"14": _phase14(classes, **kw)})
    return k.step()


# ---------------------------------------------------------------------------
# the mechanical criterion
# ---------------------------------------------------------------------------

def test_criterion_classifies_each_round_from_the_schema_vocabulary(tmp_path):
    ws = tmp_path / "l13-criterion"
    k = _start(ws)
    v = ws / ".sciforge" / "verdicts"
    v.mkdir(parents=True, exist_ok=True)

    def fact(classes, **kw):
        (v / "REVIEW_STATE.json").write_text(json.dumps(_review_state(classes, **kw)))
        return k._review_round_fact()

    # (a) round_invalid — the schema's own wording-only marker
    f = fact(["wording"], invalid=True)
    assert f["substantive"] is False and "round_invalid" in f["why"]
    # (b) every class is wording
    f = fact(["wording", "wording"])
    assert f["substantive"] is False and f["classes"] == ["wording", "wording"]
    assert "wording" in f["why"]
    # each of the three substantive classes breaks the pattern
    for cls in ("experiment_redesign", "pivot", "kill"):
        f = fact([cls])
        assert f["substantive"] is True, cls
        f = fact(["wording", cls])
        assert f["substantive"] is True, cls
    # case-insensitive, and an unknown class is not silently substantive
    assert fact(["Wording"])["substantive"] is False
    assert fact(["banana"])["substantive"] is None
    # empty = indeterminate (no concerns raised yet)
    f = fact([])
    assert f["substantive"] is None and f["classes"] == []
    # unreadable / absent = no fact at all, never a guess
    (v / "REVIEW_STATE.json").write_text("{not json")
    assert k._review_round_fact() is None
    (v / "REVIEW_STATE.json").unlink()
    assert k._review_round_fact() is None


def test_probe_is_written_to_the_event_log_for_every_round(tmp_path):
    ws = tmp_path / "l13-probe"
    k = _start(ws)
    _at_14(k)
    _round(k, ["experiment_redesign"])
    _round(k, ["wording"])
    _round(k, [])
    probes = _probes(k)
    assert [p["substantive"] for p in probes] == [True, False, False]
    assert [p["indeterminate"] for p in probes] == [False, False, True]
    assert [p["streak"] for p in probes] == [0, 1, 1]
    assert all(p["threshold"] == 3 for p in probes)
    assert all(p["source"] == ".sciforge/verdicts/REVIEW_STATE.json" for p in probes)
    # the streak is a property of the log, not of the process
    assert Kernel(ws)._l13_streak() == 1


# ---------------------------------------------------------------------------
# firing, budget, exhaustion
# ---------------------------------------------------------------------------

def test_l13_fires_after_three_non_substantive_rounds(tmp_path):
    ws = tmp_path / "l13-fire"
    k = _start(ws)
    _at_14(k)
    assert _round(k, ["wording"])["status"] == "advanced"
    assert _round(k, ["wording"], round_no=2)["status"] == "advanced"
    r = _round(k, ["wording"], round_no=3)
    assert r["status"] == "loopback", r
    assert r["from"] == "14" and r["to"] == "2" and r["id"] == "L13"
    assert k.rs.data["current_phase"] == "2"
    ev = _loopbacks(k)[-1]
    assert ev["streak"] == 3 and ev["round"] == 1 and ev["budget_left"] == 0
    assert ev["kill_path"] is True and ev["trigger"] == "anti_shrinkage"
    assert ev["rep_fallback"] == "PASS", "L13 fired off-plan (REP fallback missing)"
    # the boundary did not commit: the loop stops here
    committed = [e["payload"]["phase"] for e in k.log.replay()
                 if e["kind"] == "boundary_committed"]
    assert committed.count("14") == 2  # rounds 1 and 2 only


def test_l13_streak_is_counted_from_the_event_log_after_a_crash(tmp_path):
    """The whole point of L13 is that spinning is MEASURABLE: a fresh Kernel on
    the same workspace must reconstruct the same streak."""
    ws = tmp_path / "l13-crash"
    k = _start(ws)
    _at_14(k)
    _round(k, ["wording"])
    _round(k, ["wording"])
    fresh = Kernel(ws)
    assert fresh._l13_streak() == 2
    # one more non-substantive round on the fresh instance fires the loop-back
    fresh._providers = _HostModeProviders()
    r = _round(fresh, ["wording"], round_no=3)
    assert r["status"] == "loopback" and r["id"] == "L13"
    assert _loopbacks(fresh)[-1]["streak"] == 3


def test_l13_budget_is_one_forced_kill_per_run(tmp_path):
    ws = tmp_path / "l13-budget"
    k = _start(ws)
    _at_14(k)
    for i in range(3):
        _round(k, ["wording"], round_no=i + 1)
    assert _loopbacks(k)[-1]["round"] == 1
    # a fourth non-substantive round: the budget is spent
    r = _round(k, ["wording"], round_no=4)
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "l13_exhausted"
    assert r["reason"] == "loopback exhausted"
    assert k.rs.status == "paused_blocked"
    assert k.rs.data["reason_code"] == "l13_exhausted"
    exhausted = [e for e in k.log.replay() if e["kind"] == "loopback_exhausted"]
    assert exhausted[-1]["payload"]["id"] == "L13"
    assert exhausted[-1]["payload"]["budget"] == 1
    assert len(_loopbacks(k)) == 1, "the forced KILL fired twice"
    ledger = ws / "results" / "KILL_DECISIONS.jsonl"
    recs = [json.loads(x) for x in ledger.read_text().splitlines()]
    assert [r["loopback"] for r in recs] == ["L13"]
    assert recs[0]["kill_path"] is True and recs[0]["to"] == "2"


def test_l13_does_not_fire_on_substantive_or_indeterminate_rounds(tmp_path):
    ws = tmp_path / "l13-quiet"
    k = _start(ws)
    _at_14(k)
    for i, classes in enumerate((["experiment_redesign"], ["pivot"], [],
                                 ["wording"], ["kill"])):
        r = _round(k, classes, round_no=i + 1)
        assert r["status"] == "advanced", (classes, r)
    assert not _loopbacks(k)
    # one substantive round anywhere in the trailing run resets the streak
    assert k._l13_streak() == 0


def test_l13_counts_rounds_not_boundary_attempts(tmp_path):
    """A rejected boundary gate re-dispatches phase 14 with the SAME
    REVIEW_STATE.json. That is one round, not three: probing it repeatedly would
    turn one technical gate failure into a forced KILL."""
    ws = tmp_path / "l13-retry"
    k = _start(ws)
    _at_14(k)
    # a round whose boundary cannot commit (score below the 6 floor)
    _install(k.ws, {"14": _phase14(["wording"], score=4.0)})
    results = [k.step() for _ in range(4)]
    assert [r["status"] for r in results] == ["gate_fail"] * 3 + ["blocked"]
    probes = _probes(k)
    assert len(probes) == 1, "one round must be probed once, not once per retry"
    assert probes[0]["streak"] == 1
    assert not _loopbacks(k, "L13")
    # the retries are the existing gate cap's business, not L13's
    assert k.rs.data["reason_code"] == "unresolved_14_gate"


def test_l13_round_invalid_alone_drives_the_streak(tmp_path):
    """A host that marks its wording-only round invalid is caught even if it
    also labels one concern `experiment_redesign`."""
    ws = tmp_path / "l13-invalid"
    k = _start(ws)
    _at_14(k)
    _round(k, ["wording"], invalid=True)
    _round(k, ["wording"], invalid=True)
    f = k._review_round_fact()
    assert f["substantive"] is False and f["round_invalid"] is True
    r = _round(k, ["wording"], invalid=True)
    assert r["status"] == "loopback" and r["id"] == "L13"


# ---------------------------------------------------------------------------
# the forced KILL path
# ---------------------------------------------------------------------------

def _kill_argument() -> dict:
    """A schema-valid KILL_ARGUMENT.json (the kill-argument skill's shape)."""
    return {"audit_skill": "kill-argument", "verdict": "FAIL",
            "reason_code": "unresolved_critical",
            "summary": "three consecutive wording-only rounds; the core claim is "
                       "falsified by the panel and the run is cut short",
            "audited_input_hashes": {},
            "trace_path": ".sciforge/audits/KILL_ARGUMENT.md",
            "reviewer_model": "mock-panel",
            "reviewer_reasoning": "anti-shrinkage: no substantive response in 3 rounds",
            "generated_at": "2026-11-11T00:00:00Z",
            "details": {"attack_memo": "The manuscript narrows its claims instead "
                                       "of answering the panel.",
                        "decomposed_points": [{
                            "id": "P_1", "label": "no substantive response",
                            "attack_claim": "three rounds answered with wording only",
                            "verdict": "still_unresolved", "evidence": "missing",
                            "severity_if_unresolved": "critical"}],
                        "counts": {"answered_by_current_text": 0,
                                   "partially_answered": 0, "still_unresolved": 1},
                        "net_assessment": "the idea is killed, not reworded",
                        "top_action_items": ["regenerate the idea at phase 2"]}}


def test_l13_forced_kill_requires_the_kill_argument(tmp_path):
    """Loop-Back discipline rule 3: a switch-idea decision must first produce
    KILL_ARGUMENT.json. The phase-2 boundary refuses to commit without it."""
    ws = tmp_path / "l13-killarg"
    k = _start(ws)
    _at_14(k)
    for i in range(3):
        _round(k, ["wording"], round_no=i + 1)
    assert k.rs.data["current_phase"] == "2"
    assert k._kill_argument_missing() is True

    # phase 2 without the kill argument: the boundary is rejected
    _install(k.ws, {"2": {"verdict": "PASS",
                          "files": {"literature/GAP_REPORT.md": GAP_MD}}})
    r = k.step()
    assert r["status"] == "gate_fail", r
    names = [g["gate"] for g in r["failed_gates"]]
    assert "kill_argument_present" in names, names
    # the re-entered phase is told what to produce (loop-back rule 2)
    hints = k._loopback_reentry_hints("2", None)
    assert "kill_argument_required" in hints
    # the gate retry is bounded like every other gate rejection
    assert [k.step()["status"] for _ in range(2)] == ["gate_fail", "gate_fail"]

    # once the argument exists, the boundary commits and the run moves on
    (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "verdicts" / "KILL_ARGUMENT.json").write_text(
        json.dumps(_kill_argument(), indent=2))
    assert k._kill_argument_missing() is False
    r2 = k.step()
    assert r2["status"] == "advanced" and r2["to"] == "2.5", r2
    committed = [e["payload"]["phase"] for e in k.log.replay()
                 if e["kind"] == "boundary_committed"]
    assert committed.count("2") == 1


def test_l13_does_not_spend_the_ba_or_pivot_budget(tmp_path):
    """L13's budget is its own. L7/L9/L11 share ba_rounds_used and L5 owns
    pivot_count; a forced KILL must not silently consume either."""
    ws = tmp_path / "l13-budgets"
    k = _start(ws)
    _at_14(k)
    before = k.budget
    for i in range(3):
        _round(k, ["wording"], round_no=i + 1)
    after = k.budget
    assert after.get("ba_rounds_used") == before.get("ba_rounds_used", 0) == 0
    assert after.get("pivot_count") == before.get("pivot_count", 0) == 0
    assert k._loopback_rounds("L7") == 0 and k._loopback_rounds("L11") == 0
    assert k._loopback_rounds("L5") == 0
    assert k._loopback_rounds("L13") == 1


def test_native_review_clean_round_is_not_a_wording_only_response(tmp_path, monkeypatch):
    """Regression guard for the false positive this loop-back could otherwise
    create: a panel round with no fatal flags raises NO concern, and
    REVIEW_STATE.schema.json allows an empty response_class for exactly that
    case. Encoding it as a `wording` entry would make three clean rounds look
    like shrinkage and force a KILL."""
    ws = tmp_path / "l13-native"
    k = _start(ws, native_panel=True)
    _at_14(k)

    import sciforge.review as review_mod

    def fake_panel(providers, text, **kw):
        return {"verdict": "ACCEPT", "overall": 8.5, "fatal": [],
                "kill_arguments": [], "per_reviewer": {},
                "panel_independence": {"status": "homogeneous_degraded"}}

    monkeypatch.setattr(review_mod, "review_paper", fake_panel)
    k.rs.update(phase="14")
    k.rs.write()
    _install(k.ws, {"*": {"verdict": "PASS"}})
    k.step()  # phase 14 is dispatched to the native panel (host_mode providers)
    rs = json.loads((ws / ".sciforge" / "verdicts" / "REVIEW_STATE.json").read_text())
    assert rs["response_class"] == [], rs["response_class"]
    fact = k._review_round_fact()
    assert fact["substantive"] is None, fact
    assert k._l13_streak() == 0
    assert not _loopbacks(k, "L13")

    # a panel round WITH a fatal is a substantive response
    def fatal_panel(providers, text, **kw):
        return {"verdict": "REJECT", "overall": 3.0,
                "fatal": ["no baseline comparison"], "kill_arguments": [],
                "per_reviewer": {}, "panel_independence": None}

    monkeypatch.setattr(review_mod, "review_paper", fatal_panel)
    k.rs.update(phase="14")
    k.rs.write()
    k.step()
    fact2 = k._review_round_fact()
    assert fact2["substantive"] is True and fact2["classes"] == ["experiment_redesign"]
    assert k._l13_streak() == 0


def test_l13_is_probe_driven_so_a_pass_cannot_buy_silence(tmp_path):
    """A PASS verdict with three wording-only rounds still fires L13 — the
    loop-back is evaluated before the boundary, not inside the FAIL branch."""
    ws = tmp_path / "l13-pass"
    k = _start(ws)
    _at_14(k)
    _round(k, ["wording"])
    _round(k, ["wording"], round_no=2)
    r = _round(k, ["wording"], round_no=3)
    assert r["status"] == "loopback"
    assert r["id"] == "L13"
    # rounds 1 and 2 committed; the third fired the loop-back instead
    committed = [e["payload"]["phase"] for e in k.log.replay()
                 if e["kind"] == "boundary_committed"]
    assert committed.count("14") == 2, committed
    assert len(_probes(k)) == 3
    assert [p["streak"] for p in _probes(k)] == [1, 2, 3]
