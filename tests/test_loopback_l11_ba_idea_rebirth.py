"""L11 — Phase 14 kill-argument holds (BA idea rebirth) (contract: Loop-Back Registry).

    | L11 | Phase 14 | kill-argument holds | Phase 2 | BA idea rebirth |
    |     |          |                     |         | BA <=2 rounds | BLOCKED + BA_EXHAUSTED |

L11 was the LAST loop-back with no trigger path. It was defined in the contract
(`skills/orchestrator/auto-pipeline/SKILL.md`'s Loop-Back Integrity Registry)
but existed in `kernel/config/phasegraph.json` only as L10's *nested* `ba`
sub-block, and `Kernel._declared_loopbacks` reads only `loopback_alt` and the
primary `loopback` — never the nested `ba`. So the definition was unreachable:
in Mode B nothing fired, capped or blocked on it. It is now a top-level
`loopback_alt` block on phase 14, and the nested block is kept (and labelled)
purely because `rep.compile_rep` reads it to emit REP.json's
`fallbacks[14].ba`.

These tests drive the REAL Kernel with the scripted mock host and cover:

  1. the mechanical criterion — `holds` / `refuted` / `undecidable`, including
     the internally-inconsistent case (verdict FAIL/WARN but no unresolved
     point anywhere, which is UNDECIDABLE, not a kill);
  2. firing: phase 14 -> phase 2, charged to the SHARED BA pool;
  3. the pool is genuinely shared with L7/L9 — one ledger, not three counters;
  4. exhaustion: BLOCKED + `ba_exhausted`, naming the POOL not the trigger;
  5. the honest non-decision: an absent kill-argument artifact emits an event
     and neither fires nor blocks (an absent artifact is not a spent BA round);
  6. the two L11 definitions (nested `ba` for the REP, top-level `loopback_alt`
     for enforcement) cannot drift apart.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_loopback_l11_ba_idea_rebirth.py -q``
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
from sciforge.rep import compile_rep  # noqa: E402

RUN_ID = "LB11-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")

KILL_REL = Path(".sciforge") / "verdicts" / "KILL_ARGUMENT.json"
BUDGET_REL = Path(".sciforge") / "verdicts" / "RUN_BUDGET.json"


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


def _at_14(k: Kernel) -> None:
    """Phase 14 with a compiled REP (0 -> 1 -> 1a), so the loop-back's fallback
    check has a plan to match against — `rep.fallback_consumed` matches by
    PHASE, and `compile_rep` declares `fallbacks["14"]["ba"]` from L10's nested
    `ba` block, which is exactly why that block has to stay."""
    for _ in range(2):
        r = k.step()
        assert r["status"] == "advanced", r
    k.rs.update(phase="14")
    k.rs.write()


def _install(ws: Path, script: dict) -> None:
    """The mock host needs a script even for a phase whose verdict we do not
    care about: without one it errors out with `mock host script missing` and
    `Kernel.step()` returns `error` before any loop-back is evaluated."""
    hostdir = ws / ".sciforge" / "host"
    hostdir.mkdir(parents=True, exist_ok=True)
    (hostdir / "mock_script.json").write_text(json.dumps(script, indent=1))


def _write_kill(ws: Path, doc: dict) -> None:
    p = ws / KILL_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1))


def _set_ba_pool(ws: Path, used: int, mx: int = 2) -> None:
    """Set the ONE globally shared BA ledger.

    This MERGES into the RUN_BUDGET.json `Kernel.start()` wrote rather than
    replacing it: `approvals.accrue` — the writer `_spend_ba_round` charges
    through — needs `started_at`, `api_cost_usd` and `pivot_count` as well, and
    overwriting the file with a stub makes it raise, which the caller swallows
    into "the round could not be recorded".
    """
    p = ws / BUDGET_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    d = json.loads(p.read_text()) if p.exists() else {}
    d["ba_rounds_used"] = used
    d["ba_rounds_max"] = mx
    p.write_text(json.dumps(d, indent=1))


def _drop_ba_pool(ws: Path) -> None:
    """Remove the BA fields, keeping the rest of the budget intact, to model a
    run whose ledger carries no readable BA accounting at all."""
    p = ws / BUDGET_REL
    d = json.loads(p.read_text()) if p.exists() else {}
    d.pop("ba_rounds_used", None)
    d.pop("ba_rounds_max", None)
    p.write_text(json.dumps(d, indent=1))


def _read_ba_pool(ws: Path) -> dict:
    return json.loads((ws / BUDGET_REL).read_text())


def _loopbacks(k: Kernel, lid: str = "L11") -> list[dict]:
    return [e["payload"] for e in k.log.replay()
            if e["kind"] == "loopback" and e["payload"].get("id") == lid]


def _events(k: Kernel, kind: str) -> list[dict]:
    return [e["payload"] for e in k.log.replay() if e["kind"] == kind]


# a kill argument that HOLDS: verdict FAIL with an evidenced unresolved point
HOLDS = {
    "verdict": "FAIL",
    "reason_code": "still_unresolved_critical",
    "details": {"counts": {"still_unresolved": 2, "partially_answered": 0},
                "decomposed_points": [
                    {"id": "P1", "verdict": "still_unresolved"},
                    {"id": "P2", "verdict": "still_unresolved"}]},
}


# ---------------------------------------------------------------------------
# 1. the mechanical criterion
# ---------------------------------------------------------------------------

def test_criterion_holds_only_with_a_verdict_and_an_unresolved_point(tmp_path):
    ws = tmp_path / "l11-criterion"
    k = _start(ws)
    st = k._kill_argument_state()
    # absent artifact is UNDECIDABLE, not "does not hold" and not "holds"
    assert st["state"] == "undecidable" and "absent" in st["why"]

    _write_kill(ws, HOLDS)
    assert k._kill_argument_state()["state"] == "holds"

    # WARN also holds (the mapping's second "defense did not survive" row)
    _write_kill(ws, {"verdict": "WARN",
                     "details": {"counts": {"still_unresolved": 1}}})
    assert k._kill_argument_state()["state"] == "holds"

    # PASS is refuted: the defense survived
    _write_kill(ws, {"verdict": "PASS",
                     "details": {"counts": {"still_unresolved": 0}}})
    assert k._kill_argument_state()["state"] == "refuted"


def test_internally_inconsistent_artifact_is_undecidable_not_a_kill(tmp_path):
    """verdict FAIL with NO unresolved point anywhere contradicts the verdict
    mapping that produced it. An unprovable kill is not a kill."""
    ws = tmp_path / "l11-inconsistent"
    k = _start(ws)
    _write_kill(ws, {"verdict": "FAIL",
                     "details": {"counts": {"still_unresolved": 0},
                                 "decomposed_points": [
                                     {"id": "P1", "verdict": "answered"}]}})
    st = k._kill_argument_state()
    assert st["state"] == "undecidable"
    assert "contradicts" in st["why"]


def test_unreadable_or_malformed_artifacts_are_undecidable(tmp_path):
    ws = tmp_path / "l11-malformed"
    k = _start(ws)
    p = ws / KILL_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{ not json")
    assert k._kill_argument_state()["state"] == "undecidable"
    p.write_text(json.dumps(["a", "list"]))
    assert k._kill_argument_state()["state"] == "undecidable"
    p.write_text(json.dumps({"details": {"counts": {"still_unresolved": 1}}}))
    assert k._kill_argument_state()["state"] == "undecidable"
    assert "no verdict field" in k._kill_argument_state()["why"]


def test_blocked_and_error_verdicts_are_not_findings_against_the_idea(tmp_path):
    """BLOCKED is "paper did not compile" and ERROR is "the reviewer call
    failed" — neither is a finding against the idea, so neither fires L11."""
    ws = tmp_path / "l11-not-findings"
    k = _start(ws)
    for verdict in ("BLOCKED", "ERROR", "NOT_APPLICABLE"):
        _write_kill(ws, {"verdict": verdict,
                         "details": {"counts": {"still_unresolved": 3}}})
        assert k._kill_argument_state()["state"] == "refuted", verdict
        assert k._l11_decision("14", Verdict("WARN")) is None, verdict


# ---------------------------------------------------------------------------
# 2. firing, and the shared BA pool
# ---------------------------------------------------------------------------

def test_l11_fires_into_phase_2_when_the_kill_argument_holds(tmp_path):
    ws = tmp_path / "l11-fire"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, HOLDS)
    _set_ba_pool(ws, used=0)
    r = k.step()
    assert r["status"] == "loopback", r
    assert r["from"] == "14" and r["to"] == "2" and r["id"] == "L11"
    assert k.rs.data["current_phase"] == "2"
    ev = _loopbacks(k, "L11")[-1]
    assert ev["shared"] == "ba" and ev["trigger"] == "kill_holds"
    assert ev["ba_rounds_used"] == 1 and ev["ba_rounds_max"] == 2


def test_l11_charges_the_shared_pool_through_the_ledgers_own_writer(tmp_path):
    ws = tmp_path / "l11-charge"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, HOLDS)
    _set_ba_pool(ws, used=0)
    k.step()
    pool = _read_ba_pool(ws)
    assert pool["ba_rounds_used"] == 1
    assert pool["ba_rounds_max"] == 2


def test_the_pool_is_shared_with_l7_and_l9_not_a_private_counter(tmp_path):
    """The point of `shared: "ba"`. Firing L11 must move the number L7/L9 read,
    and must NOT create a per-loop-back counter that lets three trigger points
    each have their own two rounds (contract hard rule 4 forbids 2 each)."""
    ws = tmp_path / "l11-shared"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, HOLDS)
    _set_ba_pool(ws, used=0)
    k.step()
    # the ledger is the single source: L7 and L9 read the same field L11 wrote
    assert k._ba_budget()["used"] == 1
    assert k._ba_budget()["max"] == 2
    # and no private L11 counter appeared anywhere in the budget file
    pool = _read_ba_pool(ws)
    assert not any("l11" in key.lower() for key in pool), pool


def test_a_pool_already_spent_by_another_trigger_point_is_seen(tmp_path):
    """L7 burning a round first must leave L11 with only the remainder — this is
    what "globally shared" means, and the failure mode it prevents is three
    trigger points each quietly getting their own two rounds."""
    ws = tmp_path / "l11-remainder"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, HOLDS)
    _set_ba_pool(ws, used=2)          # L7/L9 already spent the pool
    r = k.step()
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "ba_exhausted"


# ---------------------------------------------------------------------------
# 3. exhaustion
# ---------------------------------------------------------------------------

def test_exhaustion_blocks_and_names_the_pool_not_the_trigger(tmp_path):
    ws = tmp_path / "l11-exhausted"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, HOLDS)
    _set_ba_pool(ws, used=2, mx=2)
    r = k.step()
    assert r["status"] == "blocked", r
    assert r["reason_code"] == "ba_exhausted"
    assert r["id"] == "L11"
    assert k.rs.status == "paused_blocked"
    assert k.rs.data.get("reason_code") == "ba_exhausted"
    ex = _events(k, "loopback_exhausted")
    assert ex and ex[-1]["id"] == "L11" and ex[-1]["shared"] == "ba"
    # the reason names the POOL, so a reader cannot mistake it for L11's own cap
    assert "ba_exhausted" in r["reason_code"] and "l11" not in r["reason_code"]


def test_an_unreadable_pool_refuses_to_fire_rather_than_assume_a_free_round(tmp_path):
    ws = tmp_path / "l11-nopool"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, HOLDS)
    _drop_ba_pool(ws)                 # no ba_rounds_* anywhere
    r = k.step()
    assert r["status"] != "loopback", r
    un = _events(k, "loopback_budget_unreadable")
    assert un and un[-1]["id"] == "L11" and un[-1]["shared"] == "ba"


# ---------------------------------------------------------------------------
# 4. the honest non-decision
# ---------------------------------------------------------------------------

def test_undecidable_kill_argument_neither_fires_nor_blocks(tmp_path):
    """An absent artifact is not evidence that the kill argument holds, and it
    is not a spent BA round. Same honesty rule L2 applies to an unreadable
    candidate pool: record it, never guess it."""
    ws = tmp_path / "l11-undecidable"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _set_ba_pool(ws, used=0)
    r = k.step()
    assert r["status"] != "loopback", r
    assert r["status"] != "blocked", r
    un = _events(k, "l11_kill_argument_undecidable")
    assert un and "absent" in un[-1]["why"]
    # the run advanced normally, and the pool was untouched
    assert _read_ba_pool(ws)["ba_rounds_used"] == 0


def test_a_passing_review_does_not_fire_l11(tmp_path):
    ws = tmp_path / "l11-refuted"
    k = _start(ws)
    _at_14(k)
    _install(ws, {"14": {"verdict": "PASS"}})
    _write_kill(ws, {"verdict": "PASS",
                     "details": {"counts": {"still_unresolved": 0}}})
    _set_ba_pool(ws, used=0)
    r = k.step()
    assert r["status"] != "loopback", r
    assert not _loopbacks(k, "L11")


# ---------------------------------------------------------------------------
# 5. the two definitions cannot drift
# ---------------------------------------------------------------------------

def test_nested_ba_and_top_level_l11_stay_equal(tmp_path):
    """L11 now has two homes on purpose and they must not diverge:

      * the top-level `loopback_alt` block — the SINGLE definition the engine
        fires, read by `_declared_loopbacks`;
      * L10's nested `ba` block — kept only because `rep.compile_rep` reads it
        to emit REP.json's `fallbacks[14].ba`, which is what
        `rep.fallback_consumed` matches against by PHASE.

    If someone edits one and not the other, the REP would declare a different
    target or budget than the engine enforces. This test pins them equal.
    """
    graph = json.loads((REPO_ROOT / "kernel" / "config" / "phasegraph.json")
                       .read_text())
    phase14 = [p for p in graph["phases"] if p.get("id") == "14"]
    assert len(phase14) == 1
    top = [lb for lb in (phase14[0].get("loopback_alt") or [])
           if isinstance(lb, dict) and lb.get("id") == "L11"]
    nested = (phase14[0].get("loopback") or {}).get("ba") or {}
    assert len(top) == 1, "L11 must be a top-level loopback_alt block on phase 14"
    assert nested.get("id") == "L11", (
        "L10's nested `ba` block is the REP declaration and must stay")
    top = top[0]
    for field in ("on", "target", "budget", "shared"):
        assert top.get(field) == nested.get(field), (
            f"L11.{field} drifted: engine enforces {top.get(field)!r} but the "
            f"REP declaration says {nested.get(field)!r}")
    # the engine reads the top-level one, never the nested one
    ws = tmp_path / "l11-declared"
    k = _start(ws)
    declared = [lb["id"] for lb in k._declared_loopbacks("14")]
    assert declared.count("L11") == 1, declared


def test_the_rep_declares_the_ba_fallback_the_nested_block_describes(tmp_path):
    """The reason the nested block survives: `compile_rep` turns it into
    REP.json's fallbacks[14].ba, and `fallback_consumed` matches by phase, so a
    top-level L11 firing finds a plan and is not judged OFF-PLAN."""
    ws = tmp_path / "l11-rep"
    k = _start(ws)
    _at_14(k)
    rep = compile_rep(ws)
    fb = (rep.get("fallbacks") or {}).get("14") or {}
    assert "ba" in fb, fb
    assert fb["ba"]["target"] == "2"
    assert fb["ba"]["budget"] == 2
    assert fb["ba"]["shared"] == "ba"
