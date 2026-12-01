"""Regression tests for fail-closed skills_pack verification, figure recipe fixes,
DeepMind Co-Scientist/AlphaEvolve pipeline linkage, and Class N academic-voice enforcement.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"
PLOTTING = SCRIPTS / "plotting"
KERNEL = REPO_ROOT / "kernel"

for p in (str(SCRIPTS), str(PLOTTING), str(KERNEL)):
    if p not in sys.path:
        sys.path.insert(0, p)

import figure_recipes as fr  # noqa: E402
import leakage_scan  # noqa: E402
import validate_verdicts  # noqa: E402
from sciforge import pipeline as pipe_mod, skills_pack  # noqa: E402
from sciforge.s2 import archive as archive_mod, ideas as ideas_mod  # noqa: E402


# ---------------- 1. skills_pack fail-closed verification ----------------

def test_skills_pack_fails_closed_on_deleted_or_tampered_manifest_and_scripts(tmp_path: Path):
    pkg_dir = tmp_path / "demo_repo"
    sdir = pkg_dir / "skills" / "support" / "demo-skill"
    (sdir / "references").mkdir(parents=True)
    (sdir / "scripts").mkdir(parents=True)
    (sdir / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
    (sdir / "references" / "spec.json").write_text('{"k": 1}', encoding="utf-8")
    (sdir / "scripts" / "helper.py").write_text("X = 1\n", encoding="utf-8")

    ws = tmp_path / "ws"
    ws.mkdir()

    # Stage using a temporary REPO_ROOT override
    orig_root = skills_pack.REPO_ROOT
    skills_pack.REPO_ROOT = pkg_dir
    try:
        man = skills_pack.stage(ws, ["skills/support/demo-skill/SKILL.md"])
    finally:
        skills_pack.REPO_ROOT = orig_root

    assert "demo-skill" in man
    mf = ws / ".sciforge" / "skills-snapshot" / "MANIFEST.json"
    import hashlib
    expected_hash = hashlib.sha256(mf.read_bytes()).hexdigest()
    assert skills_pack.verify(ws, expected_manifest_hash=expected_hash)["integrity"] == "PASS"

    # Tampering a staged non-markdown script/json file must FAIL
    staged_json = ws / ".sciforge" / "skills-snapshot" / "demo-skill" / "references" / "spec.json"
    os.chmod(staged_json, 0o644)
    staged_json.write_text('{"k": 999}', encoding="utf-8")
    v1 = skills_pack.verify(ws, expected_manifest_hash=expected_hash)
    assert v1["integrity"] == "FAIL"

    # Re-stage clean, then tamper MANIFEST.json hash -> FAIL
    skills_pack.REPO_ROOT = pkg_dir
    try:
        skills_pack.stage(ws, ["skills/support/demo-skill/SKILL.md"])
    finally:
        skills_pack.REPO_ROOT = orig_root
    os.chmod(mf, 0o644)
    mf.write_text(mf.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    v2 = skills_pack.verify(ws, expected_manifest_hash=expected_hash)
    assert v2["integrity"] == "FAIL"
    assert ("MANIFEST.json", "manifest_hash_mismatch") in v2["violations"]

    # Deleting MANIFEST.json when expected_manifest_hash is pinned must FAIL (not NOT_STAGED)
    mf.unlink()
    v3 = skills_pack.verify(ws, expected_manifest_hash=expected_hash)
    assert v3["integrity"] == "FAIL"
    assert ("MANIFEST.json", "missing") in v3["violations"]

    # Real Kernel.step() blocks on deleted MANIFEST.json after Kernel.start()
    k = pipe_mod.Kernel(tmp_path / "run_ws")
    k.start("T-SEC", "security test", "lite", host="mock")
    (k.ws / ".sciforge" / "skills-snapshot" / "MANIFEST.json").unlink()
    step_res = k.step()
    assert step_res["status"] == "blocked"
    assert step_res["reason_code"] == "skills_snapshot_tampered"


# ---------------- 2. Figure recipes bugs & upgrades ----------------

def test_heatmap_cell_text_contrast_follows_rendered_luminance(tmp_path: Path):
    # High values in viridis are bright yellow (needs black ink); low values are dark purple (needs white ink)
    spec = {
        "recipe": "heatmap",
        "size": "single",
        "colormap": "viridis",
        "matrix": [[0.0, 1.0]],
        "cell_values": [(0, 0, "0.0"), (0, 1, "1.0")],
        "x_labels": ["Low", "High"],
        "y_labels": ["Row0"],
    }
    outdir = tmp_path / "hm"
    captured_colors: dict[str, str] = {}
    orig_text = plt.Axes.text

    def spy_text(self, x, y, s, *args, **kwargs):
        if s in ("0.0", "1.0"):
            captured_colors[s] = str(kwargs.get("color", ""))
        return orig_text(self, x, y, s, *args, **kwargs)

    mp = pytest.MonkeyPatch()
    mp.setattr(plt.Axes, "text", spy_text)
    try:
        fr.render(spec, outdir)
    finally:
        mp.undo()

    assert captured_colors["0.0"] == "#FFFFFF"
    assert captured_colors["1.0"] == "#000000"
    assert (outdir / "output.pdf").is_file()


def test_scatter_fit_ci_band_vlines_annotate_and_line_direct_labels(tmp_path: Path):
    # scatter-fit renders 95% CI ribbon + vlines + annotate
    sc_dir = tmp_path / "scatter"
    spec_sc = {
        "recipe": "scatter-fit",
        "size": "single",
        "x_label": "Compute",
        "y_label": "Score",
        "vlines": [3.0],
        "annotate": [{"x": 4.0, "y": 4.2, "text": "Knee", "dx": -18, "dy": 10}],
        "series": [{"name": "Method", "x": [1, 2, 3, 4, 5], "y": [1.1, 2.0, 2.9, 4.2, 5.0]}],
    }
    collections_before = {}
    orig_fill = plt.Axes.fill_between
    mp = pytest.MonkeyPatch()

    def spy_fill(self, *args, **kwargs):
        collections_before["ci"] = collections_before.get("ci", 0) + 1
        return orig_fill(self, *args, **kwargs)

    mp.setattr(plt.Axes, "fill_between", spy_fill)
    try:
        fr.render(spec_sc, sc_dir)
    finally:
        mp.undo()

    assert collections_before.get("ci", 0) == 1
    assert (sc_dir / "output.pdf").is_file()
    tl = json.loads((sc_dir / "text_layout.json").read_text())
    assert any(b.get("text") == "Knee" for b in tl.get("texts", []))

    # line-comparison with direct_labels places curve-end labels cleanly
    ln_dir = tmp_path / "line"
    fr.render({
        "recipe": "line-comparison",
        "size": "single",
        "x_label": "Epoch",
        "y_label": "Loss",
        "direct_labels": True,
        "series": [
            {"name": "Ours", "x": [1, 2, 3], "y": [0.9, 0.5, 0.2]},
            {"name": "Baseline", "x": [1, 2, 3], "y": [0.95, 0.7, 0.21]},
        ],
    }, ln_dir)
    tl_ln = json.loads((ln_dir / "text_layout.json").read_text())
    texts = {b.get("text") for b in tl_ln.get("texts", [])}
    assert {"Ours", "Baseline"} <= texts


def test_panel_grid_supports_all_statistical_subrecipes(tmp_path: Path):
    outdir = tmp_path / "grid"
    fr.render({
        "recipe": "panel-grid",
        "layout": "equal-grid",
        "cols": 2,
        "panels": [
            {
                "recipe": "calibration",
                "x_label": "Confidence",
                "y_label": "Accuracy",
                "series": [{"name": "Cal", "x": [0.1, 0.5, 0.9], "y": [0.12, 0.52, 0.88]}],
            },
            {
                "recipe": "pareto",
                "x_label": "Latency",
                "y_label": "Error",
                "points": [{"name": "A", "x": 1.0, "y": 0.4}, {"name": "B", "x": 2.0, "y": 0.2}],
            },
            {
                "recipe": "waterfall",
                "x_label": "Component",
                "y_label": "Metric",
                "steps": [
                    {"label": "Base", "value": 0.6, "kind": "total"},
                    {"label": "+A", "value": 0.12, "kind": "delta"},
                    {"label": "Full", "value": 0.72, "kind": "total"},
                ],
            },
            {
                "recipe": "raincloud",
                "x_label": "Group",
                "y_label": "Value",
                "groups": [
                    {"name": "Ctrl", "values": [1.0, 1.2, 0.9, 1.1]},
                    {"name": "Treat", "values": [1.6, 1.8, 1.5, 1.7]},
                ],
            },
        ],
    }, outdir)
    assert (outdir / "output.pdf").is_file()
    assert (outdir / "panel_layout.json").is_file()


# ---------------- 3. DeepMind pipeline linkage (archive + meta-critique + parallel) ----------------

def test_meta_critique_archive_sync_and_parallel_group_execution(tmp_path: Path, monkeypatch):
    # 3a. append_meta_critique accumulates entries cleanly
    ws = tmp_path / "meta_ws"
    ws.mkdir()
    ideas_mod.append_meta_critique(ws, {"idea_id": "2.5", "failure_mode": "L1_counterexample", "recommendation": "tighten assumption"})
    ideas_mod.append_meta_critique(ws, {"idea_id": "14", "failure_mode": "weak_ablation", "recommendation": "add seed variance"})
    loaded = ideas_mod.load_meta_critique(ws)
    assert loaded and loaded["total_critiques"] == 2
    assert set(loaded["recurring_failure_modes"]) == {"L1_counterexample", "weak_ablation"}

    # 3b. CandidateArchive synced at 6b boundary & injected as hints in 6c
    arch_ws = tmp_path / "arch_ws"
    k = pipe_mod.Kernel(arch_ws)
    k.start("ARC1", "test archive wiring", "lite", host="mock", human_skip=True)
    exp_dir = arch_ws / "experiments" / "toy" / "cand1"
    exp_dir.mkdir(parents=True)
    (exp_dir / "RESULT.json").write_text(json.dumps({
        "id": "cand1", "score": 0.87, "mechanism": "sparse_attn", "complexity": 1.5
    }))
    k._sync_candidate_archive("6b")
    assert (arch_ws / ".sciforge" / "audits" / "CANDIDATE_ARCHIVE.json").is_file()
    loaded_arch = archive_mod.CandidateArchive.load(arch_ws)
    assert "cand1" in loaded_arch.as_dict()["pareto_ids"]

    # 3c. SCIFORGE_ENABLE_PARALLEL=1 executes [7, 8, 9] parallel group in Kernel.step()
    pws = tmp_path / "par_ws"
    kp = pipe_mod.Kernel(pws)
    kp.start("PAR1", "parallel audit test", "lite", host="mock", human_skip=True)
    # Seed REP + PROBLEM_HASH + minimal audits so phases 7, 8, 9 pass gates
    kp.step()  # 0
    (pws / ".sciforge" / "verdicts" / "VERIFICATION_ROUTING.json").write_text(json.dumps({
        "schema_version": "1.0", "route": "theory-only", "evidence_type": "symbolic",
        "rationale": "symbolic proof", "na_verdicts": []
    }))
    # Force current_phase to head of [7, 8, 9] after mock writes minimal phase 7/8 files
    kp.rs.update(phase="7")
    kp.rs.write()
    (pws / ".sciforge" / "audits").mkdir(parents=True, exist_ok=True)
    (pws / ".sciforge" / "audits" / "REP.json").write_text(json.dumps({
        "schema_version": "1.0", "objectives": []
    }))
    (pws / ".sciforge" / "verdicts" / "METHOD_REGISTRY.json").write_text(json.dumps({
        "schema_version": "1.0", "status": "PASS"
    }))
    (pws / ".sciforge" / "verdicts" / "FORMAL_VERIFICATION.json").write_text(json.dumps({
        "schema_version": "1.0", "status": "PASS"
    }))
    (pws / ".sciforge" / "host").mkdir(parents=True, exist_ok=True)
    (pws / ".sciforge" / "host" / "mock_script.json").write_text(json.dumps({
        "7": {
            "verdict": "PASS",
            "files": {
                ".sciforge/verdicts/LEAKAGE_AUDIT.json": {"schema_version": "1.0", "status": "PASS", "critical_hits": 0},
                ".sciforge/audits/LEAKAGE_AUDIT.md": "# Clean\n",
            },
        },
        "8": {
            "verdict": "PASS",
            "files": {
                ".sciforge/verdicts/LOGIC_VERIFICATION.json": {"schema_version": "1.0", "status": "PASS", "fatal_count": 0, "critical_count": 0},
                ".sciforge/audits/LOGIC_VERIFICATION.md": "# Clean\n",
            },
        },
    }))
    monkeypatch.setenv("SCIFORGE_ENABLE_PARALLEL", "1")
    monkeypatch.setattr(kp, "commit_boundary", lambda pid, v: (
        kp.rs.update(phase=kp.graph.nxt(pid, kp.routing()) or "10") or kp.rs.write() or {"committed": True, "next": kp.graph.nxt(pid, kp.routing()), "budget": kp.budget, "breach": None}
    ))
    par_res = kp.step()
    assert par_res["status"] == "advanced"
    assert par_res["parallel_group"] == ["7", "8", "9"]
    assert kp.rs.data["current_phase"] == "10"


# ---------------- 4. Class N anti-engineering-report leakage gate ----------------

def test_leakage_scan_class_n_flags_engineering_report_and_passes_academic_prose(tmp_path: Path):
    ws = tmp_path / "paper_ws"
    (ws / "paper").mkdir(parents=True)
    (ws / ".sciforge" / "verdicts").mkdir(parents=True)
    tex = ws / "paper" / "main.tex"

    tex.write_text(
        "\\section{Results}\nIn this technical report, we executed the evaluation script and sanity checks passed.\n",
        encoding="utf-8",
    )
    rc = leakage_scan.main([str(ws), "--write-verdict"])
    assert rc == 2
    verdict = json.loads((ws / "paper" / "LEAKAGE_SCRUB.json").read_text())
    assert verdict["status"] == "FAIL"
    assert "N" in verdict["classes_seen"]
    st_val, notes = validate_verdicts.validate_json_file("LEAKAGE_SCRUB.json", ws / "paper" / "LEAKAGE_SCRUB.json")
    assert st_val == "PASS", notes

    tex.write_text(
        "\\section{Results}\nSparse attention cuts quadratic memory growth by 61\\% across five held-out benchmarks.\n",
        encoding="utf-8",
    )
    assert leakage_scan.main([str(ws), "--write-verdict"]) == 0
