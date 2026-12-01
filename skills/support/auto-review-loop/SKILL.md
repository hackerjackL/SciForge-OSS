---
name: auto-review-loop
description: "Run iterative role-switched self-review, fidelity/blind-spot checks, and kill-argument verification until quality score threshold or max rounds. Invoke at Phase 14 to refine the draft."
license: MIT
compatibility: "Any Agent Skills host; optional multi-provider API keys for heterogeneous reviewer panels."
allowed-tools: "Read Write Edit Grep Glob"
metadata:
  version: "1.8.1"
  type: reference-skill
  role: autonomous-review-loop-orchestrator
---

# Auto Review Loop (SciForge-OSS — Structured Self-Review & Rebuttal)

## Quick Reference

- **Purpose**: iterative review → substantive fix → re-review using role-switched review + domain blind-spot check + kill-argument check.
- **Inputs**: `derivations/{problem_id}/derivation_output.md`, `CLAIMS_FROM_RESULTS.md`, `refine-logs/FINAL_PROPOSAL.md`, `domain-signature.json`, `paper/`.
- **Outputs**: `.sciforge/audits/AUTO_REVIEW.md`, `.sciforge/verdicts/REVIEW_STATE.json`, `.sciforge/verdicts/BLINDSPOT_CHECK.json`, `.sciforge/verdicts/REVIEW_LEDGER.json`, optional `REBUTTAL_PLAN.json`.
- **Full Protocols & Templates**: see [`references/review-rounds-and-prompts.md`](references/review-rounds-and-prompts.md) and [`references/review-templates.md`](references/review-templates.md).

## Use When & Job

Use at Phase 14 (or when iterating review → fix → re-review). Iterate until `effective_score >= 6` (floor) / `>= 8` (acceptance bar) or `MAX_ROUNDS` (4). Never hide weaknesses or rely on wording shrinkage — implement substantive fixes before re-reviewing and exhaust ≥ 2 solution paths before conceding.

## Configuration

| Knob | Default | Details |
|---|---|---|
| `max_rounds` | `4` | Hard stop after 4 rounds; `SCIFORGE_REVIEW_THRESHOLD=8.0` triggers rebuttal `< 8` (≤ 2 rounds) |
| `difficulty` | `medium` | `medium` (6-axis + blind-spot) \| `hard` (+ memory/debate) \| `nightmare` (+ independent re-derivation; requires raw scripts) |
| `fidelity_gate` | `on` (`numerical`) | Primary outcomes require ≥ threshold ([`/result-to-claim`](../result-to-claim/SKILL.md)) |
| `compact` / `render_html` | `off` / `on` | Compact reads `findings.md`; HTML render non-blocking |

## Workflow (Fixed Top-to-Bottom Round Order)

1. **Initialization / Resume**: inspect `.sciforge/verdicts/REVIEW_STATE.json` (fresh if missing, `completed`, or `in_progress` > 24h; otherwise resume at `round + 1`).
2. **Per-Round Sequence (`A → B.1 → B.2 → B.5/B.6 → C → D → E.5`)**:
   - **Phase A — Role-Switched Review**: switch to `senior-reviewer-agnostic`, audit Technical Correctness, Logical Structure, Completeness, Claim-Evidence Match, Scope Calibration, and Fidelity Gate. Save verbatim text in `AUTO_REVIEW.md`.
   - **Phase B.1 — Fidelity Gate**: verify pre-specified PRIMARY outcomes from `FINAL_PROPOSAL.md` meet `FIDELITY_THRESHOLD`; block `"supported"`/`"proven"` claims below threshold.
   - **Phase B.2 — Mandatory Domain-Expert Blind-Spot Pass (all difficulties)**: select failure-mode row in [`domain-failure-modes.md`](../../shared-references/domain-failure-modes.md) by `evidence_type` (fallback `derivational` with `fallback_reason: signature_missing`); mark every mode `checked_clear`, `not_applicable`, or `unresolved` and write `.sciforge/verdicts/BLINDSPOT_CHECK.json`. Unresolved `fatal` caps `effective_score` at **5/10**; `severe` caps at **6/10**.
   - **Phase B.5/B.6 (`hard`/`nightmare`) + Phase C/D — Fixes & Derivation Checks**: apply fixes, snapshot `paper/sections/.prev/` for score-rollback guard, wait on background derivations.
   - **Phase E/E.5 — Persist State & Anti-Shrinkage**: write `.sciforge/verdicts/REVIEW_STATE.json` (`response_class ∈ {experiment_redesign, pivot, kill, wording}`) and `REVIEW_LEDGER.json`. Under ≥ 2 consecutive reject/stagnant rounds, wording-only fixes mark `round_invalid: true`, and 3 consecutive non-substantive rounds trigger forced KILL ([`/kill-argument`](../kill-argument/SKILL.md) → Phase 2).
3. **Stop, Rebuttal & Termination**:
   - `effective_score = min(Phase A/C raw score, B.2 cap)`.
   - Floor `< 6` triggers L10 rollback (`target=6`). Score ∈ `[6, 8)` generates `.sciforge/audits/REBUTTAL_PLAN.json` requiring real supplementary experiments (≤ 2 rounds), followed by `meta_review` (`ACCEPT | REFINE`).
   - On completion: set `status: completed`, write `## Method Description` in `AUTO_REVIEW.md`, invoke `/result-to-claim` for `CLAIMS_FROM_RESULTS.md`.

## Output Protocols

Follow [`output-protocol.md`](../../shared-references/output-protocol.md) — machine-readable verdicts live in `.sciforge/verdicts/`.

## Closed-Loop Self-Check

A skill is only done when its output passes the mechanical check — not when the prose looks finished. Before reporting completion, run:

```bash
python3 scripts/gate_all.py <workspace> --only validate_verdicts,review_gate
python3 scripts/validate_verdicts.py <workspace>/.sciforge/verdicts/
```

- Verdict artifact(s) this skill must leave schema-valid: `REVIEW_STATE.json`, `REVIEW_LEDGER.json`.
- `PASS`/`SKIP` (phase not reached or route N/A) → proceed. `FAIL`/`BLOCKED`/`ERROR` → fix the cause and re-run; consume the printed `reason`, do not edit the verdict by hand or weaken the gate.
- `UNPROTECTED` means the gate cannot assure this workspace (kernel-only artifact); say so in the report rather than claiming a pass.
- Run `python3 scripts/gate_all.py --list` for the full gate catalogue; `sciforge gate verdicts --workspace <ws>` is the kernel-side equivalent.

## Boundaries

- Never game scores, promise unimplemented fixes, fabricate citations, skip `REVIEW_LEDGER.json`, or override a fidelity/blind-spot cap.
- Always document negative/failed checks, keep `response_class` populated, and exhaust ≥ 2 fixes per concern.

## See Also

- [`references/review-rounds-and-prompts.md`](references/review-rounds-and-prompts.md) — recovery, anti-shrinkage, S2 rebuttal & blind-spot details
- [`references/review-templates.md`](references/review-templates.md) — Phase A / Hard / Nightmare / Round 2+ templates
- [`../kill-argument/SKILL.md`](../kill-argument/SKILL.md) — adversarial rejection/defense sub-step
- [`../../shared-references/reviewer-routing.md`](../../shared-references/reviewer-routing.md) — cross-model reviewer routing
