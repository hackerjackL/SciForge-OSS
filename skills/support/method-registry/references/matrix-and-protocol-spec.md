# Method Registry — Full 8-Section Schema, Matrix & Evaluation Protocol Specs

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md).

## 1. Complete `methods/METHOD_REGISTRY.md` Schema Template

```markdown
# METHOD_REGISTRY.md — [Project Title]
**Generated**: [date]
**DISCIPLINE_CONTEXT**: general (OSS — discipline-agnostic)
**Target Venue**: unified elsarticle preprint (see venue-profiles.md)
**Last Updated**: [date]
**Problem Q-id**: [user-supplied, frozen by INV-G1]

## 1. Problem Anchor
| Field | Value |
| Q-id | [user-supplied] |
| Problem statement | [verbatim from FINAL_PROPOSAL.md] |
| Scope boundary | [in scope / out of scope] |
| Frozen hash | [SHA256 of Problem Anchor] |

## 2. Assumptions
| Field | Value |
| A1 / A2 ... | [formal + plain statement, A_k_reasonability (0-10), impact (fatal/severe/minor), evidence] |
**Assumption Health Score**: [avg] | **Fatal assumptions with reasonability < 5**: [count] | **Verdict**: HEALTHY / MODERATE / WEAK

## 3. Method Selection (LOCKED — hash target)
| ID | Method | Derivation approach | Data/Parameters | Invalidation Signal |

## 3.5 Mandatory Experiment Matrix (LOCKED with §3)
## 3.6 Evaluation Protocol Pre-registration (LOCKED with §3.5)

## 4. Outcomes (Primary vs Secondary)
| Outcome | Classification (PRIMARY/SECONDARY) | Pre-specified In | Fidelity target | Rationale |

## 5. Reproducibility
Seed strategy, Parameter availability, Code availability, Compute resources, Software stack (sympy, numpy, matplotlib versions).

## 6. Self-Audit (Type I Logic Gap only)
SA-G1 (implication follows?), SA-G2 (hidden assumptions?), SA-G3 (overclaiming?) → PASS / WEAK / LEAKY / FAIL.

## 7. Approval (Human Checkpoint)
Approval timestamp, Approver, Approved Section 3 hash, Approval signature.

## 8. Update Log
| Date | Change | Reviewer | Hash Drift? |
```

## 2. Section 3.5 Mandatory Experiment Matrix Schema

Enforced under `experiment-first` / `hybrid` routing (`theory-only` fills N/A). Missing categories refuse the hash lock (`BLOCKED: experiment_matrix_incomplete`):

| Category | Minimum Requirement (`full` tier) | `lite` reduction | Artifact |
|---|---|---|---|
| **Main experiment** | ≥ 1 core-hypothesis run matching PRIMARY outcome | None | `experiments/full/group_main/` |
| **Baselines** | ≥ 3: nearest SOTA (`FRONTIER_MAP`) + classical + naive | Unchanged (≥ 3) | `experiments/full/group_baseline_<name>/` |
| **Ablation** | Leave-one-component-out, ≥ 2 groups | Leave-one-out or HP note | `experiments/full/group_ablation_<k>/` |
| **Hyperparameter sweep** | ≥ 1 core HP × ≥ 3 values (or explicit insensitivity rationale) | ≥ 2 values | `experiments/full/group_hyperparam/` |
| **Sensitivity / Robustness** | ≥ 3 random seeds (mean±std) + ≥ 1 perturbation (noise/scale/shift) | ≥ 2 seeds | `experiments/full/group_robustness/` |

`pilot` tier (main + 1 SOTA + 2 seeds) is decision-support only and may NEVER enter the paper body. Machine artifact: `methods/EXPERIMENT_MATRIX.json`:
```json
{
  "budget_scale": "full|lite|pilot",
  "groups": [{"name": "main", "hypothesis": "...", "script": "src/<path>", "estimated_minutes": 0, "background": true, "subagents": 0}],
  "locked_hash": "[computed together with Section 3]"
}
```

## 3. Section 3.6 Evaluation Protocol Quartet (`methods/EVALUATION_PROTOCOL.md` + `.sciforge/verdicts/EVALUATION_PROTOCOL.json`)

1. **Metrics Lock**: primary + secondary metrics and aggregation (`mean±std`) locked before results.
2. **Baseline Parity**: identical split, seed, preprocessing, compute budget, and literature-standard tuning effort across all baselines.
3. **Re-implementation Rule**: never cite paper tables directly; re-run all baselines locally (`reproduced_by_us` explicitly disclosed when official code is unavailable).
4. **Anti-Cherry-Picking**: report all-seed mean±std and full sweep grids (best point annotated, never isolated).

## 4. Derived Binding Templates & Callback Protocol

- **`methods/METHOD_BINDING.md`**: verbatim Section 3 + hash lock; CRITICAL Type I leakage from `/leakage-audit` triggers `--callback .sciforge/verdicts/LEAKAGE_AUDIT.json` (bounded 3 iterations; exhaustion marks `DRAFT`, flags `LOGIC_GAP_FUNDAMENTAL_ISSUE`, logs `CALLBACK_EXHAUSTED` in `APPROVAL_LOG.txt`, and halts).
- **`methods/OUTCOME_CLASSIFICATION.md`**: Primary/Secondary outcomes + fidelity targets.
- **`methods/.sciforge/APPROVAL_LOG.txt`**: `[timestamp] | [approver] | [INITIAL_APPROVAL | RE_APPROVAL | DRIFT_DETECTED | CALLBACK_EXHAUSTED] | [hash] | [signature]`.
