"""Regression tests for agentskills.io standard compliance, portable multi-skill
export, CLI pass-through parity, bundle nested metadata parsing, PUCT backprop,
and markdown fence hygiene.

stdlib + pytest only; nothing touches the network or mutates the repo.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = REPO_ROOT / "scripts"

if sys.version_info < (3, 10):
    pytest.skip("kernel and skills_tool require Python >= 3.10", allow_module_level=True)

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
if str(REPO_ROOT / "kernel") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "kernel"))

import skills_tool  # noqa: E402
from sciforge import bundle  # noqa: E402
from sciforge.evolve import Domain, PUCT, Patch  # noqa: E402


# ---------------- 1. agentskills.io compliance & discovery sync ----------------

def test_repo_passes_standard_skills_check():
    ok, messages = skills_tool.check_skills(REPO_ROOT)
    assert ok, "\n".join(messages)
    assert any("29 SKILL.md" in m for m in messages), messages
    assert any("28/28 skills" in m for m in messages), messages


def test_every_skill_frontmatter_uses_only_spec_keys_and_bounds():
    all_md = [REPO_ROOT / "SKILL.md", *skills_tool.discover_sub_skills(REPO_ROOT)]
    assert len(all_md) == 29
    pkg_ver = json.loads((REPO_ROOT / "package.json").read_text())["version"]
    for md in all_md:
        fm, _body, errs = skills_tool.parse_frontmatter(md.read_text(encoding="utf-8"))
        assert not errs, (md, errs)
        assert set(fm) <= skills_tool.SPEC_ALLOWED_TOP_KEYS, (md, set(fm))
        assert 2 <= len(fm["name"]) <= 64
        assert 1 <= len(fm["description"]) <= 1024, (md, len(fm["description"]))
        assert fm.get("metadata", {}).get("version") == pkg_ver, md


def test_skills_check_rejects_non_standard_keys_long_desc_and_missing_sync(tmp_path: Path):
    # Minimal synthetic repo with a deliberately broken skill
    (tmp_path / "package.json").write_text('{"version": "1.8.0"}')
    (tmp_path / "SKILL.md").write_text(
        "---\nname: demo-root\ndescription: " + ("x" * 1025) + "\nextra_key: bad\n---\n# Root\n"
    )
    sub = tmp_path / "skills" / "support" / "demo-skill"
    sub.mkdir(parents=True)
    (sub / "SKILL.md").write_text(
        "---\nname: demo-skill\ndescription: \"Valid short description.\"\n---\n# Demo\n"
    )
    ok, messages = skills_tool.check_skills(tmp_path)
    assert not ok
    joined = "\n".join(messages)
    assert "non-standard top-level frontmatter key" in joined
    assert "exceeds agentskills.io limit of 1024" in joined
    assert ".agents/skills" in joined

    # Fixing root SKILL.md + running sync makes the synthetic repo pass
    (tmp_path / "SKILL.md").write_text(
        "---\nname: demo-root\ndescription: \"Short valid description.\"\n"
        "metadata:\n  version: \"1.8.0\"\n---\n# Root\n"
    )
    skills_tool.sync_discovery(tmp_path)
    ok2, messages2 = skills_tool.check_skills(tmp_path)
    assert ok2, messages2


# ---------------- 2. portable self-contained skill exporter ----------------

@pytest.mark.parametrize("skill_name", ["citation-audit", "paper-writing", "unified-plotting", "auto-pipeline"])
def test_export_agentskills_profile_is_self_contained(tmp_path: Path, skill_name: str):
    rep = skills_tool.export_skills(
        REPO_ROOT,
        tmp_path / "out",
        skill_names=[skill_name],
        profile="agentskills",
        checksums=True,
    )
    assert rep["ok"], rep["errors"]
    assert rep["exported"] == 1
    pkg_dir = Path(rep["skills"][0]["path"])
    assert (pkg_dir / "SKILL.md").is_file()
    assert rep["skills"][0]["references"], f"{skill_name} should vendor shared references"
    assert skills_tool.verify_exported_skill(pkg_dir, profile="agentskills") == []
    assert (tmp_path / "out" / "SHA256SUMS").is_file()


def test_exported_intake_triage_runs_standalone_outside_repo(tmp_path: Path):
    exp_out = tmp_path / "exported"
    rep = skills_tool.export_skills(
        REPO_ROOT, exp_out, skill_names=["intake-triage"], profile="agentskills"
    )
    assert rep["ok"], rep["errors"]
    script = exp_out / "intake-triage" / "scripts" / "intake_triage.py"
    assert script.is_file()
    ws = tmp_path / "user_ws"
    ws.mkdir()
    (ws / "problem.md").write_text("Test standalone intake triage.", encoding="utf-8")
    p = subprocess.run(
        [sys.executable, str(script), str(ws), "--write"],
        capture_output=True, text=True, timeout=30,
    )
    assert p.returncode == 0, p.stderr + p.stdout
    assert (ws / ".sciforge" / "audits" / "INTAKE_MANIFEST.json").is_file()


def test_export_portable_md_all_skills_zero_errors_and_no_script_fences(tmp_path: Path):
    out_dir = tmp_path / "portable"
    rep = skills_tool.export_skills(
        REPO_ROOT,
        out_dir,
        export_all=True,
        profile="portable-md",
        minimal_frontmatter=True,
        checksums=True,
    )
    assert rep["ok"], rep["errors"]
    assert rep["exported"] == 28

    for info in rep["skills"]:
        sdir = Path(info["path"])
        assert skills_tool.verify_exported_skill(sdir, profile="portable-md") == []
        skill_txt = (sdir / "SKILL.md").read_text(encoding="utf-8")
        fm, _body, errs = skills_tool.parse_frontmatter(skill_txt)
        assert not errs
        assert set(fm) == {"name", "description"}
        # Zero executable runtime fences anywhere inside portable-md export
        for md in sdir.rglob("*.md"):
            for line in md.read_text(encoding="utf-8").splitlines():
                assert not skills_tool.RUNTIME_FENCE_RE.match(line), (md, line)


# ---------------- 3. bundle.py nested metadata parsing ----------------

def test_bundle_reads_nested_metadata_role_and_version(tmp_path: Path, monkeypatch):
    sk = tmp_path / "skills" / "demo" / "SKILL.md"
    sk.parent.mkdir(parents=True)
    sk.write_text(
        "---\n"
        "name: demo\n"
        "description: \"Demo skill.\"\n"
        "license: MIT\n"
        "metadata:\n"
        "  version: \"1.8.0\"\n"
        "  type: meta-skill\n"
        "  role: computation-sandbox\n"
        "---\n# Demo\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(bundle, "REPO_ROOT", tmp_path)
    meta = bundle._skill_frontmatter("skills/demo/SKILL.md")
    assert meta["name"] == "demo"
    assert meta["version"] == "1.8.0"
    assert meta["role"] == "computation-sandbox"
    assert meta["description"] == "Demo skill."


# ---------------- 4. CLI parity & bin/sciforge.js routing ----------------

def test_cli_parity_between_node_wrapper_and_kernel_cli():
    assert skills_tool.check_cli_parity(REPO_ROOT) == []


def test_sciforge_js_help_matches_package_version_and_forwards_commands():
    pkg_ver = json.loads((REPO_ROOT / "package.json").read_text())["version"]
    proc = subprocess.run(
        ["node", str(REPO_ROOT / "bin" / "sciforge.js"), "--help"],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert f"v{pkg_ver}" in proc.stdout
    for cmd in ("memory", "sota", "fork", "ledger", "evolution-gains", "skills"):
        assert cmd in proc.stdout

    for sub in ("memory", "sota", "fork", "ledger", "cache", "proxy", "evolution-gains", "skills"):
        r = subprocess.run(
            ["node", str(REPO_ROOT / "bin" / "sciforge.js"), sub, "--help"],
            capture_output=True, text=True, timeout=30,
        )
        assert r.returncode == 0, f"sciforge {sub} --help failed: {r.stderr}"


# ---------------- 5. PUCT backprop score propagation fix ----------------

def test_puct_backprop_propagates_subtree_q_without_corrupting_intrinsic_score():
    class DummyDomain(Domain):
        def score(self, patch: Patch) -> dict:
            return {"score": 0.5}

    eng = PUCT(DummyDomain(), c=1.0)
    eng.expand(-1, Patch({"ops": []}), prior=1.0)   # idx 0: root
    eng.backprop(0, 0.2)
    eng.expand(0, Patch({"ops": []}), prior=0.5)    # idx 1: child A
    eng.backprop(1, 0.3)
    eng.expand(1, Patch({"ops": []}), prior=0.5)    # idx 2: grandchild of A with breakthrough
    eng.backprop(2, 0.95)

    # Backed-up subtree q propagates to ancestors for PUCT selection...
    assert eng.nodes[2]["q"] == pytest.approx(0.95)
    assert eng.nodes[1]["q"] == pytest.approx(0.95)
    assert eng.nodes[0]["q"] == pytest.approx(0.95)
    # ...while each node's intrinsic candidate score stays untouched so _best()
    # always returns the actual winning candidate, never its lower-scoring parent.
    assert eng.nodes[0]["score"] == pytest.approx(0.2)
    assert eng.nodes[1]["score"] == pytest.approx(0.3)
    assert eng.nodes[2]["score"] == pytest.approx(0.95)
    assert eng.nodes[0]["visits"] == 3
    assert eng.nodes[1]["visits"] == 2
    assert eng.nodes[2]["visits"] == 1

    # Lower sibling score must not overwrite backed-up max q on ancestors
    eng.expand(0, Patch({"ops": []}), prior=0.5)    # idx 3: weak child B
    eng.backprop(3, 0.1)
    assert eng.nodes[3]["score"] == pytest.approx(0.1)
    assert eng.nodes[3]["q"] == pytest.approx(0.1)
    assert eng.nodes[0]["q"] == pytest.approx(0.95)
    assert eng.nodes[0]["score"] == pytest.approx(0.2)


# ---------------- 6. Markdown code-fence hygiene ----------------

@pytest.mark.parametrize("rel", ["README.md", "README.zh.md", "AGENT_GUIDE.md", "SKILL.md"])
def test_canonical_docs_have_balanced_code_fences(rel: str):
    lines = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()
    fences = [i + 1 for i, ln in enumerate(lines) if ln.lstrip().startswith("```")]
    assert len(fences) % 2 == 0, f"{rel} has odd number of ``` fences at lines {fences}"
    # No two consecutive bare ``` closing fences
    for a, b in zip(fences, fences[1:]):
        assert not (b == a + 1 and lines[a - 1].strip() == "```" and lines[b - 1].strip() == "```"), (
            f"{rel}: duplicate consecutive closing fence at lines {a}-{b}"
        )


def test_all_sub_skill_markdown_files_have_balanced_code_fences():
    for md in skills_tool.discover_sub_skills(REPO_ROOT):
        lines = md.read_text(encoding="utf-8").splitlines()
        fences = [i + 1 for i, ln in enumerate(lines) if ln.lstrip().startswith("```")]
        assert len(fences) % 2 == 0, (
            f"{md.relative_to(REPO_ROOT)} has odd number of ``` fences at lines {fences}"
        )
