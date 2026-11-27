"""Follow-ups from the n>1 cross-run smoke: five defects it exposed.

The smoke validated the metrics' honest-empty behaviour; these tests pin the
five defects it then found, all in the ledger/approvals layer:

1. ledger rows carried no host/mode, so a smoke row and a real `claude`-hosted
   row were structurally indistinguishable — and a pre-host-recording row must
   read "unrecorded", never default to "manual";
2. `build_ledger` keyed rows by run_id alone, so two workspaces sharing one
   silently lost a row (last-wins by directory sort, no signal);
3. a broken event chain made the kernel's OWN legitimate human_skip lines
   count as blocked self-approval attempts — the fail-closed trust was right,
   the accounting was not;
4. `gates_by_name_reason` used one word for "chain broken" and "keyed log,
   no key in this process";
5. the extension time-window had no upper bound, so a late landing could
   hijack the headline best_score of the last round.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "kernel"))

from sciforge import approvals, ledger, state  # noqa: E402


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


def _runstate(ws: Path, **fields) -> None:
    p = ws / ".sciforge" / "RUNSTATE.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    d = {"run_id": ws.name, "status": "completed", "current_phase": "16"}
    d.update(fields)
    p.write_text(json.dumps(d))


def _real_run(ws: Path, *, host="claude", human_skip=False) -> Path:
    """A real kernel run: hashed event log, RUNSTATE with host + flags."""
    from sciforge.pipeline import Kernel
    k = Kernel(ws)
    k.start(ws.name, "p", "lite", host=host, human_skip=human_skip)
    state.release_lock(ws)
    return ws


# ---------------------------------------------------------------------------
# defect 1 — host/mode on the ledger row, with an honest "unrecorded"
# ---------------------------------------------------------------------------
def test_row_carries_host_from_the_run_started_event(tmp_path):
    ws = _real_run(tmp_path / "R1", host="claude")
    rec = ledger.run_record(ws)
    assert rec["host"] == "claude"
    # the event payload is the authoritative source once it carries host;
    # today the kernel writes host only to RUNSTATE, so the row reads it from
    # the snapshot and SAYS so (the source is part of the record)
    assert rec["host_source"] in ("runstate_snapshot", "run_started_event")
    # flags ride along from the authoritative event copy (the full flags_doc
    # also carries discipline/claim_mode/mode; the security-relevant pair is
    # what the checkpoint machinery reads)
    assert rec["run_flags"]["human_skip"] is False
    assert rec["run_flags"]["test_mode"] is False
    assert rec["run_flags_source"] == "run_started_event"


def test_row_without_any_host_record_says_unrecorded_not_manual(tmp_path):
    """The pre-host-recording row (and every Mode A row): "not recorded" must
    never be flattened into "manual" — they are different facts."""
    ws = tmp_path / "OLD"
    (ws / ".sciforge").mkdir(parents=True)
    _runstate(ws)                      # no host key, no event log at all
    rec = ledger.run_record(ws)
    assert rec["host"] is None
    assert rec["host_source"] == "unrecorded"
    assert rec["run_flags"] is None
    assert rec["run_flags_source"] == "unrecorded"
    # and a row that DOES record manual stays distinguishable from that
    ws2 = tmp_path / "M"
    (ws2 / ".sciforge").mkdir(parents=True)
    _runstate(ws2, host="manual")
    rec2 = ledger.run_record(ws2)
    assert rec2["host"] == "manual" and rec2["host_source"] == "runstate_snapshot"
    assert rec2["host"] != rec["host"]


def test_flags_come_from_the_event_not_the_forgeable_snapshot(tmp_path):
    """The v1.7.4 lesson: RUNSTATE flags are writable, so this reader takes
    flags ONLY from the run_started event — a snapshot claiming human_skip
    with no backing event must not surface as a recorded delegation."""
    ws = _real_run(tmp_path / "R1", human_skip=False)
    rs_path = ws / ".sciforge" / "RUNSTATE.json"
    d = json.loads(rs_path.read_text())
    d["flags"] = {"human_skip": True, "test_mode": True}
    rs_path.write_text(json.dumps(d))
    rec = ledger.run_record(ws)
    assert rec["run_flags"]["human_skip"] is False
    assert rec["run_flags"]["test_mode"] is False
    assert rec["run_flags_source"] == "run_started_event"


# ---------------------------------------------------------------------------
# defect 2 — run_id collisions must not silently drop a row
# ---------------------------------------------------------------------------
def _minimal_run(root: Path, name: str) -> Path:
    ws = root / name
    (ws / ".sciforge").mkdir(parents=True)
    _runstate(ws, run_id="SAME")          # same run_id, different workspace
    return ws


def test_run_id_collision_keeps_both_rows_and_says_so(tmp_path):
    ws1 = _minimal_run(tmp_path, "copy_a")
    ws2 = _minimal_run(tmp_path, "copy_b")
    res = ledger.build_ledger(tmp_path)
    assert res["runs"] == 2                        # NOT 1: nothing dropped
    assert res["run_id_collisions"] == 1
    rows = ledger.load_ledger(tmp_path / ledger.LEDGER_NAME)
    assert len(rows) == 2
    for r in rows:
        assert r["run_id_collision"] is True
        others = r["run_id_collision_with"]
        assert len(others) == 1 and others[0] != r["workspace"]
    assert {r["workspace"] for r in rows} == {str(ws1), str(ws2)}
    s = res["summary"]
    assert s["run_id_collisions"] == 1             # aggregate is not silent
    assert s["runs"] == 2


def test_rebuild_is_still_idempotent_under_collisions(tmp_path):
    _minimal_run(tmp_path, "copy_a")
    _minimal_run(tmp_path, "copy_b")
    first = ledger.build_ledger(tmp_path)
    second = ledger.build_ledger(tmp_path)
    assert first["runs"] == second["runs"] == 2
    assert len(ledger.load_ledger(tmp_path / ledger.LEDGER_NAME)) == 2


def test_no_collision_marks_the_flag_false(tmp_path):
    _minimal_run(tmp_path, "solo")
    (tmp_path / "solo" / ".sciforge" / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": "UNIQUE", "status": "completed"}))
    ledger.build_ledger(tmp_path)
    rows = ledger.load_ledger(tmp_path / ledger.LEDGER_NAME)
    assert len(rows) == 1
    assert rows[0]["run_id_collision"] is False


# ---------------------------------------------------------------------------
# defect 3 — a broken chain must not attest the kernel's own human_skip lines
# ---------------------------------------------------------------------------
def _human_skip_run(ws: Path) -> Path:
    """A legitimate human_skip delegation: skipped() writes the log line AND
    the backing checkpoint_skipped event."""
    from sciforge.pipeline import Kernel
    k = Kernel(ws)
    k.start(ws.name, "p", "lite", host="manual", human_skip=True)
    k.appr.skipped("human_skip", "idea-pick", "3", k.rs)
    k.appr.skipped("human_skip", "method-approval", "5", k.rs)
    state.release_lock(ws)
    return ws


def test_three_classes_are_distinguishable_on_a_healthy_chain(tmp_path):
    """Class 1 (attested forgery) vs class 3 (legitimate delegation) on a
    verifiable chain: the forged line is blocked and counted; the kernel's
    own human_skip lines are kept and produce NO attempt rows."""
    ws = _human_skip_run(tmp_path / "R1")
    # one genuinely forged decision line (no backing checkpoint_cleared)
    with open(ws / ".sciforge" / "APPROVAL_LOG.txt", "a", encoding="utf-8") as f:
        f.write("2026-01-01T00:00:00Z checkpoint=idea-pick decision=APPROVE "
                "by=attacker\n")
    kept = approvals.Approvals(ws).log.read_text()
    assert "human_skip=True" in kept                    # class 3: kept
    assert "by=attacker" not in kept                    # class 1: refused
    d = approvals.blocked_attempts(ws)
    assert d["blocked"] == 1 and d["unverifiable"] == 0
    assert d["by_kind"] == {"unbacked_decision": 1}


def test_broken_chain_records_unverifiable_not_forgery(tmp_path):
    """The smoke's finding: on a broken chain the kernel's own human_skip
    lines fell into `unbacked_human_skip`. Fail-closed TRUST stays (the lines
    are still dropped); the ACCOUNTING becomes `chain_unverifiable`, so the
    attestation stops blaming the kernel for a tampered log."""
    ws = _human_skip_run(tmp_path / "R1")
    # break the chain (append a forged event)
    lines = _read_events(ws)
    with open(_events_path(ws), "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")
    assert state.EventLog(ws).verify_chain()["ok"] is False
    kept = approvals.Approvals(ws).log.read_text()
    assert "human_skip=True" not in kept                # still fail-closed
    d = approvals.blocked_attempts(ws)
    # the two legitimate delegations are NOT attested as forgeries
    assert d["blocked"] == 1                            # only the chain tamper
    assert d["by_kind"].get("event_chain_broken") == 1
    assert d["unverifiable"] == 2                       # the two human_skip lines
    assert d["by_kind"].get("chain_unverifiable") == 2
    assert "unbacked_human_skip" not in d["by_kind"]    # never laundered


def test_counts_are_pure_functions_of_disk_state(tmp_path):
    """The defect this replaces: the chain-break count used to be written by
    `_verified_marks` on an approval-log READ, so a tampered workspace stayed
    at blocked 0 until some code path happened to read the log — and stayed 0
    forever when no APPROVAL_LOG.txt existed at all. The counts are now
    computed from disk, so the same bytes give the same numbers no matter who
    read what, when, or whether anything ran at all."""
    ws = _human_skip_run(tmp_path / "R1")
    with open(ws / ".sciforge" / "APPROVAL_LOG.txt", "a", encoding="utf-8") as f:
        f.write("2026-01-01T00:00:00Z checkpoint=idea-pick decision=APPROVE "
                "by=attacker\n")
    # (1) before ANY read of the approval log
    before = approvals.blocked_attempts(ws)
    assert before["blocked"] == 1                       # the forged line
    assert before["by_kind"] == {"unbacked_decision": 1}
    assert before["backed"] == 2                        # the two delegations
    assert before["unverifiable"] == 0
    # (2) after reads — identical (no rows are written for line classes)
    approvals.Approvals(ws).log.read_text()
    approvals.Approvals(ws).log.read_text()
    assert approvals.blocked_attempts(ws) == before
    # (3) after the chain breaks — the numbers move with the DISK, not with
    #     the read history
    lines = _read_events(ws)
    with open(_events_path(ws), "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")
    after = approvals.blocked_attempts(ws)
    assert after["blocked"] == 1                        # the tamper itself
    assert after["unverifiable"] == 3                   # 2 skips + the forged line
    assert after["backed"] == 0                         # nothing is vouched now
    assert after["by_kind"] == {"event_chain_broken": 1, "chain_unverifiable": 3}
    # (4) and a workspace with NO approval log still counts the tamper
    ws2 = _human_skip_run(tmp_path / "R2")
    (ws2 / ".sciforge" / "APPROVAL_LOG.txt").unlink()
    lines2 = _read_events(ws2)
    with open(_events_path(ws2), "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines2) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")
    d2 = approvals.blocked_attempts(ws2)
    assert d2["blocked"] == 1 and d2["chain"] == "broken"
    assert d2["by_kind"] == {"event_chain_broken": 1}


def test_tampered_workspace_counts_without_any_kernel_run(tmp_path):
    """The strongest form: no step(), no recover(), no read — just the bytes.
    A tampered event log is counted as a blocked attempt by construction."""
    ws = _human_skip_run(tmp_path / "R1")
    lines = _read_events(ws)
    with open(_events_path(ws), "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")
    # a fresh reader over the untouched bytes — nothing else has run
    d = approvals.blocked_attempts(ws)
    assert d["present"] is True and d["blocked"] == 1
    assert d["chain_detail"] is not None
    # and the ledger aggregate agrees without anyone reading the log
    s = ledger.summarize([ledger.run_record(ws)])["blocked_self_approval"]
    assert s["attempts_total"] == 1
    assert s["unverifiable_lines"] == 2


def test_summary_splits_blocked_from_unverifiable(tmp_path):
    ws = _human_skip_run(tmp_path / "R1")
    lines = _read_events(ws)
    with open(_events_path(ws), "a", encoding="utf-8") as f:
        f.write(json.dumps({"seq": len(lines) + 1, "ts": 999.0, "phase": "3",
                            "kind": "checkpoint_cleared",
                            "payload": {"checkpoint": "idea-pick"}}) + "\n")
    approvals.Approvals(ws).log.read_text()
    s = ledger.summarize([ledger.run_record(ws)])["blocked_self_approval"]
    assert s["attempts_total"] == 1          # the tamper only — no fake forgeries
    assert s["unverifiable_lines"] == 2      # the kernel's own lines, named
    assert s["runs_with_unverifiable"] == 1
    assert s["by_kind"] == {"event_chain_broken": 1, "chain_unverifiable": 2}


def test_legitimate_human_skip_on_healthy_chain_counts_nothing(tmp_path):
    ws = _human_skip_run(tmp_path / "R1")
    approvals.Approvals(ws).log.read_text()
    d = approvals.blocked_attempts(ws)
    assert d["present"] is True and d["blocked"] == 0 and d["unverifiable"] == 0


# ---------------------------------------------------------------------------
# defect 4 — "chain broken" vs "keyed log, no key here"
# ---------------------------------------------------------------------------
def test_gate_reason_distinguishes_broken_chain_from_missing_key(tmp_path,
                                                                 monkeypatch):
    ws = tmp_path / "R1"
    (ws / ".sciforge").mkdir(parents=True)
    _write_events(ws, [
        {"seq": 1, "ts": 1.0, "phase": "1", "kind": "gates",
         "payload": {"results": [{"gate": "g1", "status": "PASS"}]}}])
    _runstate(ws)
    import sciforge.state as st

    def _broken(self):
        return {"ok": False, "legacy": False, "broken_seq": 2, "keyed": False,
                "key_level": "unkeyed", "log_keyed": False}

    def _keyless_process(self):
        # a keyed log this process cannot read: fail-closed, but a DIFFERENT
        # fact from a tampered one
        return {"ok": False, "legacy": False, "keyed": False,
                "key_level": "unkeyed", "log_keyed": True,
                "reason": "keyed log but no key material is available"}

    monkeypatch.setattr(st.EventLog, "verify_chain", _broken)
    assert ledger.run_record(ws)["events"]["gates_by_name_reason"] == \
        "event_chain_broken"
    monkeypatch.setattr(st.EventLog, "verify_chain", _keyless_process)
    ev = ledger.run_record(ws)["events"]
    assert ev["gates_by_name_reason"] == "event_key_unavailable"
    assert "gates_by_name" not in ev          # fail-closed either way


# ---------------------------------------------------------------------------
# defect 5 — a late extension must not hijack the last round's headline
# ---------------------------------------------------------------------------
def _trail(ws: Path, ts: int, child_scores=(0.8,)) -> None:
    evs = [{"seq": 1, "ts": float(ts), "kind": "probe", "ok": True}]
    for i, s in enumerate(child_scores):
        evs.append({"seq": 2 + i, "ts": float(ts + 1 + i), "kind": "expanded",
                    "parent_score": 0.4, "child_score": s, "algorithm": "puct"})
    (ws / ".sciforge").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / f"evolve_{ts}.ndjson").write_text(
        "\n".join(json.dumps(e) for e in evs) + "\n", encoding="utf-8")


def _extension(ws: Path, run_id: str, *, score, created_at) -> None:
    d = ws / ".sciforge" / "skill-extensions" / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps(
        {"run_id": run_id, "score": score,
         "held_out": {"digest": "d", "score": score, "shard": "test"},
         "created_at": created_at, "status": "MERGED"}), encoding="utf-8")


def test_late_extension_is_not_attributed_to_the_last_round(tmp_path):
    """389s after the last round finished: beyond the attribution window, so
    the extension stays unattributed instead of overwriting the round's own
    (lower-bound) headline score."""
    ts = 1_700_000_000
    _trail(tmp_path, ts)                              # trail's own best: 0.80
    _extension(tmp_path, "evo_late", score=0.99, created_at=ts + 2 + 389)
    rows = ledger.evolution_rounds(tmp_path)
    assert rows[0]["extension_match"] == "none"
    assert rows[0]["best_score"] == 0.8               # the trail's number
    assert rows[0]["best_score_source"] == "ndjson_max_child"
    g = ledger.evolution_gains(tmp_path)
    assert g["summary"]["latest_best_score"] == 0.8   # not 0.99
    assert g["unmatched_extensions"] == 1
    assert "extensions_without_trail" in g["unverified"]


def test_prompt_extension_still_matches(tmp_path):
    """The normal case is untouched: an extension written right after its
    round (the real gap is milliseconds) still matches by time window."""
    ts = 1_700_000_000
    _trail(tmp_path, ts)
    _extension(tmp_path, "evo_1", score=0.9, created_at=ts + 2 + 0.5)
    rows = ledger.evolution_rounds(tmp_path)
    assert rows[0]["extension_match"] == "time_window"
    assert rows[0]["best_score"] == 0.9
    assert ledger.evolution_gains(tmp_path)["summary"]["latest_best_score"] == 0.9


def test_lag_cap_also_guards_middle_rounds(tmp_path):
    """A foreign extension landing between two rounds attaches to NEITHER."""
    t1, t2 = 1_700_000_000, 1_700_001_000
    _trail(tmp_path, t1)
    _trail(tmp_path, t2)
    _extension(tmp_path, "evo_1", score=0.7, created_at=t1 + 2)
    _extension(tmp_path, "evo_2", score=0.7, created_at=t2 + 2)
    _extension(tmp_path, "evo_foreign", score=0.99, created_at=t2 - 400)
    rows = ledger.evolution_rounds(tmp_path)
    assert [r["extension_run_id"] for r in rows] == ["evo_1", "evo_2"]
    g = ledger.evolution_gains(tmp_path)
    assert g["unmatched_extensions"] == 1
    assert g["summary"]["latest_best_score"] == 0.7
