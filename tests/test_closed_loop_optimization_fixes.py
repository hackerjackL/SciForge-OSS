"""Regression tests for closed-loop, optimization-chain, and standard-skill fixes."""
from __future__ import annotations

import hashlib
import json
import random
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"

if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10", allow_module_level=True)

sys.path.insert(0, str(REPO_ROOT / "kernel"))
sys.path.insert(0, str(SCRIPTS))

import gate_all  # noqa: E402
import skills_tool  # noqa: E402
from sciforge import daemon as daemon_mod  # noqa: E402
from sciforge import evolve as evolve_mod  # noqa: E402
from sciforge import evolve_cli, gates, golden, rep  # noqa: E402
from sciforge.approvals import Approvals  # noqa: E402
from sciforge.evolve import EvolutionRun, GateDomain, MapElites, PUCT, Patch, probe  # noqa: E402
from sciforge.pipeline import Kernel, PhaseGraph, Verdict  # noqa: E402
from sciforge.state import EventChainError, EventLog, sha256_file  # noqa: E402


class _HostMode:
    host_mode = True


def _install_mock(ws: Path, script: dict) -> None:
    d = ws / ".sciforge" / "host"
    d.mkdir(parents=True, exist_ok=True)
    (d / "mock_script.json").write_text(json.dumps(script, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Closed-loop enforcement: kill_checkpoint, L5, L9_BA, L3, L12
# ---------------------------------------------------------------------------

def test_kill_checkpoint_enforced_by_default_and_resumes_without_double_spend(tmp_path: Path):
    ws = tmp_path / "kill-ck"
    k = Kernel(ws)
    k.start("KC1", "test kill checkpoint", "lite", host="mock", human_skip=False)
    k._providers = _HostMode()
    # Compile REP at phase 1 and advance to phase 14
    k.rs.update(phase="1")
    k.rs.write()
    assert k.step()["status"] == "advanced"
    k.rs.update(phase="14")
    k.rs.write()

    v = ws / ".sciforge" / "verdicts"
    v.mkdir(parents=True, exist_ok=True)
    (v / "KILL_ARGUMENT.json").write_text(json.dumps({
        "verdict": "FAIL",
        "details": {"counts": {"still_unresolved": 1}},
    }), encoding="utf-8")
    _install_mock(ws, {"14": {"verdict": "PASS"}})

    # First step fires L11 (BA kill_path=True) and pauses at kill-confirmation
    r1 = k.step()
    assert r1["status"] == "blocked_checkpoint"
    assert r1["pending"] == ["kill-confirmation"]
    assert k.rs.data["current_phase"] == "14"
    budget_after_pause = json.loads((v / "RUN_BUDGET.json").read_text())
    assert budget_after_pause["ba_rounds_used"] == 1

    # Human approves kill-confirmation; next step rewinds to Phase 2 WITHOUT spending a 2nd BA round
    k.appr.decide("kill-confirmation", True, "human@cli", k.rs, "confirmed kill")
    r2 = Kernel(ws).step()
    assert r2["status"] == "loopback" and r2["id"] == "L11" and r2["to"] == "2"
    budget_after_resume = json.loads((v / "RUN_BUDGET.json").read_text())
    assert budget_after_resume["ba_rounds_used"] == 1


def test_l5_pivot_exhaustion_reaches_shared_ba_kill_and_explicit_kill(tmp_path: Path):
    ws = tmp_path / "l5-kill"
    k = Kernel(ws)
    k.start("L5T", "test l5", "lite", host="mock", human_skip=True)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()

    # Rounds 1 and 2 pivot to phase 5 (pivot_count_max=2)
    for rnd in (1, 2):
        res = k.apply_loopbacks("6b", Verdict("FAIL", notes="toy fail"))
        assert res["action"] == "loopback" and res["target"] == "5", (rnd, res)
    # Round 3: pivot exhausted -> must transition to shared BA KILL (phase 2)
    res3 = k.apply_loopbacks("6b", Verdict("FAIL", notes="3rd fail"))
    assert res3["action"] == "loopback" and res3["target"] == "2"
    assert res3.get("kill_path") is True
    budget = json.loads((ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json").read_text())
    assert budget["ba_rounds_used"] == 1


def test_l9_ba_fallback_triggers_after_three_l9_rounds(tmp_path: Path):
    ws = tmp_path / "l9-ba"
    k = Kernel(ws)
    k.start("L9T", "test l9", "lite", host="mock", human_skip=True)
    k.rs.update(phase="1")
    k.rs.write()
    k.step()

    for _ in range(3):
        r = k.apply_loopbacks("8", Verdict("FAIL", notes="fatal proof gap"))
        assert r["action"] == "loopback" and r["id"] == "L9" and r["target"] == "6"

    # 4th failure at phase 8 activates L9_BA -> phase 2 via shared BA pool
    r_ba = k.apply_loopbacks("8", Verdict("FAIL", notes="persistent fatal"))
    assert r_ba["action"] == "loopback" and r_ba["id"] == "L9_BA" and r_ba["target"] == "2"
    assert r_ba.get("kill_path") is True


def test_l3_on_phase_3_and_l12_bounded():
    g = PhaseGraph()
    assert "loopback" not in g.phases["2"]
    assert g.phases["3"]["loopback"]["id"] == "L3"
    assert g.phases["3"]["loopback"]["target"] == "3"
    assert g.phases["13"]["loopback"]["id"] == "L12"
    assert g.phases["13"]["loopback"]["budget"] > 0


# ---------------------------------------------------------------------------
# 2. Security, fail-closed gates, event log, approvals, daemon
# ---------------------------------------------------------------------------

def test_inv_g1_and_discipline_resist_runstate_and_file_tampering(tmp_path: Path):
    ws = tmp_path / "sec"
    k = Kernel(ws)
    k.start("SEC1", "anchor test", "lite", host="manual", discipline="strict")

    # Tampering RUNSTATE flags.discipline must not override run_started's strict tier
    k.rs.data["flags"]["discipline"] = "lean"
    k.rs.write()
    assert gates.discipline(ws) == "strict"
    assert gate_all._discipline(ws) == "strict"

    # Tampering BOTH PROBLEM.md AND PROBLEM_HASH.txt AND RUNSTATE.problem_hash still fails INV-G1
    (ws / "PROBLEM.md").write_text("tampered question\n", encoding="utf-8")
    new_h = sha256_file(ws / "PROBLEM.md")
    (ws / ".sciforge" / "verdicts" / "PROBLEM_HASH.txt").write_text(new_h + "\n", encoding="utf-8")
    k.rs.data["problem_hash"] = new_h
    k.rs.write()

    assert gates.check(ws, {"check": "hash_match", "path": ".sciforge/verdicts/PROBLEM_HASH.txt"}, "9")["status"] == "FAIL"
    assert k._invariant_check().v == "FAIL"


def test_eventlog_refuses_append_on_broken_chain_and_detects_late_mutation(tmp_path: Path):
    log = EventLog(tmp_path / "ev")
    for i in range(60):  # push log well past 4096 bytes
        log.emit("1", "note", {"i": i, "pad": "x" * 100})
    raw = log.path.read_text(encoding="utf-8").splitlines()
    assert log.path.stat().st_size > 4096
    # Corrupt the last event (past byte 4096) in-place with equal-length replacement
    last_line = raw[-1].replace('"i": 59', '"i": 99')
    raw[-1] = last_line
    log.path.write_text("\n".join(raw) + "\n", encoding="utf-8")

    # Long-lived instance detects in-place edit past byte 4096 and refuses to append
    with pytest.raises(EventChainError):
        log.emit("2", "after_tamper", {})


def test_eventlog_detects_deep_mutation_outside_the_tail_block(tmp_path: Path):
    """An in-place edit deep in the log is still caught — just not instantly.

    The tail block is re-digested on every sync, which is what makes an edit to
    the most recent event fire on the very next append. An edit further back is
    caught by the full re-digest, which runs once the log has grown by
    `_VERIFY_STRIDE` bytes. This asserts the deeper path really fires, so the
    rate limit cannot silently become "never check".
    """
    from sciforge import state as state_mod

    log = EventLog(tmp_path / "ev")
    for i in range(40):
        log.emit("1", "note", {"i": i, "pad": "x" * 100})
    raw = log.path.read_text(encoding="utf-8").splitlines()
    assert log.path.stat().st_size > state_mod._TAIL_BLOCK
    # Corrupt event 2 — far enough back to sit outside the always-checked tail.
    assert '"i": 1' in raw[1]
    raw[1] = raw[1].replace('"i": 1', '"i": 9')
    assert '"i": 9' in raw[1] and '"i": 1' not in raw[1]
    log.path.write_text("\n".join(raw) + "\n", encoding="utf-8")

    # Not yet: the tail block is unchanged and neither bound has tripped, so
    # the very next append still succeeds.
    log.emit("2", "still_clean", {})

    # Once the sync bound trips, the full re-digest must see the edit. Exactly
    # where in this loop it fires is an implementation detail; that it fires at
    # all is the property under test.
    detected = False
    try:
        for i in range(state_mod._VERIFY_EVERY_SYNCS + 8):
            log.emit("3", "grow", {"i": i, "pad": "y" * 400})
    except EventChainError:
        detected = True
    assert detected, "a deep in-place edit must be caught once the bound trips"
    # Once broken it stays broken.
    with pytest.raises(EventChainError):
        log.emit("4", "after_deep_tamper", {})


def test_eventlog_prefix_fingerprint_reads_each_byte_once(tmp_path: Path):
    """The tamper tripwire must not re-read the bytes it already digested.

    Recomputing the prefix digest from scratch on every emit made emit()
    quadratic (measured: 20k events, 46s vs 1.8s). The hasher is forward-only,
    so the total bytes read to maintain the fingerprint over a run is bounded
    by the log size plus the periodic full re-digests — not by log size times
    the number of events.
    """
    from sciforge import state as state_mod

    log = EventLog(tmp_path / "ev")
    for i in range(30):
        log.emit("1", "warmup", {"i": i, "pad": "x" * 100})

    reads: list[int] = []
    real_read_span = log._read_span

    def counting_read_span(start: int, end: int):
        raw = real_read_span(start, end)
        if raw is not None:
            reads.append(len(raw))
        return raw

    log._read_span = counting_read_span  # type: ignore[method-assign]
    events, per_event_bytes = 200, 400
    for i in range(events):
        log.emit("2", "grow", {"i": i, "pad": "z" * per_event_bytes})

    grown = log.path.stat().st_size
    # Each byte is absorbed once (<= log size), the tail block is re-digested
    # every sync (events * _TAIL_BLOCK), and the full re-digest runs a handful
    # of times. A quadratic implementation reads ~events * log size here.
    assert sum(reads) < grown + events * state_mod._TAIL_BLOCK + 4 * grown
    assert sum(reads) < events * grown


def test_allowlist_marker_gates_reject_empty_warn_pending(tmp_path: Path):
    vd = tmp_path / ".sciforge" / "verdicts"
    vd.mkdir(parents=True)
    for bad_doc in ({}, {"verdict": "WARN"}, {"verdict": "PENDING"}):
        (vd / "QUALITY_GATE.json").write_text(json.dumps(bad_doc), encoding="utf-8")
        (vd / "CITATION_AUDIT.json").write_text(json.dumps(bad_doc), encoding="utf-8")
        (vd / "PAPER_COMPILE.json").write_text(json.dumps(bad_doc), encoding="utf-8")
        assert gates.check(tmp_path, {"check": "command", "cmd": "quality_gate"}, "12")["status"] == "FAIL"
        assert gates.check(tmp_path, {"check": "command", "cmd": "citation_audit"}, "15")["status"] == "FAIL"
        assert gates.check(tmp_path, {"check": "command", "cmd": "compile_audit"}, "13")["status"] == "FAIL"
        assert gate_all.gate_quality_gate(tmp_path, None)["status"] == "FAIL"
        assert gate_all.gate_citation_audit(tmp_path, None)["status"] == "FAIL"
        assert gate_all.gate_compile_audit(tmp_path, None)["status"] == "FAIL"


def test_approvals_decide_leaves_no_unbacked_line_on_event_chain_error(tmp_path: Path, monkeypatch):
    ws = tmp_path / "appr-atomic"
    monkeypatch.setenv("SCIFORGE_EVENT_KEY", "secret-key-1")
    k = Kernel(ws)
    k.start("AP1", "atomic approval", "lite", host="manual")
    k.appr.request("idea-pick", "3", {"digest": "x"}, k.rs)

    # Clear env key so _emit_cleared raises EventChainError
    monkeypatch.delenv("SCIFORGE_EVENT_KEY")
    with pytest.raises(EventChainError):
        k.appr.decide("idea-pick", True, "human", k.rs)
    assert not k.appr.log.exists() or "decision=APPROVE" not in k.appr.log.path.read_text(errors="replace")


def test_daemon_polls_await_host_until_completion(tmp_path: Path, monkeypatch):
    d = daemon_mod.Daemon(tmp_path / "runs", token="tok", poll_interval=0.01)
    d.store.enqueue("H1", "bg host job")
    item = d.store.claim("w0", 60)

    class AsyncKernel:
        calls = 0

        def __init__(self, ws):
            pass

        def start(self, *a, **kw):
            pass

        def step(self):
            AsyncKernel.calls += 1
            if AsyncKernel.calls < 3:
                return {"status": "halted", "phase": "1a", "reason": "await_host:12345"}
            return {"status": "done", "phase": "16"}

    monkeypatch.setattr(daemon_mod, "Kernel", AsyncKernel)
    out = d.run_one(item, "w0")
    assert out["state"] == daemon_mod.DONE
    assert AsyncKernel.calls == 3


# ---------------------------------------------------------------------------
# 3. Optimization chain: evolve, probe, golden held-out, review_gate
# ---------------------------------------------------------------------------

def test_evolve_probe_empty_seed_best_puct_negative_and_mapelites_island(tmp_path: Path):
    # Empty seed must not raise IndexError; real disk apply/revert flips score on corrupt
    ws = tmp_path / "repo"
    (ws / "skills" / "demo").mkdir(parents=True)
    (ws / "skills" / "demo" / "SKILL.md").write_text("---\nname: demo\ndescription: \"ok\"\n---\nhello\n")

    class DiskDomain:
        name = "disk"

        def score(self, patch, *, shard=None):
            txt = (ws / "skills" / "demo" / "SKILL.md").read_text()
            return {"score": 0.1 if "###CORRUPT###" in txt else 0.8}

    def _apply(root, p):
        ops = p.get("ops") or []
        if not ops:
            return {"ok": False, "applied": [], "rejected": []}
        applied = []
        for op in ops:
            f = root / op["path"]
            f.write_text(f.read_text().replace(op["old"], op["new"], 1))
            applied.append(op["path"])
        return {"ok": True, "applied": applied, "rejected": []}

    def _revert(root, applied):
        for rel in applied:
            (root / rel).write_text("---\nname: demo\ndescription: \"ok\"\n---\nhello\n")

    pr = probe(DiskDomain(), Patch({"ops": []}), random.Random(1),
               ws=ws, apply_fn=_apply, revert_fn=_revert)
    assert pr["discriminates"] is True and pr["ok"] is True

    # EvolutionRun._best() on empty scored returns (-1.0, None)
    er = EvolutionRun(ws, DiskDomain(), lambda p, i: p, budget=0)
    assert er._best() == (-1.0, None)

    # PUCT.backprop preserves negative score
    puct = PUCT(DiskDomain())
    puct.expand(-1, Patch({"ops": []}))
    puct.backprop(0, -0.5)
    assert puct.nodes[0]["score"] == -0.5
    assert puct.nodes[0]["q"] == -0.5

    # MapElites.insert(..., island=None) uses island 0
    me = MapElites(DiskDomain(), islands=3)
    me.insert(Patch({"ops": []}), 0.5)
    assert me.archive[-1]["island"] == 0


def test_golden_checks_use_scratch_and_detect_mutated_test_shard_skill(tmp_path: Path):
    scratch = tmp_path / "scratch"
    shutil.copytree(REPO_ROOT / "skills", scratch / "skills")
    checks = evolve_cli._golden_checks(scratch, fast=False)
    ci_checks = [c for c in checks if c["id"] in ("ci_scratch", "ci_check")]
    assert len(ci_checks) == 1  # no duplicate ci_check + ci_scratch

    # Corrupt an experiment-first skill on the scratch checkout -> test-shard comp case detects it
    target = scratch / "skills" / "support" / "experiment-execution" / "SKILL.md"
    target.write_text("###CORRUPT###\n" + target.read_text(), encoding="utf-8")
    comp_test = next(g for g in golden.golden_cases("test") if g["verification_type"] == "computational")
    res = golden.route_case(comp_test, root=scratch)
    assert res["passed"] is False
    assert any("corrupt marker" in p for p in res["skill_problems"]), res["skill_problems"]


def test_phase14_review_gate_enforces_blindspot_cap_and_rebuttal_completion(tmp_path: Path):
    ws = tmp_path / "rev"
    v = ws / ".sciforge" / "verdicts"
    aud = ws / ".sciforge" / "audits"
    v.mkdir(parents=True)
    aud.mkdir(parents=True)

    # Raw score 8.5, but fatal unresolved blindspot caps effective_score at 5.0 -> FAIL
    (v / "REVIEW_STATE.json").write_text(json.dumps({"last_score": 8.5}), encoding="utf-8")
    (v / "BLINDSPOT_CHECK.json").write_text(json.dumps({"fatal_unresolved": 1}), encoding="utf-8")
    r1 = gates.check(ws, {"check": "command", "cmd": "review_gate"}, "14")
    assert r1["status"] == "FAIL" and r1["effective_score"] == 5.0
    assert gate_all.gate_review_gate(ws, None)["status"] == "FAIL"

    # Clear blindspot, set PENDING_REBUTTAL with seed-only REBUTTAL_PLAN.json -> FAIL
    (v / "BLINDSPOT_CHECK.json").write_text(json.dumps({"fatal_unresolved": 0}), encoding="utf-8")
    (v / "REVIEW_STATE.json").write_text(json.dumps({
        "last_score": 7.0,
        "rebuttal_required": True,
        "meta_review": {"decision": "PENDING_REBUTTAL"},
    }), encoding="utf-8")
    (aud / "REBUTTAL_PLAN.json").write_text(json.dumps({
        "round": 1, "tasks": [{"id": "R1T1", "kind": "experiment"}]
    }), encoding="utf-8")
    r2 = gates.check(ws, {"check": "command", "cmd": "review_gate"}, "14")
    assert r2["status"] == "FAIL"
    assert gate_all.gate_review_gate(ws, None)["status"] == "FAIL"

    # Complete rebuttal tasks -> PASS
    (aud / "REBUTTAL_PLAN.json").write_text(json.dumps({
        "round": 1, "status": "completed",
        "tasks": [{"id": "R1T1", "status": "completed"}]
    }), encoding="utf-8")
    r3 = gates.check(ws, {"check": "command", "cmd": "review_gate"}, "14")
    assert r3["status"] == "PASS"
    assert gate_all.gate_review_gate(ws, None)["status"] == "PASS"


# ---------------------------------------------------------------------------
# 4. Standard Skills: export scoping, templates, scripts, YAML blocks, copy sync
# ---------------------------------------------------------------------------

def test_standard_skills_export_non_explosive_and_vendors_templates_and_scripts(tmp_path: Path):
    # Leaf skill does not transitively pull all 28 skills
    leaf_rep = skills_tool.export_skills(
        REPO_ROOT, tmp_path / "exp", skill_names=["invariant-check"], profile="agentskills"
    )
    assert leaf_rep["ok"], leaf_rep["errors"]
    assert len(leaf_rep["skills"][0]["references"]) < 15

    # paper-writing includes templates/default/{main.tex,math_commands.tex}
    pw_rep = skills_tool.export_skills(
        REPO_ROOT, tmp_path / "exp", skill_names=["paper-writing"], profile="agentskills"
    )
    assert pw_rep["ok"], pw_rep["errors"]
    pw_dir = Path(pw_rep["skills"][0]["path"])
    assert (pw_dir / "templates" / "default" / "main.tex").is_file()
    assert (pw_dir / "templates" / "default" / "math_commands.tex").is_file()

    # unified-plotting includes scripts/plotting/render_figure.py & sciforge_style.py
    up_rep = skills_tool.export_skills(
        REPO_ROOT, tmp_path / "exp", skill_names=["unified-plotting"], profile="agentskills"
    )
    assert up_rep["ok"], up_rep["errors"]
    up_dir = Path(up_rep["skills"][0]["path"])
    assert (up_dir / "scripts" / "plotting" / "render_figure.py").is_file()
    assert (up_dir / "scripts" / "plotting" / "sciforge_style.py").is_file()

    # Broken image link caught by verify_exported_skill
    (up_dir / "SKILL.md").write_text(
        (up_dir / "SKILL.md").read_text(encoding="utf-8") + "\n![bad](missing.png)\n",
        encoding="utf-8",
    )
    assert any("missing.png" in e for e in skills_tool.verify_exported_skill(up_dir))


def test_parse_frontmatter_block_scalars_and_copy_sync(tmp_path: Path):
    fm, body, errs = skills_tool.parse_frontmatter(
        "---\nname: demo-skill\ndescription: >\n  Line one\n  line two.\n---\n# Body\n"
    )
    assert not errs and fm["description"] == "Line one line two." and "# Body" in body

    (tmp_path / "package.json").write_text('{"version": "1.8.1"}', encoding="utf-8")
    (tmp_path / "SKILL.md").write_text(
        '---\nname: root-demo\ndescription: "Root"\nmetadata:\n  version: "1.8.1"\n---\n# Root\n',
        encoding="utf-8",
    )
    sub = tmp_path / "skills" / "support" / "demo-skill"
    sub.mkdir(parents=True)
    (sub / "SKILL.md").write_text(
        '---\nname: demo-skill\ndescription: "Sub"\nmetadata:\n  version: "1.8.1"\n---\n# Sub\n',
        encoding="utf-8",
    )
    skills_tool.sync_discovery(tmp_path, mode="copy")
    ok, msgs = skills_tool.check_skills(tmp_path)
    assert ok, msgs
