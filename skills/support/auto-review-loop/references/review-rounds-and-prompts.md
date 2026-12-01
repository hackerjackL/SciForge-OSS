# Auto Review Loop — Round Protocol, Anti-Shrinkage, Blind-Spot & Fidelity Details

> Progressive-disclosure reference for [`../SKILL.md`](../SKILL.md). See also [`review-templates.md`](review-templates.md).

## 1. Compact Recovery & Loop Initialization

Read `.sciforge/verdicts/REVIEW_STATE.json` (fallback: `./REVIEW_STATE.json`):
- Absent, `status == "completed"`, or `status == "in_progress"` older than 24h → fresh start (`round = 1`).
- `status == "in_progress"` within 24h → resume from `round = saved + 1`, check `pending_derivations`, restore from `.sciforge/audits/AUTO_REVIEW.md` (or `findings.md` when `COMPACT = true`).

## 2. Phase A Checklist, Score Rollback & S2 Rebuttal Bar

- **Phase A Role Switch**: switch to universal `senior-reviewer-agnostic`, check (1) Technical Correctness, (2) Logical Structure, (3) Completeness, (4) Claim-Evidence Match, (5) Scope Calibration, (6) Fidelity Gate. Save verbatim raw review in `.sciforge/audits/AUTO_REVIEW.md`.
- **Loop-Completion Discipline**: never finalize early with `effective_score < 6` while rounds remain.
- **Stop Condition**: `effective_score = min(Phase C raw score, B.2 cap) >= 6` AND verdict contains `"ready"` or `"almost"`.
- **Score-Rollback Rule** ([`paper-voice-contract.md`](../../../shared-references/paper-voice-contract.md) §7): keep `paper/sections/.prev/` snapshots per round; if `effective_score` drops, roll back manuscript, record `round_rolled_back: true` in `REVIEW_STATE.json`, and pivot fix strategy.
- **S2 Rebuttal Bar** ([`s2-protocol.md`](../../../shared-references/s2-protocol.md) §4): score `≥ 6` is the floor, **8.0** is the acceptance bar (override: `SCIFORGE_REVIEW_THRESHOLD`). If `< 8`, execute `.sciforge/audits/REBUTTAL_PLAN.json` supplementary experiments (≤ 2 rounds), backfill the paper, then `meta_review` decides `{ACCEPT | REFINE}`. Wording-only rebuttals are `round_invalid`.

## 3. Anti-Shrinkage Protocol

Triggers when `effective_score` fails to improve or stays reject-class for ≥ 2 consecutive rounds:
1. Wording-only disclaimers/narrowing do NOT count as fixes.
2. Only three substantive `response_class` actions are legal:
   - `experiment_redesign` → Phase 6 rollback (run missing matrix/baselines/seeds)
   - `pivot` → Phase 5 rollback (swap method, inherits PIVOT ≤ 2 cap)
   - `kill` → `/kill-argument` → Phase 2 rollback
3. A wording-only round is `round_invalid: true` (must be redone substantively); **3 consecutive non-substantive rounds** force KILL (`/kill-argument` → Phase 2).
4. Record `response_class ∈ {experiment_redesign, pivot, kill, wording}` per concern in `REVIEW_STATE.json`.

## 4. Phase B.1 (Fidelity Gate) & Phase B.2 (Domain-Expert Blind-Spot Pass)

- **B.1 Fidelity Gate** ([`/result-to-claim`](../../result-to-claim/SKILL.md)): evaluate PRIMARY pre-specified outcomes from `FINAL_PROPOSAL.md` against `FIDELITY_THRESHOLD` (`numerical` default). Below threshold → block `"supported"`/`"proven"` claims and reframe. Secondary outcomes never reject a supported primary claim.
- **B.2 Domain-Expert Blind-Spot Pass (mandatory every round, all difficulties)**: read `refine-logs/domain-signature.json` `evidence_type` (fallback `derivational` + record `fallback_reason: signature_missing` in `BLINDSPOT_CHECK.json`; omit key if present) and audit the matching failure-mode row in [`domain-failure-modes.md`](../../../shared-references/domain-failure-modes.md) (`causal_inference`, `experimental`, `correlational`, `derivational`, `simulational`, `interpretive`):
  - Mark each mode `checked_clear`, `not_applicable`, or `unresolved` (with `file:line` evidence).
  - Unresolved `fatal` catalog mode caps `effective_score` at **5/10**; `severe` caps at **6/10**; learned modes add to the fix list with no cap.
  - Exhaust ≥ 2 solution paths before conceding any concern.
