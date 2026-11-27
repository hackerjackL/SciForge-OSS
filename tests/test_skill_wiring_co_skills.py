"""Co-skill wiring for the dynamic-sandbox / dynamic-tooling meta-skills (v1.8.1).

Why this file exists: both meta-skills were already named as references by
their real consumers — theory-derivation Step 10 ("Notify Downstream"),
experiment-execution (toy-mode execution + See Also), auto-pipeline:591 — but
nothing executable ever loaded them, so the wiring lived only in prose. This
pins the fix:

  1. `skill` (single string) still works; `skills` (list) is the co-skill form;
  2. phases 6a/6b/6c declare the co-skills their consumers already assume;
  3. the phase bundle names them (pointer-load: metadata, never inlined body)
     and recites dynamic-tooling's dep_gate scope ruling;
  4. routing and node count are untouched — no phase was added;
  5. rep.compile_rep is provably blind to the new field;
  6. the dep_gate ruling is tested in both directions against the real,
     unmodified gate.

stdlib + pytest only; nothing here touches the network.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = REPO_ROOT / "kernel" / "config" / "phasegraph.json"
DEP_GATE = REPO_ROOT / "scripts" / "dep_gate.py"

if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10 (X | Y syntax)", allow_module_level=True)

sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge import bundle, skills_pack  # noqa: E402
from sciforge.pipeline import PhaseGraph  # noqa: E402
from sciforge.rep import compile_rep  # noqa: E402

# ---------------- the wiring as declared ----------------

PRIMARY_BY_PHASE = {
    "6a": "skills/support/theory-derivation/SKILL.md",
    "6b": "skills/support/experiment-execution/SKILL.md",
    "6c": "skills/support/experiment-execution/SKILL.md",
}
SANDBOX = "skills/meta-skills/dynamic-sandbox/SKILL.md"
TOOLING = "skills/meta-skills/dynamic-tooling/SKILL.md"
EXPECTED_CO_SKILLS = {
    "6a": [PRIMARY_BY_PHASE["6a"], SANDBOX],
    "6b": [PRIMARY_BY_PHASE["6b"], SANDBOX, TOOLING],
    "6c": [PRIMARY_BY_PHASE["6c"], SANDBOX, TOOLING],
}

# The 26-node topology, pinned. Adding or dropping a node is a decision with
# seven-plus prose consequences (see scripts/ci_check.py's node-count check),
# so it must fail loudly here rather than silently re-shape the DAG.
EXPECTED_PHASE_IDS = [
    "0", "1", "1a", "1b", "4broad", "2", "2.5", "2.5b", "3", "4targeted", "5",
    "6", "6a", "6b", "6c", "7", "8", "9", "10", "11", "12", "13", "14", "15",
    "15.5", "16",
]
LINEAR_NEXT = {
    "0": "1", "1": "1a", "1a": "1b", "1b": "4broad", "4broad": "2", "2": "2.5",
    "2.5": "2.5b", "2.5b": "3", "3": "4targeted", "4targeted": "5", "5": "6",
    "6a": "6b", "6b": "6c", "6c": "7", "7": "8", "8": "9", "9": "10", "10": "11",
    "11": "12", "12": "13", "13": "14", "14": "15", "15": "15.5", "15.5": "16",
    "16": None,  # terminal
}
# phase 6 is the only route-sensitive node; "<unset>" is the no-routing call,
# "<unknown>" an unrecognised route (both fall back to theory-only).
ROUTE_NEXT = {"6": {"<unset>": "6b", "theory-only": "6a",
                    "experiment-first": "6b", "hybrid": "6a",
                    "<unknown>": "6a"}}
ROUTE_VARIANTS = [None, "theory-only", "experiment-first", "hybrid", "no-such-route"]


def _graph() -> PhaseGraph:
    return PhaseGraph()


# ---------------- 1. backward compatibility of the shape ----------------

@pytest.mark.parametrize("phase,expected", [
    ({"skill": "a/SKILL.md"}, ["a/SKILL.md"]),                 # string form
    ({"skill": "a/SKILL.md", "skills": ["a/SKILL.md"]}, ["a/SKILL.md"]),
    ({"skill": "a/SKILL.md", "skills": ["a/SKILL.md", "b/SKILL.md"]},
     ["a/SKILL.md", "b/SKILL.md"]),                            # co-skill form
    ({"skill": "a/SKILL.md", "skills": "a/SKILL.md"}, ["a/SKILL.md"]),  # bare str
    ({"skills": ["a", "a", "b"]}, ["a", "b"]),                 # de-duplicated
    ({"skill": None}, []),                                     # kernel-native
    ({}, []),
])
def test_phase_skills_accepts_both_shapes(phase, expected):
    assert bundle.phase_skills(phase) == expected


def test_every_declared_skill_path_exists():
    """A co-skill that points at nothing would silently vanish from the bundle."""
    g = _graph()
    for pid in g.order:
        for rel in bundle.phase_skills(g.phases[pid]):
            assert (REPO_ROOT / rel).is_file(), f"{pid}: missing {rel}"


def test_co_skill_declarations_are_consistent():
    """`skills[0]` must equal `skill`: two answers to "what is this phase's
    contract" is exactly the kind of self-contradiction this round removes."""
    g = _graph()
    for pid, expected in EXPECTED_CO_SKILLS.items():
        assert bundle.phase_skills(g.phases[pid]) == expected, pid
        assert g.phases[pid]["skill"] == expected[0], pid
    for pid in g.order:
        skills = bundle.phase_skills(g.phases[pid])
        if "skills" in g.phases[pid]:
            assert g.phases[pid]["skill"] == skills[0], pid


def test_only_6a_6b_6c_declare_co_skills():
    g = _graph()
    declared = [pid for pid in g.order if len(bundle.phase_skills(g.phases[pid])) > 1]
    assert sorted(declared) == ["6a", "6b", "6c"]


# ---------------- 2. the bundle carries the co-skills ----------------

@pytest.mark.parametrize("pid", ["6a", "6b", "6c"])
def test_bundle_names_every_co_skill(pid):
    ws = Path(tempfile.mkdtemp())
    (ws / ".sciforge" / "refine-logs").mkdir(parents=True)
    text = bundle.build(ws, _graph().phases[pid], {"limits": {}}).read_text()
    for rel in EXPECTED_CO_SKILLS[pid]:
        assert rel in text, f"{pid} bundle does not carry {rel}"
    # pointer-load: metadata travels, the body does not
    assert bundle.CO_SKILLS_HEADING in text
    assert "role=computation-sandbox" in text
    if TOOLING in EXPECTED_CO_SKILLS[pid]:
        assert "role=tool-builder" in text
    else:
        assert "role=tool-builder" not in text


@pytest.mark.parametrize("pid", ["6b", "6c"])
def test_bundle_recites_the_dynamic_tooling_scope_ruling(pid):
    """The dep_gate裁断 must be readable at the phase that has to obey it."""
    ws = Path(tempfile.mkdtemp())
    (ws / ".sciforge" / "refine-logs").mkdir(parents=True)
    text = bundle.build(ws, _graph().phases[pid], {"limits": {}}).read_text()
    assert "### Scope ruling" in text
    assert TOOLING in text
    assert "dep_gate" in text and "WORKSPACE SOURCE" in text


def test_phase_without_co_skills_keeps_its_bundle_shape():
    """No co-skill => no Co-skills section: the pointer-load output for the
    other 23 phases is byte-for-byte what it was before this change."""
    ws = Path(tempfile.mkdtemp())
    (ws / ".sciforge" / "refine-logs").mkdir(parents=True)
    text = bundle.build(ws, _graph().phases["2"], {"limits": {}}).read_text()
    assert bundle.CO_SKILLS_HEADING not in text
    assert "Scope ruling" not in text
    assert "## Task" in text and "## Hard constraints" in text


def test_scope_rulings_come_from_the_graph_not_from_code():
    scopes = bundle.skill_scopes()
    assert set(scopes) == {TOOLING}          # "_comment" is filtered out
    assert scopes[TOOLING]["role"] == "tool-builder"
    assert "dep_gate" in scopes[TOOLING]["ruling"]


# ---------------- 3. frozen snapshot can carry co-skills ----------------

def test_skills_pack_stages_co_skills_into_the_frozen_snapshot():
    ws = Path(tempfile.mkdtemp())
    man = skills_pack.stage(ws, EXPECTED_CO_SKILLS["6b"])
    assert set(man) == {"experiment-execution", "dynamic-sandbox", "dynamic-tooling"}
    for rel in EXPECTED_CO_SKILLS["6b"]:
        sid = (REPO_ROOT / rel).parent.name
        assert (ws / ".sciforge" / "skills-snapshot" / sid / "SKILL.md").is_file()
    assert skills_pack.verify(ws)["integrity"] == "PASS"
    # frozen at host level too: an edit to the staged tree is an integrity FAIL
    victim = ws / ".sciforge" / "skills-snapshot" / "dynamic-tooling" / "SKILL.md"
    victim.chmod(0o644)
    victim.write_text(victim.read_text() + "\ntampered\n")
    assert skills_pack.verify(ws)["integrity"] == "FAIL"


def test_skills_pack_stage_has_no_production_caller():
    """Recorded, not fixed: `stage()` is reachable only from this test and
    tests/test_kernel.py. `cli.py` calls `verify()`, which therefore always
    answers NOT_STAGED in a real run because nothing ever stages. Wiring the
    frozen snapshot into the production path is a separate decision and is
    deliberately NOT made here."""
    callers = []
    for py in REPO_ROOT.rglob("*.py"):
        if any(part.startswith(".") for part in py.parts) or "tests" in py.parts:
            continue
        if "skills_pack.stage(" in py.read_text(errors="replace"):
            callers.append(py.relative_to(REPO_ROOT).as_posix())
    assert callers == [], f"stage() gained a production caller: {callers}"


# ---------------- 4/5. routing and node count: zero regression ----------------

def test_node_count_is_still_26():
    g = _graph()
    assert len(g.phases) == 26
    assert g.order == EXPECTED_PHASE_IDS


def test_routing_is_unchanged():
    g = _graph()
    for pid in g.order:
        if pid in ROUTE_NEXT:
            continue
        for route in ROUTE_VARIANTS:
            routing = None if route is None else {"route": route}
            assert g.nxt(pid, routing) == LINEAR_NEXT[pid], (pid, route)
    for pid, by_route in ROUTE_NEXT.items():
        for route in ROUTE_VARIANTS:
            key = "<unset>" if route is None else route
            expected = by_route.get(key, by_route["<unknown>"])
            routing = None if route is None else {"route": route}
            assert g.nxt(pid, routing) == expected, (pid, route)


def test_the_pinned_route_pins_from_test_kernel_still_hold():
    """tests/test_kernel.py:35-40 is the contract this change must not break."""
    g = _graph()
    assert g.phases["0"]["kernel_native"] is True
    assert g.nxt("6", {"route": "theory-only"}) == "6a"
    assert g.nxt("6", {"route": "experiment-first"}) == "6b"
    assert g.nxt("16", None) is None


def test_6a_to_6b_edge_survives():
    g = _graph()
    for route in ROUTE_VARIANTS:
        routing = None if route is None else {"route": route}
        assert g.nxt("6a", routing) == "6b"
        assert g.nxt("6b", routing) == "6c"


# ---------------- rep.compile_rep is blind to co-skills ----------------

def _strip_co_skills(graph_path: Path, dest: Path) -> Path:
    spec = json.loads(graph_path.read_text())
    for ph in spec["phases"]:
        ph.pop("skills", None)
    dest.write_text(json.dumps(spec))
    return dest


def test_compile_rep_output_is_identical_with_and_without_co_skills(tmp_path):
    """rep.compile_rep walks graph.order and would absorb a new phase on its
    own; the co-skill form adds no phase, so the compiled REP must not move."""
    ws = tmp_path / "ws"
    (ws / ".sciforge" / "audits").mkdir(parents=True)
    (ws / ".sciforge" / "verdicts").mkdir(parents=True)
    (ws / ".sciforge" / "verdicts" / "VERIFICATION_ROUTING.json").write_text(
        json.dumps({"route": "hybrid", "evidence_type": "numerical"}))
    with_skills = compile_rep(ws, _graph())
    without = compile_rep(ws, PhaseGraph(_strip_co_skills(
        GRAPH_PATH, tmp_path / "phasegraph_no_coskills.json")))
    with_skills.pop("compiled_at")
    without.pop("compiled_at")
    assert with_skills == without
    assert len(with_skills["objectives"]) == 26
    assert not any("skills" in obj for obj in with_skills["objectives"])


# ---------------- 6. the dep_gate ruling, both directions ----------------

def _run_dep_gate(ws: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(DEP_GATE), str(ws)],
                          capture_output=True, text=True, timeout=120)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


TOOL_SRC = '"""A tool authored by dynamic-tooling."""\n\n\ndef parse(data):\n    return {"ok": True}\n'


def test_ruling_positive_a_tool_authored_under_src_passes_dep_gate(tmp_path):
    """(b) positive direction: the tool is workspace source in the tree
    dep_gate already scans, imported as a sibling module."""
    _write(tmp_path / "src" / "my_tool.py", TOOL_SRC)
    _write(tmp_path / "src" / "run_experiment.py",
           "import json\nfrom my_tool import parse\n\n\n"
           "def main():\n    return parse({'x': 1})\n")
    proc = _run_dep_gate(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "PASS" in proc.stdout


def test_ruling_negative_a_tools_package_import_fails_dep_gate(tmp_path):
    """(b) negative direction: registering the tool as an importable package
    under tools/ is exactly what the 6b/6c dep_gate boundary rejects — which
    is why the ruling scopes the skill instead of loosening the gate."""
    _write(tmp_path / "tools" / "my_tool" / "my_tool.py", TOOL_SRC)
    _write(tmp_path / "src" / "run_experiment.py",
           "import json\nfrom tools.my_tool import parse\n\n\n"
           "def main():\n    return parse({'x': 1})\n")
    proc = _run_dep_gate(tmp_path)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "tools" in proc.stdout


def test_the_gate_files_were_not_touched_by_this_ruling():
    """The ruling is (b): scope the skill, never loosen the gate. If dep_gate
    or the dependency manifest grows a `tools` exemption, this fails and the
    ruling has silently become (a)."""
    gate = (DEP_GATE).read_text()
    assert '"tools"' not in gate and "'tools'" not in gate
    manifest = json.loads((REPO_ROOT / "kernel" / "config" / "dependencies.json").read_text())
    roots = {r for tier in manifest["python"].values() for r in tier}
    roots.add(r.split(".")[0] for r in list(roots))
    assert "tools" not in roots
