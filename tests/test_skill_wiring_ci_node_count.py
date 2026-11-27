"""Node-count consistency check in scripts/ci_check.py (v1.8.1).

The root cause of the "two meta-skills were never wired in" event was not that
nobody noticed — it is that nothing could notice. The same blindness applies to
the pipeline's node count: "26-node DAG" is pinned in ~24 files and nothing
compared any of them with the executable topology in
kernel/config/phasegraph.json, so a phase added to (or dropped from) the graph
left every one of those claims silently stale. scripts/ci_check.py only
validated the version number.

This file pins the new check in both directions (agreeing docs PASS, a
deliberately broken claim FAILs) and pins the regex's precision, because a
check that false-FAILs on the repo's figure/diagram contracts ("d2 (5+ nodes)",
"≤ 4 nodes, trivial") would just get disabled.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

if sys.version_info < (3, 10):
    pytest.skip("ci_check helpers are plain stdlib", allow_module_level=True)

sys.path.insert(0, str(REPO_ROOT / "scripts"))

import ci_check  # noqa: E402

GRAPH_REL = "kernel/config/phasegraph.json"


# ---------------- the real repo agrees ----------------

def test_real_repo_passes_node_count_check():
    ok, messages = ci_check.check_node_count(REPO_ROOT)
    assert ok, messages
    assert any("encodes 26 nodes" in m for m in messages), messages


@pytest.mark.parametrize("line", [
    "d2 is preferred for complex diagrams (5+ nodes).",
    "AI-direct SVG demoted to ≤ 4 nodes, trivial.",
    "| 5-20 nodes, architecture/flow/pipeline | **d2** |",
    "AI-Direct SVG (≤4-node trivial ONLY — v3.5 demoted)",
    "21 was the pre-v1.5.0 node count; the topology is unchanged.",
    "**D1 节点注册 + fork** (`kernel/sciforge/nodes.py`).",
    "8 节点链被物化成 65 条全互连毛线",
    "**Complexity budgets**: ≤9 nodes / ≤12 edges / focus.",
])
def test_claim_regex_is_precise_about_figure_topology(line):
    assert ci_check._node_count_claims(line) == [], line


@pytest.mark.parametrize("line,expected", [
    ("`/auto-pipeline` — single entry point, 26-node DAG research loop", [26]),
    ("| **State machine** | phasegraph.json encodes the 26-node DAG |", [26]),
    ("4. **Routing proposal** — for each of the 26 nodes (read "
     "`kernel/config/phasegraph.json`)", [26]),
    ("流水线已能端到端产出论文，26 节点全跑通", [26]),
    ("# Auto Pipeline (SciForge-OSS — Single-Question, 26-Node DAG Loop)", [26]),
    ("**One pipeline shape** — 26 nodes, invariant order", [26]),
])
def test_claim_regex_finds_the_real_claims(line, expected):
    assert [c for _ln, c in ci_check._node_count_claims(line)] == expected


# ---------------- a synthetic repo: both directions ----------------

def _mini_repo(root: Path, node_count: int, claim: str | None = "26-node") -> Path:
    """A repo-shaped root: a graph with `node_count` phases + every pinned doc.

    `claim` is the node-count wording used both in the graph's own
    source_contract and in each pinned doc; None writes no claim anywhere.
    """
    contract = "skills/orchestrator/auto-pipeline/SKILL.md"
    if claim:
        contract += f" ({claim} DAG)"
    spec = {"schema_version": "1.0", "source_contract": contract,
            "phases": [{"id": str(i), "name": f"p{i}", "skill": None,
                        "mode": "MUST", "next": "DONE"} for i in range(node_count)]}
    (root / GRAPH_REL).parent.mkdir(parents=True, exist_ok=True)
    (root / GRAPH_REL).write_text(json.dumps(spec))
    (root / "package.json").write_text('{"version": "1.8.0"}')
    body = (f"# doc\nThe pipeline is a {claim} DAG research loop.\n"
            if claim else "# doc\nno topology claim here\n")
    for rel in ci_check.NODE_COUNT_PINNED_DOCS:
        doc = root / rel
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text(body)
    return root


def test_agreeing_docs_pass(tmp_path):
    root = _mini_repo(tmp_path, node_count=26, claim="26-node")
    ok, messages = ci_check.check_node_count(root)
    assert ok, messages
    assert any("encodes 26 nodes" in m for m in messages)


def test_docs_lagging_the_graph_fail(tmp_path):
    """The failure this check exists for: the graph grew, the docs did not."""
    root = _mini_repo(tmp_path, node_count=27, claim="26-node")
    ok, messages = ci_check.check_node_count(root)
    assert not ok
    assert any("SKILL.md:2 claims 26 nodes" in m and "encodes 27" in m
               for m in messages), messages
    # the graph's own self-description is caught too — it lives in the file
    # being edited, so it is the claim most likely to be forgotten
    assert any("phasegraph.json" in m and "claims 26" in m for m in messages), messages


def test_docs_ahead_of_the_graph_fail(tmp_path):
    """The mirror case: a phase was dropped and the docs still promise it."""
    root = _mini_repo(tmp_path, node_count=25, claim="26-node")
    ok, messages = ci_check.check_node_count(root)
    assert not ok
    assert any("claims 26 nodes" in m and "encodes 25" in m for m in messages)


def test_deleted_claim_in_a_pinned_doc_fails(tmp_path):
    """A silently deleted claim is the same drift wearing a disguise."""
    root = _mini_repo(tmp_path, node_count=26, claim="26-node")
    (root / "SKILL.md").write_text("# X\n\nThe pipeline is a research loop.\n")
    ok, messages = ci_check.check_node_count(root)
    assert not ok
    assert any("SKILL.md: no node-count claim" in m for m in messages), messages


def test_a_pinned_doc_that_vanishes_fails(tmp_path):
    root = _mini_repo(tmp_path, node_count=26, claim="26-node")
    (root / "SKILL.md").unlink()
    ok, messages = ci_check.check_node_count(root)
    assert not ok
    assert any("SKILL.md: missing" in m for m in messages), messages


def test_a_graph_that_stops_pinning_the_count_anywhere_fails(tmp_path):
    root = _mini_repo(tmp_path, node_count=26, claim=None)
    ok, messages = ci_check.check_node_count(root)
    assert not ok
    assert any("no document in the repo pins" in m for m in messages), messages


def test_missing_or_broken_graph_fails(tmp_path):
    ok, messages = ci_check.check_node_count(tmp_path)
    assert not ok and any("not found" in m for m in messages), messages
    (tmp_path / GRAPH_REL).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / GRAPH_REL).write_text("{ not json")
    ok, messages = ci_check.check_node_count(tmp_path)
    assert not ok and any("unreadable" in m for m in messages), messages


def test_the_check_is_registered_in_the_ci_entry_point():
    src = (REPO_ROOT / "scripts" / "ci_check.py").read_text()
    assert '"node-count": lambda: check_node_count(root),' in src


def test_fenced_examples_are_not_claims():
    """Documentation EXAMPLES of the wording must not count as claims — same
    rule markdown-links already applies to example links."""
    text = "```\nthe 21-node DAG\n```\n\nthe 26-node DAG\n"
    stripped = ci_check._strip_code_fences(text)
    assert [c for _ln, c in ci_check._node_count_claims(stripped)] == [26]
    assert ci_check._node_count_claims(text) == [(2, 21), (5, 26)]  # raw text is not stripped


def test_local_run_workspaces_are_skipped(tmp_path):
    """runs/ is gitignored and its docs record a PAST run; a stale one must not
    be an unfixable CI failure (that is how a check gets disabled)."""
    root = _mini_repo(tmp_path, node_count=26, claim="26-node")
    run_doc = root / "runs" / "OLD" / "AGENT_DOC.md"
    run_doc.parent.mkdir(parents=True)
    run_doc.write_text("# old run\nthe pipeline ran as a 21-node DAG loop\n")
    ok, messages = ci_check.check_node_count(root)
    assert ok, messages
    # ...but it IS scanned when the run dir is not skipped
    assert ci_check.NODE_COUNT_SKIP_PREFIXES == ("runs/",)
