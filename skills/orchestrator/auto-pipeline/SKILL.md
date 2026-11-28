---
name: auto-pipeline
description: "SciForge-OSS autonomous 26-node research pipeline: one scientific question → submission-ready paper. Idea discovery → theory derivation → experiments → logic/leakage audits → paper writing → compile → cross-model review → citation audit. Includes human_skip=true (production-grade checkpoint skip), a figure budget with composite/group figures, Reproducibility/Data Availability statements, a LaTeX pipeline-leakage scrub gate. Invoke when the user wants a complete end-to-end research run on a specific problem or Q-id. Single-question per invocation (does not auto-iterate over all problems). Calls sub-skills (domain-learner, idea-discovery, novelty-check, universal-retrieval, theory-derivation, experiment-execution, dynamic-sandbox, dynamic-tooling, leakage-audit, logic-verification, paper-writing, paper-compile, auto-review-loop, citation-audit) via use_skill during the run."
license: MIT
metadata:
  version: "1.8.1"
  type: orchestrator
  role: single-question-research-orchestrator
  argument-hint: "[Q-id or research question] — effort: lite|balanced|max|beast, human_skip: true|false, test_mode: true|false"
---

# Auto Pipeline (SciForge-OSS — Single-Question, 26-Node DAG Loop; "21-Phase" Is the Legacy Name)

> **Status**: The **single entry orchestrator** for OSS. Executes a complete 26-node DAG research loop on **one** question supplied by the human user's prompt. **OSS does NOT auto-iterate over all problems** — each invocation processes exactly one Q-id, end-to-end. The orchestrator does NOT execute research itself — it delegates each phase to the corresponding meta-skill or support skill, reads their outputs, and feeds the next phase.
>
> **Key OSS difference from main SciForge**: main SciForge's research-pipeline branches by discipline (economics / cs-ml / physics / general) into 4 parallel pipelines each with its own framework (AIM / SOTA / PNV / none) + reviewer persona. OSS has **no discipline branch** — one universal pipeline, the universal `senior-reviewer-agnostic` persona, and the agent's runtime reasoning handles domain-specific methodology.

## Quick Reference

- **Entry point**: `/auto-pipeline "Q001: problem description" — effort: max`
- **Scope**: single-question execution, 26-node DAG loop, universal across all domains
- **Output**: complete paper (LaTeX/PDF) + all intermediate artifacts
- **Key**: single-question execution, does not iterate the problem index, human supplies the Q-id; Phase 2.5 falsification is mandatory; Phase 3→4 and Phase 5→6 require human approval
- **Optional flags**: `test_mode=true` (auto-waive the 2 human checkpoints for end-to-end stress testing — see TEST_MODE exemption below); `language=chinese`; `effort=lite|balanced|max|beast`

## Use When

Use this skill when the AI scientist needs to solve **one** user-supplied research problem end-to-end (fully autonomous research). This is the **only entry orchestrator** — it does not branch by discipline; it uses the DAG architecture to handle any scientific domain via universal meta-skills.

Typical prompts:
- "Solve Q001" / "Solve Q001: the origin and evolution of the universe"
- "run the full pipeline on Q042"
- "Run the complete research pipeline on Q015 for me"

**The human user supplies the specific Q-id** in the prompt. OSS does **not** auto-search the problem index or iterate over all questions. Each invocation = one Q-id = one complete pipeline run.

## Job

Orchestrate a complete 26-node DAG research loop. The non-negotiable goals:
1. **Each question runs the complete loop** — no phase skipped, regardless of how simple the problem seems
2. **Each phase produces a verifiable artifact** — the pipeline is documented by output files, not promises
3. **Every citation is real** — multi-layer citation verification is mandatory: arXiv existence + CrossRef DOI/metadata are the two required retrieval layers; Semantic Scholar fuzzy matching is Layer 3 and runs whenever reachable (send `SEMANTIC_SCHOLAR_API_KEY`/`S2_API_KEY` as `x-api-key` when configured). When Layer 3 is unavailable (429/quota, network, no credentials) the audit degrades to two layers (`verification_depth: "2-layer-degraded"`) and MUST disclose it in `CITATION_AUDIT.json` (`verification_depth` + `layers_verified` + `layer3_status` + `layer3_detail`); claiming 3 layers that did not run is a fabricated audit record (see [`citation-discipline.md`](../../shared-references/citation-discipline.md))
4. **Every conclusion is logic-verified** — no unsupported assertion survives to the final paper
5. **The pipeline is self-correcting** — if any phase fails or produces WARN/FAIL, auto-fallback to the relevant prior phase (bounded 3 rounds)
6. **INV-G1 PROBLEM_ANCHOR_FREEZE** — the Q-id supplied by the human is frozen at Phase 0 and referenced in every downstream phase (see [`../invariant-check/SKILL.md`](../../support/invariant-check/SKILL.md))
7. **Domain signature propagation** — the domain signature is produced ONLY by Phase 1b (`/domain-learner`) and written to `refine-logs/domain-signature.json`, consumed by all downstream phases. See [`../shared-references/domain-signature-consumer.md`](../../shared-references/domain-signature-consumer.md).
8. **Domain learner is the source of truth** (v2.8) — Phase 1a (`/domain-signature`) is downgraded to OPTIONAL fast-path hint writing `domain-signature-hint.json`, consumed only by the learner as a prior. Phase 1b (`/domain-learner`) is MUST and the sole writer of `domain-signature.json`. This eliminates the rule-hardcoded signature failure mode.

## Revision / Optimization Mode (v1.5.0 — "improve an already-finished paper")

Not every run starts from scratch: a user often hands over a **completed manuscript**
(+ optional reviewer comments + data) and wants it *optimized*, not re-derived. This is a
first-class mode of the SAME single entry point — `/auto-pipeline "..." — mode=revision` —
**not a second parallel pipeline**. It reuses every support skill; it only changes the DAG
start and what is frozen:

1. **Inputs**: `input_manuscript` (LaTeX/MD), optional `review_comments`, the run's data.
2. **Frozen**: the original core idea/contributions (INV-G1 anchors the manuscript's thesis,
   not a new Q-id); the author-supplied data. Phases 1-3 (idea-discovery/novelty) are SKIPPED.
3. **DIAGNOSIS phase** (replaces ideation): map each reviewer comment / weakness to a fix
   item with an owning support skill (stats re-run → experiment-execution; figure redo →
   unified-plotting; section rewrite → paper-writing; reference check → citation-audit),
   written to `.sciforge/refine-logs/REVISION_PLAN.md`.
4. **Targeted execution**: run only the fixes in REVISION_PLAN, using **scoped revision**
   (change only the pointed-at sections/figures; never rewrite the whole paper).
5. **Re-audit + recompile**: `sciforge_audit.py` + the full verdict gates, then paper-compile.
6. Negative/unsupported findings still go to Limitations (negative-result discipline holds).

Balanced mode selection: `mode=full` (default, from-scratch) vs `mode=revision` vs `mode=deepen`.
All three share the single orchestrator, the single renderer, and the same hard gates — one
chain, no drift from parallel pipelines.

## Deepen Mode (v1.5.0-w2 — "make an existing paper SOTA-grade WITHOUT changing its innovation")

The third first-class mode — `mode=deepen` — takes a working manuscript + its data/code and
improves **evidential depth and experimental fairness only**. The innovation structure
(core claim, method identity, contribution list) is FROZEN (INV-G1 anchors the thesis the
same way revision does); what may change is everything *around* the claim:

1. **Frozen**: core claim + contribution list + method identity. A deepen run that proposes
   a different method/claim is a drift → BLOCKED (`reason_code: deepen_frozen_violation`).
2. **DEEPEN_PLAN** (replaces DIAGNOSIS): audit the paper against the *fairness + depth*
   checklist and produce ordered, justified improvements:
   - **Fairness** (`FAIRNESS.md`): every comparison re-run under identical compute budget,
     identical data splits (frozen split hash), identical seed policy (≥ N seeds, reported
     mean±std), identical early-stopping/hyperparameter budget per method (no cherry-tuned
     baselines), and identical metric definitions. Any asymmetry → fix it, re-run, re-table.
   - **Depth** (structure-preserving): expand seeds (power: raise N until CI excludes 0 at
     the claimed effect or the claim is downgraded — never ship underpowered positives);
     full ablation ladder per contribution (each claimed component gets a remove/replace
     arm); robustness battery (falsification probes domain-selected, sensitivity sweep on
     the calibrated parameters, outlier/subsample checks); multiple-comparison control
     (Bonferroni/BH over the reported family); effect sizes + CIs in every table cell that
     carries a claim (no naked means).
   - **Evidence relocation**: any borderline positive that survives only under one
     configuration moves to "regime-limited" reporting with the regime stated — never
     deleted, never inflated.
3. **Exec**: targeted re-runs via `/experiment-execution` (same harness for all arms), then
   table regeneration via `/unified-plotting`, then `/result-to-claim` re-gating (the claim
   strength may NOT exceed the new evidence — it may only match it or drop).
4. **Fairness gate (hard)**: `FAIRNESS.json` is a registered verdict; paper tables whose
   numbers predate the fairness re-run are invalidated (`numbers_stale: true`) until
   regenerated. Publishability-score's main-experiment-logic axis REQUIRES fairness PASS.
5. **Wording contract (SCI body voice)**: the deepened paper reads as an SCI manuscript
   body, not a reviewer response or an engineering report — see writing-principles §0.6
   (stance-first, zero apologies, zero defensive framing in body text; hedges are legal
   only as precise regime statements, never as pre-emptive self-defense).

Why deepen exists: "SOTA-but-not-tuning" is the honest way to raise a paper's level —
stronger evidence for the SAME innovation, not a different innovation. This is also the
mechanism that converts "凑合但不足以发表" drafts into submission-grade ones.

## Domain Signature Propagation

The domain signature is the **central wiring mechanism** that makes domain adaptation automatic. **The learner (Phase 1b) is the single source of truth** — Phase 1a is an optional fast-path hint that the learner may consume as a prior, never the final signature.

```
Phase 1a: /domain-signature (OPTIONAL fast-path, rule-based hint)
     │  → writes refine-logs/domain-signature-hint.json (temporary hint, confidence may be < 0.7)
     │  → used only as a prior / cold-start seed for the learner; not consumed directly downstream
     ↓
Phase 1b: /domain-learner (MUST, literature-based learning)  ← single source of truth
     │  → learns domain characteristics from scratch from literature + seed papers
     │  → reads hint.json as a prior (if present) + corrects via autonomous literature retrieval
     │  → overwrites refine-logs/domain-signature.json (sole downstream consumption source)
     ↓
refine-logs/domain-signature.json (written ONLY by Phase 1b)
     ↓
Phase 2:  /idea-discovery        → reads signature → adjusts perspective weights
Phase 2.5: /adversarial-falsification → reads signature → loads domain failure modes + calibrates EG sub-dimension N/A judgments
Phase 2.5b: Engineering Grounding (EG) → reads signature → domain-specific EG sub-dimension weighting (Compute/N/A judgment)
Phase 3:  /novelty-check         → reads signature → adjusts evaluation weights
Phase 5:  /method-registry       → reads signature → adjusts hypothesis scoring criteria
Phase 6:  /verification-routing  → reads signature → routing decision (experiment-first default / theory-only exception / hybrid) → writes VERIFICATION_ROUTING.json, then dispatches Phase 6a/6b/6c
Phase 10: /result-to-claim       → reads signature → calibrates confidence
Phase 12: /paper-writing         → reads signature → selects writing style / citation format
```

**Key design (v2.8 — learner-first)**: Phase 1b is **mandatory** and is the only writer of `domain-signature.json`. Phase 1a is **optional** and writes a separate `domain-signature-hint.json` consumed only by the learner as a prior. This eliminates the "rule-hardcoded signature" failure mode: even when 1a's rules match cleanly, the learner still re-derives the signature from literature to catch rule mismatches. Each downstream skill reads `domain-signature.json` independently at startup. If the signature doesn't exist (learner failed), all skills use default behavior — the pipeline continues but flags reduced domain adaptation.

## Condensed Core Loop & Context Budget (v1.5.0 — anti-drift / anti-hallucination)

Even 1M-context runs drift when the whole skill library is injected. Keep the active
context small and the chain short:

- **Default core loop** (what most runs actually need): `idea → experiment → audit →
  write → compile → review`. Optional branches (theory-derivation, heavy retrieval waves,
  rebuttal) attach only when the domain-signature/verification-routing demands them.
- **Pointer-load per phase**: a phase loads ONLY its own SKILL.md + the references it
  declares; everything else is a path, never inlined prose (bundle-out/compact-forward per
  methodology-and-context-contract).
- **Mechanical verdicts via tool, not prose**: gates run through
  `python3 scripts/gate_all.py {problem_id}` (one call, full battery, one hard exit code;
  see "Mode A vs Mode B: Guarantee Matrix" below) or `scripts/sciforge_audit.py` for the
  wrap-up trio; the model reads the machine verdict instead of re-deriving rules.
- **Single writer per artifact** + schema-enforced verdicts + constraint re-injection at every
  boundary (existing) — the three structural anti-drift layers.

## Performance Optimizations

### Parallelization

Where possible, phases run in parallel to reduce wall-clock time:

| Parallel Group | Phases | Rationale |
|---------------|--------|-----------|
| **Group A** | Phase 4 broad wave + Phase 2 raw pool, then gap anchoring (v6.0 literature-first gap chain) | **CRUX lesson**: ideas generated before the literature is read cannot know which gaps are worth filling (arXiv:2607.27191 failure mode #1 + "identifying gaps in the literature"). Phase 4's **broad wave** runs first and emits `literature/GAP_REPORT.md` (gap-id-anchored contradictions / unsolved nodes / blanks). Phase 2 Round 1 may brainstorm a raw candidate pool in parallel, but **gap anchoring, the novelty pre-screen, and all Round 2-4 scoring MUST wait until GAP_REPORT.md is readable** — every promoted idea cites a gap-id (or one of the capped `exploratory` slots); anchoring against an empty/absent GAP_REPORT is forbidden. After MCTS selection, Phase 4's **targeted waves** retrieve per surviving idea (logged in `literature/TARGETED_WAVE_LOG.md`) before Phase 3 runs its collision matrix. If the broad wave WARNs / returns empty literature, anchoring is marked `pending-literature` and recorded faithfully — never silently degraded to guessing. |
| **Group B** | Phase 11 (unified-plotting) + Phase 12 (paper-writing) | Figures can be generated while the paper is being written |
| **Group C** | Phase 7 (leakage-audit) + Phase 8 (logic-verification) | Both audits are independent |

### Incremental MCTS

MCTS iteration is optimized to avoid re-scoring already-clear ideas:

- **Round 1**: Score all 8-12 root nodes on the 6-axis idea-fit
- **Round 2**: Only re-score **borderline** ideas (0.4-0.6 score range). Clear PASS (≥ 0.6) and clear FAIL (< 0.4) are not re-scored
- **Round 3**: Only re-score child nodes of borderline ideas
- **Round 4**: Final selection from promoted ideas

**Estimated savings**: 4 rounds → ~2.5 rounds equivalent (40% reduction in MCTS cost)

### Early Exit Conditions

| Phase | If condition met | Action |
|-------|-----------------|--------|
| Phase 2 | 6-axis pre-screen: all ideas BLOCKED | Return immediately, no MCTS |
| Phase 3 | — | Adversarial falsification is MANDATORY — never skipped |
| Phase 10 | All claims reach symbolic fidelity | Skip Phase 14 (auto-review-loop) — no improvement needed |
| Phase 12 | No figures needed | Skip Phase 11 (unified-plotting)

### Context Economy & Boundary (single-agent) — v2.3

The single-agent full-pipeline configuration must obey the cross-cutting discipline in:
**[`shared-references/methodology-and-context-contract.md`](../../shared-references/methodology-and-context-contract.md)** — pointer-load, do NOT inline.

Non-negotiable for OSS runs (esp. multi-round / context-constrained):

1. **Bundle-out**: any ≥ 10-line prompt/instruction a phase produces is written to a bundle file (`refine-logs/<phase>.bundle.md`); the next phase is handed the **path**, not the blurb.
2. **Compact-forward**: before Phase 8 (logic) and Phase 12 (paper-writing), write a 20-40 line compact summary of the prior phase's decisive artifacts; base the downstream phase on that summary.
3. **Sufficiency stopping**: analysis sub-loops stop only when (mandatory fields assigned) ∧ (verdict stable 2 rounds) ∧ (marginal return ≤ 0). Persist `stopping_rule.satisfied` in every analysis output. Boundary: never "keep digging" as a habit; name the specific open question + the evidence that resolves it.
4. **Evidence-forcing**: every finding ships with `raw_stat`+`confidence`+`method`; data-features ≠ errors (never clean a real feature to prettify); analysis layer reports, never judges.
5. **Deterministic-first**: file-existence/field/threshold/SHA-256 checks run before any LLM judgment; frozen artifacts get a hash lock.
6. **Reviewer-only-raw-artifacts** (single-agent adaptation): pass paths+raw artifacts, not the executor's interpretation/leading conclusions.
7. **Boundary**: anything out of single-agent scope is written as `deferred` + one-line reason, and the closest valid artifact is emitted — never silently skipped. Human supplies the Q-id; OSS runs exactly one Q-id per invocation.

This section replaces ad-hoc instructions duplicated across skills; the contract file is the single source of truth.

## Mode A vs Mode B: Guarantee Matrix (v1.7.3)

Both modes execute the same 26-node DAG; the enforcement strength differs. In Mode B
the runtime kernel checks every gate inside `Kernel.commit_boundary()`
([`pipeline.py`](../../../kernel/sciforge/pipeline.py)) and refuses the state
transition on failure. Mode A is this skill executed by a host agent: a gate runs
only when the agent invokes it, and gates whose input is produced only by the kernel
cannot run at all. [`AGENT_GUIDE.md`](../../../AGENT_GUIDE.md) carries the same matrix
for humans.

Legend: **Enforced** = failure blocks the transition; **Advisory** = the script
exists and this contract requires it, but skipping it does not mechanically stop the
run; **Not in force** = the input artifact is kernel-produced, so the check SKIPs or
has nothing to inspect.

| Gate / mechanism (source) | Mode B — kernel | Mode A — skills-only |
|---|---|---|
| Verdict schema validation ([`validate_verdicts.py`](../../../scripts/validate_verdicts.py)) | Enforced at every boundary; `--strict` from phase 5; `--strict --require-complete` at wrap-up | Advisory; `gate_all.py` runs it |
| REP plan + off-plan loopback detection ([`rep.py`](../../../kernel/sciforge/rep.py)) | Enforced: compiled at phase 1, `check_plan` on every boundary from phase 2. A fired loopback's `fallback_consumed` result is recorded in the event log — an off-plan loopback is recorded, not blocked | Not in force: nothing compiles `REP.json`; `gate_all.py` reports `rep_plan_present` as UNPROTECTED |
| Node registry + claim anchors ([`nodes.py`](../../../kernel/sciforge/nodes.py), [`claim_anchor_gate.py`](../../../scripts/claim_anchor_gate.py)) | Enforced: nodes auto-registered after 6b/6c/10, claims anchored after 10, gate run at wrap-up (16) | Not in force: `NODES.json` is never written, so the gate SKIPs; `gate_all.py` reports UNPROTECTED whenever claims or experiment evidence exist |
| Node fork / resume from a node (`sciforge fork`) | Available (`nodes.fork`) | Not available |
| Method registry hash lock (`REGISTRY_HASH.txt`) | Enforced at 5 by the `hash` gate (missing/BLOCKED/malformed refuses the boundary) | Advisory: the method-registry skill writes it; `gate_all.py` validates the file in either canonical location |
| INV-G1 problem anchor (`PROBLEM_HASH.txt`) | Enforced at 9 by `hash_match` against the `problem_hash` frozen in RUNSTATE | Partly protected: the invariant-check skill writes the hash file, but RUNSTATE carries no frozen reference by default, so `gate_all.py` reports `inv_g1` as UNPROTECTED unless the workspace records one |
| Security scan of agent scripts ([`security_scan.py`](../../../scripts/security_scan.py)) | Enforced at 6b/6c over `src/**/*.py` + `experiments/**/*.py`; a BLOCKED-class finding refuses the boundary | Advisory; `gate_all.py` runs the same scan |
| Dependency allowlist ([`dep_gate.py`](../../../scripts/dep_gate.py)) | Enforced at 6b/6c over `src/` + `figures/`; a tool authored by the `dynamic-tooling` co-skill must land under `src/` (or `experiments/`) and be imported as a sibling module — `tools/` is outside the scan surface, so an import root there is silently exempt rather than refused | Advisory; `gate_all.py` |
| Pre-execution integrity monitor ([`monitor.py`](../../../kernel/sciforge/s2/monitor.py), [`s2_integrity_gate.py`](../../../scripts/s2_integrity_gate.py)) | Enforced at 6b/6c; the semantic D1 tier runs only when a provider gateway is configured | Advisory: the CLI runs the deterministic D2/D3 core; D1 needs `--strict-llm` and configured providers (`gate_all.py --integrity-llm`) |
| Smoke gate ([`smoke_gate.py`](../../../scripts/smoke_gate.py)) | Enforced at 6c | Advisory; `gate_all.py` |
| Subset→full ladder ([`s2_ladder_gate.py`](../../../scripts/s2_ladder_gate.py)) | Enforced at 6c | Advisory; `gate_all.py` |
| Ablation ledger ([`s2_ablation_gate.py`](../../../scripts/s2_ablation_gate.py)) | Enforced at 10 | Advisory; `gate_all.py` |
| Certified-interval claims ([`arb_verify.py`](../../../scripts/arb_verify.py)) | Enforced at 10 | Advisory; `gate_all.py` |
| TDAL score ([`tdal_compute.py`](../../../scripts/tdal_compute.py)) | Not a gate: the kernel never invokes it | Not a gate; `gate_all.py` reports it as INFO |
| Figure embedding + renderer audit ([`check_figure_embedding.py`](../../../scripts/check_figure_embedding.py)) | Enforced at 11 | Advisory; `gate_all.py` |
| Figure presentation ([`figure_style_gate.py`](../../../scripts/figure_style_gate.py)) | Enforced at 11 | Advisory; `gate_all.py` |
| Quality-gate marker (`QUALITY_GATE.json`) | Enforced at 12 (a missing marker FAILs the boundary) | Advisory: the agent must write the marker; `gate_all.py` checks presence |
| Fantasy-prevention ([`fantasy_gate.py`](../../../scripts/fantasy_gate.py)) | Enforced at 12 | Advisory; `gate_all.py` |
| Pipeline-leakage scrub ([`leakage_scan.py`](../../../scripts/leakage_scan.py)) | Enforced at 13 (classes A–L, writes `LEAKAGE_SCRUB.json`) | Advisory; `gate_all.py` |
| Compile audit (`PAPER_COMPILE.json` + `LEAKAGE_SCRUB.json`) | Enforced at 13; compile warnings are hard only under `discipline=strict`, disclosed under balanced/lean | Advisory: the agent must write the marker; `gate_all.py` re-checks the same conditions |
| Citation-audit marker (`CITATION_AUDIT.json`) | Enforced at 15 | Advisory; `gate_all.py` checks presence |
| Sentence-level citation support ([`citation_support.py`](../../../scripts/citation_support.py)) | Enforced at 15 | Advisory; `gate_all.py` |
| DOI resolution ([`doi_gate.py`](../../../scripts/doi_gate.py)) | Enforced at 15 (network resolution; unresolved entries are dropped) | Advisory; `gate_all.py` (`--offline` is structure-only and weaker) |
| Fairness ledger ([`fairness_gate.py`](../../../scripts/fairness_gate.py)) | Enforced at 15.5 (exit 3 = no ledger → SKIP). Cross-validation of split hashes / seed counts / budget against raw evidence is always in force, because RUNSTATE and the event log exist | Advisory; `gate_all.py`. With no co-located raw evidence (`scope=ledger_only`) the cross-validation layer cannot run, so `gate_all.py` reports UNPROTECTED instead of PASS |
| Submission readiness ([`submission_ready.py`](../../../scripts/submission_ready.py)) | Enforced at 15.5: READY/MINOR_REV pass (exit 0); MAJOR_REV (exit 1 → WARN) **and** NOT_READY (exit 2 → FAIL) both block the boundary, since WARN is not in the pass set {PASS, SKIP, NOT_APPLICABLE} | Same tiers; `gate_all.py` fails on both MAJOR_REV and NOT_READY so the two modes cannot disagree about submittability |
| Wrap-up completeness (`s2_audit`, `workspace_hygiene`, `completion_gate`, `claim_anchor`) | Enforced at 16 (`wrap_up_gates`) | Advisory; `gate_all.py` |
| Single-entry mechanical audit ([`sciforge_audit.py`](../../../scripts/sciforge_audit.py)) | Not part of `commit_boundary` — the wrap-up `pipeline_audit` entry is deferred to the host; runnable via `sciforge gate wrapup` | Advisory; `gate_all.py` |
| Hard-constraint re-injection at every boundary ([`bundle.py`](../../../kernel/sciforge/bundle.py)) | Enforced: every phase bundle ends with a verbatim recitation computed from live state | Not present: constraints live in this SKILL.md and the shared references |
| Human checkpoints (idea pick, method approval, KILL) | Code: `Approvals`, `APPROVAL_LOG.txt`, RUNSTATE `paused_checkpoint` | Prose: the agent writes the same records and honors `human_skip` / `test_mode` |
| 3-round fallback cap | Code: counted from the event log (`Kernel._round_count`) | Prose: the agent counts |
| Run budget ledger (`RUN_BUDGET.json`) | Code: `init_budget` / `accrue` / `breach` at boundaries | Prose: the agent writes and checks the ledger |
| Event-sourced resume | Code: `events.ndjson` replay (`state.recover`) | Prose: `RUNSTATE.json` is the only cursor |

### Running the gates in Mode A

1. Run `python3 scripts/gate_all.py {problem_id}` at every phase boundary. It runs
   every gate that applies, preserves each gate's own SKIP / NOT_APPLICABLE
   semantics (theory-only routes are not failed by experiment gates), and exits
   non-zero on any FAIL / BLOCKED / ERROR.
2. Read the `UNPROTECTED` block: those rows are guarantees that are NOT in force
   for this run (claim anchors, REP plan compliance). Treat the run as
   correspondingly weaker, or move to Mode B.
3. Use `--json` when a downstream step consumes the report, `--only` / `--skip`
   for targeted re-checks, `--offline` to skip DOI network resolution.
4. Before declaring completion, run the battery with the workspace cursor at
   phase 16; the wrap-up rows (`completion_gate`, `workspace_hygiene`, `s2_audit`,
   `claim_anchor`) are the ones the kernel would enforce at that boundary.

`gate_all.py` is a `scripts/` tool, not part of the skill library: the Markdown
skills remain executable without a Python environment, at the lower assurance
level this matrix documents. The tool reports; it cannot prevent an agent from
advancing — only Mode B's `commit_boundary()` does that.

```
Phase  0: load problem (freeze Q-id — INV-G1 anchor)
Phase  1: problem understanding + decomposition (compiles REP.json)
Phase 1a: /domain-signature (OPTIONAL fast-path hint)
Phase 1b: /domain-learner (MUST, sole writer of domain-signature.json)
Phase 4broad: /universal-retrieval — broad literature wave + GAP_REPORT.md (MUST)
Phase  2: /idea-discovery [DAG branch] — 4 perspectives + MCTS iteration
Phase 2.5: /adversarial-falsification — assumptions/counterexample/literature/analogy/sandbox
Phase 2.5b: engineering-grounding (EG) — 8-dimension AI feasibility report
Phase  3: /novelty-check [DAG gate] — 4-axis + frontier advancement + collision matrix
     └ Forced human checkpoint: pick the final idea
Phase 4targeted: /universal-retrieval — targeted waves per survivor (TARGETED_WAVE_LOG.md)
Phase  5: /method-registry — method binding + hash lock + forced human approval
Phase  6: /verification-routing — experiment-first (default) / theory-only / hybrid
Phase 6a: /theory-derivation [ROUTED] — SymPy derivation + step-by-step verification
     └ Co-skill: /dynamic-sandbox
Phase 6b: /experiment-execution --stage=toy [ROUTED] — idea life-or-death gate
     └ Co-skills: /dynamic-sandbox, /dynamic-tooling
Phase 6c: /experiment-execution --stage=full --background [ROUTED] — full matrix
     └ Co-skills: /dynamic-sandbox, /dynamic-tooling
Phase  7: /leakage-audit — Type I logic gap + Type IV empirical escape
Phase  8: /logic-verification — 6-dimension / 20-category audit
Phase  9: /invariant-check — INV-G1 problem-anchor freeze
Phase 10: /result-to-claim — 3-fidelity claim gate + TDAL + ablation ledger
Phase 11: /unified-plotting — publication figures (MUST)
Phase 12: /paper-writing — elsarticle template + pipeline-leakage scrub
Phase 13: /paper-compile — zero-warning zero-error compile (MUST)
Phase 14: /auto-review-loop — cross-model review + kill-argument (MUST)
Phase 15: /citation-audit — multi-layer citation + DOI audit (arXiv + CrossRef mandatory; Semantic Scholar Layer 3 when reachable, degraded mode disclosed)
Phase 15.5: /publishability-score — 6-dimension publishability gate
Phase 16: final assembly + artifact archival + RUN_PREPRINT
```

**Run Preprint Archive (v1.4.0 — cross-run cumulative memory, adapted from the AgentRxiv mechanism)**: at Phase 16 the orchestrator MUST write `output/RUN_PREPRINT.md` — a structured one-page digest of the finished run: problem + anchored gap-ids, selected idea, fired kill arguments, verdict trail summary (from PIPELINE_VERDICT_SUMMARY), discovered-but-unexplored gaps, budget consumption (from RUN_BUDGET), and explicit failure notes. Purpose: later runs' ideation phase queries the surrounding run-archive directory (siblings of this workspace) alongside the literature, so new ideas anchor on the system's OWN prior partial results and failures, not only external gaps — turning independent runs into a compounding research program. The preprint is a deliverable-adjacent archive document: human-readable Markdown, no machine schema, never gates the pipeline (missing = WARN `run_preprint_missing`, never BLOCKED).

**Experience replay ("gets smarter with use", v1.4.0)**: at Phase 16 the orchestrator ALSO writes `LESSONS.json` (failed_experiments / idea_rollbacks / code_errors / what_worked, each with evidence + lesson) per [`experience-replay-contract.md`](../../shared-references/experience-replay-contract.md), mirrored to `output/LESSONS.json`. Phase 2 (`/idea-discovery`) reads sibling `LESSONS.json` as a prior (down-weight killed patterns, seed from what_worked) and Phase 6b (`/experiment-execution`) treats `avoid` fields as hard exclusions. Serial, inside the existing DAG — never a parallel system. This is the structural counter to CRUX (arXiv:2607.27191) "engineering-perfect, science-zero": failures become reusable judgment, never contributions and never silent.

**Fallback contract**: each phase failure falls back to the nearest prior phase (max 3 rounds). 3 failed rounds escalate to BLOCKED + `reason_code` (reuses the main repo's `paper-compile` E16 anti-deadloop ladder). **Never silently retry into round 4** — the 3-round cap is a hard constraint.

## Graceful Degradation Protocol

Not all phases apply to all problems. Each phase has a **mode** that determines behavior on failure:

| Mode | Meaning | On Failure |
|------|---------|------------|
| `[MUST]` | Required for all problems | 3-round fallback → BLOCKED |
| `[OPTIONAL]` | Skipped if not applicable | Log WARN, continue pipeline |
| `[CONDITIONAL]` | Depends on problem type | Check condition first; skip gracefully if not met |

### Phase Mode Table

| Phase | Mode | Condition |
|-------|------|-----------|
| 0: load problem | MUST | — |
| 1: problem understanding + REP compile | MUST | — |
| 1a: domain-signature | OPTIONAL | Fast-path hint only; writes domain-signature-hint.json |
| 1b: domain-learner | MUST | Sole writer of domain-signature.json; confidence threshold 0.7 |
| 4broad: retrieval-broad-wave | MUST | Literature-first: references.bib + GAP_REPORT.md before idea scoring; gate `gap_gate` |
| 2: idea-discovery | MUST | 4-perspective ideas + MCTS; promoted ideas must anchor to a gap-id |
| 2.5: adversarial-falsification | MUST | Assumption/counterexample/literature/analogy/sandbox attacks |
| 2.5b: engineering-grounding | MUST | 8-dim EG report; HEAVY/CONSTRAINED full output, READY simplified |
| 3: novelty-check | MUST | 4-axis composite + frontier advancement + collision matrix |
| 4targeted: retrieval-targeted-waves | MUST | Per-survivor targeted retrieval; TARGETED_WAVE_LOG.md |
| 5: method-registry | MUST | 8-section registry + Section 3 hash lock + experiment matrix + human approval |
| 6: verification-routing | MUST | experiment-first (default) / theory-only / hybrid; writes VERIFICATION_ROUTING.json |
| 6a: theory-derivation | ROUTED | theory-only/hybrid MUST; experiment-first optional auxiliary; co-skill: dynamic-sandbox |
| 6b: experiment-execution (toy) | ROUTED | theory-only SKIP; experiment-first/hybrid MUST; FAIL → KILL-or-PIVOT; co-skills: dynamic-sandbox, dynamic-tooling |
| 6c: experiment-execution (full+bg) | ROUTED | theory-only SKIP; experiment-first/hybrid MUST; background dispatch + budget floor + s2 ladder; co-skills: dynamic-sandbox, dynamic-tooling |
| 7: leakage-audit | MUST | Type I / Type IV; CRITICAL → Phase 5 callback |
| 8: logic-verification | MUST | 20-category audit; zero FATAL/CRITICAL |
| 9: invariant-check | MUST | Kernel-native INV-G1 content-hash check |
| 10: result-to-claim | MUST | 3-fidelity gate + evidence sufficiency + TDAL + ablation ledger |
| 11: unified-plotting | MUST | Renderer-only figures; embedding + style gates |
| 12: paper-writing | MUST | elsarticle template + pipeline-leakage scrub |
| 13: paper-compile | MUST | Zero-error / strict zero-warning; page cap; figure embedding |
| 14: auto-review-loop | MUST | Multi-panel review + calibration + kill-argument + rebuttal loop |
| 15: citation-audit | MUST | Existence / metadata / context + DOI + sentence-level support |
| 15.5: publishability-score | MUST | Main-experiment-logic primary axis; submission tier |
| 16: final assembly + cleanliness audit | MUST | Verdict completeness + completion truth + claim anchors + hygiene |

**Co-skills and the two phasegraph keys that declare them (v1.8.1).** A phase node's `skill` may instead be a `skills` list: `skills[0]` is the primary skill and the remaining entries are co-skills, loaded with the same phase bundle (pointer-load). The single-string form stays legal, and a test pins `skills[0]` as the primary. Declared today: **6a → [theory-derivation, dynamic-sandbox]**; **6b / 6c → [experiment-execution, dynamic-sandbox, dynamic-tooling]** — matching the real consumers (`theory-derivation` Step 10, `experiment-execution`'s sandbox/tool steps). A co-skill adds **no DAG node**: the node count stays 26, and `ci_check`'s node-count check compares prose claims against the executable topology.

`skill_scopes` declares a per-co-skill scope ruling keyed by skill path; `bundle.co_skill_block()` recites any matching ruling verbatim into every phase bundle that names that co-skill, so the boundary travels with the prompt instead of living only in prose. It carries one ruling today — the `dynamic-tooling` / `dep_gate` conflict, resolved by **scoping the skill, not loosening the gate**: a tool it authors is WORKSPACE SOURCE, not a new import root, so it is written under `src/` (or `experiments/`) and imported as a sibling module. See [`../../meta-skills/dynamic-tooling/SKILL.md`](../../meta-skills/dynamic-tooling/SKILL.md).

### Degradation Rules

1. **OPTIONAL phase fails** → Log WARN with reason, skip to next phase, continue pipeline
2. **MUST phase fails after 3 rounds** → BLOCKED, surface to human with complete failure trace
3. **CONDITIONAL phase** → Check condition before running. If condition not met, skip with WARN
4. **paper-compile** (v2.2: now MUST, zero-warnings non-negotiable) → zero-warning zero-error mandatory; real compile to PDF once texlive is installed; warnings non-waivable (the old degradable rule is abolished); still FAIL after the 3-attempt-per-warning anti-deadloop ladder → BLOCKED + human
5. **auto-review-loop** (v2.2: now MUST) → self-review mandatory, 3-round role rotation (researcher→reviewer→adjudicator); can no longer be replaced by grounding-check; score < 6 falls back to Phase 6/12 (max 4 rounds)
6. **unified-plotting** (v2.2: now MUST) → every paper has at least 1 figure (architecture/result/concept); when no data figures exist, draw 1 pipeline/concept figure (d2 or tikz)

## Quality Gates (Explicit Per-Phase)

| Phase | Gate condition | On failure |
|------|---------|---------|
| 0 | Q-id is clear, well-posed, and comes from the human prompt | Ask the user to clarify the Q-id; do **not** auto-search the problem index |
| 1 | Problem decomposes into formal statements + **v1.7.2 kernel compiles REP.json** (staged objectives + per-phase fallback conditions; `kernel/sciforge/rep.py` — SCION REP adapted). This is a Mode B guarantee: Mode A has no REP compiler, and `gate_all.py` reports `rep_plan_present` as UNPROTECTED | Ask the user to clarify the problem boundary; in Mode B a phase-2+ boundary without REP.json fails `rep_plan_present` |
| 2 | At least 1 idea generated (MCTS converges) | Relax perspectives and re-evaluate; further failure escalates to BLOCKED |
| 2.5 | Falsification attack: assumption health ≥ 6 OR no counterexample | WEAKENED → fall back to Phase 2 and regenerate; FALSIFIED → eliminated (record reason) |
| 2.5b | Engineering Grounding report output (pipeline Phase 2.5b): ENGINEERING_GROUNDING.md generated | Required output only for HEAVY/CONSTRAINED; BLOCKED eliminates (sub-dimension = 0)
| 3 | DAG converges to 1 survivor (≥ 0.6 idea-fit) | Relax strictness and re-evaluate; further failure escalates to BLOCKED |
| — | **Forced human approval**: pick the final idea from the survivors | Wait for human confirmation; the agent cannot self-select |
| 4 | Literature search complete + multi-layer citation verification passed (arXiv existence + CrossRef DOI/metadata mandatory; Semantic Scholar Layer 3 completed or its absence disclosed in `CITATION_AUDIT.json`) + screening-chain (truth+completeness) integrity check PASS | v2.2: **non-skippable** — must run even for theory-only (theory problems need a duplication check to avoid re-proving known results); if empty WARN but continue (literature requires manual remediation); screening-chain check: every reference has the mandatory arXiv + CrossRef layers recorded (or a disclosed Layer 3 degradation) + no orphan references + references cover the core claims |
| 5 | Method registry built + hash lock + **forced human approval** | Ask the user to approve Section 3; the agent cannot self-approve |
| 6 | SymPy derivation succeeds + step-by-step machine verification PASS | Fall back to Phase 1 (max 3 rounds) |
| 6b | Toy experiment RESULT.json status=PASS + core_claim_validated=true | **v5.1**: FAIL → KILL-or-PIVOT decision (triggered only when significantly negative and reproducible on ≥2 seeds: PIVOT back to Phase 5 to re-register the method (budget ≤2) / KILL → kill argument → back to Phase 2 for a new idea); TIMEOUT/ERROR → 1 retry; INCONCLUSIVE → 1 redesign retry |
| 6c | Full experiment DISPATCH.json generated + background process launch confirmed + **v5.1 budget_floor.satisfied** (route exploration ≥2 or veto evidence + 100% matrix + full seed quota + failure traces + completion_justification) + **v1.7 s2_ladder PASS** (`S2_LADDER.json`: subset→full ladder, Critic state GOOD, engineer rounds ≤2, strict full-set improvement — [s2-protocol.md §2](../../shared-references/s2-protocol.md)) | No background method available → BLOCKED; launch failure → 1 retry; theory-only → SKIP; budget_floor not satisfied → IN_PROGRESS (keep exploring; must not enter Phase 10); ladder missing/BAD/ENGINEER → write the ladder via [/experiment-ladder](../../support/experiment-ladder/SKILL.md) (gate rejects the boundary) |
| 6c-BA | Full experiment complete and STATUS.json verdict=FAIL (toy previously PASSed) | **v2.2.1 BA**: fall back to Phase 2 to regenerate ideas (bounded 2 rounds) — see [idea-discovery BA mechanism](../../meta-skills/idea-discovery/SKILL.md) |
| 7 | Type I has no CRITICAL + Type IV has no ESCAPE | CRITICAL → callback to Phase 5 (3-round cap); further failure escalates to BLOCKED + LOGIC_GAP_FUNDAMENTAL_ISSUE |
| 8 | 6-dimension logic audit PASS (zero FATAL/CRITICAL) | FATAL/CRITICAL fall back to Phase 6 (max 3 rounds); **FATAL = experimental data contradicts derivation conclusions → v2.2.1 BA back to Phase 2** (bounded 2 rounds) |
| 9 | INV-G1 Q-id frozen + referenced in the current artifacts | FAIL → re-anchor the Q-id (Phase 0) |
| 10 | At least 1 primary result reaches ≥ numerical fidelity + **v1.7 s2_ablation PASS** (`ABLATION_LEDGER.json`: 5–6 plans, AblCritic strict rule, monotone current_best — [s2-protocol.md §3](../../shared-references/s2-protocol.md)) | qualitative-only → reframe as conjecture; numerical missing → fall back to Phase 6; ledger missing/invalid → run [/ablation-planner](../../support/ablation-planner/SKILL.md) before any claim (gate rejects the boundary) |
| 11 | (optional) figures follow the dopamine palette + Layer 2 data heatmaps | Palette violation → regenerate; non-data figures not enforced |
| 12 | Paper non-empty + unified elsarticle template + all citations come from the verified list | If empty fall back to Phase 1; template violation falls back to Phase 12 |
| 13 | LaTeX compiles zero-warning zero-error (submission grade) | Anti-deadloop ladder: 3 attempts per-warning → BLOCKED + reason_code |
| 14 | Cross-model review score ≥ 6/10 (boundary floor) + **v1.7 calibrated score ≥ 8 drives the ScientistTwo rebuttal loop** (score < 8 ⇒ `REBUTTAL_PLAN.json`, real supplementary experiments, ≤2 rounds, then Meta-Review {ACCEPT\|REFINE} — [s2-protocol.md §4](../../shared-references/s2-protocol.md)) + kill-argument anti-self-deception PASS | Score < 6 falls back to Phase 6 (max 4 rounds); score ∈ [6,8) ⇒ execute the rebuttal plan and re-review (wording-only = round_invalid); anti-self-deception FAIL falls back to Phase 10; **kill-argument holds (claim refuted by its own experiments) → v2.2.1 BA back to Phase 2** (bounded 2 rounds) |
| 15 | All references pass multi-layer anti-hallucination verification across the three audit axes (EXISTENCE / METADATA / CONTEXT); arXiv + CrossRef mandatory, Semantic Scholar Layer 3 completed or its absence disclosed in `CITATION_AUDIT.json` | Fail → delete fabricated references + fall back to Phase 4 and re-search |
| 16 | Artifact archive complete + **v1.7 s2_completeness_audit PASS** (`AUDIT_TRAIL.json`: gain arithmetic + split discipline + method↔code parity ≥80% — [s2-protocol.md §6](../../shared-references/s2-protocol.md)); claim anchors are checked here in Mode B (Mode A: `gate_all.py` reports UNPROTECTED because `NODES.json` is kernel-produced) | Missing artifact → fall back to the relevant phase; audit FAIL → fix the arithmetic/split/parity defect (`scripts/s2_audit.py <ws>` names it) |

## Fallback Contract (Bounded 3 Rounds, Universal)

For every phase with a fallback arrow (↻):

```
Round 1: apply the standard fix for the failure type
Round 2: if the same failure persists, escalate the fix approach
Round 3: if the same failure STILL persists, emit BLOCKED + reason_code
         ─ surface to the human user with the exact failure + attempted fixes
         ─ do NOT silently retry past round 3
```

**The 3-round cap applies per-failure-type, not per-phase.** A phase with 3 distinct failure types gets up to 9 fix attempts total before BLOCKED, not 3.

Only the human user can waive a failure past round 3; the orchestrator never self-waives.

## Required Workspace

On successful completion, the orchestrator produces the following structure under `{problem_id}/` (26-node trail). **v2.2**: the full GitHub-style layout, README.md/.sciforge/MANIFEST.md contracts, workspace-hygiene rules, and the Phase 16 cleanliness audit are defined in [`project-architecture-contract.md`](../../shared-references/project-architecture-contract.md) — that contract applies to every run (auto-pipeline OR partial skill invocation). Summary tree (v6.0 two-tier split — full authority: [`output-protocol.md`](../../shared-references/output-protocol.md) §Artifact Directory Tree):

```
{problem_id}/
├── README.md / PROBLEM.md / AGENT_DOC.md      ← entry files (GitHub-style, INV-G1 anchor)
├── .sciforge/                    ← [hidden state layer] pipeline guts, durable + resumable
│   ├── RUNSTATE.json             ← long-horizon checkpoint (rewritten every boundary, v6.0)
│   ├── MANIFEST.md / APPROVAL_LOG.txt / PIPELINE_STATUS.md
│   ├── verdicts/                 ← 22 registered verdicts (flat, fixed names)
│   │   └── PIPELINE_VERDICT_SUMMARY.md  ← rewritten at every boundary
│   ├── logs/                     ← pipeline.log + phase_<n>.log
│   ├── refine-logs/              ← IDEA_* / MCTS_LOG / GAP_ANCHOR_LOG / FRONTIER_MAP /
│   │                                domain-signature.json / FINAL_PROPOSAL / abandoned/
│   ├── audits/                   ← LOGIC_VERIFICATION.md / LEAKAGE_AUDIT.md / AUTO_REVIEW.md /
│   │                                CITATION_AUDIT.md / CLAIMS_FROM_RESULTS.md narratives
│   └── tmp/                      ← scratch, deleted at wrap-up
├── literature/                   ← references.bib + landscape_report.md + GAP_REPORT.md (v6.0)
│                                    + TARGETED_WAVE_LOG.md (v6.0) + VERIFICATION_LOG.md
├── methods/                      ← METHOD_REGISTRY.md / METHOD_BINDING.md /
│                                    OUTCOME_CLASSIFICATION.md / EVALUATION_PROTOCOL.md
├── derivations/                  ← derivation documents (.md only; scripts in src/)
├── src/                         ← single home for scripts (derivations/experiments/figures/utils)
├── experiments/                  ← RESULT.json + data (toy sessions / full group_<name>/)
├── logs/                         ← experiment & training logs ONLY ({experiment_id}.log,
│                                    STATUS.json mirror, checkpoints/)
├── figures/                      ← PDF+SVG deliverables + per-figure audit detail
├── paper/                        ← main.tex / sections/ / main.pdf / compile.log
└── output/                       ← submission bundle (final archive) + RUN_PREPRINT.md (v1.4.0 cross-run digest)
```

Directories materialize lazily on first canonical write (no pre-created skeletons); which
verdicts a run legitimately never produces is declared in
`.sciforge/verdicts/VERIFICATION_ROUTING.json` `na_verdicts` (verification-routing.md §5) —
a theory-only/humanities run ends with N/A verdicts and no empty experiment/figure dirs.

## Phase Boundaries

**The orchestrator is structural, not substantive.** It does NOT:
- Assess methodology quality (that's `/leakage-audit`'s job)
- Assess whether claims are supported (that's `/result-to-claim`'s job)
- Assess whether the paper is well-written (that's `/auto-review-loop`'s job)
- Make subjective judgments about "interestingness" or "impact"

The orchestrator DOES:
- Route each phase to the correct skill
- Read each skill's output verdict
- Apply the explicit quality gate for the phase boundary
- Trigger fallback when a phase FAILs or WARNs
- Surface BLOCKED to the human user (never silently retry past round 3)
- Rewrite `.sciforge/verdicts/PIPELINE_VERDICT_SUMMARY.md` at EVERY phase boundary — the aggregated overview of all verdicts currently in `.sciforge/verdicts/` (per output-protocol Unified Verdict Principles #3); the human and downstream skills read pipeline verdict state from this one file
- Rewrite `.sciforge/RUNSTATE.json` at EVERY phase boundary and at every forced human checkpoint (v6.0 long-horizon resume contract, output-protocol.md §Long-Horizon Resume Contract): current phase / last completed boundary / next action / status / pending approvals / budget snapshot. On startup, run the resume protocol FIRST: if a non-completed RUNSTATE exists, verify the verdict trail (`validate_verdicts.py`), migrate any legacy-path artifacts, and resume from `next_action` — days-long runs survive session death this way
- Apply the **budget-underuse guard** at wrap-up and at every completion declaration (the symmetric half of CRUX failure mode #4 — see Global Run Budget Ledger below)
- Run the **registered-verdict completeness gate** at wrap-up and at every completion declaration (v1.4.0): `python3 scripts/validate_verdicts.py {problem_id}/.sciforge/verdicts/ --strict --require-complete`. Any registered verdict still PENDING (missing and not declared N/A in `VERIFICATION_ROUTING.json`) → the run's audit machinery was skipped → do NOT declare completion; emit `BLOCKED, reason_code: verdicts_incomplete` and route back to the missing support skills. This is the hard wall against "the paper was written but leakage/logic/citation/claim audits never ran" (observed in a real low-capability run).
- Extend `.sciforge/verdicts/VERIFICATION_ROUTING.json` `na_verdicts` when a declared skip happens (e.g., Phase 11 figure-skip appends `FIGURE_AUDITS.json`) and rerun the wrap-up cleanliness check so absent directories stay N/A, never re-created empty

## 6-State Verdict Schema

**Constraint Re-injection (v5.1 — from CRUX shadow-evaluation failure mode #5)**:

**Background** (arXiv:2607.27191): for hard rules such as minimum exploration time, review cadence, and page limits, agents recite them verbatim early on but **gradually forget** them over six-day long-horizon runs — "long-term goal management remains the Achilles' heel of large models". Context compression and long-horizon runs naturally erode constraint memory; constraints must be re-injected structurally, not left to the agent remembering on its own.

**Mandatory mechanism** (the orchestrator executes it at every phase boundary, writing to `.sciforge/logs/pipeline.log`):
1. **Hard-constraint list re-read**: at every phase boundary, the orchestrator re-reads and explicitly recites the following hard-constraint list into the current context (not a summary — a verbatim recitation): verification routing (the route from VERIFICATION_ROUTING.json), exploration budget floor (the five budget_floor checks), page-tier cap (length tier), mandatory experiment matrix (the group list from EXPERIMENT_MATRIX.json), remaining PIVOT budget (current remainder of ≤2), negative-result discipline (polarity rules), **global run budget (RUN_BUDGET.json current usage vs limits, v5.3)**
1b. **Verdict schema validation (v5.3)**: at every phase boundary and at wrap-up, run `python3 scripts/validate_verdicts.py {problem_id}/.sciforge/verdicts/` (contract: [output-protocol.md](../../shared-references/output-protocol.md) §Verdict Schema Enforcement) — misspelled or missing-field registered verdicts are caught here; under `--strict`, violations are treated as BLOCKED
2. **Drift detection**: every phase's output artifacts must carry the hard-constraint fields they consume/produce (e.g., CLAIMS_FROM_RESULTS.md carries evidence_sufficiency, REVIEW_STATE.json carries response_class, compile artifacts carry the page-count verdict) — a missing field downgrades that phase's verdict to WARN (`constraint_field_missing`); the same field class missing in 2 consecutive phases → BLOCKED, surfaced to the human (this is a structural signal of instruction drift)
3. **Completion-declaration interception**: whenever any phase declares completion (PASS), the orchestrator checks that the phase's hard-constraint fields are complete and met — incomplete → the PASS is not accepted; downgrade to IN_PROGRESS and require completion. This is the structural interceptor for "I'm done" declarations

The orchestrator uses the 6-state machine defined in [`assurance-contract.md`](../../shared-references/assurance-contract.md) for each phase boundary:

| State | Meaning | Orchestrator action |
|-------|---------|---------------------|
| `PASS` | Phase complete, proceed | Advance to next phase |
| `WARN` | Phase complete with caveat | Proceed, but log the caveat + ensure downstream addresses it |
| `FAIL` | Phase failed | Trigger fallback (bounded 3 rounds) |
| `NOT_APPLICABLE` | Phase doesn't apply (e.g., Phase 11 if no figures needed) | Skip (treat as PASS) |
| `BLOCKED` | Prerequisite missing OR fallback exhausted | Halt + surface to human |
| `ERROR` | Skill itself failed | Halt + surface to human |

The overall pipeline verdict = the **worst** verdict across all 26 nodes: `ERROR > BLOCKED > FAIL > WARN > NOT_APPLICABLE > PASS`.

## Loop-Back Integrity Registry (v5.2 — Loop-Back Registry, guards against "broken chains")

**Field feedback**: whether a chain is broken must not rely on memory — it must rely on structure. This table is the **single authoritative list of all loop-backs** — every phase's FAIL/WARN exit, loop-back target, budget, and exhaustion exit must be registered here, and any new phase or loop-back must update this table in sync. The table is the **contract definition**, not a statement of mechanical enforcement: the definition below is deliberately wider than what the kernel currently enforces.

**Enforcement status — what the kernel actually enforces (Mode B)**:
- **13 loop-backs are defined by this contract** — L1–L13, the full table below, one row per loop-back with its trigger, target, budget, and exhaustion exit. The definition is the spec; the kernel is built to it, not the reverse.
- **13 are mechanically enforced by the kernel (Mode B)** — **L1, L2, L3, L4, L5, L6, L7, L8, L9, L10, L11, L12, L13**, each declared as a top-level `loopback` or `loopback_alt` block on its phase node in `kernel/config/phasegraph.json`. For these the kernel evaluates a mechanical trigger, re-enters the declared target, counts rounds from the event log against the declared budget, and BLOCKS the boundary once the budget is exhausted (`loopback_exhausted`); it also records the decision in `results/KILL_DECISIONS.jsonl` and checks the REP-declared fallback. Blocks that declare a `condition` are gated on a mechanical predicate over workspace artifacts and the event log — L2 (FALSIFIED record), L4 (hash-lock mismatch), L6 (TIMEOUT/ERROR), L11 (kill-argument holds), L13 (three non-substantive review rounds) — which is what distinguishes them from the loop-backs that share their phase; blocks without one fire on the phase's FAIL/WARN verdict.
- **Mode A enforces none of them mechanically.** A skills-only run has no kernel at all: all 13 hold by agent discipline, i.e. the agent reading this table — including L2/L4/L6/L11/L13, whose mechanical implementation is kernel-only and new. Nothing in Mode A fires, caps, or blocks a loop-back.

**L11 is defined twice, and both definitions must stay.** The top-level `loopback_alt` block on phase 14 is the only one the engine fires (`_declared_loopbacks` reads `loopback_alt` blocks plus each phase's primary `loopback`). The **nested `ba` block inside L10 must also stay**: `rep.compile_rep` reads it to emit `REP.json`'s `fallbacks[14].ba`, and `rep.fallback_consumed` matches by phase, so a fired L11 finds its declared plan instead of being judged OFF-PLAN. Keeping only one of the two silently breaks either the REP declaration or the mechanical enforcement; a test pins the two blocks' `on`/`target`/`budget`/`shared` equal so they cannot drift.

**L11's mechanical criterion** — the kill-argument *holds* iff the registered `.sciforge/verdicts/KILL_ARGUMENT.json` verdict is FAIL or WARN **and** at least one unresolved point is evidenced (`details.counts.still_unresolved >= 1`, or any `details.decomposed_points[].verdict == "still_unresolved"`). The second clause is not redundant: a FAIL/WARN verdict with no unresolved point anywhere contradicts the verdict mapping that produced it, so the artifact is internally inconsistent and the criterion is **undecidable rather than satisfied** — an unprovable kill is not a kill. An absent or unreadable artifact is likewise undecidable: the kernel emits `l11_kill_argument_undecidable`, does not fire, and does not block (a missing artifact is not a spent BA round). Verdict PASS / NOT_APPLICABLE / BLOCKED / ERROR does not fire — BLOCKED means "the paper did not compile" and ERROR means "the reviewer call failed", neither of which is a finding against the idea.

**L11's exhaustion exit names the pool, not the trigger.** The reason code is `ba_exhausted`, not `l11_exhausted`, because the BA budget is one pool shared globally by L7, L9 and L11 — whichever trigger spends it, that is the code a reader sees. If `RUN_BUDGET.json` carries no readable `ba_rounds_used`/`ba_rounds_max`, the shared budget cannot be evaluated at all: the loop-back does not fire and the run is not blocked.

**Disclosed gaps in the Mode B enforcement** (recorded so the enforcement above is not read as more complete than it is):
- **L2's exhaustion needs a machine-readable candidate pool.** If neither `IDEA_DAG.json` nor `IDEA_CANDIDATES.md` exists, the kernel cannot count "all candidates eliminated": it records the elimination, reports `pool.readable: false`, and does **not** block. It will not fabricate an exhaustion it cannot prove.
- **L6's detection has a ceiling.** A host that reports a TIMEOUT as an ordinary FAIL, with no TIMEOUT/ERROR status word in `RESULT.json`, is not classified as L6 — it falls through to L5. The reliable signal is the host adapter's `host_timeout:<pid>` reason_code.
- **L4 compares but does not re-lock.** Rebuilding the method registry is the host's work; the kernel only loops back to Phase 5 and BLOCKs once the 3-round budget is spent.
- **L4's comparison is itself new.** The phase-5 `hash` gate and `gate_all.py`'s registry_hash gate check only that the lock file is 64-hex, so post-lock drift was structurally undetectable before this — which is why L4 only became enforceable now.

An **off-table loop-back is a contract violation in both modes**. The mechanical Mode B check is the REP fallback declared at phase 1 (`rep.py`): an off-plan loop-back is recorded as `rep_fallback: FAIL` in the event log rather than blocking the transition (see the guarantee matrix).

| # | Trigger point | Trigger condition | Loop-back target | Action | Budget | Exhaustion exit |
|---|--------|---------|---------|------|------|---------|
| L1 | Phase 2.5 | WEAKENED | Phase 2 | idea regeneration | 3 rounds | BLOCKED, surfaced to human |
| L2 | Phase 2.5 | FALSIFIED | — | record idea elimination in failed_ideas.json, continue evaluating the next candidate | 1 per idea | all candidates eliminated → BLOCKED |
| L3 | Phase 3 | no survivor | Phase 3 | relax strictness and re-evaluate | 1 round | BLOCKED |
| L4 | Phase 5 | hash lock mismatch | Phase 5 | rebuild registry | 3 rounds | BLOCKED |
| L5 | Phase 6b toy | FAIL (significantly negative and reproducible on ≥2 seeds) | **PIVOT → Phase 5** (re-register with a new method + re-lock the hash) or **KILL → Phase 2** (kill argument, then a new idea) | PIVOT: method redesign; KILL: idea rebirth | PIVOT ≤2 times; KILL goes through BA | PIVOT exhausted → forced KILL; BA exhausted → BLOCKED + BA_EXHAUSTED |
| L6 | Phase 6b toy | TIMEOUT/ERROR | Phase 6b | rescale/fix and re-run | 1 each | BLOCKED |
| L7 | Phase 6c-BA | full FAIL and toy previously PASSed | Phase 2 | idea regeneration | BA ≤2 rounds | BLOCKED + BA_EXHAUSTED |
| L8 | Phase 7 | CRITICAL | Phase 5 | method patch | 3 rounds | BLOCKED + LOGIC_GAP |
| L9 | Phase 8 | FATAL/CRITICAL | Phase 6 | derivation fix | 3 rounds | FATAL = data contradicts conclusions → BA back to Phase 2 (≤2 rounds) |
| L10 | Phase 14 | score <6 | Phase 6 | evidence reinforcement | 4 rounds | BLOCKED |
| L11 | Phase 14 | kill-argument holds | Phase 2 | BA idea rebirth | BA ≤2 rounds | BLOCKED + BA_EXHAUSTED |
| L12 | Phase 13 | page-overflow FAIL | Phase 12 | cut content and recompile | until the page limit is met | nothing left to cut → drop a length tier and re-layout |
| L13 | Anti-shrinkage | 3 consecutive rounds without substantive response | Phase 2 | forced KILL path | — | BLOCKED |

**Loop-back discipline (hard rules)**:
1. **Every loop-back must carry a budget**: a budgetless loop-back = a breeding ground for deadloops; budget exhaustion must have an **explicit non-loop-back exit** (BLOCKED surfaced to the human, or an elimination record) — verbal relaxations like "one more round" are forbidden
2. **Loop-backs must change state**: a phase re-entered via loop-back must consume the evidence of the previous failure (failed_ideas.json / KILL_ARGUMENT.json / the response_class from REVIEW_STATE.json) — re-running the same input unchanged is forbidden (anti-deadloop)
3. **KILL paths must go through kill-argument**: any "switch idea" decision must first produce KILL_ARGUMENT.json (.sciforge/verdicts/) — switching ideas without a kill argument is drift, not stop-loss (the INV-G1 content hash will intercept it)
4. **BA budget is globally shared**: the three BA trigger points L7/L9/L11 share a total budget of ≤2 rounds (from v5.3, accounted in `ba_rounds_used`/`ba_rounds_max` of `.sciforge/verdicts/RUN_BUDGET.json`; the old `.sciforge/verdicts/BA_BUDGET.json` is a read-only fallback) — not 2 rounds each — preventing three BAs from stacking into 6 idle rounds
5. **Off-plan loopbacks are contract violations (v1.7.2)**: phase 1 compiles `REP.json` declaring each phase's fallback condition; when a loopback fires, the kernel checks `rep.fallback_consumed` — a loopback not declared in the REP fallbacks is logged as `rep_fallback: FAIL` (an improvising recovery is the failure class the REP exists to kill; fix the plan or the code, never the log). This is a Mode B mechanism; Mode A has no compiled plan (see the guarantee matrix above).
6. **KILL requires a human checkpoint (v5.3, default ON)**: on any KILL path (L5/L7/L9/L11/L13), after the kill-argument produces `.sciforge/verdicts/KILL_ARGUMENT.json` and before returning to Phase 2 to regenerate ideas, the orchestrator must pause and present the kill-argument summary to the human, awaiting confirmation; fully automatic only when the invocation carries `kill_checkpoint=false` or `human_skip=true`. The checkpoint record is written to `.sciforge/APPROVAL_LOG.txt` (see the Boundaries section)

## Global Run Budget Ledger (v5.3 — RUN_BUDGET.json)

**Why**: loop-back budgets (PIVOT ≤2, BA ≤2) cap *rounds*, but nothing capped the two resources that actually kill long runs — wall-clock time and API cost. A run can sit under every round cap and still burn for a week (or, conversely, stall forever consuming nothing). The ledger gives every run an aggregate ceiling with a structural cut-off.

**Ledger**: `.sciforge/verdicts/RUN_BUDGET.json` (schema: [`schemas/RUN_BUDGET.schema.json`](../../shared-references/schemas/RUN_BUDGET.schema.json)). Initialized by the orchestrator at Phase 0, updated at EVERY phase boundary, absorbing the old `.sciforge/verdicts/BA_BUDGET.json` accounting (read the old file as fallback for pre-v5.3 workspaces, never write it):

```json
{
  "schema_version": "1.0", "run_id": "Q042", "started_at": "2026-08-09T01:00:00Z",
  "wall_clock_seconds": 0, "api_cost_usd": 0.0,
  "pivot_count": 0, "ba_rounds_used": 0, "ba_rounds_max": 2,
  "per_phase": {}, "limits": {"wall_clock_seconds_max": 172800, "api_cost_usd_max": 40.0, "pivot_count_max": 2}
}
```

**Default limits by effort level** (human may override in `AGENT_DOC.md` at Phase 0 — record the override in `.sciforge/logs/pipeline.log`):

| effort | wall_clock_seconds_max | api_cost_usd_max | pivot_count_max | ba_rounds_max |
|--------|------------------------|------------------|-----------------|---------------|
| lite   | 43 200 (12 h)          | 10.0             | 2               | 2             |
| balanced | 172 800 (48 h)       | 40.0             | 2               | 2             |
| max    | 345 600 (96 h)         | 120.0            | 2               | 2             |
| beast  | 864 000 (240 h)        | 400.0            | 2               | 2             |

**Boundary protocol** (orchestrator, every phase boundary, in order):
1. **Account**: `wall_clock_seconds` = now − `started_at`; `api_cost_usd` += phase estimate (when the runtime exposes token/cost accounting; otherwise keep last value and set `per_phase.<n>.cost_estimated: true`); increment `pivot_count`/`ba_rounds_used` when L5-PIVOT / BA loop-backs fire; append `per_phase.<n>` entry (duration, cost, verdict).
2. **Check**: any of `wall_clock_seconds ≥ wall_clock_seconds_max`, `api_cost_usd ≥ api_cost_usd_max`, `pivot_count > pivot_count_max`, `ba_rounds_used > ba_rounds_max` → **stop**: write the ledger, emit a `verdict: BLOCKED, reason_code: budget_exhausted_<resource>` event to `.sciforge/logs/pipeline.log` (mirrored into the `.sciforge/PIPELINE_STATUS.md` execution report), surface to the human with usage-vs-limit table and a recommendation (extend limit / archive partial results / abandon). Only the human can raise a limit — the orchestrator never self-extends.
3. **Log**: one ledger-update line to `.sciforge/logs/pipeline.log` (usage + remaining) — budget accounting is itself auditable.

**Anti-gaming**: an agent cannot hold a phase open to dodge wall-clock accounting (the ledger is written by the orchestrator at boundaries from the clock, not from the phase's self-report), and `api_cost_usd` may only increase — corrections are additive notes, never downward rewrites.

**Budget-underuse guard (v6.0 — the symmetric half of CRUX failure mode #4)**:

**Background** (arXiv:2607.27191): the same study that motivated the budget caps also showed the opposite failure — of a $3000 budget only ~40% was spent, exploration was compressed into a few hours, and the agent declared "I'm done writing" with 7 hours still on the clock. "More resources ≠ better research" cuts both ways: burning budget aimlessly is waste, but **leaving the exploration budget largely unspent while verdicts are still open is a judgment defect** (the run bought insight it never went looking for).

**Guard** (orchestrator, at wrap-up and at every completion/PASS declaration):
1. If `api_cost_usd < 0.5 × api_cost_usd_max` OR `wall_clock_seconds < 0.5 × wall_clock_seconds_max`, AND any registered verdict is still pending/IN_PROGRESS OR `BUDGET_FLOOR.json budget_floor.satisfied == false` → emit WARN `budget_underuse`: one line in `.sciforge/logs/pipeline.log` + an entry in `.sciforge/verdicts/PIPELINE_VERDICT_SUMMARY.md` (usage-vs-limit table + list of still-open verdicts).
2. The completion declaration is then intercepted by the Constraint Re-injection completion-declaration interceptor: `completion_justification` must explain every untried route before the PASS is accepted (experiment-execution Step 6 rules apply pipeline-wide).
3. A run may legitimately be cheap (a small problem solved quickly) — the justification records that; what is forbidden is silently under-exploring while declaring done.

## Anti-Deadloop Escalation (Universal, reused from paper-compile E16)

The bounded 3-round fallback is itself bounded by a hard escalation ladder. Do NOT loop on the same failure for more than 2 fix attempts:

1. **Attempt 1**: apply the standard fix for the failure type
2. **Attempt 2**: if the same failure persists, escalate the fix approach (different method, broader scope, alternative tool)
3. **Attempt 3 (BLOCKED)**: if the same failure STILL persists after a different fix attempt, emit a `verdict: BLOCKED, reason_code: unresolved_<phase>_<failure_type>, attempts: 3` event to `.sciforge/logs/pipeline.log` (mirrored into `.sciforge/PIPELINE_STATUS.md`) and surface to the human user with the exact failure, the attempted fixes, and a recommendation. **Do NOT silently retry past attempt 3.**

The 3-attempt cap applies per-failure-type, not per-phase. A phase with 5 distinct failure types gets up to 15 fix attempts total before BLOCKED, not 3.

Only the human user can waive a failure past attempt 3; the orchestrator never self-waives.

## Boundaries

- **Single-question execution only.** Each invocation processes exactly one Q-id supplied by the human user. Do NOT auto-iterate over all questions. Do NOT auto-search the problem index for "what to solve next" — the human decides.
- **No discipline branch.** OSS has one universal pipeline. Do not reintroduce economics / cs-ml / physics / general parallel pipelines or their frameworks (AIM / SOTA / PNV). The agent's runtime reasoning in `/theory-derivation` + `/dynamic-sandbox` handles domain-specific methodology.
- **Paradigm selection.** The agent selects the appropriate paradigm (formal/empirical/interpretive/design) in Phase 1 based on the problem's nature, not by domain label. See [`discipline-paradigm.md`](../../shared-references/discipline-paradigm.md).
- **INV-G1 is non-negotiable.** The Q-id is frozen at Phase 0 and must be referenced in every downstream phase. If any phase's output lacks the Q-id reference, Phase 9 (`/invariant-check`) BLOCKs.
- **Forced human checkpoints at Phase 3→4 and Phase 5→6.** The agent cannot self-select the final idea (Phase 3) or self-approve the method registry (Phase 5). Wait for human confirmation.
  - **`human_skip=true` — explicit production-grade skip (v3.4 — NEW).** When the invocation carries `human_skip=true` (set by the human who has decided to delegate BOTH checkpoints to the agent for this run), the 2 human checkpoints are **explicitly skipped at production grade**: the agent performs the EQUIVALENT work each checkpoint guards (selects the top MCTS survivor as the final idea; builds the method registry + hash lock), and records the skip in `.sciforge/APPROVAL_LOG.txt` with `skipped_by=human_skip, original_checkpoint=Phase 3→4 / Phase 5→6, agent_action_taken=auto-selected/auto-approved, human_decision=EXPLICIT_SKIP`. Unlike `test_mode`, `human_skip` is a **production-grade decision** — `.sciforge/PIPELINE_STATUS.md` flags `checkpoints_skipped: true, production_ready: true, skip_authority: human_explicit` (NOT `production_ready: false`). The human has made an informed choice to delegate; the run is production-ready with that choice recorded. All other phases (INV-G1, fallback cap, toy gate, background dispatch, zero-warnings compile, leakage scrub) remain HARD even with `human_skip`. Use `human_skip=true` when the human trusts the agent's idea-selection + method-registry judgment for this run; use `test_mode=true` only for mechanical stress-testing where the human intends to later confirm.
  - **TEST_MODE checkpoint bypass (v2.2 — bypass, not skip).** When the invocation carries `test_mode=true` (set by the human for autonomous end-to-end stress testing), the 2 human checkpoints are **bypassed, NOT skipped**: the agent still performs the EQUIVALENT work each checkpoint guards (selects the top MCTS survivor as the final idea; builds the method registry + hash lock), but records the bypass in `.sciforge/APPROVAL_LOG.txt` with `bypassed_by=test_mode, original_checkpoint=Phase 3→4 / Phase 5→6, agent_action_taken=auto-selected/auto-approved, human_review_status=PENDING_DEFERRED`. The bypass is **provisional** — `.sciforge/PIPELINE_STATUS.md` flags `checkpoints_bypassed: true, human_review_deferred: true, production_ready: false` so a human MUST later confirm both decisions before the run is considered production-grade. The work the checkpoint guards is done (idea selected, method registry built) — only the human-approval step is deferred, never the underlying quality control. All other phases (INV-G1, fallback cap, toy gate, background dispatch, zero-warnings compile) remain HARD even in TEST_MODE. TEST_MODE is for stress-testing the pipeline mechanics; production runs MUST keep both checkpoints human-gated with no bypass.
  - **`human_skip` vs `test_mode` (when to use each)**:
    - `human_skip=true` — human has **decided** to delegate both checkpoints, run is production-grade, no later confirmation needed. Use for autonomous production runs where the human trusts the agent's judgment.
    - `test_mode=true` — human is **stress-testing** the pipeline mechanics, run is NOT production-grade, later confirmation required. Use for testing/debugging the pipeline itself.
    - Neither flag — both checkpoints are human-gated (wait for explicit confirmation at Phase 3→4 and Phase 5→6). The default, and the safest.
- **KILL decisions have a human checkpoint (v5.3 — DEFAULT ON).** Killing an idea (KILL → back to Phase 2 for a new idea; loop-back rows L5/L7/L9/L11/L13) silently reshapes the whole run — an autonomous pipeline can cycle through several ideas overnight with the human none the wiser. Therefore: after `/kill-argument` produces `.sciforge/verdicts/KILL_ARGUMENT.json`, the orchestrator PAUSES and presents the kill case (strongest rejection paragraph + still_unresolved list + which loop-back fired) to the human, and proceeds to idea regeneration only after explicit human confirmation. Reuses the existing delegation knobs:
  - `human_skip=true` — the KILL checkpoint is skipped along with the two phase checkpoints (same `.sciforge/APPROVAL_LOG.txt` recording: `skipped_by=human_skip, original_checkpoint=KILL-confirmation`).
  - `kill_checkpoint=false` — explicit opt-out for this checkpoint only (recorded: `skipped_by=kill_checkpoint_optout`).
  - Neither — checkpoint ON (default): the pipeline waits. A KILL executed without the required confirmation is a contract violation; the next phase boundary MUST detect the missing `.sciforge/APPROVAL_LOG.txt` entry and BLOCK.
- **3-round fallback limit is hard.** Do not exceed 3 rounds on the same failure type. If exhausted, BLOCK + surface to human.
- **The orchestrator never executes research.** It delegates to the corresponding skill. Do not inline derivation / verification / writing logic into this orchestrator.
- **Theory-only verification path.** When `verification_type=theory-only` (pure theory, no src/experiment):
  - Phase 5 (method-registry) → Phase 6a (theory-derivation with `engine=manual`, co-skill /dynamic-sandbox) → Phase 6b/6c (SKIP) → Phase 7 (Type IV = NOT_APPLICABLE) → Phase 8 (logic-verification)
  - Phase 10 (result-to-claim): qualitative fidelity is the expected norm for theory-only problems
  - The derivation output is marked `[not machine-verified]` and the claim strength is adjusted accordingly
- **Experiment execution path (v2.0).** When `verification_type` is NOT `theory-only`:
  - Phase 6a (theory-derivation, co-skill /dynamic-sandbox) → Phase 6b (toy experiment, co-skills /dynamic-sandbox + /dynamic-tooling) → Phase 6c (full experiment, co-skills /dynamic-sandbox + /dynamic-tooling, **background dispatch mandatory**) → Phase 7+ (pipeline continues, experiment runs async)
  - **Toy dispatch rule (v2.1)**: estimate toy wall-clock first. `≤ 5 min` → run foreground. `> 5 min` → dispatch to background as `toy_bg` (same dispatch protocol as full), continue pipeline. The toy gate verdict (PASS/FAIL from `RESULT.json`) is read **at the Phase 6c dispatch boundary** — if `toy_bg` is still running when the pipeline reaches 6c, the orchestrator **skips 6c** (no full experiment dispatched yet) and continues with Phase 7+ for non-experiment work; the toy verdict is re-checked at Phase 10 alongside other live background jobs. Never busy-wait at 6c for `toy_bg`.
  - Toy experiment FAIL → **kill the idea** (BLOCKED, do not proceed to full experiment). This holds whether toy ran foreground or background.
  - Full experiment dispatched to background → pipeline continues with Phase 7-16 while experiment runs
  - At Phase 10 (result-to-claim): check STATUS.json for whichever background jobs are live (toy_bg if still running, full if still running); if still running, use whatever completed results exist + note "experiment pending"
  - See [`../support/experiment-execution/SKILL.md`](../../support/experiment-execution/SKILL.md) and [`../shared-references/background-dispatch-protocol.md`](../../shared-references/background-dispatch-protocol.md)
- **Background dispatch is non-negotiable for full experiments.** The agent must NEVER block the foreground on tasks estimated > 5 minutes. See [`../shared-references/background-dispatch-protocol.md`](../../shared-references/background-dispatch-protocol.md).
- **HARD vs FLEXIBLE boundaries:**
  - **HARD (non-negotiable)**: INV-G1 freeze, forced human checkpoints (Phase 3→4, 5→6), KILL human checkpoint (v5.3, default ON; opt out only via `human_skip=true` or `kill_checkpoint=false`), 3-round fallback cap, toy gate FAIL = kill idea, background dispatch for full experiments, run-budget ledger limits (RUN_BUDGET.json, v5.3)
  - **FLEXIBLE (agent discretion)**: MCTS round count (default 4, may reduce if convergence is clear), experiment scale_ratio, toy experiment design, strictness thresholds, effort level

## Output Protocols
> **v5.2 verdict artifact location**: all machine-readable verdict/hash/audit JSON produced by this skill is written to `.sciforge/verdicts/` (see the artifact directory structure in [`output-protocol.md`](../../shared-references/output-protocol.md) for filenames; narrative reports stay in their original stage directories).


> Follow these shared protocols for all output files:
> - **[Output Protocol](../../shared-references/output-protocol.md)** — versioned writes + MANIFEST logging + output language (merged single source of truth)

## See Also

- [`../shared-references/assurance-contract.md`](../../shared-references/assurance-contract.md) — 6-state verdict schema
- [`../shared-references/idea-dag-schema.md`](../../shared-references/idea-dag-schema.md) — DAG node schema (Phase 2)
- [`../shared-references/mcts-search-protocol.md`](../../shared-references/mcts-search-protocol.md) — MCTS iteration protocol (Phase 2)
- [`../shared-references/multi-fidelity-evaluation.md`](../../shared-references/multi-fidelity-evaluation.md) — 3-fidelity filter (Phase 10)
- [`../shared-references/discipline-context.md`](../../shared-references/discipline-context.md) — OSS single-row (`general`) discipline contract
- [`../shared-references/effort-contract.md`](../../shared-references/effort-contract.md) — effort level definitions
- [`../shared-references/domain-adaptation-contract.md`](../../shared-references/domain-adaptation-contract.md) — TDAL 4-dim joint confidence locked schema (Phase 10 boundary)
- [`../shared-references/ouroboros-integration.md`](../../shared-references/ouroboros-integration.md) — Ouroboros basic (Phase 2.5 → D dim) + deep (Phase 6/10 → T dim uplift) integration
- [`../shared-references/domain-adaptive-pipeline.md`](../../shared-references/domain-adaptive-pipeline.md) — Phase 5/6/11 intensity override by evidence_type/paradigm (mid-term M1)
- [`../shared-references/confidence-uplift.md`](../../shared-references/confidence-uplift.md) — 3-mechanism bounded uplift loop when TDAL verdict ≤ WEAK (mid-term M2)
- [`../shared-references/pipeline-adaptive-degradation.md`](../../shared-references/pipeline-adaptive-degradation.md) — signature-driven phase mode override, replaces v2.7 static Phase Mode Table (mid-term M3)
- [`../shared-references/domain-contribution-protocol.md`](../../shared-references/domain-contribution-protocol.md) — open community PR channel for new evidence_types (long-term L1)
- [`../shared-references/competitive-drift-monitor.md`](../../shared-references/competitive-drift-monitor.md) — automated quarterly competitor drift tracking, keeps competitive-analysis.md current (long-term L3)
- [`../meta-skills/idea-discovery/SKILL.md`](../../meta-skills/idea-discovery/SKILL.md) — Phase 2
- [`../meta-skills/domain-signature/SKILL.md`](../../meta-skills/domain-signature/SKILL.md) — Phase 1a (rule-based signature)
- [`../meta-skills/domain-learner/SKILL.md`](../../meta-skills/domain-learner/SKILL.md) — Phase 1b (literature-based learning fallback)
- [`../meta-skills/universal-retrieval/SKILL.md`](../../meta-skills/universal-retrieval/SKILL.md) — Phase 4
- [`../meta-skills/unified-plotting/SKILL.md`](../../meta-skills/unified-plotting/SKILL.md) — Phase 11
- [`../support/method-registry/SKILL.md`](../../support/method-registry/SKILL.md) — Phase 5
- [`../support/theory-derivation/SKILL.md`](../../support/theory-derivation/SKILL.md) — Phase 6a
- [`../support/experiment-execution/SKILL.md`](../../support/experiment-execution/SKILL.md) — Phase 6b (toy) + Phase 6c (full+background) [v2.0]
- [`../meta-skills/dynamic-sandbox/SKILL.md`](../../meta-skills/dynamic-sandbox/SKILL.md) — co-skill on Phase 6a/6b/6c
- [`../meta-skills/dynamic-tooling/SKILL.md`](../../meta-skills/dynamic-tooling/SKILL.md) — co-skill on Phase 6b/6c; authored tools land under `src/` (or `experiments/`), never `tools/`
- [`../shared-references/s2-protocol.md`](../../shared-references/s2-protocol.md) — ScientistTwo parity layer: ladder / ablation / rebuttal+meta-review / calibration / audit [v1.7.0]
- [`../support/experiment-ladder/SKILL.md`](../../support/experiment-ladder/SKILL.md) — Phase 6b/6c subset→full ladder + 3-state Critic (writes S2_LADDER.json) [v1.7.0]
- [`../support/ablation-planner/SKILL.md`](../../support/ablation-planner/SKILL.md) — Phase 10 5–6 ablation plans + AblCritic (writes ABLATION_LEDGER.json) [v1.7.0]
- [`../shared-references/background-dispatch-protocol.md`](../../shared-references/background-dispatch-protocol.md) — background dispatch protocol [v2.0]
- [`../support/leakage-audit/SKILL.md`](../../support/leakage-audit/SKILL.md) — Phase 7
- [`../support/logic-verification/SKILL.md`](../../support/logic-verification/SKILL.md) — Phase 8
- [`../support/invariant-check/SKILL.md`](../../support/invariant-check/SKILL.md) — Phase 9
- [`../support/result-to-claim/SKILL.md`](../../support/result-to-claim/SKILL.md) — Phase 10
- [`../support/paper-writing/SKILL.md`](../../support/paper-writing/SKILL.md) — Phase 12
- [`../support/paper-compile/SKILL.md`](../../support/paper-compile/SKILL.md) — Phase 13
- [`../support/auto-review-loop/SKILL.md`](../../support/auto-review-loop/SKILL.md) — Phase 14
- [`../support/citation-audit/SKILL.md`](../../support/citation-audit/SKILL.md) — Phase 15
- [`../support/quality-gate/SKILL.md`](../../support/quality-gate/SKILL.md) — final pre-writing gate (Phase 12 boundary)
- [`../support/kill-argument/SKILL.md`](../../support/kill-argument/SKILL.md) — Phase 14 anti-self-deception
