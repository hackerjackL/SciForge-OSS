---
name: auto-pipeline
description: "SciForge-OSS autonomous 26-node research pipeline: one scientific question → submission-ready paper. Idea discovery → theory derivation → experiments → logic/leakage audits → paper writing → compile → cross-model review → citation audit. Includes human_skip=true (production-grade checkpoint skip), a figure budget with composite/group figures, Reproducibility/Data Availability statements, a LaTeX pipeline-leakage scrub gate. Invoke when the user wants a complete end-to-end research run on a specific problem or Q-id. Single-question per invocation (does not auto-iterate over all problems). Calls sub-skills (domain-learner, idea-discovery, novelty-check, universal-retrieval, theory-derivation, experiment-execution, dynamic-sandbox, dynamic-tooling, leakage-audit, logic-verification, paper-writing, paper-compile, auto-review-loop, citation-audit) by invoking each sub-skill contract during the run."
license: MIT
compatibility: "Any Agent Skills (agentskills.io) host; full orchestration uses Python >= 3.10 stdlib + optional TeXLive/matplotlib."
allowed-tools: "Read Write Edit Bash Grep Glob Agent"
metadata:
  version: "1.8.1"
  type: orchestrator
  role: single-question-research-orchestrator
  argument-hint: "[Q-id or research question] — effort: lite|balanced|max|beast, human_skip: true|false, test_mode: true|false"
---

# Auto Pipeline (SciForge-OSS — Single-Question, 26-Node DAG Loop)

> **Single Entry Orchestrator**: executes a complete 26-node DAG research loop on **one** human-supplied Q-id/question end-to-end, with no discipline branches (one universal pipeline + universal `senior-reviewer-agnostic` persona). Never executes research directly; delegates each phase to its sub-skill, verifies boundary gates, and updates state.

## Quick Reference

- **Entry**: `/auto-pipeline "Q001: problem description" — effort: max` (supports 26-node fresh discovery, Revision/Optimization Mode, and Deepen Mode — see [`references/modes-and-guarantees.md`](references/modes-and-guarantees.md))
- **Mandatory Controls**: INV-G1 Q-id freeze (Phase 0), domain-learner sole truth (`domain-signature.json`), broad literature wave before ideas (`GAP_REPORT.md`), Phase 2.5 falsification, human checkpoints at Phase 3→4, 5→6, and KILL (`human_skip=true` for production delegation; `test_mode=true` for provisional stress testing), bounded 3-round fallback per failure type.
- **Anti-Drift Architecture**: pointer-load per phase (never inline the whole library), single writer per artifact, mechanical gates via `python3 scripts/gate_all.py {problem_id}` + `scripts/validate_verdicts.py` (or kernel Mode B `sciforge run`), and verbatim constraint re-injection at every boundary.

## Job & Non-Negotiable Contracts

1. **Complete loop, route-aware**: no required phase skipped; legitimately skipped stages (e.g., `6b`/`6c` on `theory-only`) declare N/A in `.sciforge/verdicts/VERIFICATION_ROUTING.json`.
2. **Real multi-layer citation verification**: arXiv + CrossRef mandatory; Semantic Scholar Layer 3 runs whenever reachable (degrades only to `2-layer-degraded` with explicit disclosure of `verification_depth`, `layers_verified`, `layer3_status`, `layer3_detail` in `CITATION_AUDIT.json`; claiming unrun layers is fabricated). Must run even for theory-only (`non-skippable`).
3. **Domain signature propagation**: Phase 1a (`/domain-signature`, OPTIONAL) writes `domain-signature-hint.json`; Phase 1b (`/domain-learner`, MUST) is the sole writer of `refine-logs/domain-signature.json`, consumed downstream at Phases 2, 2.5, 2.5b, 3, 5, 6, 10, and 12.
4. **Cross-run cumulative memory**: Phase 16 writes `output/RUN_PREPRINT.md` and `LESSONS.json` ([`experience-replay-contract.md`](../../shared-references/experience-replay-contract.md)); Phase 2 and Phase 6b consume sibling lessons.
5. **Mode A vs Mode B & Parallel Groups**: see [`references/modes-and-guarantees.md`](references/modes-and-guarantees.md) for the Guarantee Matrix and [`references/gates-and-degradation.md`](references/gates-and-degradation.md) for full per-phase gates and workspace layout. In kernel Mode B, phases declare `model_tier` (`fast`/`balanced`/`frontier`) and opt-in `parallel_groups` (`[6a,6b]` on hybrid; `[7,8,9]` independent audits).

## 26-Node DAG & Phase Mode Table

| Phase | Mode | Condition |
|---|---|---|
| 0: load problem | MUST | Freeze Q-id (INV-G1); optional `/intake-triage` → `INTAKE_MANIFEST.json` |
| 1: problem understanding + REP compile | MUST | Decompose + kernel `REP.json` (`kernel/sciforge/rep.py`) |
| 1a: domain-signature | OPTIONAL | Fast-path hint only (`domain-signature-hint.json`) |
| 1b: domain-learner | MUST | Sole writer of `refine-logs/domain-signature.json` (threshold 0.7) |
| 4broad: retrieval-broad-wave | MUST | `references.bib` + `GAP_REPORT.md` before ideas; gate `gap_gate` |
| 2: idea-discovery | MUST | 4-perspective MCTS + gap anchors + proximity/meta-critique priors |
| 2.5: adversarial-falsification | MUST | Assumption/counterexample/literature/analogy/sandbox attacks (`L1`/`L2`) |
| 2.5b: engineering-grounding | MUST | 8-dim EG report (`ENGINEERING_GROUNDING.md`) |
| 3: novelty-check | MUST | Pairwise tournament / 4-axis + `FRONTIER_GAP.md` + **human checkpoint** |
| 4targeted: retrieval-targeted-waves | MUST | Per-survivor waves (`TARGETED_WAVE_LOG.md`); multi-layer citation verification passed |
| 5: method-registry | MUST | 8-section registry + Section 3/3.5/3.6 hash lock + **human approval** |
| 6: verification-routing | MUST | `experiment-first` (default) / `theory-only` / `hybrid` → `VERIFICATION_ROUTING.json` |
| 6a: theory-derivation | ROUTED | `theory-only`/`hybrid` MUST; co-skill: `dynamic-sandbox`; `formal_verifier` gate |
| 6b: experiment-execution (toy) | ROUTED | `theory-only` SKIP; `experiment-first`/`hybrid` MUST; co-skills: `dynamic-sandbox`, `dynamic-tooling`, `experiment-ladder` |
| 6c: experiment-execution (full+bg) | ROUTED | `theory-only` SKIP; background dispatch + `budget_floor` + `s2_ladder` GOOD; co-skills: `dynamic-sandbox`, `dynamic-tooling`, `experiment-ladder` |
| 7: leakage-audit | MUST | Type I / Type IV audit; CRITICAL → Phase 5 (`L8`) |
| 8: logic-verification | MUST | 6-dim / 20-category audit; zero FATAL/CRITICAL (`L9`/`L9_BA`) |
| 9: invariant-check | MUST | Kernel-native INV-G1 content-hash check (`PROBLEM_HASH.txt`) |
| 10: result-to-claim | MUST | 3-fidelity gate + TDAL + `s2_ablation` (`ABLATION_LEDGER.json`); co-skill: `ablation-planner` |
| 11: unified-plotting | MUST | Renderer-only PDF+SVG figures; embedding & style gates |
| 12: paper-writing | MUST | Unified `elsarticle` + `FRONTIER_GAP` Intro + leakage scrub (`quality_gate`, `fantasy_gate`, `idea_viability`, `metric_unity`) |
| 13: paper-compile | MUST | Zero-warning zero-error compile (`L12` overflow) + `leakage_scan` PASS |
| 14: auto-review-loop | MUST | Cross-model panel (`≥6` floor, `≥8` acceptance / rebuttal ≤2 rounds) + `kill-argument` (`L10`/`L11`/`L13`) |
| 15: citation-audit | MUST | Existence / metadata / context axes; arXiv + CrossRef mandatory, Semantic Scholar Layer 3 completed or its absence disclosed in `CITATION_AUDIT.json`; `citation_support` + `doi_gate` |
| 15.5: publishability-score | MUST | `fairness_gate` + `submission_ready` PASS (`PUBLISHABILITY_SCORE.json`) |
| 16: final assembly + cleanliness audit | MUST | `validate_verdicts --strict --require-complete` + `sciforge_audit.py` + `s2_completeness_audit` + `RUN_PREPRINT.md` |

> **Gate Summary**: Phase 4 multi-layer citation verification passed (arXiv + CrossRef mandatory, Semantic Scholar Layer 3 completed or its absence disclosed) is **non-skippable** and **must run even for theory-only**. See [`references/gates-and-degradation.md`](references/gates-and-degradation.md) for every phase's exact pass/fail rules, co-skill scope rulings (`dynamic-tooling` writes strictly under `src/`/`experiments/`), and the 6-state machine (`ERROR > BLOCKED > FAIL > WARN > NOT_APPLICABLE > PASS`).

## Fallback, Loop-Backs & Key Boundaries

- **3-Round Cap & Escalation**: Attempt 1 (standard fix) → Attempt 2 (escalated method) → Attempt 3 (`BLOCKED + reason_code`, surfaced to human). Never silently retry round 4.
- **L1–L13 & Budget**: [`references/modes-and-guarantees.md`](references/modes-and-guarantees.md#loop-back-integrity-registry-v52--loop-back-registry-guards-against-broken-chains) governs all 13 loop-backs and `RUN_BUDGET.json`.
- **Single-Question, No Discipline Branch, Structural Only**: one Q-id per run; select paradigm in Phase 1 ([`discipline-paradigm.md`](../../shared-references/discipline-paradigm.md)); delegate all research work; foreground tasks > 5 min must background-dispatch; negative results route to Limitations, never contributions.

## Output Protocols & References

- Machine verdicts live in `.sciforge/verdicts/` ([`output-protocol.md`](../../shared-references/output-protocol.md)); worst verdict across all 26 nodes is the overall verdict.
- Detailed per-phase gates, degradation, workspace tree, and full sub-skill/contract index: [`references/gates-and-degradation.md`](references/gates-and-degradation.md) and [`references/modes-and-guarantees.md`](references/modes-and-guarantees.md).
