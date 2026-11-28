---
name: auto-pipeline
description: "SciForge-OSS autonomous 26-node research pipeline: one scientific question → submission-ready paper. Idea discovery → theory derivation → experiments → logic/leakage audits → paper writing → compile → cross-model review → citation audit. Includes human_skip=true (production-grade checkpoint skip), a figure budget with composite/group figures, Reproducibility/Data Availability statements, a LaTeX pipeline-leakage scrub gate. Invoke when the user wants a complete end-to-end research run on a specific problem or Q-id. Single-question per invocation (does not auto-iterate over all problems). Calls sub-skills (domain-learner, idea-discovery, novelty-check, universal-retrieval, theory-derivation, experiment-execution, dynamic-sandbox, dynamic-tooling, leakage-audit, logic-verification, paper-writing, paper-compile, auto-review-loop, citation-audit) via use_skill during the run."
license: MIT
allowed-tools: "Read Write Edit Bash Grep Glob Agent"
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
6. **INV-G1 PROBLEM_ANCHOR_FREEZE** — the Q-id supplied by the human is frozen at Phase 0 and referenced in every downstream phase (see [`../../support/invariant-check/SKILL.md`](../../support/invariant-check/SKILL.md))
7. **Domain signature propagation** — the domain signature is produced ONLY by Phase 1b (`/domain-learner`) and written to `refine-logs/domain-signature.json`, consumed by all downstream phases. See [`../../shared-references/domain-signature-consumer.md`](../../shared-references/domain-signature-consumer.md).
8. **Domain learner is the source of truth** (v2.8) — Phase 1a (`/domain-signature`) is downgraded to OPTIONAL fast-path hint writing `domain-signature-hint.json`, consumed only by the learner as a prior. Phase 1b (`/domain-learner`) is MUST and the sole writer of `domain-signature.json`. This eliminates the rule-hardcoded signature failure mode.

## Execution Modes (Revision / Optimization & Deepen)

Beyond fresh 26-node discovery, `auto-pipeline` supports **Revision / Optimization Mode** (improving an existing finished paper) and **Deepen Mode** (raising an existing paper to SOTA-grade without changing its core innovation). Full mode entry criteria and workflows: [references/modes-and-guarantees.md](references/modes-and-guarantees.md#revision--optimization-mode-v150--improve-an-already-finished-paper).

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

## Mode A vs Mode B, Performance & Graceful Degradation

See [references/modes-and-guarantees.md](references/modes-and-guarantees.md#mode-a-vs-mode-b-guarantee-matrix-v173) for Mode A (agent + CLI scripts) vs Mode B (`sciforge run` kernel) parity, `AGENT_GUIDE.md` wiring, parallelization / incremental MCTS / context economy rules, and the Graceful Degradation Protocol.

```
Phase  0: load problem (freeze Q-id — INV-G1 anchor; optional /intake-triage for mixed user inputs -> .sciforge/audits/INTAKE_MANIFEST.json, never weakens gates)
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

## Loop-Back Registry & Global Run Budget Ledger

See [references/modes-and-guarantees.md](references/modes-and-guarantees.md#loop-back-integrity-registry-v52--loop-back-registry-guards-against-broken-chains) for the L1–L13 Loop-Back Integrity Registry and `RUN_BUDGET.json` soft/hard ledger rules.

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
- [`../support/intake-triage/SKILL.md`](../../support/intake-triage/SKILL.md) — Phase 0 companion (optional mixed-input intake triage)
- [`../support/kill-argument/SKILL.md`](../../support/kill-argument/SKILL.md) — Phase 14 anti-self-deception
