"""Seed ideas + idea evolution with the exploration guarantee (ScientistTwo §3.3).

Two mechanisms copied:

1. Seed ranking — ideas are generated then ranked by novelty (their novelty
   score + search check); only high-novelty seeds advance. Here: a
   deterministic ranker over {novelty, feasibility, evidence} scores so the
   ordering is reproducible and testable; the LLM generation stays host-side.

2. Exploration guarantee — each evolution round force-mixes >=1 *unexplored*
   seed into the candidate pool ("防止局部最优"). Without this, evolution
   over its own history converges onto whatever worked once. The kernel
   enforces it at loopback time: whenever a loopback targets idea
   regeneration (phases 2/5), `next_exploration_seed()` is attached to the
   loopback event, so the re-entered ideation phase receives a seed it has
   never evaluated — auditable in the event log, not in model memory.

Machine artifact: `.sciforge/audits/IDEA_EVOLUTION.json` (append-style
round ledger: explored seed ids + mixed seeds per round).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .. import review as _review_mod

AUDIT_REL = Path(".sciforge") / "audits" / "IDEA_EVOLUTION.json"
META_CRITIQUE_REL = Path(".sciforge") / "audits" / "META_CRITIQUE.json"


def rank_seeds(seeds: list[dict]) -> list[dict]:
    """Deterministic novelty-first ranking (stable ties by id).

    Each seed: {"id", "novelty": 0-1, "feasibility": 0-1, "evidence": 0-1}
    Missing scores default to 0 — an unscored seed never outranks a scored one.
    """
    def key(s: dict):
        return (-(float(s.get("novelty", 0) or 0)),
                -(float(s.get("feasibility", 0) or 0)),
                -(float(s.get("evidence", 0) or 0)),
                str(s.get("id", "")))
    return sorted(seeds, key=key)


def exploration_mix(seeds: list[dict], explored_ids: set[str],
                    min_new: int = 1) -> list[dict]:
    """The exploration guarantee: the round's pool starts with >=min_new
    UNEXPLORED seeds, then the rest by rank. Returns the mixed pool (dicts)."""
    ranked = rank_seeds(seeds)
    fresh = [s for s in ranked if str(s.get("id", "")) not in explored_ids]
    known = [s for s in ranked if str(s.get("id", "")) in explored_ids]
    forced = fresh[:max(0, int(min_new))]
    rest = [s for s in fresh if s not in forced]
    return forced + rest + known


def summarize_trace(trace: list[dict]) -> str:
    """History digest for the evolution prompt: successes AND failures
    (ScientistTwo feeds the full trace — a dead end is data)."""
    lines = []
    for t in trace or []:
        rid = t.get("id") or t.get("idea_id") or "?"
        outcome = t.get("outcome") or t.get("state") or "unknown"
        why = str(t.get("reason") or t.get("note") or "")[:200]
        lines.append(f"- {rid}: {outcome}" + (f" — {why}" if why else ""))
    return "\n".join(lines) or "(empty trace)"


def evolution_input(seeds: list[dict], trace: list[dict],
                    explored_ids: set[str] | None = None,
                    round_index: int = 1, min_new: int = 1) -> dict:
    """Assemble the idea-evolution payload the host phase-2 consumes."""
    explored = set(explored_ids or ())
    if not explored:
        explored = {str(t.get("id") or t.get("idea_id"))
                    for t in (trace or []) if t.get("id") or t.get("idea_id")}
    mixed = exploration_mix(seeds, explored, min_new=min_new)
    return {
        "schema_version": "1.0",
        "round": round_index,
        "history_trace": summarize_trace(trace),
        "explored_ids": sorted(explored),
        "exploration_pool": [{"id": s.get("id"), "forced_new": str(s.get("id", "")) not in explored}
                             for s in mixed],
        "guarantee": f">={min_new} unexplored seed(s) force-mixed into this round",
    }


def load(ws: Path) -> dict:
    p = Path(ws) / AUDIT_REL
    try:
        return json.loads(p.read_text())
    except Exception:
        return {"schema_version": "1.0", "rounds": [], "explored_ids": []}


def save(ws: Path, doc: dict) -> Path:
    p = Path(ws) / AUDIT_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2, ensure_ascii=False))
    return p


def record_round(ws: Path, pool: list[dict], seeds: list[dict],
                 trace: list[dict], round_index: int | None = None) -> dict:
    """Append one evolution round to the ledger (explored ids accumulate)."""
    doc = load(ws)
    rounds = doc.get("rounds", [])
    idx = round_index if round_index is not None else len(rounds) + 1
    explored_before = set(doc.get("explored_ids", []))
    payload = evolution_input(seeds, trace, explored_before, round_index=idx)
    new_ids = [str(s.get("id", "")) for s in pool]
    rounds.append({"ts": time.time(), **payload, "mixed_ids": new_ids})
    doc.update({"rounds": rounds,
                "explored_ids": sorted(explored_before | set(new_ids))})
    # `seed_candidates` is the candidate UNIVERSE `next_exploration_seed` picks
    # from — not this round's mixed pool. Writing the pool here (and nothing
    # else ever wrote it) left that hook with a reader and no writer, so it
    # could only ever return None and the exploration guarantee was dead.
    # Accumulate the universe: `seeds` is what was offered this round, so a
    # seed that survives unranked stays discoverable next time.
    universe = {str(s.get("id", "")): s for s in doc.get("seed_candidates", [])}
    for s in seeds or []:
        universe.setdefault(str(s.get("id", "")), s)
    doc["seed_candidates"] = [universe[k] for k in sorted(universe) if k]
    save(ws, doc)
    return doc


def next_exploration_seed(ws: Path) -> str | None:
    """Kernel hook at loopback time: the id of the highest-ranked seed that
    has never been explored — or None when the ledger declares no candidates.
    Attaching this to the loopback event makes the exploration guarantee a
    logged, replayable fact instead of an instruction the model may drop."""
    doc = load(ws)
    seeds = doc.get("seed_candidates") or []
    if not seeds:
        return None
    explored = set(doc.get("explored_ids", []))
    fresh = [s for s in rank_seeds(seeds) if str(s.get("id", "")) not in explored]
    return str(fresh[0].get("id")) if fresh else None


# ---------------------------------------------------------------------------
# AI Co-Scientist: Proximity Graph Clustering, Swiss-Elo Tournament & Meta-Critique
# ---------------------------------------------------------------------------

def _idea_tokens(cand: dict) -> set[str]:
    text = " ".join(
        str(cand.get(k) or "")
        for k in ("title", "insight", "mechanism", "falsifiable_claim", "description", "summary")
    ).lower()
    toks = set(re.findall(r"[a-z0-9_]+", text))
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", text)
    for run in cjk_runs:
        toks.update(run)
        for i in range(len(run) - 1):
            toks.add(run[i:i + 2])
    return toks


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = len(a | b)
    return (len(a & b) / union) if union else 0.0


def proximity_clusters(candidates: list[dict], *, threshold: float = 0.65) -> list[list[dict]]:
    """Connected-components clustering of candidates by Unicode token similarity."""
    n = len(candidates)
    if n == 0:
        return []
    tok_sets = [_idea_tokens(c) for c in candidates]
    visited = [False] * n
    clusters: list[list[dict]] = []
    for i in range(n):
        if visited[i]:
            continue
        stack = [i]
        visited[i] = True
        comp: list[dict] = []
        while stack:
            u = stack.pop()
            comp.append(candidates[u])
            for v in range(n):
                if not visited[v] and _jaccard_similarity(tok_sets[u], tok_sets[v]) >= threshold:
                    visited[v] = True
                    stack.append(v)
        clusters.append(comp)
    return clusters


def deduplicate_clusters(
    candidates: list[dict],
    *,
    max_per_cluster: int = 2,
    threshold: float = 0.65,
) -> tuple[list[dict], list[dict]]:
    """Retain at most `max_per_cluster` highest-ranked representatives per cluster.

    Returns ``(kept, pruned)`` where ``pruned`` carries ``cluster_anchor`` metadata.
    """
    cap = max(1, int(max_per_cluster))
    kept: list[dict] = []
    pruned: list[dict] = []
    for comp in proximity_clusters(candidates, threshold=threshold):
        ordered = rank_seeds(comp)
        anchor_id = str(ordered[0].get("id", ""))
        kept.extend(ordered[:cap])
        for extra in ordered[cap:]:
            row = dict(extra)
            row["pruned_reason"] = "proximity_cluster_cap"
            row["cluster_anchor"] = anchor_id
            pruned.append(row)
    return kept, pruned


def swiss_pairings(
    candidates: list[dict],
    ratings: dict[str, float] | None = None,
    seen_pairs: set[tuple[str, str]] | None = None,
) -> list[tuple[dict, dict]]:
    """Deterministic Swiss-system pairings sorting by Elo descending, avoiding repeats."""
    r = ratings or {}
    seen = {tuple(sorted((str(a), str(b)))) for a, b in (seen_pairs or set())}
    ordered = sorted(
        candidates,
        key=lambda c: (-float(r.get(str(c.get("id", "")), 1500.0)), str(c.get("id", ""))),
    )
    used: set[int] = set()
    pairs: list[tuple[dict, dict]] = []
    for i in range(len(ordered)):
        if i in used:
            continue
        id_i = str(ordered[i].get("id", i))
        partner = None
        fallback = None
        for j in range(i + 1, len(ordered)):
            if j in used:
                continue
            if fallback is None:
                fallback = j
            id_j = str(ordered[j].get("id", j))
            key = tuple(sorted((id_i, id_j)))
            if key not in seen:
                partner = j
                seen.add(key)
                break
        pick = partner if partner is not None else fallback
        if pick is not None:
            used.add(i)
            used.add(pick)
            pairs.append((ordered[i], ordered[pick]))
    return pairs


def elo_ratings(
    candidates: list[dict],
    matches: list[dict],
    *,
    k: float = 32.0,
    initial: float = 1500.0,
) -> list[dict]:
    """Compute Elo leaderboard from pairwise match dicts ``{a, b, winner}``."""
    id_to_idx = {str(c.get("id", i)): i for i, c in enumerate(candidates)}
    pairs: list[tuple[int, int, str]] = []
    for m in matches or []:
        ida = str(m.get("a", ""))
        idb = str(m.get("b", ""))
        if ida not in id_to_idx or idb not in id_to_idx:
            continue
        w = str(m.get("winner", "tie")).strip().lower()
        outcome = "A" if w == "a" else ("B" if w == "b" else "TIE")
        pairs.append((id_to_idx[ida], id_to_idx[idb], outcome))
    return _review_mod.elo_tournament(candidates, pairs, k=k, initial=initial)


def write_meta_critique(ws: Path, critiques: list[dict]) -> Path:
    """Aggregate candidate-level falsification/review failure patterns into META_CRITIQUE.json."""
    counts: dict[str, int] = {}
    items: list[dict] = []
    for c in critiques or []:
        mode = str(c.get("failure_mode") or c.get("reason") or "unspecified").strip()
        counts[mode] = counts.get(mode, 0) + 1
        items.append({
            "idea_id": str(c.get("idea_id") or c.get("id") or "?"),
            "failure_mode": mode,
            "recommendation": str(c.get("recommendation") or ""),
        })
    recurring = [m for m, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 1]
    doc = {
        "schema_version": "1.0",
        "generated_at": time.time(),
        "total_critiques": len(items),
        "recurring_failure_modes": recurring[:10],
        "failure_mode_counts": counts,
        "entries": items,
    }
    p = Path(ws) / META_CRITIQUE_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def load_meta_critique(ws: Path) -> dict | None:
    p = Path(ws) / META_CRITIQUE_REL
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def append_meta_critique(ws: Path, critique: dict) -> Path:
    """Append one failure/review critique record and refresh META_CRITIQUE.json."""
    existing = load_meta_critique(ws) or {}
    entries = list(existing.get("entries") or [])
    if isinstance(critique, dict):
        entries.append(dict(critique))
    return write_meta_critique(ws, entries)
