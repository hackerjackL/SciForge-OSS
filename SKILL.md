---
name: sciforge-oss
description: "Discipline-agnostic AI Scientist skill suite (26-node DAG, 28 modular Agent Skills, 54 verifiable contracts/references) with an optional Python stdlib runtime kernel and RSI evolution loop. Covers literature retrieval with multi-layer anti-hallucination citation verification, MCTS idea discovery, falsification, method hash-locking, sandboxed experiments, logic/leakage audits, Nature-grade figures, and elsarticle LaTeX compilation. Use when running end-to-end autonomous scientific research or invoking any individual research audit/writing skill."
license: MIT
compatibility: "Any Agent Skills (agentskills.io) or Markdown-capable host (Claude Code, Codex, Antigravity, DeepSeek harness, Cursor, OpenClaw); optional Python >= 3.10 stdlib runtime kernel."
metadata:
  version: "1.8.1"
  type: skill-package
  role: ai-scientist-framework
  entry: skills/orchestrator/auto-pipeline/SKILL.md
  tags: "ai-scientist, research, latex, open-science, discipline-agnostic, runtime-kernel, rsi, auto-research"
---

# SciForge — AI for Scientist Anything

> **A Skill-driven universal research runtime**: Skill Library (pure Markdown) + Runtime Kernel (`kernel/`, code-enforced control) + RSI evolution layer.
> The skills keep the original spirit — no IDE-specific syntax, any Markdown-capable agent (Claude Code, Codex, Antigravity, DeepSeek harness, Cursor, OpenClaw…) consumes them directly via `/auto-pipeline`. The kernel is the optional control plane that makes gate-skipping impossible, crash-recovery automatic, cost real, and the skill library self-improving. See [README](README.md) "Runtime kernel" + "RSI" sections and `EVOLUTION_PLAN.md`.
>
> **Scope (honest)**: the *method* is domain-agnostic; the *capability envelope* is **code-runnable science** — anything executable as code/data/literature on a machine or GPU cluster (numerical/symbolic sim, ML/stats, causal inference, web-search-augmented humanities). Domains whose core evidence needs proprietary/GUI-bound solvers (commercial CFD, COMSOL, optical bench software) or wet-lab hardware are out of scope **unless** reducible to a scriptable pipeline. See README "Scope & capability boundary".

## Package Structure

| Type | Count | Description |
|------|------|------|
| **Orchestrator** | 1 | `/auto-pipeline` — single entry point, 26-node DAG research loop (Engineering Grounding at Phase 2.5b) |
| **Meta-Skills** | 8 | general meta-skills: idea-discovery, universal-retrieval, unified-plotting, dynamic-sandbox, dynamic-tooling, domain-learner, domain-signature, novelty-check |
| **Support Skills** | 19 | support skills: **intake-triage**, paper-writing, paper-compile, quality-gate, auto-review-loop, theory-derivation, **experiment-execution**, **experiment-ladder**, **ablation-planner**, logic-verification, result-to-claim, leakage-audit, citation-audit, invariant-check, kill-argument, method-registry, adversarial-falsification, publishability-score, **rebuttal** |
| **Shared References** | 54 | shared config: skill-config, assurance-contract, effort-contract, color-themes, venue-profiles, **engineering-grounding-contract**, **s2-protocol** (ScientistTwo parity), etc. |
| **Runtime Kernel** | 25 modules + s2 (9) | `kernel/sciforge/`: pipeline (state machine) · state (events+RUNSTATE) · gates · approvals · execution · providers · review · evolve + evolve_cli (PUCT/MAP-Elites) · propose · rep · sanitize · skills_pack · litcache · limiter · proxy · memory · golden · daemon · bundle · cli · ledger · sota · sources · **s2/** (ladder · ideas · ablation · reviewloop · calibration · audit — ScientistTwo parity); configs in `kernel/config/` |

## Included Sub-Skills

### Orchestrator
- `/auto-pipeline` — single-question 26-node DAG research loop (sole entry point; Engineering Grounding at Phase 2.5b)

### Meta-Skills
- `/idea-discovery` — MCTS-enhanced research idea generation
- `/universal-retrieval` — literature retrieval + multi-layer anti-hallucination citation verification (arXiv + CrossRef mandatory; Semantic Scholar Layer 3 when reachable, degraded mode disclosed)
- `/unified-plotting` — publication-grade figure rendering (dopamine palette, CVD-verified)
- `/dynamic-sandbox` — lightweight numerical verification sandbox (Python/NumPy); DAG co-skill at 6a/6b/6c
- `/dynamic-tooling` — dynamic tool authoring; DAG co-skill at 6b/6c — authored tools land under `src/` (or `experiments/`), never `tools/`
- `/domain-learner` — auto-learn domain properties from the literature
- `/domain-signature` — domain signature tagging
- `/novelty-check` — novelty detection

### Support Skills
- `/intake-triage` — flexible user-intake triage: any input mix (bare question, draft manuscript, code, data, logs, target venue) → `INTAKE_MANIFEST.json` + routing; Phase 0 companion, never gates
- `/paper-writing` — paper writing with the unified `elsarticle` template
- `/paper-compile` — LaTeX compile with zero warnings and zero errors
- `/quality-gate` — pre-writing hard gate
- `/auto-review-loop` — cross-model adversarial review iteration
- `/experiment-execution` — toy experiments (foreground gate) + full experiments (background dispatch)
- `/experiment-ladder` — subset→full-set ladder + 3-state Critic (writes S2_LADDER.json, gated at 6c)
- `/ablation-planner` — 5–6 component ablation plans + strict AblCritic (writes ABLATION_LEDGER.json, gated at phase 10)
- `/theory-derivation` — SymPy symbolic derivation and machine verification
- `/logic-verification` — 6-dimension logic-consistency audit
- `/result-to-claim` — 3-fidelity claim gate
- `/leakage-audit` — Type I/IV leakage audit
- `/citation-audit` — final multi-layer citation verification (three audit axes; arXiv + CrossRef mandatory, Semantic Scholar Layer 3 when reachable)
- `/invariant-check` — INV-G1 invariant verification
- `/kill-argument` — anti-self-deception argument
- `/method-registry` — methodology registry (mandatory human approval)
- `/adversarial-falsification` — adversarial falsification
- `/publishability-score` — 6-dimension final publishability evaluation
- `/rebuttal` — point-by-point rebuttal letter after rejection

## Quick Start

After importing this package into an AI agent that supports SKILL.md, ask in
natural language — there is no CLI to invoke for the skill-only path:

```text
"Run the full research on Q015: the origin and evolution of the universe"
"Solve Q042: efficient energy storage"
"run the full pipeline on Q001"
```

For the kernel path (gate-enforced, crash-recoverable) see README "Runtime kernel".

## Design Principles

- **Domain-agnostic**: no discipline knowledge preset
- **Single-question execution**: one Q-id per invocation
- **3 fidelities**: symbolic / numerical / qualitative
- **Experiment-friendly**: toy gate on CPU; full experiments background-dispatched (GPU optional, auto-detected); agent-authored scripts pass the security gate before dispatch
- **Unified template**: single `elsarticle` LaTeX template
