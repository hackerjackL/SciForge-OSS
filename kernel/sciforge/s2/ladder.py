"""Subset→Full-Set experiment ladder + 3-state Critic (ScientistTwo §3.2).

The core engineering pattern we copy verbatim from ScientistTwo:

    baseline reproduction (subset) -> implement idea -> Critic three-state
    {BAD: discard | GOOD: promote to full-set | Engineer: tune <=2 rounds}
    -> full-set re-verification -> promote only on full-set pass

Why kernel code and not prose: their paper reports the ladder as the thing
that stopped them from shipping noise (a candidate must beat the reproduced
baseline on the FULL set, not just look good on a subset). Prose advice does
not survive contact with a low-capability model; a boundary gate does.

Machine artifact: `.sciforge/audits/S2_LADDER.json` (schema documented in
skills/shared-references/s2-protocol.md). The 6c boundary gate
(`scripts/s2_ladder_gate.py`) refuses the boundary when the ladder is
missing (while experiment results exist), still ENGINEER/BAD, over the
engineer cap, or when the full-set improvement is not strict.
"""
from __future__ import annotations

import json
import math
import os
import random
from pathlib import Path

SCHEMA_VERSION = "1.0"
STATES = ("BAD", "GOOD", "ENGINEER")
MAX_ENGINEER_ROUNDS = 2
AUDIT_REL = Path(".sciforge") / "audits" / "S2_LADDER.json"

# tolerance for the stated relative-gain arithmetic (rounding of printed values)
GAIN_TOLERANCE_PCT = 0.15


def relative_gain(baseline: float, candidate: float, direction: str = "maximize") -> float:
    """Signed relative improvement in percent (positive = better)."""
    b = float(baseline)
    c = float(candidate)
    if b == 0:
        # zero baseline: absolute difference is the only honest scale
        delta = (c - b) if direction == "maximize" else (b - c)
        return 100.0 * delta
    raw = (c - b) / abs(b) * 100.0
    return raw if direction == "maximize" else -raw


def is_improvement(baseline: float, candidate: float, direction: str = "maximize") -> bool:
    """Strictly better? (ties are NOT improvements — ScientistTwo's rule.)"""
    b, c = float(baseline), float(candidate)
    return c > b if direction == "maximize" else c < b


def decide(baseline: float, candidate: float, direction: str = "maximize",
           min_gain: float = 0.0) -> str:
    """The 3-state Critic, deterministic and mechanical.

    - strictly better beyond the margin  -> GOOD (promote to full-set)
    - equal / within margin (>= 0 floor) -> ENGINEER (tune, <=2 rounds)
    - worse                              -> BAD (discard)
    """
    gain = relative_gain(baseline, candidate, direction)
    if gain > max(min_gain, 0.0):
        return "GOOD"
    if gain >= 0.0:
        return "ENGINEER"  # tie / below margin: tune, <=2 rounds
    return "BAD"


def _finite_float(val) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        x = float(val)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _finite_seed_list(raw) -> list[float] | None:
    if not isinstance(raw, list) or not raw:
        return None
    out: list[float] = []
    for item in raw:
        val = _finite_float(item)
        if val is None:
            return None
        out.append(val)
    return out


def paired_bootstrap_ci(
    baseline_seeds: list[float],
    candidate_seeds: list[float],
    *,
    direction: str = "maximize",
    n_boot: int = 1000,
    alpha: float = 0.05,
    seed: int = 42,
) -> dict:
    """Deterministic paired bootstrap over matched per-seed evaluations.

    Positive ``diff`` always indicates improvement in ``direction``:
    ``candidate - baseline`` for ``maximize``, ``baseline - candidate`` for ``minimize``.
    """
    n = len(baseline_seeds)
    if n == 0 or n != len(candidate_seeds):
        raise ValueError("baseline_seeds and candidate_seeds must have identical non-zero length")
    sign = 1.0 if direction == "maximize" else -1.0
    diffs = [sign * (float(c) - float(b)) for b, c in zip(baseline_seeds, candidate_seeds)]
    mean_diff = sum(diffs) / n
    wins = sum(1 for d in diffs if d > 0)
    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(max(100, int(n_boot))):
        sample = [diffs[rng.randrange(n)] for _ in range(n)]
        boot_means.append(sum(sample) / n)
    boot_means.sort()
    lo_idx = max(0, min(len(boot_means) - 1, int(math.floor((alpha / 2.0) * len(boot_means)))))
    hi_idx = max(0, min(len(boot_means) - 1, int(math.ceil((1.0 - alpha / 2.0) * len(boot_means)) - 1)))
    ci_low = boot_means[lo_idx]
    ci_high = boot_means[hi_idx]
    return {
        "n_seeds": n,
        "mean_diff": round(mean_diff, 6),
        "ci_low": round(ci_low, 6),
        "ci_high": round(ci_high, 6),
        "win_rate": round(wins / n, 4),
        "significant": bool(mean_diff > 0 and ci_low > 0),
    }


def validate(doc: dict, *, require_promoted: bool = False) -> list[str]:
    """Structural + semantic problems in an S2_LADDER document (empty = OK)."""
    problems: list[str] = []
    if not isinstance(doc, dict):
        return ["ladder is not a JSON object"]
    if doc.get("schema_version") not in (None, SCHEMA_VERSION):
        problems.append(f"unknown schema_version {doc.get('schema_version')!r}")

    subset = doc.get("subset") if isinstance(doc.get("subset"), dict) else {}
    fullset = doc.get("fullset") if isinstance(doc.get("fullset"), dict) else {}
    critic = doc.get("critic") if isinstance(doc.get("critic"), dict) else {}
    metric = doc.get("metric") if isinstance(doc.get("metric"), dict) else {}

    if not subset:
        problems.append("subset stage missing (baseline reproduction never ran)")
    if not fullset:
        problems.append("fullset stage missing (full-set verification never ran)")

    state = critic.get("state")
    if state not in STATES:
        problems.append(f"critic.state must be one of {STATES}, got {state!r}")
    elif require_promoted and state != "GOOD":
        problems.append(
            f"critic.state={state!r} cannot promote past phase 6c "
            "(only GOOD with full-set verification may pass)")
    rounds = critic.get("engineer_rounds")
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 0:
        problems.append("critic.engineer_rounds must be a non-negative integer")
    elif rounds > MAX_ENGINEER_ROUNDS:
        problems.append(
            f"engineer_rounds={rounds} exceeds the ScientistTwo cap of "
            f"{MAX_ENGINEER_ROUNDS} (tuning budget exhausted => BLOCKED, not promote)")

    direction = metric.get("direction", "maximize")
    if direction not in ("maximize", "minimize"):
        problems.append(f"metric.direction must be maximize|minimize, got {direction!r}")

    cand_obj = fullset.get("candidate") if isinstance(fullset.get("candidate"), dict) else {}
    base_obj = fullset.get("baseline") if isinstance(fullset.get("baseline"), dict) else {}
    fv = _finite_float(cand_obj.get("value"))
    bv = _finite_float(base_obj.get("value"))

    if state == "GOOD":
        # the load-bearing claim: GOOD is only earned on the FULL set
        if fv is None or bv is None:
            problems.append("critic=GOOD but fullset baseline/candidate values missing "
                            "or non-numeric (promotion without full-set evidence)")
        elif direction in ("maximize", "minimize") and not is_improvement(bv, fv, direction):
            problems.append(
                f"critic=GOOD but fullset candidate {fv} does not strictly beat "
                f"baseline {bv} (direction={direction})")
        if fullset.get("verified") is not True:
            problems.append("critic=GOOD but fullset.verified is not true")
        b_seeds = _finite_seed_list(base_obj.get("seeds"))
        c_seeds = _finite_seed_list(cand_obj.get("seeds"))
        if (b_seeds is not None and c_seeds is not None
                and len(b_seeds) >= 3 and len(b_seeds) == len(c_seeds)
                and not critic.get("stat_override")):
            stat = paired_bootstrap_ci(b_seeds, c_seeds, direction=direction)
            if not stat["significant"]:
                problems.append(
                    f"critic=GOOD but multi-seed 95% bootstrap CI {stat['ci_low']}..{stat['ci_high']} "
                    "includes zero/regression (noisy improvement cannot promote without stat_override)"
                )

    # arithmetic honesty: stated relative gain must match the full-set numbers
    stated = doc.get("relative_gain_pct")
    if stated is not None and fv is not None and bv is not None and direction in ("maximize", "minimize"):
        stated_f = _finite_float(stated)
        if stated_f is None:
            problems.append(f"relative_gain_pct is not a finite number: {stated!r}")
        else:
            expected = relative_gain(bv, fv, direction)
            if abs(expected - stated_f) > GAIN_TOLERANCE_PCT:
                problems.append(
                    f"relative_gain_pct stated {stated} != recomputed {round(expected, 4)} "
                    f"(arithmetic inconsistency — reward-hacking class)")
    if not (doc.get("problem_id") or doc.get("run_id")):
        problems.append("problem_id/run_id missing (INV-G1 anchor required)")
    return problems


def load(ws: Path) -> dict | None:
    """Read the ladder from its canonical (or legacy) locations."""
    for base in (Path(ws) / ".sciforge" / "audits",
                 Path(ws) / "experiments",
                 Path(ws) / "results"):
        p = base / "S2_LADDER.json"
        if p.exists():
            try:
                return json.loads(p.read_text())
            except json.JSONDecodeError:
                return {"_unreadable": str(p)}
    return None


def experiment_markers(ws: Path) -> dict[str, int]:
    """Counts of real experiment evidence (for SKIP-vs-FAIL gate semantics)."""
    root = Path(ws)
    counts = {"subset": 0, "full": 0, "any": 0}
    for stage in ("subset", "full", "toy"):
        d = root / "experiments" / stage
        if d.is_dir():
            n = sum(1 for _ in d.rglob("RESULT.json")) + \
                sum(1 for _ in d.rglob("STATUS.json")) + \
                sum(1 for _ in d.rglob("DISPATCH.json"))
            if stage in counts:
                counts[stage] = n
            counts["any"] += n
    # legacy single-dir layouts
    if (root / "experiments").is_dir():
        counts["any"] = max(counts["any"],
                            sum(1 for _ in (root / "experiments").rglob("RESULT.json")))
    return counts


def evaluate(ws: Path) -> tuple[str, dict | None, list[str]]:
    """Gate entry: -> (status, doc, problems). status in PASS|FAIL|SKIP."""
    markers = experiment_markers(ws)
    doc = load(ws)
    if doc is None:
        if markers["any"]:
            return "FAIL", None, [
                "experiment results exist but S2_LADDER.json is absent — the "
                "Subset→Full-Set ladder (ScientistTwo §3.2) was skipped"]
        return "SKIP", None, ["no experiment stage reached (ladder not applicable)"]
    if doc.pop("_unreadable", None):
        return "FAIL", None, ["S2_LADDER.json is not valid JSON"]
    problems = validate(doc, require_promoted=True)
    return ("FAIL" if problems else "PASS"), doc, problems
