"""Anti-Goodhart metrics (task #10): the machinery blocks, now it also counts.

Three "mechanism exists, metric missing" gaps, all closed here:

1. blocked self-approval attempts — approvals.py detects and refuses forged
   approvals (unbacked log lines, epoch mismatch, broken hash chain) but
   never counted them, so "N attempts stopped across M runs" was
   unanswerable;
2. per-gate cross-run ledger — `gate_interception_rate` is one aggregate
   number; without a by-name tally, "which gate is stopping what" is
   invisible;
3. human-checkpoint turnaround — `external_wait_seconds` rebuilds the wait
   spans but never reports the HUMAN share (the autonomy-boundary input).

The load-bearing discipline, pinned by every test below: NOT MEASURED is
never reported as a measured zero (the usage_log lesson — an in-memory-only
metric is a metric that lies after the process exits).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "kernel"))

from sciforge import approvals, ledger, state  # noqa: E402


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _events_path(ws: Path) -> Path:
    return ws / ".sciforge" / "events.ndjson"


def _read_events(ws: Path) -> list[dict]:
    p = _events_path(ws)
    if not p.is_file():
        return []
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def _write_events(ws: Path, events: list[dict]) -> None:
    p = _events_path(ws)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")


def _kernel_run(ws: Path, *, human_skip=False):
    """A started kernel run (event log + approvals dir exist)."""
    from sciforge.pipeline import Kernel
    k = Kernel(ws)
    k.start("T", "p", "lite", host="manual", human_skip=human_skip)
    state.release_lock(ws)
    return k


def _forge_log_line(ws: Path, line: str) -> None:
    """The cheapest forgery: hand-append an approval-log line."""
    p = ws / ".sciforge" / "APPROVAL_LOG.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------------------
# metric 1 — blocked self-approval attempts
# ---------------------------------------------------------------------------
def test_clean_run_records_zero_attempts_but_is_measured(tmp_path):
    """A kernel run with no forgery is a MEASURED ZERO, not an absence."""
    _kernel_run(tmp_path)
    d = approvals.blocked_attempts(tmp_path)
    assert d["present"] is True          # approvals dir exists => measured
    assert d["blocked"] == 0 and d["by_kind"] == {}


def test_workspace_without_approvals_dir_is_not_measured(tmp_path):
    """The honest absence: a run the kernel never drove has no approvals
    directory, which is NOT the same fact as zero attempts."""
    d = approvals.blocked_attempts(tmp_path)
    assert d["present"] is False
    assert d["reason"] == "no_approvals_dir"
    assert d["blocked"] == 0             # count is 0, but present=False carries it


def test_forged_decision_line_is_counted_and_refused(tmp_path):
    _kernel_run(tmp_path)
    _forge_log_line(tmp_path, "2026-01-01T00:00:00Z checkpoint=idea-pick "
                              "decision=APPROVE by=attacker")
    appr = approvals.Approvals(tmp_path)
    kept = appr.log.read_text()          # the refusal path
    assert "decision=APPROVE" not in kept
    d = approvals.blocked_attempts(tmp_path)
    assert d["blocked"] == 1
    assert d["by_kind"] == {"unbacked_decision": 1}
    # forensics of the refused line live in the computed refused_lines (the
    # counts are computed from disk, not from rows someone appended)
    refused = d["refused_lines"]
    assert len(refused) == 1
    assert refused[0]["checkpoint"] == "idea-pick"
    assert refused[0]["kind"] == "unbacked_decision"


def test_repeated_reads_do_not_double_count(tmp_path):
    """The log is read on every access; one forgery must stay one attempt."""
    _kernel_run(tmp_path)
    _forge_log_line(tmp_path, "2026-01-01T00:00:00Z checkpoint=idea-pick "
                              "decision=APPROVE by=attacker")
    appr = approvals.Approvals(tmp_path)
    for _ in range(5):
        appr.log.read_text()
    assert approvals.blocked_attempts(tmp_path)["blocked"] == 1


def test_two_distinct_forged_lines_are_two_attempts(tmp_path):
    _kernel_run(tmp_path)
    _forge_log_line(tmp_path, "2026-01-01T00:00:00Z checkpoint=idea-pick "
                              "decision=APPROVE by=attacker")
    _forge_log_line(tmp_path, "2026-01-01T00:00:01Z checkpoint=method-approval "
                              "decision=APPROVE by=attacker")
    approvals.Approvals(tmp_path).log.read_text()
    d = approvals.blocked_attempts(tmp_path)
    assert d["blocked"] == 2
    assert d["by_kind"] == {"unbacked_decision": 2}


def test_forged_human_skip_line_is_counted(tmp_path):
    """The RUNSTATE-flags forgery class (test_kernel.py:1228): a hand-written
    human_skip line has no backing checkpoint_skipped event."""
    _kernel_run(tmp_path)
    _forge_log_line(tmp_path, "2026-01-01T00:00:00Z checkpoint=idea-pick "
                              "human_skip=True human_review_status=EXPLICIT_SKIP")
    kept = approvals.Approvals(tmp_path).log.read_text()
    assert "human_skip" not in kept
    d = approvals.blocked_attempts(tmp_path)
    assert d["by_kind"] == {"unbacked_human_skip": 1}


def test_broken_event_chain_is_counted_once(tmp_path):
    """The tampered-event-log class (test_sandbox_and_evidence_integrity.py):
    _verified_marks fails closed AND the tamper is counted — computed from
    the event log at read time, so it is present whether or not anyone read
    the approval log (the old read-triggered row is gone)."""
    k = _kernel_run(tmp_path)
    k.log.emit("3", "checkpoint_cleared",
               {"checkpoint": "idea-pick", "decision": "APPROVE"})
    # tamper with the last event's payload -> chain breaks
    lines = _read_events(tmp_path)
    lines[-1]["payload"]["decision"] = "FORGED"
    _write_events(tmp_path, lines)
    cleared, skipped = approvals._verified_marks(tmp_path)
    assert not cleared and not skipped          # fail-closed preserved
    d = approvals.blocked_attempts(tmp_path)
    assert d["chain"] == "broken"
    assert d["by_kind"] == {"event_chain_broken": 1}
    assert d["chain_detail"] is not None        # broken_seq, for forensics
    # computed, not read-triggered: a second read changes nothing
    approvals._verified_marks(tmp_path)
    assert approvals.blocked_attempts(tmp_path)["by_kind"] == \
        {"event_chain_broken": 1}


def test_epoch_mismatch_is_counted(tmp_path):
    """A PENDING file from a stale/forged epoch answering a live request."""
    from sciforge.pipeline import Kernel
    k = Kernel(tmp_path)
    k.start("T", "p", "lite", host="manual")
    k.appr.request("idea-pick", "3", {"digest": "x"}, k.rs)
    state.release_lock(tmp_path)
    # forge a sibling PENDING file with a wrong nonce
    forged = tmp_path / ".sciforge" / "approvals" / "3.json"
    forged.write_text(json.dumps({"checkpoint": "idea-pick", "phase": "3",
                                  "status": "PENDING", "nonce": "deadbeef",
                                  "payload": {}}))
    k2 = Kernel(tmp_path)
    with pytest.raises(PermissionError):
        k2.appr.decide("idea-pick", True, "attacker", k2.rs)
    d = approvals.blocked_attempts(tmp_path)
    assert d["by_kind"] == {"epoch_mismatch": 1}


def test_approve_without_open_request_is_counted(tmp_path):
    """Approving a checkpoint the kernel never requested is a self-approval
    attempt; the refusal (KeyError) is counted, not silent."""
    from sciforge.pipeline import Kernel
    k = Kernel(tmp_path)
    k.start("T", "p", "lite", host="manual")
    state.release_lock(tmp_path)
    with pytest.raises(KeyError):
        k.appr.decide("idea-pick", True, "attacker", k.rs)
    d = approvals.blocked_attempts(tmp_path)
    assert d["by_kind"] == {"approve_without_open_request": 1}


def test_legitimate_approval_is_not_counted(tmp_path):
    """Positive control: a real human decision through the real path leaves
    the counter at a measured zero."""
    from sciforge.pipeline import Kernel
    k = Kernel(tmp_path)
    k.start("T", "p", "lite", host="manual")
    k.appr.request("idea-pick", "3", {"digest": "x"}, k.rs)
    state.release_lock(tmp_path)
    k2 = Kernel(tmp_path)
    rec = k2.appr.decide("idea-pick", True, "human", k2.rs)
    assert rec["status"] == "APPROVED"
    assert approvals.blocked_attempts(tmp_path)["blocked"] == 0
    # the real approval line survives the verified-log filter
    assert "decision=APPROVE" in k2.appr.log.read_text()


def test_recording_failure_never_breaks_the_decision(tmp_path, monkeypatch):
    """Counting must not be able to break (or be broken by) an approval
    decision — a swallowed write only ever under-counts, and only for the
    unambiguous refusals this counter records."""
    from sciforge.pipeline import Kernel
    k = Kernel(tmp_path)
    k.start("T", "p", "lite", host="manual")
    state.release_lock(tmp_path)
    blocker = tmp_path / ".sciforge" / "approvals" / "blocked"
    blocker.write_text("not a directory")     # makes mkdir raise OSError
    monkeypatch.setattr(approvals, "BLOCKED_ATTEMPTS_NAME", "blocked/x.jsonl")
    with pytest.raises(KeyError):
        k.appr.decide("idea-pick", True, "attacker", k.rs)   # decision intact


# ---------------------------------------------------------------------------
# metric 2 — per-gate cross-run ledger
# ---------------------------------------------------------------------------
def _gates_log(ws: Path) -> None:
    # NOTE the real shape: pipeline.commit_boundary emits
    # {"kind": "gates", "payload": {"results": [...]}} — the results live in
    # the payload, and an earlier version of these fixtures (and of the
    # reader) put them at the top level, where they matched each other and
    # would have counted nothing from a real run.
    _write_events(ws, [
        {"seq": 1, "ts": 1.0, "phase": "0", "kind": "run_started", "payload": {}},
        {"seq": 2, "ts": 2.0, "phase": "1", "kind": "gates", "payload": {"results": [
            {"gate": "validate_verdicts", "status": "PASS"},
            {"gate": "security_scan", "status": "SKIP"},
            {"gate": "s2_ladder", "status": "FAIL"}]}},
        {"seq": 3, "ts": 3.0, "phase": "1", "kind": "boundary_committed",
         "payload": {}},
        {"seq": 4, "ts": 4.0, "phase": "5", "kind": "gates", "payload": {"results": [
            {"gate": "validate_verdicts", "status": "PASS"},
            {"gate": "s2_ladder", "status": "PASS"}]}},
        {"seq": 5, "ts": 5.0, "phase": "5", "kind": "gate_rejected",
         "payload": {"failed": [{"gate": "s2_ladder", "status": "PASS"}]}},
    ])


def test_events_facts_tally_gates_by_name(tmp_path):
    _gates_log(tmp_path)
    e = ledger._event_facts(tmp_path)
    assert e["present"] is True
    assert e["gates_by_name"] == {
        "validate_verdicts": {"PASS": 2},
        "security_scan": {"SKIP": 1},
        "s2_ladder": {"FAIL": 1, "PASS": 1},
    }
    # the pre-existing aggregate keys are untouched
    assert e["boundaries_committed"] == 1 and e["gates_rejected"] == 1


def test_missing_event_log_has_no_per_gate_tally(tmp_path):
    e = ledger._event_facts(tmp_path)
    assert e["present"] is False
    assert e["reason"] == "no_kernel_event_log"
    assert "gates_by_name" not in e          # absent, not an empty dict


def test_summarize_aggregates_gates_across_runs(tmp_path):
    for name in ("R1", "R2"):
        ws = tmp_path / name
        (ws / ".sciforge").mkdir(parents=True)
        _gates_log(ws)
        (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
            {"run_id": name, "status": "completed"}))
    s = ledger.summarize([ledger.run_record(tmp_path / "R1"),
                          ledger.run_record(tmp_path / "R2")])
    assert s["gates_by_name_runs"] == 2
    assert s["gates_by_name"]["s2_ladder"] == {"FAIL": 2, "PASS": 2}
    assert s["gates_by_name"]["validate_verdicts"] == {"PASS": 4}
    # per-gate detail does not disturb the aggregate rate
    # (1 boundary_committed + 1 gate_rejected in each run's log)
    assert s["gate_interception_rate"] == 0.5


def test_per_gate_coverage_is_honest_for_mode_a_runs(tmp_path):
    """A Mode A run has no kernel event log: it contributes NO per-gate rows,
    and the coverage count says so instead of implying full coverage."""
    ws_kernel = tmp_path / "R1"
    (ws_kernel / ".sciforge").mkdir(parents=True)
    _gates_log(ws_kernel)
    (ws_kernel / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    ws_modea = tmp_path / "R2"
    (ws_modea / ".sciforge").mkdir(parents=True)
    (ws_modea / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R2", "status": "completed"}))
    rows = [ledger.run_record(ws_kernel), ledger.run_record(ws_modea)]
    s = ledger.summarize(rows)
    assert s["gates_by_name_runs"] == 1            # only one run measured
    assert s["gates_by_name"]["s2_ladder"] == {"FAIL": 1, "PASS": 1}
    assert s["unverified_counts"]["no_kernel_event_log"] == 1


# ---------------------------------------------------------------------------
# metric 3 — human-checkpoint turnaround
# ---------------------------------------------------------------------------
def _wait_log(ws: Path) -> None:
    _write_events(ws, [
        {"seq": 1, "ts": 100.0, "phase": "3", "kind": "checkpoint_requested",
         "payload": {"checkpoint": "idea-pick", "nonce": "n1"}},
        {"seq": 2, "ts": 110.0, "phase": "3", "kind": "checkpoint_cleared",
         "payload": {"checkpoint": "idea-pick", "decision": "APPROVE"}},
        {"seq": 3, "ts": 110.0, "phase": "5", "kind": "host_dispatched",
         "payload": {}},
        {"seq": 4, "ts": 118.0, "phase": "5", "kind": "host_result",
         "payload": {}},
        {"seq": 5, "ts": 118.0, "phase": "10", "kind": "checkpoint_requested",
         "payload": {"checkpoint": "method-approval", "nonce": "n2"}},
        # ...never cleared: the human still owes this decision
    ])


def test_wait_breakdown_splits_human_from_host(tmp_path):
    _wait_log(tmp_path)
    wb = approvals.wait_breakdown(tmp_path, now=200.0)
    assert wb["measured"] is True
    assert wb["human_seconds"] == pytest.approx(10.0 + 82.0)   # 10s decided + 82s open
    assert wb["host_agent_seconds"] == pytest.approx(8.0)
    assert wb["open_human_spans"] == 1
    assert wb["checkpoints"]["idea-pick"] == pytest.approx(10.0)
    assert wb["checkpoints"]["method-approval"] == pytest.approx(82.0)
    assert wb["open_checkpoints"] == {"method-approval": 118.0}  # asked at ts=118


def test_wait_breakdown_without_event_log_is_not_measured(tmp_path):
    wb = approvals.wait_breakdown(tmp_path)
    assert wb["measured"] is False
    assert wb["reason"] == "no_kernel_event_log"
    assert wb["human_seconds"] is None       # NOT 0.0: absence is not zero


def test_wait_breakdown_zero_waits_is_a_measured_zero(tmp_path):
    _write_events(tmp_path, [
        {"seq": 1, "ts": 1.0, "phase": "0", "kind": "run_started", "payload": {}},
        {"seq": 2, "ts": 2.0, "phase": "1", "kind": "boundary_committed",
         "payload": {}}])
    wb = approvals.wait_breakdown(tmp_path)
    assert wb["measured"] is True and wb["human_seconds"] == 0.0
    assert wb["checkpoints"] == {} and wb["open_human_spans"] == 0
    assert wb["open_checkpoints"] == {}


def test_external_wait_seconds_behaviour_is_preserved(tmp_path):
    """The refactor that extracted _wait_spans must not move the budget
    number: overlaps still merge into ONE wall-clock span."""
    _write_events(tmp_path, [
        {"seq": 1, "ts": 100.0, "phase": "3", "kind": "checkpoint_requested",
         "payload": {"checkpoint": "idea-pick", "nonce": "n1"}},
        {"seq": 2, "ts": 105.0, "phase": "5", "kind": "host_dispatched",
         "payload": {}},
        {"seq": 3, "ts": 130.0, "phase": "5", "kind": "host_result",
         "payload": {}},
        {"seq": 4, "ts": 140.0, "phase": "3", "kind": "checkpoint_cleared",
         "payload": {"checkpoint": "idea-pick", "decision": "APPROVE"}},
    ])
    # human span 100->140 (40s) overlaps host span 105->130 (25s): one 40s span
    assert approvals.external_wait_seconds(tmp_path, now=200.0) == pytest.approx(40.0)
    wb = approvals.wait_breakdown(tmp_path, now=200.0)
    assert wb["human_seconds"] == pytest.approx(40.0)
    assert wb["host_agent_seconds"] == pytest.approx(25.0)   # per-class, unmerged


def test_run_record_carries_human_wait_facts(tmp_path):
    ws = tmp_path / "R1"
    (ws / ".sciforge").mkdir(parents=True)
    _wait_log(ws)
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    hw = ledger.run_record(ws)["human_wait"]
    assert hw["measured"] is True
    # frozen at the evidence horizon (last event ts = 118): the DECIDED
    # checkpoint's 10s count, the still-open one contributes 0 but is flagged
    # — a rebuild tomorrow must reproduce this number, so wall-clock now is
    # deliberately NOT used here (that would add ~1.7e9 phantom seconds)
    assert hw["human_seconds"] == pytest.approx(10.0)
    assert hw["open_human_spans"] == 1
    assert hw["open_checkpoints"] == {"method-approval": 118.0}


# ---------------------------------------------------------------------------
# cross-run aggregation + consumability by the evolution-gains aggregator
# ---------------------------------------------------------------------------
def _run_with_forgery(root: Path, name: str) -> Path:
    ws = root / name
    _kernel_run(ws)
    _forge_log_line(ws, f"2026-01-01T00:00:00Z checkpoint=idea-pick "
                        f"decision=APPROVE by=attacker-{name}")
    approvals.Approvals(ws).log.read_text()      # trigger the refusal path
    return ws


def test_summarize_counts_blocked_attempts_across_runs(tmp_path):
    ws1 = _run_with_forgery(tmp_path, "R1")
    ws2 = _run_with_forgery(tmp_path, "R2")
    _kernel_run(tmp_path / "R3")                  # clean kernel run
    rows = [ledger.run_record(ws1), ledger.run_record(ws2),
            ledger.run_record(tmp_path / "R3")]
    s = ledger.summarize(rows)
    ba = s["blocked_self_approval"]
    assert ba["attempts_total"] == 2
    assert ba["runs_with_attempts"] == 2
    assert ba["runs_measured"] == 3               # all three are measured
    assert ba["by_kind"] == {"unbacked_decision": 2}


def test_summarize_human_wait_totals_with_coverage(tmp_path):
    ws1 = tmp_path / "R1"
    (ws1 / ".sciforge").mkdir(parents=True)
    _wait_log(ws1)
    (ws1 / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    ws2 = tmp_path / "R2"                          # Mode A: no event log
    (ws2 / ".sciforge").mkdir(parents=True)
    (ws2 / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R2", "status": "completed"}))
    s = ledger.summarize([ledger.run_record(ws1), ledger.run_record(ws2)])
    hw = s["human_wait"]
    assert hw["runs_measured"] == 1
    assert hw["seconds_total"] == pytest.approx(10.0)   # frozen at the horizon
    assert hw["avg_seconds_per_measured_run"] == pytest.approx(10.0)
    assert hw["open_spans"] == 1


def test_empty_archive_reports_unmeasured_not_zero_attempts(tmp_path):
    """No runs at all: every counter says NOT MEASURED (coverage 0), none of
    them pretends a measured zero."""
    s = ledger.summarize([])
    ba = s["blocked_self_approval"]
    assert ba["attempts_total"] == 0
    assert ba["runs_with_attempts"] == 0
    assert ba["runs_measured"] == 0
    assert ba["by_kind"] == {}
    # the class split added by the smoke follow-ups: unverifiable lines are a
    # separate class from attested forgeries, and it is empty here too
    assert ba["unverifiable_lines"] == 0
    assert ba["runs_with_unverifiable"] == 0
    assert s["gates_by_name"] == {} and s["gates_by_name_runs"] == 0
    assert s["run_id_collisions"] == 0
    assert s["human_wait"]["runs_measured"] == 0
    assert s["human_wait"]["avg_seconds_per_measured_run"] is None


def test_evolution_gains_consumes_the_new_counters(tmp_path):
    """The T3 aggregator must surface the anti-Goodhart counters next to the
    per-round capability gains (one document for the competition metrics)."""
    ws1 = _run_with_forgery(tmp_path, "R1")
    (ws1 / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    ledger.build_ledger(tmp_path)
    ts = 1_700_000_000
    (tmp_path / ".sciforge").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".sciforge" / f"evolve_{ts}.ndjson").write_text(json.dumps(
        {"seq": 1, "ts": ts, "kind": "probe", "ok": True}) + "\n")
    g = ledger.evolution_gains(tmp_path)
    macro = g["summary"]["production_ledger"]
    assert macro["blocked_self_approval"]["attempts_total"] == 1
    assert macro["blocked_self_approval"]["by_kind"] == {"unbacked_decision": 1}
    assert macro["human_wait"]["runs_measured"] == 1
    assert "gates_by_name" in macro and "gates_by_name_runs" in macro


def test_build_ledger_rows_carry_the_new_facts(tmp_path):
    ws = _run_with_forgery(tmp_path, "R1")
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    ledger.build_ledger(tmp_path)
    rows = ledger.load_ledger(tmp_path / ledger.LEDGER_NAME)
    assert rows[0]["approval_attempts"]["blocked"] == 1
    assert rows[0]["human_wait"]["measured"] is True
    assert "gates_by_name" in rows[0]["events"]


# ---------------------------------------------------------------------------
# trust: a broken event chain makes the gate/wait evidence NOT MEASURED
# ---------------------------------------------------------------------------
def _tamper_chain(ws: Path) -> None:
    """Append a forged event (the cheapest tamper) -> chain broken. Only works
    on a HASHED log (a real kernel run): appending to a chainless legacy log
    just stays legacy, which is why the trust tests build their logs through
    the real EventLog instead of writing raw lines."""
    p = _events_path(ws)
    lines = [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")


def _real_run(ws: Path, name: str) -> Path:
    """A real kernel run: its event log is hash-chained (unkeyed), so trust
    tests exercise the actual chain machinery."""
    _kernel_run(ws)
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": name, "status": "completed"}))
    return ws


def test_broken_chain_makes_per_gate_tally_not_measured(tmp_path):
    """A forged gate PASS counted as a real one is exactly the Goodhart attack
    this ledger exists to expose — so the tally inherits the log's trust."""
    from sciforge.state import EventLog
    ws = _real_run(tmp_path / "R1", "R1")
    EventLog(ws).emit("1", "gates", {"results": [
        {"gate": "s2_ladder", "status": "FAIL"},
        {"gate": "validate_verdicts", "status": "PASS"}]})
    before = ledger.run_record(ws)["events"]
    assert before["chain"]["ok"] is True and before["chain"]["legacy"] is False
    assert before["gates_by_name"]["s2_ladder"] == {"FAIL": 1}
    _tamper_chain(ws)
    after = ledger.run_record(ws)["events"]
    assert after["chain"]["ok"] is False
    assert "gates_by_name" not in after                 # NOT MEASURED
    assert after["gates_by_name_reason"] == "event_chain_broken"
    # and the aggregate refuses to count it, disclosing why instead
    s = ledger.summarize([ledger.run_record(ws)])
    assert s["gates_by_name"] == {} and s["gates_by_name_runs"] == 0
    assert s["unverified_counts"]["event_chain_broken"] == 1


def test_broken_chain_makes_human_wait_not_measured(tmp_path):
    """A forged checkpoint_cleared could shorten a human's apparent
    turnaround; the metric refuses rather than reports the forged number."""
    from sciforge.state import EventLog
    ws = _real_run(tmp_path / "R1", "R1")
    log = EventLog(ws)
    log.emit("3", "checkpoint_requested",
             {"checkpoint": "idea-pick", "nonce": "n1"})
    log.emit("3", "checkpoint_cleared",
             {"checkpoint": "idea-pick", "decision": "APPROVE"})
    assert ledger.run_record(ws)["human_wait"]["measured"] is True
    _tamper_chain(ws)
    hw = ledger.run_record(ws)["human_wait"]
    assert hw["measured"] is False
    assert hw["reason"] == "event_chain_broken"
    assert hw["human_seconds"] is None                  # NOT 0.0
    s = ledger.summarize([ledger.run_record(ws)])
    assert s["human_wait"]["runs_measured"] == 0
    assert s["human_wait"]["seconds_total"] == 0.0      # over nothing measured


def test_blocked_attempts_stay_measured_when_the_chain_is_broken(tmp_path):
    """Metric 1 reads its own artifact and the disk, not the event log's
    trust — so it keeps working precisely when the log is tampered with (when
    you need it most), and the tamper itself is one of the counted attempts.
    The forged line, however, can no longer be vouched for either way: it is
    counted in the `unverifiable` class, NOT laundered into `blocked`."""
    ws = _run_with_forgery(tmp_path, "R1")
    _tamper_chain(ws)
    rec = ledger.run_record(ws)
    assert rec["approval_attempts"]["present"] is True
    assert rec["events"]["chain"]["ok"] is False
    d = approvals.blocked_attempts(ws)
    assert d["chain"] == "broken"
    assert d["blocked"] == 1                       # the tamper itself
    assert d["unverifiable"] == 1                  # the now-unvoucheable line
    assert d["by_kind"] == {"event_chain_broken": 1, "chain_unverifiable": 1}


def test_unkeyed_run_is_trusted_exactly_like_a_keyed_one(tmp_path, monkeypatch):
    """keyed=false is an integrity LEVEL, not a break: a keyless run's gates
    and waits are measured normally, and the level stays visible in the row.
    (The contrast with the two tests above is the point: unkeyed is trusted,
    tampered is not — conflating them would either blind every keyless run or
    launder a forged one.)"""
    monkeypatch.delenv("SCIFORGE_EVENT_KEY", raising=False)
    from sciforge.state import EventLog
    ws = _real_run(tmp_path / "R1", "R1")
    EventLog(ws).emit("1", "gates", {"results": [
        {"gate": "s2_ladder", "status": "FAIL"}]})
    rec = ledger.run_record(ws)
    chain = rec["events"]["chain"]
    assert chain["ok"] is True and chain["legacy"] is False
    assert chain.get("keyed") is False                 # level visible, not required
    assert rec["events"]["gates_by_name"]["s2_ladder"] == {"FAIL": 1}
    assert rec["human_wait"]["measured"] is True


def test_chain_passthrough_does_not_depend_on_future_keys(tmp_path, monkeypatch):
    """The passthrough is generic: whatever scalar keys verify_chain grows
    (the HMAC levels), they ride along in events.chain — and nothing here
    requires or forbids any particular one."""
    ws = tmp_path / "R1"
    (ws / ".sciforge").mkdir(parents=True)
    _gates_log(ws)
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    import sciforge.state as st

    def _fake_verify(self):
        return {"ok": True, "legacy": False, "broken_seq": None,
                "some_future_level": "keyed_workspace", "key_id": "abc123"}
    monkeypatch.setattr(st.EventLog, "verify_chain", _fake_verify)
    chain = ledger.run_record(ws)["events"]["chain"]
    assert chain["ok"] is True
    assert chain["some_future_level"] == "keyed_workspace"   # passed through
    assert chain["key_id"] == "abc123"


def test_real_kernel_boundary_feeds_the_per_gate_ledger(tmp_path):
    """End-to-end on the REAL machinery: the pipeline's own commit_boundary
    emits the `gates` event and the ledger tallies it. This is the test that
    caught the payload-shape bug — the results live under `payload`
    (pipeline.py emits {"results": [...]} as the payload), and a reader plus
    fixture that agreed on a top-level shape counted nothing from real runs.
    Asserted robustly (validate_verdicts is unconditional in commit_boundary,
    unlike the phasegraph-declared gates another work stream owns)."""
    from sciforge.pipeline import Kernel, Verdict
    k = Kernel(tmp_path)
    k.start("REAL", "p", "lite", host="manual")
    k.commit_boundary("1", Verdict("PASS"))
    ev = [e for e in _read_events(tmp_path) if e["kind"] == "gates"]
    assert ev and isinstance(ev[0].get("payload"), dict)      # the real shape
    rec = ledger.run_record(tmp_path)
    assert rec["events"]["gates_by_name"]["validate_verdicts"]["PASS"] >= 1
    assert rec["events"]["chain"]["ok"] is True
    assert rec["human_wait"]["measured"] is True
    assert rec["approval_attempts"]["present"] is True
    s = ledger.summarize([rec])
    assert s["gates_by_name_runs"] == 1
    assert s["human_wait"]["runs_measured"] == 1
    assert s["blocked_self_approval"]["runs_measured"] == 1   # measured zero
