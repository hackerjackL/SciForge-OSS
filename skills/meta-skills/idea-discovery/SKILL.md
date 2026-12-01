---
name: idea-discovery
description: "Generate 8-12 candidate research ideas via MCTS over a DAG, with 6-axis pre-screen (novelty/feasibility/relevance/tractability/data-readiness/EG) and gap anchoring (every promoted idea cites a gap-id from literature/GAP_REPORT.md). Phase 2. Invoke after domain signature is ready, before novelty-check."
license: MIT
compatibility: "Any Agent Skills host; Python >= 3.10 stdlib optional for TF-IDF anti-repetition and Elo/proximity checks."
allowed-tools: "Read Write Edit Grep Glob"
metadata:
  version: "1.8.1"
  type: meta-skill
  role: research-idea-generation
---

# Idea Discovery (SciForge-OSS — Discipline-Agnostic, MCTS-Enhanced)

## Quick Reference

- **Purpose**: generate 8–12 gap-anchored ideas across 4 universal perspectives (`theoretical`, `computational`, `qualitative`, `empirical`), pre-screen mechanically (Type-A), refine via 4-round MCTS over a DAG, and select 1–3 candidates for human approval.
- **Inputs**: frozen Q-id + problem statement, `refine-logs/domain-signature.json`, `literature/references.bib`, `literature/GAP_REPORT.md`, sibling `RUN_PREPRINT.md` / `LESSONS.json`, optional `.sciforge/audits/META_CRITIQUE.json`.
- **Outputs**: `refine-logs/IDEA_CANDIDATES.md`, `IDEA_DAG.json`, `IDEA_DAG_VISUAL.md`, `MCTS_LOG.md`, `GAP_ANCHOR_LOG.md`, `FINAL_PROPOSAL.md`.
- **Type-A, BA & Mermaid Specs**: see [`references/type-a-and-ba-protocol.md`](references/type-a-and-ba-protocol.md) and [`mcts-search-protocol.md`](../../shared-references/mcts-search-protocol.md).

## Use When & Job

Use at Phase 2 (after `GAP_REPORT.md` exists). Never commit to the first idea before MCTS convergence, never use discipline-specific framings (no DiD/IV/RDD/SOTA/PNV overlays), and never fall back to a demo/pilot experiment (0 promoted ideas → broaden perspectives once, else ask the human to re-scope).

## Configuration & The 6-Axis Pre-Screen

- **Defaults**: 4 MCTS iterations, 8–12 root nodes, promotion threshold `≥ 0.6` composite score (perspective weights loaded from `domain-signature.json` when present per [`domain-signature-consumer.md`](../../shared-references/domain-signature-consumer.md)).
- **6 Axes**: Novelty, Feasibility, Relevance, Tractability, Data-readiness, and Engineering Grounding ([`engineering-grounding-contract.md`](../../shared-references/engineering-grounding-contract.md) — EG avg 3.0–5.9 is `CONSTRAINED`; `≥ 3` EG sub-dimensions = 0 is `BLOCKED`). Any axis `BLOCKED` rejects the candidate before MCTS.
- **Anti-Garbage & Decoupled Screening** (details in [`references/type-a-and-ba-protocol.md`](references/type-a-and-ba-protocol.md)):
  1. **Anti-Repetition & Proximity**: reject TF-IDF > 0.78 overlap against `failed_ideas.json` (`duplicate_failed_idea`), deduplicate near-identical surviving clusters (`proximity_clusters()` in `kernel/sciforge/s2/ideas.py`), and consume `.sciforge/audits/META_CRITIQUE.json` on loopback.
  2. **Type-A (0 LLM cost)**: deterministic check on VRAM (`×1.5`), data source, imports, and code AST syntax BEFORE any LLM review.
  3. **6 Mandatory Idea Fields**: `insight`, `novelty_delta`, `falsifiable_claim`, `mechanism`, `boundary`, and `gap_anchor` (`GAP-*` or `PREPRINT:*`, or ≤ 2 justified `exploratory` slots per round; unanchored ideas cap Relevance at 0.5).

## Workflow

1. **Step 0–1 — Anchor & Literature Context**: freeze Q-id into `FINAL_PROPOSAL.md` (INV-G1); read `literature/references.bib` and `literature/GAP_REPORT.md` (`novelty=pending-literature` if not yet ready).
2. **Step 2 — Generate 8–12 Root Nodes (4 Perspectives)**: cover `theoretical` (symbolic chain), `computational` (confirming numerical check), `qualitative` (mechanism reasoning), and `empirical` (causal/data identification recovering a parameter). Record framing, 6 fields, and Type-A pass in `IDEA_CANDIDATES.md`.
3. **Step 3 — Build & Visualize DAG**: encode acyclic dependencies in `IDEA_DAG.json` and Mermaid diagram in `IDEA_DAG_VISUAL.md`.
4. **Step 4 — MCTS Iteration (4 Rounds)**: score on 6 axes; promote `≥ 0.6`, reject `< 0.4`, expand 2–3 children for borderline `0.4–0.6`; log rounds and gap anchors in `MCTS_LOG.md` + `GAP_ANCHOR_LOG.md`. If Mode B supports isolated subagents, score/critique rollouts independently to avoid single-context anchoring.
5. **Step 5–6 — Forced Human Checkpoint**: present top 1–3 promoted ideas (framing, scores, trajectory, DAG links) for human pick → freeze `FINAL_PROPOSAL.md` → notify `/method-registry`, `/theory-derivation`, `/invariant-check`.
- **Backtracking-After (BA)**: if full experiments or logic verification later refute a passing core claim, re-enter Phase 2 for bounded 2 BA rounds (`BA_EVENT.json`) excluding the failed subtree; see [`references/type-a-and-ba-protocol.md`](references/type-a-and-ba-protocol.md).

## Output Protocols

Follow [`output-protocol.md`](../../shared-references/output-protocol.md) — write artifacts to `refine-logs/` and keep verdicts schema-valid.

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only gap_gate,rep_plan_present
```

- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## Boundaries

- Never self-select the final idea, skip MCTS iterations, allow a `BLOCKED` axis past pre-screen, or substitute a legacy pilot fallback.

## See Also

- [`references/type-a-and-ba-protocol.md`](references/type-a-and-ba-protocol.md) — Type-A, 6-field anti-garbage check, BA flow & DAG template
- [`../../shared-references/idea-dag-schema.md`](../../shared-references/idea-dag-schema.md) & [`../../shared-references/mcts-search-protocol.md`](../../shared-references/mcts-search-protocol.md)
- [`../../shared-references/s2-protocol.md`](../../shared-references/s2-protocol.md) — exploration guarantee (`next_exploration_seed`)
- [`../../support/method-registry/SKILL.md`](../../support/method-registry/SKILL.md) — consumes `FINAL_PROPOSAL.md`
