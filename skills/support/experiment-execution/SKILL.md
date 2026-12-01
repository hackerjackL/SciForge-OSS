---
name: experiment-execution
description: "Two-stage experiments (toy gate, then full dispatched to background so the foreground never blocks) for computational and theory+experiment verification. Covers the full-code smoke gate before dispatch and the local benchmark registry check that avoids re-downloading a dataset already on disk. Phase 6, 6b and 6c. Invoke for any computational or experimental verification, or when a long-running job must not stall the agent."
license: MIT
compatibility: "Any Agent Skills host; Python >= 3.10 + scientific stack; optional GPU (CUDA/MPS/ROCm/NPU) and sandbox-exec/bwrap."
allowed-tools: "Read Write Edit Bash Grep Glob"
metadata:
  version: "1.8.1"
  type: support-skill
  role: experiment-runner
---

# Experiment Execution (SciForge-OSS — Toy + Full + Background Dispatch)

## Quick Reference

- **Purpose**: validate core claims at toy scale (Phase 6b) before committing full matrix compute asynchronously in background (Phase 6c).
- **Inputs**: `refine-logs/FINAL_PROPOSAL.md`, `domain-signature.json`, `methods/METHOD_REGISTRY.md`, `.sciforge/verdicts/EVALUATION_PROTOCOL.json`.
- **Outputs**: `experiments/toy/RESULT.json`, `EXPERIMENT_REPORT.md`, `experiments/full/FULL_EXPERIMENT_DISPATCH.json`, `STATUS.json`, `.SMOKE.json`, `.sciforge/verdicts/BUDGET_FLOOR.json`.
- **Templates, Matrix Rules & Pre-Flight**: see [`references/dispatch-and-matrix-guide.md`](references/dispatch-and-matrix-guide.md) and [`references/execution-templates.md`](references/execution-templates.md).

## Use When & Job

Use when `verification_type` is `computational` or `theory+experiment` (`theory-only` skips this skill). Never invest full compute in an unvalidated idea, and never block the foreground on runs > 5 minutes. Co-loads `/dynamic-sandbox`, `/dynamic-tooling` (authored modules go strictly in `src/` or `experiments/`, never `tools/`), and `/experiment-ladder` (`S2_LADDER.json`).

## Configuration

| Parameter | Default | Rule |
|---|---|---|
| `stage` / `background` | `toy` / `false` | `full` always runs in background (`tmux` → `nohup` → `systemd`) |
| `toy_bg_threshold` / `timeout_toy` | `300` / `300` | Toys estimated > 300s auto-dispatch as `toy_bg` |
| `timeout_full` / `checkpoint_interval` | `86400` / `600` | Full runs checkpoint & refresh `STATUS.json` every 60s |
| `scale_ratio` / `device` | `0.1` / `auto` | Auto-detect CPU/CUDA/MPS/NPU/ROCm; missing GPU warns and falls back to CPU |

## Workflow

1. **Step 0 & Pre-Flight**: read `FINAL_PROPOSAL.md` + `domain-signature.json` (`sample_size_norm`, default ≥ 3 seeds, ≥ 2 scales, baseline + ablation); detect proxy, stage datasets asynchronously, and detect compute device (`scripts/detect_device.py`). Check prior `LESSONS.json` `avoid` exclusions.
2. **Steps 1–2 — Toy Experiment (`src/experiments/toy/` → `experiments/toy/RESULT.json`)**:
   - Test one core claim deterministically (`scale_ratio ~ 0.1`), starting with a 1–5% dry-run cap (`UNCAUGHT_EXCEPTION` / `LOSS_EXPLOSION` / `BELOW_BASELINE` / `DRY_RUN_TIMEOUT`).
   - Emit mandatory `core_claim_validated` (bool), `seeds_used` (int), and `gate_logic` (`all_metrics_pass` mandatory for `causal_inference`). See [`references/dispatch-and-matrix-guide.md`](references/dispatch-and-matrix-guide.md) for schema and domain templates.
3. **Step 3 — Toy Gate (`KILL-or-PIVOT`)**:
   - `PASS` → proceed to Step 4; `INCONCLUSIVE`/`TIMEOUT`/`ERROR` → bounded 1 retry, else `BLOCKED`.
   - `FAIL` (significant & reproducible across ≥ 2 seeds): **PIVOT** to Phase 5 method re-registration (budget ≤ 2) OR **KILL** via `/kill-argument` → Phase 2. Record failure in `LESSONS.json`.
4. **Step 4 — Design Full Matrix**: scale to 100%, add `--max-steps`/`--max-epochs` 1-step smoke flag, obey `.sciforge/verdicts/EVALUATION_PROTOCOL.json` (aligned splits/preprocessing/compute/tuning across all baselines; violations marked `protocol_violation`), and follow `/experiment-ladder` (`S2_LADDER.json`) subset→full discipline.
5. **Step 5 — Mandatory Pre-Dispatch Sequence (`5.00 → 5.00b → 5.0 → 5.1 → 5.2`)**:
   - **5.00 Security Gate**: scan scripts via `scripts/security_scan.py` (`/dynamic-sandbox`).
   - **5.00b Integrity & Pre-Registration**: run `integrity_monitor`, freeze `methods/PRE_REGISTRATION.md`, record `INTEGRITY.json`.
   - **5.0 Full-Code Smoke Gate**: execute 1-step slice and write `.SMOKE.json` / `SMOKE_RESULT.json`.
   - **5.1–5.2 Background Dispatch & Sharding**: detach via `tmux`/`nohup`/`systemd`, shard ≥ 3 independent groups or ≥ 6 configs across subagents (artifacts in `experiments/full/group_<name>/RESULT.json`), write `FULL_EXPERIMENT_DISPATCH.json`, and return immediately.
6. **Step 6 — Budget Floor & Return**: write `.sciforge/verdicts/BUDGET_FLOOR.json` (`≥ 2` technical routes or explicit rejection, 100% matrix, `≥ 3` seeds [lite `≥ 2`], all failures logged, explicit `completion_justification`). Return `IN_PROGRESS` if `budget_floor.satisfied` is false.

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only security_scan,dep_gate,smoke_gate,s2_ladder
python3 scripts/validate_verdicts.py <workspace>/.sciforge/verdicts/
```

- Verdict artifact(s) this skill must leave schema-valid: `EXPERIMENT_MATRIX.json`, `EVALUATION_PROTOCOL.json`, `BUDGET_FLOOR.json`.
- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## Output Protocols & Boundaries

- Machine verdicts live in `.sciforge/verdicts/` ([`output-protocol.md`](../../shared-references/output-protocol.md)).
- Never skip toy validation; never run full experiments or `toy_bg` in the foreground (if dispatch stack is unavailable, emit `BLOCKED`); read `STATUS.json` at Phase 10 without busy-waiting.

## See Also

- [`references/dispatch-and-matrix-guide.md`](references/dispatch-and-matrix-guide.md) — toy/full schemas, KILL-or-PIVOT, sharding & `BUDGET_FLOOR` details
- [`references/execution-templates.md`](references/execution-templates.md) — pre-flight setup, monitoring/recovery & domain templates
- [`../experiment-ladder/SKILL.md`](../experiment-ladder/SKILL.md) — subset→full-set Critic & multi-seed statistical gate (`S2_LADDER.json`)
- [`../../meta-skills/dynamic-sandbox/SKILL.md`](../../meta-skills/dynamic-sandbox/SKILL.md) & [`../../meta-skills/dynamic-tooling/SKILL.md`](../../meta-skills/dynamic-tooling/SKILL.md) — co-skills at 6b/6c
