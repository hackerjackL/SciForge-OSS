"""`host` must travel in the append-only event, not only the writable snapshot.

A ledger row has to be able to tell a mock-host smoke run from a real research
run — otherwise smoke rows are structurally indistinguishable from production
rows, and the cross-run statistics silently mix the two. The reader
(`ledger._host_facts`) already resolves three states correctly:
`run_started_event` / `runstate_snapshot` / `unrecorded`. What was missing is
the kernel ever *putting* `host` into the event, so every row fell through to
the RUNSTATE snapshot — which is writable, and therefore not a source a row
should have to trust. The same reasoning the v1.7.4 fix applied to run flags.

Run: ``PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest
tests/test_ledger_host_provenance.py -q``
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

from sciforge.ledger import _event_facts, _run_host_facts, _runstate, run_record  # noqa: E402
from sciforge.pipeline import Kernel  # noqa: E402
from sciforge.state import EventLog  # noqa: E402

RUN_ID = "HOSTP-Q001"
PROBLEM = "Does the sample mean have lower sampling variance than the sample median?"
OFFLINE_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_BASE_URL",
               "OPENAI_BASE_URL", "SCIFORGE_MODEL")


class _HostModeProviders:
    host_mode = True


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    for key in OFFLINE_ENV:
        monkeypatch.delenv(key, raising=False)


def _start(ws: Path, host: str = "mock") -> Kernel:
    k = Kernel(ws)
    k.start(RUN_ID, PROBLEM, "lite", host=host, human_skip=True)
    k._providers = _HostModeProviders()
    return k


def _run_started_event(ws: Path) -> dict:
    for e in EventLog(ws).replay():
        if e["kind"] == "run_started":
            return e["payload"]
    raise AssertionError("no run_started event")


# ---------------------------------------------------------------------------
# the event now carries host
# ---------------------------------------------------------------------------

def _facts(ws: Path) -> dict:
    return _run_host_facts(_runstate(ws), _event_facts(ws))


def test_run_started_event_carries_the_host(tmp_path):
    ws = tmp_path / "evt"
    _start(ws, host="mock")
    assert _run_started_event(ws).get("host") == "mock"

    ws2 = tmp_path / "evt-claude"
    _start(ws2, host="claude")
    assert _run_started_event(ws2).get("host") == "claude"

    # an explicit empty host still resolves to the documented default
    ws3 = tmp_path / "evt-empty"
    _start(ws3, host="")
    assert _run_started_event(ws3).get("host") == "manual"


def test_a_real_run_reports_its_host_from_the_event(tmp_path):
    ws = tmp_path / "row"
    _start(ws, host="mock")
    facts = _facts(ws)
    assert facts["host"] == "mock"
    assert facts["host_source"] == "run_started_event"
    # and it is on the ledger row too
    assert run_record(ws)["host"] == "mock"
    assert run_record(ws)["host_source"] == "run_started_event"


# ---------------------------------------------------------------------------
# the three states stay distinguishable — absence is not a value
# ---------------------------------------------------------------------------

def test_a_row_without_the_event_falls_back_and_says_so(tmp_path):
    """A pre-change run has host only in RUNSTATE. The reader must use it AND
    label the source, so nobody mistakes a snapshot for an immutable fact."""
    ws = tmp_path / "legacy"
    _start(ws, host="mock")
    ev = EventLog(ws)
    payload = _run_started_event(ws)
    payload.pop("host", None)
    # rewrite the log without `host` in the payload, keeping the chain intact
    events = [e for e in ev.replay() if e["kind"] != "run_started"]
    head = "0" * 64
    import hashlib
    import time as _t
    for e in events:
        e["prev_hash"] = head
        core = {k: e[k] for k in ("seq", "ts", "phase", "kind", "payload", "prev_hash")}
        head = hashlib.sha256(json.dumps(core, sort_keys=True,
                                         separators=(",", ":"),
                                         ensure_ascii=False).encode()).hexdigest()
        e["hash"] = head
    started = {"seq": 0, "ts": _t.time(), "phase": "0", "kind": "run_started",
               "payload": payload}
    core = {k: started[k] for k in ("seq", "ts", "phase", "kind", "payload")}
    started["prev_hash"] = "0" * 64
    core["prev_hash"] = "0" * 64
    started["hash"] = hashlib.sha256(json.dumps(core, sort_keys=True,
                                                separators=(",", ":"),
                                                ensure_ascii=False).encode()).hexdigest()
    ev.path.write_text(json.dumps(started, ensure_ascii=False) + "\n" +
                       "".join(json.dumps(e, ensure_ascii=False) + "\n"
                               for e in events), encoding="utf-8")

    facts = _facts(ws)
    assert facts["host"] == "mock"                    # still recovered
    assert facts["host_source"] == "runstate_snapshot"  # but labelled as such


def test_a_row_with_host_nowhere_is_unrecorded_not_manual(tmp_path):
    """"Not recorded" and "recorded as manual" are different facts. Defaulting
    the former to the latter is how a missing field becomes a false claim."""
    ws = tmp_path / "bare"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge").mkdir()
    (ws / ".sciforge" / "verdicts").mkdir()
    (ws / ".sciforge" / "verdicts" / "RUNSTATE.json").write_text(json.dumps(
        {"schema_version": "2.0", "run_id": RUN_ID, "status": "running",
         "current_phase": "0"}))
    facts = _facts(ws)
    assert facts["host"] is None
    assert facts["host_source"] == "unrecorded"


def test_flags_still_come_only_from_the_event(tmp_path):
    """The v1.7.4 discipline this change rides along with: flags are NEVER
    recovered from the writable snapshot, even though host now is."""
    ws = tmp_path / "flags"
    _start(ws, host="mock")
    facts = _facts(ws)
    assert facts["run_flags_source"] == "run_started_event"
    assert isinstance(facts["run_flags"], dict)
    # host uses the event too, but its fallback is disclosed rather than forbidden
    assert facts["host_source"] == "run_started_event"
