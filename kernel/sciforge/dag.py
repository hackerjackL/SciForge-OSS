"""Executable DAG topology & opt-in parallel stage grouping (`phasegraph.json`).

Extracted from `pipeline.py` so graph queries (`PhaseGraph`, routing transitions,
and `parallel_groups`) are modular and independently testable.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GRAPH_PATH = REPO_ROOT / "kernel" / "config" / "phasegraph.json"


class PhaseGraph:
    """Typed wrapper around `kernel/config/phasegraph.json`."""

    def __init__(self, path: Path = GRAPH_PATH):
        self.spec = json.loads(Path(path).read_text(encoding="utf-8"))
        self.phases = {p["id"]: p for p in self.spec["phases"]}
        self.order = [p["id"] for p in self.spec["phases"]]

    def nxt(self, pid: str, routing: dict | None) -> str | None:
        p = self.phases[pid]
        if "next_by_route" in p:
            route = (routing or {}).get("route", "experiment-first")
            return p["next_by_route"].get(route, p["next_by_route"].get("theory-only"))
        nxt = p.get("next")
        return None if nxt == "DONE" else nxt

    def parallel_groups(self) -> list[list[str]]:
        """Independent phase groups declared in phasegraph.json."""
        groups = self.spec.get("parallel_groups") or []
        return [list(g) for g in groups if isinstance(g, list) and len(g) >= 2]

    def parallel_group_for(self, pid: str, routing: dict | None = None) -> list[str]:
        """Active parallel group anchored at `pid`, respecting route skips.

        Returns `[pid]` when no parallel group starts at `pid` or fewer than
        2 stages remain active after route filtering.
        """
        route = (routing or {}).get("route")
        for grp in self.parallel_groups():
            if grp[0] != pid:
                continue
            active = [
                gpid for gpid in grp
                if gpid in self.phases
                and not (route and route in self.phases[gpid].get("skip_on_route", []))
            ]
            if len(active) >= 2:
                return active
        return [pid]

    @property
    def limits(self):
        return self.spec["effort_limits"]
