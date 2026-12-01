"""AlphaEvolve-style MAP-Elites experiment candidate archive (`CANDIDATE_ARCHIVE.json`).

Bridges `evolve.py`'s island/behavioral-binning pattern from SKILL.md patches
down into Phase 6b/6c experiment variants so optimization explores diverse
mechanism + complexity niches instead of single-line local tuning.
"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

ARCHIVE_REL = Path(".sciforge") / "audits" / "CANDIDATE_ARCHIVE.json"


class CandidateArchive:
    """2D MAP-Elites grid over ``(behavior_bin, complexity_bin)`` cells."""

    def __init__(self, *, direction: str = "maximize"):
        self.direction = direction if direction in ("maximize", "minimize") else "maximize"
        self.cells: dict[str, dict] = {}
        self.history: list[dict] = []

    def _better(self, cand_score: float, incumbent_score: float) -> bool:
        return cand_score > incumbent_score if self.direction == "maximize" else cand_score < incumbent_score

    @staticmethod
    def _cell_key(behavior_bin: str | int, complexity_bin: int) -> str:
        return f"{behavior_bin}:{int(complexity_bin)}"

    def add(
        self,
        candidate_id: str,
        score: float,
        *,
        behavior_bin: str | int = "default",
        complexity: float = 1.0,
        parent_id: str | None = None,
        summary: str = "",
        metadata: dict | None = None,
    ) -> dict:
        cbin = 0 if complexity <= 1.0 else (1 if complexity <= 3.0 else 2)
        key = self._cell_key(behavior_bin, cbin)
        entry = {
            "id": str(candidate_id),
            "score": float(score),
            "behavior_bin": str(behavior_bin),
            "complexity": float(complexity),
            "complexity_bin": cbin,
            "parent_id": parent_id,
            "summary": summary,
            "metadata": metadata or {},
            "ts": time.time(),
        }
        self.history.append(entry)
        inc = self.cells.get(key)
        replaced = inc is None or self._better(entry["score"], float(inc["score"]))
        if replaced:
            self.cells[key] = entry
        return {"cell": key, "stored": replaced, "entry": entry}

    def pareto_frontier(self) -> list[dict]:
        """Non-dominated elites balancing primary score vs lower complexity."""
        elites = list(self.cells.values())
        frontier: list[dict] = []
        for a in elites:
            dominated = False
            for b in elites:
                if a["id"] == b["id"]:
                    continue
                b_better_score = self._better(b["score"], a["score"]) or b["score"] == a["score"]
                b_simpler = b["complexity"] <= a["complexity"]
                strict = self._better(b["score"], a["score"]) or (b["complexity"] < a["complexity"])
                if b_better_score and b_simpler and strict:
                    dominated = True
                    break
            if not dominated:
                frontier.append(a)
        frontier.sort(
            key=lambda e: (-e["score"] if self.direction == "maximize" else e["score"], e["complexity"], e["id"])
        )
        return frontier

    def sample_parent_and_inspiration(self, *, seed: int = 42) -> tuple[dict | None, dict | None]:
        """Return ``(elite_parent, maximally_distinct_inspiration)`` for next mutation."""
        elites = sorted(
            self.cells.values(),
            key=lambda e: (-e["score"] if self.direction == "maximize" else e["score"], e["id"]),
        )
        if not elites:
            return None, None
        rng = random.Random(seed)
        top_pool = elites[:max(1, min(3, len(elites)))]
        parent = rng.choice(top_pool)
        others = [e for e in elites if e["id"] != parent["id"]]
        if not others:
            return parent, None
        distinct = sorted(
            others,
            key=lambda e: (
                0 if e["behavior_bin"] != parent["behavior_bin"] else 1,
                -abs(float(e["complexity"]) - float(parent["complexity"])),
                -e["score"] if self.direction == "maximize" else e["score"],
                e["id"],
            ),
        )
        return parent, distinct[0]

    def as_dict(self) -> dict:
        return {
            "schema_version": "1.0",
            "direction": self.direction,
            "cell_count": len(self.cells),
            "cells": self.cells,
            "history_count": len(self.history),
            "pareto_ids": [e["id"] for e in self.pareto_frontier()],
        }

    def save(self, ws: Path) -> Path:
        p = Path(ws) / ARCHIVE_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.as_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return p

    @classmethod
    def load(cls, ws: Path) -> "CandidateArchive":
        p = Path(ws) / ARCHIVE_REL
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        arch = cls(direction=d.get("direction", "maximize"))
        cells = d.get("cells") or {}
        if isinstance(cells, dict):
            arch.cells = dict(cells)
        return arch
