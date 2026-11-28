---
name: experiment-execution
description: "Two-stage experiments (toy gate, then full dispatched to background so the foreground never blocks) for computational and theory+experiment verification. Covers the full-code smoke gate before dispatch and the local benchmark registry check that avoids re-downloading a dataset already on disk. Phase 6, 6b and 6c. Invoke for any computational or experimental verification, or when a long-running job must not stall the agent."
license: MIT
allowed-tools: "Read Write Edit Bash Grep Glob"
metadata:
  version: "1.8.1"
  type: support-skill
  role: experiment-runner
---

# Experiment Execution (SciForge-OSS — Toy + Full + Background Dispatch)

> **Core principle**: Never invest full compute in an unvalidated idea. Toy first, gate check, then full. And never block the foreground on a long-running job. This skill is domain-agnostic — it adapts to whatever the domain signature says.
>
> **Core principle**: Never invest full compute in an unvalidated idea. Toy first, gate check, then full. And never block the foreground on a long-running job.

## Quick Reference

- **Purpose**: Run toy experiments → gate check → dispatch full experiments to background
- **Input**: `FINAL_PROPOSAL.md` (selected idea), `domain-signature.json`, `METHOD_REGISTRY.md`
- **Output**: `EXPERIMENT_REPORT.md` (toy results) + `FULL_EXPERIMENT_DISPATCH.json` (background job metadata)
- **Key**: Two-stage (toy → full), async dispatch, domain-agnostic

## Use When

The pipeline reaches this skill when `verification_type` is NOT `theory-only`:
- `verification_type = computational` → run numerical experiments
- `verification_type = theory+experiment` → run src/data experiments
- `verification_type = theory-only` → **skip this skill entirely** (handled by Phase 6 alone)

Typical invocation from orchestrator:
- Phase 6b: `/experiment-execution` (toy experiment)
- Phase 6c: `/experiment-execution --full --background` (full experiment, dispatched)

## Job

Execute experiments in two stages with a gate between them:

1. **Toy experiment** — minimal-scale validation of the idea's core claim. Fast, cheap. Runs in foreground **if estimated ≤ 5 min**, otherwise dispatched to background (`toy_bg`). Goal: validate or kill the reasoning chain.
2. **Full experiment** — complete-scale execution. Runs in **background** (nohup/tmux/systemd). Goal: produce publishable results.

The non-negotiable goal: **the toy experiment must validate the idea's core reasoning chain before any full-scale compute is committed.**

## Architecture

```
FINAL_PROPOSAL.md (selected idea)
        │
        ▼
┌─────────────────────────────────────────────────────┐
│  STAGE 0: TOY DISPATCH DECISION                     │
│  • estimate toy wall-clock                          │
│  • ≤ 5 min → foreground (fast path)                 │
│  • > 5 min → background (toy_bg) — do NOT block     │
└──────────────────┬──────────────────────────────────┘
                   │
        ┌──────────┴──────────┐
        ▼                     ▼
┌──────────────────┐  ┌──────────────────────────────┐
│ STAGE 1a: TOY   │  │ STAGE 1b: TOY_BG (background)│
│  (foreground)   │  │  • Dispatch: nohup/tmux/sys  │
│  • Scope: 1-10% │  │  • Writes STATUS.json        │
│  • Timeout:5min │  │  • Gate read after completion│
│  • Goal: valid. │  │  • Goal: same as foreground  │
│  • Gate: PASS→2 │  │  • Gate: PASS→2 FAIL→BLOCKED │
│  • Gate:FAIL→BLK│  │  • Never block foreground    │
└────────┬─────────┘  └───────────────┬──────────────┘
         │ TOY_GATE: PASS              │ TOY_GATE: PASS
         ▼                             ▼
┌─────────────────────────────────────────────────────┐
│  STAGE 2: FULL EXPERIMENT (background, async)       │
│  • Scope: 100% scale                                │
│  • Dispatch: nohup / tmux / systemd                 │
│  • Goal: produce publishable results                │
│  • Monitoring: status file + log tailing            │
│  • Recovery: resume from checkpoint on failure      │
└──────────────────────────┬──────────────────────────┘
                           │ completion signal
                           ▼
                    EXPERIMENT_RESULTS/
```

## Configuration

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `stage` | enum | `toy` | `toy` or `full` |
| `background` | bool | `false` | If true, dispatch to background (mandatory for `full` stage) |
| `toy_bg_threshold` | int | `300` | Toy estimated wall-clock (sec) above which the toy is auto-dispatched to background as `toy_bg` (v2.1) |
| `toy_bg` | bool | `false` | Set true by the dispatch decision (Stage 0) when toy runs in background (v2.1) |
| `timeout_toy` | int | `300` | Toy experiment max seconds (hard cap, foreground path) |
| `timeout_full` | int | `86400` | Full experiment max seconds (24h default) |
| `scale_ratio` | float | `0.1` | Toy experiment scale (fraction of full) |
| `dispatch_method` | enum | `auto` | `nohup` / `tmux` / `systemd` / `auto` (auto-detect) |
| `checkpoint_interval` | int | `600` | Seconds between checkpoints for full experiment (and toy_bg if long) |
| `language` | enum | `python` | Primary execution language |
| `device` | enum | `auto` | v2.2: `auto` (auto-detect CPU/GPU/NPU — see Device Detection below), `cpu`, `cuda` (NVIDIA GPU), `mps` (Apple Silicon), `npu` (Ascend/Cambricon/etc.), `rocm` (AMD GPU). The experiment script MUST honor this — never hardcode `.cuda()`; use the detected device. |
| `fallback_device` | enum | `cpu` | v2.2: if the requested device is unavailable, fall back to this (default CPU) + log WARN. Do NOT BLOCK on a missing GPU — the toy may still run on CPU within the foreground budget. |

## Workflow

### Step 0: Determine Experiment Type

Read `FINAL_PROPOSAL.md` and `domain-signature.json` to determine:

1. **What needs to be validated?** — the idea's core claim (from FINAL_PROPOSAL.md)
2. **What is the minimal test?** — the smallest experiment that can validate or kill the core claim
3. **What scale is "toy"?** — typically 1-10% of full (subset of data, fewer epochs, coarser mesh, smaller sample)
4. **What is the full experiment?** — complete-scale validation
5. **What does the discipline count as enough? (v6.0)** — read `evidence_norm_profile.sample_size_norm` from `domain-signature.json`: seed counts / run counts / scale of the FULL matrix must reach the discipline's published norm (toy may run smaller — it is a direction verdict, not paper evidence). A shortfall must be justified item-by-item in BUDGET_FLOOR's `completion_justification`; unknown norm → default ≥3 seeds / ≥2 scales / baseline+ablation (method-registry §3.5 minimums)

### Pre-Flight Setup (Steps 0p / 0d / 0a)

Run proxy detection, async dataset staging (`nohup`), and compute device detection (CPU/GPU/NPU) before Step 1. Full commands and local benchmark registry rules: [references/execution-templates.md](references/execution-templates.md#pre-flight-environment-steps-0p--0d--0a).

### Step 1: Design Toy Experiment

Write a self-contained Python script that tests the core claim at minimal scale:

**Design rules:**
1. **One core claim, one test** — do not bundle multiple hypotheses
2. **Synthetic data OK** — if real data is unavailable at toy scale, generate synthetic data that matches the expected distribution
3. **Known-answer test preferred** — if the method has known properties, test those first
4. **Deterministic** — fix random seed (`np.random.seed(42)`)
5. **Fast** — must complete within `timeout_toy` seconds
6. **Structured output** — write results to `experiments/toy/RESULT.json`

**Domain-adaptive toy design** (driven by `domain-signature.json`):

| evidence_type | Toy experiment pattern | Example |
|--------------|----------------------|---------|
| `derivational` | Numerical check of symbolic result | SymPy result vs numpy numerical evaluation |
| `correlational` | Regression on 10% sample, check sign + significance | OLS on subset, verify coefficient direction |
| `causal_inference` | DiD/IV on synthetic data with known treatment effect | Generate data with known ATE, recover it |
| `experimental` | Power analysis + effect size on pilot sample | Compute required N, check if effect > MDE |
| `simulational` | Coarse mesh / reduced resolution simulation | PDE on 10x10 grid vs expected analytical solution |
| `interpretive` | Argument coherence check on 3 key claims | Verify logical consistency of core argument |

### Step 2: Execute Toy Experiment (Foreground)

```
Step 2a: Create experiment directory
         → experiments/toy/session_{timestamp}/

Step 2b: Write experiment script
         → src/experiments/toy/session_{timestamp}/toy_experiment.py

Step 2c: Execute with timeout
         → subprocess.run(timeout=timeout_toy)

**P5 Dry-Run early stopping (v3.1)**: toy execution should first dry-run on a 1%-5% subset / 3-5min hard cap; three early-stop types trigger automatically and feed back into the idea-revision loop, avoiding waste of full-scale compute:

| Early-stop reason | Trigger | Feedback action |
|----------|----------|----------|
| `UNCAUGHT_EXCEPTION` | script throws an exception (import/syntax/runtime) | loop back to Phase 6b to fix the code (1 retry) |
| `LOSS_EXPLOSION` | output contains NaN/Inf or metric absolute value > threshold | loop back to Phase 6 to check derivation assumptions (reformulate) |
| `BELOW_BASELINE` | metric > 1.5× baseline | loop back to Phase 2 to regenerate the idea (bounded 2 rounds) |
| `DRY_RUN_TIMEOUT` | exceeds the hard cap | reduce scale and retry once; still timeout → toy gate BLOCKED |

All early-stop decisions are mechanical (no LLM cost); only a `PASS` dry-run proceeds to the normal RESULT.json gating flow.

Step 2d: Capture output
         → stdout, stderr, return code, RESULT.json

Step 2e: Evaluate against success criteria
         → PASS / FAIL / INCONCLUSIVE
```

**Output schema** (`RESULT.json`):

```json
{
  "experiment_id": "toy_20260730_120000",
  "stage": "toy",
  "status": "PASS | FAIL | INCONCLUSIVE | TIMEOUT | ERROR",
  "core_claim_tested": "[one sentence]",
  "success_criteria": "[what was tested]",
  "result_summary": {
    "primary_metric": {
      "metric_name": "[name]",
      "metric_value": 0.85,
      "threshold": ">= 0.7",
      "passed": true
    },
    "secondary_metrics": [
      { "metric_name": "[e.g. parallel_trends_p_value]", "metric_value": 0.34, "threshold": "> 0.05", "passed": true },
      { "metric_name": "[e.g. coefficient_sign]", "metric_value": "negative", "threshold": "== expected_sign", "passed": true }
    ]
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

`core_claim_validated` (bool) and `seeds_used` (int) are **mandatory**:
the auto-pipeline Phase 6b toy gate reads both (PASS requires
`core_claim_validated: true`; multi-seed reproducibility claims are
checked against `seeds_used`). Omitting either degrades the gate to
INCONCLUSIVE.

**Gate logic** (`gate_logic` field) — how multiple metrics combine into the PASS/FAIL verdict:
- `all_metrics_pass` (default): every metric's `passed` must be true. Use for problems where all criteria are load-bearing (e.g., causal inference needs correct sign AND magnitude AND parallel-trends).
- `primary_only`: only `primary_metric.passed` decides; secondary metrics are informational. Use when secondary checks are diagnostic but not gating.
- `majority_pass`: PASS if >50% of all metrics pass. Use for exploratory toys where no single metric is decisive.

**For causal_inference toys specifically** (per `discipline-writing.md` §0): `primary_metric` = recovered ATE/coefficient magnitude vs known effect; `secondary_metrics` MUST include coefficient sign and parallel-trends p-value — all three load-bearing, so `gate_logic: all_metrics_pass`.

### Step 3: Toy Gate (Decision Point — v5.0 KILL-or-PIVOT stopping protocol)

| RESULT.status | Action |
|---------------|--------|
| `PASS` | Proceed to full experiment design (Step 4) |
| `FAIL` | **Enter the KILL-or-PIVOT decision** (see below) — no longer uniformly kill the idea |
| `INCONCLUSIVE` | Redesign toy experiment (bounded 1 retry). If still inconclusive → `BLOCKED`. |
| `TIMEOUT` | Reduce scale_ratio, retry once. If still timeout → `BLOCKED`. |
| `ERROR` | Diagnose error, fix script, retry once. If still error → `BLOCKED`. |

**Hard rule**: A FAIL toy experiment **must not** proceed to full experiment — this is the life-or-death verdict on the idea, preventing compute waste on dead ends.

**Zero-to-one stopping protocol (KILL-or-PIVOT) — solves "zero-to-one never knows when to stop"**:

Incremental papers have marginal-gain signals to stop on; zero-to-one does not — it must rely on **pivot on falsification**. FAIL trigger conditions (both must hold simultaneously, to prevent false kills):
1. The negative result is **significant** (core metric below baseline and the difference > noise level)
2. The negative result is **reproducible** (same direction under ≥2 random seeds, or a single toy re-run still FAILs)

Once triggered, enter the decision (written to the `kill_or_pivot` field of `EXPERIMENT_REPORT.md`):

| Decision | Applies when | Action |
|------|------|------|
| **PIVOT** | problem is valuable, current method path falsified | keep the problem and RQ, redesign with a different method/component → loop back to Phase 5 (method-registry re-registration) → re-run the toy. **PIVOT budget ≤2**; over budget forces KILL |
| **KILL** | core hypothesis falsified with no viable alternative path, or PIVOT budget exhausted | invoke `/kill-argument` to write the kill argument → `BLOCKED, reason: core_hypothesis_falsified` → loop back to Phase 2 to change the idea |

**Forbidden behaviors**:
- "Keep tuning to force-rescue" is forbidden — when the toy has already falsified the core direction, tuning is stalling, not PIVOT
- Repackaging negative toy results as "honest findings" to keep going is forbidden (negative-result discipline: see result-to-claim)

**Failure → lesson (v1.4.0, experience replay)**: every FAIL / TIMEOUT / ERROR and every KILL-or-PIVOT decision is recorded with root cause + fix into the run's `LESSONS.json` (`failed_experiments` / `code_errors` / `idea_rollbacks`) per [`experience-replay-contract.md`](../../shared-references/experience-replay-contract.md), so the next run avoids the same configuration (`avoid` fields are hard exclusions at Phase 6b). The failure is thus *useful* (reusable judgment) without ever becoming a paper contribution.
- PIVOT must change the **method** (method-registry re-registration, hash re-lock), not the hyperparameters

### Step 4: Design Full Experiment

If toy gate passed, design the full-scale experiment:

1. **Scale up** from toy to full (full dataset, full epochs, full resolution)
2. **Add rigor** — proper controls, ablation, robustness checks
3. **Add checkpointing** — save intermediate results every `checkpoint_interval` seconds
4. **Add monitoring** — periodic status updates to `experiments/full/STATUS.json`
5. **Expose a 1-step cap flag** (`--max-steps`/`--max-epochs`/`--steps`) — Step 5.0's smoke gate REQUIRES slicing the full script to 1 step; a full script with no step-cap flag is itself a design defect. Add the flag here, retroactively enforced at Step 5.0.
6. **Execute per the pre-registered evaluation protocol (v5.2 — fair evaluation)**: read `.sciforge/verdicts/EVALUATION_PROTOCOL.json` (method-registry §3.6 pre-registration) and obey the four-part contract throughout — metrics must not be added/removed, baseline conditions aligned item by item (same split / same preprocessing / same compute budget / same tuning effort), all baselines re-run in this environment (citing others' numbers is forbidden), report across all seeds and the full grid. Any deviation → mark `protocol_violation: <which clause>` in RESULT.json, and that result set must not serve as comparison evidence (`/result-to-claim` will block it). **Post-hoc "optimizing" the evaluation is forbidden** — wanting to change metrics/baseline conditions after seeing results = changing the method = loop back to Phase 5 and redo hash-lock

### Step 5: Dispatch Full Experiment to Background

**The full-experiment dispatch sequence is FIXED and top-to-bottom — the agent MUST execute Step 5.00 (security gate) → Step 5.00b (integrity monitor + pre-registration) → Step 5.0 (smoke) → Step 5.1 (method select) → Step 5.2 (dispatch) → Step 6 (return) in this exact order. Dispatching a full experiment WITHOUT first running Step 5.00, Step 5.00b and Step 5.0 is a contract violation — the agent must NEVER skip the security gate, the integrity monitor or the smoke gate because it's "only a static scan" / "only a 1-step slice".**

1. **Step 5.00 — Security Gate** (v5.3, MANDATORY — see below; verdict recorded in `FULL_EXPERIMENT_DISPATCH.json` as `security_gate`)
2. **Step 5.00b — Integrity Monitor + Pre-registration Mini-paper** (v1.7.1 AAR fusion, MANDATORY — see below; verdict recorded as `integrity_gate`, mini-paper frozen at `methods/PRE_REGISTRATION.md`)
3. **Step 5.0 — Full-Code Smoke Gate** (v3.2, MANDATORY — see below; produces `.SMOKE.json`)
4. **Step 5.1 — Dispatch Method Selection** (tmux → nohup → systemd)
5. **Step 5.2 — Execute Dispatch** (writes `FULL_EXPERIMENT_DISPATCH.json`)
5. **Step 6 — Return to Orchestrator** (immediate, do not wait)

> **v3.2 hard-wiring note (the runtime bug this fixes)**: in the prior structure, Step 5.0 was a **buried subsection** between Step 5 (dispatch) and Step 5.1 (method) — the agent read the numbered Step 4→5→6 chain and **silently skipped 5.0** because it was not in the explicit execution list. The Q-SGD-BS-GAP test run confirmed this: `experiments/full/` has `FULL_EXPERIMENT_DISPATCH.json` + `STATUS.json` (state=DONE, 184s) but **NO `.SMOKE.json`** — the full experiment ran successfully by luck (the script happened to work), but the smoke gate that v3.2 mandates to catch a 6-hour-late crash never executed. This is the same buried-subsection bug class as the auto-review-loop B.2 fix. The `.SMOKE.json` file is the load-bearing evidence — a full dispatch that completes without first writing `.SMOKE.json` is invalid regardless of whether the experiment ultimately succeeded.

**Background dispatch is MANDATORY for full experiments.** The agent must NOT wait in the foreground for long-running jobs.

**v5.0 background dispatch threshold rules (prevent agent timeouts)**:

| Condition (any one forces background) | Action |
|---------------------------|------|
| Estimated runtime > 15 min | background dispatch (tmux/nohup/systemd), main agent returns immediately |
| Experiment groups ≥ 5 (counting baselines/ablations/hyperparameter combos together) | background dispatch + subagent delegation (see below) |
| Dataset must be downloaded and > 1GB | Step 0d async download + background experiment |
| Estimated ≤ 15 min and experiment groups < 5 | foreground allowed, but foreground hard cap 15 min; on timeout auto-convert to background |

**Heartbeat and status (mandatory for background tasks)**: background scripts must write `STATUS.json` every 60 seconds (state/progress/eta/last_error) — the main agent judges liveness by polling STATUS.json and **must not block-wait in the foreground**; if STATUS.json is not updated for more than 5 minutes the task is considered dead, triggering the Recovery Protocol. The estimated completion time is written to `estimated_completion` in `FULL_EXPERIMENT_DISPATCH.json`; the main agent sets its polling interval accordingly (estimated <1h → poll every 5 min; 1-6h → every 30 min; >6h → every 2 hours).

### Subagent Delegation Protocol (v5.0 — timeout prevention + parallel speedup)

The main agent is an **orchestrator**, not an executor. When the following conditions hold, it **must** delegate to subagents (the host agent's `task` tool); the main agent only orchestrates and aggregates:

| Delegation scenario | Delegated work | Main agent keeps |
|---------|---------|--------------|
| Independent experiment groups ≥3 (baselines/ablations/hyperparameters each independent) | one subagent per group running in parallel (each in its own directory `experiments/full/group_<name>/`) | summary aggregation + writing EXPERIMENT_REPORT.md |
| Parameter sweep ≥6 configurations | shard by configuration (2-3 configurations per subagent) | merging sweep results into a table |
| Data preprocessing separable from training | one preprocessing subagent runs first, training follows | dependency orchestration |

**Delegation discipline**:
1. Every subagent task instruction must be self-contained: data paths, script paths, output directory, completion criteria — subagents share **zero shared state** and exchange only through the filesystem
2. Subagent artifacts uniformly go to `experiments/full/group_<name>/RESULT.json` (same schema as STATUS.json) — when aggregating, the main agent reads RESULT.json only, never subagent process logs
3. A group whose delegation failed → the main agent re-runs that group locally (bounded 1 time); if it fails again → mark the group `failed` and list it truthfully in the aggregation report — **never fabricate**
4. Subagent count cap = number of CPU cores (GPU experiments = number of GPUs), preventing resource contention from slowing things down

### Pre-Dispatch Gates & Background Dispatch (Steps 5.00 / 5.00b / 5.0 / 5.1)

Before detaching full experiments, run cleanly in order: Step 5.00 (Security Gate via [dynamic-sandbox](../../meta-skills/dynamic-sandbox/SKILL.md)), Step 5.00b (Integrity Monitor + pre-registration `MINI_PAPER.md` hashed into `INTEGRITY.json`), Step 5.0 (Full-Code Smoke Gate + [leakage-audit](../leakage-audit/SKILL.md) / [logic-verification](../logic-verification/SKILL.md) structural check + `.sciforge/verdicts/SMOKE_RESULT.json`), and Step 5.1 (`nohup`/`screen`/`tmux` detached dispatch). Full gate criteria and dispatch templates: [references/execution-templates.md](references/execution-templates.md#pre-dispatch-gates--background-dispatch-500--500b--50--51).

### Step 6: Return to Orchestrator

After dispatching the full experiment to background, the skill returns control to the orchestrator immediately. The orchestrator proceeds with other pipeline phases (writing, review, etc.) while the experiment runs.

**Exploration budget floor (v5.1 — Exploration Budget Floor, from CRUX shadow-evaluation failure mode #4)**:

**Background** (arXiv:2607.27191): of a $3000 API budget, both main runs used only about 40%; the exploration phase was squeezed into a mere few hours; after its self-review rejected the draft again, with ~7 hours left before the deadline, the agent **proactively declared "I'm done writing"** — "having budget but not knowing how to spend it". More resources do not guarantee better research, but **declaring completion while the minimum exploration budget is unspent** is a clear judgment defect.

**Completion criteria (the `budget_floor` field of the Return payload; verdict=PASS is forbidden if any item is missing)**:

| Check item | Floor | Notes |
|--------|------|------|
| **Technical-route exploration** | ≥2 independent technical routes actually attempted (not just literature survey), or 1 route + explicit route-rejection evidence | "Abandoning the most ambitious goal within the first dozen hours and making no strategic-level adjustment afterward" is the CRUX death mode; at least one alternative route must have been tried, or rejection evidence held |
| **Mandatory experiment matrix completion** | group completion rate of the method-registry §3.5 matrix ≥100% (lite tier uses its reduced scope) | a matrix missing groups = incomplete, not "optional and skipped" |
| **Seed/replication budget consumed** | robustness-group seeds ≥3 (lite ≥2) all finished | partial seed counts must not produce mean±std conclusions |
| **Failed-experiment records** | all failed/negative runs recorded (RESULT.json `failed` entries + reasons), nothing concealed | the CRUX log audit found no whitewashing — keep this strength; failures must leave a trace |
| **Remaining budget/time declaration** | the Return payload explicitly declares remaining compute/time budget and "whether any viable route remains untried" | the agent must proactively answer "are there untried paths" — answering "yes" without trying them → completion may not be declared |

**Hard rules**:
1. When `budget_floor.satisfied = false`, the Return payload verdict must not be `PASS` — only `IN_PROGRESS` (continue exploring) or `BLOCKED` (resource/direction constrained, with reasons)
2. **"I'm done writing" requires justification**: declaring completion (at any stage) must attach `completion_justification`: list of attempted routes + status of each route (success / rejected + evidence) + list of remaining untried routes (must be empty, or explain item by item why not tried)
3. This field is read and re-verified by `/auto-review-loop` at each round's Phase A — if completion_justification's "untried routes" is non-empty while the agent has stopped exploring → the review concern is forced to the `experiment_redesign` class (triggering the anti-reduction protocol's substantive response)

**Persistence (v5.3)**: the budget-floor evaluation is ALSO written to `.sciforge/verdicts/BUDGET_FLOOR.json` (machine-readable verdict per [`schemas/BUDGET_FLOOR.schema.json`](../../shared-references/schemas/BUDGET_FLOOR.schema.json): `verdict` PASS/IN_PROGRESS/BLOCKED + `budget_floor.satisfied` + the five checks + `completion_justification` when declaring done). The Return payload carries the same content; the orchestrator's Phase 6c gate reads the verdict file (payload as fallback). Never silent-skip: an unevaluated floor is written as `IN_PROGRESS`, not omitted.

**Return payload:**

```json
{
  "verdict": "PASS",
  "toy_experiment": {
    "status": "PASS",
    "core_claim_validated": true,
    "toy_result_file": "experiments/toy/session_*/RESULT.json"
  },
  "full_experiment": {
    "status": "DISPATCHED",
    "dispatch_file": "experiments/full/FULL_EXPERIMENT_DISPATCH.json",
    "estimated_completion": "ISO-8601 or 'unknown'",
    "monitor_command": "cat experiments/full/STATUS.json"
  },
  "pipeline_continuation": "PROCEED — full experiment running in background, pipeline may continue with Phase 7+"
}
```

## Monitoring, Recovery & Domain Templates

See [references/execution-templates.md](references/execution-templates.md#monitoring--recovery) for `STATUS.json` schema, recovery protocol, and domain-adaptive experiment templates.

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

## Boundaries

- **Toy experiment is MANDATORY for non-theory-only problems.** Never skip toy and go straight to full.
- **Toy dispatch decision is load-bearing (v2.1).** Estimate toy wall-clock BEFORE running. If estimated > `toy_bg_threshold` (default 300s), dispatch the toy to background as `toy_bg` — do NOT block the foreground. The toy gate verdict is read from `RESULT.json` after `toy_bg` completes, at the appropriate downstream gate (never busy-wait). The same gate semantics (PASS→full, FAIL→kill idea) apply whether toy ran foreground or background.
- **Full experiment MUST run in background.** The agent must not wait in the foreground.
- **FAIL toy = kill the idea.** Do not rationalize, do not retry with a different toy test (except the bounded 1 retry for INCONCLUSIVE/TIMEOUT/ERROR). This holds for both foreground toy and `toy_bg`.
- **Domain-agnostic by design.** The experiment template is selected by evidence_type, not by discipline label.
- **One core claim, one toy test.** Do not bundle multiple hypotheses into the toy experiment.
- **The experiment script is written by the agent, not pre-coded.** This is dynamic-tooling-style: the agent writes the script, tests it, and runs it.
- **Background dispatch is non-negotiable.** If no background method is available (no tmux, no nohup, no systemd), BOTH the full experiment AND a `toy_bg` are BLOCKED — the agent does NOT wait in foreground. A foreground toy (≤ threshold) may still run if the dispatch stack is unavailable, since it stays within the 5-min foreground budget.
- **STATUS.json polling feeds Phase 10.** Both `toy_bg` and full background jobs write `STATUS.json`. The orchestrator does NOT poll; it reads `STATUS.json` once at Phase 10 (`/result-to-claim`). If a background job is still `running`, use whatever completed results exist (foreground toy, or partial) + note "experiment pending". This is the single integration seam between background experiments and the claim gate.

## Output Protocols
> **v5.2 verdict artifact location**: all machine-readable verdict/hash/audit JSON produced by this skill goes into `.sciforge/verdicts/` (for filenames see the artifact directory structure in [`output-protocol.md`](../../shared-references/output-protocol.md); narrative reports stay in their original stage directory).


> Follow the shared output protocol for all output files (versioned writes, MANIFEST logging, output language):
> - **[Output Protocol](../../shared-references/output-protocol.md)** — merged single source of truth

## See Also

- [`../../orchestrator/auto-pipeline/SKILL.md`](../../orchestrator/auto-pipeline/SKILL.md) — orchestrator that invokes this skill at Phase 6b/6c
- [`../../meta-skills/dynamic-sandbox/SKILL.md`](../../meta-skills/dynamic-sandbox/SKILL.md) — co-skill on 6b/6c (also 6a); used for toy experiment code execution
- [`../../meta-skills/dynamic-tooling/SKILL.md`](../../meta-skills/dynamic-tooling/SKILL.md) — co-skill on 6b/6c; used when experiment needs custom tools — authored tools land under `src/` (or `experiments/`), never `tools/`
- [`../../shared-references/engineering-grounding-contract.md`](../../shared-references/engineering-grounding-contract.md) — EG axis informs experiment scope
- [`../../shared-references/domain-adaptive-pipeline.md`](../../shared-references/domain-adaptive-pipeline.md) — evidence_type drives experiment template
- [`../experiment-ladder/SKILL.md`](../experiment-ladder/SKILL.md) — v1.7: subset→full ladder + 3-state Critic companion (writes S2_LADDER.json, gated at 6c)
- [`../../shared-references/s2-protocol.md`](../../shared-references/s2-protocol.md) — v1.7: ScientistTwo parity protocol (ladder/ablation/rebuttal)
