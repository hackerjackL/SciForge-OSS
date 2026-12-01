# Auto-Pipeline — Per-Phase Quality Gates, Workspace Layout & Detailed Boundaries

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md). See also [`modes-and-guarantees.md`](modes-and-guarantees.md).

## 1. Domain Signature Propagation & Cross-Run Memory

- **Domain Signature**: Phase 1a (`/domain-signature`, OPTIONAL) writes `refine-logs/domain-signature-hint.json`; Phase 1b (`/domain-learner`, MUST) overwrites `refine-logs/domain-signature.json`, which downstream phases 2, 2.5, 2.5b, 3, 5, 6, 10, and 12 consume per [`domain-signature-consumer.md`](../../../shared-references/domain-signature-consumer.md).
- **Run Preprint & Experience Replay**: at Phase 16, write `output/RUN_PREPRINT.md` (human-readable digest of anchored gaps, kill arguments, verdicts, budget) and `LESSONS.json` + `output/LESSONS.json` per [`experience-replay-contract.md`](../../../shared-references/experience-replay-contract.md). Phase 2 queries sibling `LESSONS.json` / `RUN_PREPRINT.md` priors; Phase 6b excludes logged `avoid` patterns.

## 2. Explicit Per-Phase Quality Gates

| Phase | Gate condition | On failure |
|---|---|---|
| 0 | Human-supplied Q-id is well-posed (frozen INV-G1 anchor) | Ask user to clarify; never auto-search an index |
| 1 | Problem decomposed + kernel compiles `REP.json` (`kernel/sciforge/rep.py`) | Clarify boundary; Mode B fails `rep_plan_present` at 2+ if missing |
| 2 | ≥1 MCTS idea generated & gap-anchored; `GAP_REPORT.md` present | Relax perspectives and re-run; else BLOCKED |
| 2.5 | Falsification attack: `SURVIVE` or assumption health ≥6 | `WEAKENED` → Phase 2 (L1, max 3); `FALSIFIED` → eliminate (L2) |
| 2.5b | 8-dim Engineering Grounding (`ENGINEERING_GROUNDING.md`) | ≥3 sub-dims = 0 → eliminate; 1–2 = 0 → Mitigation Plan |
| 3 | DAG converges to 1 survivor (`≥0.6`) + forced human checkpoint | Relax thresholds once (L3); human picks final idea |
| 4 | Multi-layer citation verification + filter-chain integrity PASS | Non-skippable even for theory-only; 2-layer degraded mode must be disclosed |
| 5 | 8-section registry + Section 3/3.5/3.6 hash lock + forced human approval | L4 rebuilds lock (max 3); human approves Section 3 |
| 6 | Routing written (`VERIFICATION_ROUTING.json`) | Clarify `verification_type` |
| 6a | SymPy/Z3/Lean verification PASS (`formal_verifier`) | Re-derive or fall back to Phase 1 (max 3) |
| 6b | Toy `RESULT.json` `status=PASS` + `core_claim_validated=true` + security/dep/integrity gates | FAIL → KILL/PIVOT (`L5`, pivot ≤2); TIMEOUT/ERROR → 1 retry (`L6`) |
| 6c | Full `DISPATCH.json` + background launch + `budget_floor.satisfied` + `s2_ladder` PASS (`S2_LADDER.json` GOOD) | Theory-only SKIP; `BA_FAIL` → Phase 2 (`L7`, shared BA ≤2); ladder fail → run `/experiment-ladder` |
| 7 | Type I no CRITICAL + Type IV no ESCAPE | CRITICAL → Phase 5 (`L8`, max 3) → else `BLOCKED` |
| 8 | 6-dim / 20-category logic audit PASS (zero FATAL/CRITICAL) | Re-verify (`L9`, target 6, max 3); contradiction → BA Phase 2 (`L9_BA`) |
| 9 | Kernel-native INV-G1 content-hash check (`PROBLEM_HASH.txt`) | Re-anchor Q-id |
| 10 | Primary claim ≥ numerical fidelity + `arb_verify` + `s2_ablation` PASS (`ABLATION_LEDGER.json`) | Reframe qualitative or run `/ablation-planner`; numeric missing → Phase 6 |
| 11 | Renderer-only PDF+SVG figures + embedding & style gates | Re-render via `render_figure.py` |
| 12 | `elsarticle` draft + `quality_gate` + `fantasy_gate` + `idea_viability` + `metric_unity` | Fix source/claims/template |
| 13 | Strict zero-warning, zero-error compile + `leakage_scan` PASS | L12 page overflow → Phase 12 (max 3); deadloop → BLOCKED |
| 14 | Calibrated panel score ≥6 (floor) and ≥8 (acceptance; <8 triggers ≤2 rebuttal rounds) + `review_gate` + `kill-argument` | L10 (`<6`, target 6); L11 BA (`kill_holds`); L13 forced KILL (`anti_shrinkage`) |
| 15 | Three audit axes (`EXISTENCE`/`METADATA`/`CONTEXT`) + `citation_support` + `doi_gate` PASS | Delete fabricated refs & re-search Phase 4 |
| 15.5 | `fairness_gate` + `submission_ready` PASS (`PUBLISHABILITY_SCORE.json`) | Remediate weakest axis or adjust claim tier |
| 16 | `validate_verdicts --strict --require-complete` + `sciforge_audit.py` + `s2_completeness_audit` PASS | Remediate missing/inconsistent artifacts |

## 3. Graceful Degradation & Constraint Re-Injection

- **`MUST` phase**: 3-round bounded fallback per failure type → `BLOCKED` (escalated via Attempt 1 standard → Attempt 2 escalated method → Attempt 3 `BLOCKED + reason_code` logged to `.sciforge/logs/pipeline.log`).
- **`OPTIONAL` / `CONDITIONAL` phase**: log `WARN` or check route/condition before skipping; record N/A verdicts in `VERIFICATION_ROUTING.json` `na_verdicts`.
- **Constraint Re-injection** (`bundle.py` / `.sciforge/logs/pipeline.log`): at every boundary, re-read routing, `budget_floor`, page tier, `EXPERIMENT_MATRIX`, remaining PIVOT/BA budgets, negative-result polarity, and `RUN_BUDGET.json`; run `validate_verdicts.py` and reject unbacked PASS declarations.
- **Co-Skills**: `6a` co-loads `dynamic-sandbox`; `6b`/`6c` co-load `dynamic-sandbox`, `dynamic-tooling`, `experiment-ladder`; `10` co-loads `ablation-planner`. Node count remains **26**. `skill_scopes` in `phasegraph.json` injects the `dynamic-tooling` `src/`/`experiments/` workspace-source ruling verbatim.

## 4. Workspace Layout & Boundary Details

Summary tree under `{problem_id}/` (authoritative spec: [`output-protocol.md`](../../../shared-references/output-protocol.md), architecture rules: [`project-architecture-contract.md`](../../../shared-references/project-architecture-contract.md)):
- `.sciforge/`: `RUNSTATE.json`, `MANIFEST.md`, `APPROVAL_LOG.txt`, `PIPELINE_STATUS.md`, `verdicts/` (22 registered verdicts + `PIPELINE_VERDICT_SUMMARY.md`), `logs/`, `refine-logs/`, `audits/`, `tmp/`.
- Stage dirs (materialized lazily): `literature/`, `methods/`, `derivations/`, `src/`, `experiments/`, `logs/`, `figures/`, `paper/`, `output/`.
- **Checkpoints & Flags**:
  - Default: Phase 3→4, Phase 5→6, and KILL decisions (`L5/L7/L9_BA/L11/L13`) pause for explicit human approval.
  - `human_skip=true`: production-grade explicit human delegation (`production_ready: true`, skips 3→4, 5→6, and KILL confirmations, logged to `APPROVAL_LOG.txt`).
  - `test_mode=true`: provisional stress-test bypass (`production_ready: false`, `human_review_deferred: true`).
  - `kill_checkpoint=false`: opts out of KILL confirmation only.
- **Execution Paths**:
  - `theory-only`: skips `6b`/`6c`, Type IV N/A in `7`, `[not machine-verified]` when symbolic tools unavailable.
  - `experiment-first` / `hybrid`: `6b` toy (`≤5 min` foreground; `>5 min` `toy_bg` polled at `6c`/Phase 10; FAIL kills idea); `6c` full matrix always background-dispatched ([`background-dispatch-protocol.md`](../../../shared-references/background-dispatch-protocol.md)).

## 5. Sub-Skills & Shared Contracts Index

- Contracts: [`assurance-contract.md`](../../../shared-references/assurance-contract.md), [`idea-dag-schema.md`](../../../shared-references/idea-dag-schema.md), [`mcts-search-protocol.md`](../../../shared-references/mcts-search-protocol.md), [`multi-fidelity-evaluation.md`](../../../shared-references/multi-fidelity-evaluation.md), [`discipline-context.md`](../../../shared-references/discipline-context.md), [`effort-contract.md`](../../../shared-references/effort-contract.md), [`domain-adaptation-contract.md`](../../../shared-references/domain-adaptation-contract.md), [`ouroboros-integration.md`](../../../shared-references/ouroboros-integration.md), [`domain-adaptive-pipeline.md`](../../../shared-references/domain-adaptive-pipeline.md), [`confidence-uplift.md`](../../../shared-references/confidence-uplift.md), [`pipeline-adaptive-degradation.md`](../../../shared-references/pipeline-adaptive-degradation.md), [`domain-contribution-protocol.md`](../../../shared-references/domain-contribution-protocol.md), [`competitive-drift-monitor.md`](../../../shared-references/competitive-drift-monitor.md), [`s2-protocol.md`](../../../shared-references/s2-protocol.md).
- Phase Skills: [`domain-signature`](../../../meta-skills/domain-signature/SKILL.md), [`domain-learner`](../../../meta-skills/domain-learner/SKILL.md), [`universal-retrieval`](../../../meta-skills/universal-retrieval/SKILL.md), [`idea-discovery`](../../../meta-skills/idea-discovery/SKILL.md), [`adversarial-falsification`](../../../support/adversarial-falsification/SKILL.md), [`novelty-check`](../../../meta-skills/novelty-check/SKILL.md), [`method-registry`](../../../support/method-registry/SKILL.md), [`theory-derivation`](../../../support/theory-derivation/SKILL.md), [`experiment-execution`](../../../support/experiment-execution/SKILL.md), [`experiment-ladder`](../../../support/experiment-ladder/SKILL.md), [`ablation-planner`](../../../support/ablation-planner/SKILL.md), [`dynamic-sandbox`](../../../meta-skills/dynamic-sandbox/SKILL.md), [`dynamic-tooling`](../../../meta-skills/dynamic-tooling/SKILL.md), [`leakage-audit`](../../../support/leakage-audit/SKILL.md), [`logic-verification`](../../../support/logic-verification/SKILL.md), [`invariant-check`](../../../support/invariant-check/SKILL.md), [`result-to-claim`](../../../support/result-to-claim/SKILL.md), [`unified-plotting`](../../../meta-skills/unified-plotting/SKILL.md), [`paper-writing`](../../../support/paper-writing/SKILL.md), [`paper-compile`](../../../support/paper-compile/SKILL.md), [`auto-review-loop`](../../../support/auto-review-loop/SKILL.md), [`citation-audit`](../../../support/citation-audit/SKILL.md), [`quality-gate`](../../../support/quality-gate/SKILL.md), [`intake-triage`](../../../support/intake-triage/SKILL.md), [`publishability-score`](../../../support/publishability-score/SKILL.md).
