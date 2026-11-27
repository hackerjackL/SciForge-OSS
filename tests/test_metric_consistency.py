"""Metric consistency follow-ups: one vocabulary, one shape, one provenance.

Three defects from the second smoke pass, all about the metrics disagreeing
with themselves:

1. `human_wait.reason` reported a keyless-but-keyed-log run as
   "event_chain_broken" while `events.gates_by_name_reason` reported the same
   run as "event_key_unavailable" — two words for one fact, in one row;
2. the blocked-attempt counter was read-path dependent (covered by
   test_ledger_hardening.py's determinism tests; cross-checked here);
3. row-level shape asymmetry: measured `human_wait` rows had no `reason` key
   while `approval_attempts` rows carried `reason: None`, so downstream
   indexing raised KeyError on one metric and not the other.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "kernel"))

from sciforge import approvals, ledger, state  # noqa: E402


def _run_with_log(ws: Path, *, wait_events=False) -> Path:
    """A real kernel run, optionally carrying human-wait events."""
    from sciforge.pipeline import Kernel
    k = Kernel(ws)
    k.start(ws.name, "p", "lite", host="manual")
    if wait_events:
        log = state.EventLog(ws)
        log.emit("3", "checkpoint_requested",
                 {"checkpoint": "idea-pick", "nonce": "n1"})
        log.emit("3", "checkpoint_cleared",
                 {"checkpoint": "idea-pick", "decision": "APPROVE"})
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": ws.name, "status": "completed"}))
    state.release_lock(ws)
    return ws


def _patch_chain(monkeypatch, verdict: dict):
    import sciforge.state as st
    monkeypatch.setattr(st.EventLog, "verify_chain", lambda self: dict(verdict))


_KEYLESS = {"ok": False, "legacy": False, "keyed": False,
            "key_level": "unkeyed", "log_keyed": True,
            "reason": "keyed log but no key material is available to this process"}
_BROKEN = {"ok": False, "legacy": False, "broken_seq": 7, "keyed": False,
           "key_level": "unkeyed", "log_keyed": False}


# ---------------------------------------------------------------------------
# defect 1 — one vocabulary for "why is this not measured"
# ---------------------------------------------------------------------------
def test_keyless_run_uses_the_same_reason_word_in_both_metrics(tmp_path,
                                                               monkeypatch):
    """The smoke's exact finding: one row, two different words for the same
    fact. Both metrics must say event_key_unavailable for a keyed log this
    process cannot read — never "the chain was broken"."""
    ws = _run_with_log(tmp_path / "R1", wait_events=True)
    _patch_chain(monkeypatch, _KEYLESS)
    rec = ledger.run_record(ws)
    assert rec["events"]["gates_by_name_reason"] == "event_key_unavailable"
    assert rec["human_wait"]["reason"] == "event_key_unavailable"
    assert rec["human_wait"]["measured"] is False
    assert rec["human_wait"]["human_seconds"] is None      # NOT 0.0


def test_broken_chain_uses_the_same_reason_word_in_both_metrics(tmp_path,
                                                                monkeypatch):
    ws = _run_with_log(tmp_path / "R1", wait_events=True)
    _patch_chain(monkeypatch, _BROKEN)
    rec = ledger.run_record(ws)
    assert rec["events"]["gates_by_name_reason"] == "event_chain_broken"
    assert rec["human_wait"]["reason"] == "event_chain_broken"


def test_no_event_log_reason_is_distinct_from_both(tmp_path):
    ws = tmp_path / "R1"
    (ws / ".sciforge").mkdir(parents=True)
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    rec = ledger.run_record(ws)
    assert rec["events"]["reason"] == "no_kernel_event_log"
    assert "gates_by_name" not in rec["events"]
    assert rec["human_wait"]["reason"] == "no_kernel_event_log"
    # three different facts, three different words — none of them 0
    assert rec["human_wait"]["human_seconds"] is None


def test_healthy_run_has_no_reason_in_either_metric(tmp_path):
    ws = _run_with_log(tmp_path / "R1", wait_events=True)
    rec = ledger.run_record(ws)
    assert rec["events"]["chain"]["ok"] is True
    assert "gates_by_name_reason" not in rec["events"]
    assert rec["human_wait"]["measured"] is True
    assert rec["human_wait"]["reason"] is None
    assert rec["human_wait"]["human_seconds"] is not None


# ---------------------------------------------------------------------------
# defect 3 — the row-level shape is symmetric
# ---------------------------------------------------------------------------
def test_measured_rows_carry_reason_in_both_metrics(tmp_path):
    """`reason` exists on EVERY return of both readers (None when measured),
    so `row["human_wait"]["reason"]` and `row["approval_attempts"]["reason"]`
    can never KeyError on one metric and not the other."""
    ws = _run_with_log(tmp_path / "R1")
    rec = ledger.run_record(ws)
    for key in ("approval_attempts", "human_wait"):
        assert "reason" in rec[key], f"{key} row has no reason key"
        assert rec[key]["reason"] is None      # measured => None, not absent
    # and the raw readers agree on the contract
    assert approvals.blocked_attempts(ws)["reason"] is None
    assert approvals.wait_breakdown(ws)["reason"] is None


def test_unmeasured_rows_also_carry_reason(tmp_path):
    ws = tmp_path / "R1"
    (ws / ".sciforge").mkdir(parents=True)
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "R1", "status": "completed"}))
    rec = ledger.run_record(ws)
    assert rec["approval_attempts"]["reason"] == "no_approvals_dir"
    assert rec["human_wait"]["reason"] == "no_kernel_event_log"


def test_summary_and_row_index_symmetry(tmp_path):
    """A downstream consumer indexing both rows blindly must not blow up on
    either — the shape contract is the same for measured and unmeasured."""
    rows = [ledger.run_record(tmp_path / "R1")]
    s = ledger.summarize(rows)
    for r in rows:
        _ = r["approval_attempts"]["reason"]
        _ = r["human_wait"]["reason"]
    assert s["blocked_self_approval"]["runs_measured"] == 0
    assert s["human_wait"]["runs_measured"] == 0


# ---------------------------------------------------------------------------
# defect 2 — cross-check: the counter is read-path independent
# ---------------------------------------------------------------------------
def test_blocked_count_identical_before_and_after_log_reads(tmp_path):
    """A tampered workspace counts its tamper with NO reads at all (the
    determinism proof lives in test_ledger_hardening.py; this pins the
    read-independence from the row side)."""
    ws = _run_with_log(tmp_path / "R1")
    lines = [json.loads(x) for x in
             (ws / ".sciforge" / "events.ndjson").read_text().splitlines()
             if x.strip()]
    with open(ws / ".sciforge" / "events.ndjson", "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")
    before = ledger.run_record(ws)["approval_attempts"]
    approvals.Approvals(ws).log.read_text()
    approvals.Approvals(ws).log.read_text()
    after = ledger.run_record(ws)["approval_attempts"]
    assert before == after
    assert before["blocked"] == 1
    assert before["chain"] == "broken"


def test_three_classes_visible_in_the_aggregate(tmp_path):
    """Attested forgery / unverifiable / legitimate delegation are three
    separate numbers at the aggregate level too."""
    from sciforge.pipeline import Kernel
    ws = tmp_path / "R1"
    k = Kernel(ws)
    k.start("R1", "p", "lite", host="manual", human_skip=True)
    k.appr.skipped("human_skip", "idea-pick", "3", k.rs)   # a real delegation
    state.release_lock(ws)
    with open(ws / ".sciforge" / "APPROVAL_LOG.txt", "a", encoding="utf-8") as f:
        f.write("2026-01-01T00:00:00Z checkpoint=idea-pick decision=APPROVE "
                "by=attacker\n")                            # a forgery
    s = ledger.summarize([ledger.run_record(ws)])["blocked_self_approval"]
    assert s["attempts_total"] == 1                # attested forgery
    assert s["unverifiable_lines"] == 0            # nothing unjudgeable
    assert s["legitimate_delegations"] == 1        # the human_skip, counted
    assert s["by_kind"] == {"unbacked_decision": 1}
