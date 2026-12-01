"""Evolution proposal generator (S15) — turn run evidence into skill-patch candidates.

The closed RSI loop:
  completed runs (RUNSTATE + events.ndjson + LESSONS + gate_rejected history)
    -> deterministic signals (which phases stall, which gates reject, which
       loopbacks exhaust, where budget-underuse fired)
    -> rule-based patch proposals against skills/*.md text (template mutations)
    -> LLM-generated patches (when providers configured)
    -> EvolutionRun search scores them -> human merge.

Deterministic-first (our own principle): even with no LLM at all, the auditor
emits real, checkable proposals from evidence — the mutation step can later be
refined by model or human, but the SIGNALS come from logs, not vibes.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .evolve import Patch


def audit_run(ws: Path) -> dict:
    """Extract evolution signals from one completed (or blocked) run workspace."""
    sig = {
        "run_id": ws.name,
        "gate_rejections": {},
        "loopbacks": {},
        "phase_durations": {},
        "phase_costs": {},
        "host_errors": {},
        "meta_critique_patterns": [],
        "block_reasons": [],
        "warn_counts": {},
    }
    ev_file = ws / ".sciforge" / "events.ndjson"
    if ev_file.exists():
        for line in ev_file.read_text().splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            k = e["kind"]
            payload = e.get("payload") or {}
            if k == "gate_rejected":
                for f in payload.get("failed", []):
                    key = f.get("gate", "?")
                    sig["gate_rejections"][key] = sig["gate_rejections"].get(key, 0) + 1
            elif k == "loopback":
                lid = payload.get("id", "?")
                sig["loopbacks"][lid] = sig["loopbacks"].get(lid, 0) + 1
            elif k == "blocked":
                sig["block_reasons"].append(payload.get("reason_code", "?"))
            elif k == "warn":
                c = payload.get("code", "?")
                sig["warn_counts"][c] = sig["warn_counts"].get(c, 0) + 1
            elif k == "host_result":
                rc = str(payload.get("reason_code") or "").strip()
                if rc:
                    base_rc = rc.split(":", 1)[0]
                    sig["host_errors"][base_rc] = sig["host_errors"].get(base_rc, 0) + 1
            elif k in ("host_timeout", "host_stall"):
                sig["host_errors"][k] = sig["host_errors"].get(k, 0) + 1
    pp = ws / ".sciforge" / "verdicts" / "RUN_BUDGET.json"
    if pp.exists():
        try:
            budget_data = json.loads(pp.read_text())
            per_phase = budget_data.get("per_phase", {}) or {}
            sig["phase_durations"] = {k: v.get("duration_s") for k, v in per_phase.items()}
            sig["phase_costs"] = {
                k: float(v.get("cost_usd") or 0.0)
                for k, v in per_phase.items()
                if v.get("cost_usd") is not None
            }
        except Exception:
            pass
    mc = ws / ".sciforge" / "audits" / "META_CRITIQUE.json"
    if mc.is_file():
        try:
            mc_data = json.loads(mc.read_text(encoding="utf-8"))
            pats = mc_data.get("patterns") or mc_data.get("recurring_failure_modes") or []
            if isinstance(pats, list):
                sig["meta_critique_patterns"] = [
                    str(p.get("pattern") or p.get("summary") or p) if isinstance(p, dict) else str(p)
                    for p in pats[:10]
                ]
        except Exception:
            pass
    return sig


def proposals_from_signals(sigs: list[dict], repo_root: Path) -> list[dict]:
    """Rule-based proposals: stall points -> sharpen the responsible skill's gate wording.

    Each proposal = {path, old, new, rationale, evidence}. `path` is repo-relative
    ("skills/..."); `repo_root` resolves it. `old` MUST be verbatim existing text
    (apply_patch enforces); templates pull anchor sentences from the target skill
    so proposals are grounded, not invented.
    """
    # aggregate signals across runs
    agg: dict[str, int] = {}
    for s in sigs:
        for k, n in (s.get("gate_rejections") or {}).items():
            agg["gate:" + k] = agg.get("gate:" + k, 0) + n
        for k, n in (s.get("loopbacks") or {}).items():
            agg["loopback:" + k] = agg.get("loopback:" + k, 0) + n
        for k, n in (s.get("warn_counts") or {}).items():
            agg["warn:" + k] = agg.get("warn:" + k, 0) + n
        for k, n in (s.get("host_errors") or {}).items():
            agg["host:" + k] = agg.get("host:" + k, 0) + n
        costs = s.get("phase_costs") or {}
        if costs:
            total_cost = sum(float(v or 0.0) for v in costs.values())
            for _ph, val in costs.items():
                c = float(val or 0.0)
                if c >= 15.0 or (total_cost > 0 and c / total_cost >= 0.35 and c >= 2.0):
                    agg["cost:hotspot"] = agg.get("cost:hotspot", 0) + 1
                    break

    out: list[dict] = []
    hot = sorted(agg.items(), key=lambda x: -x[1])[:8]
    for signal, count in hot:
        target, anchor, insert = _map_signal(signal, repo_root)
        if not (target and anchor and insert):
            continue
        out.append({"path": target, "old": anchor, "new": anchor + insert,
                    "rationale": f"RSI: {signal} fired {count}x across {len(sigs)} runs",
                    "evidence": {"signal": signal, "count": count}})
    return out


# signal -> skill file + verbatim anchor + append (never rewrite the instrument)
_VERDICT_SCHEMA_HEADING = (
    '## Verdict Schema Enforcement (v5.3, extended v6.0 — cures "misspelled/omitted fields going unnoticed")'
)
_SIGNAL_MAP = {
    "gate:validate_verdicts": (
        "skills/shared-references/output-protocol.md",
        _VERDICT_SCHEMA_HEADING,
        "\n> RSI note: repeated boundary rejections => produce verdicts via the schema templates in schemas/README.md before requesting the boundary commit.\n",
    ),
    "loopback:L1": (
        "skills/meta-skills/idea-discovery/SKILL.md",
        "## Workflow",
        "\n> RSI note: L1 falsification loopbacks frequent => pre-score ideas against counterexample templates in adversarial-falsification before MCTS promotion.\n",
    ),
    "loopback:L8": (
        "skills/support/leakage-audit/SKILL.md",
        "# Leakage Audit (SciForge-OSS — Discipline-Agnostic)",
        "\n> RSI note: L8 method-patch loopbacks frequent => draft the Type-I scan checklist alongside method-registry §3 so leaks are found at registration time, not at audit time.\n",
    ),
    "warn:budget_underuse": (
        "skills/shared-references/effort-contract.md",
        "### `lite` (~0.4x tokens)",
        "\n> RSI note: underuse warnings frequent => when a verdict is open and >=50% budget remains, dispatch at least one additional falsification probe or seed replication before declaring completion.\n",
    ),
    "host:host_output_protocol": (
        "skills/shared-references/output-protocol.md",
        _VERDICT_SCHEMA_HEADING,
        "\n> RSI note: host output protocol misses => always write the JSON verdict object to `.sciforge/host/phase_<id>.verdict_out.json` AND emit it as the final JSON message.\n",
    ),
    "host:host_stall": (
        "skills/shared-references/background-dispatch-protocol.md",
        "## When to Background-Dispatch",
        "\n> RSI note: host stalls frequent => stream progress checkpoints and run `scripts/gate_all.py` checks incrementally instead of idling in long foreground runs.\n",
    ),
    "host:host_timeout": (
        "skills/shared-references/background-dispatch-protocol.md",
        "## When to Background-Dispatch",
        "\n> RSI note: host timeouts frequent => background-dispatch heavy tasks early via tmux/nohup and checkpoint STATUS.json every interval.\n",
    ),
    "cost:hotspot": (
        "skills/shared-references/effort-contract.md",
        "### `lite` (~0.4x tokens)",
        "\n> RSI note: cost hotspots detected => use concise pointer-loads and `SCIFORGE_HOST_MODEL_FAST` / low-cost routing on triage, formatting, and audit phases.\n",
    ),
}


def _map_signal(signal: str, skills_root: Path):
    key = signal.split(":", 1)
    if len(key) < 2:
        return None, None, None
    m = _SIGNAL_MAP.get(signal)
    if not m:
        return None, None, None
    rel, anchor, insert = m
    f = skills_root / rel
    if not f.exists():
        return None, None, None
    text = f.read_text()
    if anchor not in text:
        # anchor must move with the file: fall back to first heading line
        hm = re.search(r"^#{1,2} .*$", text, re.M)
        if not hm:
            return None, None, None
        anchor = hm.group(0)
    return rel, anchor, insert
