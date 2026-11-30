"""Regression tests for real-campaign field defects (F1, F2, F3, A15, A16) and standard skill hardening."""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "kernel"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import skills_tool  # noqa: E402
from sciforge import approvals, bundle, cli  # noqa: E402
from sciforge.pipeline import Kernel, Verdict, _first_json  # noqa: E402


# ---------------------------------------------------------------------------
# A15: String-literal-aware envelope scan + direct JSON verdict parse
# ---------------------------------------------------------------------------

def test_a15_first_json_and_parse_verdict_survive_unbalanced_braces_in_prose():
    # Simulated claude -p --output-format json envelope with leading noise and
    # unbalanced "{" inside escaped prose before a clean final verdict JSON.
    inner_verdict = json.dumps({
        "verdict": "PASS",
        "artifacts": [".sciforge/refine-logs/IDEA_CANDIDATES.md"],
        "notes": "ideation {unbalanced brace inside prose",
    })
    envelope = json.dumps({
        "type": "result",
        "result": inner_verdict,
        "total_cost_usd": 16.13,
    })
    raw = '{"model":"sonnet","query_source":"sdk"}\n' + envelope + "\n"
    extracted = _first_json(raw)
    data = json.loads(extracted)
    assert data["total_cost_usd"] == pytest.approx(16.13)
    v = Kernel._parse_verdict_json(data["result"])
    assert v.v == "PASS"
    assert v.artifacts == [".sciforge/refine-logs/IDEA_CANDIDATES.md"]


# ---------------------------------------------------------------------------
# F1: Dual-channel verdict_out.json, out.json archiving, 402/429 classification
# ---------------------------------------------------------------------------

def test_f1_dual_channel_verdict_out_rescues_c1_prose_and_archives_out_json(tmp_path: Path, monkeypatch):
    ws = tmp_path / "f1"
    k = Kernel(ws)
    k.start("F1-01", "Verify dual channel", effort="lite", host="claude", human_skip=True)
    hostdir = ws / ".sciforge" / "host"
    hostdir.mkdir(parents=True, exist_ok=True)

    # Seed an existing 1a.out.json to prove re-dispatch archives instead of truncating
    outfile = hostdir / "1a.out.json"
    outfile.write_text('{"prior": "attempt"}', encoding="utf-8")
    # Seed a stale verdict_out file that must be unlinked on fresh dispatch
    vout = k._verdict_out_path("1a")
    vout.write_text('{"verdict": "FAIL"}', encoding="utf-8")

    class _FakeProc:
        pid = 999999

    monkeypatch.setattr(shutil, "which", lambda _cmd: "/usr/bin/true")
    monkeypatch.setattr("sciforge.pipeline.subprocess.Popen", lambda *a, **kw: _FakeProc())

    ph = k.graph.phases["1a"]
    ph["_host"] = "claude"
    bpath = bundle.build(ws, ph, k.budget)
    v_disp = k._dispatch_host_bg("1a", ph, bpath)
    assert v_disp.v == "BLOCKED" and v_disp.reason_code == "await_host:1a"
    assert not vout.exists()
    archived = list((hostdir / "archive").glob("1a.out.*.json"))
    assert len(archived) == 1
    assert archived[0].read_text(encoding="utf-8") == '{"prior": "attempt"}'

    # Now simulate child exit: out.json has C1 prose-only (no JSON verdict),
    # while verdict_out.json has the valid verdict.
    monkeypatch.setattr("sciforge.pipeline._child_alive", lambda _pid: False)
    outfile.write_text(json.dumps({
        "type": "result",
        "result": "最终消息已按返回契约单独输出为 JSON verdict 对象。",
        "total_cost_usd": 4.75,
    }), encoding="utf-8")
    vout.write_text(json.dumps({"verdict": "PASS", "artifacts": [], "notes": "rescued"}), encoding="utf-8")

    v_coll = k._dispatch_host_bg("1a", ph, bpath)
    assert v_coll.v == "PASS"
    assert v_coll.cost_usd == pytest.approx(4.75)
    assert not vout.exists()


def test_f1_classify_host_errors():
    assert Kernel._classify_host_error("API Error: 402 you have no left credit") == "host_api_402"
    assert Kernel._classify_host_error("HTTP 429 Too Many Requests / rate limit") == "host_api_429"
    assert Kernel._classify_host_error("Prose only summary without braces") == "host_output_protocol"


# ---------------------------------------------------------------------------
# F3: Budget accrual accumulates per_phase and charges ERROR / loopback paths
# ---------------------------------------------------------------------------

def test_f3_accrue_accumulates_per_phase_and_step_charges_error_and_loopback(tmp_path: Path):
    ws = tmp_path / "f3"
    k = Kernel(ws)
    k.start("F3-01", "Verify budget accrual", effort="lite", host="mock", human_skip=True)

    # Direct per_phase accumulation across repeated visits (stay under $10 lite cap)
    approvals.accrue(ws, phase="2.5", cost_usd=2.0, duration_s=5.0)
    b = approvals.accrue(ws, phase="2.5", cost_usd=2.5, duration_s=2.5)
    assert b["api_cost_usd"] == pytest.approx(4.5)
    assert b["per_phase"]["2.5"]["cost_usd"] == pytest.approx(4.5)
    assert b["per_phase"]["2.5"]["duration_s"] == pytest.approx(7.5)
    assert b["per_phase"]["2.5"]["attempts"] == 2

    # Advance to phase 2.5 via step(), simulate an L1 loopback with cost_usd=3.0,
    # and verify it is accrued AND not double-charged (total $7.5 < $10).
    k.rs.update(phase="2.5")
    k.rs.write()
    hostdir = ws / ".sciforge" / "host"
    hostdir.mkdir(parents=True, exist_ok=True)
    (hostdir / "mock_script.json").write_text(json.dumps({
        "2.5": {"verdict": "FAIL", "cost_usd": 3.0, "notes": "weakened"},
    }), encoding="utf-8")
    r_lb = k.step()
    assert r_lb["status"] == "loopback" and r_lb["id"] == "L1"
    b_after_lb = json.loads((ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json").read_text())
    assert b_after_lb["api_cost_usd"] == pytest.approx(7.5)
    assert b_after_lb["per_phase"]["2.5"]["attempts"] == 3

    # On ERROR that crosses lite limit ($10 -> 7.5 + 3.5 = 11.0 >= 10), step()
    # accrues the ERROR cost AND enforces budget_exhausted_api_cost.
    (hostdir / "mock_script.json").write_text(json.dumps({
        "2": {"verdict": "ERROR", "cost_usd": 3.5, "reason_code": "host_output_protocol"},
    }), encoding="utf-8")
    r_err = k.step()
    assert r_err["status"] == "blocked"
    assert r_err["reason_code"] == "budget_exhausted_api_cost"
    b_after_err = json.loads((ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json").read_text())
    assert b_after_err["api_cost_usd"] == pytest.approx(11.0)

    # Normal PASS commit_boundary via step() accrues exactly once (no double count)
    ws2 = tmp_path / "f3_pass"
    k2 = Kernel(ws2)
    k2.start("F3-02", "Verify single accrual on PASS", effort="lite", host="mock", human_skip=True)
    (ws2 / ".sciforge" / "host").mkdir(parents=True, exist_ok=True)
    (ws2 / ".sciforge" / "host" / "mock_script.json").write_text(json.dumps({
        "1a": {"verdict": "PASS", "cost_usd": 2.5},
    }), encoding="utf-8")
    k2.rs.update(phase="1a")
    k2.rs.write()
    assert k2.step()["status"] == "advanced"
    b2 = json.loads((ws2 / ".sciforge" / "verdicts" / "RUN_BUDGET.json").read_text())
    assert b2["api_cost_usd"] == pytest.approx(2.5)
    assert b2["per_phase"]["1a"]["attempts"] == 1


# ---------------------------------------------------------------------------
# A16: run() polls don't burn max_steps; resume --max-steps & paused_blocked exit 1
# ---------------------------------------------------------------------------

def test_a16_run_polls_do_not_consume_max_steps_and_resume_blocked_exits_nonzero(tmp_path: Path, monkeypatch):
    ws = tmp_path / "a16"
    k = Kernel(ws)
    k.start("A16-01", "Verify poll budget", effort="lite", host="manual", human_skip=True)

    calls = {"n": 0}

    def _fake_step():
        calls["n"] += 1
        if calls["n"] <= 5:
            return {"status": "halted", "phase": "1a", "reason": "await_host:1a"}
        if calls["n"] == 6:
            return {"status": "advanced", "from": "1a", "to": "1b"}
        return {"status": "done", "phase": "16"}

    monkeypatch.setattr(k, "step", _fake_step)
    res = k.run(max_steps=2, max_polls=10)
    assert res["status"] == "done"
    assert calls["n"] == 7

    # paused_blocked workspace: resume CLI must exit 1 and emit resume_blocked (not resumed)
    ws_blk = tmp_path / "a16_blk"
    kb = Kernel(ws_blk)
    kb.start("A16-02", "Verify paused_blocked resume", effort="lite", host="manual", human_skip=True)
    kb.rs.status = "paused_blocked"
    kb.rs.update(reason_code="host_output_protocol")
    kb.rs.write()
    from sciforge.state import release_lock
    release_lock(ws_blk)

    rc = cli.main(["resume", "--workspace", str(ws_blk), "--loop", "--max-steps", "5"])
    assert rc == 1
    events = Kernel(ws_blk).log.replay()
    assert any(e["kind"] == "resume_blocked" for e in events)
    assert not any(e["kind"] == "resumed" for e in events)


# ---------------------------------------------------------------------------
# F2: Phase 2.5 SURVIVE caveat WARN does not fire L1; WEAKENED still fires L1
# ---------------------------------------------------------------------------

def test_f2_phase_2_5_survive_warn_skips_l1_while_weakened_fires(tmp_path: Path):
    ws = tmp_path / "f2"
    k = Kernel(ws)
    k.start("F2-01", "Verify L1 gating", effort="lite", host="mock", human_skip=True)
    rl = ws / ".sciforge" / "refine-logs"
    rl.mkdir(parents=True, exist_ok=True)

    # SURVIVE with caveat WARN -> skip L1
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps({
        "overall_outcome": "SURVIVE",
        "survivors_count": 1,
    }), encoding="utf-8")
    d_surv = k.apply_loopbacks("2.5", Verdict("WARN", notes="survives with caveat"))
    assert d_surv["action"] == "none"
    assert any(e["kind"] == "l1_skipped_survive_caveat" for e in k.log.replay())

    # WEAKENED -> still fires L1
    (rl / "FALSIFICATION_RECORD.json").write_text(json.dumps({
        "overall_outcome": "WEAKENED",
        "survivors_count": 0,
    }), encoding="utf-8")
    d_weak = k.apply_loopbacks("2.5", Verdict("WARN", notes="needs re-expression"))
    assert d_weak["action"] == "loopback" and d_weak["id"] == "L1" and d_weak["target"] == "2"


# ---------------------------------------------------------------------------
# Bundle & Standard Skills checks
# ---------------------------------------------------------------------------

def test_bundle_includes_workspace_boundary_and_dual_channel_and_skills_pass(tmp_path: Path):
    ws = tmp_path / "bnd"
    k = Kernel(ws)
    k.start("BND-01", "Verify bundle contract", effort="lite", host="claude", human_skip=True)
    bpath = bundle.build(ws, k.graph.phases["1a"], k.budget)
    btxt = bpath.read_text(encoding="utf-8")
    assert ".sciforge/host/phase_1a.verdict_out.json" in btxt
    assert f"strictly under {ws}" in btxt

    ok, msgs = skills_tool.check_skills(REPO_ROOT)
    assert ok, msgs
