"""Boundary pass-set unification: figure_gates / wrap_up_gates vs commit_boundary.

`commit_boundary()` (kernel/sciforge/pipeline.py) blocks a phase boundary on
`status not in ("PASS", "SKIP", "NOT_APPLICABLE")` — a THREE-state pass set,
because NOT_APPLICABLE is a first-class verdict state in this system:
scripts/validate_verdicts.py carries it in SIX_STATE_VERDICTS, pipeline.SEV
scores it, and the kernel itself EMITS it for a routing-skipped phase
("phase N/A on route", pipeline.run_phase -> Verdict("NOT_APPLICABLE")).

The two composite gates in kernel/sciforge/gates.py aggregated their
sub-checks against a TWO-state set ("PASS", "SKIP"), so a sub-check reporting
NOT_APPLICABLE would have been refused by wrap_up_gates / figure_gates while
the very same result was waved through by commit_boundary — one run, two
answers, depending on which aggregation you asked.

Reachability (verified while fixing — this was a LATENT divergence, not a live
bug). No sub-check of either composite gate can currently produce
NOT_APPLICABLE:
  * figure_gates: `embedded_via_renderer` maps a returncode to PASS/FAIL and
    `presentation` maps the "figure_style SKIP" stdout marker to
    SKIP/PASS/FAIL;
  * wrap_up_gates: `verdicts_complete` comes from gates.validate_verdicts()
    (exit code -> PASS/FAIL), `pipeline_audit` is hard-coded PASS/SKIP,
    `figures` is figure_gates (PASS/FAIL), and `s2_completeness_audit` /
    `workspace_hygiene` / `completion_truth` / `claim_anchors` each fold a
    stdout SKIP marker plus a returncode into SKIP/PASS/FAIL
    (scripts/s2_audit.py exits 2 only on FAIL; workspace_hygiene.py,
    completion_gate.py and claim_anchor_gate.py exit 0 on PASS/SKIP and 2 on
    FAIL — none has a NOT_APPLICABLE branch).

Both gates now aggregate against `gates.BOUNDARY_PASS`, the same set
commit_boundary enforces. These tests lock that in: the shared set, its
agreement with commit_boundary's filter, the behavioural consequence (a
NOT_APPLICABLE sub-check no longer blocks wrap-up), and the fact that every
other state still blocks.
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

if sys.version_info < (3, 10):
    pytest.skip("kernel requires Python >= 3.10", allow_module_level=True)

sys.path.insert(0, str(REPO_ROOT / "kernel"))

from sciforge import gates  # noqa: E402
from sciforge.pipeline import Kernel  # noqa: E402

# What gates.wrap_up_gates / gates.figure_gates look for when they fold a
# sub-gate's stdout + returncode into a status. Mirrors the markers the real
# scripts emit ("s2_audit SKIP", "hygiene SKIP", ...).
_SKIP_MARKERS = {
    "check_figure_embedding.py": (0, ""),
    "figure_style_gate.py": (0, "figure_style SKIP: no paper yet"),
    "s2_audit.py": (0, "s2_audit SKIP: no experiment claims to audit"),
    "workspace_hygiene.py": (0, "workspace_hygiene SKIP: not a run workspace yet"),
    "completion_gate.py": (0, "completion_gate SKIP: no RUNSTATE.json"),
    "claim_anchor_gate.py": (0, "claim_anchor SKIP: no claims file or no nodes yet"),
}


def _fake_run_py(markers: dict | None = None):
    """Stand-in for gates.run_py: every sub-gate exits cleanly and SKIPs."""
    table = dict(_SKIP_MARKERS if markers is None else markers)

    def _run(script: str, args: list):
        rc, out = table.get(Path(script).name, (0, ""))
        return SimpleNamespace(returncode=rc, stdout=out, stderr="")

    return _run


def _stub_subgates(monkeypatch, validate_status: str = "PASS"):
    """Hermetic wrap-up: all sub-gate scripts SKIP, verdicts validation
    reports `validate_status` (the status under test)."""
    monkeypatch.setattr(gates, "run_py", _fake_run_py())
    monkeypatch.setattr(
        gates, "validate_verdicts",
        lambda ws, **kw: {"gate": "validate_verdicts", "status": validate_status,
                          "note": "stubbed"})


# ---------------------------------------------------------------------------
# the shared pass set itself
# ---------------------------------------------------------------------------

def test_boundary_pass_is_the_three_state_set():
    assert gates.BOUNDARY_PASS == ("PASS", "SKIP", "NOT_APPLICABLE")


def test_pass_set_matches_commit_boundary_filter():
    """The two subsystems must block on the SAME states. This reads
    commit_boundary's source (never writes it) so a future drift in either
    direction fails here instead of silently re-splitting the criterion."""
    src = inspect.getsource(Kernel.commit_boundary)
    assert 'not in ("PASS", "SKIP", "NOT_APPLICABLE")' in src, (
        "commit_boundary's pass set drifted from gates.BOUNDARY_PASS — a "
        "boundary would commit on a state the composite gates refuse (or "
        "vice versa)")


# ---------------------------------------------------------------------------
# the aggregation uses the shared set (structural lock)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("func", [gates.figure_gates, gates.wrap_up_gates])
def test_composite_gates_aggregate_against_the_shared_pass_set(func):
    """figure_gates' own construction side cannot emit NOT_APPLICABLE (both of
    its checks fold a returncode / stdout marker into PASS/SKIP/FAIL), so the
    guard is locked structurally: the aggregation must reference the shared
    pass set, not a two-state literal."""
    src = inspect.getsource(func)
    assert "BOUNDARY_PASS" in src, f"{func.__name__} no longer aggregates against BOUNDARY_PASS"
    assert '("PASS", "SKIP")' not in src, (
        f"{func.__name__} reintroduced a two-state pass set that commit_boundary "
        "does not share")


# ---------------------------------------------------------------------------
# behaviour: NOT_APPLICABLE no longer blocks, everything else still does
# ---------------------------------------------------------------------------

def test_wrap_up_gates_not_applicable_subcheck_does_not_block(tmp_path, monkeypatch):
    _stub_subgates(monkeypatch, validate_status="NOT_APPLICABLE")
    r = gates.wrap_up_gates(tmp_path)
    assert r["status"] == "PASS"
    # the sub-check's own status is carried through, not rewritten
    assert r["checks"]["verdicts_complete"]["status"] == "NOT_APPLICABLE"
    # sensitivity: the pre-fix two-state predicate refuses exactly this input,
    # so this test fails on the old code
    assert not all(c["status"] in ("PASS", "SKIP") for c in r["checks"].values())


def test_wrap_up_gates_not_applicable_figure_verdict_does_not_block(tmp_path, monkeypatch):
    """The composite path: figure_gates' own result is a check inside
    wrap_up_gates, so a NOT_APPLICABLE figure verdict must not block wrap-up
    either (commit_boundary would commit it)."""
    _stub_subgates(monkeypatch, validate_status="PASS")
    monkeypatch.setattr(gates, "figure_gates",
                        lambda ws: {"gate": "figures_embedded_via_renderer",
                                    "status": "NOT_APPLICABLE", "checks": {}})
    r = gates.wrap_up_gates(tmp_path)
    assert r["status"] == "PASS"
    assert r["checks"]["figures"]["status"] == "NOT_APPLICABLE"


@pytest.mark.parametrize("bad", ["WARN", "PENDING", "BLOCKED", "FAIL", "ERROR"])
def test_wrap_up_gates_still_blocks_non_pass_states(tmp_path, monkeypatch, bad):
    """Unifying the pass set must not turn the gate into a rubber stamp:
    every state outside {PASS, SKIP, NOT_APPLICABLE} still blocks."""
    _stub_subgates(monkeypatch, validate_status=bad)
    r = gates.wrap_up_gates(tmp_path)
    assert r["status"] == "FAIL"
    assert r["checks"]["verdicts_complete"]["status"] == bad


def test_figure_gates_pass_skip_semantics_unchanged(tmp_path, monkeypatch):
    """Gate semantics are untouched: embedding rc=0 + presentation SKIP is a
    PASS, and either sub-gate failing still FAILs the composite."""
    monkeypatch.setattr(gates, "run_py", _fake_run_py())
    g = gates.figure_gates(tmp_path)
    assert g["status"] == "PASS"
    assert g["checks"]["embedded_via_renderer"]["status"] == "PASS"
    assert g["checks"]["presentation"]["status"] == "SKIP"

    monkeypatch.setattr(gates, "run_py", _fake_run_py(
        {"check_figure_embedding.py": (2, "figure f1 never embedded")}))
    assert gates.figure_gates(tmp_path)["status"] == "FAIL"

    monkeypatch.setattr(gates, "run_py", _fake_run_py(
        {"figure_style_gate.py": (2, "raster embed in body")}))
    assert gates.figure_gates(tmp_path)["status"] == "FAIL"


# ---------------------------------------------------------------------------
# reachability evidence, against the real sub-gate scripts
# ---------------------------------------------------------------------------

def test_real_subgates_never_report_not_applicable(tmp_path):
    """Running the REAL sub-gates over a bare workspace: every wrap-up check
    maps to PASS/SKIP/FAIL — none can be NOT_APPLICABLE, which is why the
    divergence was latent rather than live. The aggregate still FAILs on a
    manuscript-less workspace (figures), i.e. behaviour is unchanged."""
    r = gates.wrap_up_gates(tmp_path)
    statuses = {name: c["status"] for name, c in r["checks"].items()}
    assert set(statuses.values()) <= {"PASS", "SKIP", "FAIL"}, statuses
    assert r["status"] == "FAIL"
    assert statuses["figures"] == "FAIL"
