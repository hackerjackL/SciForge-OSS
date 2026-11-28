# Auto Pipeline — Execution Modes, Mode A/B Guarantees & Degradation

> Detailed reference for [SKILL.md](../SKILL.md). Keep all node-count descriptions aligned with the 26-node DAG.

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
**[`shared-references/methodology-and-context-contract.md`](../../../shared-references/methodology-and-context-contract.md)** — pointer-load, do NOT inline.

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
([`pipeline.py`](../../../../kernel/sciforge/pipeline.py)) and refuses the state
transition on failure. Mode A is this skill executed by a host agent: a gate runs
only when the agent invokes it, and gates whose input is produced only by the kernel
cannot run at all. [`AGENT_GUIDE.md`](../../../../AGENT_GUIDE.md) carries the same matrix
for humans.

Legend: **Enforced** = failure blocks the transition; **Advisory** = the script
exists and this contract requires it, but skipping it does not mechanically stop the
run; **Not in force** = the input artifact is kernel-produced, so the check SKIPs or
has nothing to inspect.

| Gate / mechanism (source) | Mode B — kernel | Mode A — skills-only |
|---|---|---|
| Verdict schema validation ([`validate_verdicts.py`](../../../../scripts/validate_verdicts.py)) | Enforced at every boundary; `--strict` from phase 5; `--strict --require-complete` at wrap-up | Advisory; `gate_all.py` runs it |
| REP plan + off-plan loopback detection ([`rep.py`](../../../../kernel/sciforge/rep.py)) | Enforced: compiled at phase 1, `check_plan` on every boundary from phase 2. A fired loopback's `fallback_consumed` result is recorded in the event log — an off-plan loopback is recorded, not blocked | Not in force: nothing compiles `REP.json`; `gate_all.py` reports `rep_plan_present` as UNPROTECTED |
| Node registry + claim anchors ([`nodes.py`](../../../../kernel/sciforge/nodes.py), [`claim_anchor_gate.py`](../../../../scripts/claim_anchor_gate.py)) | Enforced: nodes auto-registered after 6b/6c/10, claims anchored after 10, gate run at wrap-up (16) | Not in force: `NODES.json` is never written, so the gate SKIPs; `gate_all.py` reports UNPROTECTED whenever claims or experiment evidence exist |
| Node fork / resume from a node (`sciforge fork`) | Available (`nodes.fork`) | Not available |
| Method registry hash lock (`REGISTRY_HASH.txt`) | Enforced at 5 by the `hash` gate (missing/BLOCKED/malformed refuses the boundary) | Advisory: the method-registry skill writes it; `gate_all.py` validates the file in either canonical location |
| INV-G1 problem anchor (`PROBLEM_HASH.txt`) | Enforced at 9 by `hash_match` against the `problem_hash` frozen in RUNSTATE | Partly protected: the invariant-check skill writes the hash file, but RUNSTATE carries no frozen reference by default, so `gate_all.py` reports `inv_g1` as UNPROTECTED unless the workspace records one |
| Security scan of agent scripts ([`security_scan.py`](../../../../scripts/security_scan.py)) | Enforced at 6b/6c over `src/**/*.py` + `experiments/**/*.py`; a BLOCKED-class finding refuses the boundary | Advisory; `gate_all.py` runs the same scan |
| Dependency allowlist ([`dep_gate.py`](../../../../scripts/dep_gate.py)) | Enforced at 6b/6c over `src/` + `figures/`; a tool authored by the `dynamic-tooling` co-skill must land under `src/` (or `experiments/`) and be imported as a sibling module — `tools/` is outside the scan surface, so an import root there is silently exempt rather than refused | Advisory; `gate_all.py` |
| Pre-execution integrity monitor ([`monitor.py`](../../../../kernel/sciforge/s2/monitor.py), [`s2_integrity_gate.py`](../../../../scripts/s2_integrity_gate.py)) | Enforced at 6b/6c; the semantic D1 tier runs only when a provider gateway is configured | Advisory: the CLI runs the deterministic D2/D3 core; D1 needs `--strict-llm` and configured providers (`gate_all.py --integrity-llm`) |
| Smoke gate ([`smoke_gate.py`](../../../../scripts/smoke_gate.py)) | Enforced at 6c | Advisory; `gate_all.py` |
| Subset→full ladder ([`s2_ladder_gate.py`](../../../../scripts/s2_ladder_gate.py)) | Enforced at 6c | Advisory; `gate_all.py` |
| Ablation ledger ([`s2_ablation_gate.py`](../../../../scripts/s2_ablation_gate.py)) | Enforced at 10 | Advisory; `gate_all.py` |
| Certified-interval claims ([`arb_verify.py`](../../../../scripts/arb_verify.py)) | Enforced at 10 | Advisory; `gate_all.py` |
| TDAL score ([`tdal_compute.py`](../../../../scripts/tdal_compute.py)) | Not a gate: the kernel never invokes it | Not a gate; `gate_all.py` reports it as INFO |
| Figure embedding + renderer audit ([`check_figure_embedding.py`](../../../../scripts/check_figure_embedding.py)) | Enforced at 11 | Advisory; `gate_all.py` |
| Figure presentation ([`figure_style_gate.py`](../../../../scripts/figure_style_gate.py)) | Enforced at 11 | Advisory; `gate_all.py` |
| Quality-gate marker (`QUALITY_GATE.json`) | Enforced at 12 (a missing marker FAILs the boundary) | Advisory: the agent must write the marker; `gate_all.py` checks presence |
| Fantasy-prevention ([`fantasy_gate.py`](../../../../scripts/fantasy_gate.py)) | Enforced at 12 | Advisory; `gate_all.py` |
| Pipeline-leakage scrub ([`leakage_scan.py`](../../../../scripts/leakage_scan.py)) | Enforced at 13 (classes A–L, writes `LEAKAGE_SCRUB.json`) | Advisory; `gate_all.py` |
| Compile audit (`PAPER_COMPILE.json` + `LEAKAGE_SCRUB.json`) | Enforced at 13; compile warnings are hard only under `discipline=strict`, disclosed under balanced/lean | Advisory: the agent must write the marker; `gate_all.py` re-checks the same conditions |
| Citation-audit marker (`CITATION_AUDIT.json`) | Enforced at 15 | Advisory; `gate_all.py` checks presence |
| Sentence-level citation support ([`citation_support.py`](../../../../scripts/citation_support.py)) | Enforced at 15 | Advisory; `gate_all.py` |
| DOI resolution ([`doi_gate.py`](../../../../scripts/doi_gate.py)) | Enforced at 15 (network resolution; unresolved entries are dropped) | Advisory; `gate_all.py` (`--offline` is structure-only and weaker) |
| Fairness ledger ([`fairness_gate.py`](../../../../scripts/fairness_gate.py)) | Enforced at 15.5 (exit 3 = no ledger → SKIP). Cross-validation of split hashes / seed counts / budget against raw evidence is always in force, because RUNSTATE and the event log exist | Advisory; `gate_all.py`. With no co-located raw evidence (`scope=ledger_only`) the cross-validation layer cannot run, so `gate_all.py` reports UNPROTECTED instead of PASS |
| Submission readiness ([`submission_ready.py`](../../../../scripts/submission_ready.py)) | Enforced at 15.5: READY/MINOR_REV pass (exit 0); MAJOR_REV (exit 1 → WARN) **and** NOT_READY (exit 2 → FAIL) both block the boundary, since WARN is not in the pass set {PASS, SKIP, NOT_APPLICABLE} | Same tiers; `gate_all.py` fails on both MAJOR_REV and NOT_READY so the two modes cannot disagree about submittability |
| Wrap-up completeness (`s2_audit`, `workspace_hygiene`, `completion_gate`, `claim_anchor`) | Enforced at 16 (`wrap_up_gates`) | Advisory; `gate_all.py` |
| Single-entry mechanical audit ([`sciforge_audit.py`](../../../../scripts/sciforge_audit.py)) | Not part of `commit_boundary` — the wrap-up `pipeline_audit` entry is deferred to the host; runnable via `sciforge gate wrapup` | Advisory; `gate_all.py` |
| Hard-constraint re-injection at every boundary ([`bundle.py`](../../../../kernel/sciforge/bundle.py)) | Enforced: every phase bundle ends with a verbatim recitation computed from live state | Not present: constraints live in this SKILL.md and the shared references |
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

**Ledger**: `.sciforge/verdicts/RUN_BUDGET.json` (schema: [`schemas/RUN_BUDGET.schema.json`](../../../shared-references/schemas/RUN_BUDGET.schema.json)). Initialized by the orchestrator at Phase 0, updated at EVERY phase boundary, absorbing the old `.sciforge/verdicts/BA_BUDGET.json` accounting (read the old file as fallback for pre-v5.3 workspaces, never write it):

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

