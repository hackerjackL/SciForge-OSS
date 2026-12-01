"""Regression tests for Wave 1-3 DeepMind, engineering, and agentskills.io upgrades."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10", allow_module_level=True)

sys.path.insert(0, str(REPO_ROOT / "kernel"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import skills_tool  # noqa: E402
from sciforge import dispatch, evolve, execution, memory, review, verdict_io  # noqa: E402
from sciforge.dag import PhaseGraph  # noqa: E402
from sciforge.pipeline import Kernel  # noqa: E402
from sciforge.s2 import archive, ideas, ladder  # noqa: E402


# ---------------------------------------------------------------------------
# Wave 1: Verdict IO, Tiered Host Dispatch & Standard Skill Budgets
# ---------------------------------------------------------------------------

def test_verdict_io_handles_braces_in_json_strings_across_callers():
    payload = {
        "score": 0.91,
        "verdict": "PASS",
        "notes": 'Unbalanced { in LaTeX \\frac{a}{b and {"fake": 1} prose',
    }
    noisy = f'Preface log {{}}\n{json.dumps(payload)}\nTrailing prose'
    # evolve._balanced_obj (A15 regression)
    parsed_evolve = json.loads(evolve._balanced_obj(noisy))
    assert parsed_evolve["score"] == 0.91
    # review._jsonobj
    parsed_review = json.loads(review._jsonobj(noisy))
    assert parsed_review["verdict"] == "PASS"
    # verdict_io.parse_verdict_dict
    parsed_v = verdict_io.parse_verdict_dict(noisy)
    assert parsed_v is not None and parsed_v["verdict"] == "PASS"


def test_dispatch_model_tiering_allowed_tools_and_stall_detection(tmp_path: Path):
    g = PhaseGraph()
    ph_fast = g.phases["4broad"]
    ph_frontier = g.phases["2"]
    ph_compile = g.phases["13"]
    assert ph_fast["model_tier"] == "fast"
    assert ph_frontier["model_tier"] == "frontier"

    env = {
        "SCIFORGE_HOST_MODEL_FAST": "claude-haiku-4-5",
        "SCIFORGE_HOST_MODEL_FRONTIER": "claude-opus-4-6",
        "SCIFORGE_ENFORCE_PHASE_GUARDRAILS": "1",
    }
    cmd_fast, bin_name = dispatch.build_host_cmd(
        "4broad", ph_fast, "do 4broad", tmp_path,
        budget={"api_cost_usd": 1.0, "limits": {"api_cost_usd_max": 20.0}},
        env=env,
    )
    assert bin_name == "claude"
    assert "--model" in cmd_fast and cmd_fast[cmd_fast.index("--model") + 1] == "claude-haiku-4-5"
    assert "--max-turns" in cmd_fast
    assert "--max-budget-usd" in cmd_fast

    tools_fast = dispatch.resolve_allowed_tools(ph_fast)
    assert "WebFetch" in tools_fast and "WebSearch" in tools_fast
    tools_compile = dispatch.resolve_allowed_tools(ph_compile)
    assert "Bash(pdflatex:*)" in tools_compile

    outfile = tmp_path / "phase.out.json"
    vout = tmp_path / "phase.verdict_out.json"
    stalled, reason = dispatch.check_host_stall(
        {"started_at": time.time() - 500}, outfile, vout, stall_s=100,
    )
    assert stalled and "stall cap" in reason
    vout.write_text('{"verdict": "PASS"}')
    stalled_after, _ = dispatch.check_host_stall(
        {"started_at": time.time() - 500}, outfile, vout, stall_s=100,
    )
    assert not stalled_after


def test_all_29_skills_meet_byte_budget_and_28_subskills_have_compatibility(tmp_path: Path):
    all_md = [REPO_ROOT / "SKILL.md", *skills_tool.discover_sub_skills(REPO_ROOT)]
    assert len(all_md) == 29
    for p in all_md:
        fm, body, errs = skills_tool.parse_frontmatter(p.read_text(encoding="utf-8"))
        assert not errs, (p, errs)
        b_bytes = len(body.encode("utf-8"))
        assert b_bytes <= skills_tool.BODY_MAX_BYTES, (p, b_bytes)
        assert len(body.splitlines()) <= skills_tool.BODY_RECOMMENDED_LINES, p
        assert fm.get("compatibility"), f"missing compatibility in {p}"

    # Verify skills_tool.check_skills rejects > 24KB body
    (tmp_path / "package.json").write_text('{"version": "1.0.0"}')
    (tmp_path / "SKILL.md").write_text('---\nname: root-demo\ndescription: "Root"\n---\n# Root\n')
    sub = tmp_path / "skills" / "support" / "heavy"
    sub.mkdir(parents=True)
    (sub / "SKILL.md").write_text(
        '---\nname: heavy\ndescription: "Too large"\n---\n' + ("x" * (skills_tool.BODY_MAX_BYTES + 100)) + "\n"
    )
    skills_tool.sync_discovery(tmp_path)
    ok, msgs = skills_tool.check_skills(tmp_path)
    assert not ok
    assert any("progressive-disclosure cap" in m for m in msgs), msgs


# ---------------------------------------------------------------------------
# Wave 2: Co-Scientist Tournament/Clustering, Multi-Seed CI, Archive, Gates
# ---------------------------------------------------------------------------

def test_ideas_proximity_swiss_elo_and_meta_critique(tmp_path: Path):
    cands = [
        {"id": "i1", "title": "Sparse Spectral Graph Routing", "insight": "Route via Laplacian spectrum", "novelty": 0.9, "feasibility": 0.8, "evidence": 0.8},
        {"id": "i2", "title": "Sparse Spectral Graph Routing", "insight": "Route via Laplacian spectrum", "novelty": 0.6, "feasibility": 0.7, "evidence": 0.7},
        {"id": "i3", "title": "Sparse Spectral Graph Routing", "insight": "Route via Laplacian spectrum", "novelty": 0.4, "feasibility": 0.5, "evidence": 0.5},
        {"id": "i4", "title": "Adaptive Conformal Residuals", "insight": "Calibrate heteroscedastic intervals", "novelty": 0.85, "feasibility": 0.85, "evidence": 0.8},
    ]
    clusters = ideas.proximity_clusters(cands, threshold=0.6)
    assert len(clusters) == 2
    kept, pruned = ideas.deduplicate_clusters(cands, max_per_cluster=2, threshold=0.6)
    assert len(kept) == 3 and len(pruned) == 1 and pruned[0]["id"] == "i3"

    pairs = ideas.swiss_pairings(kept, ratings={"i1": 1520, "i4": 1510, "i2": 1480})
    assert len(pairs) == 1
    board = ideas.elo_ratings(kept, [{"a": "i1", "b": "i4", "winner": "b"}])
    assert board[0]["id"] == "i4" and board[0]["elo"] > 1500.0

    mp = ideas.write_meta_critique(tmp_path, [
        {"idea_id": "i2", "failure_mode": "data_leakage_split", "recommendation": "use temporal split"},
    ])
    assert mp.is_file()
    loaded = ideas.load_meta_critique(tmp_path)
    assert loaded and loaded["recurring_failure_modes"] == ["data_leakage_split"]


def test_ladder_paired_bootstrap_significance_and_archive(tmp_path: Path):
    # Clear gain across 5 seeds -> significant
    sig = ladder.paired_bootstrap_ci([0.60, 0.61, 0.59, 0.62, 0.60], [0.75, 0.74, 0.73, 0.76, 0.75])
    assert sig["significant"] and sig["ci_low"] > 0

    # Noisy / overlapping gain -> NOT significant, validate() blocks GOOD
    noisy_doc = {
        "schema_version": "1.0",
        "problem_id": "Q-NOISE",
        "metric": {"name": "acc", "direction": "maximize"},
        "subset": {"n": 50, "baseline": {"value": 0.5}, "candidate": {"value": 0.6}},
        "critic": {"state": "GOOD", "engineer_rounds": 0},
        "fullset": {
            "n": 200,
            "verified": True,
            "baseline": {"value": 0.50, "seeds": [0.55, 0.45, 0.50]},
            "candidate": {"value": 0.51, "seeds": [0.46, 0.56, 0.51]},
        },
        "relative_gain_pct": 2.0,
    }
    probs = ladder.validate(noisy_doc, require_promoted=True)
    assert any("bootstrap CI" in p for p in probs), probs

    # MAP-Elites CandidateArchive
    arch = archive.CandidateArchive(direction="maximize")
    arch.add("cand_simple", 0.72, behavior_bin="linear", complexity=1.0)
    arch.add("cand_complex_best", 0.88, behavior_bin="spectral", complexity=4.0)
    arch.add("cand_complex_worse", 0.80, behavior_bin="spectral", complexity=5.0)
    pareto_ids = {e["id"] for e in arch.pareto_frontier()}
    assert pareto_ids == {"cand_simple", "cand_complex_best"}
    parent, insp = arch.sample_parent_and_inspiration()
    assert parent is not None and insp is not None and parent["id"] != insp["id"]
    saved = arch.save(tmp_path)
    assert saved.is_file() and archive.CandidateArchive.load(tmp_path).cells


@pytest.mark.parametrize("rel_script", [
    "scripts/verifiers/formal_verifier.py",
    "scripts/claim_witness.py",
    "scripts/leakage_scan.py",
    "scripts/doi_gate.py",
    "scripts/fairness_gate.py",
    "scripts/s2_ladder_gate.py",
])
def test_core_gates_self_test_probes_pass(rel_script: str):
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / rel_script), "--self-test"],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ---------------------------------------------------------------------------
# Wave 3: Parallel DAG, Sandbox Isolation & Unicode BM25 Memory
# ---------------------------------------------------------------------------

def test_dag_parallel_groups_and_kernel_run_parallel_group(tmp_path: Path, monkeypatch):
    g = PhaseGraph()
    assert g.parallel_group_for("6a", {"route": "hybrid"}) == ["6a", "6b"]
    assert g.parallel_group_for("6a", {"route": "theory-only"}) == ["6a"]
    assert g.parallel_group_for("7", {"route": "experiment-first"}) == ["7", "8", "9"]

    ws = tmp_path / "run_par"
    k = Kernel(ws, graph=g)
    k.start("Q-PAR", "test parallel phases", host="mock")
    script_file = tmp_path / "mock.json"
    script_file.write_text(json.dumps({
        "7": {"verdict": "PASS", "notes": "7 ok"},
        "8": {"verdict": "PASS", "notes": "8 ok"},
    }))
    monkeypatch.setenv("SCIFORGE_MOCK_SCRIPT", str(script_file))
    res = k.run_parallel_group(["7", "8"])
    assert set(res) == {"7", "8"}
    assert res["7"].v == "PASS" and res["8"].v == "PASS"


def test_execution_sandbox_isolation_and_timeout_reaping(tmp_path: Path):
    sb = execution.sandbox_cmd(tmp_path)
    if sb:
        (tmp_path / "ok.txt").write_text("inside")
        r_ok = subprocess.run(
            sb + [sys.executable, "-c", "import pathlib; print(pathlib.Path('ok.txt').read_text())"],
            cwd=str(tmp_path), capture_output=True, text=True, timeout=30,
        )
        assert r_ok.returncode == 0 and r_ok.stdout.strip() == "inside"
        ssh = Path.home() / ".ssh"
        if ssh.exists():
            r_deny = subprocess.run(
                sb + [sys.executable, "-c", f"import os; os.listdir({str(ssh)!r})"],
                cwd=str(tmp_path), capture_output=True, text=True, timeout=30,
            )
            assert r_deny.returncode != 0

    # Timeout detection in group_status() on an idle live child
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    try:
        logs = tmp_path / "logs"
        logs.mkdir(exist_ok=True)
        (logs / "grp_s0_1.STATUS.json").write_text(json.dumps({
            "run_id": "grp_s0_1", "group": "grp", "state": "running",
            "pid": proc.pid, "started_at": time.time() - 50, "wall_timeout_s": 5,
        }))
        st = execution.group_status(tmp_path, "grp", reap_timed_out=True)
        assert st["runs"][0]["state"] == "timed_out"
        assert st["failed"] == 1
    finally:
        proc.wait(timeout=5)


def test_memory_unicode_bm25_english_and_chinese(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(memory, "_ST_MODEL", False)
    idx = tmp_path / "lessons.jsonl"
    rows = [
        {"run_id": "R1", "text": "数据泄露检查与随机种子独立性验证通过"},
        {"run_id": "R2", "text": "gradient explosion prevented by cosine learning rate warmup"},
        {"run_id": "R3", "text": "unbalanced braces inside LaTeX caption compilation error"},
    ]
    idx.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    hits_zh = memory.query(idx, "如何排查数据泄露问题", k=2)
    assert hits_zh and hits_zh[0]["run_id"] == "R1"
    hits_en = memory.query(idx, "cosine learning rate warmup", k=2)
    assert hits_en and hits_en[0]["run_id"] == "R2"
