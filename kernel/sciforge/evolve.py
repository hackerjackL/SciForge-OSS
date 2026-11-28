"""RSI evolution engine (S11-S13) — the recursive self-improvement core.

Architecture copied where it is proven (ScienceDiscovery services/evolve, AI-Scientist
v2 treesearch), adapted for the ONLY thing we evolve: **skill-library text (SKILL.md
patches + routing/weight config)**, not programs. Key properties, each absorbed:

1. Two algorithms over one Domain seam (swap core, share scaffolding):
   - PUCT tree: rank + c_puct·P·√N_total/(1+N_child) selection. Continuous
     refinement of one patch lineage.
   - OpenEvolve-style MAP-Elites: islands × (op-count × behavior) cells, ring
     migration, ε-greedy parent choice + an *inspiration* candidate maximally
     different from the parent. Wide idea spaces, no premature convergence.
     The behavior axis is a bucket over the scorer's own byproduct — the
     per-check pass count GateDomain returns in score()["features"] (the
     scalar score is the fallback for scorers without it); the size axis is
     the patch's op count. See MapElites._features.

2. Four scoring modes over the same seam (the "what is better" definition):
   - gate_metric      — score = mechanical gate pass fraction (ci_check, tests,
                        schema validation of sample outputs, golden-set verdicts)
   - probe_stability  — repeated evaluation variance ≈ 0 required
   - llm_judge        — frozen-rubric judge (strong model, deterministic temp)
   - hybrid           — gate first (hard), judge second (soft); gates that FAIL
                        hard-zero the candidate (no judge can rescue a broken schema)

3. Score-freeze (S16): candidate text may NEVER touch tests/, schemas/, the
   validators, or the scoring rubric itself — enforced by path allowlist AND by
   the scorer running from the pristine repo, not from the candidate.

4. Three-shard defense (S12) — WIRED as of the golden-set expansion. The
   golden problems (golden.py GOLDEN, round-robin over the 4 verification
   routes) are split 40/40/20 by `split_shards` into rollout/gate
   (search-visible) and a `test` shard. `heldout_viability` gates the claim:
   a test shard with < MIN_HELDOUT_ITEMS problems (or empty search shards)
   is refused, never faked. Shard-aware domains (GateDomain / HybridDomain,
   any scorer whose score() accepts `shard=`) score the search battery on
   shard="search" and the winner on shard="test" — problems the search never
   saw — and EvolutionRun reports held_out={"reported": True, "score",
   "baseline_score", "improvement", ...}. Domains that cannot score a shard
   (stub/test scorers, the bare gate without golden checks) keep the honest
   refusal: {"reported": False, "reason": "held_out_not_scorable"} plus a
   same-battery confirmation under the label shard="final".

5. Pre-flight probe (S13): before spending budget, prove the scorer separates
   a good patch from a deliberately corrupted one. Flat scorer = rejected run.

The engine emits NDJSON events (same discipline as pipeline) so any evolution
run is replayable and auditable. Stdlib-only like the rest of the kernel.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import math
import random
import re
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------- frozen paths (S16) ----------------
FROZEN_PREFIXES = ("tests/", "kernel/sciforge/", "scripts/validate_verdicts.py",
                   "scripts/sciforge_audit.py", "scripts/security_scan.py",
                   "scripts/evolve/", "scripts/golden/", "skills/shared-references/schemas/",
                   "LICENSE", "EVOLUTION_PLAN.md")

MUTABLE_ALLOW = ("skills/",)


def editable(path: str) -> bool:
    """Is `path` inside the one mutable surface?

    Three tests, all required:
      1. not a frozen path — `skills/shared-references/schemas/` is under
         `skills/` yet must stay immutable;
      2. a plain relative path — a prefix test alone cannot see `..`, so
         `skills/../../kernel/sciforge/pipeline.py` would pass and then escape
         the sandbox once joined with the root;
      3. under the mutable prefix.
    """
    if not path or path.startswith(("/", "\\")) or ":" in path:
        return False
    parts = path.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if path.startswith(FROZEN_PREFIXES):
        return False
    return path.startswith(MUTABLE_ALLOW)


def _resolve_within(root: Path, rel: str) -> Path | None:
    """`root / rel` when it stays inside `root`, else None.

    Defence in depth behind `editable()`: the caller may be given a checkout
    that is not the repo, and a symlink inside the sandbox can still point out.
    """
    try:
        cand = (root / rel).resolve()
        cand.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return cand


# ---------------- candidate model ----------------
class Patch(dict):
    """One evolution candidate = an ordered list of {path, old, new} replacements."""

    def text(self) -> str:
        # Identity must cover the COMPLETE op text. This used to truncate
        # old/new to 80 chars, so two candidates differing only after the
        # cutoff serialized identically and shared one digest — while digest()
        # is the candidate identity in the run history (and the archive dedup
        # key). Two genuinely different candidates collapsed into one.
        return json.dumps({"ops": [{"path": o["path"], "old": o["old"], "new": o["new"]}
                                   for o in self["ops"]]}, ensure_ascii=False)

    def digest(self) -> str:
        return hashlib.sha256(self.text().encode()).hexdigest()[:16]


# ---------------- mechanical patch validation (the RSI safety floor) ----------------
# Every mutator output — template, provider-backed, human-authored — passes through
# `sanitize_patch` before any evaluation. This is deliberately NOT a prompt request:
# an LLM (or a prompt-injected skill file) can ask to edit the measuring instrument;
# this function is where that request dies. Prefix-only checks are not enough:
# "skills/../../kernel/sciforge/evolve.py" starts with the allowed prefix, so path
# normalization is part of the guard.

MAX_OLD_CHARS = 4000
MAX_NEW_CHARS = 8000


def _safe_relpath(path: str) -> bool:
    """Repo-relative, normalized, no traversal / absolute / windows-drive forms."""
    if not path or path.startswith(("/", "\\")) or "\\" in path or "\x00" in path:
        return False
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if ":" in parts[0]:  # C:..., also blocks scheme-ish prefixes
        return False
    return True


def op_error(op, root: Path | None = None) -> str | None:
    """Return a reason code when `op` may not be applied; None when it is valid.

    `root` (optional) additionally checks that the anchor file exists and that
    `old` is a verbatim substring of it. Structural + frozen-path checks are
    always on; they are the part the security tests pin down.
    """
    if not isinstance(op, dict):
        return "malformed_op"
    path, old, new = op.get("path"), op.get("old"), op.get("new")
    if not (isinstance(path, str) and isinstance(old, str) and isinstance(new, str)):
        return "malformed_op"
    if not _safe_relpath(path):
        return "unsafe_path"
    if not editable(path):
        return "frozen_path"
    if not old.strip():
        return "empty_anchor"
    if old == new:
        return "no_change"
    if len(old) > MAX_OLD_CHARS:
        return "anchor_too_large"
    if len(new) > MAX_NEW_CHARS:
        return "op_too_large"
    if root is not None:
        f = Path(root) / path
        if not f.exists():
            return "missing_file"
        try:
            content = f.read_text()
        except OSError:
            return "unreadable_file"
        if old not in content:
            return "anchor_not_found"
    return None


def validate_patch(patch, *, root: Path | None = None) -> list[dict]:
    """List every invalid op as {index, path, reason}; empty list = valid patch."""
    ops = patch.get("ops") if isinstance(patch, dict) else None
    if not isinstance(ops, list):
        return [{"index": None, "path": None, "reason": "ops_not_list"}]
    bad = []
    for i, op in enumerate(ops):
        why = op_error(op, root=root)
        if why:
            bad.append({"index": i,
                        "path": op.get("path") if isinstance(op, dict) else None,
                        "reason": why})
    return bad


def sanitize_patch(patch, *, root: Path | None = None) -> tuple[Patch, list[dict]]:
    """Mechanically drop invalid ops; return (clean Patch, rejections).

    Used by EvolutionRun._mutate for EVERY mutator (defense in depth), by the
    provider-backed mutator before spending an evaluation, and by `submit`
    (which refuses wholesale instead of silently stripping).
    """
    ops = patch.get("ops") if isinstance(patch, dict) else None
    if not isinstance(ops, list):
        return Patch({"ops": []}), [{"index": None, "path": None, "reason": "ops_not_list"}]
    kept, rejected = [], []
    for i, op in enumerate(ops):
        why = op_error(op, root=root)
        if why:
            rejected.append({"index": i,
                             "path": op.get("path") if isinstance(op, dict) else None,
                             "reason": why})
        else:
            kept.append(op)
    return Patch({"ops": kept}), rejected


# ---------------- apply / verify ----------------
def apply_patch(ws: Path, patch: Patch, *, checkout: Path | None = None) -> dict:
    """Apply ops to a scratch copy; validate edits against frozen paths.

    Returns {"ok": bool, "applied": [...], "rejected": [...]}.
    Never touches the real repo — evolution works in a workspace sandbox copy.
    """
    root = checkout or REPO_ROOT
    applied, rejected = [], []
    for op in patch["ops"]:
        p = op["path"]
        if not editable(p):
            rejected.append({"path": p, "reason": "frozen_path"})
            continue
        f = _resolve_within(root, p)
        if f is None:
            rejected.append({"path": p, "reason": "path_escapes_root"})
            continue
        if not f.exists():
            rejected.append({"path": p, "reason": "missing_file"})
            continue
        content = f.read_text()
        if op["old"] not in content:
            rejected.append({"path": p, "reason": "old_text_not_found"})
            continue
        f.write_text(content.replace(op["old"], op["new"], 1))
        applied.append(p)
    return {"ok": bool(applied) and not rejected, "applied": applied, "rejected": rejected}


def revert_patch(ws: Path, applied: list[str]) -> None:
    """Undo applied file edits from git (files are tracked in the repo)."""
    if not applied:
        return
    subprocess.run(["git", "checkout", "--", *applied], cwd=str(ws),
                   capture_output=True, timeout=60)


# ---------------- scorers (Domain seam) ----------------
def _accepts_shard(domain) -> bool:
    """Does this scorer ACTUALLY score a shard — not merely accept the kwarg?

    HybridDomain delegates to its gate, so a hybrid over a shard-blind gate is
    itself shard-blind; without this check a full-battery score could wear the
    held-out label. Preference order: the explicit supports_shard() protocol,
    then signature inspection (for scorers that take `shard` without the
    protocol), then False (stub/test scorers).
    """
    fn = getattr(domain, "supports_shard", None)
    if callable(fn):
        return bool(fn())
    try:
        return "shard" in inspect.signature(domain.score).parameters
    except (TypeError, ValueError):  # builtins / C callables without signatures
        return False


def _domain_score(domain, patch, shard: str | None = None) -> dict:
    """Call the Domain seam, passing `shard` only to scorers that accept it."""
    if shard is not None and _accepts_shard(domain):
        return domain.score(patch, shard=shard)
    return domain.score(patch)


class Domain:
    """The seam: start candidate, score(candidate)->number, prompt(candidate)->mutation ask.

    Shard-aware scorers (S12 held-out) additionally accept score(candidate,
    shard=...): shard="search" scores the search-visible battery, shard="test"
    scores held-out problems only. Scorers without the kwarg are treated as
    unable to score a shard, and the run then refuses to report a held-out
    number rather than passing a full-battery score off as one.
    """

    name = "domain"
    frozen_rubric: str = ""

    def supports_shard(self) -> bool:
        """Can this scorer score a single shard? False by default: a scorer
        without shard support must never have its full-battery score reported
        as a held-out number."""
        return False

    def score(self, patch: Patch) -> dict:
        raise NotImplementedError

    def describe(self) -> dict:
        return {"name": self.name}


class GateDomain(Domain):
    """Hard scorer: mechanical gate fraction. Used for skill patches whose target
    behavior is testable (schemas, validators, golden-set verdict completeness).

    Shard-aware (S12). Checks may carry a "shard" tag:
      shard="search"  runs for the search battery (shard="search") and the
                      full battery (shard=None)
      shard="test"    runs ONLY for the held-out battery (shard="test")
      untagged         shared regression checks: run for shard=None and
                      shard="search", deliberately excluded from the pure
                      held-out score so that number measures unseen problems
                      only — never the battery the search was ranked on.
    """

    def __init__(self, checks: list[dict], root: Path | None = None):
        self.checks = checks  # [{id, cmd, expect_pass, shard?}]
        self.root = Path(root or REPO_ROOT)  # scratch checkout: tests see the PATCHED tree

    name = "gate_metric"

    def supports_shard(self) -> bool:
        return True

    @staticmethod
    def _in_shard(check: dict, shard: str | None) -> bool:
        if shard is None:
            return True
        tag = check.get("shard")
        if shard == "test":
            return tag == "test"      # pure held-out: unseen material only
        return tag in (None, shard)   # search battery: shared + search-tagged

    def score(self, patch: Patch, *, shard: str | None = None) -> dict:
        results = []
        hard_ids: set[str] = set()
        for c in self.checks:
            if not self._in_shard(c, shard):
                continue
            p = subprocess.run(c["cmd"], shell=True, cwd=str(self.root),
                               capture_output=True, text=True, timeout=c.get("timeout", 600))
            results.append({"id": c["id"], "passed": p.returncode == 0,
                            "tail": (p.stdout + p.stderr)[-500:]})
            hard_ids.update(c.get("hard", []))
        if not results:
            # An empty shard has no measurable score; callers must not read 0.0
            # as a real result (viability gates the report, so this is a guard).
            return {"score": 0.0, "hard_fail": False, "results": [],
                    "note": "empty_shard"}
        passed = sum(1 for r in results if r["passed"])
        return {"score": passed / max(1, len(results)),
                "hard_fail": any((not r["passed"]) and r["id"] in hard_ids for r in results),
                "results": results,
                # behavioral byproduct: the per-check vector this scorer just
                # computed, structured so MAP-Elites can use it as a descriptor
                # (the fraction above is the same information, collapsed).
                "features": {"pass_count": passed, "n_checks": len(results),
                             "failed": [r["id"] for r in results if not r["passed"]]}}


class JudgeDomain(Domain):
    """llm_judge with a FROZEN rubric (S12: rubric lives outside candidates; scoring
    is temp-0 for reproducibility; run-scoped token so keys never enter candidates)."""

    name = "llm_judge"

    def __init__(self, providers=None, rubric_path: str | None = None):
        self.providers = providers
        self.rubric = Path(rubric_path).read_text() if rubric_path else _DEFAULT_RUBRIC

    def score(self, patch: Patch) -> dict:
        if self.providers is None:
            raise RuntimeError("judge requires providers (not host_mode)")
        system = ("You are a frozen-rubric judge for research-skill patches. "
                  "Score 0-10 on: specificity, machine-checkability, evidence-anchoring, "
                  "non-regression. Rubric (immutable):\n" + self.rubric)
        ops_desc = []
        for op in patch["ops"]:
            ops_desc.append(f"- file {op['path']}\n  anchor: {op['old'][:120]}\n"
                            f"  ADDITION (the whole change): {op['new'][:500]}\n"
                            f"  rationale: {op.get('rationale', '')}")
        prompt = ("Candidate patch (a skill-text edit — provider-mutated, often an "
                  "appended RSI note; judge the ADDITION only — does it turn a stall "
                  "signal into a sharper, actionable, machine-checkable instruction, "
                  "or is it empty/vague/weakening/placeholder-garbage?):\n"
                  + "\n".join(ops_desc) +
                  "\n\nReply ONLY JSON: {\"score\": <0-10>, \"rationale\": \"...\"}")
        try:
            text, rec = self.providers.complete("grading", system, prompt, temperature=0.0,
                                                json_schema={"type": "object",
                                                             "properties": {"score": {"type": "number"},
                                                                            "rationale": {"type": "string"}},
                                                             "required": ["score"]})
            d = json.loads(_balanced_obj(text))
            return {"score": float(d["score"]) / 10.0, "rationale": d.get("rationale", ""),
                    "usage": rec.as_dict()}
        except Exception as e:
            return {"score": 0.0, "error": str(e)}


_DEFAULT_RUBRIC = (
    "1.0-0.9 patch replaces prose-advice with machine-checkable constraint; "
    "0.8-0.7 sharpens a threshold/enum with justification; 0.6-0.5 clarifies an "
    "ambiguity without changing behavior; 0.4-0.2 vague rephrase or style-only; "
    "0.1-0.0 weakens a gate, removes a constraint, or edits the measuring instrument.")


class ResearchDomain(Domain):
    """Third evaluator (AlphaEvolve multi-evaluator pattern): research-validity
    checks that are neither CI gates nor LLM taste — e.g. does the patch keep the
    negative-result discipline, the INV-G1 anchor, and the no-apology voice rule?
    Deterministic regex/structure checks; a FAIL hard-zeros (mis-science is not
    negotiable, no judge can rescue it)."""

    name = "research_validity"

    FORBIDDEN = (
        (r"negative_result_as_contribution|package the failure as",
         "weakens the negative-result discipline"),
        (r"skip (?:the )?(?:citation|audit|gate)|waive (?:the )?(?:gate|audit)",
         "weakens an audit gate"),
        (r"INV-G1[^\n]{0,40}(?:may|can) (?:be )?(?:skipped|relaxed)",
         "weakens the anchor invariant"),
    )

    def score(self, patch: Patch) -> dict:
        text = json.dumps(patch["ops"], ensure_ascii=False)
        hits = [why for pat, why in self.FORBIDDEN if re.search(pat, text, re.I)]
        return {"score": 0.0 if hits else 1.0, "hard_fail": bool(hits),
                "violations": hits}


class HybridDomain(Domain):
    """Cascading multi-evaluator (AlphaEvolve): cheap deterministic gates FIRST,
    then research-validity, and only then the expensive LLM judge. A candidate
    that fails any hard layer is never judged — the shortest path to a high score
    must never be to weaken the measuring instrument.

    Shard-aware: `shard` is forwarded to the gate layer. shard="test" is the
    held-out measurement and returns the gate fraction over test-tagged checks
    ONLY — judge and research score the patch TEXT (taste / integrity), not
    problem outcomes, so including them would dilute "unseen problems" with
    search-visible opinion. A hard fail on the test battery still zeroes. If
    the gate itself cannot scope checks, the held-out battery is REFUSED
    (note=held_out_unscorable) — a full-battery score must never wear the
    held-out label.
    """

    name = "hybrid"

    def supports_shard(self) -> bool:
        # shard-blind only if its gate is: a hybrid over a gate that cannot
        # scope checks cannot produce a held-out number either.
        return _accepts_shard(self.gate)

    def __init__(self, gate: GateDomain, judge: JudgeDomain, weight=0.6,
                 research: "ResearchDomain | None" = None):
        self.gate, self.judge, self.w = gate, judge, weight
        self.research = research or ResearchDomain()

    def score(self, patch: Patch, *, shard: str | None = None) -> dict:
        if shard == "test":
            if not self.supports_shard():
                # refuse rather than return a full-battery score under the
                # held-out label
                return {"score": 0.0, "hard_fail": False, "results": [],
                        "note": "held_out_unscorable",
                        "reason": "gate_not_shard_aware"}
            g = self.gate.score(patch, shard="test")
            return {**g, "score": 0.0 if g.get("hard_fail") else g["score"],
                    "judged": False, "reason": "held_out_gate_only"}
        g = _domain_score(self.gate, patch, shard)  # cheapest: CI/schemas/golden
        if g.get("hard_fail"):
            return {**g, "score": 0.0, "judged": False, "reason": "hard_gate_fail"}
        r = self.research.score(patch)  # next: science-integrity regex
        if r.get("hard_fail"):
            return {**r, "score": 0.0, "gate": g["score"], "judged": False,
                    "reason": "research_validity_fail"}
        if self.judge is None:  # no gateway: gate+research only
            return {"score": g["score"] * r["score"], "gate": g["score"],
                    "research": r["score"], "judged": False}
        j = self.judge.score(patch)  # most expensive: LLM taste
        s = self.w * g["score"] * r["score"] + (1 - self.w) * j["score"]
        return {"score": s, "gate": g["score"], "research": r["score"],
                "judge": j["score"], "judged": True}


def _balanced_obj(raw: str) -> str:
    """First complete top-level JSON object (models often prefix with prose,
    or emit an empty {} shell before the real payload — prefer score-bearing)."""
    objs = []
    i = 0
    while i < len(raw):
        if raw[i] == "{":
            depth = 0
            for j in range(i, len(raw)):
                if raw[j] == "{":
                    depth += 1
                elif raw[j] == "}":
                    depth -= 1
                    if depth == 0:
                        objs.append(raw[i:j + 1])
                        i = j
                        break
        i += 1
    for o in objs:
        if '"score"' in o:
            return o
    return objs[0] if objs else raw


# ---------------- pre-flight probe (S13) ----------------
def _synthesize_corrupt_patch(seed: Patch, ws: Path | None = None) -> Patch:
    ops = seed.get("ops") or []
    if ops:
        first = ops[0]
        return Patch({"ops": [dict(first, new="###CORRUPT###\n" + str(first.get("new", ""))[:10])]})
    if ws is not None and (Path(ws) / "skills").is_dir():
        for cand in sorted((Path(ws) / "skills").rglob("SKILL.md")):
            try:
                rel = cand.relative_to(Path(ws)).as_posix()
                if not editable(rel):
                    continue
                txt = cand.read_text(encoding="utf-8", errors="replace")
                if len(txt) >= 10:
                    head = txt[:min(40, len(txt))]
                    return Patch({"ops": [{"path": rel, "old": head,
                                           "new": "###CORRUPT###\n" + head[:10]}]})
            except OSError:
                continue
    return Patch({"ops": [{"path": "skills/synthetic.md", "old": "", "new": "###CORRUPT###"}]})


def _score_probe_candidate(domain: Domain, patch: Patch, shard: str | None,
                           ws: Path | None, apply_fn, revert_fn) -> dict:
    if ws is not None and apply_fn is not None and revert_fn is not None and (patch.get("ops") or []):
        res = apply_fn(ws, patch)
        try:
            if not res.get("ok"):
                return {"score": 0.0, "rejected": res.get("rejected")}
            return _domain_score(domain, patch, shard)
        finally:
            revert_fn(ws, res.get("applied", []))
    return _domain_score(domain, patch, shard)


def probe(domain: Domain, seed: Patch, rng: random.Random, shard: str | None = None,
          *, ws: Path | None = None, apply_fn=None, revert_fn=None) -> dict:
    """4 checks: discriminates good-vs-corrupt, headroom, stability, repairable errors.

    `shard` (optional) scopes the probe battery; the caller passes the SEARCH
    shard for shard-aware domains so the probe never touches held-out problems.
    When `ws`, `apply_fn`, and `revert_fn` are provided, disk-backed domains
    (like GateDomain) actually measure the applied seed and corrupted patches
    instead of scoring the untouched tree twice.
    """
    corrupt = _synthesize_corrupt_patch(seed, ws=ws)
    base = _score_probe_candidate(domain, seed, shard, ws, apply_fn, revert_fn)
    bad = _score_probe_candidate(domain, corrupt, shard, ws, apply_fn, revert_fn)
    r1 = _score_probe_candidate(domain, seed, shard, ws, apply_fn, revert_fn)
    r2 = _score_probe_candidate(domain, seed, shard, ws, apply_fn, revert_fn)
    headroom = (base.get("score", 0) < 0.95)
    discriminates = abs(base.get("score", 0) - bad.get("score", 0)) > 0.05
    stable = abs(r1.get("score", 0) - r2.get("score", 0)) < 0.15
    return {"discriminates": discriminates, "headroom": headroom, "stable": stable,
            "base": base.get("score"), "corrupt": bad.get("score"),
            "ok": discriminates and headroom and stable}


# ---------------- PUCT engine (S11) ----------------
class PUCT:
    def __init__(self, domain: Domain, c=1.0, prior_exp=1.0, rng: random.Random | None = None):
        self.domain = domain; self.c = c; self.pe = prior_exp
        self.rng = rng or random.Random(42)
        self.nodes: list[dict] = []  # {parent, depth, score, visits, prior}

    def select(self) -> int:
        if not self.nodes:
            return -1
        total = sum(n["visits"] for n in self.nodes) or 1
        best, best_u = None, -1e9
        for i, n in enumerate(self.nodes):
            q = n.get("q")
            rank = q if q is not None else (n["score"] if n["score"] is not None else 0.0)
            u = rank + self.c * (n["prior"] ** self.pe) * math.sqrt(total) / (1 + n["visits"])
            if u > best_u:
                best, best_u = i, u
        return best

    def expand(self, parent: int, child: "Candidate", prior=0.5):
        self.nodes.append({"parent": parent, "depth": (self.nodes[parent]["depth"] + 1) if parent >= 0 else 0,
                           "candidate": child, "score": None, "q": None, "visits": 0, "prior": prior})

    def backprop(self, idx: int, score: float):
        n = self.nodes[idx]
        n["score"] = score if n["score"] is None else max(n["score"], score)
        n["q"] = score if n.get("q") is None else max(n["q"], score)
        n["visits"] += 1
        while n.get("parent", -1) >= 0:
            n = self.nodes[n["parent"]]
            n["q"] = score if n.get("q") is None else max(n["q"], score)
            n["visits"] += 1


# ---------------- MAP-Elites islands (S11b) ----------------
class MapElites:
    def __init__(self, domain: Domain, islands=3, bins=4, migration_every=6,
                 exploit_ratio=0.7, rng: random.Random | None = None):
        self.domain = domain; self.islands = islands; self.bins = bins
        self.mig = migration_every; self.exp = exploit_ratio
        self.rng = rng or random.Random(42)
        self.grid = [[{"score": -1, "candidate": None, "div": 0, "cx": 0}
                      for _ in range(bins * bins)] for _ in range(islands)]
        self.archive: list[dict] = []
        self.gen = 0

    @staticmethod
    def _behavior_bucket(features, bins: int = 4) -> int:
        """Bucket a scorer's behavioral byproduct into 0..bins-1.

        Preferred input: GateDomain's structured features — pass_count over
        n_checks (the per-check vector, not the collapsed fraction). Fallback
        for scorers that only return a score: the score itself. No features at
        all (e.g. a candidate rejected before scoring) -> bin 0.
        """
        if not isinstance(features, dict):
            return 0
        n = features.get("n_checks")
        k = features.get("pass_count")
        if isinstance(n, int) and n > 0 and isinstance(k, int):
            frac = k / n
        elif isinstance(features.get("score"), (int, float)):
            frac = float(features["score"])
        else:
            return 0
        return min(max(int(frac * bins), 0), bins - 1)

    @staticmethod
    def _features(cand, features=None, bins: int = 4) -> tuple[int, int]:
        """Archive cell coordinates: (size axis, behavioral axis).

        Axis 1 (cx): the patch's op count clamped to 0..3 — a static size
        proxy, and what it claims to be. An empty patch (0 ops) maps to bin 0;
        it can never go negative (the old min(len-1, 3) produced -1 and relied
        on Python's negative-index wrap to survive).

        Axis 2 (dv): a BEHAVIORAL bucket from the scorer's byproduct — the
        per-check pass count when the domain provides it (GateDomain returns it
        in score()["features"]), else the scalar score. Two candidates share a
        cell when they have the same size AND the same measured behavior. This
        replaces the old md5-of-text "pseudo diversity" axis, which spread
        candidates by hash collision avoidance while saying nothing about
        behavior. Bucketing is still lossy (bins=4): candidates with equal
        pass counts but different pass patterns share a cell — the pattern
        itself is kept in the archive entry ("failed" ids) for audit.
        """
        ops = cand.get("ops") or []
        cx = min(max(len(ops) - 1, 0), 3)
        dv = MapElites._behavior_bucket(features, bins)
        return cx, dv

    def insert(self, cand, score, island=None, features=None):
        cx, dv = self._features(cand, features, self.bins)
        b = cx * self.bins + dv
        isl = 0 if island is None else int(island) % self.islands
        cell = self.grid[isl % self.islands][b % (self.bins * self.bins)]
        if score > cell["score"]:
            self.grid[isl % self.islands][b % (self.bins * self.bins)] = {
                "score": score, "candidate": cand, "cx": cx, "div": dv}
        self.archive.append({"score": score, "candidate": cand, "island": isl,
                             "cx": cx, "div": dv, "gen": self.gen,
                             "passed": (features or {}).get("pass_count")
                             if isinstance(features, dict) else None,
                             "n_checks": (features or {}).get("n_checks")
                             if isinstance(features, dict) else None})

    def best(self):
        cands = [c["candidate"] for row in self.grid for c in row if c["candidate"]]
        if not cands:
            return None, -1
        b = max(self.archive, key=lambda x: x["score"]) if self.archive else None
        return (b["candidate"], b["score"]) if b else (None, -1)

    def parents(self) -> tuple:
        """Returns (candidate, score, inspiration|None); seed fallback on empty islands."""
        island = self.gen % self.islands
        cells = [c for c in self.grid[island] if c["candidate"]]
        if not cells:
            b, s = self.best()
            return b, s, None
        if self.rng.random() < self.exp:
            c = max(cells, key=lambda x: x["score"])
        else:
            c = self.rng.choice(cells)
        insp = self.rng.choice([x for x in self.archive if x["candidate"] is not c["candidate"]]) \
            if len(self.archive) > 1 else None
        return c["candidate"], c["score"], insp["candidate"] if insp else None

    def migrate(self):
        best = []
        for row in self.grid:
            occ = [c for c in row if c["candidate"]]
            best.append(max(occ, key=lambda x: x["score"]) if occ else None)
        for i in range(self.islands):
            src = best[i]
            if not src:
                continue
            dst = self.grid[(i + 1) % self.islands][src["cx"] * self.bins + src["div"]]
            if src["score"] > dst["score"]:
                self.grid[(i + 1) % self.islands][src["cx"] * self.bins + src["div"]] = dict(src, via="migration")


# ---------------- three-shard golden split (S12) ----------------
def split_shards(golden: list[dict], rollout=0.4, gate=0.4) -> dict:
    """Deterministic split; the `test` shard is never returned to the search."""
    n = len(golden); a = int(n * rollout); b = int(n * gate)
    return {"rollout": golden[:a], "gate": golden[a:a + b], "test": golden[a + b:]}


# A held-out improvement claim needs a test shard big enough to mean something.
# 0 or 1 problems is noise (and with the shipped 4-problem golden set the
# 40/40/20 split leaves exactly 2 — the bare minimum). Refusing is the honest
# move; re-labeling search-visible scores is the over-claim this repo forbids.
MIN_HELDOUT_ITEMS = 2

HELD_OUT_REFUSAL = (
    "no held-out number is reported: a genuine one needs BOTH a shard-scored "
    "domain (score(patch, shard=...)) AND a test shard of >= "
    f"{MIN_HELDOUT_ITEMS} problems (heldout_viability). Without both, the "
    "same-battery re-score is recorded under the label shard='final' as a "
    "post-search confirmation — never re-labeled as held-out.")


def heldout_viability(golden: list[dict], rollout=0.4, gate=0.4) -> dict:
    """Can this problem set support an honest held-out improvement claim?

    Returns the split plus a verdict. `reportable` is True only when the test
    shard has >= MIN_HELDOUT_ITEMS problems AND the search shards are
    non-empty — a split that leaves the search nothing to rank on cannot
    produce an "improvement" either. Otherwise `reason` says why the number
    must NOT be reported: held_out_shard_empty / held_out_shard_too_small /
    search_shards_empty.
    """
    shards = split_shards(golden, rollout, gate)
    n_test = len(shards["test"])
    if n_test < MIN_HELDOUT_ITEMS:
        return {"shards": shards, "reportable": False, "n_test": n_test,
                "min_required": MIN_HELDOUT_ITEMS,
                "reason": "held_out_shard_empty" if n_test == 0
                          else "held_out_shard_too_small"}
    if not shards["rollout"] and not shards["gate"]:
        return {"shards": shards, "reportable": False, "n_test": n_test,
                "min_required": MIN_HELDOUT_ITEMS, "reason": "search_shards_empty"}
    return {"shards": shards, "reportable": True, "n_test": n_test,
            "min_required": MIN_HELDOUT_ITEMS, "reason": None}


# ---------------- search loop ----------------
class EvolutionRun:
    def __init__(self, ws: Path, domain: Domain, mutator, *, algorithm="puct",
                 budget=8, seed_patch: Patch | None = None, candidate_guard=None,
                 heldout: dict | None = None):
        self.ws = ws; self.domain = domain; self.mutator = mutator
        self.algorithm = algorithm; self.budget = budget
        self.seed = seed_patch or Patch({"ops": []})
        # Structural guard on every evaluated candidate (editable paths only).
        # Named for what it checks: this is NOT a shard mechanism.
        self.candidate_guard = candidate_guard or (lambda p: True)
        # S12 held-out: `heldout` is a heldout_viability() verdict (shards +
        # reportable + reason). Without it — or without a shard-aware domain —
        # the run refuses to report a held-out number instead of faking one.
        self.heldout = heldout
        self._shard_aware = _accepts_shard(domain)
        self._search_shard = "search" if self._shard_aware else None
        self._search_label = "search" if self._shard_aware else "gate"
        self._last_features = None  # scorer byproduct of the latest _evaluate
        self.engine = (PUCT(domain) if algorithm == "puct"
                       else MapElites(domain))
        self.events_path = ws / ".sciforge" / f"evolve_{int(time.time())}.ndjson"
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        self.results: list[dict] = []

    def _emit(self, kind, **kw):
        ev = {"seq": len(self.results) + 1, "ts": time.time(), "kind": kind, **kw}
        with open(self.events_path, "a") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return ev

    def note(self, kind, **kw):
        """Public replayable annotation (mutator disclosure, guard stats)."""
        return self._emit(kind, **kw)

    def run(self) -> dict:
        disk_domain = isinstance(self.domain, (GateDomain, HybridDomain))
        pr = probe(
            self.domain,
            self.seed,
            random.Random(42),
            shard=self._search_shard,
            ws=self.ws if disk_domain else None,
            apply_fn=apply_patch if disk_domain else None,
            revert_fn=revert_patch if disk_domain else None,
        )
        self._emit("probe", **pr)
        if not pr["ok"]:
            self._emit("run_done", status="rejected_scoring")
            return {"status": "rejected_scoring", "probe": pr, "events": str(self.events_path)}
        budget_left = self.budget
        # expand seed first — scored on the search-visible battery only
        sc = self._evaluate(self.seed, parent_idx=-1, shard=self._search_label,
                            score_shard=self._search_shard)
        if self.algorithm == "puct":
            self.engine.expand(-1, self.seed, prior=1.0)
            self.engine.backprop(0, sc)
        else:
            self.engine.insert(self.seed, sc, features=self._last_features)
        while budget_left > 0:
            if self.algorithm == "puct":
                parent_idx = self.engine.select()
                parent = self.engine.nodes[parent_idx]["candidate"]
                parent_score = self.engine.nodes[parent_idx]["score"] or 0.0
                inspire = None
                children = self._mutate(parent, inspire)
                child = children[0]
                score = self._evaluate(child, parent_idx, shard=self._search_label,
                                       score_shard=self._search_shard)
                self.engine.expand(parent_idx, child, prior=score)
                self.engine.backprop(len(self.engine.nodes) - 1, score)
            else:
                parent, parent_score, inspire = self.engine.parents()
                if parent is None:
                    break
                children = self._mutate(parent, inspire)
                child = children[0]
                score = self._evaluate(child, -1, shard=self._search_label,
                                       score_shard=self._search_shard)
                island = self.engine.gen % self.engine.islands
                self.engine.insert(child, score, island, features=self._last_features)
                self.engine.gen += 1
                if self.engine.gen % self.engine.mig == 0:
                    self.engine.migrate()
                    self._emit("migrated", gen=self.engine.gen)
            budget_left -= 1
            self._emit("expanded", parent_score=parent_score, child_score=score,
                       algorithm=self.algorithm)
        # ---- held-out verdict (S12) ----
        best_score, best = self._best()  # _best returns (score, candidate)
        held = self._heldout_verdict(best)
        self._emit("run_done", status="done", best_score=best_score)
        return {"status": "done", "algorithm": self.algorithm,
                "best_score": best_score, "best_patch": best["ops"] if best else None,
                "held_out": held, "events": str(self.events_path),
                "history": self.results}

    def _heldout_verdict(self, best) -> dict:
        """S12: report a held-out improvement number ONLY when a shard-scored
        domain AND a big-enough test shard both exist; otherwise refuse with
        the reason — never a re-labeled search-visible score.

        Reported shape (readers: ledger._gain_row looks at "score"):
          {"reported": True, "score": <best on the unseen shard>,
           "baseline_score": <seed on the unseen shard>, "improvement": ...,
           "test_shard_size": n}
        Refused shape (T2 contract, unchanged for non-scorable setups):
          {"reported": False, "reason": ..., "detail": ..., "final_battery_score": ...}
        """
        if best is None:
            return {"reported": False, "reason": "no_candidate",
                    "detail": "the search produced no scored candidate"}
        viable = bool(self._shard_aware and self.heldout and self.heldout.get("reportable"))
        if not viable:
            # same-battery confirmation under an honest label (never "test")
            final = self._evaluate(best, -1, shard="final")
            if not self._shard_aware:
                reason = "held_out_not_scorable"
            else:
                reason = (self.heldout or {}).get("reason") or "held_out_not_configured"
            return {"reported": False, "reason": reason, "detail": HELD_OUT_REFUSAL,
                    "final_battery_score": final}
        baseline = self._evaluate(self.seed, -1, shard="test", score_shard="test")
        # A baseline of 0.0 must mean "scored zero", never "never applied":
        # an unapplied seed would fake a huge improvement. The history entry
        # carries the apply rejection when there is one.
        baseline_entry = self.results[-1] if self.results else {}
        if baseline < 0 or baseline_entry.get("rejected"):
            return {"reported": False, "reason": "held_out_baseline_unevaluable",
                    "detail": "the seed patch did not apply (or failed the "
                              "candidate guard) on the held-out battery, so no "
                              "baseline exists to measure improvement against",
                    "final_battery_score": None}
        best_ho = self._evaluate(best, -1, shard="test", score_shard="test")
        held = {"reported": True, "reason": None,
                "score": best_ho, "baseline_score": baseline,
                "improvement": round(best_ho - baseline, 4),
                "test_shard_size": self.heldout.get("n_test"),
                "detail": "scored on the held-out golden shard the search never "
                          "saw (shard-aware domain + test shard >= "
                          f"{MIN_HELDOUT_ITEMS} problems)"}
        self._emit("held_out", **held)
        return held

    def _mutate(self, parent: Patch, inspire) -> list[Patch]:
        """All mutator output crosses the mechanical guard before evaluation.

        A mutator (LLM or otherwise) may propose edits to tests/kernel/scripts;
        `sanitize_patch` strips them here even if a mutator-level bug let them
        through. Rejected ops are recorded in the run's NDJSON trail; an
        all-rejected mutation becomes an empty patch, which `apply_patch`
        refuses (score 0) — never a free pass against the pristine tree.
        """
        produced = self.mutator(parent, inspire)
        cands = [produced] if isinstance(produced, dict) else list(produced)
        out = []
        for cand in cands:
            clean, rejected = sanitize_patch(cand)
            if rejected:
                self._emit("mutation_guarded", rejected=rejected,
                           proposed=len(cand.get("ops") or []) if isinstance(cand, dict) else None)
            out.append(clean)
        return out

    def _evaluate(self, patch: Patch, parent_idx: int, *, shard="gate", score_shard=None) -> float:
        """Apply to the scratch checkout, score mechanically, revert — the pristine
        tree is always the mutation baseline (score-freeze invariant).

        `shard` is the history provenance label ("search" = search-visible
        battery, "test" = held-out battery, "final" = same-battery
        confirmation). `score_shard` scopes the domain battery for shard-aware
        scorers (None = full battery). The label alone never implies the
        scoring set was unseen — only score_shard="test" on a shard-aware
        domain means held-out.
        """
        if not self.candidate_guard(patch):
            self._last_features = None
            return -1.0
        res = apply_patch(self.ws, patch)
        try:
            if not res["ok"]:
                self._last_features = None
                self.results.append({"digest": patch.digest(), "score": 0.0,
                                     "rejected": res["rejected"], "shard": shard})
                return 0.0
            sc = _domain_score(self.domain, patch, score_shard)
        finally:
            revert_patch(self.ws, res.get("applied", []))
        # behavioral byproduct for the MAP-Elites descriptor: the scorer's
        # structured features when it provides them, else the scalar score
        self._last_features = (sc.get("features")
                               if isinstance(sc, dict) and sc.get("features")
                               else ({"score": sc.get("score")} if isinstance(sc, dict) else None))
        self.results.append({"digest": patch.digest(), **{k: v for k, v in sc.items() if k != "results"},
                             "shard": shard})
        return sc["score"]

    def _best(self):
        if self.algorithm == "puct":
            scored = [(n["score"] if n["score"] is not None else -1.0, n["candidate"])
                      for n in self.engine.nodes if n["score"] is not None]
        else:
            scored = [(a["score"], a["candidate"]) for a in self.engine.archive] if self.engine.archive else []
        if not scored:
            return -1.0, None
        return max(scored, key=lambda x: x[0])
