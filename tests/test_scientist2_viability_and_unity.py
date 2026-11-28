"""Tests for ScientistTwo pre-writing viability gate, cross-artifact metric
unity gate, deterministic figure recommender, and Phase 12 kernel enforcement.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "plotting"))
sys.path.insert(0, str(REPO_ROOT / "kernel"))

import build_tables  # noqa: E402
import data_profiler  # noqa: E402
import gate_all  # noqa: E402
import idea_viability_gate as ivg  # noqa: E402
import metric_unity_gate as mug  # noqa: E402
import numeric_consistency_gate as ncg  # noqa: E402
import recommend_figures  # noqa: E402
import skills_tool  # noqa: E402
from sciforge import gates  # noqa: E402
from sciforge.pipeline import Kernel, Verdict  # noqa: E402


def _seed_viable_workspace(ws: Path) -> Path:
    (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
    (ws / ".sciforge" / "audits").mkdir(parents=True, exist_ok=True)
    res_dir = ws / "experiments" / "full" / "main"
    res_dir.mkdir(parents=True, exist_ok=True)
    res_file = res_dir / "RESULT.json"
    res_file.write_text(json.dumps({
        "experiment_id": "main",
        "group": "ours",
        "status": "PASS",
        "core_claim_validated": True,
        "seeds_used": 3,
        "result_summary": {"primary_metric": {"metric_name": "error", "metric_value": 0.120}},
        "metrics": {"error": 0.120, "latency_ms": 8.5, "auc": 0.94},
    }), encoding="utf-8")
    (ws / ".sciforge" / "audits" / "S2_LADDER.json").write_text(json.dumps({
        "schema_version": "1.0",
        "problem_id": "S2-TEST",
        "metric": {"name": "error", "direction": "minimize"},
        "subset": {"baseline": {"value": 0.25}, "candidate": {"value": 0.14}},
        "fullset": {"baseline": {"value": 0.24}, "candidate": {"value": 0.120}, "verified": True},
        "critic": {"state": "GOOD", "engineer_rounds": 1},
        "relative_gain_pct": 50.0,
    }), encoding="utf-8")
    (ws / ".sciforge" / "audits" / "ABLATION_LEDGER.json").write_text(json.dumps({
        "schema_version": "1.0",
        "problem_id": "S2-TEST",
        "metric": {"name": "error", "direction": "minimize"},
        "plans": [{"id": f"A{i}", "component": f"c{i}"} for i in range(1, 6)],
        "results": [{"plan": "A1", "prev_value": 0.24, "new_value": 0.12, "decision": "GOOD"}],
        "current_best": 0.12,
    }), encoding="utf-8")
    (ws / ".sciforge" / "audits" / "CLAIMS_FROM_RESULTS.md").write_text(
        "## C1 — primary (polarity positive)\nError reduced from 0.240 to 0.120.\n",
        encoding="utf-8",
    )
    return res_file


# ---------------------------------------------------------------------------
# 1. idea_viability_gate ("do exhaustive engineering first; forbid paper if falsified")
# ---------------------------------------------------------------------------


def test_idea_viability_gate_skip_pass_engineer_and_kill_postmortem(tmp_path: Path):
    ws_empty = tmp_path / "empty"
    ws_empty.mkdir()
    assert ivg.evaluate(ws_empty)["status"] == "SKIP"

    ws = tmp_path / "exp"
    res_file = _seed_viable_workspace(ws)
    assert ivg.evaluate(ws)["status"] == "PASS"

    # ENGINEER with rounds < 2 -> must continue engineering, NOT quit/write
    ladder_p = ws / ".sciforge" / "audits" / "S2_LADDER.json"
    lad = json.loads(ladder_p.read_text(encoding="utf-8"))
    lad["critic"] = {"state": "ENGINEER", "engineer_rounds": 1}
    ladder_p.write_text(json.dumps(lad), encoding="utf-8")
    eng = ivg.evaluate(ws, write_postmortem=True)
    assert eng["status"] == "FAIL"
    assert eng["reason_code"] == "experiments_not_exhausted_continue_engineering"
    assert not (ws / "output" / "NEGATIVE_RESULT_POSTMORTEM.md").exists()

    # BAD after verification -> writing strictly prohibited + postmortem generated
    lad["critic"] = {"state": "BAD", "engineer_rounds": 2}
    lad["fullset"]["verified"] = False
    ladder_p.write_text(json.dumps(lad), encoding="utf-8")
    bad = ivg.evaluate(ws, write_postmortem=True)
    assert bad["status"] == "FAIL"
    assert bad["reason_code"] == "idea_falsified_writing_prohibited"
    assert (ws / "output" / "NEGATIVE_RESULT_POSTMORTEM.md").is_file()

    # Even with ladder removed, unvalidated RESULT.json prohibits writing
    ladder_p.unlink()
    rdoc = json.loads(res_file.read_text(encoding="utf-8"))
    rdoc["core_claim_validated"] = False
    res_file.write_text(json.dumps(rdoc), encoding="utf-8")
    assert ivg.evaluate(ws)["reason_code"] == "idea_falsified_writing_prohibited"


def test_idea_viability_gate_theory_only_route(tmp_path: Path):
    (tmp_path / ".sciforge" / "verdicts").mkdir(parents=True)
    (tmp_path / ".sciforge" / "verdicts" / "VERIFICATION_ROUTING.json").write_text(
        json.dumps({"route": "theory-only"}), encoding="utf-8"
    )
    (tmp_path / ".sciforge" / "verdicts" / "PROOF_AUDIT.json").write_text(
        json.dumps({"verdict": "FAIL"}), encoding="utf-8"
    )
    rep = ivg.evaluate(tmp_path, write_postmortem=True)
    assert rep["status"] == "FAIL"
    assert rep["reason_code"] == "theory_falsified_writing_prohibited"
    assert (tmp_path / "output" / "NEGATIVE_RESULT_POSTMORTEM.md").is_file()

    (tmp_path / ".sciforge" / "verdicts" / "PROOF_AUDIT.json").write_text(
        json.dumps({"verdict": "PASS"}), encoding="utf-8"
    )
    assert ivg.evaluate(tmp_path)["status"] == "PASS"


# ---------------------------------------------------------------------------
# 2. metric_unity_gate (tables + figure_audit data sha256 + ladder <-> result <-> ablation)
# ---------------------------------------------------------------------------


def test_metric_unity_gate_catches_all_mismatch_classes(tmp_path: Path):
    ws = tmp_path / "mu"
    res_file = _seed_viable_workspace(ws)
    assert build_tables.build_tables(ws, decimals=3)["ok"] is True

    fig_dir = ws / "figures" / "fig1"
    fig_dir.mkdir(parents=True)
    data_sha = "sha256:" + hashlib.sha256(res_file.read_bytes()).hexdigest()
    (fig_dir / "figure_audit.json").write_text(json.dumps({
        "verdict": "PASS",
        "source_data_path": "experiments/full/main/RESULT.json",
        "source_data_sha256": data_sha,
    }), encoding="utf-8")

    # Clean agreement -> PASS
    ok_rep = mug.evaluate(ws)
    assert ok_rep["status"] == "PASS" and ok_rep["checks_run"] >= 3

    # A) Metric direction contradiction between S2_LADDER and ABLATION_LEDGER
    ab_p = ws / ".sciforge" / "audits" / "ABLATION_LEDGER.json"
    ab = json.loads(ab_p.read_text(encoding="utf-8"))
    ab["metric"]["direction"] = "maximize"
    ab_p.write_text(json.dumps(ab), encoding="utf-8")
    r_dir = mug.evaluate(ws)
    assert r_dir["status"] == "FAIL"
    assert any(i["kind"] == "metric_direction_contradiction" for i in r_dir["issues"])
    ab["metric"]["direction"] = "minimize"
    ab_p.write_text(json.dumps(ab), encoding="utf-8")

    # B) S2_LADDER <-> RESULT.json value divergence
    lad_p = ws / ".sciforge" / "audits" / "S2_LADDER.json"
    lad = json.loads(lad_p.read_text(encoding="utf-8"))
    lad["fullset"]["candidate"]["value"] = 0.210
    lad_p.write_text(json.dumps(lad), encoding="utf-8")
    r_val = mug.evaluate(ws)
    assert r_val["status"] == "FAIL"
    assert any(i["kind"] == "ladder_result_value_mismatch" for i in r_val["issues"])
    lad["fullset"]["candidate"]["value"] = 0.120
    lad_p.write_text(json.dumps(lad), encoding="utf-8")

    # C) Stale figure_audit data hash when RESULT.json changes on disk
    res_doc = json.loads(res_file.read_text(encoding="utf-8"))
    res_doc["metrics"]["error"] = 0.199
    res_file.write_text(json.dumps(res_doc), encoding="utf-8")
    r_stale = mug.evaluate(ws)
    assert r_stale["status"] == "FAIL"
    kinds = {i["kind"] for i in r_stale["issues"]}
    assert "stale_figure_data_hash" in kinds
    assert "table_numeric_mismatch" in kinds


# ---------------------------------------------------------------------------
# 3. Deterministic figure recommender (when to plot what)
# ---------------------------------------------------------------------------


def test_recommend_figures_maps_signals_to_recipes(tmp_path: Path):
    ws = tmp_path / "rf"
    _seed_viable_workspace(ws)
    (ws / ".sciforge" / "audits" / "DATA_PROFILE.json").write_text(json.dumps({
        "heavy_tail_columns": ["latency_ms"],
        "class_imbalance_ratio": 8.5,
    }), encoding="utf-8")

    plan = recommend_figures.recommend(ws)
    engines = [r["recipe_or_engine"] for r in plan["recommendations"]]
    assert any("raincloud" in e for e in engines)
    assert any("calibration" in e for e in engines)
    assert any("confusion" in e for e in engines)
    assert any("waterfall" in e for e in engines)
    assert any("pareto" in e for e in engines)
    assert any("forest-plot" in e for e in engines)
    assert (ws / ".sciforge" / "audits" / "FIGURE_PLAN.json").is_file()


def test_data_profiler_to_recommend_figures_and_primary_metric_tables(tmp_path: Path):
    ws = tmp_path / "e2e_dp"
    (ws / "data").mkdir(parents=True)
    rows = ["subject_id,heavy_x,target"]
    for i in range(60):
        val = float((i + 1) ** 4) if i % 15 == 0 else 1.0
        tgt = 1 if i < 6 else 0  # 9:1 class imbalance
        rows.append(f"S{i // 6},{val},{tgt}")
    (ws / "data" / "train.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    prof = data_profiler.run(ws)
    assert prof["heavy_tail_columns"] and prof["class_imbalance_ratio"] >= 8.0

    plan = recommend_figures.recommend(ws)
    assert plan["signals"]["heavy_tail_columns"] == prof["heavy_tail_columns"]
    assert plan["signals"]["class_imbalance_ratio"] == prof["class_imbalance_ratio"]
    engines = [r["recipe_or_engine"] for r in plan["recommendations"]]
    assert any("raincloud" in e for e in engines)
    assert any("calibration" in e for e in engines)

    # RESULT.json with only result_summary.primary_metric (no top-level metrics dict)
    rdir = ws / "experiments" / "full" / "main"
    rdir.mkdir(parents=True)
    (rdir / "RESULT.json").write_text(json.dumps({
        "group": "ours",
        "status": "PASS",
        "core_claim_validated": True,
        "result_summary": {"primary_metric": {"metric_name": "rmse", "metric_value": 0.1234}},
    }), encoding="utf-8")
    tab = build_tables.build_tables(ws, decimals=3)
    assert tab["ok"] is True and tab["rows"] == 1
    assert ncg.check(ws)["status"] == "PASS"


def test_idea_viability_markdown_polarity_and_attribution_mode(tmp_path: Path):
    ws = tmp_path / "attr"
    _seed_viable_workspace(ws)
    # Standard markdown **Polarity**: positive should pass
    (ws / ".sciforge" / "audits" / "CLAIMS_FROM_RESULTS.md").write_text(
        "## C1\n- **Polarity**: positive\n", encoding="utf-8"
    )
    assert ivg.evaluate(ws)["status"] == "PASS"

    # Under claim_mode=attribution, verified full-set with measured null findings is valid
    (ws / ".sciforge" / "RUNSTATE.json").write_text(json.dumps({
        "status": "running",
        "flags": {"claim_mode": "attribution"},
    }), encoding="utf-8")
    res_p = ws / "experiments" / "full" / "main" / "RESULT.json"
    rdoc = json.loads(res_p.read_text(encoding="utf-8"))
    rdoc["core_claim_validated"] = False
    res_p.write_text(json.dumps(rdoc), encoding="utf-8")
    (ws / ".sciforge" / "audits" / "CLAIMS_FROM_RESULTS.md").write_text(
        "## C1\n- **Polarity**: negative\n", encoding="utf-8"
    )
    res = ivg.evaluate(ws, write_postmortem=True)
    assert res["status"] == "PASS"
    assert res["reason_code"] == "attribution_null_finding_allowed"
    assert not (ws / "output" / "NEGATIVE_RESULT_POSTMORTEM.md").exists()


# ---------------------------------------------------------------------------
# 4. Phase 12 kernel gate rejection & CLI parity
# ---------------------------------------------------------------------------


def test_kernel_phase12_rejects_falsified_idea(tmp_path: Path):
    ws = tmp_path / "k12"
    k = Kernel(ws)
    k.start("K12-01", "Verify Phase 12 refuses falsified ideas", effort="lite", host="manual", human_skip=True)
    # Seed REP so rep_plan_present passes and isolate idea_viability
    from sciforge import rep
    rep.compile_rep(ws)
    (ws / ".sciforge" / "audits" / "S2_LADDER.json").write_text(json.dumps({
        "schema_version": "1.0",
        "problem_id": "K12-01",
        "metric": {"name": "acc", "direction": "maximize"},
        "subset": {"baseline": {"value": 0.8}, "candidate": {"value": 0.6}},
        "fullset": {"baseline": {"value": 0.8}, "candidate": {"value": 0.6}, "verified": False},
        "critic": {"state": "BAD", "engineer_rounds": 2},
        "relative_gain_pct": -25.0,
    }), encoding="utf-8")
    k.rs.update(phase="12")
    k.rs.write()

    # Run standalone Phase 12 gate check & Kernel commit_boundary
    assert "idea_viability" in gate_all.GATE_NAMES and "metric_unity" in gate_all.GATE_NAMES
    res = gates.check(ws, {"check": "command", "cmd": "idea_viability"}, "12")
    assert res["status"] == "FAIL"
    c12 = k.commit_boundary("12", Verdict("PASS"))
    assert c12["committed"] is False
    assert any(f.get("gate") == "idea_viability" for f in c12["failed"])
    assert (ws / "output" / "NEGATIVE_RESULT_POSTMORTEM.md").is_file()


def test_cli_parity_and_skill_length_hold():
    assert skills_tool.check_cli_parity(REPO_ROOT) == []
    ok, msgs = skills_tool.check_skills(REPO_ROOT)
    assert ok, msgs
