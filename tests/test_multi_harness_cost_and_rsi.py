"""Regression tests for multi-harness dispatch, cost controls, litcache wiring, and RSI signals."""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
KERNEL = REPO_ROOT / "kernel"

for p in (str(SCRIPTS), str(KERNEL)):
    if p not in sys.path:
        sys.path.insert(0, p)

import doi_gate  # noqa: E402
import skills_tool  # noqa: E402
from sciforge import dispatch, litcache, propose, providers as providers_mod, review  # noqa: E402


# ---------------- 1. Multi-harness dispatch & discovery ----------------

def test_multi_harness_dispatch_builds_valid_commands(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    vout = ws / ".sciforge" / "host" / "phase_2.verdict_out.json"
    bundle = ws / ".sciforge" / "refine-logs" / "phase_2.bundle.md"

    cmd_claude, bin_c = dispatch.build_host_cmd(
        "2", {"_host": "claude", "model_tier": "balanced"}, "hello", ws,
        env={"SCIFORGE_HOST_MODEL_BALANCED": "claude-sonnet-4-6"},
        bundle=bundle, verdict_out=vout,
    )
    assert bin_c == "claude"
    assert "--model" in cmd_claude and "claude-sonnet-4-6" in cmd_claude

    cmd_codex, bin_x = dispatch.build_host_cmd(
        "2", {"_host": "codex", "model_tier": "frontier"}, "hello", ws,
        env={"SCIFORGE_HOST_MODEL_FRONTIER": "o3"},
        bundle=bundle, verdict_out=vout,
    )
    assert bin_x == "codex"
    assert cmd_codex[:4] == ["codex", "exec", "-C", str(ws)]
    assert "--full-auto" in cmd_codex
    assert "-m" in cmd_codex and "o3" in cmd_codex
    assert "-o" in cmd_codex and str(vout) in cmd_codex
    assert cmd_codex[-1] == "hello"

    cmd_ag, bin_ag = dispatch.build_host_cmd(
        "2", {"_host": "antigravity", "model_tier": "fast"}, "hello", ws,
        env={"SCIFORGE_HOST_MODEL_FAST": "gemini-2.5-flash"},
        bundle=bundle, verdict_out=vout,
    )
    assert bin_ag == "antigravity"
    assert "--workspace" in cmd_ag and "--output" in cmd_ag and "--model" in cmd_ag

    cmd_ds, bin_ds = dispatch.build_host_cmd(
        "2", {"_host": "deepseek"}, "hello", ws, env={},
        bundle=bundle, verdict_out=vout,
    )
    assert bin_ds == "deepseek"
    assert cmd_ds[:2] == ["deepseek", "run"]

    cmd_h, bin_h = dispatch.build_host_cmd(
        "2", {"_host": "harness", "model_tier": "fast"}, "run phase", ws,
        env={
            "SCIFORGE_HOST_CMD": "my-agent exec --ws {ws} --bundle {bundle} --out {verdict_out} --model {model} -- {prompt}",
            "SCIFORGE_HOST_MODEL_FAST": "deepseek-chat",
        },
        bundle=bundle, verdict_out=vout,
    )
    assert bin_h == "my-agent"
    assert str(ws) in cmd_h
    assert str(bundle) in cmd_h
    assert str(vout) in cmd_h
    assert "deepseek-chat" in cmd_h
    assert cmd_h[-1] == "run phase"


def test_discovery_includes_claude_agents_atomcode_and_no_vendor_lock():
    ok, msgs = skills_tool.check_skills(REPO_ROOT)
    assert ok, "\n".join(msgs)
    for d in (".agents/skills", ".claude/skills", ".atomcode/skills"):
        assert any(d in m for m in msgs), msgs
        assert (REPO_ROOT / d / "auto-pipeline" / "SKILL.md").exists()
    auto_md = (REPO_ROOT / "skills" / "orchestrator" / "auto-pipeline" / "SKILL.md").read_text(encoding="utf-8")
    assert "use_skill" not in auto_md


# ---------------- 2. Cost optimization & multi-provider caching ----------------

class _FakeResp:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_anthropic_ephemeral_prompt_cache_and_400_fallback(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.delenv("SCIFORGE_DISABLE_PROMPT_CACHE", raising=False)
    p = providers_mod.Providers()
    seen_systems: list[object] = []

    def fake_urlopen(req, timeout=600):
        body = json.loads(req.data.decode("utf-8"))
        seen_systems.append(body["system"])
        if len(seen_systems) == 1:
            raise urllib.error.HTTPError(
                req.full_url, 400, "cache_control unsupported", {}, io.BytesIO(b"bad cache_control")
            )
        return _FakeResp({
            "content": [{"type": "text", "text": "ok"}],
            "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 900},
        })

    monkeypatch.setattr(providers_mod.urllib.request, "urlopen", fake_urlopen)
    long_sys = "You are an objective scientific auditor. " * 40
    text, rec = p.complete("ideation", long_sys, "hi", retries=2, backoff=0.01)
    assert text == "ok"
    assert isinstance(seen_systems[0], list)
    assert seen_systems[0][0]["cache_control"] == {"type": "ephemeral"}
    assert isinstance(seen_systems[1], str)  # degraded cleanly on 400
    assert rec.cached_tokens == 900


def test_deepseek_cache_hit_and_reasoning_model_safety(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-test")
    cfg = json.loads((REPO_ROOT / "kernel" / "config" / "providers.lowcost.example.json").read_text())
    p = providers_mod.Providers(config=cfg)
    captured_bodies: list[dict] = []

    def fake_urlopen(req, timeout=600):
        body = json.loads(req.data.decode("utf-8"))
        captured_bodies.append(body)
        return _FakeResp({
            "choices": [{"message": {"content": None, "reasoning_content": "thought"}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "prompt_cache_hit_tokens": 800},
        })

    monkeypatch.setattr(providers_mod.urllib.request, "urlopen", fake_urlopen)
    text, rec = p.complete("ideation", "sys", "prompt", temperature=0.4)
    assert text == ""  # never crashes when reasoning model leaves content=None
    assert "temperature" not in captured_bodies[0]  # deepseek-reasoner omits temperature
    assert rec.cached_tokens == 800
    expected_cost = (1000 * 0.55 + 500 * 2.19 + 800 * 0.14) / 1e6
    assert abs(rec.cost_usd - expected_cost) < 1e-9


def test_lowcost_preset_achieves_heterogeneous_panel(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-test")
    cfg = json.loads((REPO_ROOT / "kernel" / "config" / "providers.lowcost.example.json").read_text())
    p = providers_mod.Providers(config=cfg)
    personas = [
        {"id": "methods", "role": "review", "weight": 1.0, "focus": "methods"},
        {"id": "novelty", "role": "reasoning", "weight": 1.0, "focus": "novelty"},
        {"id": "rigor", "role": "grading", "weight": 1.0, "focus": "rigor"},
    ]
    ind = review.panel_independence(p, personas)
    assert ind["status"] == "heterogeneous"
    assert ind["distinct_models"] >= 3
    assert ind["adjudicator_distinct"] is True


# ---------------- 3. litcache -> doi_gate wiring ----------------

def test_doi_gate_uses_and_populates_litcache(tmp_path: Path, monkeypatch):
    db = tmp_path / "litcache.sqlite3"
    monkeypatch.setattr(litcache, "DEFAULT_DB", db)
    # Keep doi_gate._litcache_mod pointing to the same module instance
    monkeypatch.setattr(doi_gate, "_litcache_mod", lambda: litcache)

    calls = {"n": 0}

    class _BibResp:
        def read(self) -> bytes:
            return b"@article{k2025, title={Cached Verification Study}, doi={10.1000/testdoi}}"

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def fake_urlopen(req, timeout=20):
        calls["n"] += 1
        return _BibResp()

    monkeypatch.setattr(doi_gate.urllib.request, "urlopen", fake_urlopen)
    ws = tmp_path / "run"
    (ws / "literature").mkdir(parents=True)
    (ws / "literature" / "references.bib").write_text(
        "@article{k2025, title={Cached Verification Study}, doi={10.1000/testdoi}}\n"
    )

    probs1, st1 = doi_gate.check(ws, offline=False)
    assert not probs1 and st1["resolved"] == 1
    assert calls["n"] == 1

    # Second run must hit local litcache without network I/O
    probs2, st2 = doi_gate.check(ws, offline=False)
    assert not probs2 and st2["resolved"] == 1
    assert calls["n"] == 1


# ---------------- 4. RSI signal extraction & evolve gate integrity ----------------

def test_propose_audit_run_and_signal_map_anchors_are_valid(tmp_path: Path):
    ws = tmp_path / "RUN1"
    (ws / ".sciforge" / "verdicts").mkdir(parents=True)
    (ws / ".sciforge" / "audits").mkdir(parents=True)
    events = [
        {"kind": "host_result", "phase": "2", "payload": {"reason_code": "host_output_protocol:2"}},
        {"kind": "host_stall", "phase": "6b", "payload": {"pid": 123, "reason": "idle"}},
        {"kind": "loopback", "phase": "2.5", "payload": {"id": "L1"}},
    ]
    (ws / ".sciforge" / "events.ndjson").write_text("\n".join(json.dumps(e) for e in events) + "\n")
    (ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json").write_text(
        json.dumps({"per_phase": {"2": {"duration_s": 120.0, "cost_usd": 22.5}}})
    )
    (ws / ".sciforge" / "audits" / "META_CRITIQUE.json").write_text(
        json.dumps({"patterns": [{"pattern": "missing baseline leakage check"}]})
    )

    sig = propose.audit_run(ws)
    assert sig["host_errors"]["host_output_protocol"] == 1
    assert sig["host_errors"]["host_stall"] == 1
    assert sig["phase_costs"]["2"] == 22.5
    assert sig["meta_critique_patterns"] == ["missing baseline leakage check"]

    props = propose.proposals_from_signals([sig], REPO_ROOT)
    signals_emitted = {p["evidence"]["signal"] for p in props}
    assert {"host:host_output_protocol", "host:host_stall", "loopback:L1", "cost:hotspot"} <= signals_emitted

    # Every anchor in _SIGNAL_MAP must match its target file verbatim
    for sig_name, (rel, anchor, _ins) in propose._SIGNAL_MAP.items():
        target_text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert anchor in target_text, f"stale anchor for {sig_name} in {rel}"

    evolve_cfg = json.loads((REPO_ROOT / "kernel" / "config" / "evolve.json").read_text())
    ids = {c["id"] for c in evolve_cfg.get("gate_checks", [])}
    assert "skills_standard" in ids
