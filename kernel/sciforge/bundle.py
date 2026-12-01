"""Phase bundle builder — pointer-load + constraint re-injection (S01/S04).

methodology-and-context-contract.md says: a phase loads ONLY its own SKILL.md
+ declared references; everything else is a path. CRUX failure mode #5 says:
hard constraints get forgotten over long runs unless re-injected verbatim at
every boundary. The kernel solves both mechanically: every phase prompt IS a
freshly built bundle file (small, pointer-only) whose tail is the verbatim
hard-constraint recitation computed from live state (routing, budgets, matrix,
kill/BA counters) — nothing is left to the model's memory.

Co-skills (v1.8.1): some phases need more than one skill contract — 6a/6b/6c
load a computation sandbox (and 6b/6c a tool builder) alongside their primary
support skill, because those meta-skills are already named as references by
theory-derivation and experiment-execution. `phase_skills()` resolves the load
list; `co_skill_block()` names each one in the bundle and recites any scope
ruling declared for it in phasegraph.json's `skill_scopes`. Only pointers and
frontmatter metadata are emitted — a co-skill's body is never inlined, exactly
as for the primary skill.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GRAPH_PATH = REPO_ROOT / "kernel" / "config" / "phasegraph.json"

CO_SKILLS_HEADING = "## Co-skills (load these too — same pointer-load rule)"
_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---", re.DOTALL)
_META_KEYS = ("name", "version", "role", "description", "allowed-tools", "compatibility")


def phase_skills(phase: dict) -> list[str]:
    """Every skill contract a phase must load, primary first.

    `skill` (single string) is the primary and the only field pre-v1.8.1
    consumers read — pipeline's phase_entered event, rep.compile_rep's
    objectives, the e2e fixture. `skills` is the co-skill form and must carry
    the primary as its first entry; when it is absent the list degrades to
    `[skill]`, so a phase that declares neither is simply kernel-native.
    """
    declared = phase.get("skills")
    if declared is None:
        primary = phase.get("skill")
        return [primary] if primary else []
    if isinstance(declared, str):  # tolerate a bare string where a list is due
        declared = [declared]
    out: list[str] = []
    for rel in declared:
        if rel and rel not in out:  # de-duplicate, order preserved
            out.append(rel)
    return out


def skill_scopes() -> dict:
    """Per-co-skill scope rulings declared in kernel/config/phasegraph.json.

    Read fresh on every call (it is a small file and bundle building happens
    once per phase dispatch) so a config edit is picked up without a restart,
    and so tests can point GRAPH_PATH elsewhere.
    """
    try:
        spec = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in (spec.get("skill_scopes") or {}).items()
            if isinstance(v, dict)}


def _unquote_fm(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        inner = val[1:-1]
        if val[0] == '"':
            return inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return val


def _skill_frontmatter(rel: str) -> dict:
    """name/version/role/description from a skill's frontmatter ({} if absent).

    Supports both the agentskills.io standard layout (version/role/type nested
    under ``metadata:``) and legacy flat top-level keys.
    """
    try:
        text = (REPO_ROOT / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    meta: dict[str, str] = {}
    in_metadata = False
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            in_metadata = False
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            key = key.strip()
            value = _unquote_fm(value)
            if key == "metadata" and not value:
                in_metadata = True
                continue
            if key in _META_KEYS and value:
                meta[key] = value
        elif in_metadata and ":" in line:
            key, value = line.split(":", 1)
            key = key.strip()
            value = _unquote_fm(value)
            if key in _META_KEYS and value and key not in meta:
                meta[key] = value
    return meta


def co_skill_block(phase: dict) -> list[str]:
    """Bundle lines naming a phase's co-skills ([] when it has only one)."""
    skills = phase_skills(phase)
    if len(skills) < 2:
        return []
    lines = ["", CO_SKILLS_HEADING, f"- primary contract: `{skills[0]}`"]
    for rel in skills[1:]:
        meta = _skill_frontmatter(rel)
        role = meta.get("role", "co-skill")
        desc = meta.get("description", "")
        lines.append(f"- co-skill `{rel}` (role={role})"
                     + (f": {desc}" if desc else ""))
    # a declared scope ruling travels with the prompt, so the boundary it draws
    # is read at the phase that must obey it rather than only in the contract
    for rel in skills:
        ruling = (skill_scopes().get(rel) or {}).get("ruling")
        if ruling:
            lines += ["", f"### Scope ruling — `{rel}`", ruling]
    return lines


def hard_constraints(ws: Path, budget: dict) -> list[str]:
    """Verbatim recitation from live state (kernel reads, never the model)."""
    out: list[str] = []
    vp = ws / ".sciforge" / "verdicts"
    routing = _load(vp / "VERIFICATION_ROUTING.json")
    if routing:
        out.append(f"verification route = {routing.get('route')} (evidence_type={routing.get('evidence_type')})")
        out.append(f"na_verdicts (legitimately absent verdicts) = {routing.get('na_verdicts', [])}")
    bf = _load(vp / "BUDGET_FLOOR.json")
    if bf:
        out.append(f"exploration budget_floor.satisfied = {bf.get('satisfied')} "
                   f"(completion may not be declared before it is true)")
    matrix = _load(vp / "EXPERIMENT_MATRIX.json")
    if matrix:
        groups = [g.get("group") or g.get("name") for g in matrix.get("groups", matrix if isinstance(matrix, list) else [])]
        out.append(f"mandatory experiment matrix groups = {groups}")
    lim = budget.get("limits", {})
    out.append(
        f"RUN_BUDGET: wall {budget.get('wall_clock_seconds', 0)}s/{lim.get('wall_clock_seconds_max')}s | "
        f"cost ${budget.get('api_cost_usd', 0)}/${lim.get('api_cost_usd_max')} | "
        f"pivot {budget.get('pivot_count', 0)}/{lim.get('pivot_count_max')} | "
        f"BA {budget.get('ba_rounds_used', 0)}/{budget.get('ba_rounds_max')}")
    # v1.7.1: constraint tier + narrative mode are kernel facts, re-injected at
    # every boundary so a strong-model host cannot "forget" it is in lean tier
    # (or a weak one that it is in strict).
    try:
        rs = json.loads((ws / ".sciforge" / "RUNSTATE.json").read_text())
        flags = (rs.get("data") or rs).get("flags", {})
        out.append(f"discipline tier = {flags.get('discipline', 'strict')} "
                   f"(strict: all gates hard | balanced: default | lean: only "
                   f"undetectable-class gates hard — cosmetic checks disclose, never loop back)")
        out.append(f"claim_mode = {flags.get('claim_mode', 'attribution')} "
                   f"(sota: the core hypothesis must win — a refuted core is a KILL upstream, "
                   f"never a failure narrative in the paper | attribution: measured nulls are findings)")
    except Exception:
        pass
    out.append("3-round fallback cap per failure type; exhaustion => BLOCKED, never silent retry")
    out.append("negative-result discipline: failed claims route to Limitations, never to contributions")
    out.append("every citation must pass multi-layer verification (arXiv + CrossRef mandatory; Semantic Scholar Layer 3 when reachable, degraded mode disclosed; citation-discipline.md); zero fabricated refs")
    out.append("figures only via scripts/plotting/render_figure.py (no bypass); PDF+SVG dual output")
    out.append(f"INV-G1 anchor hash = {budget.get('_problem_hash', 'unset')} — do not drift the Q-id")
    out.append(f"workspace boundary: write ALL scratch/temp/output files strictly under {ws} (.sciforge/tmp/ for scratch) — NEVER create files (such as .sciforge-tmp/) inside the SciForge skill repository root")
    return out


def build(ws: Path, phase: dict, budget: dict, inputs_hint: dict | None = None) -> Path:
    """Write .sciforge/refine-logs/phase_<id>.bundle.md; return its path."""
    pid = phase["id"]
    pid_safe = pid.replace(".", "_")
    p = ws / ".sciforge" / "refine-logs" / f"phase_{pid_safe}.bundle.md"
    skills = phase_skills(phase)
    task = (f"Execute phase {pid} per the skill contract at "
            f"`{skills[0] if skills else '(kernel-native)'}`.")
    if len(skills) > 1:
        task += (" This phase also loads co-skills (see the Co-skills section): "
                 + ", ".join(f"`{s}`" for s in skills[1:]) + ".")
    meta_parts = [f"built_by=kernel@{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}", "mode=pointer-load"]
    if phase.get("model_tier"):
        meta_parts.append(f"tier={phase['model_tier']}")
    if phase.get("max_turns"):
        meta_parts.append(f"max_turns={phase['max_turns']}")
    lines = [
        f"# SciForge phase bundle — {pid}: {phase['name']}",
        " ".join(meta_parts),
        "",
        "## Task",
        task,
        "Read the skill file first; load only its declared references; produce the listed artifacts.",
    ]
    lines += co_skill_block(phase)
    lines += [
        "",
        "## Required outputs (machine-checked at boundary)",
        json.dumps({"produces": phase.get("produces", []),
                    "gate": phase.get("gate"),
                    "gates": phase.get("gates")},
                   indent=2),
        "",
        "## Hard constraints (re-injected verbatim — obey ALL, they are gate-checked)",
    ]
    lines += [f"- {c}" for c in hard_constraints(ws, budget)]
    if inputs_hint:
        from .sanitize import sanitize_external, is_suspicious
        dirty = [(k, v) for k, v in inputs_hint.items() if v]
        # v1.6: hints can embed remote-sourced snippets (gap digests, reviewer
        # comments). Neutralize authority tags before they reach the model.
        lines += ["", "## Input pointers (paths, not contents)",
                  *[f"- {k}: {sanitize_external(str(v))}" for k, v in dirty]]
        for k, v in dirty:
            tags = is_suspicious(str(v))
            if tags:
                lines.append(f"- [integrity] input '{k}' carried harness-like tags "
                             f"{tags} — neutralized; investigate the upstream source")
    lines += ["", "## Return contract (dual-channel — mandatory)",
              f'1. Write the single JSON verdict object to `.sciforge/host/phase_{pid_safe}.verdict_out.json` BEFORE finishing.',
              '2. Also emit that same JSON object as your final message: {"verdict": "PASS|WARN|FAIL|BLOCKED|NOT_APPLICABLE",'
              ' "artifacts": ["rel/paths"], "notes": "...", "cost_usd": <host-reported optional>}']
    sc_hint = _inner_loop_selfcheck(ws, skills[0] if skills else None)
    if sc_hint:
        lines += ["", "## Inner-loop self-check (run before writing verdict)", sc_hint]
    p.write_text("\n".join(lines) + "\n")
    return p


def _inner_loop_selfcheck(ws: Path, primary_skill_rel: str | None) -> str | None:
    """Return a single dry-run gate command for the phase's primary skill, if mapped."""
    if not primary_skill_rel:
        return None
    try:
        import sys as _sys
        scripts_dir = str(REPO_ROOT / "scripts")
        if scripts_dir not in _sys.path:
            _sys.path.insert(0, scripts_dir)
        from _skill_selfcheck_map import MAP  # noqa: PLC0415
    except Exception:
        return None
    parts = primary_skill_rel.replace("\\", "/").split("/")
    if len(parts) >= 3 and parts[0] == "skills":
        key = "/".join(parts[1:3])
    else:
        return None
    if key not in MAP:
        return None
    _arts, gates = MAP[key]
    gate_csv = ",".join(dict.fromkeys(gates))
    if not gate_csv:
        return None
    return (f"Run `python3 {REPO_ROOT / 'scripts' / 'gate_all.py'} {ws} --only {gate_csv}` "
            "before writing `verdict_out.json` to catch structural/schema defects immediately.")


def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return None
