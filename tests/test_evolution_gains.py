"""Per-round RSI capability gains (ledger.evolution_gains).

The ledger module docstring has always claimed to be "the macro-level
selection signal the RSI layer needs (a skill patch that raises the FAIL
rate across runs is visible here, not just inside one run)" — but nothing
in the repository ever aggregated evolution runs: `EvolutionRun.run()`
returned one round's result to its caller and wrote an NDJSON trail, and
that was the end of the evidence. These tests pin the aggregator that now
makes that sentence true:

* every round yields best_score / held_out / probe verdict / disposition;
* deltas use the repo's own strict rule — a tie is NOT an improvement
  (s2/ladder.is_improvement, the same criterion the ladder gate enforces);
* absences (no probe event, no extension, no held_out) are recorded, never
  hidden — gate_all's UNPROTECTED lesson;
* the production ledger macro view rides along.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "kernel"))

from sciforge import ledger  # noqa: E402
from sciforge.s2.ladder import is_improvement  # noqa: E402  (the rule itself)


def _trail(ws: Path, ts: int, *, probe_ok=True, child_scores=(0.5, 0.7),
           final_event=None) -> Path:
    """One evolve_<ts>.ndjson trail in the shape EvolutionRun._emit writes."""
    sc = ws / ".sciforge"
    sc.mkdir(parents=True, exist_ok=True)
    evs = [{"seq": 1, "ts": float(ts), "kind": "probe", "discriminates": True,
            "headroom": True, "stable": True, "base": 0.5, "corrupt": 0.1,
            "ok": probe_ok}]
    for i, s in enumerate(child_scores):
        evs.append({"seq": 2 + i, "ts": float(ts + 1 + i), "kind": "expanded",
                    "parent_score": 0.4, "child_score": s, "algorithm": "puct"})
    evs.append({"seq": 90, "ts": float(ts + 9), "kind": "mutation_guarded",
                "rejected": [{"index": 0, "path": "kernel/x", "reason": "frozen_path"}],
                "proposed": 1})
    evs.append({"seq": 91, "ts": float(ts + 10), "kind": "mutator_summary",
                "mode": "demo_template", "disclosure": "demo_template:host_mode",
                "degraded": True, "calls": 3, "fallbacks": 1})
    if final_event:
        evs.append({"seq": 99, "ts": float(ts + 11), **final_event})
    p = sc / f"evolve_{ts}.ndjson"
    p.write_text("\n".join(json.dumps(e) for e in evs) + "\n", encoding="utf-8")
    return p


def _extension(ws: Path, run_id: str, *, status="MERGED", score=0.8,
               held_out=0.75, created_at=1000.0) -> Path:
    """One skill-extensions/<run_id>/meta.json landing record."""
    d = ws / ".sciforge" / "skill-extensions" / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps({
        "run_id": run_id, "score": score,
        "held_out": {"digest": "abc123", "score": held_out, "shard": "test"},
        "created_at": created_at, "status": status,
        "mutator": {"mode": "demo_template", "disclosure": "demo_template:host_mode"}},
    ), encoding="utf-8")
    return d


# ---------------------------------------------------------------------------
# one round = one fact row
# ---------------------------------------------------------------------------
def test_round_facts_carry_score_held_out_probe_and_disposition(tmp_path):
    _trail(tmp_path, 1_700_000_000)
    _extension(tmp_path, "evo_1", created_at=1_700_000_011)
    rows = ledger.evolution_rounds(tmp_path)
    assert len(rows) == 1
    r = rows[0]
    assert r["probe_ok"] is True
    assert r["probe"]["discriminates"] is True
    assert r["expansions"] == 2 and r["guarded_ops"] == 1
    assert r["best_score"] == 0.8 and r["best_score_source"] == "extension_meta"
    assert r["held_out_score"] == 0.75
    assert r["held_out"]["shard"] == "test"
    assert r["disposition"] == "merged"
    assert r["extension_run_id"] == "evo_1"
    assert r["extension_match"] == "time_window"
    assert r["unverified"] == []


def test_first_round_has_no_delta_and_gains_fills_it(tmp_path):
    _trail(tmp_path, 1_700_000_000)
    _extension(tmp_path, "evo_1", created_at=1_700_000_011)
    g = ledger.evolution_gains(tmp_path)
    assert g["rounds"][0]["delta_vs_prev"] is None
    assert g["summary"]["evolution_rounds"] == 1
    assert g["summary"]["dispositions"] == {"merged": 1}


def test_delta_uses_the_strict_improvement_rule(tmp_path):
    """The repo's own rule, pinned to the same function the ladder gate uses:
    ties are NOT improvements (ScientistTwo §3.2)."""
    assert is_improvement(0.8, 0.8) is False
    assert is_improvement(0.8, 0.80001) is True
    assert is_improvement(0.8, 0.7) is False
    base = 1_700_000_000
    scores = [0.8, 0.8, 0.85, 0.7]          # tie, real gain, regression
    for i, s in enumerate(scores):
        ts = base + i * 1000
        _trail(tmp_path, ts)
        _extension(tmp_path, f"evo_{i}", score=s, held_out=s - 0.05,
                   created_at=ts + 11)
    rows = ledger.evolution_rounds(tmp_path)
    assert [r["best_score"] for r in rows] == scores
    g = ledger.evolution_gains(tmp_path)
    deltas = [r["delta_vs_prev"] for r in g["rounds"]]
    assert deltas[0] is None                       # first round: no baseline
    assert deltas[1]["delta"] == 0.0
    assert deltas[1]["strict_improvement"] is False  # a tie is not a gain
    assert deltas[2]["delta"] == pytest.approx(0.05)
    assert deltas[2]["strict_improvement"] is True
    assert deltas[3]["strict_improvement"] is False
    assert deltas[3]["prev_round"] == rows[2]["round"]
    assert g["summary"]["strict_improvements"] == 1


def test_probe_rejected_round_is_visible_and_lands_nothing(tmp_path):
    """A flat scorer rejects the run before any expansion: that is a fact the
    macro signal must show, not a round that silently vanishes."""
    _trail(tmp_path, 1_700_000_000, probe_ok=False, child_scores=())
    r = ledger.evolution_rounds(tmp_path)[0]
    assert r["probe_ok"] is False
    assert r["expansions"] == 0
    assert r["best_score"] is None and r["best_score_source"] is None
    assert r["disposition"] == "not_landed"
    assert "no_extension_record" in r["unverified"]
    g = ledger.evolution_gains(tmp_path)
    assert g["summary"]["probe_rejections"] == 1


def test_round_without_extension_falls_back_to_trail_lower_bound(tmp_path):
    """Score below the landing threshold: no extension exists, so the best
    observable number is the trail's max child_score — a LOWER BOUND, and it
    must say so."""
    _trail(tmp_path, 1_700_000_000, child_scores=(0.3, 0.55))
    r = ledger.evolution_rounds(tmp_path)[0]
    assert r["best_score"] == 0.55
    assert r["best_score_source"] == "ndjson_max_child"
    assert "best_score_from_trail_lower_bound" in r["unverified"]
    assert "held_out_not_recorded" in r["unverified"]
    assert r["disposition"] == "not_landed"


def test_disposition_vocabulary_covers_landing_states(tmp_path):
    _trail(tmp_path, 1_700_000_000)
    _trail(tmp_path, 1_700_001_000)
    _trail(tmp_path, 1_700_002_000)
    _trail(tmp_path, 1_700_003_000)
    _extension(tmp_path, "evo_a", status="BRANCH_READY", created_at=1_700_000_011)
    _extension(tmp_path, "evo_b", status="PENDING_HUMAN_MERGE", created_at=1_700_001_011)
    _extension(tmp_path, "evo_c", status="ROLLED_BACK", created_at=1_700_002_011)
    rows = ledger.evolution_rounds(tmp_path)
    assert [r["disposition"] for r in rows[:3]] == [
        "branch_ready", "pending_human_merge", "rolled_back"]
    # a review branch is NOT a merge onto master — the honest middle state
    assert rows[3]["disposition"] == "not_landed"


def test_explicit_final_event_wins_over_the_time_window(tmp_path):
    """Future-proofing: when the evolve engine emits a final record naming its
    extension, the join is exact instead of heuristic."""
    ts = 1_700_000_000
    _trail(tmp_path, ts, final_event={"kind": "run_done", "status": "done",
                                      "best_score": 0.91, "run_id": "evo_777",
                                      "extension_run_id": "evo_777",
                                      "held_out": {"digest": "d", "score": 0.88,
                                                   "shard": "test"}})
    _extension(tmp_path, "evo_777", score=0.6, held_out=0.6, created_at=ts + 11)
    r = ledger.evolution_rounds(tmp_path)[0]
    assert r["best_score"] == 0.91 and r["best_score_source"] == "final_event"
    assert r["held_out_score"] == 0.88
    assert r["extension_match"] == "explicit"
    assert r["disposition"] == "merged"


def test_unmatched_extension_is_counted_not_silently_dropped(tmp_path):
    _trail(tmp_path, 1_700_000_000)
    _extension(tmp_path, "evo_orphan", created_at=1.0)   # predates every trail
    r = ledger.evolution_rounds(tmp_path)[0]
    assert r["extension_match"] == "none"
    g = ledger.evolution_gains(tmp_path)
    assert g["unmatched_extensions"] == 1
    assert "extensions_without_trail" in g["unverified"]


# ---------------------------------------------------------------------------
# where the trails actually live
# ---------------------------------------------------------------------------
def test_scratch_checkout_layout_is_scanned(tmp_path):
    """`sciforge-kernel evolve` writes trails inside the scratch clone."""
    scratch = tmp_path / "checkout_1700000000" / ".sciforge"
    scratch.mkdir(parents=True)
    (scratch / "evolve_1700000000.ndjson").write_text(json.dumps(
        {"seq": 1, "ts": 1.0, "kind": "probe", "ok": True}) + "\n", encoding="utf-8")
    _extension(tmp_path, "evo_x", created_at=2.0)
    rows = ledger.evolution_rounds(tmp_path)
    assert len(rows) == 1
    assert rows[0]["probe_ok"] is True


def test_external_evo_workspace_is_scanned(tmp_path):
    """The default layout (kernel/config/evolve.json evo_workspace) keeps the
    trails OUTSIDE the archive; the aggregator must still find them."""
    evo = tmp_path / "evo"
    scratch = evo / "checkout_1" / ".sciforge"
    scratch.mkdir(parents=True)
    (scratch / "evolve_42.ndjson").write_text(json.dumps(
        {"seq": 1, "ts": 5.0, "kind": "probe", "ok": True}) + "\n", encoding="utf-8")
    _extension(tmp_path, "evo_y", created_at=6.0)
    rows = ledger.evolution_rounds(tmp_path, evo_workspace=evo)
    assert len(rows) == 1 and rows[0]["round"] == "evolve_42"


def test_corrupt_trail_lines_are_skipped(tmp_path):
    sc = tmp_path / ".sciforge"
    sc.mkdir(parents=True)
    (sc / "evolve_1.ndjson").write_text(
        '{"seq": 1, "ts": 1.0, "kind": "probe", "ok": true}\n'
        'not json at all\n\n', encoding="utf-8")
    rows = ledger.evolution_rounds(tmp_path)
    assert len(rows) == 1 and rows[0]["probe_ok"] is True


# ---------------------------------------------------------------------------
# the macro view: rounds + production ledger together
# ---------------------------------------------------------------------------
def _run(root: Path, name: str) -> Path:
    ws = root / name
    sc = ws / ".sciforge"
    (sc / "verdicts").mkdir(parents=True)
    (sc / "RUNSTATE.json").write_text(json.dumps(
        {"run_id": name, "status": "completed", "current_phase": "16"}))
    (ws / "paper").mkdir(parents=True, exist_ok=True)
    (ws / "paper" / "main.pdf").write_bytes(b"%PDF-1.4\n/Count 3\n%%EOF\n")
    (sc / "verdicts" / "QUALITY_GATE.json").write_text(json.dumps({"verdict": "PASS"}))
    return ws


def test_gains_include_the_production_ledger_macro_view(tmp_path):
    _run(tmp_path, "Q1")
    ledger.build_ledger(tmp_path)                      # writes PRODUCTION_LEDGER.jsonl
    _trail(tmp_path, 1_700_000_000)
    _extension(tmp_path, "evo_1", created_at=1_700_000_011)
    g = ledger.evolution_gains(tmp_path)
    assert g["summary"]["evolution_rounds"] == 1
    macro = g["summary"]["production_ledger"]
    assert macro is not None and macro["runs"] == 1 and macro["papers_produced"] == 1
    # the round and the macro signal live in ONE document — that is the point
    assert g["rounds"][0]["disposition"] == "merged"
    assert g["unverified"] == []


def test_build_writes_the_durable_atomic_artifact(tmp_path):
    _trail(tmp_path, 1_700_000_000)
    _extension(tmp_path, "evo_1", created_at=1_700_000_011)
    res = ledger.build_evolution_gains(tmp_path)
    art = tmp_path / ".sciforge" / ledger.GAINS_NAME
    assert Path(res["gains"]) == art and art.is_file()
    assert list(tmp_path.rglob("*.tmp")) == []          # no temp left behind
    doc = json.loads(art.read_text())
    assert doc["schema_version"] == ledger.GAINS_SCHEMA_VERSION
    assert res["rounds"] == 1
    assert res["summary"]["dispositions"] == {"merged": 1}
    assert doc["rounds"][0]["best_score"] == 0.8
    # rebuild is idempotent: same facts, one artifact
    again = ledger.build_evolution_gains(tmp_path)
    assert json.loads(art.read_text()) == doc
    assert again["rounds"] == 1


def test_empty_workspace_records_both_absences(tmp_path):
    g = ledger.evolution_gains(tmp_path)
    assert g["rounds"] == []
    assert g["summary"]["evolution_rounds"] == 0
    assert g["summary"]["latest_best_score"] is None
    assert set(g["unverified"]) == {"no_evolution_trails", "no_production_ledger"}
    assert g["summary"]["production_ledger"] is None


def test_existing_ledger_functions_are_untouched(tmp_path):
    """The aggregator is additive: run_record/build_ledger/summarize keep
    their exact contract (the v1.7.4 test suite pins it; this guards the
    import surface the CLI and scripts rely on)."""
    _run(tmp_path, "Q1")
    res = ledger.build_ledger(tmp_path)
    assert res["runs"] == 1
    rows = ledger.load_ledger(tmp_path / ledger.LEDGER_NAME)
    assert rows[0]["produced_paper"] is True
    assert ledger.summarize(rows)["papers_produced"] == 1
