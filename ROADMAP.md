# SciForge-OSS Roadmap & Current Architecture State

> **Single source of truth** for what is currently implemented vs. planned on top of the 26-node DAG runtime (`kernel/config/phasegraph.json`). Legacy design notes (`docs/ARCHITECTURE_ANALYSIS.md`, `OPTIMIZATION_ANALYSIS.md`, `docs/DEEPMIND_FUSION.md`) are preserved as historical records.

## Implemented Baseline (v1.8.1 + Upgrade Wave)

| Area | Implemented Capability | Primary Files |
|---|---|---|
| Standard Skills Compliance | Zero-warning agentskills.io & `portable-md` export across all 28 sub-skills + root skill; hard `<= 500` line body enforcement with progressive `references/*.md` disclosure; `allowed-tools` declarations on side-effect skills | `scripts/skills_tool.py`, `skills/**/SKILL.md` |
| Kernel Orchestration & Integrity | 26-node DAG state machine, hash-chained `events.ndjson`, HITL approval checkpoints, `skills_pack.stage()` at `Kernel.start()` and `skills_pack.verify()` fail-closed enforcement in `Kernel.step()` | `kernel/sciforge/pipeline.py`, `kernel/sciforge/skills_pack.py` |
| DeepMind-Inspired Evolver & Review | PUCT tree search (`evolve.py`), pairwise Elo tournament with token-Jaccard `proximity_dedup` (`tournament_review`), and heterogeneous panel disclosure/readiness gating | `kernel/sciforge/evolve.py`, `kernel/sciforge/review.py`, `scripts/submission_ready.py` |
| Formal & Scientific Gates | Multi-backend formal verifier (`sympy` / optional `z3` / optional `lean`), 3-fidelity claim anchors, leakage & logic audits, Layer-3 citation degradation disclosure & tier impact | `scripts/verifiers/formal_verifier.py`, `scripts/submission_ready.py` |
| Experience & Benchmark Harnesses | Vector lesson index + verified facts + curated flywheel JSONL exporter (`export_flywheel_cases`), ScientistTwo `bench/s2demo/`, and multi-domain end-to-end `bench/run_regression.py` | `kernel/sciforge/memory.py`, `bench/run_regression.py` |

## Near-Term Roadmap (v1.9+)

1. **External LLM Live-Eval Harness**: Run `bench/regression_suite.json` against live heterogeneous multi-provider endpoints (`review` / `reasoning` / `adjudication`) with cost-normalized Elo tracking across revisions.
2. **Optional Lean 4 / Z3 Theorem Bank**: Expand `scripts/verifiers/formal_verifier.py` test corpus with Lean 4 Lake project templates and SMT-LIB interval bounds once provers are installed in CI images.
3. **Self-Evolution Extensions Promotion**: Promote validated `.sciforge/skill-extensions/` patches into versioned candidate PRs via offline regression gating before merging back into `skills/`.
