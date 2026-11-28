"""Closed-loop tests for the executable /intake-triage tool."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import intake_triage as it  # noqa: E402


def _ws(tmp_path, files: dict[str, str]) -> Path:
    for rel, txt in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return tmp_path


def test_bare_question(tmp_path):
    m = it.build(_ws(tmp_path, {"problem.md": "Does X cause Y?"}))
    assert m["shape"] == "bare-question"
    assert it.validate_manifest(m) == []
    assert m["phase_plan"]["6c"] == "re-run"


def test_draft_plus_evidence_routing(tmp_path):
    m = it.build(_ws(tmp_path, {
        "intake/draft.tex": "\\section{Intro}",
        "intake/results.json": json.dumps({"metric": "acc", "value": 0.9}),
        "intake/train.py": "print(1)",
        "intake/refs.bib": "@article{a}",
        "intake/run.log": "epoch 1 loss 0.3",
    }))
    classes = {c["class"] for c in m["census"]}
    assert {"draft_tex", "results", "code", "bibliography", "logs"} <= classes
    assert m["shape"] == "draft-plus-evidence"
    p = m["phase_plan"]
    assert p["12"] == "inherit-rewrite" and p["6c"] == "inherit" and p["6b"] == "inherit"
    for ph in it.ALWAYS_RERUN:
        assert p[ph] == "re-run"
    trust = {c["class"]: c["trust"] for c in m["census"]}
    assert trust["draft_tex"] == "narrative" and trust["results"] == "machine-verifiable"
    assert it.validate_manifest(m) == []


def test_request_ledger_bilingual_and_phase_mapping(tmp_path):
    m = it.build(_ws(tmp_path, {"intake/requirements.md": (
        "# 要求\n- 附录单独成PDF\n- 图表配色保持统一\n- Beat the SOTA baseline\n"
        "1. Use English throughout\n- 引用必须全部可解析\n")}))
    ph = {r["demand"]: r["phase"] for r in m["user_requests"]}
    assert len(ph) == 5
    assert ph["附录单独成PDF"] == "13"
    assert ph["图表配色保持统一"] == "11"
    assert ph["Beat the SOTA baseline"] == "10"
    assert ph["引用必须全部可解析"] == "15"
    assert m["suggested"]["claim_mode"] == "sota"
    assert [r["id"] for r in m["user_requests"]] == ["R1", "R2", "R3", "R4", "R5"]
    assert it.validate_manifest(m) == []


@pytest.mark.parametrize("text", ["run COMSOL for me please", "we recruit patients for a clinical trial",
                                  "需要做湿实验验证"])
def test_out_of_scope_flagged_and_exit_3(tmp_path, text):
    ws = _ws(tmp_path, {"problem.md": text})
    m = it.build(ws)
    assert m["scope"]["ok"] is False and m["scope"]["flags"]
    assert it.main([str(ws)]) == 3


def test_validator_rejects_gate_weakening():
    ids = it.phase_ids()
    base = {"schema_version": "1.0", "census": [], "user_requests": [],
            "phase_plan": {i: "re-run" for i in ids},
            "suggested": {"claim_mode": "sota", "discipline": "strict", "tier": "standard"}}
    assert it.validate_manifest(base, ids) == []
    for ph, val in (("10", "inherit"), ("15", "skip"), ("6c", "skip"), ("7", "inherit-rewrite")):
        bad = json.loads(json.dumps(base))
        bad["phase_plan"][ph] = val
        assert it.validate_manifest(bad, ids), (ph, val)
    bad = json.loads(json.dumps(base)); bad["phase_plan"]["999"] = "re-run"
    assert any("unknown phase" in e for e in it.validate_manifest(bad, ids))
    bad = json.loads(json.dumps(base)); bad["suggested"]["tier"] = "huge"
    assert it.validate_manifest(bad, ids)


def test_run_artifact_dirs_ignored(tmp_path):
    m = it.build(_ws(tmp_path, {"paper/old.tex": "x", "literature/a.md": "x", "problem.md": "Q?"}))
    assert [c["path"] for c in m["census"]] == ["problem.md"]


def test_cli_write_validate_roundtrip_and_rep_consumes(tmp_path):
    ws = _ws(tmp_path, {"intake/draft.md": "# draft", "intake/results.json": '{"metric":1}'})
    cli = [sys.executable, str(REPO / "kernel" / "sciforge" / "cli.py")]
    env_cwd = str(REPO / "kernel")
    r = subprocess.run([sys.executable, "-m", "sciforge.cli", "intake", "--workspace", str(ws), "--write"],
                       capture_output=True, text=True, cwd=env_cwd)
    assert r.returncode == 0, r.stderr + r.stdout
    assert (ws / ".sciforge/audits/INTAKE_MANIFEST.json").is_file()
    assert (ws / ".sciforge/audits/INTAKE_REPORT.md").is_file()
    r = subprocess.run([sys.executable, "-m", "sciforge.cli", "intake", "--workspace", str(ws), "--validate"],
                       capture_output=True, text=True, cwd=env_cwd)
    assert r.returncode == 0 and json.loads(r.stdout)["verdict"] == "PASS"
    # downstream consumer: REP reads phase_plan -> inherited flags
    sys.path.insert(0, str(REPO / "kernel"))
    from sciforge.rep import compile_rep
    rep = compile_rep(ws)
    inh = {o["phase"]: o["inherited"] for o in rep["objectives"]}
    assert inh["6c"] is True and inh["12"] is True and inh["10"] is False
    # .sciforge/verdicts/ is not eagerly created or polluted by intake_triage + data_profiler
    import data_profiler  # noqa: E402
    data_profiler.run(ws)
    assert not (ws / ".sciforge" / "verdicts").exists()
    (ws / ".sciforge" / "verdicts").mkdir(parents=True, exist_ok=True)
    vr = subprocess.run([sys.executable, str(REPO / "scripts" / "validate_verdicts.py"),
                         str(ws / ".sciforge" / "verdicts"), "--strict"],
                        capture_output=True, text=True)
    assert vr.returncode == 0, vr.stdout + vr.stderr
    # tampering is caught
    mf = ws / ".sciforge/audits/INTAKE_MANIFEST.json"
    d = json.loads(mf.read_text()); d["phase_plan"]["10"] = "skip"; mf.write_text(json.dumps(d))
    r = subprocess.run([sys.executable, "-m", "sciforge.cli", "intake", "--workspace", str(ws), "--validate"],
                       capture_output=True, text=True, cwd=env_cwd)
    assert r.returncode == 2
