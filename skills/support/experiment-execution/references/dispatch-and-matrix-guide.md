# Experiment Execution — Design Rules, Schemas & Dispatch Details

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md). See also [`execution-templates.md`](execution-templates.md).

## 1. Domain-Adaptive Toy Patterns & P5 Early-Stop

| `evidence_type` | Toy Pattern | Example |
|---|---|---|
| `derivational` | Numerical check of symbolic identity | SymPy vs NumPy grid |
| `correlational` | Regression on 10% sample | Sign + p-value check |
| `causal_inference` | Synthetic DiD/IV with known ATE | Recover ATE + parallel trends |
| `experimental` | Pilot power & effect-size analysis | Check effect > MDE |
| `simulational` | Coarse-mesh PDE / trajectory check | 10×10 grid vs exact solution |
| `interpretive` | Core argument coherence probe | Verify 3 key claims |

**Toy Design Rules**: 1 core claim per toy, deterministic seed (`np.random.seed(42)`), runtime ≤ `timeout_toy` (300s foreground; > 300s auto-routes to `toy_bg`).
**P5 Dry-Run Early-Stop** (1–5% subset / 3–5 min cap):
- `UNCAUGHT_EXCEPTION` → 1 retry at 6b
- `LOSS_EXPLOSION` (NaN/Inf) → reformulate Phase 6
- `BELOW_BASELINE` (>1.5× worse) → Phase 2 regeneration (max 2 rounds)
- `DRY_RUN_TIMEOUT` → rescale once, else BLOCKED.

## 2. Toy `RESULT.json` Schema

Write to `experiments/toy/RESULT.json` (and session subdir). Both `core_claim_validated` and `seeds_used` are mandatory:
```json
{
  "experiment_id": "toy_20260730_120000",
  "stage": "toy",
  "status": "PASS | FAIL | INCONCLUSIVE | TIMEOUT | ERROR",
  "core_claim_tested": "[one sentence]",
  "success_criteria": "[what was tested]",
  "result_summary": {
    "primary_metric": {"metric_name": "[name]", "metric_value": 0.85, "threshold": ">= 0.7", "passed": true},
    "secondary_metrics": []
  },
  "gate_logic": "all_metrics_pass | primary_only | majority_pass",
  "execution_time_seconds": 42,
  "scale_ratio": 0.1,
  "reasoning_chain_validated": true,
  "core_claim_validated": true,
  "seeds_used": 3,
  "kill_signal": null,
  "recommendation": "PROCEED_TO_FULL | BLOCK | REDESIGN"
}
```
For `causal_inference`, set `gate_logic: all_metrics_pass` and include `coefficient_sign` + `parallel_trends_p_value` in `secondary_metrics`.

## 3. KILL-or-PIVOT Stopping Protocol & Experience Replay

Trigger FAIL protocol only when negative result is both **significant** (> noise level) and **reproducible** (≥2 seeds):
- **PIVOT**: problem sound, current method falsified → Phase 5 method re-registration + hash re-lock (budget ≤ 2; never tune hyperparameters to stall).
- **KILL**: hypothesis falsified or PIVOT exhausted → `/kill-argument` → Phase 2 regeneration.
Record every FAIL / TIMEOUT / ERROR / KILL / PIVOT in `LESSONS.json` per [`experience-replay-contract.md`](../../../shared-references/experience-replay-contract.md).

## 4. Full Matrix, Fair Evaluation, Subagent Sharding & Budget Floor

- **Full Script Requirements**: checkpoint every `checkpoint_interval` (600s), write `STATUS.json` every 60s, expose `--max-steps`/`--max-epochs`/`--steps` for the 1-step smoke gate, and obey `.sciforge/verdicts/EVALUATION_PROTOCOL.json` (same split/preprocessing/budget/tuning across all baselines; any deviation marks `protocol_violation`).
- **Pre-Dispatch Mandatory Chain**: Step 5.00 (`security_scan`) → Step 5.00b (`integrity_monitor` + `methods/PRE_REGISTRATION.md` → `INTEGRITY.json`) → Step 5.0 (1-step smoke → `.SMOKE.json` / `SMOKE_RESULT.json`) → Step 5.1 (`tmux`/`nohup`/`systemd`) → Step 5.2 (`FULL_EXPERIMENT_DISPATCH.json`) → Step 6 (return immediately).
- **Background Dispatch Thresholds**: estimated > 15 min, ≥ 5 experiment groups, or dataset > 1 GB → background mandatory; poll interval adapts to `estimated_completion`.
- **Subagent Sharding**: for ≥ 3 independent groups or ≥ 6 sweep configs, delegate per-group (`experiments/full/group_<name>/RESULT.json`), zero shared state, max concurrency ≤ CPU/GPU count, retry failed group at most once locally.
- **Exploration Budget Floor (`BUDGET_FLOOR.json`)**: `PASS` requires ≥ 2 technical routes (or 1 + explicit rejection evidence), 100% of `EXPERIMENT_MATRIX`, ≥ 3 seeds (lite ≥ 2), all failed runs logged, and `completion_justification` explaining any untried routes.
