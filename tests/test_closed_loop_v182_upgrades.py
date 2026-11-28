"""Comprehensive regression tests for closed-loop wiring, data profiler,
deterministic tables/consistency gate, 5 new plotting recipes, and 28x28
standard skill coverage.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "kernel"))

import build_tables  # noqa: E402
import data_profiler  # noqa: E402
import gate_all  # noqa: E402
import numeric_consistency_gate as ncg  # noqa: E402
import skills_tool  # noqa: E402
from sciforge import gates, memory, skills_pack  # noqa: E402
from sciforge.pipeline import Kernel, Verdict  # noqa: E402


# ---------------------------------------------------------------------------
# 1. skills_pack freezes references/ and blocks tampering in Kernel.step()
# ---------------------------------------------------------------------------


def test_skills_pack_freezes_references_and_detects_ref_tampering(tmp_path: Path):
    ws = tmp_path / "run"
    k = Kernel(ws)
    k.start("SK-REF-01", "Verify frozen references integrity", effort="lite", host="mock", human_skip=True)
    snap_ref = ws / ".sciforge" / "skills-snapshot" / "auto-pipeline" / "references" / "modes-and-guarantees.md"
    assert snap_ref.is_file()
    assert skills_pack.verify(ws)["integrity"] == "PASS"

    snap_ref.chmod(0o644)
    snap_ref.write_text(snap_ref.read_text(encoding="utf-8") + "\n# tampered ref\n", encoding="utf-8")
    assert skills_pack.verify(ws)["integrity"] == "FAIL"
    res = k.step()
    assert res["status"] == "blocked"
    assert res["reason_code"] == "skills_snapshot_tampered"


# ---------------------------------------------------------------------------
# 2. Phase 6a formal_verifier gate + Phase 7/8 verdict gates
# ---------------------------------------------------------------------------


def test_formal_verifier_gate_and_phase7_8_gates(tmp_path: Path):
    ws = tmp_path / "g"
    (ws / ".sciforge" / "verdicts").mkdir(parents=True)
    # SKIP when no obligations spec exists
    r_skip = gates.check(ws, {"check": "command", "cmd": "formal_verifier"}, "6a")
    assert r_skip["status"] == "SKIP"

    # PASS when valid obligations spec exists
    ob = ws / ".sciforge" / "audits" / "PROOF_OBLIGATIONS.json"
    ob.parent.mkdir(parents=True, exist_ok=True)
    ob.write_text(json.dumps({
        "obligations": [{"id": "id1", "symbols": ["x", "y"], "lhs": "(x+y)**2", "rhs": "x**2 + 2*x*y + y**2"}]
    }), encoding="utf-8")
    r_pass = gates.check(ws, {"check": "command", "cmd": "formal_verifier"}, "6a")
    assert r_pass["status"] == "PASS"

    # FAIL when broken identity exists
    ob.write_text(json.dumps({
        "obligations": [{"id": "bad", "symbols": ["x", "y"], "lhs": "(x+y)**2", "rhs": "x**2 + y**2"}]
    }), encoding="utf-8")
    r_fail = gates.check(ws, {"check": "command", "cmd": "formal_verifier"}, "6a")
    assert r_fail["status"] == "FAIL"

    # Phase 7 / 8 != FAIL gate checks
    (ws / ".sciforge" / "verdicts" / "LEAKAGE_AUDIT.json").write_text('{"verdict": "PASS"}', encoding="utf-8")
    (ws / ".sciforge" / "verdicts" / "LOGIC_VERIFICATION.json").write_text('{"verdict": "FAIL"}', encoding="utf-8")
    g7 = {"check": "verdict_field", "path": "LEAKAGE_AUDIT.json", "field": "verdict", "op": "!=", "value": "FAIL"}
    g8 = {"check": "verdict_field", "path": "LOGIC_VERIFICATION.json", "field": "verdict", "op": "!=", "value": "FAIL"}
    assert gates.check(ws, g7, "7")["status"] == "PASS"
    assert gates.check(ws, g8, "8")["status"] == "FAIL"
    assert "formal_verifier" in gate_all.GATE_NAMES


# ---------------------------------------------------------------------------
# 3. Kernel tournament_review + Phase 16 flywheel export + CLI parity
# ---------------------------------------------------------------------------


def test_kernel_tournament_and_phase16_flywheel_wiring(tmp_path: Path):
    ws = tmp_path / "kt"
    k = Kernel(ws)
    k.start("KT-01", "Does stratified Huber beat OLS?", effort="lite", host="manual", human_skip=True)

    # Seed CANDIDATES.json for Phase 3 tournament hook
    (ws / ".sciforge" / "refine-logs").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "refine-logs" / "CANDIDATES.json").write_text(json.dumps([
        {"id": "c1", "title": "Huber Regularizer", "summary": "Bounded influence estimator"},
        {"id": "c2", "title": "Huber Regularizer", "summary": "Bounded influence estimator"},
        {"id": "c3", "title": "Spectral Huber", "summary": "Spectral clipped Huber estimator"},
    ]), encoding="utf-8")
    k.rs.update(phase="3")
    k.rs.write()
    c3 = k.commit_boundary("3", Verdict("PASS"))
    assert c3["committed"] is True
    tr_file = ws / ".sciforge" / "audits" / "TOURNAMENT_RANKING.json"
    assert tr_file.is_file()
    tr = json.loads(tr_file.read_text(encoding="utf-8"))
    assert len(tr["merged_clusters"]) == 1
    assert len(tr["ranked"]) == 2

    # Seed single-run LESSONS.json and verify Phase 16 flywheel export
    (ws / "output").mkdir(parents=True, exist_ok=True)
    (ws / "output" / "LESSONS.json").write_text(json.dumps({
        "run_id": "KT-01",
        "what_worked": [{"lesson": "GroupKFold avoided subject leakage"}],
        "failed_experiments": [{"avoid": "Random KFold inflated accuracy"}],
    }), encoding="utf-8")
    fw = memory.export_run_flywheel(ws, ws / "output" / "FLYWHEEL_CASES.jsonl")
    assert fw["records"] == 2 and fw["positive"] == 1 and fw["negative"] == 1
    assert (ws / "output" / "FLYWHEEL_CASES.jsonl").is_file()


def test_cli_parity_includes_new_subcommands():
    assert skills_tool.check_cli_parity(REPO_ROOT) == []
    js_txt = (REPO_ROOT / "bin" / "sciforge.js").read_text(encoding="utf-8")
    for cmd in ("tournament", "flywheel-export", "profile-data"):
        assert f'case "{cmd}"' in js_txt


# ---------------------------------------------------------------------------
# 4. Ouroboros-compatible adaptive data_profiler (Mode A local + Mode B no-data)
# ---------------------------------------------------------------------------


def test_data_profiler_local_and_discovery_modes(tmp_path: Path):
    # Mode A: local CSV with subject_id (group split), leakage column, heavy tail, imbalance
    ws_local = tmp_path / "ws_local"
    (ws_local / "data").mkdir(parents=True)
    csv_path = ws_local / "data" / "train.csv"
    rows = ["subject_id,step,feature_x,leak_copy,target"]
    for i in range(60):
        subj = f"S{i // 6}"
        tgt = 1 if i < 6 else 0  # 9:1 class imbalance
        val = float((i + 1) ** 3) if i % 10 == 0 else float(i % 5)
        rows.append(f"{subj},{i},{val},{tgt},{tgt}")
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    rep_local = data_profiler.run(ws_local)
    assert rep_local["mode"] == "local_profiled"
    assert rep_local["recommended_split"] == "group_split"
    assert rep_local["split_key"] == "subject_id"
    assert any(s["column"] == "leak_copy" for s in rep_local["leakage_suspects"])
    assert (ws_local / ".sciforge" / "audits" / "DATA_PROFILE.json").is_file()
    assert (ws_local / "data_analysis" / "DATA_INSIGHT.md").is_file()
    avail = json.loads((ws_local / ".sciforge" / "refine-logs" / "data-availability-report.json").read_text(encoding="utf-8"))
    assert avail["status"] == "AVAILABLE" and avail["overall_score"] > 0

    # Mode B: no local data -> graceful discovery_required
    ws_empty = tmp_path / "ws_empty"
    ws_empty.mkdir(parents=True)
    (ws_empty / "PROBLEM.md").write_text("# Q1\nPredict molecular BBBP permeability.\n", encoding="utf-8")
    rep_empty = data_profiler.run(ws_empty)
    assert rep_empty["mode"] == "discovery_required"
    assert rep_empty["discovery_recommendations"]
    avail_e = json.loads((ws_empty / ".sciforge" / "refine-logs" / "data-availability-report.json").read_text(encoding="utf-8"))
    assert avail_e["status"] == "pending_discovery" and avail_e["overall_score"] == 0.0


# ---------------------------------------------------------------------------
# 5. Deterministic LaTeX table generator & numeric consistency gate
# ---------------------------------------------------------------------------


def test_build_tables_and_numeric_consistency_gate(tmp_path: Path):
    rdir = tmp_path / "experiments" / "full" / "ours"
    rdir.mkdir(parents=True)
    rfile = rdir / "RESULT.json"
    rfile.write_text(json.dumps({
        "group": "ours",
        "metrics": {"accuracy": 0.9123, "f1": 0.8841},
    }), encoding="utf-8")

    res = build_tables.build_tables(tmp_path, decimals=3)
    assert res["ok"] is True and res["rows"] == 1
    assert (tmp_path / "paper" / "tables" / "main_results.tex").is_file()
    assert ncg.check(tmp_path)["status"] == "PASS"

    # Corrupt displayed value in TABLE_SOURCES.json -> gate must FAIL
    man_path = tmp_path / ".sciforge" / "audits" / "TABLE_SOURCES.json"
    man = json.loads(man_path.read_text(encoding="utf-8"))
    man["entries"][0]["displayed"] = "0.999"
    man_path.write_text(json.dumps(man), encoding="utf-8")
    bad = ncg.check(tmp_path)
    assert bad["status"] == "FAIL"
    assert bad["mismatches"][0]["reason"] == "numeric_mismatch"


# ---------------------------------------------------------------------------
# 6. Five new high-grade plotting recipes + source_data_sha256 provenance
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe_name,spec", [
    ("raincloud", {
        "recipe": "raincloud", "size": "single", "x_label": "Method", "y_label": "Score",
        "groups": [
            {"name": "Base", "values": [0.60, 0.62, 0.63, 0.64, 0.61, 0.65]},
            {"name": "Ours", "values": [0.78, 0.80, 0.81, 0.79, 0.82, 0.83]},
        ],
    }),
    ("calibration", {
        "recipe": "calibration", "size": "single", "x_label": "Confidence", "y_label": "Accuracy",
        "series": [{"name": "Ours", "x": [0.1, 0.3, 0.5, 0.7, 0.9], "y": [0.11, 0.30, 0.51, 0.69, 0.88], "metric_text": "ECE=0.01"}],
    }),
    ("pareto", {
        "recipe": "pareto", "size": "single", "x_label": "Cost", "y_label": "Error",
        "minimize_x": True, "minimize_y": True,
        "points": [{"name": "A", "x": 4.0, "y": 0.14}, {"name": "B", "x": 10.0, "y": 0.15}, {"name": "Ours", "x": 8.0, "y": 0.05}],
    }),
    ("confusion", {
        "recipe": "confusion", "size": "single", "labels": ["Neg", "Pos"],
        "matrix": [[42, 3], [5, 50]],
    }),
    ("waterfall", {
        "recipe": "waterfall", "size": "single", "x_label": "Component", "y_label": "Score",
        "steps": [
            {"label": "Base", "value": 0.70, "kind": "total"},
            {"label": "+Group", "value": 0.08, "kind": "delta"},
            {"label": "+Formal", "value": 0.06, "kind": "delta"},
            {"label": "Full", "value": 0.84, "kind": "total"},
        ],
    }),
])
def test_new_scientific_recipes_render_and_bind_data_hash(tmp_path: Path, recipe_name: str, spec: dict):
    figdir = tmp_path / recipe_name
    figdir.mkdir()
    data_f = tmp_path / f"{recipe_name}_data.json"
    data_f.write_text('{"metric": 1}', encoding="utf-8")
    spec_f = figdir / "spec.recipe.json"
    spec_f.write_text(json.dumps(spec), encoding="utf-8")

    p = subprocess.run([
        sys.executable, str(REPO_ROOT / "scripts" / "plotting" / "render_figure.py"),
        str(spec_f), "--out", str(figdir), "--data-source", str(data_f), "--strict",
    ], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert (figdir / "output.pdf").is_file()
    assert (figdir / "output.svg").is_file()
    audit = json.loads((figdir / "figure_audit.json").read_text(encoding="utf-8"))
    assert audit["verdict"] != "FAIL"
    expected_sha = "sha256:" + hashlib.sha256(data_f.read_bytes()).hexdigest()
    assert audit["source_data_sha256"] == expected_sha


# ---------------------------------------------------------------------------
# 7. 28/28 allowed-tools coverage + 28x28 cross-skill trigger confusion check
# ---------------------------------------------------------------------------


def test_all_28_subskills_have_allowed_tools_and_cross_trigger_top1():
    sub_skills = skills_tool.discover_sub_skills(REPO_ROOT)
    assert len(sub_skills) == 28
    meta: dict[str, dict] = {}
    for p in sub_skills:
        fm, _, errs = skills_tool.parse_frontmatter(p.read_text(encoding="utf-8"))
        assert not errs
        assert fm.get("allowed-tools"), f"{fm['name']} missing allowed-tools"
        meta[fm["name"]] = fm

    prompts = {
        "auto-pipeline": "autonomous 26-node research pipeline scientific question submission-ready paper",
        "domain-learner": "learn discipline signature evidence_type methodology writing style evidence_norm literature",
        "domain-signature": "cold-start domain signature hint domain-signature-hint sparse literature",
        "dynamic-sandbox": "execute agent-written code isolated sandbox toy experiments numerical sanity",
        "dynamic-tooling": "build custom ad-hoc tools parsers converters small CLIs mid-run",
        "idea-discovery": "generate candidate research ideas MCTS DAG gap anchoring",
        "novelty-check": "idea elimination novelty feasibility relevance frontier-gap converge DAG survivor",
        "unified-plotting": "publication vector figures PDF SVG matplotlib chart layout colormap",
        "universal-retrieval": "literature search broad wave targeted waves filter-chain citation verification",
        "ablation-planner": "plan component ablations evaluate strict improvement monotonically",
        "adversarial-falsification": "stress-test hypotheses failure modes Ouroboros basic integration",
        "auto-review-loop": "iterative role-switched self-review fidelity blind-spot kill-argument round",
        "citation-audit": "final multi-layer citation verification hallucinated refs wrong-context title venue drift",
        "experiment-execution": "two-stage experiments toy gate background dispatch smoke benchmark registry",
        "experiment-ladder": "subset full-set experiment ladder 3-state Critic promote",
        "intake-triage": "flexible user-intake triage draft manuscript logs formatting INTAKE_MANIFEST",
        "invariant-check": "verify INV-G1 problem-anchor freeze Q-id downstream artifact",
        "kill-argument": "adversarial attack-defense 200-word rejection load-bearing unresolved",
        "leakage-audit": "structural audit Type I logic gaps Type IV empirical escape",
        "logic-verification": "6-dimension logical consistency audit 20-category taxonomy derivation proof",
        "method-registry": "8-section method registry hash-lock Section 3 human approval gate",
        "paper-compile": "compile LaTeX elsarticle PDF zero-warnings table figure overflow LEAKAGE_SCRUB",
        "paper-writing": "compose academic paper elsarticle 5 anti-fantasy gates prose discipline",
        "publishability-score": "final publishability scoring go no-go submission verdict",
        "quality-gate": "final pre-writing gate upstream audits manuscript sealed",
        "rebuttal": "point-by-point rebuttal appeal letter reviewer comments REBUTTAL_LETTER",
        "result-to-claim": "3-fidelity claim gate symbolic numerical qualitative supported proven",
        "theory-derivation": "SymPy symbolic derivation step-by-step machine verification engine manual",
    }
    stop = {"with", "from", "that", "this", "when", "into", "before", "after", "only", "the", "and", "for"}

    def toks(s: str) -> set[str]:
        return {w for w in re.findall(r"[a-z0-9_-]+", s.lower()) if len(w) > 2 and w not in stop}

    for target, pr in prompts.items():
        pt = toks(pr)
        scores = {}
        for name, fm in meta.items():
            dt = toks(fm["description"]) | toks(name.replace("-", " "))
            scores[name] = len(pt & dt) / max(len(pt), 1)
        top1 = max(scores, key=lambda n: (scores[n], n == target))
        assert top1 == target, f"Confusion on {target!r}: top1={top1!r} scores={sorted(scores.items(), key=lambda kv: -kv[1])[:3]}"
